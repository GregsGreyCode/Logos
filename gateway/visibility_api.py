"""Settings › Who can see what (4 Dec): ``GET /api/v2/me/visibility``, the signed-in person's own setup, put together
from what Logos already keeps, so the page can say what others can see about *them* (gateway/ui/who-sees-what.js).

Only the person's own facts: their agents and whom they share them with, whether their email is connected, their voice
print's state, their own further calendars and with whom each is shared, whether they use Claude Advisor, how their
phone alerts are set, the people of their household and who manages Logos. Never anyone else's email, calendar,
voice print or chats. Each part that cannot be read just now is ``None``; the page then speaks in general terms.

``columns`` / ``rows`` (gateway/visibility_facts.py): the table of who can see what about you, each cell backed by the
code; the cells a setting decides are worked out from the configuration in force by gateway/visibility_live.py (the
functions that enforce it), with ``source: "settings"`` and a ``link``; ``others_agents``: the names of the agents of the other people of your household, for that column's heading.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Mapping, Optional

from aiohttp import web

import gateway.auth.db as auth_db
from gateway.auth import rbac
from gateway import agent_chat
from gateway import visibility_live
from gateway.visibility_facts import COLUMNS, named, page_rows

logger = logging.getLogger(__name__)

CALENDAR_WAIT_S = 6.0           # the calendar is asked through docker; the page draws without it after this


def _me(request: web.Request) -> Dict[str, str]:
    from gateway.dashboard_api import _user
    return _user(request)


def _active() -> List[dict]:
    users, _ = auth_db.list_users(page=1, limit=100)
    return [u for u in users if u.get("status") in (None, "active")]


def _names() -> Dict[str, str]:
    return {u["username"]: u.get("display_name") or u["username"] for u in _active()}


def _logos_admins() -> List[str]:
    """Whoever manages Logos, by username (the admin role: gateway/auth/rbac.py is_logos_admin)."""
    return sorted(u["username"] for u in _active() if rbac.is_logos_admin(u))


def _speaker_private(me: Mapping[str, Any]) -> Optional[bool]:
    """Your Settings › Speaker › "Private requests go to my chat with Home" (gateway/speaker_private.py); None: not known."""
    try:
        from gateway import speaker_private
        from gateway.dashboard_api import prefs_of
        return speaker_private.wanted(prefs_of(str(me["id"]))) if me.get("id") else None
    except Exception:
        return None


def home_name(setup: Any, defs: Mapping[str, Mapping[str, Any]]) -> str:
    """The display name of your household's agent ("" when there is none)."""
    try:
        if setup is not None:
            n = setup.home()
            return setup.label(n) if n else ""
    except Exception:
        pass
    return next((str(a.get("display_name") or n) for n, a in sorted(defs.items()) if a.get("role") == "household"), "")


def gather(runtime: Any, me: Mapping[str, str], names: Mapping[str, str], admins: List[str],
           logos_admins: Optional[List[str]] = None, energy_on: Optional[bool] = None) -> Dict[str, Any]:
    """Everything but the calendar, blocking. ``runtime`` None: only what the accounts say. ``logos_admins``: whoever
    manages Logos, by username; ``energy_on``: your energy budget's switch (None: not known)."""
    username = me["username"]
    who = lambda u: names.get(u, u)                                      # noqa: E731
    manages = rbac.is_admin(me)
    out: Dict[str, Any] = {
        "me": {"username": username, "display_name": me.get("display_name") or username, "is_admin": manages},
        "admins": admins, "you_manage": manages,
        # the table; an admin cell whose capability the registry (gateway/auth/rbac.py ADMIN) no longer has is "—"
        "columns": COLUMNS, "rows": page_rows({n: c.scope for n, c in rbac.ADMIN.items()}),
        # your household's own household admins (households.py admins_of), by name; whoever manages Logos is one too
        "household_admins": [], "you_household_admin": False,
        "agents": None, "others_agents": None, "household": None, "email": None, "voice": None, "advisor": None, "alerts": None, "calendar": None,
    }
    # The agents you use, from the same rule as everywhere: agent_chat.may_use.
    defs: Dict[str, dict] = {}
    shown: Dict[str, Any] = {}
    if runtime is not None:
        try:
            shown = agent_chat.sync_definitions(runtime, auth_db)
            defs = {n: runtime.load(n) for n in shown}
            rows = []
            for n, owners in sorted(shown.items()):
                if not agent_chat.may_use(owners, username):
                    continue
                a = defs[n]
                rows.append({"name": n, "display_name": str(a.get("display_name") or n),
                             "household": a.get("role") == "household",
                             "own": owners == [username.lower()] and a.get("role") not in ("household", "test"),
                             "shared_with": [who(o) for o in (owners or []) if o != username.lower()] if owners is not None else None})
            out["agents"] = rows
        except Exception as e:
            logger.info("visibility: the agents could not be read (%s)", type(e).__name__)
    # Your household and the others in it (households.py: an admin's choice, else the household agent's owners).
    if defs:
        try:
            from gateway import households as hh
            data = hh.current(runtime.env, defs)
            homes = hh.homes_of(data, defs)
            if homes is None:
                out["household"] = {"name": "", "others": sorted(who(u) for u in names if u != username), "walls": False}
            elif homes.get(username.lower()):
                # Who is where is kept in lowercase (7 Dec: an account kept as "Greg" was told it was in no
                # household, behind the walls).
                low = {str(u).lower(): d for u, d in names.items()}
                hid = homes[username.lower()]
                h = next((x for x in (data or {}).get("households") or [] if x.get("id") == hid), {})
                out["household"] = {"name": str(h.get("name") or ""), "walls": True,
                                    "others": sorted(low[u] for u in hh.members(homes, hid) if u != username.lower() and u in low)}
                admins = hh.admins_of(data, hid)
                out["household_admins"] = [low[u] for u in admins if u in low]
                out["you_household_admin"] = username.lower() in admins
            else:
                out["household"] = {"name": "", "others": [], "walls": True}
            # The other people's own agents (one owner, not Home), by name: the "Their agents" column's heading.
            others = set(out["household"]["others"])
            out["others_agents"] = sorted(str(a.get("display_name") or n) for n, a in defs.items()
                                          if a.get("role") not in ("household", "test") and len(shown.get(n) or []) == 1
                                          and shown[n][0] != username.lower() and who(shown[n][0]) in others)
        except Exception as e:
            logger.info("visibility: the household could not be read (%s)", type(e).__name__)
    # Your email: how many mailboxes, of which kinds (your own data; the addresses stay on Settings › Email).
    try:
        from gateway import mail_host
        env = getattr(runtime, "env", None) or {}
        boxes = mail_host.boxes_of(env, username) if env else []
        reader = next((str(a.get("display_name") or n) for n, a in defs.items()
                       if mail_host.uses_mail(a) and mail_host.person_of(a) == username), "")
        out["email"] = {"mailboxes": len(boxes), "kinds": sorted({str(b.get("kind") or "") for b in boxes} - {""}),
                        "drafts": sum(1 for b in boxes if b.get("drafts") is True), "agent": reader}
    except Exception as e:
        logger.info("visibility: the mailboxes could not be read (%s)", type(e).__name__)
    # Your voice print: whether there is one, and its state (voice_id.py; everyone signed in sees names and states).
    try:
        from gateway import voice_id
        mine = voice_id.load_prints().get(username)
        out["voice"] = {"enrolled": mine is not None, "state": getattr(mine, "state", None) if mine is not None else None}
    except Exception as e:
        logger.info("visibility: the voice print could not be read (%s)", type(e).__name__)
    # The configuration in force: every agent as `logos-agent up` loads it, who uses each (may_use's owners), the
    # households, the calendars people added, the permissions tables. The cells it decides are worked out from it.
    setup = None
    if defs:
        try:
            every = {}
            for n in runtime.defined():
                try:
                    every[n] = defs[n] if n in defs else runtime.load(n)
                except Exception:
                    continue
            setup = visibility_live.Setup(username, every, {**{n: every[n].get("owners") for n in every}, **shown},
                                          runtime.env, names, logos_admins or [], energy_on, _speaker_private(me))
            out["rows"] = visibility_live.apply(out["rows"], visibility_live.live_cells(setup))
        except Exception as e:
            logger.info("visibility: the configuration could not be read (%s)", type(e).__name__)
    # The household agent by its own name (its display name, read now: a rename shows at the next load).
    out.update(named(out["columns"], out["rows"], home_name(setup, defs)))
    # Claude Advisor: whether one of your agents may ask it for you (advisor_host.uses_advisor, person == you, and its
    # "Ask Claude" not at No access in Settings › Permissions).
    try:
        from gateway import advisor_host
        out["advisor"] = {"on": visibility_live.advisor_on(setup) if setup is not None else
                          any(advisor_host.uses_advisor(a) and advisor_host.person_of(a) == username for a in defs.values())}
    except Exception as e:
        logger.info("visibility: the advisor could not be read (%s)", type(e).__name__)
    # Phone alerts: private ("Nothing but New message") or not (push.alerts_private).
    try:
        from gateway import push
        out["alerts"] = {"private": push.alerts_private(username)}
    except Exception as e:
        logger.info("visibility: the alert choice could not be read (%s)", type(e).__name__)
    return out


def calendar_part(runtime: Any, username: str, names: Mapping[str, str]) -> Optional[Dict[str, Any]]:
    """Your own further calendars and those shared with you, with whom (home.calendar_types: the Calendar screen's
    own answer, for you). None: it could not be asked; ``has`` False: you have no calendar here."""
    from gateway import home
    got = home.calendar_types(runtime, username)
    if got.get("error") == "no_calendar":
        return {"has": False, "mine": [], "shared_with_you": []}
    if got.get("error"):
        return None
    who = lambda u: names.get(u, u)                                      # noqa: E731
    mine, theirs = [], []
    for t in got.get("types") or []:
        if t.get("mine"):
            mine.append({"name": t.get("name"), "shared_with": [who(p) for p in t.get("shared_with") or [] if p != username],
                         "agents_too": [who(p) for p in t.get("agents_too") or [] if p != username]})
        else:
            theirs.append({"name": t.get("name"), "owner": who(t.get("owner") or "")})
    return {"has": True, "mine": mine, "shared_with_you": theirs}


def energy_on(runtime: Any, username: str) -> Optional[bool]:
    """Your energy budget's switch, asked of the calendar service with your own key (home.energy_call, as Settings ›
    Calendar asks it); None when it cannot be asked."""
    try:
        from gateway import home
        got = home.energy_call(runtime, username, "energy_settings", {})
    except Exception:
        return None
    return None if got.get("error") or "on" not in got else bool(got["on"])


async def handle(request: web.Request) -> web.Response:
    """GET /api/v2/me/visibility — the signed-in person's own setup, for Settings › Who can see what."""
    me = _me(request)
    if not me.get("username"):
        raise web.HTTPUnauthorized(text='{"error":"unauthorized"}', content_type="application/json")
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    from gateway.dashboard_api import _admin_names
    names = await asyncio.to_thread(_names)
    admins = await asyncio.to_thread(_admin_names)
    managers = await asyncio.to_thread(_logos_admins)
    calendar, energy = None, None
    if runtime is not None:
        cal = asyncio.to_thread(calendar_part, runtime, me["username"], names)
        en = asyncio.to_thread(energy_on, runtime, me["username"])
        got = await asyncio.gather(asyncio.wait_for(cal, CALENDAR_WAIT_S), asyncio.wait_for(en, CALENDAR_WAIT_S),
                                   return_exceptions=True)
        if isinstance(got[0], Exception):
            logger.info("visibility: the calendars could not be read (%s)", type(got[0]).__name__)
        else:
            calendar = got[0]
        energy = None if isinstance(got[1], Exception) else got[1]
    out = await asyncio.to_thread(gather, runtime, me, names, admins, managers, energy)
    out["calendar"] = calendar
    return web.json_response(out, headers={"Cache-Control": "no-store"})


def register(app: Any) -> None:
    app.router.add_get("/api/v2/me/visibility", handle)
