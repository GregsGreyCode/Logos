"""A person's own agent reads and sets when their morning starts (30 Nov: "I'm fine with agents being
able to change it").

``morning_time`` (Monday to Friday) and ``morning_time_weekend`` (Saturday and Sunday), "HH:MM", 07:00 unless the
person sets them, are among the person's options (Settings › Notifications): when "Until tomorrow morning" ends a
pause of phone alerts, and the earliest a birthday alert arrives. The agent plugin ``logos-prefs`` gives the
person's own agent one tool, ``my_morning(time?, which?)`` (which: weekday, weekend or both), posting here on the one
dashboard path its sandbox may reach (``agent_prefs`` in its network policy), signed with the agent's own token
(worked out from its name under the alert key, like gateway/agent_rename.py)::

    POST /api/v2/agent-prefs/morning  {agent, token, time?, which?}
        ->  {"weekdays": "08:00", "weekends": "08:30", "changed": bool}

Only an agent that is one person's alone (``owners: [that person]``) has it, and it reads and sets only that
person's: a shared agent (the household's) has no tool and is refused here. Each change is in the audit log.

Event types (4 Dec: "if a user can create a calendar event type then so should the agents on behalf of users"): the
same plugin gives the person's own agent ``add_calendar`` and ``change_calendar``, posting to a second path with the
same token::

    POST /api/v2/agent-prefs/calendar-type  {agent, token, action: add|change, key?, name?, colour?, shared_with?, access?, agents_too?}
        ->  {"key", "name", "colour", "shared_with", "tell"}   or   {"error", "tell"}

It is exactly the Calendar screen's Add and Edit (gateway/home.calendar_type_save, with the agent's person as the
user, under the screen's own lock): the same key, colour, name and household-only access rules, the calendar made in
the volume and the calendar service restarted with it; the answer comes once the service answers again, so the
agent can add events to it in the same turn. Only for the agent's own person (``owners`` and ``calendar.person``
both that person); ``change`` only for one that person made. At most ``TYPES_PER_DAY`` new ones a day per agent;
the household's permissions table may turn it off (``calendar.types``, Settings › Permissions). Deleting stays on
the Calendar screen (its events are moved or deleted, asked each time). Logged and audited by key, never by name.

Set-up from the chat (8 Dec) is the third path, ``/api/v2/agent-prefs/setup``, with the same token: gateway/agent_setup.py.

Standard library only at the top: scripts/logos-agent loads this file by path (agent_runtime._sibling).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from typing import Any, Mapping, Optional

logger = logging.getLogger(__name__)

PATH = "/api/v2/agent-prefs/morning"
CAL_PATH = "/api/v2/agent-prefs/calendar-type"
TYPES_PER_DAY = 5
LEVELS = ("none", "person", "with_agent")      # one person's access to an event type (4 Dec)
CELL = "calendar.types"          # its row in Settings › Permissions (gateway/permissions.py)
TOKEN_ENV = "LOGOS_PREFS_TOKEN"
URL_ENV = "LOGOS_PREFS_URL"
_AGENT = re.compile(r"[a-z][a-z0-9-]{0,31}")


def person_of(agent: Mapping[str, Any]) -> Optional[str]:
    """The one person this agent belongs to; None for a shared agent or one with nobody."""
    owners = (agent or {}).get("owners")
    if isinstance(owners, str):
        owners = [owners]
    people = [str(o).strip().lower() for o in owners or [] if str(o).strip()]
    return people[0] if len(people) == 1 else None


def uses_prefs(agent: Mapping[str, Any]) -> bool:
    a = agent or {}
    return a.get("sandbox") is not False and bool(person_of(a))


def token_for(agent: str, env: Optional[Mapping[str, str]] = None, key: Optional[bytes] = None) -> str:
    if key is None:
        from gateway import alert_text
        key = alert_text.key(env)
    return hmac.new(key, f"agent-prefs:{agent}".encode(), hashlib.sha256).hexdigest()


def valid(agent: str, token: str, env: Optional[Mapping[str, str]] = None) -> bool:
    return bool(agent) and bool(token) and hmac.compare_digest(token_for(agent, env), token)


WHICH = {"weekday": ("weekday",), "weekend": ("weekend",), "both": ("weekday", "weekend")}


def set_morning(user_id: str, value: str, which: str = "both") -> None:
    """Blocking: the person's morning on weekdays, weekends or both, beside their other options (dashboard_api.prefs_of)."""
    from gateway import dashboard_api as d
    from gateway.notify_prefs import MORNING_KEYS
    raw = d._raw_ui(user_id)
    for w in WHICH[which]:
        raw[MORNING_KEYS[w]] = value
    d.auth_db.update_user_settings(user_id, ui_prefs=json.dumps(raw, sort_keys=True))


async def handle_morning(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    from gateway import agent_chat, notify_prefs
    from gateway import dashboard_api as d
    try:
        body = await request.json()
        agent, token = str(body["agent"]), str(body["token"])
        value = body.get("time")
        which = str(body.get("which") or "both").strip().lower()
    except (ValueError, KeyError, TypeError, AttributeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not _AGENT.fullmatch(agent) or not valid(agent, token):
        return web.json_response({"error": "forbidden"}, status=403)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None or agent not in await asyncio.to_thread(runtime.defined):
        return web.json_response({"error": "forbidden"}, status=403)
    person = person_of(await asyncio.to_thread(runtime.load, agent))
    user = await asyncio.to_thread(d.auth_db.get_user_by_username, person) if person else None
    if not user:
        return web.json_response({"error": "forbidden", "tell": "Only a person's own agent can do this."}, status=403)
    uid = str(user["id"])
    which = {"weekdays": "weekday", "weekends": "weekend"}.get(which, which)
    if which not in WHICH:
        return web.json_response({"changed": False, "tell": "which is weekday, weekend or both."})

    def times(prefs):
        return {"weekdays": notify_prefs.morning_time(prefs), "weekends": notify_prefs.morning_time(prefs, weekend=True)}
    if value is not None and value != "":
        value = str(value).strip()
        if len(value) == 4 and value[1] == ":":
            value = "0" + value                                   # 8:00 -> 08:00
        if not notify_prefs.valid("morning_time", value):
            return web.json_response({"changed": False, "tell": "Give the time as HH:MM, 24-hour, e.g. 08:00."})
        before = times(await asyncio.to_thread(d.prefs_of, uid))
        await asyncio.to_thread(set_morning, uid, value, which)
        after = times(await asyncio.to_thread(d.prefs_of, uid))
        try:
            await asyncio.to_thread(d.auth_db.write_audit_log, None, "morning_time_set_by_agent", target_type="user",
                                    target_id=person, metadata={"agent": agent, "which": which, "from": before, "to": after})
        except Exception:
            pass
        return web.json_response({**after, "changed": after != before})
    return web.json_response({**times(await asyncio.to_thread(d.prefs_of, uid)), "changed": False})


# ── event types: the Calendar screen's Add and Edit, for the agent's own person ──

def _made_file(env: Mapping[str, str]):
    from gateway import calendar_host
    return calendar_host.extras_file(env).with_name("calendar-extra-agents.json")


def _made(env: Mapping[str, str], agent: str, now: float) -> list:
    try:
        raw = json.loads(_made_file(env).read_text())
    except (OSError, ValueError):
        return []
    seen = raw.get(agent) if isinstance(raw, dict) else None
    return [t for t in seen or [] if isinstance(t, (int, float)) and 0 <= now - t < 86400]


def made_today(env: Mapping[str, str], agent: str, now: float) -> int:
    """How many event types this agent made in the last 24 hours."""
    return len(_made(env, agent, now))


def _count_made(env: Mapping[str, str], agent: str, now: float) -> None:
    import os
    path = _made_file(env)
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    raw[agent] = _made(env, agent, now) + [int(now)]
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(raw, sort_keys=True) + "\n")


def _people_named(given: Any, people: list) -> tuple:
    """``shared_with`` as the agent gives it (usernames or the names people go by) -> (usernames, not found)."""
    by: dict = {}
    for p in people:
        by.setdefault(str(p.get("name") or "").strip().lower(), p["username"])
    for p in people:
        by[str(p["username"]).lower()] = p["username"]
    found, missing = [], []
    for g in given:
        u = by.get(str(g).strip().lower().lstrip("@"))
        (found if u else missing).append(u or str(g))
    return found, missing


def calendar_type(runtime: Any, agent: str, definition: Mapping[str, Any], body: Mapping[str, Any],
                  now: Optional[float] = None, levels: Optional[Mapping[str, str]] = None) -> dict:
    """Blocking: one add or change by ``agent`` for its own person (the Calendar screen's code path, with the person
    as the user). ``levels``: the agent's cells in the household's permissions table."""
    import time
    from gateway import calendar_host, home
    now = time.time() if now is None else now
    a = definition or {}
    person = person_of(a)
    if a.get("role") == "household" or not person:
        return {"error": "forbidden", "tell": "Only a person's own agent can make event types, for its own person."}
    if not calendar_host.uses_calendar(a) or (a.get("calendar") or {}).get("person") != person:
        return {"error": "refused", "tell": "You have no calendar of your person's to add it to."}
    if (levels or {}).get(CELL) == "none":
        return {"error": "refused", "tell": "Making and changing event types is turned off for you in Settings › "
                                            "Permissions. Your person can add one on the Calendar screen (⚙, Add)."}
    action = str(body.get("action") or "")
    if action not in ("add", "change"):
        return {"error": "refused", "tell": "action is add or change."}
    have = home.calendar_types(runtime, person)
    if have.get("error"):
        return {"error": have["error"], "tell": have.get("message") or "The calendar could not be reached just now."}
    mine = {t["key"]: t for t in have["types"] if t["mine"]}
    req: dict = {}
    if action == "change":
        key = str(body.get("key") or "")
        if key not in mine:
            return {"error": "refused", "tell": "That is not one of the event types your person made: only the one "
                                                "who made it changes it. list_calendars shows the keys."}
        req["key"] = key
    elif made_today(runtime.env, agent, now) >= TYPES_PER_DAY:
        return {"error": "refused", "tell": f"You have made {TYPES_PER_DAY} event types today, the most in a day. "
                                            "Your person can add more on the Calendar screen (⚙, Add)."}
    name = body.get("name")
    req["name"] = str(name if name not in (None, "") else mine.get(req.get("key", ""), {}).get("name") or "")
    if body.get("colour"):
        req["colour"] = str(body["colour"]).strip()
    access = body.get("access")
    if access is not None:                # one level per person (4 Dec): none, person, or person and their agent
        if not isinstance(access, dict) or not all(str(v) in LEVELS for v in access.values()):
            return {"error": "refused", "tell": "access is {name: 'none' | 'person' | 'with_agent'}."}
        found, missing = _people_named(list(access), have["people"])
        if missing or person in found:
            names = ", ".join(str(p.get("name") or p["username"]) for p in have["people"] if p["username"] != person)
            return {"error": "refused", "tell": "Access is only for the other people of your person's household"
                                                + (f" ({names})." if names else ": there is no one else.")}
        has_agent = {p["username"] for p in have["people"] if p.get("agent")}
        t = mine.get(req.get("key", ""), {})
        level = {u: "person" for u in t.get("shared_with") or []}
        level.update({u: "with_agent" for u in t.get("agents_too") or [] if u in level})
        for u, v in zip(found, access.values()):
            if v == "with_agent" and u not in has_agent:
                return {"error": "refused", "tell": f"{u} has no agent of their own: give 'person' or 'none'."}
            level[u] = str(v)
        req["shared_with"] = sorted(u for u, v in level.items() if v != "none")
        req["agents_too"] = sorted(u for u, v in level.items() if v == "with_agent")
        body = {k: v for k, v in body.items() if k not in ("shared_with", "agents_too")}
    shared = body.get("shared_with")
    if shared is not None:
        if isinstance(shared, str):
            shared = [s for s in re.split(r"\s*,\s*", shared) if s]
        if not isinstance(shared, list):
            return {"error": "refused", "tell": "shared_with is a list of people."}
        found, missing = _people_named(shared, have["people"])
        if missing:
            names = ", ".join(str(p.get("name") or p["username"]) for p in have["people"] if p["username"] != person)
            return {"error": "refused", "tell": "Access is only for the people of your person's household"
                                                + (f" ({names})." if names else ": there is no one else.")}
        req["shared_with"] = sorted(set(found) - {person})
    agents_too = body.get("agents_too")
    if agents_too is not None:            # whose own agent has it too (4 Dec), among those with access
        if isinstance(agents_too, str):
            agents_too = [s for s in re.split(r"\s*,\s*", agents_too) if s]
        if not isinstance(agents_too, list):
            return {"error": "refused", "tell": "agents_too is a list of people."}
        found, missing = _people_named(agents_too, have["people"])
        sharing = req.get("shared_with", mine.get(req.get("key", ""), {}).get("shared_with") or [])
        if missing or set(found) - set(sharing) - {person}:
            return {"error": "refused", "tell": "agents_too names only people who have access to it (shared_with)."}
        req["agents_too"] = sorted(set(found) - {person})
    elif action == "add" and req.get("shared_with") and "agents_too" not in req:   # a new one: with their agents
        req["agents_too"] = [u for u in req["shared_with"] if any(p["username"] == u and p.get("agent") for p in have["people"])]
    out = home.calendar_type_save(runtime, person, req)
    if out.get("error"):
        return {"error": out["error"], "tell": out.get("message") or "Not done."}
    key = out["key"]
    if action == "add":
        _count_made(runtime.env, agent, now)
    t = next((t for t in out.get("types") or [] if t["key"] == key), {})
    logger.info("agent %s %s event type %s for its person", agent, "added" if action == "add" else "changed", key)
    return {"key": key, "name": t.get("name", req["name"]), "colour": t.get("colour", ""),
            "shared_with": t.get("shared_with", []), "agents_too": t.get("agents_too", []),
            "access": {u: "with_agent" if u in (t.get("agents_too") or []) else "person" for u in t.get("shared_with") or []},
            "tell": (f"Ready now: add events to it with add_event, calendar '{key}'. It is private to your person"
                     + ((" and the people it is shared with" + (" (and the agents of: " + ", ".join(t["agents_too"]) + ")"
                                                         if t.get("agents_too") else "") + ".") if t.get("shared_with") else ".")
                     + " To delete it, your person uses the ⚙ on the Calendar screen.")}


async def handle_calendar_type(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    from gateway import agent_chat, permission_table
    from gateway import dashboard_api as d
    try:
        body = await request.json()
        agent, token = str(body["agent"]), str(body["token"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not _AGENT.fullmatch(agent) or not valid(agent, token):
        return web.json_response({"error": "forbidden"}, status=403)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None or agent not in await asyncio.to_thread(runtime.defined):
        return web.json_response({"error": "forbidden"}, status=403)
    definition = await asyncio.to_thread(runtime.load, agent)
    levels = (await asyncio.to_thread(permission_table.overrides, runtime.env)).get(agent) or {}
    async with request.app.setdefault("calendar_types_lock", asyncio.Lock()):    # the screen's lock: one file
        out = await asyncio.to_thread(calendar_type, runtime, agent, definition, body, None, levels)
    if out.get("error") == "forbidden":
        return web.json_response(out, status=403)
    if not out.get("error"):
        d._calendar_changed(request.app)
        try:
            await asyncio.to_thread(d.auth_db.write_audit_log, None, f"calendar_type_{body.get('action')}_by_agent",
                                    target_type="user", target_id=person_of(definition),
                                    metadata={"agent": agent, "key": out["key"]})
        except Exception:
            pass
    return web.json_response(out)


def register(app: Any) -> None:
    app.router.add_post(PATH, handle_morning)
    app.router.add_post(CAL_PATH, handle_calendar_type)
    from gateway import agent_setup          # set-up from the chat: the third path, the same token
    agent_setup.register(app)
