"""The rules agents follow, for the pages that show them (docs/house-rules.md):

* ``GET /api/v2/agents/{name}/settings/rules``: one agent's, as it is running with them; who may open its settings
  page may read them. Its built-in memory comes with them only for the agent's own people.
* ``GET /api/v2/households/{hid}/rules``: the shared rules of a household's agents by topic, and its house rules.
* ``PUT /api/v2/households/{hid}/rules`` {text, version}: write the house rules. Both need ``agents_all``.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Mapping, Optional

from aiohttp import web

import gateway.auth.db as auth_db
from gateway import agent_chat, agent_settings_api as asa, house_rules as R, households as hh
from gateway import households_api
from gateway.auth.middleware import require_admin, require_csrf
from gateway.lib.redact import redact_sensitive_text

logger = logging.getLogger(__name__)
SPARE = 200                        # characters `up` adds of its own at the end of the instructions


def memory_notes(text: str) -> List[str]:
    """The entries of a built-in memory file, without the list of brain pages Logos keeps there."""
    entries = [e.strip() for e in ("\n" + text + "\n").split("\n§\n")]
    return [e for e in entries if e and not e.startswith("BRAIN INDEX")]


def agent_rules(runtime: Any, name: str, own: bool) -> Dict[str, Any]:
    """Blocking. ``own``: the reader is one of the agent's people."""
    home = f"logos-home-{name}"
    soul = runtime.get(home, "SOUL.md")
    out: Dict[str, Any] = {"name": name, "running": bool(soul)}
    agent = runtime.load(name)
    soul = soul or runtime.soul_text(agent)
    out.update(display_name=str(agent.get("display_name") or name), topics=R.topics(soul), house=R.house_part(soul))
    if own:
        out["memory"] = [n for f in ("MEMORY.md", "USER.md") for n in memory_notes(runtime.get(home, f"memories/{f}"))]
    return out


async def handle_agent_rules(request: web.Request) -> web.Response:
    name, owners, user, runtime = await asa._agent(request)
    own = agent_chat.may_use(owners, user["username"])
    return web.json_response(await asyncio.to_thread(agent_rules, runtime, name, own))


# ── a household's ────────────────────────────────────────────────────────────────────────────

def _agents(runtime: Any, hid: str) -> Dict[str, dict]:
    """The household's agents that the dashboard shows, its own first."""
    where = households_api.where(runtime)
    shown = agent_chat.sync_definitions(runtime, auth_db)
    mine = {n: a for n, a in where.agents.items() if n in shown and where.agent(n) == hid}
    return dict(sorted(mine.items(), key=lambda kv: (kv[1].get("role") != "household", kv[0])))


def _exists(runtime: Any, hid: str) -> bool:
    data = hh.current(runtime.env, households_api.agents_of(runtime)) or {}
    return any(x.get("id") == hid for x in data.get("households") or [])


def view(runtime: Any, hid: str) -> Dict[str, Any]:
    agents = _agents(runtime, hid)
    rules = R.get(runtime.env, hid)
    text = str(rules.get("text") or "")
    return {
        "agents": [{"name": n, "display_name": str(a.get("display_name") or n), "pending": asa.waits(runtime, n, a),
                    "stopped": bool(runtime.is_stopped(n))} for n, a in agents.items()],
        "topics": R.shared({n: runtime.soul_text(a) for n, a in agents.items()}),
        "house": {"text": text, "version": R.version(text), "limit": R.LIMIT, "by_name": rules.get("by_name"), "ts": rules.get("ts")},
    }


def write(runtime: Any, hid: str, body: Mapping[str, Any], user: Mapping[str, str]) -> List[str]:
    """Save the house rules; the agents whose rules changed. Blocking."""
    text = R.check(body.get("text"), redact_sensitive_text)
    agents = _agents(runtime, hid)
    old = str(R.get(runtime.env, hid).get("text") or "")
    for name, agent in agents.items():
        total = len(runtime.soul_text(agent)) - len(R.section(old)) + len(R.section(text))
        if text and total + SPARE > asa._soul_most(runtime, name, agent):
            raise R.Invalid(f"With these, {agent.get('display_name') or name}'s instructions are too long. Shorten them.")
    changed = R.save(runtime.env, hid, text, str(user.get("username") or ""), str(user.get("display_name") or ""),
                     was=body.get("version") if isinstance(body.get("version"), str) else None)
    return list(agents) if changed else []


async def handle_rules(request: web.Request) -> web.Response:
    hid = request.match_info["hid"]
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None or not await asyncio.to_thread(_exists, runtime, hid):
        return web.json_response({"error": "not_found"}, status=404)
    if request.method == "PUT":
        from gateway import dashboard_api
        user = dashboard_api._user(request)
        try:
            body = await request.json()
        except Exception:
            body = None
        if not isinstance(body, dict) or "text" not in body:
            return web.json_response({"error": "bad_request", "message": "Nothing to change."}, status=400)
        try:
            names = await asyncio.to_thread(write, runtime, hid, body, user)
        except R.Invalid as e:
            return web.json_response({"error": "invalid", "message": str(e)}, status=400)
        if names:
            auth_db.write_audit_log(user["id"], "house_rules", target_type="household", target_id=hid, metadata={},
                                    ip_address=request.remote)
            logger.info("house rules: %s changed them for %s", user["username"], hid)
            owners = await asyncio.to_thread(agent_chat.sync_definitions, runtime, auth_db)
            for name in names:
                await asa.tell_people(request.app, runtime, name, owners.get(name), user, changed=["house_rules"])
    return web.json_response(await asyncio.to_thread(view, runtime, hid))


def _hid(request: web.Request) -> Optional[str]:
    return request.match_info["hid"]


def register(app: web.Application) -> None:
    admin = require_admin("agents_all", household=_hid)
    app.router.add_get("/api/v2/agents/{name}/settings/rules", handle_agent_rules)
    app.router.add_get("/api/v2/households/{hid}/rules", admin(handle_rules))
    app.router.add_put("/api/v2/households/{hid}/rules", admin(require_csrf(handle_rules)))
