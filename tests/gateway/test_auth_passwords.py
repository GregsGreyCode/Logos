"""Passwords and sessions (4 Dec security pass): one shortest password everywhere, a new password signs out
the other devices, and a lock that ran out starts the wrong-password count again."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import people, setup_handlers
from gateway.auth import db as auth_db
from gateway.auth import handlers
from gateway.auth.handlers import (
    handle_login, handle_logout, handle_me, handle_refresh, handle_register,
    handle_users_me_patch, handle_users_patch, handle_users_post,
)
from gateway.auth.middleware import _rate_store, auth_middleware, require_csrf, require_permission
from gateway.auth.password import MIN_PASSWORD_LENGTH, hash_password

ROOT = Path(__file__).resolve().parents[2]
GOOD = "correct-horse"
NEW = "a-new-password"


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    monkeypatch.setenv("LOGOS_JWT_SECRET", "test-secret-passwords")
    monkeypatch.delenv("LOGOS_INTERNAL_TOKEN", raising=False)
    _rate_store.clear()
    auth_db.init_db(tmp_path)
    admin = auth_db.create_user("admin@example.com", "admin", hash_password(GOOD), role="admin")
    member = auth_db.create_user("member@example.com", "member", hash_password(GOOD), role="user")
    return {"admin": admin, "member": member}


def _app() -> web.Application:
    app = web.Application(middlewares=[auth_middleware])
    app.router.add_post("/auth/login", handle_login)
    app.router.add_post("/auth/logout", handle_logout)
    app.router.add_post("/auth/refresh", handle_refresh)
    app.router.add_post("/auth/register", handle_register)
    app.router.add_get("/auth/me", handle_me)
    app.router.add_patch("/users/me", handle_users_me_patch)
    mu = require_permission("manage_users")
    app.router.add_post("/users", mu(require_csrf(handle_users_post)))
    app.router.add_patch("/users/{id}", mu(require_csrf(handle_users_patch)))
    return app


def _run(flow):
    async def main():
        server = TestServer(_app())
        async with TestClient(server, cookie_jar=aiohttp.CookieJar(unsafe=True)) as a, \
                TestClient(server, cookie_jar=aiohttp.CookieJar(unsafe=True)) as b, \
                TestClient(server, cookie_jar=aiohttp.CookieJar(unsafe=True)) as c:
            return await flow(a, b, c)
    return asyncio.run(main())


def _cookie(client, name):
    for c in client.session.cookie_jar:
        if c.key == name:
            return c.value
    return None


def _csrf(client):
    return {"X-CSRF-Token": _cookie(client, "csrf_token")}


async def _login(client, who, password=GOOD):
    return await client.post("/auth/login", json={"email": who, "password": password})


# ── 1. a new password signs out the other devices ─────────────────────────────

def test_changing_your_password_signs_out_your_other_devices(db):
    async def flow(phone, laptop, other):
        for c in (phone, laptop):
            assert (await _login(c, "member")).status == 200
        assert (await _login(other, "admin")).status == 200
        old_refresh = _cookie(laptop, "refresh_token")

        r = await phone.patch("/users/me", json={"current_password": GOOD, "new_password": NEW})
        assert r.status == 200
        assert (await r.json())["other_sessions_ended"] is True

        # This device stays signed in, and can refresh.
        assert (await phone.get("/auth/me")).status == 200
        assert (await phone.post("/auth/refresh")).status == 200
        assert (await phone.get("/auth/me")).status == 200
        # The other device is out at once: its live session and its refresh token.
        assert (await laptop.get("/auth/me")).status == 401
        assert (await laptop.post("/auth/refresh", cookies={"refresh_token": old_refresh})).status == 401
        # Someone else's session is untouched.
        assert (await other.get("/auth/me")).status == 200
        # The new password works on the other device; the old one does not.
        assert (await _login(laptop, "member")).status == 401
        assert (await _login(laptop, "member", NEW)).status == 200
        assert (await laptop.get("/auth/me")).status == 200
    _run(flow)


def test_a_wrong_current_password_ends_nothing(db):
    async def flow(phone, laptop, _):
        for c in (phone, laptop):
            assert (await _login(c, "member")).status == 200
        r = await phone.patch("/users/me", json={"current_password": "not-it-at-all", "new_password": NEW})
        assert r.status == 403
        assert (await laptop.get("/auth/me")).status == 200
        assert (await laptop.post("/auth/refresh")).status == 200
    _run(flow)


def test_an_admin_setting_a_password_ends_every_session_of_that_person(db):
    async def flow(admin, phone, laptop):
        assert (await _login(admin, "admin")).status == 200
        for c in (phone, laptop):
            assert (await _login(c, "member")).status == 200
        refresh = _cookie(phone, "refresh_token")
        r = await admin.patch(f"/users/{db['member']['id']}", headers=_csrf(admin), json={"new_password": NEW})
        assert r.status == 200
        for c in (phone, laptop):
            assert (await c.get("/auth/me")).status == 401
        assert (await phone.post("/auth/refresh", cookies={"refresh_token": refresh})).status == 401
        assert (await admin.get("/auth/me")).status == 200          # the admin's own session goes on
        assert (await _login(phone, "member", NEW)).status == 200
    _run(flow)


def test_an_admin_setting_their_own_password_keeps_this_device(db):
    async def flow(admin, laptop, _):
        for c in (admin, laptop):
            assert (await _login(c, "admin")).status == 200
        r = await admin.patch(f"/users/{db['admin']['id']}", headers=_csrf(admin), json={"new_password": NEW})
        assert r.status == 200
        assert (await admin.get("/auth/me")).status == 200
        assert (await laptop.get("/auth/me")).status == 401
    _run(flow)


# ── 2. lockout: a lock that ran out starts the count again ────────────────────

def test_lock_that_ran_out_starts_the_count_again(db, monkeypatch):
    clock = {"ms": 1_000_000_000_000}
    monkeypatch.setattr(handlers, "_now_ms", lambda: clock["ms"])

    async def refused(r):
        # 7 Dec: a locked sign-in is answered exactly as a wrong password is (it was 423 account_locked).
        return r.status == 401 and await r.json() == {"error": "invalid_credentials"}

    async def flow(c, _b, _c):
        for _ in range(handlers._LOCKOUT_MAX_FAILURES - 1):
            assert (await _login(c, "member", "wrong-wrong")).status == 401
        assert (await _login(c, "member", "wrong-wrong")).status == 401     # the tenth: now locked
        assert await refused(await _login(c, "member"))                     # even the right one waits
        clock["ms"] += handlers._LOCKOUT_DURATION_MS - 1000
        assert await refused(await _login(c, "member"))                     # still locked

        clock["ms"] += 2000                                                 # the lock has run out
        # One wrong password no longer locks again: the count starts from nothing.
        assert (await _login(c, "member", "wrong-wrong")).status == 401
        assert (await _login(c, "member", "wrong-wrong")).status == 401
        row = auth_db.get_user_by_id(db["member"]["id"])
        assert not row["locked_until"] and not auth_db.login_locked_until(db["member"]["id"], "127.0.0.1")
        # Brute force is still held: ten in all locks again.
        for _ in range(handlers._LOCKOUT_MAX_FAILURES - 2):
            assert (await _login(c, "member", "wrong-wrong")).status == 401
        assert await refused(await _login(c, "member"))
        clock["ms"] += handlers._LOCKOUT_DURATION_MS + 1
        assert (await _login(c, "member")).status == 200
        row = auth_db.get_user_by_id(db["member"]["id"])
        assert row["failed_login_count"] == 0 and not row["locked_until"]
        assert not auth_db.login_locked_until(db["member"]["id"], "127.0.0.1")
    _run(flow)


# ── 3. one shortest password ──────────────────────────────────────────────────

def test_one_minimum_everywhere_on_the_server():
    assert MIN_PASSWORD_LENGTH == 10
    assert people.MIN_PASSWORD == MIN_PASSWORD_LENGTH
    assert setup_handlers.MIN_PASSWORD_LENGTH == MIN_PASSWORD_LENGTH
    short, ok = "x" * (MIN_PASSWORD_LENGTH - 1), "x" * MIN_PASSWORD_LENGTH
    assert people.password_problem(short) and not people.password_problem(ok)
    with pytest.raises(setup_handlers.SetupError):
        setup_handlers._parse_account({"name": "A", "email": "a@example.com", "password": short}, "Admin")
    assert setup_handlers._parse_account({"name": "A", "email": "a@example.com", "password": ok}, "Admin")


def test_change_admin_set_and_create_refuse_a_short_password(db):
    short, ok = "x" * (MIN_PASSWORD_LENGTH - 1), "y" * MIN_PASSWORD_LENGTH

    async def flow(admin, member, _):
        assert (await _login(member, "member")).status == 200
        r = await member.patch("/users/me", json={"current_password": GOOD, "new_password": short})
        assert r.status == 400
        body = await r.json()
        assert body["error"] == "password_too_short" and body["min_password"] == MIN_PASSWORD_LENGTH
        assert str(MIN_PASSWORD_LENGTH) in body["message"]
        assert (await member.patch("/users/me", json={"current_password": GOOD, "new_password": ok})).status == 200

        assert (await _login(admin, "admin")).status == 200
        r = await admin.patch(f"/users/{db['member']['id']}", headers=_csrf(admin), json={"new_password": short})
        assert r.status == 400 and (await r.json())["error"] == "password_too_short"
        r = await admin.post("/users", headers=_csrf(admin),
                             json={"email": "n@example.com", "username": "n", "password": short})
        assert r.status == 400 and (await r.json())["error"] == "password_too_short"
        r = await admin.post("/users", headers=_csrf(admin),
                             json={"email": "n@example.com", "username": "n", "password": ok})
        assert r.status == 201
    _run(flow)


def test_registration_refuses_a_short_password(db):
    with auth_db._conn() as conn:
        conn.execute("UPDATE platform_settings SET allow_registration = 1, require_approval = 1 WHERE id = 1")

    async def flow(c, _b, _c):
        r = await c.post("/auth/register", json={"email": "r@example.com", "username": "r",
                                                 "password": "x" * (MIN_PASSWORD_LENGTH - 1)})
        assert r.status == 400 and (await r.json())["error"] == "password_too_short"
    _run(flow)


def test_the_pages_say_the_same_number():
    """Every hint and check on the pages uses the server's number."""
    n = str(MIN_PASSWORD_LENGTH)
    files = {p: (ROOT / p).read_text() for p in
             ("gateway/html/setup.html", "gateway/html/login.html", "gateway/html/invite.html", "gateway/ui/settings.js")}
    seen = 0
    for path, text in files.items():
        for m in re.finditer(r"at least (\d+) characters", text, re.I):
            assert m.group(1) == n, path
            seen += 1
        for m in re.finditer(r"password\.length\s*(?:<|>=)\s*(\d+)", text):
            assert m.group(1) == n, path
            seen += 1
    assert seen >= 6
    assert re.search(rf"const MIN_PASSWORD = {n};", files["gateway/ui/settings.js"])
    assert re.search(rf"let min = {n};", files["gateway/html/invite.html"])
