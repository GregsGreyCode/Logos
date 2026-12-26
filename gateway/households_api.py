"""Settings › Households (F50, docs/households.md): the endpoints. Admin only, with the CSRF check.

* ``GET    /api/v2/households``                    the households, their people and agent, and who is in none
* ``POST   /api/v2/households``          {name}    a new, empty household (no household agent yet)
* ``PATCH  /api/v2/households/{id}``     {name?, addons?}
* ``DELETE /api/v2/households/{id}``               an empty one without an agent
* ``PUT    /api/v2/households/people/{username}`` {household}   move someone ("" = in no household)
* ``PUT    /api/v2/households/{id}/admins/{username}`` {on}   make a member its household admin, or no longer
  (docs/roles.md)

For the people of a household (not admin only):

* ``GET    /api/v2/households/{id}/room-levels``   what Logos wants in the household's group (its household admins at
  50, gateway/household_room_power.py), for a member's own chat to apply where the household agent cannot
* ``POST   /api/v2/households/{id}/room-levels/applied`` {set, unset, rules}   that chat did: the audit log, by name

The data model is :mod:`gateway.households`. A change of who is where is applied to the calendars at
once, in the background (the calendar server's links and the calendar service's walls), and then the household
agents of the household they left and of the one they joined are restarted, where they run (7 Dec: nothing was, so
the one they left went on answering them).
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from aiohttp import web

import gateway.auth.db as auth_db
from gateway import agent_chat
from gateway import households as hh
from gateway.auth import rbac

logger = logging.getLogger(__name__)

PATH = "/api/v2/households"


def _runtime(app: Any) -> Any:
    return agent_chat.runtime_of(app.get("sandbox_backend"))


def _env(app: Any) -> Mapping[str, str]:
    rt = _runtime(app)
    return rt.env if rt is not None else os.environ


def names_of(rt: Any) -> Dict[str, str]:
    """Blocking: ``{household id: its name}``, for naming each household's chat (GET /api/v2/agents)."""
    if rt is None:
        return {}
    agents = agents_of(rt)
    data = hh.current(getattr(rt, "env", None) or os.environ, agents)
    return {h["id"]: hh.household_name(data, h["id"]) for h in (data or {}).get("households") or [] if isinstance(h, dict) and h.get("id")}


def agents_of(rt: Any) -> Dict[str, dict]:
    """Every agent defined here, loaded (household agents with the people who joined them)."""
    out: Dict[str, dict] = {}
    for name in rt.defined() if rt is not None else []:
        try:
            out[name] = rt.load(name)
        except Exception:
            continue
    return out


def where(rt: Any) -> hh.Where:
    """Blocking: which household each person and agent is in, for household admin checks."""
    return hh.Where(getattr(rt, "env", None) or os.environ, agents_of(rt))


def where_sync(rt: Any, user: Mapping[str, Any]) -> Optional[hh.Where]:
    """Blocking: :func:`where`, only when it can matter: for a household admin (whoever manages Logos needs no
    household, and anyone else is refused whatever it is). None otherwise."""
    if rt is None or rbac.is_logos_admin(user) or not rbac.household_admin_of(user):
        return None
    return where(rt)


async def where_for(app: Any, user: Mapping[str, Any]) -> Optional[hh.Where]:
    """:func:`where_sync` from a handler (the agents are loaded in a thread)."""
    if rbac.is_logos_admin(user) or not rbac.household_admin_of(user):
        return None
    rt = _runtime(app)
    return await asyncio.to_thread(where, rt) if rt is not None else None


def agent_household(w: Optional[hh.Where], name: Any) -> Optional[str]:
    return w.agent(name) if w is not None else None


def person_household(w: Optional[hh.Where], username: Any) -> Optional[str]:
    return w.person(username) if w is not None else None


def _people() -> Dict[str, str]:
    """``{username: display name}`` of everyone who can sign in (or is invited). Usernames in lowercase, as the
    households file and every map of who is where has them (7 Dec: an account kept as "Gary" was never found, so
    it could not be moved or made a household admin, and was shown outside every household)."""
    users, _ = auth_db.list_users(page=1, limit=1000)
    return {str(u["username"]).lower(): (u.get("display_name") or u["username"]) for u in users
            if u.get("status") in (None, "active", "pending")}


def listing(rt: Any, env: Mapping[str, str]) -> Dict[str, Any]:
    """Blocking: what the page shows."""
    agents = agents_of(rt)
    names = _people()
    data = hh.current(env, agents)
    homes = hh.homes_of(data, agents) or {}
    running = {}
    out: List[Dict[str, Any]] = []
    by_agent = hh.household_agents(agents)
    for h in (data or {}).get("households") or []:
        hid = h["id"]
        agent = h.get("agent") or by_agent.get(hid)
        if agent and agent not in agents:
            agent = None
        state = "none"
        if agent:
            if agent not in running:
                try:
                    running[agent] = rt.phase(agent) == "Ready"
                except Exception:
                    running[agent] = False
            state = "running" if running[agent] else "stopped"
        addons = hh.addons_of(data, hid, env)
        admins = hh.admins_of(data, hid)
        setup = [] if hid == hh.FIRST else (auth_db.get_people_setup(hh.agent_name(hid)) or [])
        if any(s.get("state") in ("running", "waiting", "failed") for s in setup):
            state = "setting_up" if any(s.get("state") in ("running", "waiting") for s in setup) else (
                "needs_attention" if state != "running" else state)
        out.append({"setup": setup if state in ("setting_up", "needs_attention") else [],"id": hid, "name": h.get("name") or hid, "first": hid == hh.FIRST,
                    "agent": agent, "agent_name": str(agents[agent].get("display_name") or agent) if agent else "",
                    "agent_state": state, "addons": addons, "lists_mode": hh.lists_mode(addons),
                    "blocked": hh.blocked(data, hid, env),
                    "admins": admins,
                    "members": [{"username": p, "display_name": names.get(p, p), "household_admin": p in admins}
                                for p in hh.members(homes, hid)]})
    outside = [{"username": u, "display_name": d} for u, d in sorted(names.items(), key=lambda x: x[1].lower())
               if u not in homes]
    # ``broken``: the file is there and cannot be read (hh.read): why nothing is listed and nothing can be changed.
    return {"households": out, "outside": outside, "walls": data is not None, "saved": hh.read(env) is not None,
            "broken": hh.broken_why(env) if (data or {}).get("broken") else "",
            "addons": [{"id": k, "label": v, "first_only": hh.FIRST_ONLY.get(k, "")} for k, v in hh.ADDONS.items()]}


def person_addon(rt: Any, username: str, addon: str) -> bool:
    """Blocking: whether this person's household has an add-on. Always True with no households file (as before)."""
    env = getattr(rt, "env", None) or os.environ
    if hh.read(env) is None:
        return True
    agents = agents_of(rt)
    data = hh.current(env, agents)
    return hh.addon_on(env, agents, (hh.homes_of(data, agents) or {}).get(str(username or "").lower()), addon)


def _refuse(message: str, status: int = 400) -> web.Response:
    return web.json_response({"error": "refused", "message": message}, status=status)


async def _body(request: web.Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text='{"error":"invalid_json"}', content_type="application/json")
    return body


def _audit(request: web.Request, action: str, **meta: Any) -> None:
    try:
        by = (request.get("current_user") or {}).get("sub")
        auth_db.write_audit_log(by, action, target_type="household", target_id=meta.get("household"),
                                metadata={k: v for k, v in meta.items() if v is not None} or None,
                                ip_address=request.remote)
    except Exception:
        pass


def _room_levels(request: web.Request, hid: Optional[str] = None) -> None:
    """Household admins can remove people from their household's group: its levels follow, in the background
    (gateway/household_room_power.py)."""
    from gateway import household_room_power as hrp
    hrp.schedule(request.app, only=hid, by=(request.get("current_user") or {}).get("sub"))


def _lock(app: web.Application) -> asyncio.Lock:
    from gateway import people_api
    return people_api._lock(app)              # one at a time with the People jobs: they share the services


def apply_walls(rt: Any) -> str:
    """Blocking: the calendars follow the households now (links on phones, the service's walls)."""
    if rt is None:
        return "no agents here"
    from gateway.calendar_host import CalendarHost
    cal = CalendarHost(rt)
    try:
        if not cal.running():
            return "no calendar server here"
        cal.up()
        return "calendars updated"
    except Exception as e:
        logger.warning("households: the calendars were not updated: %s", e)
        return "the calendars were not updated"


def restart_household_agents(rt: Any, hids: List[str]) -> List[str]:
    """Blocking: restart (without the model) the household agent of each of these households that runs here, so it
    takes in who its people are now (households.fit_owners is read when it starts). Returns the agents restarted."""
    if rt is None or not hids:
        return []
    by = hh.household_agents(agents_of(rt))
    done = []
    for hid in dict.fromkeys(hids):
        name = by.get(hid)
        if not name:
            continue
        try:
            if rt.phase(name) == "Ready" and rt.up(name, load_model=False) == 0:
                done.append(name)
        except Exception as e:
            logger.warning("households: %s did not restart: %s", name, e)
    return done


def _after_change(app: web.Application, restart: Optional[List[str]] = None) -> None:
    """In the background: the calendars follow, then (``restart``: households someone left or joined) their
    household agents start again."""
    rt = _runtime(app)

    async def run() -> None:
        async with _lock(app):
            done = await asyncio.to_thread(apply_walls, rt)
            logger.info("households: %s", done)
            if restart:
                again = await asyncio.to_thread(restart_household_agents, rt, restart)
                logger.info("households: after the move, restarted %s", ", ".join(again) or "no household agent")
    app["households_task"] = asyncio.ensure_future(run())


def apply_addons(rt: Any, hid: str) -> List[str]:
    """Blocking: restart the household's running agents so they take in its add-ons (each `up` also brings the
    shared services it uses up to date: lights, email, speaker). Returns the agents restarted."""
    if rt is None:
        return []
    agents = agents_of(rt)
    env = rt.env
    homes = hh.homes(env, agents) or {}
    done = []
    for name, a in sorted(agents.items()):
        owners = [str(o).lower() for o in a.get("owners") or []] if isinstance(a.get("owners"), list) else []
        mine = hh.agent_home(a) == hid or (hh.agent_home(a) is None and len(owners) == 1 and homes.get(owners[0]) == hid)
        if not mine:
            continue
        try:
            if rt.phase(name) == "Ready" and rt.up(name, load_model=False) == 0:
                done.append(name)
        except Exception as e:
            logger.warning("households: %s did not restart: %s", name, e)
    return done


def _after_addons(app: web.Application, hid: str) -> None:
    rt = _runtime(app)

    async def run() -> None:
        async with _lock(app):
            done = await asyncio.to_thread(apply_addons, rt, hid)
            logger.info("households: add-ons of %s applied (%s)", hid, ", ".join(done) or "no agent running")
    app["households_task"] = asyncio.ensure_future(run())


async def _change(request: web.Request, fn) -> Tuple[Optional[web.Response], Any]:
    """Run ``fn(data, agents, people)`` on the file and save it; a HouseholdError is the admin's message."""
    rt = _runtime(request.app)
    env = _env(request.app)

    def work():
        agents = agents_of(rt)                  # read before the lock: only the file's own read-change-write is in it
        people = _people()
        with hh.locked(env):
            data = hh.materialise(env, agents, people)
            result = fn(data, agents, people)
            hh.write(env, data)
        return result
    try:
        return None, await asyncio.to_thread(work)
    except hh.HouseholdError as e:
        return _refuse(str(e)), None


async def handle_list(request: web.Request) -> web.Response:
    app = request.app
    return web.json_response(await asyncio.to_thread(listing, _runtime(app), _env(app)))


async def handle_create(request: web.Request) -> web.Response:
    b = await _body(request)
    taken = lambda agents, people: [*agents, *people]       # noqa: E731
    bad, hid = await _change(request, lambda d, a, p: hh.create(d, b.get("name"), taken(a, p)))
    if bad:
        return bad
    _audit(request, "household_created", household=hid, name=str(b.get("name") or ""))
    return web.json_response({"id": hid, **await asyncio.to_thread(listing, _runtime(request.app), _env(request.app))},
                             status=201)


async def handle_patch(request: web.Request) -> web.Response:
    hid = request.match_info["hid"]
    b = await _body(request)

    def fn(d, a, p):
        if "name" in b:
            hh.rename(d, hid, b["name"])
        if isinstance(b.get("addons"), dict):
            hh.set_addons(d, hid, b["addons"], _env(request.app))
        hh.find(d, hid)
    bad, _ = await _change(request, fn)
    if bad:
        return bad
    _audit(request, "household_changed", household=hid, name=b.get("name"), addons=b.get("addons"))
    if isinstance(b.get("addons"), dict):
        _after_addons(request.app, hid)
    if "name" in b:
        _room_levels(request, hid)               # the household's chat is named as the household
    return web.json_response(await asyncio.to_thread(listing, _runtime(request.app), _env(request.app)))


async def handle_delete(request: web.Request) -> web.Response:
    hid = request.match_info["hid"]
    bad, _ = await _change(request, lambda d, a, p: hh.remove(d, hid, hh.homes_of(d, a)))
    if bad:
        return bad
    from gateway import house_rules
    try:                                         # a later household may get the same id: it starts with none
        await asyncio.to_thread(house_rules.save, _env(request.app), hid, "")
    except (OSError, house_rules.Invalid) as e:
        logger.warning("households: the house rules of %s were left: %s", hid, type(e).__name__)
    _audit(request, "household_deleted", household=hid)
    return web.json_response(await asyncio.to_thread(listing, _runtime(request.app), _env(request.app)))


async def handle_move(request: web.Request) -> web.Response:
    username = request.match_info["username"].lower()
    b = await _body(request)
    hid = str(b.get("household") or "")

    env = _env(request.app)

    def fn(d, a, people):
        if username not in people:
            raise hh.HouseholdError("There is no one here with that username.")
        was = (hh.homes_of(d, a) or {}).get(username)
        hh.move(d, username, hid)
        now = (hh.homes_of(d, a) or {}).get(username)
        notes = []
        # The household agent they leave: their chat id is taken out of its allowed users when it starts again
        # (households.fit_owners). One written by hand that Logos cannot tell is theirs stays: say so.
        left = hh.household_agents(a).get(was) if was and was != now else None
        if left and hh.chat_id_left(a[left], username, env):
            notes.append(f"{people[username]}’s Matrix ID could not be found in the allowed users of "
                         f"{a[left].get('display_name') or left}, so it may still answer them: take it out by hand in "
                         f"{hh.definition_file(left, env)} (matrix: allowed_users), then start that agent again.")
        # Their own agents (one person's, of no household of its own): the old household's permissions table holds
        # them no longer (below).
        own = sorted(n for n, ag in a.items() if hh.agent_home(ag) is None
                     and [str(o).lower() for o in (ag.get("owners") if isinstance(ag.get("owners"), list) else [])] == [username])
        return was, now, notes, own, people[username]
    bad, got = await _change(request, fn)
    if bad:
        return bad
    was, now, notes, own, shown = got
    _audit(request, "household_member_moved", household=hid or None, username=username)
    if was != now:
        # In the new household they are bound by its permissions table (7 Dec): what the old household's admin had
        # lowered for their agent leaves that table, with a line in its log, and the new admin starts from the
        # agent's definition. (The old table stopped binding it at the move, permission_table.homes; this is so
        # nothing of it comes back if they ever return.)
        from gateway import permission_table as pt
        user = request.get("current_user") or {}
        by = str((auth_db.get_user_by_id(user.get("sub")) or {}).get("username") or "") if user.get("sub") else ""
        for name in own:
            try:
                had = await asyncio.to_thread(pt.moved, env, name, was, now, by)
            except Exception as e:                      # the old table cannot be read: it binds them no more anyway
                logger.warning("households: what was lowered for %s in its old household was not cleared: %s", name, e)
                continue
            if had:
                notes.append(f"{shown}’s agent had {len(had)} permission{'s' if len(had) != 1 else ''} lowered "
                             "in the household they left. Those no longer apply: set what you want in Settings › "
                             "Permissions for their new household.")
    # Only when they really changed household (a move to where a household agent's owners placed them already
    # changes nobody's people).
    _after_change(request.app, restart=[h for h in (was, now) if h] if was != now else None)
    _room_levels(request)
    return web.json_response({**await asyncio.to_thread(listing, _runtime(request.app), env), "notes": notes})


async def handle_admin(request: web.Request) -> web.Response:
    """PUT /api/v2/households/{id}/admins/{username} {on}: whoever manages Logos makes a member of the household its
    household admin (docs/roles.md), or no longer."""
    hid = request.match_info["hid"]
    username = request.match_info["username"].lower()
    b = await _body(request)
    if not isinstance(b.get("on"), bool):
        return _refuse("Send on: true or false.")

    def fn(d, a, people):
        if username not in people:
            raise hh.HouseholdError("There is no one here with that username.")
        hh.set_admin(d, hid, username, b["on"], hh.homes_of(d, a))
    bad, _ = await _change(request, fn)
    if bad:
        return bad
    _audit(request, "household_admin_set" if b["on"] else "household_admin_unset", household=hid, username=username)
    _room_levels(request, hid)
    return web.json_response(await asyncio.to_thread(listing, _runtime(request.app), _env(request.app)))


async def handle_agent(request: web.Request) -> web.Response:
    """POST /api/v2/households/{id}/agent — set up (or finish setting up) this household's agent, in the
    background; the page shows the steps."""
    hid = request.match_info["hid"]
    rt = _runtime(request.app)
    if rt is None:
        return _refuse("Agents are not available on this Logos.", 409)
    env = _env(request.app)
    data = await asyncio.to_thread(hh.current, env, agents_of(rt))
    try:
        hh.find(data or {}, hid)
    except hh.HouseholdError as e:
        return _refuse(str(e), 404)
    if hid == hh.FIRST:
        return _refuse("The first household's agent is set up by hand (agents/household.yaml).")
    job = request.app.get("households_agent_job")
    if job and not job.done():
        return _refuse("A household agent is being set up already; wait for it to finish.", 409)
    name = hh.agent_name(hid)
    from gateway import household_agents as ha
    factory = request.app.get("households_agent_factory")      # tests: fake chat server and calendar

    def work():
        kw = factory() if factory else {}
        return ha.set_up(rt, env, hid, auth_db, save=lambda steps: auth_db.set_people_setup(name, steps), **kw)

    async def run():
        async with _lock(request.app):
            try:
                await asyncio.to_thread(work)
            except Exception as e:
                logger.warning("households: the agent for %s was not set up: %s", hid, e)
                auth_db.set_people_setup(name, [{"id": "definition", "label": "Its definition", "state": "failed",
                                                 "detail": str(e)[:300]}])
    auth_db.set_people_setup(name, [{"id": s, "label": ha.LABELS[s], "state": "waiting", "detail": ""} for s in ha.STEPS])
    request.app["households_agent_job"] = asyncio.ensure_future(run())
    _audit(request, "household_agent_set_up", household=hid, agent=name)
    return web.json_response({"ok": True, "agent": name}, status=202)


# ── the household's group, from a member's own chat (chat-mx.js) ────────────────────────────────────────

async def _member_levels(request: web.Request) -> Tuple[Optional[web.Response], Dict[str, Any]]:
    from gateway import household_room_power as hrp
    from gateway.dashboard_api import _user
    user = _user(request)
    rt = _runtime(request.app)
    if not user.get("username") or rt is None:
        return _refuse("Not available here.", 404), {}
    try:
        got = await asyncio.to_thread(hrp.desired, rt, request.match_info["hid"], user["username"],
                                      None, request.app.get("household_room_matrix"))
    except PermissionError:
        return _refuse("Only for the people of this household.", 403), {}
    except LookupError as e:
        return _refuse(str(e).capitalize() + ".", 404), {}
    except Exception as e:
        logger.warning("household room levels: not worked out: %s", str(e).splitlines()[0][:200] if str(e) else e)
        return _refuse("Could not work it out just now.", 503), {}
    return None, got


async def handle_room_levels(request: web.Request) -> web.Response:
    """GET /api/v2/households/{id}/room-levels: for a member of that household only. Read only: nothing is changed
    here; the member's chat compares and, if it has the power and something differs, sends the change itself."""
    refused, got = await _member_levels(request)
    return refused or web.json_response({k: got[k] for k in ("household", "room_id", "agent_id", "want")})


async def handle_room_levels_applied(request: web.Request) -> web.Response:
    """POST /api/v2/households/{id}/room-levels/applied {set: [Matrix IDs], unset: [Matrix IDs], rules: {name: level},
    invited: [Matrix IDs], removed: [Matrix IDs], renamed: bool}: a member's chat changed the group's levels, members or name. Logged by username only; only IDs Logos wanted (set) or that were at
    50 (unset) are named."""
    from gateway import household_room_power as hrp
    refused, got = await _member_levels(request)
    if refused:
        return refused
    b = await _body(request)
    ids = lambda k: [str(x) for x in (b.get(k) or [])[:50] if isinstance(x, str) and re.fullmatch(r"@[^:\s]{1,255}:[^\s]{1,255}", x)]  # noqa: E731
    want = got["want"]["users"]
    set_ = [i for i in ids("set") if i in want]
    unset = [i for i in ids("unset") if i not in want and i != got["agent_id"]]
    rules = {str(k)[:80]: int(v) for k, v in (b.get("rules") or {}).items()
             if isinstance(v, int) and not isinstance(v, bool) and re.fullmatch(r"[\w.]{1,80}", str(k))} \
        if isinstance(b.get("rules"), dict) else {}
    hid = got["household"]
    rt = _runtime(request.app)
    for u in await asyncio.to_thread(hrp.names_of, rt, set_):
        _audit(request, "household_room_admin_level_set", household=hid, username=u, level=hrp.ADMIN_LEVEL, via="chat")
    for u in await asyncio.to_thread(hrp.names_of, rt, unset):
        _audit(request, "household_room_admin_level_unset", household=hid, username=u, via="chat")
    if rules:
        _audit(request, "household_room_rules_set", household=hid, rules=rules, via="chat")
    # The household's chat's members and name (a member's chat did it): only people Logos wants in (invited) or that
    # it does not (removed; never the agent), and the name only when it is the household's.
    members = set(got["want"].get("members") or [])
    invited = [i for i in ids("invited") if i in members]
    removed = [i for i in ids("removed") if i not in members and i != got["agent_id"]] if got["want"].get("complete") else []
    for u in await asyncio.to_thread(hrp.names_of, rt, invited):
        _audit(request, "household_room_member_invited", household=hid, username=u, via="chat")
    for u in await asyncio.to_thread(hrp.names_of, rt, removed):
        _audit(request, "household_room_member_removed", household=hid, username=u, via="chat")
    renamed = b.get("renamed") is True and bool(got["want"].get("name"))
    if renamed:
        _audit(request, "household_room_renamed", household=hid, name=got["want"]["name"], via="chat")
    return web.json_response({"ok": True, "logged": len(set_) + len(unset) + (1 if rules else 0)
                              + len(invited) + len(removed) + (1 if renamed else 0)})


def register(app: web.Application) -> None:
    from gateway.auth.middleware import require_admin, require_csrf
    admin = lambda h: require_admin("households")(require_csrf(h))        # noqa: E731
    app.router.add_get(PATH, require_admin("households")(handle_list))
    app.router.add_post(PATH, admin(handle_create))
    app.router.add_put(PATH + "/people/{username}", admin(handle_move))
    app.router.add_put(PATH + "/{hid}/admins/{username}", admin(handle_admin))
    app.router.add_post(PATH + "/{hid}/agent", admin(handle_agent))
    app.router.add_get(PATH + "/{hid}/room-levels", handle_room_levels)                      # members, not admin
    app.router.add_post(PATH + "/{hid}/room-levels/applied", require_csrf(handle_room_levels_applied))
    app.router.add_patch(PATH + "/{hid}", admin(handle_patch))
    app.router.add_delete(PATH + "/{hid}", admin(handle_delete))
    from gateway import household_room_power as hrp
    app.on_startup.append(hrp.on_startup)      # each household's group: its household admins' levels
