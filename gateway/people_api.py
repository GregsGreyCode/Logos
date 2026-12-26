"""The People screen's endpoints (backlog F38, docs/people.md): add a person by invitation, their page
(what was set up, who can see what), removing and restoring them, and the list of admin actions.

Admin only, with the CSRF check, except two things the invited person uses before they have an
account: ``/invite`` (the page) and ``/auth/invite/{check,accept}``. Those carry the invitation's
secret in a JSON body (never in an address, so it is not in any log or Referer) and are rate limited.
The blocking work is in :mod:`gateway.people`; here it runs off the event loop, one job at a time.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from aiohttp import web

import gateway.auth.db as auth_db
from gateway import agent_chat
from gateway import people as pp
from gateway.auth import rbac
from gateway.auth.middleware import check_rate_limit, require_admin, require_csrf
from gateway.auth.password import hash_password, verify_password
from gateway import account_notices
from gateway.auth.tokens import REFRESH_TOKEN_TTL, issue_access_token, issue_refresh_token, set_auth_cookies

logger = logging.getLogger(__name__)

JSON_ONLY = "application/json"
PURGE_EVERY_S = 3600


def _runtime(request_or_app: Any):
    app = request_or_app.app if isinstance(request_or_app, web.Request) else request_or_app
    return agent_chat.runtime_of(app.get("sandbox_backend"))


def _people(request_or_app: Any) -> Optional[pp.People]:
    app = request_or_app.app if isinstance(request_or_app, web.Request) else request_or_app
    if app.get("people_factory"):                    # tests
        return app["people_factory"]()
    rt = _runtime(app)
    return pp.People(rt, auth_db, log=logger.info) if rt is not None else None


def _me(request: web.Request) -> Dict[str, str]:
    from gateway.dashboard_api import _user
    return _user(request)


PUBLIC_URL_ENV = "LOGOS_PUBLIC_URL"


def public_address(env: Optional[Mapping[str, str]] = None) -> str:
    """The address people open Logos on, for the links handed to them (13 Dec: an invitation made through an SSH tunnel
    was http://localhost:18091/invite#…): ``LOGOS_PUBLIC_URL``, else the first https address in
    ``LOGOS_PASSKEY_ORIGINS``; "" when neither says (the page then uses its own address, and warns about a local one)."""
    env = os.environ if env is None else env
    found = [str(env.get(PUBLIC_URL_ENV) or "").strip()]
    found += [o.strip() for o in str(env.get("LOGOS_PASSKEY_ORIGINS") or "").split(",") if o.strip().startswith("https://")]
    for url in found:
        if url.startswith(("https://", "http://")) and "#" not in url and "?" not in url and " " not in url:
            return url.rstrip("/")
    return ""


def _refuse(message: str, status: int = 400, error: str = "refused") -> web.Response:
    return web.json_response({"error": error, "message": message}, status=status)


async def _body(request: web.Request) -> Dict[str, Any]:
    if request.content_type != JSON_ONLY:
        raise web.HTTPUnsupportedMediaType(text='{"error":"json_only"}', content_type=JSON_ONLY)
    try:
        body = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text='{"error":"invalid_json"}', content_type=JSON_ONLY)
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text='{"error":"invalid_json"}', content_type=JSON_ONLY)
    return body


def _lock(app: web.Application) -> asyncio.Lock:
    if "people_lock" not in app:
        app["people_lock"] = asyncio.Lock()
    return app["people_lock"]


def _busy(app: web.Application, username: str) -> Optional[str]:
    job = (app.get("people_jobs") or {}).get(username)
    return job[0] if job and not job[1].done() else None


def _start(app: web.Application, username: str, kind: str, fn) -> None:
    """Run ``fn`` (blocking) in the background, after any other People job (they share the services)."""
    jobs = app.setdefault("people_jobs", {})

    async def run():
        async with _lock(app):
            try:
                result = await asyncio.to_thread(fn)
                logger.info("people: %s for %s done", kind, username)
                return result
            except Exception as e:                  # the page shows the steps; the log the reason
                logger.warning("people: %s for %s failed: %s", kind, username, pp._plain(e))
    jobs[username] = (kind, asyncio.ensure_future(run()))


def _audit(request: web.Request, action: str, target: Optional[dict] = None, **meta: Any) -> None:
    by = (request.get("current_user") or {}).get("sub")
    auth_db.write_audit_log(by, action, target_type="user" if target else None,
                            target_id=target["id"] if target else None,
                            metadata={k: v for k, v in meta.items() if v is not None} or None,
                            ip_address=request.remote)


def _expiry(days: Any) -> int:
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = pp.DEFAULT_INVITE_DAYS
    if days not in pp.INVITE_DAYS:
        days = pp.DEFAULT_INVITE_DAYS
    return int(time.time()) + days * 86400


def _state(user: Mapping[str, Any], invite: Optional[Mapping[str, Any]], grave: Optional[Mapping[str, Any]],
           steps: list, busy: Optional[str]) -> str:
    if busy == "remove":
        return "removing"
    if grave or user.get("status") == "suspended":
        return "removed"
    if user.get("status") == "pending":
        if invite and not invite.get("used_at") and not invite.get("revoked_at") and invite["expires_at"] > time.time():
            return "invited"
        return "invite_expired"
    if busy or any(s.get("state") in ("running", "waiting") for s in steps):
        return "setting_up"
    if any(s.get("state") == "failed" for s in steps):
        return "needs_attention"
    return "active"


# ── the list ───────────────────────────────────────────────────────────────────────────────────

def _homes(runtime: Any, agents: Mapping[str, Any]) -> Optional[Dict[str, str]]:
    """Blocking: ``{person: household}`` (None: no households, everyone together)."""
    from gateway import households as hh
    return hh.homes(runtime.env if runtime is not None else os.environ, agents)


def _household_admin_names(runtime: Any) -> Dict[str, List[str]]:
    """Blocking: ``{username: [household name, ...]}`` for the household admins (docs/roles.md), to say so by their name."""
    from gateway import households as hh
    data = hh.read(runtime.env if runtime is not None else os.environ)
    out: Dict[str, List[str]] = {}
    for h in (data or {}).get("households") or []:
        if isinstance(h, dict) and h.get("id"):
            for u in hh.admins_of(data, h["id"]):
                out.setdefault(u, []).append(str(h.get("name") or h["id"]))
    return out


async def handle_people(request: web.Request) -> web.Response:
    """GET /api/v2/people — the People screen (4 Dec: never for a plain member, who gets the names they need from
    GET /api/v2/me/people): who can sign in and which agents each person can use. Whoever manages Logos sees everyone,
    the people invited and removed, and what this Logos can set up for a new person; a household admin
    (``people_view``) the people of their own households and those households' agents, nothing else."""
    me = _me(request)
    is_admin = rbac.is_admin(me, "people")          # whoever manages Logos: invite, remove, restore
    runtime = _runtime(request)
    shown: Dict[str, Any] = {}
    names: Dict[str, str] = {}
    defs: Dict[str, Any] = {}
    if runtime is not None:
        shown = await asyncio.to_thread(agent_chat.sync_definitions, runtime, auth_db)
        for name in shown:
            defs[name] = await asyncio.to_thread(runtime.load, name)
            names[name] = str(defs[name].get("display_name") or name)
    users, _total = auth_db.list_users(page=1, limit=100)
    scope = rbac.admin_households(me)               # None: every household (whoever manages Logos)
    if scope is not None:
        from gateway import households as hh
        homes = await asyncio.to_thread(_homes, runtime, defs) or {}
        users = [u for u in users if homes.get(str(u["username"]).lower()) in scope]
        shown = {n: o for n, o in shown.items() if hh.agent_household(defs.get(n), homes) in scope}
    hh_admin = await asyncio.to_thread(_household_admin_names, runtime)
    graves = {}
    if is_admin and runtime is not None:
        graves = {g["username"]: g for g in pp.Graveyard(runtime.env).list()}
    people, invited, removed = [], [], []
    for u in users:
        active = u.get("status") in (None, "active")
        if not active and not is_admin:
            continue
        name = u.get("display_name") or u["username"]
        if not active:
            invite = auth_db.latest_invite(u["id"])
            state = _state(u, invite, graves.get(u["username"]), [], _busy(request.app, u["username"]))
            if u.get("status") == "pending":
                invited.append({"username": u["username"], "display_name": name, "state": state,
                                "invite_expires": invite["expires_at"] if invite else None})
            else:
                grave = graves.get(u["username"]) or {}
                removed.append({"username": u["username"], "display_name": name, "state": state,
                                "delete_after": grave.get("delete_after")})
            continue
        row = {
            "username": u["username"], "display_name": name,
            "is_admin": rbac.is_admin(u), "is_you": u["id"] == me["id"],
            "household_admin": hh_admin.get(str(u["username"]).lower(), []),
            "signed_in_before": bool(u.get("last_login")),
            "agents": {n: agent_chat.may_use(owners, u["username"]) for n, owners in shown.items()},
        }
        if is_admin:
            row["state"] = _state(u, None, None, auth_db.get_people_setup(u["username"]), _busy(request.app, u["username"]))
        people.append(row)
    people.sort(key=lambda p: (not p["is_you"], p["display_name"].lower()))
    from gateway.agent_settings_api import states_of
    states = await asyncio.to_thread(states_of, request.app, runtime, shown) if runtime is not None else {}
    out: Dict[str, Any] = {"people": people, "is_admin": is_admin,
                           "agents": [{"name": n, "display_name": names[n], "state": states.get(n)} for n in sorted(shown)]}
    if is_admin:
        mgr = _people(request)
        out["invited"] = sorted(invited, key=lambda p: p["display_name"].lower())
        out["removed"] = sorted(removed, key=lambda p: p["display_name"].lower())
        out["offers"] = await asyncio.to_thread(mgr.offers) if mgr else None
    return web.json_response(out)


async def _person_household(request: web.Request) -> Optional[str]:
    """The household of the person a request is about (``{username}``), from the server's own households file."""
    runtime = _runtime(request)
    defs: Dict[str, Any] = {}
    if runtime is not None:
        for n in await asyncio.to_thread(agent_chat.sync_definitions, runtime, auth_db):
            defs[n] = await asyncio.to_thread(runtime.load, n)
    homes = await asyncio.to_thread(_homes, runtime, defs)
    return (homes or {}).get(str(request.match_info.get("username") or "").lower())


async def handle_names(request: web.Request) -> web.Response:
    """GET /api/v2/me/people — the names everyone's screens need without the People screen (4 Dec): ``{people:
    [{username, display_name, is_you}]}``, people who can sign in. Whoever manages Logos gets everyone; anyone else the
    people of their own household (everyone when there are no households). Nothing else: no agents, roles or state."""
    me = _me(request)
    runtime = _runtime(request)
    users, _total = auth_db.list_users(page=1, limit=100)
    active = [u for u in users if u.get("status") in (None, "active")]
    if not rbac.is_logos_admin(me):
        agents: Dict[str, Any] = {}
        if runtime is not None:
            shown = await asyncio.to_thread(agent_chat.sync_definitions, runtime, auth_db)
            for n in shown:
                agents[n] = await asyncio.to_thread(runtime.load, n)
        homes = await asyncio.to_thread(_homes, runtime, agents)
        if homes is not None:
            mine = homes.get(str(me["username"]).lower())
            active = [u for u in active if u["id"] == me["id"]
                      or (mine is not None and homes.get(str(u["username"]).lower()) == mine)]
    people = [{"username": u["username"], "display_name": u.get("display_name") or u["username"],
               "is_you": u["id"] == me["id"]} for u in active]
    people.sort(key=lambda p: (not p["is_you"], p["display_name"].lower()))
    return web.json_response({"people": people})


# ── inviting ───────────────────────────────────────────────────────────────────────────────────

async def handle_invite(request: web.Request) -> web.Response:
    """POST /api/v2/people {display_name, username, email?, days?, chat, calendar, household, email_read}
    — make their (pending) account and a one-time link. The link's secret is in this answer only."""
    mgr = _people(request)
    if mgr is None:
        return _refuse("Agents are not available on this Logos, so people cannot be added here.", 409)
    b = await _body(request)
    display = str(b.get("display_name") or "").strip()
    username = str(b.get("username") or "").strip().lower()
    email = str(b.get("email") or "").strip().lower()
    offers = await asyncio.to_thread(mgr.offers)
    options = {"chat": bool(b.get("chat", True)) and offers["chat"],
               "calendar": bool(b.get("calendar", True)) and offers["calendar"],
               "household": bool(b.get("household", True)) and offers["household"],
               "email": bool(b.get("email_read", True))}
    # F50: with more than one household, which one they join ("" for none of them).
    if offers.get("households") and "household_id" in b:
        hid = str(b.get("household_id") or "")
        if hid and hid not in {x["id"] for x in offers["households"]}:
            return _refuse("There is no such household.")
        options["household_id"] = hid
        options["household"] = bool(hid)
    why = await asyncio.to_thread(pp.check_new_person, username, display, email, mgr.rt, auth_db, mgr.graveyard)
    if not why and options["chat"]:
        try:
            if not await asyncio.to_thread(mgr.matrix().available, username):
                why = f"Someone is already called @{username} on the chat server. Choose another username, or untick Chat."
        except Exception as e:
            why = f"The chat server did not answer ({pp._plain(e)}). Try again, or untick Chat."
    if why:
        return _refuse(why)
    # A password nobody knows: the account cannot sign in until the person chooses theirs.
    user = auth_db.create_user(email=email or pp.placeholder_email(username), username=username,
                               password_hash=hash_password(pp.new_token()), role="user",
                               display_name=display, status="pending")
    token = pp.new_token()
    expires = _expiry(b.get("days"))
    auth_db.create_invite(user["id"], pp.hash_token(token), request["current_user"].get("sub"), expires, options)
    auth_db.set_people_setup(username, [])
    _audit(request, "person_invited", user, username=username, display_name=display, options=options, expires_at=expires)
    return web.json_response({"username": username, "token": token, "expires_at": expires, "options": options,
                              "address": public_address()}, status=201)


def _target(username: str) -> dict:
    user = auth_db.get_user_by_username(username or "")
    if not user:
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type=JSON_ONLY)
    return user


async def handle_renew(request: web.Request) -> web.Response:
    """POST /api/v2/people/{username}/invite — a new link (the old one stops working)."""
    user = _target(request.match_info["username"])
    if user.get("status") != "pending":
        return _refuse("They have already accepted their invitation.", 409)
    old = auth_db.latest_invite(user["id"]) or {}
    token = pp.new_token()
    b = await _body(request) if request.can_read_body else {}
    expires = _expiry(b.get("days"))
    auth_db.create_invite(user["id"], pp.hash_token(token), request["current_user"].get("sub"), expires,
                          old.get("options") or {})
    _audit(request, "invite_renewed", user, username=user["username"], expires_at=expires)
    return web.json_response({"username": user["username"], "token": token, "expires_at": expires, "address": public_address()})


async def handle_cancel(request: web.Request) -> web.Response:
    """DELETE /api/v2/people/{username}/invite — they were never set up: forget the account."""
    user = _target(request.match_info["username"])
    if user.get("status") != "pending":
        return _refuse("They have already accepted; remove them from their page instead.", 409)
    auth_db.revoke_invites(user["id"])
    auth_db.delete_user(user["id"])
    auth_db.set_people_setup(user["username"], None)
    _audit(request, "invite_cancelled", None, username=user["username"])
    return web.json_response({"ok": True})


# ── your own chat account (12 Dec) ───────────────────────────────────────────────────────────────
# The admin made on the first-run setup page had no chat account, and nothing said how to get one (a clean install
# of v2.0.0). Setup now makes it when the chat server is already there (make_chat_accounts); otherwise, or for anyone
# else without one, Settings › Chats & devices offers it here, with their Logos password, as an invitation does.

async def handle_chat_account(request: web.Request) -> web.Response:
    """GET /api/v2/me/chat-account — {matrix_id, exists}: exists is null when the chat server did not answer."""
    mgr = _people(request)
    me = _me(request)
    if mgr is None or not me["username"]:
        return _refuse("Chat is not set up on this Logos.", 404, "no_chat")
    try:
        out = await asyncio.to_thread(mgr.chat_account, me["username"])
    except Exception:
        return _refuse("Chat is not set up on this Logos.", 404, "no_chat")
    return web.json_response(out, headers={"Cache-Control": "no-store"})


async def handle_make_chat_account(request: web.Request) -> web.Response:
    """POST /api/v2/me/chat-account {password} — make your chat account with your Logos password (checked here)."""
    me = _me(request)
    if not check_rate_limit(f"chat-account:{me['id']}", max_requests=5, window=60):
        return _refuse("Too many tries. Wait a minute.", 429, "rate_limited")
    b = await _body(request)
    password = b.get("password") if isinstance(b.get("password"), str) else ""
    row = auth_db.get_user_by_id(me["id"]) if me["id"] else None
    if not row or not password or not verify_password(row["password_hash"], password):
        return _refuse("That is not your Logos password.", 403, "wrong_password")
    mgr = _people(request)
    if mgr is None:
        return _refuse("Chat is not set up on this Logos.", 404, "no_chat")
    try:
        state = await asyncio.to_thread(mgr.chat_account, me["username"])
    except Exception:
        return _refuse("Chat is not set up on this Logos.", 404, "no_chat")
    if state["exists"] is None:
        return _refuse("The chat server did not answer. Try again in a minute.", 503, "chat_down")
    if state["exists"]:
        return _refuse("You have a chat account already: connect with its password.", 409, "exists")
    async with _lock(request.app):
        try:
            mxid = await asyncio.to_thread(mgr.make_chat_account, me["username"], password, me["display_name"])
        except Exception as e:
            logger.warning("chat account for %s not made: %s", me["username"], pp._plain(e))
            return _refuse(f"Your chat account could not be made: {pp._plain(e)}", 502, "not_made")
    password = None                                         # noqa: F841 — not kept
    _audit(request, "chat_account_made", row, matrix_id=mxid)
    return web.json_response({"matrix_id": mxid, "exists": True}, status=201)


def make_chat_accounts(app: web.Application, accounts: List[tuple]) -> Dict[str, Dict[str, Any]]:
    """The first-run setup's accounts get their chat accounts, with the passwords just chosen, when this Logos's chat
    server is already running (blocking). ``accounts``: ``[(username, display_name, password)]``. Returns, per
    username, ``{"matrix_id"}`` or ``{"why"}``; never raises (Settings › Chats & devices offers it later)."""
    out: Dict[str, Dict[str, Any]] = {}
    try:
        mgr = _people(app)
    except Exception:
        mgr = None
    for username, display, password in accounts:
        try:
            if mgr is None:
                raise RuntimeError("chat is not set up yet")
            state = mgr.chat_account(username)
            if state["exists"] is None:
                raise RuntimeError("the chat server is not running yet")
            if state["exists"]:
                out[username] = {"matrix_id": state["matrix_id"], "why": "it was there already"}
                continue
            out[username] = {"matrix_id": mgr.make_chat_account(username, password, display)}
        except Exception as e:
            out[username] = {"why": pp._plain(e)}
            logger.info("setup: no chat account for %s yet (%s)", username, pp._plain(e))
    return out


# ── the invited person ─────────────────────────────────────────────────────────────────────────

def _limited(request: web.Request) -> bool:
    return not check_rate_limit(f"invite:{request.remote or 'unknown'}", max_requests=20, window=60)


GONE = "This invitation link cannot be used: it was used already, it expired, or a newer one was sent. Ask for a new one."


async def handle_invite_check(request: web.Request) -> web.Response:
    """POST /auth/invite/check {token} — who it is for, so the page can greet them."""
    if _limited(request):
        return _refuse("Too many tries. Wait a minute.", 429, "rate_limited")
    b = await _body(request)
    inv = auth_db.find_open_invite(pp.hash_token(str(b.get("token") or "")))
    user = auth_db.get_user_by_id(inv["user_id"]) if inv else None
    if not inv or not user or user.get("status") != "pending":
        return _refuse(GONE, 410, "invite_unusable")
    by = auth_db.get_user_by_id(inv.get("created_by") or "") or {}
    opts = inv.get("options") or {}
    mgr = _people(request)
    server = ""
    if mgr and opts.get("chat"):
        try:
            server = mgr.matrix().settings()["MATRIX_SERVER_NAME"]
        except Exception:
            server = ""
    return web.json_response({"display_name": user.get("display_name") or user["username"],
                              "username": user["username"], "invited_by": by.get("display_name") or by.get("username") or "",
                              "expires_at": inv["expires_at"], "min_password": pp.MIN_PASSWORD,
                              "chat_id": f"@{user['username']}:{server}" if server else "",
                              "calendar": bool(opts.get("calendar"))})


async def handle_invite_accept(request: web.Request) -> web.Response:
    """POST /auth/invite/accept {token, password} — set their password (once), sign them in, make their
    chat and calendar accounts with it, and start setting up their agent."""
    if _limited(request):
        return _refuse("Too many tries. Wait a minute.", 429, "rate_limited")
    b = await _body(request)
    password = b.get("password")
    problem = pp.password_problem(password if isinstance(password, str) else "")
    if problem:
        return _refuse(problem, 400, "weak_password")
    token_hash = pp.hash_token(str(b.get("token") or ""))
    inv = auth_db.find_open_invite(token_hash)
    user = auth_db.get_user_by_id(inv["user_id"]) if inv else None
    if not inv or not user or user.get("status") != "pending":
        return _refuse(GONE, 410, "invite_unusable")
    inv = auth_db.use_invite(token_hash)                # once: a second tab at the same moment gets 410
    if not inv:
        return _refuse(GONE, 410, "invite_unusable")
    auth_db.update_user(user["id"], password_hash=hash_password(password), status="active")
    try:                                                # their first page opens the first-run setup (docs/onboarding.md)
        from gateway.dashboard_api import start_onboarding
        start_onboarding(user["id"])
    except Exception:                                   # never a reason to refuse the invitation
        logger.info("invite: the first-run setup was not marked for a new account")
    auth_db.write_audit_log(user["id"], "invite_accepted", target_type="user", target_id=user["id"],
                            metadata={"username": user["username"]}, ip_address=request.remote)
    options = inv.get("options") or {}
    display = user.get("display_name") or user["username"]
    mgr = _people(request)
    steps: list = []
    if mgr is not None:
        async with _lock(request.app):
            steps = await asyncio.to_thread(mgr.accept_accounts, user["username"], display, password, options)
        _start(request.app, user["username"], "setup", lambda: _then_levels(mgr, mgr.set_up_agent(user["username"], display, options), None))
    password = None                                         # noqa: F841 — not kept
    access = issue_access_token(user["id"], user["email"], user["role"])
    raw_refresh, rtk_hash = issue_refresh_token()
    auth_db.store_refresh_token(user["id"], rtk_hash, expires_at=int(time.time()) + REFRESH_TOKEN_TTL,
                                ip=request.remote, ua=request.headers.get("User-Agent"))
    auth_db.update_last_login(user["id"])
    resp = web.json_response({"ok": True, "username": user["username"], "steps": steps})
    set_auth_cookies(resp, access, raw_refresh)
    return resp


async def handle_invite_page(request: web.Request) -> web.Response:
    html = (Path(__file__).parent / "html" / "invite.html").read_text()
    return web.Response(text=html, content_type="text/html",
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                 "X-Frame-Options": "DENY"})


# ── one person ─────────────────────────────────────────────────────────────────────────────────

async def handle_person(request: web.Request) -> web.Response:
    """GET /api/v2/people/{username} — whoever manages Logos, or a household admin of that person's household
    (``people_view``, the household worked out here: :func:`_person_household`): their account, the agents they use,
    and who can see what. Not a plain member, not even for themselves (4 Dec): theirs is Settings › Who can see what.
    The setup steps, sign-in email, invitation and removal are whoever manages Logos's alone."""
    me = _me(request)
    username = request.match_info["username"]
    user = _target(username)
    runtime = _runtime(request)
    agents: Dict[str, Any] = {}
    if runtime is not None:
        shown = await asyncio.to_thread(agent_chat.sync_definitions, runtime, auth_db)
        for n in shown:
            agents[n] = await asyncio.to_thread(runtime.load, n)
    users, _ = auth_db.list_users(page=1, limit=100)
    names = {u["username"]: u.get("display_name") or u["username"] for u in users}
    grave = pp.Graveyard(runtime.env).get(username) if runtime is not None else None
    invite = auth_db.latest_invite(user["id"])
    steps = auth_db.get_people_setup(username)
    busy = _busy(request.app, username)
    out: Dict[str, Any] = {
        "username": username, "display_name": user.get("display_name") or username,
        "is_admin": rbac.is_admin(user), "is_you": user["id"] == me["id"],
        "household_admin": (await asyncio.to_thread(_household_admin_names, runtime)).get(username.lower(), []),
        "created_at": user.get("created_at"), "last_login": user.get("last_login"),
        "state": _state(user, invite, grave, steps, busy), "busy": busy,
        "visibility": pp.visibility(username, agents, names, await asyncio.to_thread(_homes, runtime, agents)) if not grave else None,
    }
    # Their household, whether they are its admin, and what the viewer may change about them (4 Dec).
    homes = await asyncio.to_thread(_homes, runtime, agents)
    hid = (homes or {}).get(username.lower())
    active = user.get("status") in (None, "active") and not grave
    household = await asyncio.to_thread(_household_info, runtime, hid) if hid else None
    out["household"] = household
    out["role"] = "admin" if rbac.is_admin(user) else "user"
    out["can"] = {
        "role": active and rbac.is_admin(me, "roles"),
        "household_admin": bool(active and household and rbac.is_admin(me, "household_admins", household=hid)),
        "password_reset": active and user["id"] != me["id"] and rbac.is_admin(me, "password_reset"),
        # Which household they are in (10 Dec: it was a choice on Settings › Households, now on the person's page).
        "household": bool(active and rbac.is_admin(me, "households")),
    }
    if out["can"]["household"]:
        out["households"] = await asyncio.to_thread(_household_names, runtime, agents)
        out["can"]["household"] = bool(out["households"])
    if out["can"]["role"] and out["is_admin"]:
        out["last_admin"] = not [u for u in _active_admins() if u["id"] != user["id"]]
    if out["can"]["password_reset"]:
        r = auth_db.latest_password_reset(user["id"])
        if r and not r.get("used_at") and not r.get("revoked_at") and r["expires_at"] > time.time():
            out["password_reset"] = {"expires_at": r["expires_at"]}
    if rbac.is_admin(me, "people"):
        out["history"] = _history_of(username)
        mgr = _people(request)
        out["steps"] = steps
        out["email"] = "" if user["email"].endswith(".logos.invalid") else user["email"]
        if invite and user.get("status") == "pending":
            out["invite"] = {"expires_at": invite["expires_at"], "options": invite.get("options") or {}}
        if grave:
            out["removed"] = {k: grave.get(k) for k in ("removed_at", "delete_after", "notes", "agent")}
            by = auth_db.get_user_by_id(grave.get("removed_by") or "") or {}
            out["removed"]["by"] = by.get("display_name") or by.get("username") or ""
        else:
            why = None
            if user["id"] == me["id"]:
                why = "You cannot remove yourself."
            elif rbac.is_admin(user):
                why = "Make them an ordinary member first: admins are not removed from here."
            elif user.get("status") == "pending":
                why = "Cancel the invitation instead."
            elif mgr is not None:
                why = await asyncio.to_thread(mgr.removable, username)
            out["removable"] = why is None
            out["not_removable_because"] = why
    if rbac.is_admin(me, "people") and runtime is not None:
        # 7 Dec: "Export agent" on their page, when they have an agent of their own (gateway/agent_export_api.py).
        from gateway import agent_export
        out["exportable"] = await asyncio.to_thread(agent_export.Exporter(runtime, auth_db).agent_of, username) is not None
    return web.json_response(out)


def _household_info(runtime: Any, hid: str) -> Dict[str, Any]:
    """Blocking: ``{id, name, admin}`` of a household, ``admin`` the usernames of its household admins."""
    from gateway import households as hh
    data = hh.read(runtime.env if runtime is not None else os.environ)
    name = next((str(h.get("name") or hid) for h in (data or {}).get("households") or []
                 if isinstance(h, dict) and h.get("id") == hid), hid)
    return {"id": hid, "name": name, "admins": hh.admins_of(data, hid)}


def _household_names(runtime: Any, agents: Mapping[str, Any]) -> List[Dict[str, str]]:
    """Blocking: ``[{id, name}]`` of the households there are, in the file's order (none: no household was made)."""
    from gateway import households as hh
    env = runtime.env if runtime is not None else os.environ
    data = hh.current(env, agents) or {}
    return [{"id": str(h.get("id")), "name": str(h.get("name") or h.get("id"))}
            for h in data.get("households") or [] if isinstance(h, dict) and h.get("id")]


def _active_admins() -> List[dict]:
    rows, _ = auth_db.list_users(page=1, limit=1000, role="admin", status="active")
    return [r for r in rows if rbac.is_logos_admin(r)]


def _history_of(username: str, limit: int = 12) -> List[Dict[str, Any]]:
    """The admin actions about this person, newest first (as GET /api/v2/people/audit, kept to them)."""
    out = []
    for r in auth_db.list_audit(list(pp.AUDIT_ACTIONS), limit=500):
        meta = r.get("metadata") if isinstance(r.get("metadata"), dict) else {}
        if str(meta.get("username") or "").lower() != username.lower():
            continue
        out.append({"at": r["created_at"] // 1000, "action": r["action"],
                    "by": r.get("by_display_name") or r.get("by_username") or "",
                    **({"role": meta["role"]} if meta.get("role") else {})})
        if len(out) >= limit:
            break
    return out


async def handle_retry(request: web.Request) -> web.Response:
    """POST /api/v2/people/{username}/setup — run the background setup again (it skips what is done)."""
    mgr = _people(request)
    user = _target(request.match_info["username"])
    if mgr is None or user.get("status") != "active":
        return _refuse("Only someone who accepted their invitation can be set up.", 409)
    if _busy(request.app, user["username"]):
        return _refuse("Something is already being done for them.", 409)
    inv = auth_db.latest_invite(user["id"]) or {}
    opts = inv.get("options") or {}
    display = user.get("display_name") or user["username"]
    _audit(request, "person_setup", user, username=user["username"])
    _start(request.app, user["username"], "setup", lambda: _then_levels(mgr, mgr.set_up_agent(user["username"], display, opts), None))
    return web.json_response({"ok": True}, status=202)


async def handle_remove(request: web.Request) -> web.Response:
    """POST /api/v2/people/{username}/remove {confirm: username} — stop their agent and keep its backup
    for 30 days."""
    mgr = _people(request)
    me = _me(request)
    user = _target(request.match_info["username"])
    b = await _body(request)
    if str(b.get("confirm") or "") != user["username"]:
        return _refuse("Type their username to confirm.")
    if mgr is None:
        return _refuse("Agents are not available on this Logos.", 409)
    if user["id"] == me["id"]:
        return _refuse("You cannot remove yourself.", 409)
    if rbac.is_admin(user):
        return _refuse("Make them an ordinary member first: admins are not removed from here.", 409)
    if user.get("status") == "pending":
        return _refuse("Cancel the invitation instead.", 409)
    why = await asyncio.to_thread(mgr.removable, user["username"])
    if why:
        return _refuse(why, 409)
    if _busy(request.app, user["username"]):
        return _refuse("Something is already being done for them.", 409)
    _audit(request, "person_removed", user, username=user["username"])
    by = me["id"]
    _start(request.app, user["username"], "remove", lambda: _then_levels(mgr, mgr.remove(user["username"], by), by))
    return web.json_response({"ok": True}, status=202)


async def handle_restore(request: web.Request) -> web.Response:
    """POST /api/v2/people/{username}/restore — bring them back (within the 30 days)."""
    mgr = _people(request)
    user = _target(request.match_info["username"])
    if mgr is None or not mgr.graveyard.get(user["username"]):
        return _refuse("There is nothing to restore for them.", 409)
    if _busy(request.app, user["username"]):
        return _refuse("Something is already being done for them.", 409)
    _audit(request, "person_restored", user, username=user["username"])
    by = (request.get("current_user") or {}).get("sub")
    _start(request.app, user["username"], "restore", lambda: _then_levels(mgr, mgr.restore(user["username"]), by))
    return web.json_response({"ok": True}, status=202)


def _then_levels(mgr: Any, result: Any, by: Optional[str]) -> Any:
    """After someone is added, removed or restored: their household's chat follows, its levels, name and members
    (gateway/household_room_power.py)."""
    from gateway import household_room_power as hrp
    logger.info("people: household room levels: %s", hrp.reconcile_quietly(getattr(mgr, "rt", None), by=by))
    return result


# ── their role and their password (4 Dec) ───────────────────────────────────────────────────────────────────────

def _role_lock(app: web.Application) -> asyncio.Lock:
    """One role change at a time, so two Logos admins cannot each make the other an ordinary member."""
    if "people_role_lock" not in app:
        app["people_role_lock"] = asyncio.Lock()
    return app["people_role_lock"]


def _env_of(request: web.Request) -> Mapping[str, str]:
    rt = _runtime(request)
    return rt.env if rt is not None else os.environ


async def handle_role(request: web.Request) -> web.Response:
    """PUT /api/v2/people/{username}/role {role: "admin" | "user"} — whoever manages Logos (``roles``) makes someone a
    Logos admin or an ordinary member. Never the last Logos admin an ordinary member (themselves included). It takes
    effect at once: their pages fetch a new session (auth_db.renew_sessions) without signing them out. They are told."""
    me = _me(request)
    user = _target(request.match_info["username"])
    b = await _body(request)
    to = str(b.get("role") or "")
    if to not in rbac.ROLES:
        return _refuse("Send role: admin or user.")
    if user.get("status") not in (None, "active"):
        return _refuse("Only someone who can sign in can be given a role: they are invited or removed.", 409)
    async with _role_lock(request.app):
        was = "admin" if rbac.is_admin(user) else "user"
        if was == to:
            return web.json_response({"ok": True, "username": user["username"], "role": to, "changed": False})
        if to != was and to in rbac.ROLES[1:] and not [u for u in _active_admins() if u["id"] != user["id"]]:
            return _refuse(("You are" if user["id"] == me["id"] else "They are") + " the last Logos admin: make someone "
                           "else a Logos admin first, so somebody still manages Logos.", 409, "last_admin")
        auth_db.update_user(user["id"], role=to)
    auth_db.renew_sessions(user["id"])
    _audit(request, "person_role_set", user, username=user["username"], role=to, was=was)
    from gateway import households_api as ha
    ha._room_levels(request)              # whoever manages Logos is a household admin of their household's group
    await account_notices.tell(request.app, user["username"], me, "role_" + to,
                               env=_env_of(request))
    return web.json_response({"ok": True, "username": user["username"], "role": to, "changed": True})


async def handle_household_admin(request: web.Request) -> web.Response:
    """PUT /api/v2/people/{username}/household-admin {on} — make a person their household's admin, or no longer
    (``household_admins``: whoever manages Logos, or a household admin of that person's household, checked by the
    route with :func:`_person_household`). The same change as Settings › Households (households_api.handle_admin)."""
    from gateway import households as hh, households_api as ha
    me = _me(request)
    username = request.match_info["username"].lower()
    user = _target(username)
    b = await _body(request)
    if not isinstance(b.get("on"), bool):
        return _refuse("Send on: true or false.")
    if user.get("status") not in (None, "active"):
        return _refuse("Only someone who can sign in can be a household admin.", 409)
    hid = await _person_household(request)
    if not hid:
        return _refuse("They are in no household. Whoever manages Logos puts them in one on their page.", 409)

    def fn(d, a, people):
        if username not in people:
            raise hh.HouseholdError("There is no one here with that username.")
        hh.set_admin(d, hid, username, b["on"], hh.homes_of(d, a))
    bad, _ = await ha._change(request, fn)
    if bad:
        return bad
    ha._audit(request, "household_admin_set" if b["on"] else "household_admin_unset", household=hid, username=username)
    ha._room_levels(request, hid)
    info = await asyncio.to_thread(_household_info, _runtime(request), hid)
    await account_notices.tell(request.app, username, me, "household_admin_on" if b["on"] else "household_admin_off",
                               info["name"], env=_env_of(request))
    return web.json_response({"ok": True, "username": username, "household": info, "on": b["on"]})


RESET_DAYS = (1, 3, 7)
DEFAULT_RESET_DAYS = 1


async def handle_password_reset(request: web.Request) -> web.Response:
    """POST /api/v2/people/{username}/password-reset {days?} — whoever manages Logos (``password_reset``) makes a
    one-time link for someone to choose a new password, so nobody but them ever knows it. At once: their old password
    stops working, every session of theirs ends (auth_db.end_sessions), an earlier link stops working, and they are
    told who did it (a notification and a phone alert, nothing more). The link's secret is in this answer only."""
    me = _me(request)
    user = _target(request.match_info["username"])
    if user["id"] == me["id"]:
        return _refuse("Change your own password in Settings › Your account.", 409)
    if user.get("status") == "pending":
        return _refuse("They have not chosen a password yet: make a new invitation link instead.", 409)
    if user.get("status") not in (None, "active"):
        return _refuse("They were removed: restore them first.", 409)
    b = await _body(request) if request.can_read_body else {}
    try:
        days = int(b.get("days") or DEFAULT_RESET_DAYS)
    except (TypeError, ValueError):
        days = DEFAULT_RESET_DAYS
    days = days if days in RESET_DAYS else DEFAULT_RESET_DAYS
    token = pp.new_token()
    expires = int(time.time()) + days * 86400
    auth_db.update_user(user["id"], password_hash=hash_password(pp.new_token()))     # a password nobody knows
    _pin_goes(user["id"], request)
    auth_db.end_sessions(user["id"])
    auth_db.create_password_reset(user["id"], pp.hash_token(token), me["id"], expires)
    # Their passkeys (fingerprint sign-in, gateway/auth/passkeys.py) are not deleted by this: how many stay is noted.
    _audit(request, "password_reset_link", user, username=user["username"], expires_at=expires,
           passkeys_kept=auth_db.count_passkeys(user["id"]))
    await account_notices.tell(request.app, user["username"], me, "password_reset", env=_env_of(request))
    return web.json_response({"username": user["username"], "token": token, "expires_at": expires, "address": public_address()})


RESET_GONE = ("This link cannot be used: it was used already, it expired, or a newer one was made. Ask whoever manages "
              "Logos for a new one.")


async def handle_reset_check(request: web.Request) -> web.Response:
    """POST /auth/reset/check {token} — whose link it is, so the page can greet them."""
    if _limited(request):
        return _refuse("Too many tries. Wait a minute.", 429, "rate_limited")
    b = await _body(request)
    r = auth_db.find_open_password_reset(pp.hash_token(str(b.get("token") or "")))
    user = auth_db.get_user_by_id(r["user_id"]) if r else None
    if not r or not user or user.get("status") not in (None, "active"):
        return _refuse(RESET_GONE, 410, "reset_unusable")
    by = auth_db.get_user_by_id(r.get("created_by") or "") or {}
    return web.json_response({"display_name": user.get("display_name") or user["username"], "username": user["username"],
                              "reset_by": by.get("display_name") or by.get("username") or "",
                              "expires_at": r["expires_at"], "min_password": pp.MIN_PASSWORD})


async def handle_reset_accept(request: web.Request) -> web.Response:
    """POST /auth/reset/accept {token, password} — set their new password (once) and sign them in. Their chat and
    calendar passwords are not changed (as with a change in Settings › Your account)."""
    if _limited(request):
        return _refuse("Too many tries. Wait a minute.", 429, "rate_limited")
    b = await _body(request)
    password = b.get("password")
    problem = pp.password_problem(password if isinstance(password, str) else "")
    if problem:
        return _refuse(problem, 400, "weak_password")
    token_hash = pp.hash_token(str(b.get("token") or ""))
    r = auth_db.find_open_password_reset(token_hash)
    user = auth_db.get_user_by_id(r["user_id"]) if r else None
    if not r or not user or user.get("status") not in (None, "active"):
        return _refuse(RESET_GONE, 410, "reset_unusable")
    if not auth_db.use_password_reset(token_hash):
        return _refuse(RESET_GONE, 410, "reset_unusable")
    auth_db.update_user(user["id"], password_hash=hash_password(password))
    _pin_goes(user["id"], request)
    password = None                                         # noqa: F841 — not kept
    sv = auth_db.end_sessions(user["id"])
    auth_db.write_audit_log(user["id"], "password_reset_done", target_type="user", target_id=user["id"],
                            metadata={"username": user["username"]}, ip_address=request.remote)
    access = issue_access_token(user["id"], user["email"], user["role"], sv)
    raw_refresh, rtk_hash = issue_refresh_token()
    auth_db.store_refresh_token(user["id"], rtk_hash, expires_at=int(time.time()) + REFRESH_TOKEN_TTL,
                                ip=request.remote, ua=request.headers.get("User-Agent"))
    auth_db.update_last_login(user["id"])
    resp = web.json_response({"ok": True, "username": user["username"]})
    set_auth_cookies(resp, access, raw_refresh)
    return resp


async def handle_reset_page(request: web.Request) -> web.Response:
    html = (Path(__file__).parent / "html" / "reset.html").read_text()
    return web.Response(text=html, content_type="text/html",
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                 "X-Frame-Options": "DENY"})


_ROLE_WORDS = {"admin": "manages Logos", "user": "member"}   # a stored role, as the screen says it
_SET_UP = (("chat", "chat"), ("calendar", "calendar"), ("household", "household agent"), ("email", "reading email"))


def _audit_detail(action: str, meta: Mapping[str, Any], house_names: Mapping[str, str]) -> Dict[str, Any]:
    """What an admin action changed, in plain words, from the fields its row keeps (never a secret: none is logged;
    a password, a token or an email address is never sent)."""
    d: Dict[str, Any] = {}
    opts = meta.get("options")
    if isinstance(opts, dict):
        d["set_up"] = [label for key, label in _SET_UP if opts.get(key)]
    if isinstance(meta.get("expires_at"), (int, float)):
        d["until"] = int(meta["expires_at"])
    if action in ("update_user", "create_user", "person_role_set") and meta.get("role"):
        d["role"] = _ROLE_WORDS.get(str(meta["role"]), str(meta["role"]))
    if action == "update_user":
        if meta.get("status"):
            d["status"] = str(meta["status"])
        if meta.get("display_name"):
            d["name"] = str(meta["display_name"])
    hid = meta.get("household")
    if action.startswith("household_") and isinstance(hid, str):
        d["household"] = house_names.get(hid, hid)
    if action == "household_member_moved" and not hid:
        d["household"] = "no household"
    return d


def _audit_rows(rows: List[dict], house_names: Mapping[str, str]) -> List[dict]:
    """Blocking: the audit rows as the People screen shows them: who did what to whom, and what it changed."""
    users: Dict[str, Optional[dict]] = {}

    def user(key: str, by_id: bool) -> Optional[dict]:
        if key not in users:
            users[key] = auth_db.get_user_by_id(key) if by_id else auth_db.get_user_by_username(key)
        return users[key]

    out = []
    for r in rows:
        meta = r.get("metadata") if isinstance(r.get("metadata"), dict) else {}
        about = user(r["target_id"], True) if r.get("target_type") == "user" and r.get("target_id") else None
        if about is None and meta.get("username"):
            about = user(str(meta["username"]), False)
        about_name = ((about or {}).get("display_name") or (about or {}).get("username")
                      or meta.get("display_name") or meta.get("username") or "")
        out.append({"at": r["created_at"] // 1000, "action": r["action"],
                    "by": r.get("by_display_name") or r.get("by_username") or "",
                    "by_username": r.get("by_username") or "",
                    "about": "" if r["action"] == "setup_wipe" else str(about_name),
                    "about_username": (about or {}).get("username") or str(meta.get("username") or ""),
                    "detail": _audit_detail(r["action"], meta, house_names)})
    return out


AUDIT_PAGE = 100                       # the most history rows one request gives (the screen asks again for the next)


async def handle_audit(request: web.Request) -> web.Response:
    """GET /api/v2/people/audit[?offset=&limit=] — the newest admin actions about people (never a secret: none is
    logged), at most AUDIT_PAGE to a request; ``total`` is how many there are, for the pages further back."""
    def number(name: str, default: int) -> int:
        try:
            return int(request.query.get(name, default))
        except ValueError:
            return default
    offset = max(0, number("offset", 0))
    limit = min(AUDIT_PAGE, max(1, number("limit", AUDIT_PAGE)))
    rows = await asyncio.to_thread(auth_db.list_audit, list(pp.AUDIT_ACTIONS), limit, offset)
    total = await asyncio.to_thread(auth_db.count_audit, list(pp.AUDIT_ACTIONS))
    runtime = _runtime(request)

    def house_names() -> Dict[str, str]:
        from gateway import households as hh
        try:
            data = hh.read(runtime.env if runtime is not None else os.environ) or {}
        except Exception:
            return {}
        return {str(x["id"]): str(x.get("name") or x["id"]) for x in data.get("households") or []
                if isinstance(x, dict) and x.get("id")}

    names = await asyncio.to_thread(house_names)
    return web.json_response({"actions": await asyncio.to_thread(_audit_rows, rows, names), "total": total,
                              "offset": offset})


# ── housekeeping ───────────────────────────────────────────────────────────────────────────────

async def _startup(app: web.Application) -> None:
    """A gateway restart in the middle of a setup leaves steps 'running': say so, so they can be retried;
    then, every hour, delete those removed more than 30 days ago."""
    try:
        with auth_db._conn() as conn:
            rows = conn.execute("SELECT username FROM people_setup").fetchall()
        for r in rows:
            steps = auth_db.get_people_setup(r["username"])
            if any(s.get("state") == "running" for s in steps):
                for s in steps:
                    if s.get("state") == "running":
                        s.update(state="failed", detail="Interrupted by a restart of Logos; run the setup again")
                auth_db.set_people_setup(r["username"], steps)
    except Exception as e:
        logger.warning("people: could not check unfinished setups: %s", e)

    async def loop() -> None:
        while True:
            try:
                mgr = _people(app)
            except Exception as e:
                logger.warning("people: no graveyard clean-up: %s", pp._plain(e))
                mgr = None
            if mgr is not None:
                try:
                    async with _lock(app):
                        done = await asyncio.to_thread(mgr.purge_due)
                    for d in done:
                        auth_db.write_audit_log(None, "person_deleted", metadata={"username": d["username"],
                                                                                  "notes": d["notes"]})
                        logger.info("people: %s deleted for good (removed over %d days ago)", d["username"], pp.GRAVE_DAYS)
                except Exception as e:
                    logger.warning("people: graveyard clean-up failed: %s", pp._plain(e))
            await asyncio.sleep(PURGE_EVERY_S)
    app["people_purge"] = asyncio.ensure_future(loop())

    async def stop(_app: web.Application) -> None:
        app["people_purge"].cancel()
    app.on_cleanup.append(stop)


def register(app: web.Application) -> None:
    admin = lambda h: require_admin("people")(require_csrf(h))        # noqa: E731
    admin_get = require_admin("people")
    app.router.add_get("/api/v2/people", require_admin("people_view")(handle_people))     # household: in the handler
    app.router.add_get("/api/v2/me/people", handle_names)
    app.router.add_get("/api/v2/me/chat-account", handle_chat_account)
    app.router.add_post("/api/v2/me/chat-account", require_csrf(handle_make_chat_account))
    app.router.add_post("/api/v2/people", admin(handle_invite))
    app.router.add_get("/api/v2/people/audit", admin_get(handle_audit))
    app.router.add_get("/api/v2/people/{username}", require_admin("people_view", household=_person_household)(handle_person))
    app.router.add_post("/api/v2/people/{username}/invite", admin(handle_renew))
    app.router.add_delete("/api/v2/people/{username}/invite", admin(handle_cancel))
    app.router.add_post("/api/v2/people/{username}/setup", admin(handle_retry))
    app.router.add_post("/api/v2/people/{username}/remove", admin(handle_remove))
    app.router.add_post("/api/v2/people/{username}/restore", admin(handle_restore))
    app.router.add_put("/api/v2/people/{username}/role", require_admin("roles")(require_csrf(handle_role)))
    app.router.add_post("/api/v2/people/{username}/password-reset",
                        require_admin("password_reset")(require_csrf(handle_password_reset)))
    app.router.add_put("/api/v2/people/{username}/household-admin",
                       require_admin("household_admins", household=_person_household)(require_csrf(handle_household_admin)))
    app.router.add_get("/reset", handle_reset_page)
    app.router.add_post("/auth/reset/check", handle_reset_check)
    app.router.add_post("/auth/reset/accept", handle_reset_accept)
    app.router.add_get("/invite", handle_invite_page)
    app.router.add_post("/auth/invite/check", handle_invite_check)
    app.router.add_post("/auth/invite/accept", handle_invite_accept)
    app.on_startup.append(_startup)
    from gateway import agent_export_api          # 7 Dec: a person's agent as a file (docs/agent-export.md)
    agent_export_api.register(app)
    from gateway import agent_import_api          # 10 Dec: and brought into their agent on another Logos
    agent_import_api.register(app)


def _pin_goes(user_id: str, request: web.Request) -> None:
    """A new password (a reset link made, or used) removes the person's app-lock PIN (gateway/auth/app_lock.py)."""
    from gateway.auth import app_lock
    app_lock.password_changed(user_id, request, (request.get("current_user") or {}).get("sub"))
