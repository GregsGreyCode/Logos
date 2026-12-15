"""Event alerts and reminders, sent by Logos at their time (2 Dec).

An event's alert (``alert``: minutes before its start) and a reminder (an alert at its time) were first left to the
phones' own calendar apps (a VALARM). That only rings once the phone has synced, and a phone's sync app syncs every few hours: a
reminder set ten minutes ahead never rang (2 Dec). So Logos sends them itself, as a phone alert through the
Logos app, and no longer writes a VALARM (calendar_service).

Every ``CHECK_SECONDS`` each person with phone alerts on is looked at with their own calendar key (exactly the
calendars they can read), from yesterday to a week ahead (an alert may be set up to a week before: 4 Dec, one set
two days ahead never rang when only today and tomorrow were read), repeating events included. An alert is theirs when it is in:

* their own calendar (``personal``), whoever put it there (Sam may add a reminder to Alex's calendar: it rings Alex);
* ``household``: everyone of the household, always (2 Dec: a household event means both of us are going);
* ``other``: the people marked as going (``who``), or everyone of the household when no one is;
* an event type (a further calendar) of theirs, or one shared with them to change: everyone who has it (7 Dec review).

Another person's calendar, an event type only seen, birthdays and anniversaries never alert from here. Each alert is
sent once (what was sent is kept in ``calendar-alerts.json`` beside ``push.db``), and one missed (Logos was down) by more than ``late_allowed``
is dropped rather than sent late: ``LATE_SECONDS``, or a quarter of its lead when that is longer (an alert two days
ahead may still come a few hours late; one ten minutes ahead may not). Muting is the person's: Settings › Notifications, "Event alerts and
reminders".
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import time
import types
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple
from zoneinfo import ZoneInfo

from gateway import calendar_service

logger = logging.getLogger(__name__)

CHECK_SECONDS = 30
LATE_SECONDS = 15 * 60
MAX_LEAD_SECONDS = calendar_service.MAX_ALERT * 60     # the longest alert an event may have (a week)
KEEP_SECONDS = 3 * 86400
SEND_TRIES = 3                             # a phone alert that fails is tried again this many times in all
GROUP = "calendar_alerts"                  # notify_prefs.GROUPS
ALERTING = ("personal", "household", "other")
SHARED = ("household", "other")


def late_allowed(minutes: int) -> float:
    """How late an alert set this many minutes before may still be sent (Logos was down): 15 minutes, or a quarter of
    the lead when that is longer, so it still comes well before the event."""
    return max(LATE_SECONDS, minutes * 60 / 4)


MAX_LATE_SECONDS = late_allowed(calendar_service.MAX_ALERT)


def _local(start: str, all_day: bool, tz: Any) -> Optional[dt.datetime]:
    try:
        if all_day or len(start) < 16:
            return dt.datetime.combine(dt.date.fromisoformat(start[:10]), dt.time(0), tz)
        return dt.datetime.strptime(start[:16].replace("T", " "), "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    except ValueError:
        return None


def due(events: List[Mapping[str, Any]], username: str, since: float, now: float, tz: Any,
        own_types: Tuple[str, ...] = ()) -> List[Tuple[str, Mapping[str, Any], dt.datetime]]:
    """(key, event, its start) for each alert of this person's whose time is in (since, now], at most late_allowed ago.
    ``own_types``: the person's event types that alert (their own, and those shared with them: 7 Dec review)."""
    out = []
    for ev in events:
        if ev.get("alert") is None or ev.get("busy"):
            continue
        cal = str(ev.get("calendar") or "")
        if cal not in ALERTING and cal not in own_types:
            continue
        who = [str(w).lower() for w in ev.get("who") or []]
        if cal == "other" and who and username.lower() not in who:      # Household: always everyone (2 Dec)
            continue
        start = _local(str(ev.get("start") or ""), bool(ev.get("all_day")), tz)
        try:
            minutes = int(ev["alert"])
        except (TypeError, ValueError):
            continue
        if start is None or minutes < 0:
            continue
        at = start.timestamp() - minutes * 60
        if since < at <= now and now - at <= late_allowed(minutes):
            out.append((f"{ev.get('id')}|{ev.get('start')}|{minutes}", ev, start))
    return out


def message(ev: Mapping[str, Any], start: dt.datetime, now: float) -> Dict[str, str]:
    """"Dentist" / "In 30 min, at 15:00"; a reminder: "Reminder" / "15:00"."""
    title = str(ev.get("title") or "Event")[:200]
    day = start.date().isoformat()
    if ev.get("all_day"):
        left = (start.date() - dt.datetime.fromtimestamp(now, start.tzinfo).date()).days
        body = "Today, all day" if left <= 0 else "Tomorrow, all day" if left == 1 else f"{start:%a} {start.day} {start:%b}, all day"
    else:
        mins = max(0, round((start.timestamp() - now) / 60))
        at = f"{start:%H:%M}"
        left = (start.date() - dt.datetime.fromtimestamp(now, start.tzinfo).date()).days
        if ev.get("reminder"):
            body = f"Reminder · {at}"
        elif left >= 1 and mins >= 12 * 60:          # days ahead (4 Dec): the day, not "In 48 hours"
            body = f"Tomorrow at {at}" if left == 1 else f"{start:%a} {start.day} {start:%b} at {at}"
        elif mins <= 0:
            body = f"Starting now ({at})"
        elif mins < 60 or mins % 60:
            body = f"In {mins} min, at {at}" if mins < 120 else f"At {at}"
        else:
            body = f"In {mins // 60} hour{'s' if mins >= 120 else ''}, at {at}"
    return {"title": title, "body": body, "link": f"#/calendar/day/{day}", "room": f"cal-{ev.get('id')}"[:120]}


# ── what was sent ──────────────────────────────────────────────────────────────────────────────

def _path(app: Any) -> Optional[Path]:
    store = app.get("push_store")
    return Path(store.folder) / "calendar-alerts.json" if store is not None else None


def state(app: Any, now: float) -> Dict[str, Any]:
    if "calendar_alerts_state" not in app:
        loaded: Any = {}
        path = _path(app)
        try:
            loaded = json.loads(path.read_text()) if path and path.exists() else {}
        except (OSError, ValueError):
            loaded = {}
        loaded = loaded if isinstance(loaded, dict) else {}
        # No record yet: start from now, so an update never sends what was due before it.
        app["calendar_alerts_state"] = {"last": float(loaded.get("last") or now - CHECK_SECONDS),
                                        "sent": dict(loaded.get("sent") or {}),
                                        "seen": dict(loaded.get("seen") or {}),
                                        "failed": dict(loaded.get("failed") or {})}
    return app["calendar_alerts_state"]


def save(app: Any) -> None:
    path = _path(app)
    if not path:
        return
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(app["calendar_alerts_state"], sort_keys=True))
        tmp.replace(path)
    except OSError:
        logger.warning("calendar alerts: could not keep what was sent")


def events_for(runtime: Any, agents: Mapping[str, Mapping[str, Any]], username: str, now: float
               ) -> Tuple[List[Dict[str, Any]], Any, List[str]]:
    """Blocking: the person's events from yesterday (a reminder just before midnight, sent a little late) to a week
    and a day ahead (the longest alert), with their own key, their time zone, and their event types that alert
    (their own, and those shared with them). Raises when the calendar could not be read, so it is read again."""
    from gateway import home
    name = home.own_agent(agents, username)
    if not name:
        return [], None, []
    definition = agents[name].get("definition") or {}
    tzname = str(definition.get("timezone") or "UTC")
    try:
        tz = ZoneInfo(tzname)
    except Exception:
        tz = ZoneInfo("UTC")
    today = home.today_in(tzname, now)
    last = today + dt.timedelta(days=MAX_LEAD_SECONDS // 86400 + 1)
    out = home.calendar_range(runtime, name, definition, username, (today - dt.timedelta(days=1)).isoformat(),
                              last.isoformat())
    if out.get("error") == "calendar_unavailable":
        raise RuntimeError("calendar_unavailable")
    own_types = [str(c.get("key")) for c in out.get("calendars") or []
                 if c.get("extra") and (c.get("mine") or c.get("shared"))]
    return ([] if out.get("error") else list(out.get("events") or [])), tz, own_types


async def check_once(app: Any, now: Optional[float] = None) -> int:
    """One look for each person with phone alerts on; returns how many alerts were sent."""
    from gateway import agent_chat, push
    from gateway.auth import db as auth_db
    from gateway.dashboard_api import _visible_agents
    store = app.get("push_store")
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if store is None or runtime is None:
        return 0
    now = now or time.time()
    st = state(app, now)
    sent = 0
    # 7 Dec review: each person's window starts where their own last full look ended. A calendar not read (the
    # service restarting) or a phone alert that failed keeps it there, so the next look sends what was missed; what
    # was sent is never sent twice (``sent``). A failed alert is tried SEND_TRIES times at most.
    for username in await asyncio.to_thread(store.usernames):
        since = max(float(st["seen"].get(username) or st["last"]), now - MAX_LATE_SECONDS)
        st["seen"][username] = since
        row = await asyncio.to_thread(auth_db.get_user_by_username, username)
        if not row or row.get("status") not in (None, "active"):
            st["seen"][username] = now
            continue
        agents = await _visible_agents(types.SimpleNamespace(app=app), username)
        try:
            events, tz, own_types = await asyncio.to_thread(events_for, runtime, agents, username, now)
        except Exception as e:                       # the calendar is down: try again next time
            logger.info("calendar alerts: %s not read (%s)", username, type(e).__name__)
            continue
        whole = True
        for key, ev, start in due(events, username, since, now, tz, tuple(own_types)) if tz else []:
            mark = f"{username}|{key}"
            if mark in st["sent"]:
                continue
            try:
                n = await push.send_to(app, username, GROUP, message(ev, start, now))
                sent += n
                logger.info("calendar alerts: %s to %s (%d devices)", "a reminder" if ev.get("reminder") else "an alert",
                            username, n)
            except Exception as e:                   # one failed alert never stops the others
                logger.warning("calendar alerts: phone alert failed: %s", type(e).__name__)
                tries = int((st["failed"].get(mark) or [0])[0]) + 1
                st["failed"][mark] = [tries, now]
                if tries < SEND_TRIES:
                    whole = False                    # tried again next time
                    continue
            st["failed"].pop(mark, None)
            st["sent"][mark] = now
        if whole:
            st["seen"][username] = now
    st["last"] = now
    keep = lambda t: now - float(t) < KEEP_SECONDS   # noqa: E731
    st["sent"] = {k: t for k, t in st["sent"].items() if keep(t)}
    st["seen"] = {k: t for k, t in st["seen"].items() if keep(t)}
    st["failed"] = {k: v for k, v in st["failed"].items() if isinstance(v, list) and len(v) == 2 and keep(v[1])}
    save(app)
    return sent


async def start(app: Any) -> None:
    async def loop() -> None:
        await asyncio.sleep(10)
        while True:
            try:
                await check_once(app)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("calendar alerts: check failed: %s", type(exc).__name__, exc_info=True)
            await asyncio.sleep(CHECK_SECONDS)
    app["calendar_alerts"] = asyncio.create_task(loop())

    async def stop(_app: Any) -> None:
        _app["calendar_alerts"].cancel()
    app.on_cleanup.append(stop)
