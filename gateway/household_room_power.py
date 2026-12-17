"""Household admins can remove people from their household's group chat (4 Dec, docs/matrix-chat.md).

Each household's group chat (its household agent's ``matrix.home_room``) was made by that agent, which holds
power level 100 there; everyone else has 0, so nobody but the agent could remove anyone. Here the agent gives
the household's admins (docs/roles.md: those listed with the household, and whoever manages Logos when they
are in it) level :data:`ADMIN_LEVEL` (50) in that room, and makes sure the room's rules ask no more than that
to remove (``kick``) or invite someone, and more than that for everything else that was the agent's alone
(banning, removing other people's messages, changing the room's settings): those go to the agent's own level.
So a household admin can remove a person but never the agent (above them) nor another household admin
(the same level), and cannot change the room.

Kept in sync by :func:`reconcile`: idempotent, run at gateway start and after each change of who is a
household admin, who manages Logos, or who is in which household, and when a household's group is made.
Someone at exactly :data:`ADMIN_LEVEL` who should no longer be is put back to the room's default; any
other level (the agent's own included) is never touched. Each change is in the audit log, by username only.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

#: What a household admin gets in their household's group: enough to remove (kick) and invite.
ADMIN_LEVEL = 50
#: The Matrix defaults when the room's power levels leave a rule out.
DEFAULTS = {"kick": 50, "ban": 50, "redact": 50, "invite": 0, "state_default": 50, "events_default": 0,
            "users_default": 0}
#: The rules a household admin should meet (at most ADMIN_LEVEL) and those kept above them.
ALLOWED = ("kick", "invite")
KEPT_ABOVE = ("ban", "redact", "state_default")
TYPE = "m.room.power_levels"
#: The room state event that says a group's agents follow it (docs/matrix-chat.md, "Agents follow this group"): the one
#: setting a household admin may change besides removing and inviting, so its rule asks ADMIN_LEVEL, not the agent's own.
FOLLOW_TYPE = "org.logos.agents_follow"
#: Room versions where the room's creators outrank everyone and are not listed in ``users`` (MSC4289).
CREATORS_UNLISTED = {"12"}


def _num(v: Any, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def plan(content: Mapping[str, Any], agent_id: str, want: Iterable[str], agent_is_creator: bool = False
         ) -> Tuple[Dict[str, Any], List[str], List[str], Dict[str, int]]:
    """The room's power levels as they should be. ``want``: the Matrix IDs that should be household admins here.

    Returns ``(new content, ids raised to ADMIN_LEVEL, ids put back to the default, rules changed)``; the new
    content equals the old when nothing is to change. The agent's own entry is never changed, and nothing is
    done when the agent could not do it (its level not above ADMIN_LEVEL)."""
    new: Dict[str, Any] = {k: (dict(v) if isinstance(v, dict) else v) for k, v in (content or {}).items()}
    users: Dict[str, Any] = dict(new.get("users") or {})
    default = _num(new.get("users_default"), 0)
    top = 10 ** 9 if agent_is_creator else _num(users.get(agent_id), default)
    if top <= ADMIN_LEVEL:
        return dict(content or {}), [], [], {}
    keep = min(top, 100)                    # the agent's own level for what stays the agent's (100 at most)
    want = {w for w in want if w and w != agent_id}
    added = sorted(u for u in want if _num(users.get(u), default) < ADMIN_LEVEL)
    removed = sorted(u for u, lvl in users.items()
                     if u != agent_id and u not in want and _num(lvl, default) == ADMIN_LEVEL)
    for u in added:
        users[u] = ADMIN_LEVEL
    for u in removed:
        users.pop(u, None)
    rules: Dict[str, int] = {}
    for k in ALLOWED:
        if _num(new.get(k), DEFAULTS[k]) > ADMIN_LEVEL:
            rules[k] = ADMIN_LEVEL
    for k in KEPT_ABOVE:
        if _num(new.get(k), DEFAULTS[k]) <= ADMIN_LEVEL:
            rules[k] = keep
    new.update(rules)
    events = dict(new.get("events") or {})
    raised = {e: keep for e, lvl in events.items() if e != FOLLOW_TYPE and 0 < _num(lvl, 0) <= ADMIN_LEVEL}
    if _num(events.get(FOLLOW_TYPE), 10 ** 9) != ADMIN_LEVEL:
        raised[FOLLOW_TYPE] = ADMIN_LEVEL
    if raised:
        events.update(raised)
        new["events"] = events
        rules.update({f"events.{e}": lvl for e, lvl in raised.items()})
    if added or removed:
        new["users"] = users
    return new, added, removed, rules


# ── the household's people and their chat names ──────────────────────────────────────────────────

def accounts() -> Tuple[List[str], List[str]]:
    """``(whoever manages Logos, everyone who can sign in)``, as usernames. Someone removed or only invited is in
    neither: they get no level (and lose one they had)."""
    import gateway.auth.db as auth_db
    from gateway.auth import rbac
    rows, _ = auth_db.list_users(page=1, limit=1000)
    active = [r for r in rows if r.get("username") and r.get("status") in (None, "active")]
    return (sorted(str(r["username"]).lower() for r in active if rbac.is_logos_admin(r)),
            sorted(str(r["username"]).lower() for r in active))


def wanted(data: Optional[Mapping[str, Any]], homes: Optional[Mapping[str, str]], hid: str,
           managers: Iterable[str], active: Optional[Iterable[str]] = None) -> List[str]:
    """Usernames who should be household admins in ``hid``'s group: its listed admins still in it, and whoever
    manages Logos when they are in it; of those, only people who can sign in (``active``, when given)."""
    from gateway import households as hh
    members = set(hh.members(homes, hid))
    if active is not None:
        members &= {a.lower() for a in active}
    return sorted((set(hh.admins_of(data, hid)) | {m.lower() for m in managers}) & members)


def chat_id(matrix: Any, ids: Mapping[str, str], username: str) -> str:
    """A person's Matrix ID: the one their definition says (People › Add a person), else their username on
    the household's server when that account exists (people set up by hand). "" when none."""
    if ids.get(username):
        return ids[username]
    try:
        return "" if matrix.available(username) else matrix.user_id(username)
    except Exception:
        return ""


def admin_ids(matrix: Any, ids: Mapping[str, str], admins: Iterable[str]) -> Dict[str, str]:
    """``{username: Matrix ID}`` of the household admins who have a chat account."""
    return {u: cid for u in admins if (cid := chat_id(matrix, ids, u))}


#: What the room's rules should be, as told to a person's own chat (:func:`desired`): it applies them as :func:`plan`
#: does, where the household agent cannot (a group a person made, room version 12: the creator outranks all).
RULES = {"admin_level": ADMIN_LEVEL, "at_most": {k: ADMIN_LEVEL for k in ALLOWED}, "kept_above": list(KEPT_ABOVE),
         "events": "raised", "events_at": {FOLLOW_TYPE: ADMIN_LEVEL}, "defaults": dict(DEFAULTS)}


def desired(runtime: Any, hid: str, username: str, env: Optional[Mapping[str, str]] = None, matrix: Any = None,
            who: Optional[Tuple[Iterable[str], Iterable[str]]] = None) -> Dict[str, Any]:
    """Blocking, read only. What Logos wants in household ``hid``'s group, for the chat of ``username`` (a member of
    that household: else :class:`PermissionError`) to apply with its own login when it has the power there and the
    household agent has not (gateway/households_api.py, GET …/room-levels; chat-mx.js). The same people as
    :func:`reconcile` gives :data:`ADMIN_LEVEL`. ``LookupError``: no such household, or it has no group chat.

    ``{household, room_id, agent_id, want: {users: {Matrix ID: 50}, rules}, missing: [usernames without a chat
    account]}``."""
    from gateway import households as hh
    from gateway import matrix_host as mh
    env = env if env is not None else runtime.env
    agents: Dict[str, dict] = {}
    for n in runtime.defined():
        try:
            agents[n] = runtime.load(n)
        except Exception:
            continue
    data = hh.current(env, agents)
    homes = hh.homes_of(data, agents)
    if not username or (homes or {}).get(str(username).lower()) != hid:
        raise PermissionError("only for the people of this household")
    if not any(isinstance(h, dict) and h.get("id") == hid for h in (data or {}).get("households") or []):
        raise LookupError("no such household")
    name = next((h.get("agent") for h in data["households"] if h.get("id") == hid), None) \
        or hh.household_agents(agents).get(hid)
    agent = agents.get(name or "")
    room = ((agent or {}).get("matrix") or {}).get("home_room")
    if not agent or not room or not mh.uses_matrix(agent):
        raise LookupError("this household has no group chat")
    if matrix is None:
        matrix = mh.MatrixHost(runtime)
    managers, active = accounts() if who is None else (list(who[0]), list(who[1]))
    admins = wanted(data, homes, hid, managers, active)
    people = admin_ids(matrix, hh.person_matrix_ids(env), admins)
    agent_id = matrix.user_id(f"{name}-agent")
    return {"household": hid, "room_id": str(room), "agent_id": agent_id,
            "want": {"users": {cid: ADMIN_LEVEL for cid in people.values() if cid != agent_id}, "rules": RULES},
            "missing": [u for u in admins if u not in people]}


def names_of(runtime: Any, ids_: Iterable[str], env: Optional[Mapping[str, str]] = None) -> List[str]:
    """Usernames for Matrix IDs (for the audit log: never an ID): a person's from People, else the ID's local part."""
    from gateway import households as hh
    env = env if env is not None else runtime.env
    by_id = {v: k for k, v in hh.person_matrix_ids(env).items()}
    return [by_id.get(i) or i.lstrip("@").split(":", 1)[0].lower() for i in ids_]


# ── doing it ────────────────────────────────────────────────────────────────────────────────

def apply_room(matrix: Any, token: str, agent_id: str, room: str, people: Mapping[str, str],
               names: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """Make one room's levels right. ``people``: ``{username: Matrix ID}`` of who should be household admins.
    ``names``: ``{Matrix ID: username}`` of others, for saying whose level went back (else the ID's local part).
    Returns ``{"set": [usernames], "unset": [usernames], "rules": {...}, "changed": bool}``."""
    content = matrix.room_state(token, room, TYPE)
    if not isinstance(content, dict) or content.get("errcode"):
        raise RuntimeError(f"could not read the room's power levels ({(content or {}).get('errcode') or 'no answer'})")
    event = matrix.create_event(token, room) or {}
    create = event.get("content") or {}
    # Where creators are not listed (room version 12), whoever made the room, and its additional creators, outrank
    # everyone. The household agent may not be that: a group made by a person has the agent at the default level.
    creator = str(create.get("room_version") or "1") in CREATORS_UNLISTED and (
        event.get("sender") == agent_id or agent_id in (create.get("additional_creators") or []))
    users_now = content.get("users") or {}
    if not creator and _num(users_now.get(agent_id), _num(content.get("users_default"), 0)) <= ADMIN_LEVEL:
        return {"set": [], "unset": [], "rules": {}, "changed": False, "state": "agent has no power here",
                "agent_level": users_now.get(agent_id, _num(content.get("users_default"), 0)), "levels": {}}
    new, added, removed, rules = plan(content, agent_id, people.values(), agent_is_creator=bool(creator))
    by_id = {**(names or {}), **{v: k for k, v in people.items()}}
    name = lambda u: by_id.get(u) or u.lstrip("@").split(":", 1)[0]          # noqa: E731
    users = new.get("users") or {}
    out = {"set": [name(u) for u in added], "unset": [name(u) for u in removed], "rules": rules,
           "changed": new != content,
           # what the room says now, by name: the agent's own level apart ("creator" where creators are unlisted)
           "agent_level": "creator" if creator and agent_id not in users else users.get(agent_id),
           "levels": {name(u): lvl for u, lvl in sorted(users.items()) if u != agent_id},
           "kick": new.get("kick", DEFAULTS["kick"]), "invite": new.get("invite", DEFAULTS["invite"])}
    if new != content:
        done = matrix.set_room_state(token, room, TYPE, new)
        if isinstance(done, dict) and done.get("errcode"):
            raise RuntimeError(f"the server refused the new power levels ({done.get('errcode')})")
    return out


def reconcile(runtime: Any, env: Optional[Mapping[str, str]] = None, matrix: Any = None,
              who: Optional[Tuple[Iterable[str], Iterable[str]]] = None, only: Optional[str] = None,
              login: Optional[Callable[[str], Tuple[str, str]]] = None,
              audit: Optional[Callable[..., None]] = None, by: Optional[str] = None) -> List[Dict[str, Any]]:
    """Blocking. Each household's group chat (or only household ``only``): its household admins at
    :data:`ADMIN_LEVEL`, nobody else at it. Safe to run again: nothing changes when all is right. Returns what
    was found per household (usernames only, no room or chat IDs). ``who``: ``(whoever manages Logos, everyone
    who can sign in)`` (default: :func:`accounts`)."""
    from gateway import households as hh
    from gateway import matrix_host as mh
    env = env if env is not None else runtime.env
    agents: Dict[str, dict] = {}
    for n in runtime.defined():
        try:
            agents[n] = runtime.load(n)
        except Exception:
            continue
    data = hh.current(env, agents)
    if data is None:
        return []
    homes = hh.homes_of(data, agents)
    by_hid = hh.household_agents(agents)
    if matrix is None:
        matrix = mh.MatrixHost(runtime)
        matrix.settings()                       # no chat server here: nothing to do (raises)
    managers, active = accounts() if who is None else (list(who[0]), list(who[1]))
    login = login or (lambda name: mh.agent_matrix_login(runtime, name))
    ids = hh.person_matrix_ids(env)
    report: List[Dict[str, Any]] = []
    for h in data.get("households") or []:
        hid = h.get("id") if isinstance(h, dict) else None
        if not hid or (only and hid != only):
            continue
        name = h.get("agent") or by_hid.get(hid)
        agent = agents.get(name or "")
        room = ((agent or {}).get("matrix") or {}).get("home_room")
        entry: Dict[str, Any] = {"household": hid, "admins": wanted(data, homes, hid, managers, active)}
        if not agent or not room or not mh.uses_matrix(agent):
            report.append({**entry, "state": "no group chat"})
            continue
        try:
            agent_id, token = login(name)
            if not token:
                raise RuntimeError("the household agent has no chat login")
            people = admin_ids(matrix, ids, entry["admins"])
            res = apply_room(matrix, token, agent_id, str(room), people, {v: k for k, v in ids.items()})
            entry.update(res, state=res.get("state") or ("changed" if res["changed"] else "ok"),
                         missing=[u for u in entry["admins"] if u not in people])
            if audit and res["changed"]:
                for u in res["set"]:
                    audit(by, "household_room_admin_level_set", household=hid, username=u, level=ADMIN_LEVEL)
                for u in res["unset"]:
                    audit(by, "household_room_admin_level_unset", household=hid, username=u)
                if res["rules"]:
                    audit(by, "household_room_rules_set", household=hid, rules=res["rules"])
        except Exception as e:
            logger.warning("household room levels: %s not updated: %s", hid, str(e).splitlines()[0][:200] if str(e) else e)
            entry.update(state="failed", detail=str(e).splitlines()[0][:200] if str(e) else type(e).__name__)
        report.append(entry)
    return report


def audit_log(by: Optional[str], action: str, household: str, **meta: Any) -> None:
    import gateway.auth.db as auth_db
    try:
        auth_db.write_audit_log(by, action, target_type="household", target_id=household, metadata=meta or None)
    except Exception:
        pass


def reconcile_quietly(runtime: Any, only: Optional[str] = None, by: Optional[str] = None) -> str:
    """Blocking, never raises: :func:`reconcile` with the audit log, said in one line for the log."""
    if runtime is None:
        return "no agents here"
    try:
        report = reconcile(runtime, only=only, audit=audit_log, by=by)
    except Exception as e:
        return f"skipped ({str(e).splitlines()[0][:160] if str(e) else type(e).__name__})"
    return "; ".join(f"{r['household']}: {r['state']}" for r in report) or "no households"


def schedule(app: Any, only: Optional[str] = None, by: Optional[str] = None) -> None:
    """From a handler: bring the household groups' levels up to date in the background."""
    import asyncio
    from gateway import agent_chat
    rt = agent_chat.runtime_of(app.get("sandbox_backend"))
    if rt is None:
        return
    fn = app.get("household_room_power") or reconcile_quietly      # tests put a fake here

    async def run() -> None:
        done = await asyncio.to_thread(fn, rt, only, by)
        logger.info("household room levels: %s", done)
    app["household_room_power_task"] = asyncio.ensure_future(run())


async def on_startup(app: Any) -> None:
    """At gateway start, once the chat server has had a moment: make every household's group right."""
    import asyncio

    async def later() -> None:
        await asyncio.sleep(30)
        schedule(app)
    app["household_room_power_boot"] = asyncio.ensure_future(later())

    async def stop(_app: Any) -> None:
        app["household_room_power_boot"].cancel()
    app.on_cleanup.append(stop)


__all__ = ["ADMIN_LEVEL", "plan", "apply_room", "reconcile", "reconcile_quietly", "schedule", "on_startup",
           "chat_id", "wanted", "accounts", "admin_ids", "desired", "names_of", "RULES"]
