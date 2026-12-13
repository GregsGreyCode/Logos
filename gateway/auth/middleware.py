"""aiohttp middleware and decorators for auth and RBAC."""

import hmac
import html
import logging
import os
import time
from collections import defaultdict
from functools import wraps
from typing import Optional

from aiohttp import web

from gateway.auth.tokens import decode_access_token, TOKEN_EXPIRED
from gateway.auth.rbac import has_permission, require_admin  # noqa: F401  (require_admin: one import for routes)

logger = logging.getLogger(__name__)

# Paths that never require authentication
_PUBLIC_PATHS = frozenset({
    "/health",
    "/health/ready",
    "/api/hue",
    "/login",
    "/calendar/login",  # the same sign-in page inside the Calendar app's address (4 Dec), so it opens in that app
    "/auth/login",
    "/auth/register",  # LOG-25.7: self-service registration, gated by
                       # platform_settings.allow_registration at handler
                       # time (default off). Public so un-authed visitors
                       # can create accounts when admins flip it on.
    "/auth/registration-status",  # public read-only probe used by
                                  # login.html to decide whether to
                                  # render a "Create an account" link.
    "/auth/logout",
    "/auth/refresh",
    "/auth/passkeys/status",        # 5 Dec: fingerprint or face sign-in (gateway/auth/passkeys.py): whether it is on,
    "/auth/passkeys/login/begin",   # a one-time challenge, and the check of what the device signed. Rate limited there;
    "/auth/passkeys/login/finish",  # every other /auth/passkeys path needs a session.
    "/chat_logo.png",
    "/favicon.ico",
    "/sw.js",          # F37: the service worker (code, no data); the browser fetches it to update
    "/metrics",        # Prometheus: off unless switched on in Settings; checks its own bearer token (gateway/metrics.py)
    "/api/v2/model-pc/sync",  # the model PC's watcher asking what to run; checks its own token (gateway/model_pc.py)
    "/api/v2/model-pc/status",  # what the set-up scripts print at the end; read only, checks the PC's own token (gateway/model_pc.py)
    "/api/v2/model-pc/setup.ps1",  # the two scripts a model PC fetches to set itself up: files from the public repo,
    "/api/v2/model-pc/watch.ps1",  # nothing of this household in them (gateway/model_pc.py)
    "/api/v2/model-pc/linux-setup.sh",  # the same two for a Linux computer
    "/api/v2/model-pc/watch.py",
    "/api/v2/voice/converse",  # the house speaker (Home Assistant); checks its own token (gateway/voice_converse.py)
    "/api/v2/voice/button",  # the house speaker's button (Home Assistant); checks the same token (gateway/speaker_button.py)
    "/api/v2/voice/speakers",  # the speakers' timer sync (Home Assistant); checks the same token (gateway/speaker_timers.py)
    "/api/v2/voice/complete",  # the house speaker asking whether the words so far are a whole request; the same token (gateway/voice_complete.py)
    "/api/v2/alert-text",  # an agent's first words for a phone alert; checks the agent's own token
                           # (gateway/alert_text.py), and the sandbox may reach only this path
    "/api/v2/models-dev/api.json",  # the public models.dev catalogue, read only, for hermes in the sandboxes
                                    # (gateway/models_catalogue.py); the sandbox may reach only this path
    "/api/v2/speaker/say",  # an agent speaking up on the house speaker; checks the agent's own token
                            # (gateway/speaker_say.py), and the sandbox may reach only this path
    "/api/v2/agent-rename/ask",  # an agent asking for a new name (its person confirms); checks the
                                 # agent's own token (gateway/agent_rename.py); the sandbox reaches only this
    "/api/v2/homelab/gate",  # F27: the household agent's homelab gate; checks the agent's own token
                             # (gateway/homelab_gate.py); the sandbox reaches only this path
    "/api/v2/agent-prefs/morning",  # a person's own agent reading or setting their morning; checks the agent's
                                    # own token (gateway/agent_prefs.py); the sandbox reaches only this path
    "/api/v2/agent-prefs/calendar-type",  # a person's own agent making or changing its person's event types; the
                                          # same token (gateway/agent_prefs.py); the sandbox reaches only this path
    "/api/v2/agent-parked",  # an agent saying what it has parked until the AI computer is back: kinds, names and
                             # times, never text; its own token (gateway/parked_work.py); only this path
    "/api/v2/agent-prefs/setup",  # a person's own agent saying what is set up for its person and choosing the
                                  # Spotify speaker; the same token (gateway/agent_setup.py); only this path
    "/api/v2/fast-home",  # an agent's quick commands (lights at once, learning, undo); checks the agent's own
                          # token (gateway/fast_home_api.py); the sandbox reaches only this path
    "/api/v2/agent-panels",  # an agent showing or reading a side panel in its own chat; checks the agent's own
                             # token (gateway/agent_panels.py); the sandbox reaches only this path
    "/api/v2/skills-library",  # an agent searching or taking a shared skill; checks the agent's own token
                               # (gateway/skills_library.py); the sandbox reaches only this path
    # "/ws/worker" removed — Plan A refactor (TASKS.md #24) deleted the
    # reverse-connection WebSocket endpoint. Workers are now subprocess-
    # per-sandbox, launched via `openshell sandbox exec` from the host
    # gateway, so no sandbox traffic ever hits an auth-gated URL.
    "/invite",             # F38: the page an invited person opens; the secret travels in a JSON body
    "/auth/invite/check",  # (never in an address) and is checked, single use, by gateway/people_api.py
    "/auth/invite/accept",
    "/reset",              # 4 Dec: the page a person opens to choose a new password (People › Reset password); the
    "/auth/reset/check",   # secret travels the same way and is checked, single use, by gateway/people_api.py
    "/auth/reset/accept",
    "/api/setup/status",
    "/api/setup/complete",
    "/setup",
})

# Simple in-process rate limiter keyed by IP
_rate_store: dict[str, list[float]] = defaultdict(list)


def check_rate_limit(ip: str, max_requests: int = 30, window: int = 60, scope: str = "") -> bool:
    """Returns True if the request is allowed, False if rate limited. ``scope``: what is being limited ("login",
    "chat"), each counted by itself (7 Dec: they shared one count for an address, so ten chat messages in a minute
    had a new PIN refused, and behind one proxy everyone shared it)."""
    now = time.time()
    key = f"{scope}:{ip}" if scope else ip
    if len(_rate_store) > 2000:                    # addresses long gone are dropped, not kept for ever
        for k in [k for k, hits in _rate_store.items() if not hits or now - hits[-1] > 3600]:
            del _rate_store[k]
    hits = [t for t in _rate_store.get(key, ()) if now - t < window]
    if len(hits) >= max_requests:
        _rate_store[key] = hits
        return False
    hits.append(now)
    _rate_store[key] = hits
    return True


def get_user_from_request(request: web.Request) -> Optional[dict]:
    """Extract authenticated user payload from cookie JWT or service Bearer token."""
    # M2M / service bypass (K8s health probes, internal services)
    internal_token = (
        os.environ.get("LOGOS_INTERNAL_TOKEN")
        or ""
    )
    auth_header = request.headers.get("Authorization", "")
    if internal_token and hmac.compare_digest(auth_header.encode(), f"Bearer {internal_token}".encode()):
        return {"sub": "system", "email": "system@internal", "role": "admin"}

    token = request.cookies.get("access_token")
    if not token:
        return None
    result = decode_access_token(token)
    # Propagate the expired sentinel so auth_middleware can return a specific error
    return result


_APP_PAGES = ("/", "/calendar")


def _opens_app(request: web.Request) -> bool:
    """Someone opening the app whose 15-minute session ran out, but who signed in on this device within the week
    (the csrf cookie lasts as long as the refresh token and is cleared on signing out). They get the app's page,
    which is code and holds no data; the app's first question is answered 401, it refreshes the session and goes
    on (ui/util.js api), or goes to the sign-in page when the refresh is refused. Until 5 Dec this went to the
    sign-in page first, which refreshed and came back: a whole extra page on every opening after 15 minutes."""
    return (request.method == "GET" and request.path in _APP_PAGES and bool(request.cookies.get("csrf_token"))
            and "text/html" in request.headers.get("Accept", ""))


# 10 Dec: the addresses another site sends the browser back to, each with the page to open after signing in if the
# person really is signed out. The session cookies are SameSite=Strict, so the browser leaves them out of a request
# that another site's page started: someone who pressed "Agree" on Spotify's page came back looking signed out and
# landed on the sign-in page, their Spotify sign-in thrown away. (When Spotify sent them straight back without a
# press the browser counted the trip as started by Logos and sent the cookies, so only the first time failed.)
# Such a request is answered with a small page of Logos' own that asks for the same address again: that second
# request is started by a Logos page, so it carries the cookies, and the usual check below decides. The cookies stay
# Strict for everything; the handler is still reached only with a session, and still checks its own one-time value.
_RETURN_PATHS = {"/api/v2/spotify/callback": "/login#/settings/spotify"}
_RETURN_MARK = "again"            # in the second request's address: asked once more only, never in a circle

_RETURN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Logos</title>
<style>body{font:16px system-ui,sans-serif;margin:3rem 1.5rem;text-align:center;color:#555;background:#fafafa}
@media (prefers-color-scheme:dark){body{color:#aaa;background:#111}a{color:#9cf}}</style></head>
<body><p>Coming back to Logos…</p><p><a id="on" href="%s">Go on</a></p>
<script>
(function () {
  var to = document.getElementById('on').href;
  function go() { location.replace(to); }
  // The 15 minutes may have run out while the person was away: renew the session first, as the app does.
  fetch('/auth/me', { credentials: 'same-origin' })
    .then(function (r) { return r.ok || fetch('/auth/refresh', { method: 'POST', credentials: 'same-origin' }); })
    .then(go, go);
})();
</script></body></html>
"""


def _comes_back(request: web.Request) -> bool:
    """A browser sent back by another site, not yet asked a second time."""
    return (request.method == "GET" and request.path in _RETURN_PATHS and _RETURN_MARK not in request.query
            and "text/html" in request.headers.get("Accept", ""))


def _return_page(request: web.Request) -> web.Response:
    """The small page that asks for the same address once more, marked. Code only: it shows nothing of anyone's."""
    again = request.path_qs + ("&" if request.query_string else "?") + _RETURN_MARK + "=1"
    return web.Response(text=_RETURN_PAGE % html.escape(again, quote=True), content_type="text/html",
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "same-origin"})


def _login_for(path: str) -> str:
    """Where a page that needs signing in is sent: the Calendar app (/calendar) to its own sign-in address, which
    is inside that app's scope, so it stays in the app; an address another site sends people back to
    (_RETURN_PATHS) to the sign-in page that then opens the page they were on; everything else to /login."""
    return "/calendar/login" if path == "/calendar" else _RETURN_PATHS.get(path, "/login")


@web.middleware
async def auth_middleware(request: web.Request, handler):
    """Global middleware: public paths pass through; everything else requires a valid session."""
    path = request.path

    # /ui/ holds the dashboard's own scripts and styles: code, no data.
    if path in _PUBLIC_PATHS or path.startswith("/static/") or path.startswith("/ui/"):
        return await handler(request)

    # MCP proxy handles its own auth (bearer token + session grant check).
    # Skip cookie-redirect logic so agent HTTP clients don't get a 302.
    if path.startswith("/mcp/"):
        return await handler(request)

    # The Matrix pass-through checks the dashboard session itself: an expired one must be answered
    # 503 (try again), never 401, or the browser's Matrix client signs its device out (M1).
    if path.startswith("/_matrix/"):
        return await handler(request)

    user = get_user_from_request(request)
    if user in (TOKEN_EXPIRED, None) and _opens_app(request):
        return await handler(request)
    if user in (TOKEN_EXPIRED, None) and _comes_back(request):
        return _return_page(request)
    if user is TOKEN_EXPIRED:
        # Token present but expired — client should refresh, not re-authenticate
        accept = request.headers.get("Accept", "")
        if "text/html" in accept:
            raise web.HTTPFound(_login_for(path))
        raise web.HTTPUnauthorized(
            text='{"error":"token_expired"}',
            content_type="application/json",
        )
    if user is None:
        # Browser (HTML) request → redirect to login page
        accept = request.headers.get("Accept", "")
        if "text/html" in accept:
            raise web.HTTPFound(_login_for(path))
        raise web.HTTPUnauthorized(
            text='{"error":"unauthenticated"}',
            content_type="application/json",
        )

    if not _still_active(user):
        # F38: someone removed (suspended) or not yet set up cannot go on using a session they had.
        accept = request.headers.get("Accept", "")
        if "text/html" in accept:
            raise web.HTTPFound(_login_for(path))
        raise web.HTTPUnauthorized(text='{"error":"unauthenticated"}', content_type="application/json")
    # 5 Dec: the app lock (gateway/auth/app_lock.py). A session on a device whose person asked for their fingerprint
    # when Logos is opened is refused here until it is given: the lock is not a screen drawn over the page.
    if user.get("sid"):
        from gateway.auth import app_lock
        refused = app_lock.refusal(request, user)
        if refused is not None:
            if isinstance(refused, web.HTTPException):
                raise refused
            return refused
    request["current_user"] = user
    return await handler(request)


def _still_active(user: dict) -> bool:
    """The account behind a session is still active, and the session started after the account's last new
    password. Sessions last up to 15 minutes after a refresh, so without this a person removed from the People
    screen, or a device signed out by a password change, could keep using theirs until it ran out."""
    sub = user.get("sub")
    if not sub or sub == "system":
        return True
    try:
        import gateway.auth.db as auth_db
        row = auth_db.get_user_by_id(sub)
    except RuntimeError:              # no database (some tests): nothing to check against
        return True
    if not row or row.get("status") != "active":
        return False
    # A new password ends every session started before it (gateway/auth/db.py end_sessions).
    try:
        return int(user.get("sv") or 0) == int(row.get("session_version") or 0)
    except (TypeError, ValueError):
        return False


def require_permission(permission: str):
    """Decorator factory: 403 if the authenticated user lacks the specified permission."""
    def decorator(handler):
        @wraps(handler)
        async def wrapper(request: web.Request) -> web.Response:
            user = request.get("current_user") or get_user_from_request(request)
            if user is None:
                raise web.HTTPUnauthorized(
                    text='{"error":"unauthenticated"}',
                    content_type="application/json",
                )
            request["current_user"] = user
            if not has_permission(user.get("role", "viewer"), permission):
                raise web.HTTPForbidden(
                    text=f'{{"error":"forbidden","requires":"{permission}"}}',
                    content_type="application/json",
                )
            return await handler(request)
        return wrapper
    return decorator


def require_csrf(handler):
    """Decorator: enforce CSRF double-submit cookie check on state-changing methods."""
    @wraps(handler)
    async def wrapper(request: web.Request) -> web.Response:
        if request.method in ("POST", "PATCH", "PUT", "DELETE"):
            # Service Bearer token bypasses CSRF (machine-to-machine)
            internal_token = (
                os.environ.get("LOGOS_INTERNAL_TOKEN")
                or ""
            )
            auth_header = request.headers.get("Authorization", "")
            if internal_token and hmac.compare_digest(auth_header.encode(), f"Bearer {internal_token}".encode()):
                return await handler(request)

            cookie_token = request.cookies.get("csrf_token")
            header_token = request.headers.get("X-CSRF-Token")
            if not cookie_token or cookie_token != header_token:
                raise web.HTTPForbidden(
                    text='{"error":"csrf_invalid"}',
                    content_type="application/json",
                )
        return await handler(request)
    return wrapper
