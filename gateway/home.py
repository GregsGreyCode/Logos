"""What the dashboard's Home screen shows (story S6.11), apart from the noticeboard.

* Today: what the person sees on their phone (their own calendar, Household, and the other
  people's), read through the calendar service with the person's own read-only key. Someone
  without a calendar account sees what their agent sees instead.
* Brain changes in the last day, from the brain's git history.

Every function blocks (it runs docker or HTTP); call it with ``asyncio.to_thread``.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Mapping, Optional, Tuple
from zoneinfo import ZoneInfo

from gateway import calendar_service

RECENT_SECONDS = 24 * 3600


def own_agent(agents: Mapping[str, Mapping[str, Any]], username: str) -> Optional[str]:
    """The agent that is this person's alone (owners == [them]); else the first they may use."""
    for name, info in sorted(agents.items()):
        if (info.get("owners") or []) == [username]:
            return name
    return next(iter(sorted(agents)), None)


def today_in(timezone: str, now: Optional[float] = None) -> dt.date:
    try:
        tz = ZoneInfo(timezone or "UTC")
    except Exception:
        tz = ZoneInfo("UTC")
    return dt.datetime.fromtimestamp(now or time.time(), tz).date()


def rpc_result(reply: Mapping[str, Any]) -> Dict[str, Any]:
    """The JSON a calendar tool returned, out of its MCP reply; raises on a refusal."""
    if reply.get("error"):
        raise ValueError(str(reply["error"].get("message") or "error"))
    result = reply.get("result") or {}
    text = "".join(c.get("text", "") for c in result.get("content") or [] if c.get("type") == "text")
    if result.get("isError"):
        raise ValueError(text[:200] or "refused")
    return json.loads(text or "{}")


def _call(name: str, arguments: Mapping[str, Any]) -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": dict(arguments)}}).encode()


def calendar_today(runtime: Any, agent: str, definition: Mapping[str, Any], username: str = "",
                   post=None) -> Dict[str, Any]:
    """``{"date", "events", "busy", "calendars"}`` for today and tomorrow, or ``{"error"}``.

    ``calendars`` maps each calendar's key to the name people know it by."""
    from gateway import calendar_host
    host = calendar_host.CalendarHost(runtime)
    token = host.reader_token(username) if username else ""
    if not token:                                # no calendar account: what their agent sees
        if not calendar_host.uses_calendar(definition):
            return {"error": "no_calendar"}
        token = host.token_for(agent)
    if not token:
        return {"error": "no_calendar"}
    day = today_in(str(definition.get("timezone") or "UTC"))
    post = post or _post
    try:
        out = rpc_result(post(host.service_url(), _call("list_events", {
            "start": day.isoformat(), "end": (day + dt.timedelta(days=1)).isoformat()}), token))
        cals = rpc_result(post(host.service_url(), _call("list_calendars", {}), token))
    except Exception as e:                       # the calendar service is down or refused: say so
        return {"error": "calendar_unavailable", "message": str(e)[:200]}
    return {"date": day.isoformat(), "events": out.get("events") or [], "busy": out.get("busy") or [],
            "calendars": {c["name"]: c.get("shows") or c["name"] for c in cals.get("calendars") or []},
            "listed": listed_calendars(cals)}       # with each one's colour (4 Dec: an event type's dot was grey on Home)


def calendar_coming(runtime: Any, agent: str, definition: Mapping[str, Any], username: str = "",
                    days: int = 14, post=None) -> Dict[str, Any]:
    """Home's "Coming up" (22 Nov): events from tomorrow to ``days`` ahead, or ``{"error"}``.

    From tomorrow (4 Dec), not the day after: a two-day event starting tomorrow was listed, being still on the
    day after, while tomorrow's other events were not. ``from`` is that first day, for an event already under way."""
    from gateway import calendar_host
    host = calendar_host.CalendarHost(runtime)
    token = host.reader_token(username) if username else ""
    if not token and calendar_host.uses_calendar(definition):
        token = host.token_for(agent)
    if not token:
        return {"error": "no_calendar"}
    day = today_in(str(definition.get("timezone") or "UTC"))
    post = post or _post
    try:
        out = rpc_result(post(host.service_url(), _call("list_events", {
            "start": (day + dt.timedelta(days=1)).isoformat(), "end": (day + dt.timedelta(days=days)).isoformat()}), token))
        cals = rpc_result(post(host.service_url(), _call("list_calendars", {}), token))
    except Exception as e:
        return {"error": "calendar_unavailable", "message": str(e)[:200]}
    return {"date": day.isoformat(), "from": (day + dt.timedelta(days=1)).isoformat(), "events": out.get("events") or [],
            "calendars": {c["name"]: c.get("shows") or c["name"] for c in cals.get("calendars") or []},
            "listed": listed_calendars(cals)}       # with each one's colour (4 Dec: an event type's dot was grey on Home)


# ── The Calendar screen (27 Nov): a month or a list at a glance, read the same way as Home ──

RANGE_MAX_DAYS = 62                 # a month grid is six weeks at most; the service allows 92


def parse_range(start: str, end: str) -> Optional[tuple]:
    """``(first, last)`` dates (both included) from ``YYYY-MM-DD`` strings, or None if they are not a sensible range."""
    try:
        a, b = dt.date.fromisoformat(str(start)), dt.date.fromisoformat(str(end or start))
    except ValueError:
        return None
    if b < a or (b - a).days + 1 > RANGE_MAX_DAYS:
        return None
    return a, b


def calendar_order(key: str) -> tuple:
    """Your own first, then Household, Other, Birthdays and Anniversaries, then everyone else's by name."""
    return ({"personal": 0, "household": 1, "other": 2, "birthdays": 3, "anniversaries": 4}.get(key, 5), key)


def listed_calendars(cals: Mapping[str, Any]) -> list:
    """The calendars someone can see, as the screens draw them: key, name, and for a further calendar of a person's
    own (an event type) its colour. In the Calendar screen's order, so a spare colour is the same on Home as there."""
    listed = []
    for c in cals.get("calendars") or []:
        key = str(c.get("name") or "")
        if key:
            listed.append({"key": key, "name": re.sub(r"\s*\(.*\)\s*$", "", str(c.get("shows") or key)),
                           "busy_only": str(c.get("access") or "").startswith("busy")})
            if c.get("extra"):                  # a person's further calendar of their own: shown by its name, in its colour
                listed[-1].update(extra=True, colour=str(c.get("colour") or ""))
                if c.get("mine"):
                    listed[-1]["mine"] = True
                if c.get("shared"):             # shared with them to change: its alerts ring them (7 Dec review)
                    listed[-1]["shared"] = True
    listed.sort(key=lambda c: calendar_order(c["key"]))
    return listed


def calendar_range(runtime: Any, agent: str, definition: Mapping[str, Any], username: str, start: str, end: str,
                   post=None) -> Dict[str, Any]:
    """Every event from ``start`` to ``end`` (dates, both included) in the calendars this person may read:
    ``{"start", "end", "today", "events", "busy", "calendars": [{"key", "name", "busy_only"}]}`` or ``{"error"}``.

    Exactly what Home reads: the person's own read-only key (their calendar, Household and the other people's),
    else what their agent sees. Nothing here can change an event."""
    from gateway import calendar_host
    span = parse_range(start, end)
    if not span:
        return {"error": "bad_range"}
    host = calendar_host.CalendarHost(runtime)
    token = host.reader_token(username) if username else ""
    if not token and calendar_host.uses_calendar(definition):
        token = host.token_for(agent)
    if not token:
        return {"error": "no_calendar"}
    post = post or _post
    try:
        out = rpc_result(post(host.service_url(), _call("list_events", {
            "start": span[0].isoformat(), "end": span[1].isoformat()}), token))
        cals = rpc_result(post(host.service_url(), _call("list_calendars", {}), token))
    except Exception as e:
        return {"error": "calendar_unavailable", "message": str(e)[:200]}
    listed = listed_calendars(cals)
    return {"start": span[0].isoformat(), "end": span[1].isoformat(),
            "today": today_in(str(definition.get("timezone") or "UTC")).isoformat(),
            "events": out.get("events") or [], "busy": out.get("busy") or [], "calendars": listed}


# Adding, changing and cancelling from the Calendar screen (27 Nov). The reader key changes nothing, so a
# change goes through the person's own editor key (30 Nov): their calendar, the household's and the own
# calendars of the other people in their household, checked again by the calendar service (a repeating event as a
# whole series, 2 Dec; birthdays only with the birthday tools). Without an editor key yet, through their own agent, as before.
CHANGEABLE = ("personal", "household", "other")
CHANGE_TOOLS = {"add": "add_event", "update": "update_event", "cancel": "cancel_event"}
CHANGE_FIELDS = {"add": ("calendar", "title", "start", "end", "location", "notes", "energy", "who", "repeat", "every", "alert", "reminder", "private"),
                 "update": ("id", "calendar", "title", "start", "end", "location", "notes", "energy", "who", "repeat", "every", "alert",
                            "occurrence", "private"),
                 "cancel": ("id",)}
REPEATS = ("", "none", "daily", "weekly", "monthly", "yearly")  # "none": a series stops (2 Dec)      # calendar_service.REPEATS (1 Dec: any event, any calendar)
# What kind of plan an event is: the calendar service's own list (4 Dec: a copy here missed "date", so "A date"
# could not be saved), plus "" to take it off.
ENERGY_TAGS = ("",) + calendar_service.ENERGY
PERSON_KEY = re.compile(r"^[a-z0-9._-]{1,40}$")
CALENDAR_KEY = re.compile(r"^[a-z][a-z0-9-]{1,30}$")


def calendar_writer(agents: Mapping[str, Mapping[str, Any]], username: str) -> Optional[str]:
    """The agent a person's calendar changes go through when they have no editor key: theirs alone, with
    their own calendar; else None."""
    for name, info in sorted(agents.items()):
        cal = (info.get("definition") or {}).get("calendar") or {}
        if (info.get("owners") or []) == [username] and cal.get("enabled") and cal.get("person") == username:
            return name
    return None


def changeable(runtime: Any, username: str, post=None) -> Optional[List[str]]:
    """The calendars this person may change on the Calendar screen, as the calendar service says; None when
    they have no editor key (then: what their own agent may)."""
    from gateway import calendar_host
    host = calendar_host.CalendarHost(runtime)
    token = host.reader_token(username, calendar_host.EDITOR) if username else ""
    if not token:
        return None
    try:
        cals = rpc_result((post or _post)(host.service_url(), _call("list_calendars", {}), token))
    except Exception:
        return []
    return sorted((str(c["name"]) for c in cals.get("calendars") or []
                   if c.get("access") == "read and change"), key=calendar_order)


# Draft events (C6): what agents found in screenshots, photos, forwarded messages and emails, for the person to add or
# throw away on the Calendar screen. Always with the person's own editor key: only their own Add counts towards
# trusting a sender.
DRAFT_ACTIONS = {"accept": "accept_draft", "discard": "discard_draft", "undo": "undo_draft"}


def _editor(runtime: Any, username: str) -> Tuple[Any, str]:
    from gateway import calendar_host
    host = calendar_host.CalendarHost(runtime)
    return host, (host.reader_token(username, calendar_host.EDITOR) if username else "")


def drafts(runtime: Any, username: str, post=None) -> Dict[str, Any]:
    host, token = _editor(runtime, username)
    if not token:
        return {"error": "no_calendar"}
    try:
        return rpc_result((post or _post)(host.service_url(), _call("list_drafts", {}), token))
    except ValueError as e:
        return {"error": "refused", "message": str(e)[:300]}
    except Exception:
        return {"error": "calendar_unavailable", "message": "The calendar could not be reached just now."}


def calendar_history(runtime: Any, username: str, calendar: str = "", before: int = 0, post=None) -> Dict[str, Any]:
    """What happened to the calendars this person sees (calendar_service.Service.history), with their own editor key."""
    host, token = _editor(runtime, username)
    if not token:
        return {"error": "no_calendar"}
    try:
        return rpc_result((post or _post)(host.service_url(), _call("calendar_history", {"calendar": calendar, "before": before}), token))
    except ValueError as e:
        return {"error": "refused", "message": str(e)[:300]}
    except Exception:
        return {"error": "calendar_unavailable", "message": "The calendar could not be reached just now."}


def draft_action(runtime: Any, username: str, action: str, draft_id: str, calendar: str = "", post=None) -> Dict[str, Any]:
    if action not in DRAFT_ACTIONS and action != "forget":
        return {"error": "refused", "message": "Unknown action."}
    host, token = _editor(runtime, username)
    if not token:
        return {"error": "no_calendar", "message": "You have no calendar here."}
    if action == "forget":
        tool, args = "forget_sender", {"address": draft_id}
    else:
        tool, args = DRAFT_ACTIONS[action], {"id": draft_id}
        if action == "accept" and calendar:
            args["calendar"] = calendar
    try:
        return rpc_result((post or _post)(host.service_url(), _call(tool, args), token))
    except ValueError as e:
        return {"error": "refused", "message": re.sub(r"^Not done:\s*", "", str(e))[:300]}
    except Exception:
        return {"error": "calendar_unavailable", "message": "The calendar could not be reached just now."}


HIDDEN_FILE = "calendar-hidden.json"     # in the agent's home volume: /opt/data/calendar-hidden.json


def share_hidden(runtime: Any, agent: str, hidden: List[str]) -> bool:
    """Tell a person's own agent which calendars they switched off on the Calendar screen (F53), so its morning
    briefing skips them too. Never makes a volume the agent does not have yet. True when written."""
    vol = f"logos-home-{agent}"
    if runtime.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
        return False
    runtime.put(vol, HIDDEN_FILE, json.dumps({"hidden": sorted(set(hidden))}), mode="0644")
    return True


def change_args(action: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """The arguments for one change, checked; raises ValueError in plain words."""
    if action not in CHANGE_TOOLS:
        raise ValueError("Unknown change.")
    args: Dict[str, Any] = {k: str(body[k]).strip()[:1000] for k in CHANGE_FIELDS[action]
                            if body.get(k) is not None and k != "who"}
    if "energy" in args and args["energy"] not in ENERGY_TAGS:
        raise ValueError("That is not how much an event takes.")
    if "repeat" in args and args["repeat"] not in REPEATS:
        raise ValueError("That is not how an event repeats.")
    if not args.get("repeat"):
        args.pop("repeat", None)
    # Every so many days, weeks, months or years (4 Dec): only with a repeat; the calendar service checks the range.
    if "every" in args and not re.fullmatch(r"\d{1,2}", args["every"]):
        raise ValueError("That is not how often an event repeats.")
    if args.get("repeat") in (None, "none") or args.get("every") in ("", "0", "1", "01"):
        args.pop("every", None)
    # An alert (2 Dec): minutes before the start, or "none" to take it off; the calendar service checks the range.
    if "occurrence" in args and not re.fullmatch(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?", args["occurrence"]):
        raise ValueError("That is not which one of a repeating event.")
    if "alert" in args and not re.fullmatch(r"none|\d{1,5}", args["alert"]):
        raise ValueError("An alert is how many minutes before.")
    if "private" in args:                           # the Private tick (own calendar only: the service checks that)
        if args["private"].lower() not in ("true", "false"):
            raise ValueError("Private is true or false.")
        args["private"] = args["private"].lower()
        if action == "add" and args["private"] == "false":
            args.pop("private")
    if "reminder" in args:                          # 2 Dec: a reminder, not an event (add only)
        if args["reminder"].lower() not in ("true", "false"):
            raise ValueError("A reminder is true or false.")
        if args["reminder"].lower() == "false":
            args.pop("reminder")
    if body.get("who") is not None:                 # F52: who goes to a household event; [] is everyone
        who = body["who"]
        if not isinstance(who, list) or len(who) > 20 or not all(isinstance(w, str) and PERSON_KEY.match(w) for w in who):
            raise ValueError("That is not who goes.")
        args["who"] = who
    # Which calendars are this person's to change is the calendar service's to say; here only the shape.
    if action == "update" and args.get("calendar") and not CALENDAR_KEY.match(args["calendar"]):
        raise ValueError("That is not a calendar.")
    if action == "add" and not CALENDAR_KEY.match(args.get("calendar") or ""):
        raise ValueError("Pick a calendar.")
    if action == "add" and not args.get("title"):
        raise ValueError("An event needs a title.")
    if action != "add" and not CALENDAR_KEY.match(args.get("id", "").partition("/")[0]):
        raise ValueError("That is not an event.")
    return args


YEARLY_TOOLS = {"birthdays": "birthday", "anniversaries": "anniversary"}    # their own tools (F53; 30 Nov)


def birthday_call(action: str, args: Mapping[str, Any]) -> Optional[Tuple[str, Dict[str, str]]]:
    """The birthday (or anniversary) tool and its arguments for a change on the Calendar screen in Birthdays or
    Anniversaries; None for any other calendar. Raises ValueError for an event moved in or out of one."""
    key = args.get("calendar") if action == "add" else str(args.get("id", "")).partition("/")[0]
    target = args.get("calendar") or key
    if key not in YEARLY_TOOLS and target not in YEARLY_TOOLS:
        return None
    if key != target:
        what = "A birthday stays in Birthdays" if "birthdays" in (key, target) else "An anniversary stays in Anniversaries"
        raise ValueError(f"{what}, and an event cannot become one: add it there instead.")
    kind = YEARLY_TOOLS[key]
    if action == "add":
        return f"add_{kind}", {"name": args.get("title", ""), "date": args.get("start", "")}
    if action == "update":
        out = {"id": args["id"]}
        if args.get("title"):
            out["name"] = args["title"]
        if args.get("start"):
            out["date"] = args["start"]
        return f"change_{kind}", out
    return f"remove_{kind}", {"id": args["id"]}


def calendar_change(runtime: Any, agent: Optional[str], action: str, args: Mapping[str, Any], post=None,
                    username: str = "") -> Dict[str, Any]:
    """Do one change with the person's editor key (else their agent's): what the service answered, or
    ``{"error", "message"}``. A change in Birthdays goes through the birthday tools (30 Nov): the title is
    whose birthday it is, the start its date ('YYYY-MM-DD', or 'MM-DD' when the year is not known)."""
    from gateway import calendar_host
    host = calendar_host.CalendarHost(runtime)
    token = host.reader_token(username, calendar_host.EDITOR) if username else ""
    if not token and agent:
        token = host.token_for(agent)
    if not token:
        return {"error": "no_calendar", "message": "Your agent has no calendar."}
    try:
        tool, args = birthday_call(action, args) or (CHANGE_TOOLS[action], args)
        return rpc_result((post or _post)(host.service_url(), _call(tool, args), token))
    except ValueError as e:                        # the service said no: its words, without "Not done: "
        return {"error": "refused", "message": re.sub(r"^Not done:\s*", "", str(e))[:300]}
    except Exception:
        return {"error": "calendar_unavailable", "message": "The calendar could not be reached just now."}


# ── Event types (3 Dec): the calendars a person adds on the Calendar screen ──
# What she calls an event type is a further calendar of the person's own (calendar_host extras): a name, a colour
# and the people of their household who have access (they see it and change its events). Only the person who made
# it renames it, changes who has access, or deletes it; deleting first moves its events to another calendar or
# deletes them, as they choose. Its colour on someone's screen stays their own pick (calendar_colours).
TYPE_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_TYPES = 20


def _calendar_back(host: Any, username: str, post=None, tries: int = 40, pause: float = 0.25) -> None:
    """A change to who has access restarts the calendar service: wait (10 s at most) until it answers again, so the
    screen's next read does not land in the gap."""
    token = host.reader_token(username)
    for _ in range(tries if token else 0):
        try:
            rpc_result((post or _post)(host.service_url(), _call("list_calendars", {}), token))
            return
        except Exception:
            time.sleep(pause)


def calendar_types(runtime: Any, username: str) -> Dict[str, Any]:
    from gateway import calendar_host
    try:
        host = calendar_host.CalendarHost(runtime)
        if username not in host.people():
            return {"error": "no_calendar", "message": "You have no calendar here."}
        return host.types_for(username)
    except Exception:
        return {"error": "calendar_unavailable", "message": "The calendar could not be reached just now."}


def calendar_type_save(runtime: Any, username: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """Add one (no ``key``) or change one's name and who has access (``key``): ``{name, colour?, shared_with: [..],
    agents_too?: [..]}``. ``agents_too`` (4 Dec): those with access whose own agent has it too; left out, a change keeps
    it as it was for those who still have access, and a new one has none."""
    from gateway import calendar_host
    name = re.sub(r"\s+", " ", str(body.get("name") or "")).strip()
    colour = str(body.get("colour") or "")
    shared = body.get("shared_with")
    key = str(body.get("key") or "")
    if not name or len(name) > 40:
        return {"error": "refused", "message": "Give it a name (40 letters at most)."}
    if colour and not TYPE_COLOUR.match(colour):
        return {"error": "refused", "message": "That is not a colour."}
    if shared is not None and (not isinstance(shared, list) or not all(isinstance(p, str) for p in shared)):
        return {"error": "refused", "message": "That is not who has access."}
    agents_too = body.get("agents_too")
    if agents_too is not None and (not isinstance(agents_too, list) or not all(isinstance(p, str) for p in agents_too)):
        return {"error": "refused", "message": "That is not whose agents have access."}
    try:
        host = calendar_host.CalendarHost(runtime)
        have = host.types_for(username)
        allowed = {p["username"] for p in have["people"]}
        if username not in host.people():
            return {"error": "no_calendar", "message": "You have no calendar here."}
        if shared is not None and set(shared) - allowed:
            return {"error": "refused", "message": "Access is for the people of your household."}
        if agents_too is not None and set(agents_too) - allowed:
            return {"error": "refused", "message": "Access is for the people of your household."}
        if agents_too is not None and set(agents_too) - {p["username"] for p in have["people"] if p.get("agent", True)}:
            return {"error": "refused", "message": "Only someone with an agent of their own can share it with their agent."}
        mine = {t["key"]: t for t in have["types"] if t["mine"]}
        taken = {t["name"].lower() for t in have["types"] if t["key"] != key} | {"household", "other", "birthdays", "anniversaries"}
        if name.lower() in taken:
            return {"error": "refused", "message": f"There is already one called {name}."}
        if key and key not in mine:
            return {"error": "refused", "message": "Only the person who made it changes it."}
        if not key and len(mine) >= MAX_TYPES:
            return {"error": "refused", "message": f"{MAX_TYPES} of your own at most."}
        key = key or host.new_key(name)
        host.add_calendar(username, key, name, colour=colour.lower(),
                          shared_with=None if shared is None else [p for p in shared if p != username],
                          agents_too=None if agents_too is None else [p for p in agents_too if p != username])
        _calendar_back(host, username)
        return {"key": key, **host.types_for(username)}
    except calendar_host.CalendarError as e:
        return {"error": "refused", "message": str(e)[:200]}
    except Exception:
        return {"error": "calendar_unavailable", "message": "The calendar could not be reached just now."}


def calendar_type_delete(runtime: Any, username: str, body: Mapping[str, Any], post=None) -> Dict[str, Any]:
    """Delete one of the person's own: ``{key, events: "move"|"delete"|"count", to?}``. Its events are moved to
    ``to`` or deleted first (with their editor key: the calendar service checks it is theirs); "count" only says
    how many there are."""
    from gateway import calendar_host
    key, what, to = str(body.get("key") or ""), str(body.get("events") or ""), str(body.get("to") or "")
    if not CALENDAR_KEY.match(key) or what not in ("move", "delete", "count") or (what == "move" and not CALENDAR_KEY.match(to)):
        return {"error": "refused", "message": "Say whether its events are moved (and where) or deleted."}
    try:
        host = calendar_host.CalendarHost(runtime)
        token = host.reader_token(username, calendar_host.EDITOR)
        if not token:
            return {"error": "no_calendar", "message": "You have no calendar here."}
        args = {"calendar": key, **({"to": to} if what == "move" else {}), **({"peek": True} if what == "count" else {})}
        out = rpc_result((post or _post)(host.service_url(), _call("empty_calendar", args), token))
        if what == "count":
            return out
        host.remove_calendar(username, key)
        _calendar_back(host, username, post)
        return {**out, **host.types_for(username)}
    except ValueError as e:
        return {"error": "refused", "message": re.sub(r"^Not done:\s*", "", str(e))[:300]}
    except calendar_host.CalendarError as e:
        return {"error": "refused", "message": str(e)[:200]}
    except Exception:
        return {"error": "calendar_unavailable", "message": "The calendar could not be reached just now."}


# ── Energy budget (F52): the person's own, always with their own keys ──
# Reading the load and checking a change with their editor key (else their read-only key for reading); their settings
# are changed only with their editor key: the calendar service refuses anyone else.

ENERGY_READ = ("energy_load", "energy_settings")


def energy_call(runtime: Any, username: str, tool: str, args: Mapping[str, Any], post=None) -> Dict[str, Any]:
    """One energy tool with the person's own key: what the service answered, or ``{"error", "message"}``."""
    from gateway import calendar_host
    host = calendar_host.CalendarHost(runtime)
    token = host.reader_token(username, calendar_host.EDITOR) if username else ""
    if not token and tool in ENERGY_READ and username:
        token = host.reader_token(username)
    if not token:
        return {"error": "no_calendar", "message": "You have no calendar here."}
    try:
        return rpc_result((post or _post)(host.service_url(), _call(tool, dict(args)), token))
    except ValueError as e:
        return {"error": "refused", "message": re.sub(r"^Not done:\s*", "", str(e))[:300]}
    except Exception:
        return {"error": "calendar_unavailable", "message": "The calendar could not be reached just now."}


def energy_month(runtime: Any, username: str, month: str, post=None) -> Dict[str, Any]:
    """The person's own load for a month as the Calendar screen shows it (a load bar a week): ``{"on": False}`` when
    they have not switched it on."""
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month or ""):
        return {"error": "bad_month"}
    out = energy_call(runtime, username, "energy_load", {"start": f"{month}-01", "period": "month", "person": username}, post)
    if out.get("error"):
        return out
    mine = (out.get("people") or [{}])[0]
    return {"on": bool(mine.get("on")), "weeks": mine.get("weeks") or [], "months": mine.get("months") or [],
            "over": mine.get("over") or [], "rules": mine.get("rules") or {}}


ENERGY_MONTHS_MAX = 13


def energy_months(runtime: Any, username: str, first: str, last: str, post=None) -> Dict[str, Any]:
    """The person's load for each month from ``first`` to ``last`` ("YYYY-MM", both included, at most 13), as
    ``{"by_month": {"YYYY-MM": <energy_month's answer>}}``: the Calendar keeps six months either side of the one
    shown, so paging shows the load bars at once (2 Dec). Off is off for every month, asked once."""
    ok = r"\d{4}-(0[1-9]|1[0-2])"
    if not re.fullmatch(ok, first or "") or not re.fullmatch(ok, last or "") or last < first:
        return {"error": "bad_month"}
    y, m = int(first[:4]), int(first[5:])
    months = []
    while f"{y:04d}-{m:02d}" <= last:
        months.append(f"{y:04d}-{m:02d}")
        if len(months) > ENERGY_MONTHS_MAX:
            return {"error": "bad_month"}
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    out: Dict[str, Any] = {}
    for month in months:
        one = energy_month(runtime, username, month, post)
        if one.get("error"):
            return one if not out else {"by_month": out}
        if not one.get("on"):
            return {"by_month": {k: {"on": False} for k in months}}
        out[month] = one
    return {"by_month": out}


def energy_check_args(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The form's fields for a check before saving; raises ValueError in plain words."""
    args = change_args("add", {**body, "title": "check"})
    args.pop("title", None)
    for k in ("location", "notes"):
        args.pop(k, None)
    if body.get("id"):
        if not CALENDAR_KEY.match(str(body["id"]).partition("/")[0]):
            raise ValueError("That is not an event.")
        args["id"] = str(body["id"])[:300]
    return args


# ── Lights (22 Nov): Home's Lights widget, through the house service as the household agent ──

def house_agent(agents: Mapping[str, Mapping[str, Any]], username: str) -> Optional[str]:
    """The agent whose house access Home uses: a shared one (the household agent) first, else your own."""
    from gateway import agent_chat, house_host
    usable = [n for n, a in agents.items() if house_host.uses_house(a.get("definition") or {})
              and agent_chat.may_use(a.get("owners"), username)]
    shared = [n for n in usable if (agents[n].get("owners") is None or len(agents[n].get("owners") or []) > 1)]
    return (shared or usable or [None])[0]


def lights(runtime: Any, agent: str, post=None) -> Dict[str, Any]:
    """Rooms with how many lights are on: ``{"rooms": [{"room", "on", "of"}]}`` or ``{"error"}``."""
    from gateway import house_host
    host = house_host.HouseHost(runtime)
    token = getattr(host, "screen_token", host.token_for)(agent)   # the person's own screen: not bound by what Permissions lowered for the agent
    if not token:
        return {"error": "no_house"}
    try:
        out = rpc_result((post or _post)(host.url(), _call("list_lights", {}), token))
    except Exception as e:
        return {"error": "house_unavailable", "message": str(e)[:200]}
    rooms = []
    for r in out.get("rooms") or []:
        if r.get("kind") != "room":
            continue
        on, _, of = str(r.get("on") or "0 of 0").partition(" of ")
        # How bright the room is: the average of its lit lights (22 Nov: brightness from Home).
        lit = [int(l["brightness"]) for l in r.get("lights") or [] if l.get("state") == "on" and l.get("brightness") is not None]
        room = {"room": r.get("room"), "on": int(on or 0), "of": int(of or 0),
                "brightness": round(sum(lit) / len(lit)) if lit else None}
        # Colour (4 Dec): what the room's lights can take ("colour" if any takes a colour, else "white" if any takes a
        # warm-to-cool white), the lights that can (to pick one), and the colour it shows now (the first lit one's).
        able = [_light_colour(l) for l in r.get("lights") or [] if l.get("can") in ("colour", "white")]
        if able:
            room["can"] = "colour" if any(l["can"] == "colour" for l in able) else "white"
            room["lights"] = able
            now = next((l for l in able if l["on"] and (l.get("rgb") or l.get("kelvin"))), None)
            if now:
                room["now"] = {k: now[k] for k in ("rgb", "kelvin") if k in now}
        rooms.append(room)
    # Scenes (6 Dec): each room's saved scenes, by name, for the room's sheet on Home. A house without scenes, or an
    # agent that may not have them, simply has none here.
    try:
        listed = rpc_result((post or _post)(host.url(), _call("list_scenes", {"recent": True}), token)).get("scenes")
    except Exception:
        listed = None
    by_room = {str(g.get("room") or "").strip().lower(): g
               for g in (listed if isinstance(listed, list) else []) if isinstance(g, Mapping)}
    for room in rooms:
        g = by_room.get(str(room.get("room") or "").strip().lower()) or {}
        names = [str(n) for n in g.get("scenes") or [] if n]
        if names:
            room["scenes"] = names
            recent = [str(n) for n in g.get("recent") or [] if n in names]      # set lately, newest first
            if recent:
                room["recent"] = recent
    return {"rooms": rooms}


def set_scene(runtime: Any, agent: str, scene: str, room: str, post=None) -> Dict[str, Any]:
    """Home's Lights widget: switch ``room`` to one of its saved scenes, by the names :func:`lights` gave."""
    from gateway import house_host
    host = house_host.HouseHost(runtime)
    token = getattr(host, "screen_token", host.token_for)(agent)
    if not token:
        return {"error": "no_house"}
    try:
        return rpc_result((post or _post)(host.url(), _call("activate_scene", {"scene": scene, "room": room}), token))
    except Exception as e:
        return {"error": "house_unavailable", "message": str(e)[:200]}


def _light_colour(l: Mapping[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"name": str(l.get("name") or ""), "can": l.get("can"), "on": l.get("state") == "on"}
    rgb = l.get("rgb")
    if isinstance(rgb, list) and len(rgb) == 3:
        out["rgb"] = [int(c) for c in rgb]
    elif l.get("kelvin"):
        out["kelvin"] = int(l["kelvin"])
    return out


def set_lights(runtime: Any, agent: str, targets: List[str], on: bool, post=None, brightness: Optional[int] = None,
               rgb: Optional[List[int]] = None, kelvin: Optional[int] = None) -> Dict[str, Any]:
    """``rgb`` or ``kelvin`` (Home's colour choice): only the lights that can take it change (the house service's
    ``able_only``); the house service checks them again."""
    from gateway import house_host
    host = house_host.HouseHost(runtime)
    token = getattr(host, "screen_token", host.token_for)(agent)
    if not token:
        return {"error": "no_house"}
    try:
        args: Dict[str, Any] = {"targets": targets, "on": bool(on)}
        if on and brightness is not None:
            args["brightness"] = int(brightness)
        if on and (rgb is not None or kelvin is not None):
            args.update({"rgb": [int(c) for c in rgb]} if rgb is not None else {"kelvin": int(kelvin)})
            args["able_only"] = True
        return rpc_result((post or _post)(host.url(), _call("set_lights", args), token))
    except Exception as e:
        return {"error": "house_unavailable", "message": str(e)[:200]}


# ── The shared lists, live (23 Nov): Home's Lists widget reads them from Home Assistant through the house service
# and can tick an item off (or put it back), instead of showing a copy refreshed every quarter of an hour.

def _screen_token(host: Any, agent: str) -> str:
    """The token of Logos's own screens (Home's lists, the Lists screen): the lists are the person's own doing there,
    so what Settings › Permissions lowered for the agent does not bind them (house_host.HouseHost.screen_token)."""
    return getattr(host, "screen_token", host.token_for)(agent)


def _item_of(raw: Any) -> Dict[str, str]:
    if isinstance(raw, dict):
        return {"text": str(raw.get("item") or ""), "due": str(raw.get("due") or ""), "details": str(raw.get("details") or "")}
    return {"text": str(raw), "due": "", "details": ""}


def lists(runtime: Any, agent: str, post=None) -> Dict[str, Any]:
    """``{"lists": [{"name", "id", "items": [{"text", "due", "details"}]}]}`` (what is still to do) or ``{"error"}``."""
    from gateway import house_host
    host = house_host.HouseHost(runtime)
    token = _screen_token(host, agent)
    if not token:
        return {"error": "no_house"}
    try:
        out = rpc_result((post or _post)(host.url(), _call("list_items", {}), token))
    except Exception as e:
        return {"error": "house_unavailable", "message": str(e)[:200]}
    return {"lists": [{"name": str(l.get("list") or ""), "id": str(l.get("id") or ""),
                       "items": [_item_of(i) for i in l.get("open") or []]} for l in out.get("lists") or []]}


def tick_item(runtime: Any, agent: str, list_name: str, item: str, done: bool = True, post=None) -> Dict[str, Any]:
    """Tick ``item`` off a list, or (``done`` False) put it back: the house service puts a ticked item back on its list
    when it is added again. A refusal (not on the list, or two items alike) comes back in plain words."""
    from gateway import house_host
    host = house_host.HouseHost(runtime)
    token = _screen_token(host, agent)
    if not token:
        return {"error": "no_house"}
    tool = "tick_items" if done else "add_items"
    try:
        rpc_result((post or _post)(host.url(), _call(tool, {"list": list_name, "items": [item]}), token))
    except Exception as e:
        return {"error": "refused", "message": str(e)[:200]}
    return {"ok": True}


# ── The Lists screen (28 Nov): your personal lists and the shared ones, through your own agent's place in the
# house service, so it decides whose lists they are exactly as it does for the agent (yours only; never the other
# person's personal lists). With the agent's lists lowered in Settings › Permissions the screen keeps working: it is
# you, not the agent (the dashboard's own token, _screen_token).

LIST_ACTIONS = {"add": "add_items", "tick": "tick_items", "untick": "add_items", "change": "change_item",
                "reorder": "move_item",
                "remove": "remove_items", "create": "create_list", "move": "move_list", "delete": "delete_list",
                "rename": "rename_list"}


def lists_agent(agents: Mapping[str, Mapping[str, Any]], username: str) -> Tuple[Optional[str], bool]:
    """``(agent, personal)``: your own agent when it works the lists (it has your personal lists too), else the shared
    agent Home uses (shared lists only), else ``(None, False)``."""
    from gateway import house_host
    uses_lists = lambda d: house_host.uses_house(d) and "todo" in ((d.get("house") or {}).get("domains") or [])
    for name, info in sorted(agents.items()):
        d = info.get("definition") or {}
        if ((info.get("owners") or []) == [username] and house_host.list_owner(d) == username
                and uses_lists(d)):
            return name, True
    name = house_agent(agents, username)
    if name and uses_lists((agents[name].get("definition") or {})):
        return name, False
    return None, False


def list_args(action: str, body: Mapping[str, Any], personal: bool) -> Dict[str, Any]:
    """The tool arguments for one change on the Lists screen, checked; raises ValueError in plain words."""
    if action not in LIST_ACTIONS:
        raise ValueError("Unknown change.")
    text = lambda k, n: str(body.get(k) or "").strip()[:n]
    args: Dict[str, Any] = {}
    kind = body.get("kind")
    if kind not in (None, "", "personal", "shared"):
        raise ValueError("A list is personal or shared.")
    if kind == "personal" and not personal:
        raise ValueError("Personal lists need your own agent.")
    if personal and kind:
        args["shared"] = kind == "shared"
    if action in ("create", "move", "delete", "rename"):
        args["name"] = text("name", 40) or text("list", 40)
        if not args["name"]:
            raise ValueError("Say which list.")
        if action == "rename":                   # a list's new name (9 Dec); the house service checks its letters
            args["new_name"] = re.sub(r"\s+", " ", text("new_name", 40))
            if not args["new_name"]:
                raise ValueError("Write the new name.")
        if action == "move":
            if body.get("to") not in ("shared", "personal"):
                raise ValueError("Move it to shared or personal.")
            args.pop("shared", None)
            args["to"] = body["to"]
            if body.get("copy") is True and body["to"] == "personal":
                args["copy"] = True             # a household list's items copied; the list itself stays (4 Dec)
        if action == "create" and not personal:
            args["shared"] = True
        return args
    args["list"] = text("list", 80)
    if not args["list"]:
        raise ValueError("Say which list.")
    item = text("item", 200)
    if not item:
        raise ValueError("Write the item.")
    if action == "reorder":                # an item dragged to another place (1 Dec)
        args["item"] = item
        where = [(k, text(k, 200)) for k in ("to", "after", "before") if text(k, 200)]
        if len(where) != 1:
            raise ValueError("Say where it goes.")
        if where[0][0] == "to" and where[0][1] not in ("top", "bottom"):
            raise ValueError("It goes to the top or the bottom.")
        args[where[0][0]] = where[0][1]
        return args
    if action == "change":
        args["item"] = item
        if body.get("new_title") is not None:
            args["new_title"] = text("new_title", 200)
        for k, n in (("details", 1000), ("due", 10)):
            if body.get(k) is not None:
                args[k] = text(k, n)
        if not any(k in args for k in ("new_title", "details", "due")):
            raise ValueError("Say what to change.")
    elif action == "add" and (text("due", 10) or text("details", 1000)):
        # An item with its due date and notes (4 Dec: an item moved to another list, or a list deleted and undone).
        args["items"] = [{"item": item, "due": text("due", 10), "details": text("details", 1000)}]
    else:
        args["items"] = [item]
    if args.get("due") or (args.get("items") and isinstance(args["items"][0], dict) and args["items"][0]["due"]):
        due = args.get("due") or args["items"][0]["due"]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
            raise ValueError("A due date is a day: YYYY-MM-DD.")
    return args


def all_lists(runtime: Any, agent: str, post=None) -> Dict[str, Any]:
    """``{"lists": [{"name", "kind", "id"?, "items": [{"text", "done", "due", "details"}]}], "note"?}`` or ``{"error"}``."""
    from gateway import house_host
    host = house_host.HouseHost(runtime)
    # The Lists screen's own token (4 Dec), as for a move: the house service then says which household lists can't be
    # made personal ("movable": false).
    token = host.list_screen_token(agent) if hasattr(host, "list_screen_token") else _screen_token(host, agent)
    if not token:
        return {"error": "no_house"}
    try:
        out = rpc_result((post or _post)(host.url(), _call("list_items", {"done": True}), token))
    except Exception as e:
        return {"error": "house_unavailable", "message": re.sub(r"^Not done:\s*", "", str(e))[:200]}
    lists = []
    for l in out.get("lists") or []:
        items = [{**_item_of(i), "done": False} for i in l.get("open") or []]
        items += [{"text": str(t), "due": "", "details": "", "done": True} for t in l.get("done") or []]
        lists.append({"name": str(l.get("list") or ""), "kind": "personal" if l.get("kind") == "personal" else "shared",
                      **({"id": str(l["id"])} if l.get("id") else {}),
                      # 4 Dec: a household list Home Assistant will not let go is not offered "Make mine" (and why)
                      **({"movable": False, "not_movable": str(l.get("not_movable") or "")[:300]}
                         if l.get("movable") is False else {}),
                      "items": items})
    return {"lists": lists, **({"note": str(out["note"])[:300]} if out.get("note") else {})}


def list_change(runtime: Any, agent: str, action: str, args: Mapping[str, Any], post=None) -> Dict[str, Any]:
    """One change with the agent's house key: what the service answered, or ``{"error", "message"}``."""
    from gateway import house_host
    host = house_host.HouseHost(runtime)
    # Deleting, moving or renaming a list goes with the dashboard's own token (4 Dec): the one a shared list may be
    # deleted, made personal or (9 Dec) renamed with (never the agent's own).
    token = (getattr(host, "list_screen_token", host.token_for)(agent) if action in ("delete", "move", "rename")
             else _screen_token(host, agent))
    if not token:
        return {"error": "no_house", "message": "Lists are not set up."}
    try:
        return rpc_result((post or _post)(host.url(), _call(LIST_ACTIONS[action], args), token))
    except ValueError as e:                        # the service said no: its words, without "Not done: "
        return {"error": "refused", "message": re.sub(r"^Not done:\s*", "", str(e))[:300]}
    except Exception:
        return {"error": "house_unavailable", "message": "The lists could not be reached just now."}


# ── Weather (22 Nov): Open-Meteo, no key. Only a place's rounded coordinates (about 1 km) or the
# name typed to find it leave the machine: never who is asking.

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
PLACES_URL = "https://geocoding-api.open-meteo.com/v1/search"


def _get_json(url: str, timeout: float = 8) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "logos-dashboard"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def weather(lat: float, lon: float, get=None) -> Dict[str, Any]:
    q = urllib.parse.urlencode({
        "latitude": f"{round(float(lat), 2):.2f}", "longitude": f"{round(float(lon), 2):.2f}", "timezone": "auto",
        "current": "temperature_2m,weather_code,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max", "forecast_days": 2})
    d = (get or _get_json)(f"{WEATHER_URL}?{q}")
    cur, daily = d.get("current") or {}, d.get("daily") or {}
    day = lambda i: {"code": (daily.get("weather_code") or [None, None])[i], "high": (daily.get("temperature_2m_max") or [None, None])[i],
                     "low": (daily.get("temperature_2m_min") or [None, None])[i], "rain": (daily.get("precipitation_probability_max") or [None, None])[i]}
    return {"now": {"temp": cur.get("temperature_2m"), "code": cur.get("weather_code"), "day": bool(cur.get("is_day", 1))},
            "today": day(0), "tomorrow": day(1)}


def places(name: str, get=None) -> List[Dict[str, Any]]:
    q = urllib.parse.urlencode({"name": name[:80], "count": 5, "language": "en", "format": "json"})
    d = (get or _get_json)(f"{PLACES_URL}?{q}")
    return [{"name": ", ".join(x for x in (r.get("name"), r.get("admin1"), r.get("country")) if x),
             "lat": round(float(r["latitude"]), 2), "lon": round(float(r["longitude"]), 2)}
            for r in d.get("results") or [] if "latitude" in r and "longitude" in r]


def _post(url: str, body: bytes, token: str) -> Dict[str, Any]:
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read() or b"{}")


def recent_brain_changes(listing: Mapping[str, Any], now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Pages changed in the last day, newest first, from :func:`gateway.brain_reader.list_changes`."""
    now = now or time.time()
    return sorted((c for c in listing.get("changes") or [] if now - float(c.get("when") or 0) <= RECENT_SECONDS),
                  key=lambda c: -float(c.get("when") or 0))
