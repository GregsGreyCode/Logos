"""Auth route handlers: login, logout, refresh, me, users CRUD."""

import logging
import time

from typing import Optional

from aiohttp import web

import gateway.auth.db as auth_db
from gateway.auth.middleware import check_rate_limit
from gateway.auth.password import MIN_PASSWORD_LENGTH, hash_password, verify_password, needs_rehash
from gateway.auth.rbac import get_permissions, normalize_role
from gateway.auth.tokens import (
    ACCESS_TOKEN_TTL,
    REFRESH_TOKEN_TTL,
    clear_auth_cookies,
    decode_access_token_expired_too,
    hash_refresh_token,
    issue_access_token,
    new_sid,
    issue_refresh_token,
    set_auth_cookies,
)

logger = logging.getLogger(__name__)

# Wrong passwords (7 Dec): ten from one address lock that address out of that account for 15 minutes, not its owner
# signing in from elsewhere (before, anyone could keep any account locked, its owner too). The account as a whole
# is locked only after a hundred within the hour, from wherever, so guesses spread over many addresses are held too.
# A locked sign-in is answered exactly as a wrong password is: nothing says which accounts exist.
_LOCKOUT_MAX_FAILURES = 10
_LOCKOUT_DURATION_MS  = 15 * 60 * 1000   # 15 minutes
_LOCKOUT_ACCOUNT_CAP  = 100
_LOCKOUT_CAP_WINDOW_MS = 60 * 60 * 1000


DISPLAY_NAME_RULE = "A name is up to 60 characters on one line, without < or >."


def clean_display_name(value) -> Optional[str]:
    """A display name as it may be stored, or None: the rule of the People screen (gateway/people.py
    check_new_person), for every route that writes one. It is read into other people's agents (their calendars'
    labels), so until 7 Dec any member could put lines of their own there through PATCH /users/me."""
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name or len(name) > 60 or any(c in name for c in "\n\r\t<>"):
        return None
    return name


def _address(request: web.Request) -> str:
    """Where a sign-in comes from, for the count of wrong passwords (in one place, so a test can be several)."""
    return request.remote or "unknown"


def _username_ok(username) -> bool:
    """The shape of a username wherever an account is made by hand (the People screen has its own, stricter rule)."""
    return (isinstance(username, str) and bool(username) and len(username) <= 64
            and username.replace("_", "").replace("-", "").isalnum())


def _now_ms() -> int:
    """The clock, in one place so the lockout can be tested with a fake one."""
    return int(time.time() * 1000)


def _too_short(password) -> bool:
    return not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH


def _too_short_response() -> web.Response:
    return web.json_response({"error": "password_too_short", "min_password": MIN_PASSWORD_LENGTH,
                              "message": f"Choose a password of at least {MIN_PASSWORD_LENGTH} characters."},
                             status=400)


def _user_public(user: dict) -> dict:
    """Strip password_hash and internal lockout fields for API responses."""
    return {
        "id":           user["id"],
        "email":        user["email"],
        "username":     user["username"],
        "role":         user["role"],
        "status":       user["status"],
        "display_name": user.get("display_name"),
        "created_at":   user["created_at"],
        "last_login":   user.get("last_login"),
    }


def _settings_public(settings: dict | None) -> dict:
    if not settings:
        return {"ui_theme": "midnight", "default_soul": None, "default_model": None,
                "notification_telegram": False, "spawn_defaults": None}
    return {
        "ui_theme":              settings.get("ui_theme", "midnight"),
        "default_soul":          settings.get("default_soul"),
        "default_model":         settings.get("default_model"),
        "notification_telegram": bool(settings.get("notification_telegram", 0)),
        "spawn_defaults":        settings.get("spawn_defaults"),
    }


# ── Auth endpoints ─────────────────────────────────────────────────────────

async def handle_registration_status(request: web.Request) -> web.Response:
    """Public — returns whether self-service registration is enabled.

    The login page hits this on init to decide whether to show a
    "Create an account" inline toggle. Doesn't leak anything sensitive
    (the gate is a boolean known to anyone who can view the page).
    """
    settings = auth_db.get_platform_settings()
    return web.json_response({
        "allow_registration": bool(settings.get("allow_registration")),
        "require_approval":   bool(settings.get("require_approval", 1)),
    })


async def handle_register(request: web.Request) -> web.Response:
    """Self-service registration (LOG-25.7).

    Gated by two platform_settings flags:
      * allow_registration — if 0, endpoint returns 403 regardless.
        Default 0; no page or route sets it today.
      * require_approval   — if 1, new users land in status='pending'
        and stay locked out until an admin flips them to 'active'.
        If 0, new users are 'active' immediately and receive a
        session cookie as if they'd just logged in.

    Rate-limited and under an email-enumeration-safe response shape.
    """
    ip = request.remote or "unknown"
    if not check_rate_limit(ip, max_requests=8, window=60, scope="register"):
        return web.json_response({"error": "rate_limited"}, status=429)

    settings = auth_db.get_platform_settings()
    if not settings.get("allow_registration"):
        return web.json_response(
            {"error": "registration_disabled"}, status=403,
        )

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    email        = (body.get("email") or "").strip().lower()
    username     = str(body.get("username") or "").strip().lower()      # usernames are lowercase (7 Dec)
    password     = body.get("password") or ""
    display_name = body.get("display_name") or username

    # Basic validation — aligns with the /setup wizard's admin creation.
    if not email or "@" not in email or len(email) > 254:
        return web.json_response({"error": "invalid_email"}, status=400)
    if not _username_ok(username):
        return web.json_response({"error": "invalid_username"}, status=400)
    display_name = clean_display_name(display_name)
    if display_name is None:
        return web.json_response({"error": "invalid_display_name", "message": DISPLAY_NAME_RULE}, status=400)
    if _too_short(password):
        return _too_short_response()

    # Conflicts return a generic error to avoid email enumeration.
    if auth_db.get_user_by_email(email) or auth_db.get_user_by_username(username):
        return web.json_response({"error": "account_unavailable"}, status=409)

    require_approval = bool(settings.get("require_approval", 1))
    status = "pending" if require_approval else "active"
    user = auth_db.create_user(
        email=email,
        username=username,
        password_hash=hash_password(password),
        role="user",
        display_name=display_name,
        status=status,
    )
    auth_db.write_audit_log(user["id"], "register", ip_address=ip)

    # Pending users don't get tokens — admin has to approve first. The
    # response shape still mirrors a login so the client can branch on
    # `status === "pending"` vs `setup_required` cleanly.
    if status == "pending":
        return web.json_response({
            "user": _user_public(user),
            "status": "pending",
            "message": (
                "Account created and awaiting admin approval. "
                "You'll be able to sign in once it's reviewed."
            ),
        })

    # Active — issue tokens + set cookies so the new user is logged in.
    access_token          = issue_access_token(user["id"], user["email"], user["role"])
    raw_refresh, rtk_hash = issue_refresh_token()
    auth_db.store_refresh_token(
        user["id"], rtk_hash,
        expires_at=int(time.time()) + REFRESH_TOKEN_TTL,
        ip=ip, ua=request.headers.get("User-Agent"),
    )
    auth_db.update_last_login(user["id"])
    auth_db.write_audit_log(user["id"], "login", ip_address=ip)

    resp = web.json_response({
        "user": _user_public(user),
        "status": "active",
    })
    set_auth_cookies(resp, access_token, raw_refresh)
    return resp


async def handle_login(request: web.Request) -> web.Response:
    ip = request.remote or "unknown"
    if not check_rate_limit(ip, max_requests=30, window=60, scope="login"):
        return web.json_response({"error": "rate_limited"}, status=429)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    identifier = (body.get("email") or body.get("identifier") or "").strip()
    password   = body.get("password") or ""
    if not identifier or not password:
        return web.json_response({"error": "missing_fields"}, status=400)

    # Accept email or username
    user = auth_db.get_user_by_email(identifier)
    if user is None:
        user = auth_db.get_user_by_username(identifier)

    # Constant-time path for unknown identifier (prevent enumeration)
    if user is None:
        hash_password("dummy_constant_time_comparison")
        return web.json_response({"error": "invalid_credentials"}, status=401)

    # Locked: this address out of this account, or the account for everyone. The answer, and the time it takes, are
    # those of a wrong password (it used to be 423 account_locked, which no unknown name ever got).
    now_ms = _now_ms()
    where = _address(request)
    if max(user.get("locked_until") or 0, auth_db.login_locked_until(user["id"], where)) > now_ms:
        hash_password("dummy_constant_time_comparison")
        auth_db.write_audit_log(user["id"], "login_failed", metadata={"locked": True}, ip_address=ip)
        return web.json_response({"error": "invalid_credentials"}, status=401)

    # Password verification
    if not verify_password(user["password_hash"], password):
        auth_db.note_login_fail(user["id"], where, now_ms, _LOCKOUT_MAX_FAILURES, _LOCKOUT_DURATION_MS,
                                _LOCKOUT_ACCOUNT_CAP, _LOCKOUT_CAP_WINDOW_MS)
        auth_db.write_audit_log(user["id"], "login_failed", ip_address=ip)
        return web.json_response({"error": "invalid_credentials"}, status=401)

    if user["status"] != "active":
        # Same error — don't leak account existence to brute-force scanners
        return web.json_response({"error": "invalid_credentials"}, status=401)

    # Rehash if Argon2 parameters have changed
    if needs_rehash(user["password_hash"]):
        auth_db.update_user(user["id"], password_hash=hash_password(password))

    # Issue tokens
    access_token, raw_refresh = issue_session(request, user)
    auth_db.forget_login_fails(user["id"], where)
    auth_db.write_audit_log(user["id"], "login", ip_address=ip)
    # The password was typed just now: for a few minutes this session may add a passkey without typing it again
    # (gateway/auth/passkeys.py; kept by Logos, never taken from the page's word).
    from gateway.auth import passkeys
    passkeys.note_password(request.app, access_token)

    setup_required = user["role"] == "admin" and not auth_db.is_setup_completed()
    resp = web.json_response({"user": _user_public(user), "setup_required": setup_required})
    set_auth_cookies(resp, access_token, raw_refresh)
    return resp


def issue_session(request: web.Request, user: dict, sid: str = "") -> tuple[str, str]:
    """A new session for ``user`` beside the ones they have (another device stays signed in): (access token, raw
    refresh token). The one kind of session there is: a password sign-in and a passkey sign-in both end here.
    ``sid`` names it (one is made when not given) and stays the same through its refreshes."""
    sid = sid or new_sid()
    access_token          = issue_access_token(user["id"], user["email"], user["role"],
                                               user.get("session_version") or 0, sid)
    raw_refresh, rtk_hash = issue_refresh_token()
    auth_db.store_refresh_token(
        user["id"], rtk_hash,
        expires_at=int(time.time()) + REFRESH_TOKEN_TTL,
        ip=request.remote or "unknown",
        ua=request.headers.get("User-Agent"),
        sid=sid,
    )
    auth_db.update_last_login(user["id"])
    return access_token, raw_refresh


async def handle_logout(request: web.Request) -> web.Response:
    """Signing out ends the session on the server: its refresh tokens are revoked, by the cookie and by the session's
    name in the access token (7 Dec: the cookie never came here, so a copied refresh token stayed good for a week;
    and the route is public, so nothing was written in the audit log either)."""
    raw_refresh = request.cookies.get("refresh_token")
    if raw_refresh:
        try:
            auth_db.revoke_refresh_token(hash_refresh_token(raw_refresh))
        except Exception:
            pass
    token = request.cookies.get("access_token")
    user = decode_access_token_expired_too(token) if token else None
    if user and user.get("sub"):
        try:
            auth_db.revoke_session_tokens(str(user.get("sid") or ""))
            auth_db.write_audit_log(user["sub"], "logout", ip_address=request.remote)
        except Exception:
            logger.exception("logout: the session could not be ended on the server")

    resp = web.Response(status=204)
    clear_auth_cookies(resp)
    return resp


async def handle_refresh(request: web.Request) -> web.Response:
    raw_refresh = request.cookies.get("refresh_token")
    if not raw_refresh:
        return web.json_response({"error": "no_refresh_token"}, status=401)

    token_hash = hash_refresh_token(raw_refresh)
    stored     = auth_db.get_refresh_token(token_hash)
    if stored is None:
        return web.json_response({"error": "invalid_refresh_token"}, status=401)

    now = int(time.time())
    if stored["expires_at"] < now:
        auth_db.revoke_refresh_token(token_hash)
        return web.json_response({"error": "refresh_token_expired"}, status=401)

    user = auth_db.get_user_by_id(stored["user_id"])
    if not user or user["status"] != "active":
        return web.json_response({"error": "invalid_refresh_token"}, status=401)

    # Rotate: revoke old token, issue new pair
    auth_db.revoke_refresh_token(token_hash)
    # The session keeps its name through the refresh (one from before sessions had names gets one now).
    sid                      = stored.get("sid") or new_sid()
    new_access               = issue_access_token(user["id"], user["email"], user["role"],
                                                  user.get("session_version") or 0, sid)
    raw_new_refresh, new_hash = issue_refresh_token()
    auth_db.store_refresh_token(
        user["id"], new_hash,
        expires_at=now + REFRESH_TOKEN_TTL,
        ip=request.remote,
        ua=request.headers.get("User-Agent"),
        sid=sid,
    )

    resp = web.json_response({"ok": True})
    set_auth_cookies(resp, new_access, raw_new_refresh)
    return resp


async def handle_me(request: web.Request) -> web.Response:
    user_payload = request["current_user"]
    user = auth_db.get_user_by_id(user_payload["sub"])
    if not user:
        return web.json_response({"error": "user_not_found"}, status=404)
    settings = auth_db.get_user_settings(user["id"])
    return web.json_response({
        "user":        _user_public(user),
        "settings":    _settings_public(settings),
        "permissions": get_permissions(user["role"]),
    })


# ── User management ─────────────────────────────────────────────────────────

async def handle_users_me_patch(request: web.Request) -> web.Response:
    user_payload = request["current_user"]
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    settings_fields = {}
    for f in ("default_soul", "default_model", "ui_theme", "notification_telegram", "spawn_defaults"):
        if f in body:
            settings_fields[f] = body[f]
    if settings_fields:
        auth_db.update_user_settings(user_payload["sub"], **settings_fields)

    if "display_name" in body:
        name = clean_display_name(body["display_name"])
        if name is None:
            return web.json_response({"error": "invalid_display_name", "message": DISPLAY_NAME_RULE}, status=400)
        auth_db.update_user(user_payload["sub"], display_name=name)

    if "new_password" in body:
        # It checks the password, so it is limited as signing in is (7 Dec: it gave unlimited guesses to whoever
        # held an unlocked session).
        if not check_rate_limit(request.remote or "unknown", max_requests=10, window=60, scope="password"):
            return web.json_response({"error": "rate_limited"}, status=429)
        current_password = body.get("current_password", "")
        new_password     = body.get("new_password", "")
        if not current_password or not new_password:
            return web.json_response({"error": "current_password and new_password required"}, status=400)
        if _too_short(new_password):
            return _too_short_response()
        user_row = auth_db.get_user_by_id(user_payload["sub"])
        if not user_row or not verify_password(user_row["password_hash"], current_password):
            return web.json_response({"error": "invalid_current_password"}, status=403)
        auth_db.update_user(user_payload["sub"], password_hash=hash_password(new_password))
        _app_lock_password_changed(user_payload["sub"], request)
        # A new password signs out every other device at once (its refresh token revoked, its session
        # turned away by the middleware); this device gets a fresh session and stays signed in.
        fresh = _new_session(request, user_row)
        auth_db.write_audit_log(user_payload["sub"], "password_changed", ip_address=request.remote)

    user     = auth_db.get_user_by_id(user_payload["sub"])
    settings = auth_db.get_user_settings(user_payload["sub"])
    resp = web.json_response({"user": _user_public(user), "settings": _settings_public(settings),
                              **({"other_sessions_ended": True} if "new_password" in body else {})})
    if "new_password" in body:
        set_auth_cookies(resp, *fresh)
    return resp


def _app_lock_password_changed(user_id: str, request: web.Request, by: Optional[str] = None) -> None:
    """A new password removes the person's app-lock PIN (gateway/auth/app_lock.py)."""
    from gateway.auth import app_lock
    app_lock.password_changed(user_id, request, by)


def _new_session(request: web.Request, user: dict) -> tuple[str, str]:
    """End every session of ``user`` and start one for this request: (access token, raw refresh token)."""
    now = int(time.time())
    sv = auth_db.end_sessions(user["id"])
    # This device keeps its session's name, so an app lock it has stays on it (gateway/auth/app_lock.py).
    sid = str((request.get("current_user") or {}).get("sid") or "") or new_sid()
    access = issue_access_token(user["id"], user["email"], user["role"], sv, sid)
    raw_refresh, rtk_hash = issue_refresh_token()
    auth_db.store_refresh_token(user["id"], rtk_hash, expires_at=now + REFRESH_TOKEN_TTL,
                                ip=request.remote, ua=request.headers.get("User-Agent"), sid=sid)
    return access, raw_refresh


async def handle_users_list(request: web.Request) -> web.Response:
    try:
        page = max(1, int(request.rel_url.query.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        limit = min(max(1, int(request.rel_url.query.get("limit", 20))), 100)
    except (TypeError, ValueError):
        limit = 20
    role   = request.rel_url.query.get("role") or None
    status = request.rel_url.query.get("status") or None
    q      = (request.rel_url.query.get("q") or "").strip() or None
    users, total = auth_db.list_users(
        page=page, limit=limit, role=role, status=status, q=q,
    )
    return web.json_response({
        "users": [_user_public(u) for u in users],
        "total": total,
        "page":  page,
        "limit": limit,
    })


async def handle_users_post(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    required = ("email", "username", "password")
    if not all(body.get(k) for k in required):
        return web.json_response({"error": "missing_fields", "required": list(required)}, status=400)

    if _too_short(body["password"]):
        return _too_short_response()
    if body.get("display_name") is not None and clean_display_name(body["display_name"]) is None:
        return web.json_response({"error": "invalid_display_name", "message": DISPLAY_NAME_RULE}, status=400)
    # The same shape as registering, stored lowercase, and refused when someone has the name in any case (7 Dec:
    # "Bob" beside "bob" made one of them unable to sign in, and the same name twice was an error 500).
    username = str(body["username"]).strip().lower()
    if not _username_ok(username):
        return web.json_response({"error": "invalid_username"}, status=400)
    if auth_db.get_user_by_email(body["email"]):
        return web.json_response({"error": "email_exists"}, status=409)
    if auth_db.get_user_by_username(username):
        return web.json_response({"error": "username_exists"}, status=409)

    # Two roles since S1.6. v1 names (operator, viewer) are accepted and
    # stored as "user"; anything else is rejected.
    role = normalize_role(body.get("role") or "user")
    if not role:
        return web.json_response({"error": "invalid_role", "valid": ["admin", "user"]}, status=400)

    try:
        user = auth_db.create_user(
            email=body["email"],
            username=username,
            password_hash=hash_password(body["password"]),
            role=role,
            display_name=clean_display_name(body.get("display_name")),
        )
    except auth_db.UsernameTaken:
        return web.json_response({"error": "username_exists"}, status=409)
    auth_db.write_audit_log(
        request["current_user"]["sub"], "create_user",
        target_type="user", target_id=user["id"],
        metadata={"email": user["email"], "role": user["role"]},
        ip_address=request.remote,
    )
    return web.json_response({"user": _user_public(user)}, status=201)


async def handle_users_patch(request: web.Request) -> web.Response:
    target_id = request.match_info["id"]
    caller    = request["current_user"]

    target = auth_db.get_user_by_id(target_id)
    if not target:
        raise web.HTTPNotFound(reason="user_not_found")

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    updates = {f: body[f] for f in ("role", "status", "display_name") if f in body}
    if "display_name" in updates:
        updates["display_name"] = clean_display_name(updates["display_name"])
        if updates["display_name"] is None:
            return web.json_response({"error": "invalid_display_name", "message": DISPLAY_NAME_RULE}, status=400)
    if "role" in updates:
        updates["role"] = normalize_role(updates["role"])
        if not updates["role"]:
            return web.json_response({"error": "invalid_role", "valid": ["admin", "user"]}, status=400)
    if updates:
        auth_db.update_user(target_id, **updates)
        auth_db.write_audit_log(
            caller["sub"], "update_user",
            target_type="user", target_id=target_id,
            metadata=updates, ip_address=request.remote,
        )

    fresh = None
    if "new_password" in body:
        new_pw = body.get("new_password", "")
        if _too_short(new_pw):
            return _too_short_response()
        auth_db.update_user(target_id, password_hash=hash_password(new_pw))
        _app_lock_password_changed(target_id, request, by=request["current_user"].get("sub"))
        # Every session of theirs ends at once, on every device (refresh tokens and live access tokens).
        own = caller.get("sub") == target_id
        fresh = _new_session(request, auth_db.get_user_by_id(target_id)) if own else None
        if not own:
            auth_db.end_sessions(target_id)
        auth_db.write_audit_log(
            caller["sub"], "admin_set_password",
            target_type="user", target_id=target_id,
            metadata={"email": target["email"]},
            ip_address=request.remote,
        )

    resp = web.json_response({"user": _user_public(auth_db.get_user_by_id(target_id))})
    if "new_password" in body and fresh:
        set_auth_cookies(resp, *fresh)
    return resp


