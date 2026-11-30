"""A person's own agent reads and sets when their morning starts (Greg, 30 Nov: "I'm fine with agents being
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


def register(app: Any) -> None:
    app.router.add_post(PATH, handle_morning)
