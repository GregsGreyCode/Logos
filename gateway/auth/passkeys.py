"""Passkeys: sign in to Logos with the phone's fingerprint or face (WebAuthn), 5 Dec.

A passkey is a key pair the phone makes for this Logos and keeps behind its fingerprint or face check. Logos keeps
the public half (gateway/auth/db.py ``passkeys``); to sign in, the phone signs a one-time challenge and Logos checks
the signature. Nothing secret is stored here and nothing typed. The password stays: it is how the first passkey is
added, and the way back in with a new or lost phone.

**Configuration**, read once at start (:func:`load`), never from a request's Host header:

- ``LOGOS_PASSKEY_RP_ID``: the name the passkeys are tied to. The host people open Logos on (``logos.example.org``),
  or a parent of it (``example.org``) so one passkey works on every Logos host under it (the Calendar app's own
  address, docs/calendar-app.md). Changing it later orphans every passkey: everyone adds theirs again.
- ``LOGOS_PASSKEY_ORIGINS``: the https addresses people open Logos on, comma separated
  (``https://logos.example.org,https://calendar.example.org``). Each must be https and on the name above or under it.
- ``LOGOS_PASSKEY_RP_NAME`` (optional): what the phone shows beside the passkey. "Logos" when unset.

Unset, or wrong, or the ``webauthn`` library missing: one clear line in the log, passkeys are off, and Logos behaves
exactly as before (the login page shows no button, Settings no section, the password works).

**What is checked**, by the ``webauthn`` library (py_webauthn; no CBOR or COSE is parsed here): the origin, the
relying party id's hash, the challenge, the signature, that the person was verified (the fingerprint or face itself,
not only a touch), and that the device's counter moved on. Challenges are made here, kept here (:class:`Challenges`),
last :data:`CHALLENGE_TTL` seconds and are used once, whether the check passes or not.

**Adding one** needs a signed-in person who typed their password in the last :data:`RECENT_TTL` seconds: at sign-in
(gateway/auth/handlers.py ``handle_login`` notes it for the session it starts), or again in Settings
(``POST /auth/passkeys/password``). The note is kept here against that session's own token, never taken from the
page's word.

**A passkey sign-in** starts the same session as a password one (gateway/auth/handlers.py ``issue_session``). Someone
removed (suspended) or not yet set up cannot sign in with one: the account's status is checked at that moment, and
the middleware turns away sessions they had (gateway/auth/middleware.py). Their passkeys are kept with the account,
so restoring them within the 30 days brings them back; deleting the account deletes them.

Routes (:func:`register`): ``GET /auth/passkeys/status`` and ``POST /auth/passkeys/login/{begin,finish}`` need no
session; the rest need one, and a CSRF token when they change something.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional
from urllib.parse import urlsplit

from aiohttp import web

import gateway.auth.db as auth_db
from gateway.auth.middleware import check_rate_limit, require_csrf
from gateway.auth.password import verify_password
from gateway.auth.tokens import set_auth_cookies

logger = logging.getLogger(__name__)

RP_ID_ENV = "LOGOS_PASSKEY_RP_ID"
ORIGINS_ENV = "LOGOS_PASSKEY_ORIGINS"
RP_NAME_ENV = "LOGOS_PASSKEY_RP_NAME"
CHALLENGE_TTL = 300        # seconds a challenge can be answered: the phone's own prompt may sit open a while
RECENT_TTL = 300           # seconds after typing the password in which a passkey can be added
MAX_PASSKEYS = 10          # per person
NAME_MAX = 40
APP_KEY = "passkeys"

_HOST = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")
_ALL_DIGITS = re.compile(r"^[0-9.]+$")


@dataclass(frozen=True)
class Config:
    rp_id: str
    origins: tuple
    rp_name: str = "Logos"


def _lib() -> Any:
    import webauthn                      # py_webauthn: pinned in pyproject.toml
    return webauthn


def load(env: Optional[Mapping[str, str]] = None, lib: Callable[[], Any] = _lib) -> tuple[Optional[Config], str]:
    """(the configuration, "") or (None, why passkeys are off). Why is "" when nothing is set at all."""
    env = os.environ if env is None else env
    rp_id = (env.get(RP_ID_ENV) or "").strip().lower().rstrip(".")
    raw = (env.get(ORIGINS_ENV) or "").strip()
    if not rp_id and not raw:
        return None, ""
    if not rp_id or not raw:
        return None, f"{RP_ID_ENV} and {ORIGINS_ENV} must both be set"
    if not _HOST.match(rp_id) or _ALL_DIGITS.match(rp_id):
        return None, f"{RP_ID_ENV} must be a host name (logos.example.org), not an address, a link or a number"
    origins = []
    for part in (x.strip() for x in raw.split(",")):
        if not part:
            continue
        try:
            u = urlsplit(part)
            host, port = (u.hostname or "").lower().rstrip("."), u.port
        except ValueError:
            return None, f"{ORIGINS_ENV}: {part!r} is not an address"
        if u.username or u.password or u.path not in ("", "/") or u.query or u.fragment or not host:
            return None, f"{ORIGINS_ENV}: {part!r} must be only https://host (and a port if it has one)"
        local = host == "localhost" and rp_id == "localhost"          # a browser treats localhost as secure: for trying it
        if u.scheme != "https" and not (local and u.scheme == "http"):
            return None, f"{ORIGINS_ENV}: {part!r} must be https"
        if host != rp_id and not host.endswith("." + rp_id):
            return None, f"{ORIGINS_ENV}: {part!r} is not {rp_id} or a host under it"
        default = 443 if u.scheme == "https" else 80
        origin = f"{u.scheme}://{host}" + (f":{port}" if port and port != default else "")
        if origin not in origins:
            origins.append(origin)
    if not origins:
        return None, f"{ORIGINS_ENV} names no address"
    try:
        lib()
    except Exception as e:                       # not installed, or it cannot load
        return None, f"the webauthn library is not available ({type(e).__name__}): reinstall Logos's Python package"
    name = " ".join((env.get(RP_NAME_ENV) or "Logos").split())[:40] or "Logos"
    return Config(rp_id, tuple(origins), name), ""


# ── what is kept in memory ────────────────────────────────────────────────────────────────────────────────────
class Challenges:
    """One-time challenges, kept here: ``new`` gives a handle for the page to bring back, ``take`` gives the
    challenge once (gone after, whatever happens next) and nothing when it is unknown, of another kind or too old."""

    def __init__(self, ttl: float = CHALLENGE_TTL, clock: Callable[[], float] = time.time, cap: int = 2000) -> None:
        self.ttl, self.clock, self.cap = ttl, clock, cap
        self._kept: dict = {}

    def _sweep(self) -> None:
        now = self.clock()
        for k in [k for k, v in self._kept.items() if v["until"] <= now]:
            del self._kept[k]
        while len(self._kept) >= self.cap:                     # many strangers asking: the oldest go first
            del self._kept[next(iter(self._kept))]

    def new(self, kind: str, challenge: bytes, user_id: str = "", note: str = "") -> str:
        self._sweep()
        handle = secrets.token_urlsafe(24)
        self._kept[handle] = {"kind": kind, "challenge": challenge, "user_id": user_id, "note": note,
                              "until": self.clock() + self.ttl}
        return handle

    def take(self, handle: Any, kind: str) -> Optional[dict]:
        got = self._kept.pop(str(handle or ""), None)
        if not got or got["kind"] != kind or got["until"] <= self.clock():
            return None
        return got


class Recent:
    """Sessions whose person typed their password a moment ago, by a hash of the session's own token."""

    def __init__(self, ttl: float = RECENT_TTL, clock: Callable[[], float] = time.time) -> None:
        self.ttl, self.clock = ttl, clock
        self._until: dict = {}

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(str(token).encode()).hexdigest()

    def note(self, token: Optional[str]) -> None:
        if not token:
            return
        now = self.clock()
        for k in [k for k, v in self._until.items() if v <= now]:
            del self._until[k]
        self._until[self._key(token)] = now + self.ttl

    def has(self, token: Optional[str]) -> bool:
        return bool(token) and self._until.get(self._key(token), 0) > self.clock()

    def forget(self, token: Optional[str]) -> None:
        if token:
            self._until.pop(self._key(token), None)


class State:
    def __init__(self, config: Optional[Config], why: str = "", clock: Callable[[], float] = time.time) -> None:
        self.config, self.why = config, why
        self.challenges = Challenges(clock=clock)
        self.recent = Recent(clock=clock)


def state_of(app: Any) -> State:
    st = app.get(APP_KEY) if hasattr(app, "get") else None
    if st is None:
        st = State(None)
        try:
            app[APP_KEY] = st
        except Exception:                 # a frozen app without it (some tests): off, and nothing kept
            pass
    return st


def enabled(app: Any) -> bool:
    return state_of(app).config is not None


def note_password(app: Any, access_token: Optional[str]) -> None:
    """The person behind this session typed their password just now. Never raises."""
    try:
        state_of(app).recent.note(access_token)      # also with passkeys off: the app lock's PIN asks the same
    except Exception:
        pass


# ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────
def _b64(data: bytes) -> str:
    import base64
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    import base64
    text = str(text or "")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def clean_name(name: Any, fallback: str = "This device") -> str:
    words = " ".join(str(name or "").split())
    words = "".join(ch for ch in words if ch.isprintable())[:NAME_MAX].strip()
    return words or fallback


def device_word(user_agent: Optional[str]) -> str:
    """A first name for a passkey, from the browser's own description; the person can change it."""
    ua = str(user_agent or "")
    for mark, word in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"), ("Macintosh", "Mac"),
                       ("Windows", "Windows computer"), ("CrOS", "Chromebook"), ("Linux", "Linux computer")):
        if mark in ua:
            return word
    return "This device"


def _public(row: Mapping[str, Any]) -> dict:
    return {"id": row["id"], "name": row["name"], "created_at": row["created_at"], "last_used_at": row.get("last_used_at")}


def _refuse(error: str, message: str, status: int) -> web.Response:
    return web.json_response({"error": error, "message": message}, status=status)


OFF = "Fingerprint sign-in is not switched on for this Logos."
TRY_AGAIN = "That took too long, or was already used. Try again."
REFUSED = "That fingerprint sign-in could not be checked. Sign in with your password."
GONE = ("This device's fingerprint sign-in is not on an account here any more. Sign in with your password; you can add "
        "it again in Settings › Sign-in.")
PASSWORD_FIRST = "Type your password first."
SLOW_DOWN = "Too many tries. Wait a minute."


def _off() -> web.Response:
    return _refuse("passkeys_off", OFF, 404)


async def _body(request: web.Request) -> dict:
    try:
        b = await request.json()
    except Exception:
        return {}
    return b if isinstance(b, dict) else {}


def _me(request: web.Request) -> Optional[dict]:
    payload = request.get("current_user") or {}
    user = auth_db.get_user_by_id(payload.get("sub") or "")
    return user if user and user.get("status") == "active" else None


def _limited(request: web.Request, n: int = 30) -> bool:
    # One count for the passkey and app lock routes together, as before; apart from signing in with a password and
    # from chat (7 Dec: ten chat messages in a minute had a new PIN refused).
    return not check_rate_limit(request.remote or "unknown", max_requests=n, window=60, scope="passkeys")


def _audit(request: web.Request, user_id: Optional[str], action: str, **meta: Any) -> None:
    auth_db.write_audit_log(user_id, action, target_type="passkey", target_id=meta.pop("passkey", None),
                            metadata=meta or None, ip_address=request.remote)


# ── no session needed ────────────────────────────────────────────────────────────────────────────────────────
async def handle_status(request: web.Request) -> web.Response:
    """GET /auth/passkeys/status — whether the login page should offer the button, and on which addresses (the
    page shows it only on one of them: on any other the device would refuse). Says nothing about anyone."""
    config = state_of(request.app).config
    return web.json_response({"enabled": config is not None, "origins": list(config.origins) if config else []})


async def handle_login_begin(request: web.Request) -> web.Response:
    """POST /auth/passkeys/login/begin — a challenge for whichever passkey of this Logos the device holds (no
    username is asked for: the passkey says whose it is)."""
    st = state_of(request.app)
    if st.config is None:
        return _off()
    if _limited(request):
        return _refuse("rate_limited", SLOW_DOWN, 429)
    wa = _lib()
    from webauthn.helpers.structs import UserVerificationRequirement
    options = wa.generate_authentication_options(rp_id=st.config.rp_id, timeout=CHALLENGE_TTL * 1000,
                                                 user_verification=UserVerificationRequirement.REQUIRED)
    handle = st.challenges.new("login", options.challenge)
    return web.json_response({"handle": handle, "publicKey": json.loads(wa.options_to_json(options))})


async def handle_login_finish(request: web.Request) -> web.Response:
    """POST /auth/passkeys/login/finish {handle, credential} — check what the device signed and start a session,
    the same one a password starts."""
    st = state_of(request.app)
    if st.config is None:
        return _off()
    if _limited(request):
        return _refuse("rate_limited", SLOW_DOWN, 429)
    b = await _body(request)
    kept = st.challenges.take(b.get("handle"), "login")            # used now, whatever follows
    credential = b.get("credential")
    if kept is None or not isinstance(credential, dict):
        return _refuse("challenge_unusable", TRY_AGAIN, 400)
    row = auth_db.get_passkey_by_credential(str(credential.get("id") or ""))
    user = auth_db.get_user_by_id(row["user_id"]) if row else None
    if not row or not user or user.get("status") != "active":
        # Removed in Settings, or the person was removed: the same answer, so nothing is learnt about accounts.
        if row:
            _audit(request, row["user_id"], "passkey_refused", passkey=row["id"], why="account not active")
        return _refuse("passkey_unknown", GONE, 401)
    if not check_assertion(request, st.config, kept["challenge"], credential, row, user):
        return _refuse("passkey_refused", REFUSED, 401)
    from gateway.auth.handlers import _user_public, issue_session
    from gateway.auth.tokens import new_sid
    sid = new_sid()
    access, raw_refresh = issue_session(request, user, sid)
    # The session is on this passkey's device: if that device has the app lock on, it applies to it, unlocked now.
    device = auth_db.lock_device_for_passkey(user["id"], row["id"])
    if device:
        auth_db.bind_session_lock(sid, user["id"], device["id"])
    auth_db.write_audit_log(user["id"], "login", target_type="passkey", target_id=row["id"],
                            metadata={"how": "passkey"}, ip_address=request.remote)
    setup_required = user["role"] == "admin" and not auth_db.is_setup_completed()
    resp = web.json_response({"user": _user_public(user), "setup_required": setup_required})
    set_auth_cookies(resp, access, raw_refresh)
    return resp


def check_assertion(request: web.Request, config: Config, challenge: bytes, credential: dict, row: Mapping[str, Any],
                    user: Mapping[str, Any]) -> bool:
    """What the device signed is right for this passkey (``row``) of this person: the library's checks (origin,
    relying party, challenge, signature, the person verified, the counter moved on), and that the passkey does not
    name another account. True, with the passkey's counter and last use kept; else False, logged and audited."""
    wa = _lib()
    try:
        handle = ((credential.get("response") or {}).get("userHandle")) or ""
        if handle and _unb64(handle) != user["id"].encode():
            raise ValueError("the passkey names another account")
        checked = wa.verify_authentication_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=config.rp_id,
            expected_origin=list(config.origins), credential_public_key=row["public_key"],
            credential_current_sign_count=int(row.get("sign_count") or 0), require_user_verification=True)
    except Exception as e:                # the library's refusals, and anything malformed
        logger.warning("passkeys: a fingerprint check was refused (%s: %s)", type(e).__name__, str(e)[:160])
        _audit(request, user["id"], "passkey_refused", passkey=row["id"], why=str(e)[:160])
        return False
    auth_db.use_passkey(row["id"], checked.new_sign_count)
    return True


# ── signed in ────────────────────────────────────────────────────────────────────────────────────────────────
async def handle_list(request: web.Request) -> web.Response:
    """GET /auth/passkeys — mine, and whether I typed my password recently enough to add one."""
    st = state_of(request.app)
    user = _me(request)
    if user is None:
        return _refuse("unauthenticated", "Sign in again.", 403)
    rows = auth_db.list_passkeys(user["id"]) if st.config is not None else []
    return web.json_response({"enabled": st.config is not None, "passkeys": [_public(r) for r in rows],
                              "origins": list(st.config.origins) if st.config else [],
                              "password_recent": st.config is not None and st.recent.has(request.cookies.get("access_token")),
                              "max": MAX_PASSKEYS, "suggested_name": device_word(request.headers.get("User-Agent"))})


async def handle_password(request: web.Request) -> web.Response:
    """POST /auth/passkeys/password {password} — type the password again, to add a passkey in the next minutes."""
    st = state_of(request.app)
    if st.config is None:
        return _off()
    user = _me(request)
    if user is None:
        return _refuse("unauthenticated", "Sign in again.", 403)
    if _limited(request, 10):
        return _refuse("rate_limited", SLOW_DOWN, 429)
    b = await _body(request)
    if not _password_ok(user, b.get("password")):
        auth_db.write_audit_log(user["id"], "passkey_password_failed", ip_address=request.remote)
        return _refuse("invalid_password", "That is not your password.", 403)
    st.recent.note(request.cookies.get("access_token"))
    return web.json_response({"ok": True, "seconds": RECENT_TTL})


def _password_ok(user: Mapping[str, Any], password: Any) -> bool:
    return isinstance(password, str) and bool(password) and verify_password(user["password_hash"], password)


async def handle_register_begin(request: web.Request) -> web.Response:
    """POST /auth/passkeys/register/begin {password?} — the options for the device to make a passkey with. Only
    for someone who typed their password in this request or in the last few minutes."""
    st = state_of(request.app)
    if st.config is None:
        return _off()
    user = _me(request)
    if user is None:
        return _refuse("unauthenticated", "Sign in again.", 403)
    if _limited(request, 20):
        return _refuse("rate_limited", SLOW_DOWN, 429)
    b = await _body(request)
    token = request.cookies.get("access_token")
    if b.get("password"):
        if not _password_ok(user, b.get("password")):
            auth_db.write_audit_log(user["id"], "passkey_password_failed", ip_address=request.remote)
            return _refuse("invalid_password", "That is not your password.", 403)
        st.recent.note(token)
    if not st.recent.has(token):
        return _refuse("password_needed", PASSWORD_FIRST, 403)
    mine = auth_db.list_passkeys(user["id"])
    if len(mine) >= MAX_PASSKEYS:
        return _refuse("too_many", f"You have {MAX_PASSKEYS} already. Remove one you no longer use first.", 409)
    wa = _lib()
    from webauthn.helpers.structs import (AttestationConveyancePreference, AuthenticatorAttachment,
                                          AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
                                          ResidentKeyRequirement, UserVerificationRequirement)
    options = wa.generate_registration_options(
        rp_id=st.config.rp_id, rp_name=st.config.rp_name, user_name=user["username"], user_id=user["id"].encode(),
        user_display_name=user.get("display_name") or user["username"], timeout=CHALLENGE_TTL * 1000,
        attestation=AttestationConveyancePreference.NONE,
        # This device's own fingerprint or face ("Add this device"); kept on the device so that signing in needs no
        # username; and the check itself, not only a touch.
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM, resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=_unb64(r["credential_id"])) for r in mine])
    handle = st.challenges.new("register", options.challenge, user["id"])
    return web.json_response({"handle": handle, "publicKey": json.loads(wa.options_to_json(options))})


async def handle_register_finish(request: web.Request) -> web.Response:
    """POST /auth/passkeys/register/finish {handle, credential, name?} — check what the device made and keep it."""
    st = state_of(request.app)
    if st.config is None:
        return _off()
    user = _me(request)
    if user is None:
        return _refuse("unauthenticated", "Sign in again.", 403)
    b = await _body(request)
    kept = st.challenges.take(b.get("handle"), "register")
    credential = b.get("credential")
    if kept is None or kept["user_id"] != user["id"] or not isinstance(credential, dict):
        return _refuse("challenge_unusable", TRY_AGAIN, 400)
    if not st.recent.has(request.cookies.get("access_token")):
        return _refuse("password_needed", PASSWORD_FIRST, 403)
    if auth_db.count_passkeys(user["id"]) >= MAX_PASSKEYS:
        return _refuse("too_many", f"You have {MAX_PASSKEYS} already. Remove one you no longer use first.", 409)
    wa = _lib()
    try:
        checked = wa.verify_registration_response(
            credential=credential, expected_challenge=kept["challenge"], expected_rp_id=st.config.rp_id,
            expected_origin=list(st.config.origins), require_user_verification=True)
    except Exception as e:
        logger.warning("passkeys: a new passkey was refused (%s: %s)", type(e).__name__, str(e)[:160])
        _audit(request, user["id"], "passkey_refused", why=str(e)[:160])
        return _refuse("passkey_refused", "This device's fingerprint sign-in could not be added. Try again.", 400)
    transports = (credential.get("response") or {}).get("transports")
    row = auth_db.add_passkey(user["id"], _b64(checked.credential_id), bytes(checked.credential_public_key),
                              checked.sign_count, transports if isinstance(transports, list) else [],
                              clean_name(b.get("name"), device_word(request.headers.get("User-Agent"))))
    if row is None:
        return _refuse("already_added", "This device is already added.", 409)
    _audit(request, user["id"], "passkey_added", passkey=row["id"], name=row["name"])
    return web.json_response({"passkey": _public(row)})


async def handle_rename(request: web.Request) -> web.Response:
    """PATCH /auth/passkeys/{id} {name}"""
    user = _me(request)
    if user is None:
        return _refuse("unauthenticated", "Sign in again.", 403)
    b = await _body(request)
    name = clean_name(b.get("name"), "")
    if not name:
        return _refuse("name_needed", "Give it a name.", 400)
    if not auth_db.rename_passkey(user["id"], request.match_info["id"], name):
        return _refuse("not_found", "That one is not there any more.", 404)
    return web.json_response({"passkey": _public(auth_db.get_passkey(user["id"], request.match_info["id"]))})


async def handle_remove(request: web.Request) -> web.Response:
    """DELETE /auth/passkeys/{id} — it stops working at the next try. The last one may go too: the password stays."""
    user = _me(request)
    if user is None:
        return _refuse("unauthenticated", "Sign in again.", 403)
    row = auth_db.get_passkey(user["id"], request.match_info["id"])
    if not row or not auth_db.remove_passkey(user["id"], row["id"]):
        return _refuse("not_found", "That one is not there any more.", 404)
    _audit(request, user["id"], "passkey_removed", passkey=row["id"], name=row["name"])
    return web.json_response({"ok": True, "left": auth_db.count_passkeys(user["id"])})


def setup(app: web.Application, env: Optional[Mapping[str, str]] = None) -> State:
    """Read the configuration once and say in the log what was found."""
    config, why = load(env)
    app[APP_KEY] = st = State(config, why)
    if config is not None:
        logger.info("passkeys: on for %s (%s)", config.rp_id, ", ".join(config.origins))
    elif why:
        logger.error("passkeys: OFF, the password still works: %s", why)
    else:
        logger.info("passkeys: off (%s and %s are not set)", RP_ID_ENV, ORIGINS_ENV)
    return st


PUBLIC_PATHS = ("/auth/passkeys/status", "/auth/passkeys/login/begin", "/auth/passkeys/login/finish")


def register(app: web.Application, env: Optional[Mapping[str, str]] = None) -> None:
    setup(app, env)
    app.router.add_get("/auth/passkeys/status", handle_status)
    app.router.add_post("/auth/passkeys/login/begin", handle_login_begin)
    app.router.add_post("/auth/passkeys/login/finish", handle_login_finish)
    app.router.add_get("/auth/passkeys", handle_list)
    app.router.add_post("/auth/passkeys/password", require_csrf(handle_password))
    app.router.add_post("/auth/passkeys/register/begin", require_csrf(handle_register_begin))
    app.router.add_post("/auth/passkeys/register/finish", require_csrf(handle_register_finish))
    app.router.add_patch("/auth/passkeys/{id}", require_csrf(handle_rename))
    app.router.add_delete("/auth/passkeys/{id}", require_csrf(handle_remove))
