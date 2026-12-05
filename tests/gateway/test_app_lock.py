"""The app lock (gateway/auth/app_lock.py): a session on a device whose person asked for their fingerprint when Logos
is opened is refused by the server until that device's passkey signs; off means nothing changes."""
from __future__ import annotations

import pytest
from aiohttp import web

pytest.importorskip("webauthn")

from gateway.auth import app_lock  # noqa: E402
from gateway.auth import db as auth_db  # noqa: E402
from gateway.auth.tokens import decode_access_token  # noqa: E402
from tests.gateway.test_passkeys import PASSWORD, Browser, Phone, _actions, _app, home, run  # noqa: E402,F401

SAMPLE = (("GET", "/api/v2/me"), ("GET", "/api/v2/chats"), ("POST", "/api/v2/lists"), ("GET", "/auth/me"),
          ("GET", "/auth/passkeys"), ("GET", "/_matrix/client/v3/sync"))


def _lock_app(env=None) -> web.Application:
    app = _app() if env is None else _app(env)
    from gateway.auth.handlers import handle_users_me_patch
    app.router.add_patch("/auth/me", handle_users_me_patch)
    app_lock.register(app)

    async def data(request):
        return web.json_response({"names": ["someone"], "who": request["current_user"]["sub"]})

    async def shell(request):
        return web.Response(text="<html>the page's own code</html>", content_type="text/html")

    for path in ("/api/v2/me", "/api/v2/chats"):
        app.router.add_get(path, data)
    app.router.add_post("/api/v2/lists", data)
    app.router.add_get("/", shell)
    app.router.add_get("/export", shell)
    from gateway import matrix_proxy
    app.router.add_route("*", "/_matrix/{tail:.*}", matrix_proxy.handle)
    return app


async def _unlock(b, phone, mode=None, passkey=None, signer=None):
    st, begun = await b.call("POST", "/auth/lock/begin", {"passkey": passkey} if passkey else {})
    if st != 200:
        return st, begun
    body = {"handle": begun["handle"], "credential": (signer or phone).sign(begun["publicKey"])}
    if mode is not None:
        body["mode"] = mode
    return await b.call("POST", "/auth/lock/finish", body)


async def _phone_with_lock(app, mode="always", who="gary"):
    """A browser signed in with its passkey, the lock on for that device."""
    phone, b = Phone(), Browser(app)
    await b.__aenter__()
    assert (await b.password(who))[0] == 200
    st, out = await b.add(phone)
    assert st == 200, out
    st, out = await _unlock(b, phone, mode=mode, passkey=out["passkey"]["id"])     # the page names the passkey it holds
    assert st == 200 and out["mode"] == mode and out["method"] == "finger" and out["locked"] is False, out
    return b, phone, out["passkey"]


def _sid(b) -> str:
    return decode_access_token(b.cookie("access_token"))["sid"]


def _age(b, seconds: int) -> None:
    with auth_db._conn() as conn:
        conn.execute("UPDATE session_locks SET active_at = active_at - ? WHERE sid = ?", (seconds, _sid(b)))


async def _refused_everywhere(b) -> None:
    for method, path in SAMPLE:
        st, out = await b.call(method, path, {} if method != "GET" else None)
        if path.startswith("/_matrix/"):
            assert st == 503, (path, st)                       # "try again": the chat device is not signed out
        else:
            assert st == 423 and out["error"] == "locked" and "names" not in out, (path, st, out)


# ── off means no change ───────────────────────────────────────────────────────────────────────────────────────
def test_with_the_option_off_nothing_changes(home):
    async def go():
        app, phone = _lock_app(), Phone()
        async with Browser(app) as b:
            assert (await b.password())[0] == 200
            assert (await b.add(phone))[0] == 200
            st, lock = await b.call("GET", "/auth/lock")
            assert st == 200 and lock["mode"] == "" and lock["locked"] is False and lock["modes"] == ["always", "5", "15", "60"]
            _age(b, 7 * 86400)                                  # however long away
            assert (await b.call("POST", "/auth/lock/seen", {"hidden": True}, csrf=False))[0] == 200
            for method, path in SAMPLE[:5]:
                assert (await b.call(method, path, {} if method != "GET" else None))[0] == 200, path
        # Someone with no passkey at all: a session on no device, never locked.
        async with Browser(app) as b:
            assert (await b.password("bela"))[0] == 200
            assert (await b.call("POST", "/auth/lock/seen", {"hidden": True}, csrf=False))[0] == 200
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
            assert (await b.call("PUT", "/auth/lock", {"mode": "5"}))[0] == 403          # not without a fingerprint or a PIN
    run(go())


def test_turning_it_on_needs_the_fingerprint(home):
    async def go():
        app, phone = _lock_app(), Phone()
        async with Browser(app) as b:
            assert (await b.password())[0] == 200
            st, added = await b.add(phone)
            assert st == 200
            mine = added["passkey"]["id"]
            st, out = await b.call("PUT", "/auth/lock", {"mode": "always"})
            assert st == 403 and out["error"] == "proof_needed"
            assert (await b.call("GET", "/auth/lock"))[1]["mode"] == ""
            st, out = await _unlock(b, phone, mode="soon", passkey=mine)
            assert st == 400 and out["error"] == "bad_mode"
            assert (await _unlock(b, phone, mode="15"))[0] == 404          # which passkey? the page must say
            st, out = await _unlock(b, phone, mode="15", passkey=mine)
            assert st == 200 and out["mode"] == "15" and not out["locked"]
            assert "app_lock_on" in _actions()
            # Changing the time, and turning it off, need no second fingerprint.
            assert (await b.call("PUT", "/auth/lock", {"mode": "60"}))[1]["mode"] == "60"
            assert (await b.call("PUT", "/auth/lock", {"mode": "never"}))[0] == 400
            assert (await b.call("PUT", "/auth/lock", {"mode": ""}))[1]["mode"] == ""
            assert "app_lock_off" in _actions()
            assert (await b.call("PUT", "/auth/lock", {"mode": "5"}, csrf=False))[0] == 403    # no CSRF token
    run(go())


# ── locked: refused by the server, then unlocked by that device's passkey ────────────────────────────────────
def test_every_time_locks_when_the_page_leaves_the_screen(home):
    async def go():
        app = _lock_app()
        b, phone, _ = await _phone_with_lock(app, "always")
        try:
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
            assert (await b.call("POST", "/auth/lock/seen", {}, csrf=False))[0] == 200           # in use: nothing
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
            assert (await b.call("POST", "/auth/lock/seen", {"hidden": True}, csrf=False))[0] == 200
            await _refused_everywhere(b)
            st, lock = await b.call("GET", "/auth/lock")
            assert st == 200 and lock["locked"] is True and lock["mode"] == "always"
            # A locked page saying it is in use changes nothing, nor does a refresh of the session.
            assert (await b.call("POST", "/auth/lock/seen", {}, csrf=False))[0] == 423
            assert (await b.call("POST", "/auth/refresh", csrf=False))[0] == 200
            await _refused_everywhere(b)
            # Its settings cannot be changed from behind the lock.
            assert (await b.call("PUT", "/auth/lock", {"mode": ""}))[0] == 423
            assert (await b.call("DELETE", f"/auth/passkeys/{lock['passkey']}"))[0] == 423
            # The page's own shell is still served (the lock screen is shown by it); any other page goes to it.
            r = await b.client.get("/", headers={"Accept": "text/html"})
            assert r.status == 200 and "own code" in await r.text()
            r = await b.client.get("/export", headers={"Accept": "text/html"}, allow_redirects=False)
            assert r.status == 302 and r.headers["Location"] == "/"
            st, out = await _unlock(b, phone)
            assert st == 200 and out["locked"] is False and out["mode"] == "always"
            for method, path in SAMPLE[:5]:
                assert (await b.call(method, path, {} if method != "GET" else None))[0] == 200, path
        finally:
            await b.__aexit__()
    run(go())


def test_every_time_locks_anyway_after_no_word_from_the_page(home):
    async def go():
        app = _lock_app()
        b, phone, _ = await _phone_with_lock(app, "always")
        try:
            _age(b, app_lock.ALWAYS_GRACE - 20)
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
            _age(b, 60)                                          # closed without a goodbye, a while ago
            await _refused_everywhere(b)
        finally:
            await b.__aexit__()
    run(go())


@pytest.mark.parametrize("mode", ["5", "15", "60"])
def test_minutes_away_lock_after_that_long_and_not_before(home, mode):
    async def go():
        app = _lock_app()
        b, phone, _ = await _phone_with_lock(app, mode)
        try:
            # Leaving the screen does not lock it by itself; only the time does.
            assert (await b.call("POST", "/auth/lock/seen", {"hidden": True}, csrf=False))[0] == 200
            _age(b, int(mode) * 60 - 30)
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
            # In use again: the time starts over.
            assert (await b.call("POST", "/auth/lock/seen", {}, csrf=False))[0] == 200
            _age(b, int(mode) * 60 - 30)
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
            _age(b, 120)
            await _refused_everywhere(b)
            # Locked stays locked however the clock reads later, until the fingerprint.
            with auth_db._conn() as conn:
                conn.execute("UPDATE session_locks SET active_at = active_at + 999999 WHERE sid = ?", (_sid(b),))
            await _refused_everywhere(b)
            assert (await _unlock(b, phone))[0] == 200
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
        finally:
            await b.__aexit__()
    run(go())


def test_a_passkey_sign_in_on_that_device_is_under_its_lock(home):
    async def go():
        app = _lock_app()
        b, phone, pid = await _phone_with_lock(app, "5")
        try:
            await b.sign_out()
            st, _ = await b.finger(phone)                         # a new session, started with the passkey: unlocked
            assert st == 200
            st, lock = await b.call("GET", "/auth/lock")
            assert lock["mode"] == "5" and lock["passkey"] == pid and lock["locked"] is False
            _age(b, 6 * 60)
            await _refused_everywhere(b)
        finally:
            await b.__aexit__()
    run(go())


def test_a_password_sign_in_is_a_full_sign_in_and_the_device_can_say_which_it_is(home):
    async def go():
        app = _lock_app()
        b, phone, pid = await _phone_with_lock(app, "always")
        try:
            assert (await b.call("POST", "/auth/lock/seen", {"hidden": True}, csrf=False))[0] == 200
            await _refused_everywhere(b)
            await b.sign_out()                                    # "Use password instead"
            assert (await b.password())[0] == 200
            assert (await b.call("GET", "/api/v2/me"))[0] == 200  # a new session, unlocked, on no device yet
            assert (await b.call("GET", "/auth/lock"))[1]["mode"] == ""
            # The page says which passkey this device holds: the session is under that device's lock from then on.
            st, lock = await b.call("POST", "/auth/lock/device", {"passkey": pid})
            assert st == 200 and lock["mode"] == "always" and lock["locked"] is False and lock["passkey"] == pid
            assert (await b.call("POST", "/auth/lock/seen", {"hidden": True}, csrf=False))[0] == 200
            await _refused_everywhere(b)
            assert (await b.call("POST", "/auth/lock/device", {"passkey": "pk_nothing"}))[0] == 423
        finally:
            await b.__aexit__()
    run(go())


def test_the_device_note_never_moves_a_session_off_its_lock(home):
    async def go():
        app = _lock_app()
        b, phone, pid = await _phone_with_lock(app, "5")
        try:
            other = Phone()
            st, out = await b.add(other, name="Another", password=PASSWORD)
            assert st == 200, out
            st, lock = await b.call("POST", "/auth/lock/device", {"passkey": out["passkey"]["id"]})
            assert st == 200 and lock["passkey"] == pid and lock["mode"] == "5"
            st, lock = await b.call("POST", "/auth/lock/device", {"passkey": "pk_nothing", "device": "ld_nothing"})
            assert st == 200 and lock["known"] is False and lock["passkey"] == pid
        finally:
            await b.__aexit__()
    run(go())


# ── what does not open it ────────────────────────────────────────────────────────────────────────────────────
def test_another_persons_passkey_does_not_unlock_it(home):
    async def go():
        app = _lock_app()
        b, phone, pid = await _phone_with_lock(app, "always")
        theirs = Phone()
        async with Browser(app) as other:
            assert (await other.password("bela"))[0] == 200
            st, added = await other.add(theirs)
            assert st == 200
        try:
            assert (await b.call("POST", "/auth/lock/seen", {"hidden": True}, csrf=False))[0] == 200
            # The challenge is for this device's own passkey; another person's signs it all the same.
            st, begun = await b.call("POST", "/auth/lock/begin", {"passkey": added["passkey"]["id"]})
            assert st == 200 and [c["id"] for c in begun["publicKey"]["allowCredentials"]] != []
            assert begun["publicKey"]["userVerification"] == "required"
            st, out = await b.call("POST", "/auth/lock/finish", {"handle": begun["handle"], "credential": theirs.sign(begun["publicKey"])})
            assert st == 401 and out["error"] == "passkey_refused"
            await _refused_everywhere(b)
            # The same person's passkey from another device of theirs is not this lock's key either.
            mine_elsewhere = Phone()
            async with Browser(app) as laptop:
                assert (await laptop.password())[0] == 200
                assert (await laptop.add(mine_elsewhere, name="Laptop"))[0] == 200
            st, begun = await b.call("POST", "/auth/lock/begin", {})
            st, out = await b.call("POST", "/auth/lock/finish", {"handle": begun["handle"], "credential": mine_elsewhere.sign(begun["publicKey"])})
            assert st == 401
            await _refused_everywhere(b)
            assert "passkey_refused" in _actions()
            assert (await _unlock(b, phone))[0] == 200
        finally:
            await b.__aexit__()
    run(go())


def test_a_challenge_unlocks_once_and_only_its_own_session(home):
    async def go():
        app = _lock_app()
        b, phone, pid = await _phone_with_lock(app, "always")
        try:
            assert (await b.call("POST", "/auth/lock/seen", {"hidden": True}, csrf=False))[0] == 200
            st, begun = await b.call("POST", "/auth/lock/begin", {})
            signed = phone.sign(begun["publicKey"])
            # Not verified (a touch without the fingerprint): refused, and the challenge is spent.
            weak = Phone()
            weak.key, weak.cred, weak.user_handle, weak.verified, weak.count = phone.key, phone.cred, phone.user_handle, False, phone.count
            st, again = await b.call("POST", "/auth/lock/begin", {})
            assert (await b.call("POST", "/auth/lock/finish", {"handle": again["handle"], "credential": weak.sign(again["publicKey"])}))[0] == 401
            assert (await b.call("POST", "/auth/lock/finish", {"handle": again["handle"], "credential": signed}))[0] == 400
            await _refused_everywhere(b)
            # A sign-in challenge is not an unlock challenge.
            login = await b.begin()
            assert (await b.call("POST", "/auth/lock/finish", {"handle": login["handle"], "credential": phone.sign(login["publicKey"])}))[0] == 400
            # Another signed-in person cannot spend this one's challenge.
            st, begun = await b.call("POST", "/auth/lock/begin", {})
            async with Browser(app) as other:
                assert (await other.password("bela"))[0] == 200
                st, out = await other.call("POST", "/auth/lock/finish", {"handle": begun["handle"], "credential": phone.sign(begun["publicKey"])})
                assert st == 400
            await _refused_everywhere(b)
            assert (await b.call("POST", "/auth/lock/begin", {}, csrf=False))[0] == 403           # no CSRF token
            assert (await _unlock(b, phone))[0] == 200
        finally:
            await b.__aexit__()
    run(go())


def test_removing_the_passkey_takes_its_lock_with_it_and_other_devices_are_not_locked(home):
    async def go():
        app = _lock_app()
        b, phone, pid = await _phone_with_lock(app, "5")
        try:
            # The same person on a laptop with no passkey: not under the phone's lock.
            async with Browser(app) as laptop:
                assert (await laptop.password())[0] == 200
                with auth_db._conn() as conn:
                    conn.execute("UPDATE session_locks SET active_at = active_at - 99999")
                assert (await laptop.call("GET", "/api/v2/me"))[0] == 200
                await _refused_everywhere(b)
                # Removed from the laptop (a lost phone): the lock goes with it; that session is plain again.
                assert (await laptop.call("DELETE", f"/auth/passkeys/{pid}"))[0] == 200
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
            assert (await b.call("GET", "/auth/lock"))[1] == {**(await b.call("GET", "/auth/lock"))[1], "mode": "", "locked": False, "passkey": ""}
        finally:
            await b.__aexit__()
    run(go())


def test_a_removed_person_is_turned_away_before_the_lock_is_even_asked(home):
    async def go():
        app = _lock_app()
        b, phone, pid = await _phone_with_lock(app, "always", who="bela")
        try:
            auth_db.update_user(auth_db.get_user_by_username("bela")["id"], status="suspended")
            assert (await b.call("GET", "/auth/lock"))[0] == 401
            assert (await b.call("POST", "/auth/lock/begin", {}))[0] == 401
        finally:
            await b.__aexit__()
    run(go())


def test_sessions_from_before_have_no_name_until_their_next_refresh(home):
    async def go():
        from gateway.auth.tokens import issue_access_token
        app, phone = _lock_app(), Phone()
        async with Browser(app) as b:
            assert (await b.password())[0] == 200
            assert (await b.add(phone))[0] == 200
            user = auth_db.get_user_by_username("gary")
            named = b.cookie("access_token")
            b.jar.update_cookies({"access_token": issue_access_token(user["id"], user["email"], user["role"],
                                                                     user.get("session_version") or 0)},
                                 response_url=b.client.make_url("/"))
            st, lock = await b.call("GET", "/auth/lock")
            assert st == 200 and lock["named"] is False and lock["mode"] == ""
            assert (await b.call("POST", "/auth/lock/begin", {}))[1]["error"] == "refresh_first"
            assert (await b.call("POST", "/auth/refresh", csrf=False))[0] == 200          # the page does this, then asks again
            assert decode_access_token(b.cookie("access_token"))["sid"] == decode_access_token(named)["sid"]
            assert (await b.call("GET", "/auth/lock"))[1]["named"] is True
    run(go())


def test_the_name_of_a_session_survives_its_refreshes(home):
    async def go():
        app = _lock_app()
        b, phone, pid = await _phone_with_lock(app, "15")
        try:
            sid = _sid(b)
            for _ in range(2):
                assert (await b.call("POST", "/auth/refresh", csrf=False))[0] == 200
            assert _sid(b) == sid and (await b.call("GET", "/auth/lock"))[1]["mode"] == "15"
        finally:
            await b.__aexit__()
    run(go())


def test_a_new_password_keeps_this_device_under_its_lock(home):
    async def go():
        app = _lock_app()
        b, phone, pid = await _phone_with_lock(app, "15")
        try:
            sid = _sid(b)
            st, out = await b.call("PATCH", "/auth/me", {"current_password": PASSWORD, "new_password": PASSWORD + " two"})
            assert st == 200, out
            assert _sid(b) == sid                                   # a fresh session for this device, the same name
            lock = (await b.call("GET", "/auth/lock"))[1]
            assert lock["mode"] == "15" and lock["passkey"] == pid and lock["locked"] is False
            _age(b, 16 * 60)
            await _refused_everywhere(b)
            assert (await _unlock(b, phone))[0] == 200
        finally:
            await b.__aexit__()
    run(go())


# ── the PIN code ─────────────────────────────────────────────────────────────────────────────────────────────
PIN = "4071"


async def _pin_phone(app, mode="always", who="gary", pin=PIN):
    """A browser signed in with the password, a PIN set, the lock on for this device, opened by the PIN."""
    b = Browser(app)
    await b.__aenter__()
    assert (await b.password(who))[0] == 200
    st, out = await b.call("PUT", "/auth/lock/pin", {"pin": pin})          # the password was typed a moment ago
    assert st == 200 and out["has_pin"] is True, out
    st, out = await b.call("POST", "/auth/lock/pin/unlock", {"pin": pin, "mode": mode})
    assert st == 200 and out["mode"] == mode and out["method"] == "pin" and out["locked"] is False, out
    return b, out["device"]


async def _away(b):
    assert (await b.call("POST", "/auth/lock/seen", {"hidden": True}, csrf=False))[0] == 200


def test_a_pin_lock_works_with_passkeys_not_set_up_at_all(home):
    async def go():
        app = _lock_app(env={})
        b, device = await _pin_phone(app, "always")
        try:
            st, lock = await b.call("GET", "/auth/lock")
            assert lock["passkeys"] is False and lock["method"] == "pin" and lock["pin_left"] == 5
            assert (await b.call("POST", "/auth/lock/begin", {}))[0] == 404          # no fingerprint here
            await _away(b)
            await _refused_everywhere(b)
            st, out = await b.call("GET", "/api/v2/me")
            assert out["method"] == "pin" and out["has_pin"] is True and out["pin_left"] == 5      # what the lock screen needs
            st, out = await b.call("POST", "/auth/lock/pin/unlock", {"pin": "1111"})
            assert st == 401 and out["error"] == "wrong_pin" and out["pin_left"] == 4 and "4 tries left" in out["message"]
            await _refused_everywhere(b)
            assert (await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN}, csrf=False))[0] == 403    # no CSRF token
            st, out = await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN})
            assert st == 200 and out["locked"] is False and out["pin_left"] == 5        # a right PIN forgets the wrong ones
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
            assert "app_lock_on" in _actions() and "app_lock_pin_set" in _actions()
        finally:
            await b.__aexit__()
    run(go())


def test_the_pin_is_kept_hashed_and_never_in_the_audit_log(home):
    async def go():
        app = _lock_app(env={})
        b, device = await _pin_phone(app, "5")
        try:
            user = auth_db.get_user_by_username("gary")
            kept = auth_db.get_pin_hash(user["id"])
            assert kept.startswith("$argon2") and PIN not in kept
            assert kept != auth_db.get_user_by_id(user["id"])["password_hash"]
            await b.call("POST", "/auth/lock/pin/unlock", {"pin": "9999"})
            import json as _json
            assert PIN not in _json.dumps(auth_db.list_audit(limit=50)) and "9999" not in _json.dumps(auth_db.list_audit(limit=50))
        finally:
            await b.__aexit__()
    run(go())


def test_five_wrong_pins_and_only_the_password_gets_in(home):
    async def go():
        app = _lock_app(env={})
        b, device = await _pin_phone(app, "always")
        try:
            await _away(b)
            for left in (4, 3, 2, 1):
                st, out = await b.call("POST", "/auth/lock/pin/unlock", {"pin": "1357"})
                assert st == 401 and out["pin_left"] == left
            st, out = await b.call("POST", "/auth/lock/pin/unlock", {"pin": "1357"})
            assert st == 403 and out["error"] == "pin_locked_out" and out["pin_left"] == 0
            # The right PIN is refused too now, in this session.
            st, out = await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN})
            assert st == 403 and out["error"] == "pin_locked_out"
            await _refused_everywhere(b)
            assert (await b.call("GET", "/auth/lock"))[1]["pin_left"] == 0
            assert _actions().count("app_lock_pin_locked_out") == 1
            # The password: a full sign-in, a new session, unlocked; said to be on this device, it is under its
            # lock again with its own five tries.
            await b.sign_out()
            assert (await b.password())[0] == 200
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
            st, lock = await b.call("POST", "/auth/lock/device", {"device": device})
            assert st == 200 and lock["known"] and lock["mode"] == "always" and lock["pin_left"] == 5 and not lock["locked"]
            await _away(b)
            await _refused_everywhere(b)
            assert (await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN}))[0] == 200
        finally:
            await b.__aexit__()
    run(go())


def test_setting_changing_and_removing_the_pin_need_the_password_typed_lately(home):
    async def go():
        from gateway.auth import passkeys as pk
        app = _lock_app(env={})
        async with Browser(app) as b:
            assert (await b.password())[0] == 200
            for bad in ("123", "123456789", "12a4", "", None, 4071):
                assert (await b.call("PUT", "/auth/lock/pin", {"pin": bad}))[0] == 400, bad
            from gateway.auth.middleware import _rate_store
            _rate_store.clear()                                   # (setting a PIN is rate limited; this is many tries)
            for weak in ("1111", "1234", "8765"):
                assert (await b.call("PUT", "/auth/lock/pin", {"pin": weak}))[1]["error"] == "weak_pin"
            assert (await b.call("PUT", "/auth/lock/pin", {"pin": PIN}, csrf=False))[0] == 403
            assert (await b.call("PUT", "/auth/lock/pin", {"pin": PIN}))[0] == 200
            _rate_store.clear()
            # A while later: the note that the password was typed has run out.
            pk.state_of(app).recent.forget(b.cookie("access_token"))
            st, out = await b.call("PUT", "/auth/lock/pin", {"pin": "2468"})
            assert st == 403 and out["error"] == "password_needed"
            assert (await b.call("DELETE", "/auth/lock/pin", {}))[1]["error"] == "password_needed"
            assert (await b.call("PUT", "/auth/lock/pin", {"pin": "2468", "password": "not it"}))[1]["error"] == "invalid_password"
            assert (await b.call("PUT", "/auth/lock/pin", {"pin": "2468", "password": PASSWORD}))[0] == 200
            # The new one is the PIN now; the old one is not.
            assert (await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN, "mode": "5"}))[0] == 401
            st, out = await b.call("POST", "/auth/lock/pin/unlock", {"pin": "2468", "mode": "5"})
            assert st == 200 and out["mode"] == "5"
            # Removed: the lock only it could open is off.
            st, out = await b.call("DELETE", "/auth/lock/pin", {})
            assert st == 200 and out["has_pin"] is False and out["mode"] == ""
            assert (await b.call("POST", "/auth/lock/pin/unlock", {"pin": "2468", "mode": "5"}))[1]["error"] == "no_pin"
            acts = _actions()
            assert acts.count("app_lock_pin_set") == 2 and "app_lock_pin_removed" in acts
    run(go())


def test_a_new_password_or_an_admin_reset_removes_the_pin_and_its_locks(home):
    async def go():
        app = _lock_app(env={})
        b, device = await _pin_phone(app, "15")
        try:
            st, out = await b.call("PATCH", "/auth/me", {"current_password": PASSWORD, "new_password": PASSWORD + " two"})
            assert st == 200, out
            lock = (await b.call("GET", "/auth/lock"))[1]
            assert lock["has_pin"] is False and lock["mode"] == "" and lock["locked"] is False
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
            assert "app_lock_pin_removed" in _actions()
        finally:
            await b.__aexit__()
        # The same when a password is set for them (gateway/auth/app_lock.py password_changed is what each path calls).
        b, device = await _pin_phone(app, "15", who="bela")
        try:
            user = auth_db.get_user_by_username("bela")
            app_lock.password_changed(user["id"])
            assert auth_db.get_pin_hash(user["id"]) is None and auth_db.get_lock_device(user["id"], device) is None
        finally:
            await b.__aexit__()
    run(go())


def test_a_fingerprint_lock_also_opens_with_the_pin_once_one_is_set_and_not_before(home):
    async def go():
        app = _lock_app()
        b, phone, pid = await _phone_with_lock(app, "always")
        try:
            await _away(b)
            st, out = await b.call("GET", "/api/v2/me")
            assert st == 423 and out["method"] == "finger" and out["has_pin"] is False      # no "Use PIN instead" to show
            assert (await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN}))[1]["error"] == "no_pin"
            assert (await b.call("PUT", "/auth/lock/pin", {"pin": PIN, "password": PASSWORD}))[0] == 423    # not from behind the lock
            assert (await _unlock(b, phone))[0] == 200
            assert (await b.call("PUT", "/auth/lock/pin", {"pin": PIN, "password": PASSWORD}))[0] == 200
            await _away(b)
            assert (await b.call("GET", "/api/v2/me"))[1]["has_pin"] is True
            st, out = await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN})
            assert st == 200 and out["locked"] is False and out["method"] == "finger"        # still a fingerprint lock
            # A new password takes the PIN but leaves the fingerprint lock.
            assert (await b.call("PATCH", "/auth/me", {"current_password": PASSWORD, "new_password": PASSWORD + " two"}))[0] == 200
            lock = (await b.call("GET", "/auth/lock"))[1]
            assert lock["mode"] == "always" and lock["method"] == "finger" and lock["has_pin"] is False
        finally:
            await b.__aexit__()
    run(go())


def test_a_pin_lock_is_not_opened_by_a_fingerprint_and_the_way_it_opens_can_be_changed(home):
    async def go():
        app, phone = _lock_app(), Phone()
        async with Browser(app) as b:
            assert (await b.password())[0] == 200
            st, added = await b.add(phone)
            assert st == 200
            assert (await b.call("PUT", "/auth/lock/pin", {"pin": PIN}))[0] == 200
            st, out = await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN, "mode": "always"})
            assert st == 200 and out["method"] == "pin"
            device = out["device"]
            await _away(b)
            assert (await b.call("POST", "/auth/lock/begin", {"passkey": added["passkey"]["id"]}))[0] == 404
            await _refused_everywhere(b)
            # Nor can the way it opens be changed from behind the lock.
            assert (await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN, "mode": "5"}))[0] == 423
            assert (await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN}))[0] == 200
            # Unlocked: change it to the fingerprint (the same device, not a second lock).
            st, out = await _unlock(b, phone, mode="5", passkey=added["passkey"]["id"])
            assert st == 200 and out["method"] == "finger" and out["mode"] == "5" and out["device"] == device
            _age(b, 6 * 60)
            await _refused_everywhere(b)
            assert (await _unlock(b, phone))[0] == 200
            # And off: nothing left of it.
            st, out = await b.call("PUT", "/auth/lock", {"mode": ""})
            assert st == 200 and out["mode"] == "" and out["device"] == ""
            assert auth_db.get_lock_device(auth_db.get_user_by_username("gary")["id"], device) is None
            _age(b, 99999)
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
    run(go())


def test_another_persons_pin_does_not_open_my_lock(home):
    async def go():
        app = _lock_app(env={})
        b, device = await _pin_phone(app, "always")
        async with Browser(app) as other:
            assert (await other.password("bela"))[0] == 200
            assert (await other.call("PUT", "/auth/lock/pin", {"pin": "8642"}))[0] == 200
            # Nor can they put their session on my device.
            assert (await other.call("POST", "/auth/lock/device", {"device": device}))[1]["known"] is False
        try:
            await _away(b)
            assert (await b.call("POST", "/auth/lock/pin/unlock", {"pin": "8642"}))[0] == 401
            await _refused_everywhere(b)
        finally:
            await b.__aexit__()
    run(go())


def test_opening_the_app_after_the_session_ran_out_is_still_behind_the_lock(home):
    """The straight-to-app path (middleware _opens_app): with the 15 minutes run out the app's page is served as it
    is (code, no data); the page then refreshes the session, and the refreshed session is the same locked one."""
    async def go():
        app = _lock_app(env={})
        b, device = await _pin_phone(app, "5")
        try:
            _age(b, 6 * 60)
            b.jar.update_cookies({"access_token": "ran.out.long.ago"}, response_url=b.client.make_url("/"))
            r = await b.client.get("/", headers={"Accept": "text/html"}, allow_redirects=False)
            assert r.status == 200 and "the page's own code" in await r.text()
            r = await b.client.get("/api/v2/me")
            assert r.status == 401                                             # the page refreshes on this
            assert (await b.call("POST", "/auth/refresh", csrf=False))[0] == 200
            await _refused_everywhere(b)
            assert (await b.call("POST", "/auth/lock/pin/unlock", {"pin": PIN}))[0] == 200
            assert (await b.call("GET", "/api/v2/me"))[0] == 200
        finally:
            await b.__aexit__()
    run(go())
