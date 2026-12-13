"""The browser's side-panel API (12 Dec): ``/api/v2/panels``. See gateway/panels.py for the store and
gateway/panel_kinds.py for what a panel may hold.

Every route needs a signed-in session AND that the person's Matrix id is joined to the panel's room (asked of the Matrix
server with the panel's agent's own login, kept 30 s). Anyone else gets 404, as for a panel that does not exist. Changes
need the CSRF token. Deleting is for group admins (power level 50 or more), or for the person in a one-to-one chat with
the agent. Logs hold the panel id, kind and version, never what is in it.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from aiohttp import web

from gateway import panel_kinds as pk
from gateway import panels as pn

logger = logging.getLogger("logos.panels")
PANEL = re.compile(r"^pn_[0-9a-f]{24}$")
ROOM = re.compile(r"^![^\s]{1,250}$")
EVENT = re.compile(r"^\$[^\s]{1,250}$")
CACHE_SECONDS = 30.0
ADMIN_LEVEL = 50


class World:
    """What the API asks of the household and the chat server. Blocking; tests swap it for a fake."""

    def __init__(self, runtime: Any):
        self.rt = runtime

    def _matrix(self):
        from gateway.matrix_host import MatrixHost
        return MatrixHost(self.rt)

    def my_id(self, username: str) -> str:
        from gateway import household_room_power as hrp
        from gateway import households as hh
        return hrp.chat_id(self._matrix(), hh.person_matrix_ids(self.rt.env), username)

    def name_of(self, mxid: str) -> str:
        from gateway import households as hh
        by_id = {v: k for k, v in hh.person_matrix_ids(self.rt.env).items()}
        return by_id.get(mxid) or mxid.lstrip("@").split(":", 1)[0]

    def agent_login(self, agent: str) -> Tuple[str, str]:
        from gateway.matrix_host import agent_matrix_login
        return agent_matrix_login(self.rt, agent)

    def members(self, token: str, room: str) -> List[str]:
        return self._matrix().joined_members(token, room)

    def power(self, token: str, room: str, mxid: str) -> int:
        """The person's power level in the room (100 for the room's creator where the room version does not list them)."""
        from gateway import household_room_power as hrp
        mx = self._matrix()
        content = mx.room_state(token, room, hrp.TYPE)
        if not isinstance(content, dict) or content.get("errcode"):
            raise OSError("no power levels")
        event = mx.create_event(token, room) or {}
        create = event.get("content") or {}
        if str(create.get("room_version") or "1") in hrp.CREATORS_UNLISTED and (
                event.get("sender") == mxid or mxid in (create.get("additional_creators") or [])):
            return 100
        return hrp._num((content.get("users") or {}).get(mxid), hrp._num(content.get("users_default"), 0))


def _json_gone() -> web.HTTPNotFound:
    return web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")


def _bad(text: str, status: int = 400) -> web.Response:
    return web.json_response({"error": text}, status=status, headers={"Cache-Control": "no-store"})


def _store(app: web.Application) -> pn.Panels:
    store = app.get("panels_store")
    if store is None:
        from gateway import agent_chat
        runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
        store = app["panels_store"] = pn.Panels(pn.path_for(getattr(runtime, "env", None) or {}))
    return store


def _world(app: web.Application) -> Any:
    world = app.get("panels_world")
    if world is None:
        from gateway import agent_chat
        runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
        if runtime is None:
            raise OSError("no agents here")
        world = app["panels_world"] = World(runtime)
    return world


def _now(app: web.Application) -> float:
    return (app.get("panels_clock") or time.time)()


async def _cached(app: web.Application, key: Tuple[Any, ...], fetch) -> Any:
    cache = app.setdefault("panels_cache", {})
    now = _now(app)
    hit = cache.get(key)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = await asyncio.to_thread(fetch)
    cache[key] = (now, value)
    if len(cache) > 500:
        for k in [k for k, (t, _) in cache.items() if now - t >= CACHE_SECONDS]:
            cache.pop(k, None)
    return value


class Who:
    """The signed-in person and what is asked of the chat server for them."""

    def __init__(self, username: str, mxid: str):
        self.username, self.mxid = username, mxid


async def _who(request: web.Request) -> Who:
    from gateway import dashboard_api
    user = dashboard_api._user(request)
    username = user.get("username") or ""
    if not username:
        raise web.HTTPUnauthorized(text='{"error":"unauthorized"}', content_type="application/json")
    try:
        mxid = await _cached(request.app, ("id", username), lambda: _world(request.app).my_id(username))
    except Exception:
        raise web.HTTPServiceUnavailable(text='{"error":"unavailable"}', content_type="application/json")
    return Who(username, mxid or "")


async def _members(app: web.Application, agent: str, room: str) -> List[str]:
    """The Matrix IDs joined to ``room``, asked with ``agent``'s login (30 s cache). 503 when it cannot be asked."""
    def fetch() -> List[str]:
        world = _world(app)
        _uid, token = world.agent_login(agent)
        if not token:
            raise OSError("no login")
        return list(world.members(token, room))
    try:
        return await _cached(app, ("members", agent, room), fetch)
    except Exception:
        raise web.HTTPServiceUnavailable(text='{"error":"unavailable"}', content_type="application/json")


async def _member(request: web.Request, agent: str, room: str) -> Who:
    who = await _who(request)
    if not who.mxid or who.mxid not in await _members(request.app, agent, room):
        raise _json_gone()
    return who


async def _can_delete(request: web.Request, row: Dict[str, Any], who: Who, members: List[str]) -> bool:
    if len(members) <= 2:                                          # the agent and this person
        return True
    app = request.app

    def fetch() -> int:
        world = _world(app)
        _uid, token = world.agent_login(row["agent"])
        return int(world.power(token, row["room"], who.mxid))
    try:
        return await _cached(app, ("power", row["agent"], row["room"], who.mxid), fetch) >= ADMIN_LEVEL
    except Exception:
        return False


async def _by(request: web.Request, row: Dict[str, Any], who: str = "") -> str:
    """"agent", or the person's name."""
    by = who or row.get("updated_by") or ""
    if not by.startswith("@"):
        return "agent"
    try:
        return await _cached(request.app, ("name", by), lambda: _world(request.app).name_of(by))
    except Exception:
        return by.lstrip("@").split(":", 1)[0]


async def _full(request: web.Request, row: Dict[str, Any], who: Who, members: List[str]) -> Dict[str, Any]:
    return {"id": row["id"], "kind": row["kind"], "title": row["title"], "v": row["v"], "data": row["data"],
            "updated_at": row["updated_at"], "by": await _by(request, row),
            "can_delete": await _can_delete(request, row, who, members)}


async def _panel(request: web.Request) -> Tuple[Dict[str, Any], Who, List[str]]:
    pid = request.match_info["id"]
    if not PANEL.match(pid):
        raise _json_gone()
    row = await asyncio.to_thread(_store(request.app).get, pid)
    if row is None:
        raise _json_gone()
    who = await _member(request, row["agent"], row["room"])
    return row, who, await _members(request.app, row["agent"], row["room"])


async def _body(request: web.Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text='{"error":"That did not work."}', content_type="application/json")
    return body


def _place(room: Any, thread: Any) -> Tuple[str, str]:
    if not isinstance(room, str) or not ROOM.match(room) or not isinstance(thread, str) or (thread and not EVENT.match(thread)):
        raise web.HTTPBadRequest(text='{"error":"That did not work."}', content_type="application/json")
    return room, thread


async def _offers_ok(request: web.Request, ids: List[str], agent: Optional[str] = None) -> str:
    """Every offer exists and this person may see it. Returns the agent the offers are from (all one agent)."""
    from gateway import shop_api
    agents = set()
    for oid in ids:
        try:
            _user, row, _held = await shop_api._seen(request, oid)
        except web.HTTPNotFound:
            raise web.HTTPBadRequest(text='{"error":"This offer has expired. Ask again."}', content_type="application/json")
        agents.add(row["agent"])
    if len(agents) > 1 or (agent is not None and agents and agents != {agent}):
        raise web.HTTPBadRequest(text='{"error":"Those offers are not from one chat."}', content_type="application/json")
    return agents.pop() if agents else (agent or "")


async def list_panels(request: web.Request) -> web.Response:
    room, thread = _place(request.query.get("room", ""), request.query.get("thread", ""))
    store = _store(request.app)
    rows = await asyncio.to_thread(store.list, room, thread)
    out = []
    if rows:
        who = await _who(request)
        for agent in {r["agent"] for r in rows}:
            if not who.mxid or who.mxid not in await _members(request.app, agent, room):
                rows = [r for r in rows if r["agent"] != agent]
        out = [{"id": r["id"], "kind": r["kind"], "title": r["title"], "v": r["v"], "updated_at": r["updated_at"],
                "by": await _by(request, r)} for r in rows]
    return web.json_response(out, headers={"Cache-Control": "no-store"})


async def get_panel(request: web.Request) -> web.Response:
    row, who, members = await _panel(request)
    have = request.query.get("v", "")
    if have.isdigit() and int(have) == row["v"]:
        return web.json_response({"same": True}, headers={"Cache-Control": "no-store"})
    return web.json_response(await _full(request, row, who, members), headers={"Cache-Control": "no-store"})


async def make_panel(request: web.Request) -> web.Response:
    body = await _body(request)
    room, thread = _place(body.get("room", ""), body.get("thread", ""))
    from_event = body.get("from_event", "")
    offers, title = body.get("offers"), body.get("title", "")
    if body.get("kind") != "compare" or not isinstance(from_event, str) or (from_event and not EVENT.match(from_event)) \
            or not isinstance(offers, list) or not all(isinstance(o, str) for o in offers) or not isinstance(title, str):
        return _bad("That did not work.")
    store = _store(request.app)
    have = await asyncio.to_thread(store.by_event, room, from_event)
    if have:
        who = await _member(request, have["agent"], room)
        return web.json_response(await _full(request, have, who, await _members(request.app, have["agent"], room)))
    try:
        data = pk.kind_of("compare").validate({"offers": [{"id": o} for o in offers]})
    except pk.PanelError as e:
        return _bad(str(e))
    agent = await _offers_ok(request, offers)
    who = await _member(request, agent, room)
    try:
        row = await asyncio.to_thread(store.create, room, thread, agent, "compare", title, data, who.mxid, from_event)
    except pk.PanelError as e:
        return _bad(str(e))
    logger.info("panel: made %s %s v%d", row["id"], row["kind"], row["v"])
    return web.json_response(await _full(request, row, who, await _members(request.app, agent, room)))


def _new_offer_ids(row: Dict[str, Any], ops: List[Any]) -> List[str]:
    have = {o["id"] for o in row["data"].get("offers", [])}
    found: List[str] = []
    for op in ops:
        if not isinstance(op, dict):
            continue
        if op.get("op") == "add" and isinstance(op.get("item"), dict):
            found.append(op["item"].get("id"))
        elif op.get("op") == "replace" and isinstance(op.get("data"), dict):
            found += [o.get("id") for o in op["data"].get("offers") or [] if isinstance(o, dict)]
    return [i for i in found if isinstance(i, str) and i not in have]


def _answer(row: Dict[str, Any]) -> Dict[str, Any]:
    return {"v": row["v"], "data": row["data"], "title": row["title"]}


async def patch_panel(request: web.Request) -> web.Response:
    row, who, members = await _panel(request)
    body = await _body(request)
    v, ops = body.get("v"), body.get("ops")
    if not isinstance(v, int) or isinstance(v, bool) or not isinstance(ops, list):
        return _bad("That did not work.")
    fresh = _new_offer_ids(row, ops)
    if fresh:
        await _offers_ok(request, [i for i in fresh if pk.OFFER.match(i)], row["agent"])
        if len(fresh) != len([i for i in fresh if pk.OFFER.match(i)]):
            return _bad("that is not an offer")
    try:
        done = await asyncio.to_thread(_store(request.app).update, row["id"], v, ops, who.mxid)
    except pk.PanelError as e:
        return _bad(str(e))
    except KeyError:
        raise _json_gone()
    except pn.Conflict as c:
        return web.json_response({"error": "conflict", "conflict": c.ids, "v": c.v, "data": c.data}, status=409,
                                 headers={"Cache-Control": "no-store"})
    logger.info("panel: changed %s %s v%d", done["id"], done["kind"], done["v"])
    return web.json_response(_answer(done), headers={"Cache-Control": "no-store"})


async def list_versions(request: web.Request) -> web.Response:
    row, _who_, _m = await _panel(request)
    out = []
    for r in await asyncio.to_thread(_store(request.app).versions, row["id"]):
        out.append({"v": r["v"], "by": await _by(request, row, r["by"]), "at": r["at"], "what": r["what"]})
    return web.json_response(out, headers={"Cache-Control": "no-store"})


async def restore_panel(request: web.Request) -> web.Response:
    row, who, _members_ = await _panel(request)
    v = (await _body(request)).get("v")
    if not isinstance(v, int) or isinstance(v, bool):
        return _bad("That did not work.")
    try:
        done = await asyncio.to_thread(_store(request.app).restore, row["id"], v, who.mxid)
    except KeyError:
        raise _json_gone()
    logger.info("panel: restored %s %s v%d", done["id"], done["kind"], done["v"])
    return web.json_response(_answer(done), headers={"Cache-Control": "no-store"})


async def delete_panel(request: web.Request) -> web.Response:
    row, who, members = await _panel(request)
    if not await _can_delete(request, row, who, members):
        return _bad("Only a group admin can delete this.", 403)
    await asyncio.to_thread(_store(request.app).delete, row["id"])
    logger.info("panel: deleted %s %s v%d", row["id"], row["kind"], row["v"])
    return web.json_response({"ok": True}, headers={"Cache-Control": "no-store"})


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/panels", list_panels)
    app.router.add_post("/api/v2/panels", require_csrf(make_panel))
    app.router.add_get("/api/v2/panels/{id}", get_panel)
    app.router.add_patch("/api/v2/panels/{id}", require_csrf(patch_panel))
    app.router.add_delete("/api/v2/panels/{id}", require_csrf(delete_panel))
    app.router.add_get("/api/v2/panels/{id}/versions", list_versions)
    app.router.add_post("/api/v2/panels/{id}/restore", require_csrf(restore_panel))
