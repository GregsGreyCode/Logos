"""An agent shows and reads a side panel in its own chat (13 Dec, phase 2 of docs/panels.md).

The agent plugin ``logos-panel`` gives the agent two tools, ``panel_show(kind, title, data)`` and ``panel_read(id)``, posting
here on the one dashboard path its sandbox may reach (``agent_panels`` in its network policy), signed with the agent's own
token (worked out from its name under the alert key, like gateway/agent_prefs.py)::

    POST /api/v2/agent-panels  {agent, token, action: show|read, room, thread, kind?, title?, data?, id?}
        ->  show: {"id", "v", "tell"}        read: {"kind", "title", "v", "data"}        or {"error", "tell"}

``room`` and ``thread`` are the conversation the tool call was made in: the plugin takes them from hermes's session, never
from what the model wrote. Here they are held to a room the agent has joined (asked of the chat server with the agent's own
login, kept 30 s like gateway/panels_api.py). Phase 2 shows ``compare`` only: every offer id must be one this agent made
(Logos's record in shopping.db, else the web reader's memory), so an agent cannot put another agent's offers in a panel.
A panel the agent makes has ``made_by`` and ``updated_by`` = its name (the browser reads any name that is not a Matrix id as
"agent"). Limits per agent: 30 writes a minute, 60 new panels a day, a body of 64 KB. Logs hold the panel id, kind and
version, never what is in it; nothing here reads or keeps an offer's address.

Standard library only at the top: scripts/logos-agent loads this file by path (agent_runtime._sibling).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import time
from typing import Any, Dict, Mapping, Optional, Tuple

logger = logging.getLogger("logos.panels")

PATH = "/api/v2/agent-panels"
TOKEN_ENV = "LOGOS_PANELS_TOKEN"
URL_ENV = "LOGOS_PANELS_URL"
MAX_BODY = 64 * 1024
WRITES_PER_MINUTE = 30
NEW_PER_DAY = 60
SHOW_TELL = "Open beside the chat. Don't repeat its contents; say in one line what it holds."
_AGENT = re.compile(r"[a-z][a-z0-9-]{0,31}")
_PANEL = re.compile(r"^pn_[0-9a-f]{24}$")


def uses_panels(agent: Mapping[str, Any], web: bool) -> bool:
    """Every agent in a sandbox that has the web tools (``web``: gateway/web_host.uses_web), where the offers come from."""
    return bool(web) and (agent or {}).get("sandbox") is not False


def token_for(agent: str, env: Optional[Mapping[str, str]] = None, key: Optional[bytes] = None) -> str:
    if key is None:
        from gateway import alert_text
        key = alert_text.key(env)
    return hmac.new(key, f"agent-panels:{agent}".encode(), hashlib.sha256).hexdigest()


def valid(agent: str, token: str, env: Optional[Mapping[str, str]] = None) -> bool:
    return bool(agent) and bool(token) and hmac.compare_digest(token_for(agent, env), token)


def _say(error: str, tell: str, status: int) -> Any:
    from aiohttp import web
    return web.json_response({"error": error, "tell": tell}, status=status)


def _limited(app: Any, agent: str, now: float) -> bool:
    """True when this agent has already made WRITES_PER_MINUTE writes in the last minute; else counts this one."""
    hits = app.setdefault("agent_panels_hits", {})
    recent = [t for t in hits.get(agent, []) if now - t < 60]
    if len(recent) >= WRITES_PER_MINUTE:
        hits[agent] = recent
        return True
    recent.append(now)
    hits[agent] = recent
    return False


def _offer_row(app: Any, oid: str) -> Optional[Dict[str, Any]]:
    """Blocking: Logos's record of an offer, else the web reader's (and kept, as the card's first look does). None when
    neither knows it."""
    from gateway import shop_api
    store = shop_api._store(app)
    row = store.get(oid)
    if row is None:
        status, offer = shop_api._ask(app, "GET", f"/{oid}")      # OSError when the reader cannot be reached
        if status != 200:
            return None
        store.put(oid, offer)
        row = store.get(oid)
    return row


async def _in_room(app: Any, agent: str, room: str) -> bool:
    """The agent is joined to ``room`` (the members are read with its own login: a room it is not in is refused)."""
    from gateway import panels_api as pa

    def fetch() -> bool:
        world = pa._world(app)
        uid, token = world.agent_login(agent)
        if not token:
            raise OSError("no login")
        from gateway.matrix_host import MatrixError
        try:
            return uid in world.members(token, room)
        except MatrixError:                                # the chat server refuses a room the login is not in
            return False                                   # (anything else, a server that did not answer, is a 503 and not kept)
    return bool(await pa._cached(app, ("joined", agent, room), fetch))


async def handle(request: Any) -> Any:
    from aiohttp import web
    from gateway import agent_chat, panel_kinds as pk, panels_api as pa
    app = request.app
    if request.content_length is not None and request.content_length > MAX_BODY:
        return _say("too_big", "That is too much for a panel.", 413)
    raw = await request.read()
    if len(raw) > MAX_BODY:
        return _say("too_big", "That is too much for a panel.", 413)
    try:
        body = json.loads(raw)
        agent, token, action = str(body["agent"]), str(body["token"]), str(body["action"])
        room, thread = body.get("room"), body.get("thread") or ""
    except (ValueError, KeyError, TypeError, AttributeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not _AGENT.fullmatch(agent) or not valid(agent, token):
        return web.json_response({"error": "forbidden"}, status=403)
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is None or agent not in await asyncio.to_thread(runtime.defined):
        return web.json_response({"error": "forbidden"}, status=403)
    if action not in ("show", "read"):
        return _say("bad_action", "action is show or read.", 400)
    if not isinstance(room, str) or not pa.ROOM.match(room) or not isinstance(thread, str) or (thread and not pa.EVENT.match(thread)):
        return _say("no_conversation", "There is no conversation to show a panel in here.", 400)
    try:
        if not await _in_room(app, agent, room):
            return _say("wrong_room", "That is not a chat you are in.", 403)
    except Exception:
        return _say("unavailable", "Logos could not check the chat just now. Try again in a minute.", 503)
    now = pa._now(app)
    store = pa._store(app)

    if action == "read":
        pid = body.get("id")
        row = await asyncio.to_thread(store.get, pid) if isinstance(pid, str) and _PANEL.match(pid) else None
        if row is None or row["agent"] != agent or row["room"] != room:
            return _say("not_found", "There is no such panel here.", 404)
        return web.json_response({"kind": row["kind"], "title": row["title"], "v": row["v"], "data": row["data"]})

    kind, title, data = body.get("kind"), body.get("title"), body.get("data")
    try:
        k = pk.kind_of(kind)
        if kind != "compare":
            raise pk.PanelError("only a comparison can be shown for now")
        clean = k.validate(data)
        pk.clean_title(title)
    except pk.PanelError as e:
        return _say("bad_panel", str(e), 400)
    if _limited(app, agent, now):
        return _say("slow_down", "Too many panel changes this minute. Wait a little.", 429)
    if await asyncio.to_thread(store.made_since, agent, now - 86400) >= NEW_PER_DAY:
        return _say("too_many", "Enough panels for today.", 429)
    try:
        for o in clean["offers"]:
            row = await asyncio.to_thread(_offer_row, app, o["id"])
            if row is None or row["agent"] != agent:
                return _say("no_offer", "One of those offers is not yours or has expired. Search again.", 400)
    except OSError:
        return _say("unavailable", "The shop could not be reached. Try again in a minute.", 503)
    try:
        row = await asyncio.to_thread(store.create, room, thread, agent, kind, title, clean, agent)
    except pk.PanelError as e:
        return _say("bad_panel", str(e), 400)
    logger.info("agent panel: made %s %s v%d", row["id"], row["kind"], row["v"])
    return web.json_response({"id": row["id"], "v": row["v"], "tell": SHOW_TELL})


def register(app: Any) -> None:
    app.router.add_post(PATH, handle)
