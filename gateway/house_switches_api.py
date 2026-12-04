"""Settings › Switches and plugs (4 Dec): which switches and plugs Logos may turn on and off.

The household's admin ticks them from what Home Assistant has; nothing is ticked to begin with, so Logos switches none
until someone chooses. The list is one for the machine (one Home Assistant), kept in ``~/.config/logos/house-switches.json``
(gateway/house_host.save_switches, readable only by Logos) and enforced by the house service itself: a switch that is
not ticked does not exist for any agent, a quick command or a routine, whatever asks (gateway/house_service.House).

    GET /api/v2/house/switches                 the admin only: every switch (name, room, on or off, ticked)
    PUT /api/v2/house/switches {switches}      the admin only: the whole ticked list (entity ids from the GET)

Reading asks the house service with Logos's own settings token (house_host.settings_token), which answers that one
question and nothing else. Saving writes the file and restarts the house service alone (a few seconds); the agents keep
running, and what each may do with the ticked switches stays in Settings › Permissions (Switches and plugs).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Mapping, Optional

from gateway.auth import rbac

logger = logging.getLogger(__name__)

PATH = "/api/v2/house/switches"
_NOT_ADMIN = {"error": "admin_only", "message": "Only your household's admin chooses the switches and plugs."}


def _runtime(app: Any) -> Any:
    from gateway import speaker_button
    return speaker_button._runtime(app)


def _env(app: Any) -> Mapping[str, str]:
    from gateway import speaker_button
    return speaker_button._env(app)


def read_all(rt: Any, env: Mapping[str, str], post=None) -> Dict[str, Any]:
    """Blocking: every switch and plug Home Assistant has, as the house service gives them to Logos's settings token."""
    from gateway import home, house_host
    token = house_host.settings_token(env)
    if not token:
        raise house_host.HouseError("Logos has no key of its own here yet.")
    reply = (post or home._post)(house_host.HouseHost(rt).url(), home._call("all_switches", {}), token)
    return home.rpc_result(reply)


def apply(rt: Any) -> str:
    """Blocking: the house service's config written again with the ticked list, that service alone restarted."""
    from gateway import permissions
    return permissions.apply_house(rt)


def state(rt: Any, env: Mapping[str, str], post=None, got: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Blocking: what the page shows. The ticks are the saved file's (what is enforced once the service has
    restarted), on the names and rooms the service reads from Home Assistant (``got``: already read, as after a
    Save, when the service is restarting and cannot be asked again yet)."""
    from gateway import house_host
    ticked = house_host.ticked_switches(env)
    out: Dict[str, Any] = {"switches": [], "gone": [], "ticked": len(ticked), "max": house_host.SWITCHES_MAX,
                           "ready": True}
    try:
        got = got if got is not None else read_all(rt, env, post)
    except Exception as e:                      # no Home Assistant, the service is down, an old service: say so
        logger.info("house switches: the list could not be read (%s)", type(e).__name__)
        return {**out, "ready": False,
                "message": "The switches could not be read from Home Assistant just now."}
    rows = [{"id": str(r.get("id") or ""), "name": str(r.get("name") or ""), "room": str(r.get("room") or ""),
             "on": r.get("state") == "on", "state": str(r.get("state") or ""), "ticked": r.get("id") in ticked}
            for r in got.get("switches") or [] if isinstance(r, dict)]
    known = {r["id"] for r in rows}
    return {**out, "switches": rows, "gone": [e for e in ticked if e not in known]}


async def _mine(request: Any):
    """(the household this is set for, the signed-in person): their own household, which must have Home Assistant;
    whoever manages Logos and is in no household acts for the first."""
    from aiohttp import web
    from gateway import fast_home_api, households as hh
    from gateway.dashboard_api import _user
    user = _user(request)
    if not user["id"]:
        raise web.HTTPUnauthorized()
    rt = _runtime(request.app)
    hid, has = await asyncio.to_thread(fast_home_api.person_household, rt, _env(request.app), user["username"]) \
        if rt is not None else (None, False)
    if not hid and rt is not None and rbac.is_logos_admin(user):
        hid, has = hh.FIRST, True
    if not hid or not has:
        raise web.HTTPForbidden(text='{"error":"no_house","message":"Your household has no Home Assistant in Logos."}',
                                content_type="application/json")
    return hid, user


async def _my_household(request: Any) -> Optional[str]:
    from aiohttp import web
    try:
        hid, _ = await _mine(request)
    except web.HTTPException:
        return None
    return hid


@rbac.require_admin("house_switches", body=_NOT_ADMIN, household=_my_household)
async def handle_get(request: Any) -> Any:
    from aiohttp import web
    await _mine(request)
    return web.json_response(await asyncio.to_thread(state, _runtime(request.app), _env(request.app)))


@rbac.require_admin("house_switches", body=_NOT_ADMIN, household=_my_household)
async def handle_put(request: Any) -> Any:
    from aiohttp import web
    from gateway import house_host
    hid, user = await _mine(request)
    try:
        body = await request.json()
    except Exception:
        body = None
    ids = body.get("switches") if isinstance(body, dict) else None
    if not isinstance(ids, list):
        return web.json_response({"error": "bad_request"}, status=400)
    rt, env = _runtime(request.app), _env(request.app)
    # Only what Home Assistant has as a switch to choose from: never an id the browser made up. One that was ticked
    # and is gone from Home Assistant may stay ticked (or be unticked); nothing new can be added that is not there.
    try:
        got = await asyncio.to_thread(read_all, rt, env)
    except Exception:
        return web.json_response({"error": "not_ready", "message": "The switches could not be read from Home "
                                  "Assistant just now, so nothing was changed."}, status=503)
    offered = {str(r.get("id")) for r in got.get("switches") or [] if isinstance(r, dict)}
    before = set(await asyncio.to_thread(house_host.ticked_switches, env))
    if any(not isinstance(e, str) or (e not in offered and e not in before) for e in ids):
        return web.json_response({"error": "bad_choice", "message": "Only switches and plugs from the list can be "
                                  "chosen."}, status=400)
    try:
        kept = await asyncio.to_thread(house_host.save_switches, env, ids, user.get("username") or "")
    except house_host.HouseError as e:
        return web.json_response({"error": "bad_choice", "message": str(e)}, status=400)
    applied = "applied"
    if set(kept) != before:
        try:
            applied = await asyncio.to_thread(apply, rt)
        except Exception as e:
            logger.warning("house switches: saved, but the house service was not restarted (%s)", type(e).__name__)
            applied = "saved; the house service did not restart just now, so it applies when it next does"
        try:
            import gateway.auth.db as auth_db
            auth_db.write_audit_log(user.get("id") or None, "house_switches_changed", target_type="household",
                                    target_id=hid)
        except Exception:
            pass
        logger.info("house switches: the chosen list changed (%d chosen)", len(kept))
    out = await asyncio.to_thread(state, rt, env, None, got)       # the service is restarting: what it said a moment ago
    return web.json_response({**out, "applied": applied})


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get(PATH, handle_get)
    app.router.add_put(PATH, require_csrf(handle_put))
