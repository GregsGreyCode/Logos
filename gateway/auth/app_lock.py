"""The app lock: ask for a fingerprint or a PIN code when Logos is opened (5 Dec, part 2 of passkeys).

Optional, off unless a person turns it on, and a choice made per device (Settings › Sign-in): every time Logos is
opened there, or after 5, 15 or 60 minutes away; opened with that device's fingerprint or face (a passkey, so only
where passkeys are set up, gateway/auth/passkeys.py) or with the person's Logos PIN code (anywhere, passkeys set up
or not). The laptop is not locked because the phone is.

**It is a screen lock for the app** on a phone left on a table or lent to someone, not a second factor at sign-in:
whoever knows the password signs in as before, on any device.

**The lock is kept here, by the server**, not drawn over the page. A session knows which locked device it is on
(``session_locks``): because it turned the lock on, was started with that device's passkey, or the device said so
after a password sign-in there (which can only make a session stricter, never looser). While such a session is
locked, :func:`refusal` (called by gateway/auth/middleware.py for every request that needs a session) answers
``423 {"error": "locked"}`` to everything but what the lock screen itself needs, and the chat pass-through
(gateway/matrix_proxy.py) answers "try again". So the session behind the lock is no use for reading anything until
it is unlocked: by that device's passkey signing a fresh challenge, or by the PIN.

**The PIN** is 4 to 8 digits, one per person, kept hashed exactly as passwords are (gateway/auth/password.py: salted
and slow), never the digits, and checked only here. Setting, changing or removing it needs the password typed in
the last few minutes (the same note adding a passkey uses). A new password, or a reset by an admin, removes it
and turns off the locks only it could open. :data:`PIN_TRIES` wrong PINs in one session and that session's PIN is
refused from then on: the way in is the password, which is a full sign-in and a new session.

**When it locks.** The open page tells the server it is still in use (``POST /auth/lock/seen``, about twice a
minute while it is on screen) and when it leaves the screen. "Every time": locked at once when the page says it
left the screen, and anyway after :data:`ALWAYS_GRACE` seconds without a word from it. A number of minutes: locked
once that long has passed without a word. Once locked it stays locked until it is unlocked.

**Not touched:** the house speaker, agents and their tokens, the calendar's CalDAV address, the chat server's own
devices, phone notifications (their text is shown as before) and every address that needs no session.

**Use password instead** on the lock screen signs the session out; signing in with the password is a full sign-in
and starts a new, unlocked session.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Callable, Mapping, Optional

from aiohttp import web

import gateway.auth.db as auth_db
from gateway.auth import passkeys
from gateway.auth.middleware import require_csrf
from gateway.auth.password import hash_password, verify_password

logger = logging.getLogger(__name__)

MODES = ("always", "5", "15", "60")           # no lock is no row at all
METHODS = ("finger", "pin")
ALWAYS_GRACE = 120          # "every time": seconds without a word from the page before it is locked anyway
SLACK = 45                  # the page speaks up every ~25 s; a late word does not lock a person who is there
PIN_TRIES = 5               # wrong PINs a session may type; after that the password is the way in
_PIN = re.compile(r"^[0-9]{4,8}$")
#: What a locked session may still ask for: the lock itself, signing out, and the page's own code (no data).
OPEN_WHILE_LOCKED = frozenset({"/auth/lock/begin", "/auth/lock/finish", "/auth/lock/pin/unlock", "/auth/lock/seen"})
SHELL_PAGES = frozenset({"/", "/calendar"})

LOCKED = "Logos is locked."
NOT_HERE = "This device has no fingerprint sign-in to lock Logos with. Add it in Settings › Sign-in first."
NO_PIN = "You have no PIN code yet. Set one in Settings › Sign-in."
PIN_SHAPE = "A PIN code is 4 to 8 digits."
PIN_OUT = "Too many wrong PIN codes. Use your password instead."
PASSWORD_FIRST = "Type your password first."


def _limit(mode: str) -> int:
    return ALWAYS_GRACE if mode == "always" else int(mode) * 60 + SLACK


def _sid(payload: Optional[Mapping[str, Any]]) -> str:
    if not payload or payload.get("sub") in (None, "", "system"):
        return ""
    return str(payload.get("sid") or "")


def look(payload: Optional[Mapping[str, Any]], clock: Callable[[], float] = time.time) -> dict:
    """{"mode", "method", "locked", "device", "passkey"} for the session behind ``payload``. A session on no
    locked device: mode "" and never locked. Reading it is what notices that the time away has run out."""
    out = {"mode": "", "method": "", "locked": False, "device": "", "passkey": ""}
    sid = _sid(payload)
    if not sid:
        return out
    try:
        row = auth_db.get_session_lock(sid)
    except RuntimeError:              # no database (some tests): no lock
        return out
    if not row or row.get("user_id") != payload.get("sub") or row.get("lock_mode") not in MODES:
        return out                    # not on a locked device of theirs (or its lock was turned off or went with its passkey)
    out.update(mode=row["lock_mode"], method=row["method"], device=row["device_id"], passkey=row.get("passkey_id") or "")
    if row.get("locked"):
        out["locked"] = True
    elif clock() - int(row.get("active_at") or 0) > _limit(out["mode"]):
        auth_db.touch_session_lock(sid, locked=True)
        out["locked"] = True
    return out


def is_locked(payload: Optional[Mapping[str, Any]]) -> bool:
    return bool(_sid(payload)) and look(payload)["locked"]


def _pin_state(payload: Mapping[str, Any]) -> dict:
    """What the lock screen needs to know about the PIN: whether the person has one, and the tries this session has left."""
    try:
        has = bool(auth_db.get_pin_hash(str(payload.get("sub") or "")))
        left = max(0, PIN_TRIES - auth_db.pin_fails(_sid(payload))) if _sid(payload) else PIN_TRIES
    except RuntimeError:
        has, left = False, PIN_TRIES
    return {"has_pin": has, "pin_left": left}


def refusal(request: web.Request, payload: Mapping[str, Any]) -> Optional[web.Response]:
    """None when the request may go on; else the answer a locked session gets. The page's own shell (code, no
    data) is still served, so the lock screen can be shown; any other page goes to it."""
    path = request.path
    if path in OPEN_WHILE_LOCKED or (path == "/auth/lock" and request.method == "GET"):
        return None
    now = look(payload)
    if not now["locked"]:
        return None
    if request.method == "GET" and path in SHELL_PAGES:
        return None
    if request.method == "GET" and "text/html" in request.headers.get("Accept", ""):
        return web.HTTPFound("/")
    return web.json_response({"error": "locked", "message": LOCKED, "method": now["method"], **_pin_state(payload)},
                             status=423)


def password_changed(user_id: str, request: Optional[web.Request] = None, by: Optional[str] = None) -> None:
    """A new password for this person (their own change, an admin's, a reset link): the PIN goes, and with it the
    locks only the PIN could open. Never raises."""
    try:
        if auth_db.clear_pin(user_id):
            auth_db.write_audit_log(by or user_id, "app_lock_pin_removed", target_type="user", target_id=user_id,
                                    metadata={"why": "new password"}, ip_address=request.remote if request else None)
    except Exception:
        logger.exception("app lock: the PIN could not be cleared after a new password")


# ── routes ───────────────────────────────────────────────────────────────────────────────────────────────────
_me = passkeys._me
_no = passkeys._refuse


def _audit(request: web.Request, user_id: str, action: str, **meta: Any) -> None:
    auth_db.write_audit_log(user_id, action, target_type="app_lock", target_id=meta.pop("device", None),
                            metadata=meta or None, ip_address=request.remote)


def _answer(request: web.Request, **more: Any) -> web.Response:
    payload = request.get("current_user") or {}
    return web.json_response({**look(payload), **_pin_state(payload), "modes": list(MODES),
                              "passkeys": passkeys.enabled(request.app), "named": bool(_sid(payload)), **more})


def _recent(request: web.Request, user: Mapping[str, Any], body: Mapping[str, Any]) -> Optional[web.Response]:
    """None when the password was typed in this request or in the last few minutes; else the refusal."""
    st = passkeys.state_of(request.app)
    token = request.cookies.get("access_token")
    if body.get("password"):
        if not passkeys._password_ok(user, body.get("password")):
            auth_db.write_audit_log(user["id"], "passkey_password_failed", ip_address=request.remote)
            return _no("invalid_password", "That is not your password.", 403)
        st.recent.note(token)
    if not st.recent.has(token):
        return _no("password_needed", PASSWORD_FIRST, 403)
    return None


def _turn_on(request: web.Request, user: Mapping[str, Any], sid: str, mode: str, method: str, passkey_id: str = "") -> None:
    """This device's lock, made or changed, with this session on it, unlocked."""
    was = look(request["current_user"])
    device = auth_db.lock_device_for_passkey(user["id"], passkey_id) if method == "finger" else None
    device_id = auth_db.set_lock_device(user["id"], was["device"] or (device or {}).get("id"), mode, method, passkey_id)
    auth_db.bind_session_lock(sid, user["id"], device_id)
    if (was["mode"], was["method"]) != (mode, method):
        _audit(request, user["id"], "app_lock_on", device=device_id, when=mode, opened_by=method)


async def handle_get(request: web.Request) -> web.Response:
    """GET /auth/lock — this session's lock: the choice of the device it is on, and whether it is locked now."""
    return _answer(request)


async def handle_device(request: web.Request) -> web.Response:
    """POST /auth/lock/device {device?, passkey?} — the page says which locked device this is (its own note of it,
    or of the passkey it holds), after a password sign-in there. Only ever puts a session under a lock; one already
    on a locked device stays on it."""
    user = _me(request)
    if user is None:
        return _no("unauthenticated", "Sign in again.", 403)
    payload = request["current_user"]
    sid = _sid(payload)
    if not sid:
        return _no("refresh_first", "Try again.", 409)
    b = await passkeys._body(request)
    device = (auth_db.get_lock_device(user["id"], str(b.get("device") or ""))
              or auth_db.lock_device_for_passkey(user["id"], str(b.get("passkey") or "")))
    if device and not look(payload)["device"]:
        auth_db.bind_session_lock(sid, user["id"], device["id"])
    return _answer(request, known=bool(device))


async def handle_begin(request: web.Request) -> web.Response:
    """POST /auth/lock/begin {passkey?} — a challenge for the passkey that opens this session's device (or, turning
    a fingerprint lock on, for the passkey the page names)."""
    st = passkeys.state_of(request.app)
    if st.config is None:
        return passkeys._off()
    user = _me(request)
    if user is None:
        return _no("unauthenticated", "Sign in again.", 403)
    if passkeys._limited(request):
        return _no("rate_limited", passkeys.SLOW_DOWN, 429)
    payload = request["current_user"]
    if not _sid(payload):
        return _no("refresh_first", "Try again.", 409)
    b = await passkeys._body(request)
    now = look(payload)
    row = auth_db.get_passkey(user["id"], (now["passkey"] if now["method"] == "finger" else "") or str(b.get("passkey") or ""))
    if not row or (now["locked"] and now["method"] != "finger"):
        return _no("not_here", NOT_HERE, 404)
    wa = passkeys._lib()
    from webauthn.helpers.structs import PublicKeyCredentialDescriptor, UserVerificationRequirement
    options = wa.generate_authentication_options(
        rp_id=st.config.rp_id, timeout=passkeys.CHALLENGE_TTL * 1000,
        user_verification=UserVerificationRequirement.REQUIRED,
        allow_credentials=[PublicKeyCredentialDescriptor(id=passkeys._unb64(row["credential_id"]))])
    handle = st.challenges.new("lock", options.challenge, user["id"], note=row["id"])
    return web.json_response({"handle": handle, "publicKey": json.loads(wa.options_to_json(options))})


async def handle_finish(request: web.Request) -> web.Response:
    """POST /auth/lock/finish {handle, credential, mode?} — check what the device signed, for that one passkey of
    this session's person; then the session is unlocked. With ``mode``, this device is locked from now on, opened
    by that passkey (the way a fingerprint lock is turned on: only with a fingerprint that works)."""
    st = passkeys.state_of(request.app)
    if st.config is None:
        return passkeys._off()
    user = _me(request)
    if user is None:
        return _no("unauthenticated", "Sign in again.", 403)
    if passkeys._limited(request):
        return _no("rate_limited", passkeys.SLOW_DOWN, 429)
    payload = request["current_user"]
    sid = _sid(payload)
    b = await passkeys._body(request)
    kept = st.challenges.take(b.get("handle"), "lock")              # used now, whatever follows
    credential = b.get("credential")
    if not sid or kept is None or kept["user_id"] != user["id"] or not isinstance(credential, dict):
        return _no("challenge_unusable", passkeys.TRY_AGAIN, 400)
    mode = b.get("mode")
    if mode is not None and mode not in MODES:
        return _no("bad_mode", "Choose one of the times offered.", 400)
    row = auth_db.get_passkey(user["id"], kept["note"])
    was = look(payload)
    if was["locked"] and (mode is not None or was["method"] != "finger"):
        return _no("locked", LOCKED, 423)                            # a locked device is opened first, then changed
    if not row or (was["method"] == "finger" and was["passkey"] != row["id"]) or (mode is None and was["method"] != "finger"):
        return _no("not_here", NOT_HERE, 404)
    # Another passkey (another person's, or another device's) is not this lock's key, whatever it signed.
    if str(credential.get("id") or "") != row["credential_id"]:
        passkeys._audit(request, user["id"], "passkey_refused", passkey=row["id"], why="another passkey at the lock")
        return _no("passkey_refused", "That is not this device's fingerprint sign-in.", 401)
    if not passkeys.check_assertion(request, st.config, kept["challenge"], credential, row, user):
        return _no("passkey_refused", "That could not be checked. Try again, or use your password.", 401)
    if mode is not None:
        _turn_on(request, user, sid, mode, "finger", row["id"])
    else:
        auth_db.bind_session_lock(sid, user["id"], was["device"])        # in use, unlocked
    return _answer(request)


async def handle_pin_unlock(request: web.Request) -> web.Response:
    """POST /auth/lock/pin/unlock {pin, mode?} — the person's PIN: the session is unlocked. With ``mode``, this
    device is locked from now on, opened by the PIN (the way a PIN lock is turned on: only with a PIN they know)."""
    user = _me(request)
    if user is None:
        return _no("unauthenticated", "Sign in again.", 403)
    if passkeys._limited(request):
        return _no("rate_limited", passkeys.SLOW_DOWN, 429)
    payload = request["current_user"]
    sid = _sid(payload)
    if not sid:
        return _no("refresh_first", "Try again.", 409)
    b = await passkeys._body(request)
    mode = b.get("mode")
    if mode is not None and mode not in MODES:
        return _no("bad_mode", "Choose one of the times offered.", 400)
    was = look(payload)
    if was["locked"] and mode is not None:
        return _no("locked", LOCKED, 423)
    if mode is None and not was["mode"]:
        return _no("not_locked", "Logos is not locked on this device.", 409)
    kept = auth_db.get_pin_hash(user["id"])
    if not kept:
        return _no("no_pin", NO_PIN, 404)
    if auth_db.pin_fails(sid) >= PIN_TRIES:
        return _no("pin_locked_out", PIN_OUT, 403)
    pin = b.get("pin")
    if not (isinstance(pin, str) and _PIN.match(pin) and verify_password(kept, pin)):
        fails = auth_db.note_pin_fail(sid)
        if fails >= PIN_TRIES:
            _audit(request, user["id"], "app_lock_pin_locked_out", device=was["device"] or None, tries=fails)
            return web.json_response({"error": "pin_locked_out", "message": PIN_OUT, "pin_left": 0}, status=403)
        left = PIN_TRIES - fails
        return web.json_response({"error": "wrong_pin", "pin_left": left,
                                  "message": f"That is not your PIN code. {left} {'try' if left == 1 else 'tries'} left."},
                                 status=401)
    auth_db.forget_pin_fails(sid)
    if mode is not None:
        _turn_on(request, user, sid, mode, "pin")
    else:
        auth_db.bind_session_lock(sid, user["id"], was["device"])        # in use, unlocked
    return _answer(request)


async def handle_pin_set(request: web.Request) -> web.Response:
    """PUT /auth/lock/pin {pin, password?} — set or change my PIN. Needs the password typed lately."""
    user = _me(request)
    if user is None:
        return _no("unauthenticated", "Sign in again.", 403)
    if passkeys._limited(request, 10):
        return _no("rate_limited", passkeys.SLOW_DOWN, 429)
    b = await passkeys._body(request)
    refused = _recent(request, user, b)
    if refused is not None:
        return refused
    pin = b.get("pin")
    if not (isinstance(pin, str) and _PIN.match(pin)):
        return _no("bad_pin", PIN_SHAPE, 400)
    if len(set(pin)) == 1 or pin in "0123456789" or pin in "9876543210":
        return _no("weak_pin", "Choose a PIN code that is not one digit repeated or a run like 1234.", 400)
    changed = bool(auth_db.get_pin_hash(user["id"]))
    auth_db.set_pin(user["id"], hash_password(pin))
    sid = _sid(request["current_user"])
    if sid:
        auth_db.forget_pin_fails(sid)
    _audit(request, user["id"], "app_lock_pin_set", **({"changed": True} if changed else {}))
    return _answer(request)


async def handle_pin_remove(request: web.Request) -> web.Response:
    """DELETE /auth/lock/pin {password?} — remove my PIN; the locks only it could open are turned off. Needs the
    password typed lately."""
    user = _me(request)
    if user is None:
        return _no("unauthenticated", "Sign in again.", 403)
    if passkeys._limited(request, 10):              # it checks the password: no more guesses than setting one (7 Dec)
        return _no("rate_limited", passkeys.SLOW_DOWN, 429)
    b = await passkeys._body(request)
    refused = _recent(request, user, b)
    if refused is not None:
        return refused
    if auth_db.clear_pin(user["id"]):
        _audit(request, user["id"], "app_lock_pin_removed")
    return _answer(request)


async def handle_set(request: web.Request) -> web.Response:
    """PUT /auth/lock {mode} — change the time, or turn it off (""). Turning it on needs the fingerprint or the PIN
    (``/auth/lock/finish`` or ``/auth/lock/pin/unlock`` with ``mode``), so nobody locks themselves behind one that
    does not work."""
    user = _me(request)
    if user is None:
        return _no("unauthenticated", "Sign in again.", 403)
    payload = request["current_user"]
    b = await passkeys._body(request)
    mode = b.get("mode")
    if mode != "" and mode not in MODES:
        return _no("bad_mode", "Choose one of the times offered.", 400)
    now = look(payload)
    if not now["mode"]:
        if mode:
            return _no("proof_needed", "Give your fingerprint or PIN code to turn this on.", 403)
        return _answer(request)
    if mode == "":
        auth_db.remove_lock_device(user["id"], now["device"])
        _audit(request, user["id"], "app_lock_off", device=now["device"])
    elif mode != now["mode"]:
        auth_db.set_lock_mode(user["id"], now["device"], mode)
        auth_db.touch_session_lock(_sid(payload))
        _audit(request, user["id"], "app_lock_on", device=now["device"], when=mode, opened_by=now["method"])
    return _answer(request)


async def handle_seen(request: web.Request) -> web.Response:
    """POST /auth/lock/seen {hidden?} — the open page: still in use, or (hidden) it left the screen. Answers 423
    when the session is locked: a locked page saying it is in use changes nothing."""
    payload = request.get("current_user") or {}
    sid = _sid(payload)
    now = look(payload)
    if now["locked"]:
        return web.json_response({"error": "locked", "message": LOCKED, "method": now["method"], **_pin_state(payload)},
                                 status=423)
    if sid and now["mode"]:
        b = await passkeys._body(request)
        if b.get("hidden"):
            if now["mode"] == "always":
                auth_db.touch_session_lock(sid, locked=True)
        else:
            auth_db.touch_session_lock(sid)
    return web.json_response({"ok": True, "mode": now["mode"]})


def register(app: web.Application) -> None:
    """After passkeys.register(app). Works with passkeys set up or not (then only the PIN opens a lock)."""
    app.router.add_get("/auth/lock", handle_get)
    app.router.add_put("/auth/lock", require_csrf(handle_set))
    app.router.add_post("/auth/lock/device", require_csrf(handle_device))
    app.router.add_post("/auth/lock/begin", require_csrf(handle_begin))
    app.router.add_post("/auth/lock/finish", require_csrf(handle_finish))
    app.router.add_post("/auth/lock/pin/unlock", require_csrf(handle_pin_unlock))
    app.router.add_put("/auth/lock/pin", require_csrf(handle_pin_set))
    app.router.add_delete("/auth/lock/pin", require_csrf(handle_pin_remove))
    app.router.add_post("/auth/lock/seen", handle_seen)       # sent as the page leaves the screen: no header to add
