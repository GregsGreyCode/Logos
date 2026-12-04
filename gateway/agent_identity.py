"""Which agent identity resets Logos made (agent re-verification, option B; docs/secrets.md).

When ``scripts/logos-rotate <agent> reset-identity`` gives an agent new cross-signing keys, it records here that
it did: the agent, its Matrix account, the new master (public) key, when and by whom. The Logos chat
(gateway/ui/agent-identity.js) asks for these records when it sees an agent's identity change: a change that
matches the newest record for that agent (same account, same new master key) is accepted quietly; any other is
shown in that chat as a change Logos did not make, and is not trusted.

The records are written only on this machine, by the script (no route writes them), into
``<LOGOS_HOME>/agent-identity/resets.json`` (0600, the folder 0700). They hold no secret: a master key is public.
``GET /api/v2/agents/identity-resets`` serves them to signed-in people, each only the agents of their household
(an agent they use, or one of the household they are in; whoever manages Logos sees all).
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

KEEP = 100                  # records kept (the newest per agent is what counts)
ROUTE = "/api/v2/agents/identity-resets"


def path(env: Mapping[str, str]) -> Path:
    home = env.get("LOGOS_HOME") or str(Path(env.get("HOME") or Path.home()) / ".logos")
    return Path(home) / "agent-identity" / "resets.json"


def load(env: Mapping[str, str]) -> List[Dict[str, Any]]:
    try:
        data = json.loads(path(env).read_text())
    except (OSError, ValueError):
        return []
    return [r for r in data.get("resets") or [] if isinstance(r, dict) and r.get("agent") and r.get("master_key")]


def _save(env: Mapping[str, str], records: List[Dict[str, Any]]) -> None:
    p = path(env)
    p.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(p.parent, 0o700)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".resets.")
    with os.fdopen(fd, "w") as f:
        json.dump({"resets": records[-KEEP:]}, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def record(env: Mapping[str, str], agent: str, matrix_id: str, master_key: str, by: str = "",
           at: Optional[float] = None) -> Dict[str, Any]:
    """Say that Logos reset ``agent``'s identity to ``master_key`` (unpadded base64 ed25519 public key)."""
    rec = {"agent": agent, "matrix_id": matrix_id, "master_key": master_key,
           "reset_at": int(at if at is not None else time.time()), "reset_by": (by or "").strip()[:60]}
    _save(env, load(env) + [rec])
    return rec


def unrecord(env: Mapping[str, str], agent: str, master_key: str) -> None:
    """Take back a record whose keys never reached the server."""
    _save(env, [r for r in load(env) if not (r["agent"] == agent and r["master_key"] == master_key)])


def latest(records: Iterable[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """The newest record per agent."""
    out: Dict[str, Dict[str, Any]] = {}
    for r in records:
        cur = out.get(r["agent"])
        if cur is None or int(r.get("reset_at") or 0) >= int(cur.get("reset_at") or 0):
            out[r["agent"]] = dict(r)
    return out


def may_read(agent: str, username: str, *, logos_admin: bool, uses: bool, where: Any) -> bool:
    """A signed-in person may see an agent's resets when they use it, or it is of the household they are in.
    ``where``: a gateway.households.Where (its ``homes`` None: no households, everyone is one household)."""
    if logos_admin or uses:
        return True
    if where is None or getattr(where, "homes", None) is None:
        return True
    hid = where.agent(agent)
    return bool(hid) and where.person(username) == hid


def view(records: Iterable[Mapping[str, Any]], readable: Iterable[str]) -> List[Dict[str, Any]]:
    ok = set(readable)
    keys = ("agent", "matrix_id", "master_key", "reset_at", "reset_by")
    return [{k: r.get(k) for k in keys} for name, r in sorted(latest(records).items()) if name in ok]


async def handle_resets(request: Any) -> Any:
    """GET /api/v2/agents/identity-resets — {"resets": [{agent, matrix_id, master_key, reset_at, reset_by}]}:
    the newest Logos-made identity reset of each agent of this person's household."""
    from aiohttp import web
    import gateway.auth.db as auth_db
    from gateway import agent_chat, households_api
    from gateway.auth import rbac
    from gateway.dashboard_api import _user
    user = _user(request)
    if not user["id"] or not user["username"]:
        return web.json_response({"error": "unauthorized"}, status=401)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"resets": []})
    env = getattr(runtime, "env", None) or os.environ
    records = await asyncio.to_thread(load, env)
    if not records:
        return web.json_response({"resets": []})
    shown = await asyncio.to_thread(agent_chat.sync_definitions, runtime, auth_db)
    where = await asyncio.to_thread(households_api.where, runtime)
    admin = rbac.is_logos_admin(user)
    readable = [n for n, owners in shown.items()
                if may_read(n, user["username"], logos_admin=admin, uses=agent_chat.may_use(owners, user["username"]),
                            where=where)]
    return web.json_response({"resets": view(records, readable)})


def register(app: Any) -> None:
    app.router.add_get(ROUTE, handle_resets)
