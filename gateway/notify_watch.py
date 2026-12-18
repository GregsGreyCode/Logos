"""Calendar notifications and phone alerts for what no one pushes on its own (30 Nov).

Two parts:

* ``calendar_items``: for the Notifications feed, the person's **calendar suggestions** (C6 draft events waiting
  for Add or Discard on the Calendar screen) and **birthdays and anniversaries today or tomorrow**, read with the
  person's own calendar keys (so only calendars they may see, notify_prefs never widens that) and without the
  calendars they switched off on the Calendar screen (``calendar_hidden``).

* ``watch_once`` (every two minutes): for each person with phone alerts on, a phone alert for each *new* item of
  the kinds nothing else pushes: calendar suggestions, birthdays, problems with an agent and homelab alerts. Each
  item alerts once (what was alerted is kept in ``notify-watch.json`` beside ``push.db``, so a restart does not
  repeat it); a problem that clears and comes back alerts again. Muting (notify_prefs) decides whether an alert
  is sent: Quiet and Off send none, a pause holds them back. A birthday alerts no earlier than the person's
  morning (``morning_time``, ``morning_time_weekend`` on Saturday and Sunday). The first look at a person only notes
  what is there: no flood after an update. A widget, or an agent, alerts at most once in ``COOLDOWN_SECONDS``
  (30 Nov): a service that keeps dropping out does not buzz the phone every time. The AI computer being off alerts
  only once an outage has lasted half an hour, and once a day at most (16 Dec: it is often off on purpose).
  The Backups widget is looked at here too, hourly (widgets.check_in_background), so a failed or late backup alerts though nobody opens Home.

* ``withdraw``: an alert this watch sent is taken off the phone once what it was about is over (a draft sent or
  discarded, a suggestion answered, a problem gone, a birthday past): a push that shows nothing, which the service
  worker answers by closing the notification with that tag. A draft, a suggestion or a birthday only once its
  service has answered. Not to Apple's push service (push.clear_on).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import time
import types
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

WATCH_SECONDS = 120
CALENDAR_CACHE_SECONDS = 60
FIRST_SEEN_KEEP = 30 * 86400
YEARLY = {"birthdays": "Birthday", "anniversaries": "Anniversary"}
WATCHED = ("calendar_suggestions", "birthdays", "agent_problems", "homelab", "mail_drafts", "mail_not_sent")
# Kinds pushed though their group is not watched (15 Dec): Model improvement's proposed fixes, once per review.
WATCHED_KINDS = ("model_fix",)
COOLDOWN_SECONDS = 30 * 60
# 16 Dec: the AI computer off alerts once an outage has lasted dashboard_api.AI_OFF_ALERT_S, and once a day at most
# (its cool-down key is the day, kept this long).
AI_COOLDOWN_SECONDS = 36 * 3600
WITHDRAWN = "maildraft:"           # 14 Dec: the alerts taken back from the phone once what they were about is over


# ── what is kept ─────────────────────────────────────────────────────────────────────────────

def _path(app: Any) -> Optional[Path]:
    store = app.get("push_store")
    return Path(store.folder) / "notify-watch.json" if store is not None else None


def state(app: Any) -> Dict[str, Any]:
    if "notify_watch_state" not in app:
        loaded: Any = {}
        path = _path(app)
        try:
            loaded = json.loads(path.read_text()) if path and path.exists() else {}
        except (OSError, ValueError):
            loaded = {}
        loaded = loaded if isinstance(loaded, dict) else {}
        app["notify_watch_state"] = {"first_seen": dict(loaded.get("first_seen") or {}),
                                     "alerted": dict(loaded.get("alerted") or {}),
                                     "cooldown": dict(loaded.get("cooldown") or {}),
                                     "pushed": dict(loaded.get("pushed") or {})}
    return app["notify_watch_state"]


def save(app: Any) -> None:
    path = _path(app)
    if not path:
        return
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state(app), sort_keys=True))
        tmp.replace(path)
    except OSError:
        logger.warning("notifications: could not keep what was alerted")


def first_seen(app: Any, key: str, now: float) -> float:
    """When Logos first saw this draft: its time in the feed (a draft has no time of its own there)."""
    seen = state(app)["first_seen"]
    if key not in seen:
        seen[key] = now
        for k in [k for k, ts in seen.items() if now - float(ts) > FIRST_SEEN_KEEP]:
            seen.pop(k, None)
    return float(seen[key])


# ── calendar items for the feed ──────────────────────────────────────────────────────────────

def _when(start: str) -> str:
    """"2026-12-05" -> "Sat 5 Dec"; "2026-12-05T18:30..." -> "Sat 5 Dec, 18:30"."""
    try:
        day = dt.date.fromisoformat(start[:10])
    except ValueError:
        return start
    words = f"{day:%a} {day.day} {day:%b}"
    return f"{words}, {start[11:16]}" if len(start) >= 16 and start[10] in "T " else words


def calendar_items_now(runtime: Any, agents: Mapping[str, Mapping[str, Any]], username: str,
                       prefs: Mapping[str, Any], now: float, seen=lambda key: 0.0,
                       note: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Blocking: the person's calendar suggestions, and birthdays/anniversaries today and tomorrow. ``note`` is told
    whether the suggestions could be read (``drafts_ok``): none listed is then none waiting."""
    from gateway import home, notify_prefs
    items: List[Dict[str, Any]] = []
    d = home.drafts(runtime, username)
    if note is not None:
        note["drafts_ok"] = not d.get("error")
    from gateway.calendar_service import same_thing as same_title
    shown: List[Mapping[str, Any]] = []
    for x in d.get("drafts") or [] if not d.get("error") else []:
        # The same event suggested more than once (made before 2 Dec, when propose_event let such twins in): one line
        if any(str(o.get("start") or "")[:10] == str(x.get("start") or "")[:10] and same_title(o.get("title"), x.get("title"))
               for o in shown):
            continue
        shown.append(x)
        key = f"draft:{x.get('id')}"
        source = " · from an email" if x.get("sender") or x.get("source") == "email" else ""
        change = bool(x.get("replaces"))           # a later email changes an event already there (4 Dec)
        items.append({"id": key, "kind": "calendar_draft", "type": "needs", "ts": seen(key) or now,
                      "title": f"Calendar {'change' if change else 'suggestion'}: {x.get('title') or 'an event'}",
                      "text": (f"{'Now ' if change else ''}{_when(str(x.get('start') or ''))}{source}. "
                               f"{'Accept' if change else 'Add'} or Discard it on the Calendar."),
                      "link": "#/calendar/drafts"})   # opens the drafts panel (calendar session, 30 Nov)
    name = home.own_agent(agents, username)
    if not name:
        return items
    definition = agents[name].get("definition") or {}
    tzname = str(definition.get("timezone") or "UTC")
    try:
        tz = ZoneInfo(tzname)
    except Exception:
        tz = ZoneInfo("UTC")
    today = home.today_in(tzname, now)
    tomorrow = today + dt.timedelta(days=1)
    hidden = set(prefs.get("calendar_hidden") or [])
    out = home.calendar_range(runtime, name, definition, username, today.isoformat(), tomorrow.isoformat())
    if note is not None:
        note["range_ok"] = not out.get("error")
    midnight = dt.datetime.combine(today, dt.time(0), tz).timestamp()
    hh, mm = (int(p) for p in notify_prefs.morning_on(prefs, today).split(":"))     # a weekday's or the weekend's
    morning = dt.datetime.combine(today, dt.time(hh, mm), tz).timestamp()
    for ev in out.get("events") or [] if not out.get("error") else []:
        cal, start = str(ev.get("calendar") or ""), str(ev.get("start") or "")
        if cal not in YEARLY or cal in hidden:
            continue
        which = {today.isoformat(): "Today", tomorrow.isoformat(): "Tomorrow"}.get(start[:10])
        if not which:
            continue
        items.append({"id": f"birthday:{ev.get('id')}:{start[:10]}", "kind": "birthday", "type": "update", "ts": midnight,
                      "title": f"{which}: {ev.get('title') or YEARLY[cal]}", "text": YEARLY[cal],
                      "link": f"#/calendar/day/{start[:10]}", "not_before": morning})
    return items


async def calendar_items(app: Any, runtime: Any, agents: Mapping[str, Mapping[str, Any]], user: Mapping[str, Any],
                         now: float) -> List[Dict[str, Any]]:
    """For the feed; kept a minute per person. [] when there is no calendar or it cannot be reached."""
    answered = app.setdefault("calendar_answered", {})       # per person: {"draft:": bool, "birthday:": bool}
    if runtime is None or not agents:
        answered[user["username"]] = {}
        return []
    from gateway.dashboard_api import prefs_of
    cache = app.setdefault("notify_calendar_cache", {})
    hit = cache.get(user["username"])
    if hit and now - hit[0] < CALENDAR_CACHE_SECONDS:
        return [dict(i) for i in hit[1]]
    try:
        prefs = await asyncio.to_thread(prefs_of, str(user.get("id") or ""))
        note: Dict[str, Any] = {}
        items = await asyncio.to_thread(calendar_items_now, runtime, agents, user["username"], prefs, now,
                                        lambda key: first_seen(app, key, now), note)
        answered[user["username"]] = {"draft:": bool(note.get("drafts_ok")), "birthday:": bool(note.get("range_ok"))}
    except Exception as e:                      # the rest of the feed still shows
        logger.info("notifications: calendar not read for %s (%s)", user["username"], type(e).__name__)
        answered[user["username"]] = {}
        return []
    cache[user["username"]] = (now, items)
    return [dict(i) for i in items]


# ── phone alerts ─────────────────────────────────────────────────────────────────────────────

def watched(item: Mapping[str, Any]) -> Optional[str]:
    """The kind an item alerts as, when this watch alerts for it: a problem only while it is one."""
    from gateway import notify_prefs
    base = notify_prefs.FEED_KIND.get(str(item.get("kind") or ""))
    if item.get("kind") in WATCHED_KINDS:
        return base
    if base not in WATCHED or (base == "agent_problems" and item.get("type") != "problem"):
        return None
    if item.get("kind") == "ai" and not item.get("alert"):
        return None                                   # the AI computer off: only once it has been off a while
    return notify_prefs.item_group(item)              # a widget's problem: muted by that widget's own line


def cooldown_key(item: Mapping[str, Any], group: str) -> Optional[str]:
    """What a problem's cool-down is counted by: its widget, or its agent (the AI computer counts as itself). None: no cool-down (calendar suggestions, birthdays)."""
    if group.startswith("widget:"):
        return group
    if group == "agent_problems":
        if item.get("kind") == "ai" and item.get("alert_key"):
            return str(item["alert_key"])             # once a day
        return f"agent:{item.get('agent') or item.get('kind') or ''}"
    return None


def cool_seconds(key: str) -> float:
    return AI_COOLDOWN_SECONDS if key.startswith("ai-off:") else COOLDOWN_SECONDS


async def watch_once(app: Any, now: Optional[float] = None) -> int:
    """One look for each person with phone alerts on. Returns how many alerts were sent."""
    from gateway import push
    from gateway.auth import db as auth_db
    from gateway.dashboard_api import notification_items
    store = app.get("push_store")
    if store is None:
        return 0
    widgets = app.get("widgets")
    if widgets is not None:
        try:                                       # backups: noticed even when nobody opens Home
            await widgets.check_in_background()
        except Exception as e:
            logger.info("notifications: background widget check failed (%s)", type(e).__name__)
    now = now or time.time()
    alerted, sent = state(app)["alerted"], 0
    cooling = state(app).setdefault("cooldown", {})
    for username in await asyncio.to_thread(store.usernames):
        row = await asyncio.to_thread(auth_db.get_user_by_username, username)
        if not row or (row.get("status") not in (None, "active")):
            continue
        user = {"id": str(row["id"]), "username": username, "role": row.get("role") or "user"}
        items = await notification_items(types.SimpleNamespace(app=app), user, for_alerts=True)
        current = {str(i["id"]): (i, g) for i in items for g in [watched(i)] if g}
        if username not in alerted:
            alerted[username] = sorted(current)                    # the first look: note, do not alert
            continue
        done = set(alerted[username]) & set(current)               # a problem that cleared may alert again
        for key, (item, group) in current.items():
            if key in done:
                continue
            if float(item.get("not_before") or 0) > now:
                continue                                           # a birthday, before the person's morning
            last = cooling.setdefault(username, {})
            cool = cooldown_key(item, group)
            if cool and now - float(last.get(cool) or 0) < cool_seconds(cool):
                continue                    # alerted for this widget or agent a moment ago: alerts when that is over
            done.add(key)                   # 7 Dec review: not before the cool-down (it never alerted then)
            message = {"title": str(item.get("title") or "Logos")[:200], "body": str(item.get("text") or "")[:300],
                       "link": str(item.get("link") or "#/noticeboard"), "room": f"n-{key}"[:120]}
            try:
                n = await push.send_to(app, username, group, message)
                sent += n
                if n and cool:
                    last[cool] = now
                if n:
                    state(app)["pushed"].setdefault(username, {})[key] = group
            except Exception as e:                                 # one failed alert never stops the others
                logger.warning("notifications: phone alert failed: %s", type(e).__name__)
        alerted[username] = sorted(done)
        # 14 Dec: a draft's alert whose draft no longer waits (sent or deleted in the mail app, sent, discarded or
        # replaced) is taken off the phone, once the mail service has said so (not when it did not answer).
        # 18 Dec: every kind this watch alerts for, not only drafts: a suggestion answered, a problem over, a birthday
        # past. A suggestion or a draft only once its service has answered: none listed is then none waiting.
        cal = (app.get("calendar_answered") or {}).get(username) or {}
        heard = {WITHDRAWN: (app.get("mail_drafts_answered") or {}).get(username),
                 "draft:": cal.get("draft:"), "birthday:": cal.get("birthday:")}
        left = [k for k in (state(app)["pushed"].get(username) or {}) if k not in current
                and all(ok for prefix, ok in heard.items() if k.startswith(prefix))]
        if left:
            await withdraw(app, username, left)
        if username in cooling:
            cooling[username] = {k: t for k, t in cooling[username].items() if now - float(t) < cool_seconds(k)}
    save(app)
    return sent


async def withdraw(app: Any, username: str, keys: List[str]) -> int:
    """Take back the phone alerts these items sent (only those this watch pushed: ``pushed``), with a push that shows
    nothing (push.clear_on). Returns how many were sent."""
    from gateway import push
    mine = state(app)["pushed"].get(username) or {}
    sent = 0
    for key in [k for k in keys if k in mine]:
        mine.pop(key)
        try:
            sent += await push.take_back(app, username, [f"n-{key}"[:120]])
        except Exception as e:                           # one failed withdrawal never stops the others
            logger.info("notifications: an alert was not taken back (%s)", type(e).__name__)
    if not mine:
        state(app)["pushed"].pop(username, None)
    save(app)
    return sent


async def start(app: Any) -> None:
    async def loop() -> None:
        await asyncio.sleep(30)                                    # after the dashboard has settled
        while True:
            try:
                await watch_once(app)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("notifications: watch failed: %s", type(exc).__name__, exc_info=True)
            await asyncio.sleep(WATCH_SECONDS)
    app["notify_watch"] = asyncio.create_task(loop())

    async def stop(_app: Any) -> None:
        _app["notify_watch"].cancel()
    app.on_cleanup.append(stop)
