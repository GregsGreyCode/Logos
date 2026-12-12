"""S1.9: first-run setup is account creation only.

Fresh DB -> POST /api/setup/complete creates the admin (+ optional second
user) -> both can log in; a second call is refused; the wizard's
provisioning/benchmark endpoints are gone.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import http_api, setup_handlers
from gateway.auth import db as auth_db
from gateway.auth.handlers import handle_login, handle_me
from gateway.auth.middleware import (
    _PUBLIC_PATHS, _rate_store, auth_middleware, require_csrf, require_permission,
)
from gateway.auth.password import hash_password, verify_password

GATEWAY_DIR = Path(__file__).resolve().parents[2] / "gateway"

GARY = {"name": "Gary", "email": "gary@example.com", "password": "correct-horse"}
BELA = {"name": "Béla", "email": "bela@example.com", "password": "battery-staple"}


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    monkeypatch.setenv("LOGOS_JWT_SECRET", "test-secret-s1-9")
    monkeypatch.delenv("LOGOS_INTERNAL_TOKEN", raising=False)
    monkeypatch.delenv("HERMES_INTERNAL_TOKEN", raising=False)
    _rate_store.clear()
    auth_db.init_db(tmp_path)
    return tmp_path


def _app() -> web.Application:
    """The setup + auth routes wired the way start_http_api wires them."""
    app = web.Application(middlewares=[auth_middleware])
    app.router.add_get("/setup", http_api._handle_setup_page)
    app.router.add_get("/api/setup/status", http_api._handle_setup_status)
    app.router.add_post("/api/setup/complete", setup_handlers.handle_setup_complete)
    app.router.add_post("/auth/login", handle_login)
    app.router.add_get("/auth/me", handle_me)
    return app


def _with_client(coro_fn):
    async def _main():
        jar = aiohttp.CookieJar(unsafe=True)  # test server is on an IP address
        async with TestClient(TestServer(_app()), cookie_jar=jar) as client:
            return await coro_fn(client, jar)
    return asyncio.run(_main())


def _cookie(jar, name):
    for c in jar:
        if c.key == name:
            return c.value
    return None


async def _login(client, identifier, password):
    return await client.post("/auth/login", json={"email": identifier, "password": password})


# ── The story's acceptance flow ────────────────────────────────────────────

def test_fresh_db_setup_creates_admin_and_login_works(fresh_db):
    async def flow(client, jar):
        r = await client.get("/api/setup/status")
        assert await r.json() == {"completed": False}
        r = await client.get("/setup")
        assert r.status == 200 and "Create your account" in await r.text()

        r = await client.post("/api/setup/complete", json=GARY)
        assert r.status == 200
        body = await r.json()
        assert body["ok"] is True and body["second_user"] is None
        assert body["user"]["email"] == "gary@example.com"
        assert body["user"]["username"] == "gary"
        assert body["user"]["role"] == "admin"

        r = await client.get("/api/setup/status")
        assert await r.json() == {"completed": True}

        # The response logged the admin in: the dashboard's first call works.
        r = await client.get("/auth/me")
        assert r.status == 200
        assert (await r.json())["user"]["email"] == "gary@example.com"

        # And a cold login works too, by email or by username.
        jar.clear()
        assert (await client.get("/auth/me")).status == 401
        r = await _login(client, "gary@example.com", "correct-horse")
        assert r.status == 200
        login = await r.json()
        assert login["setup_required"] is False
        assert login["user"]["display_name"] == "Gary"
        jar.clear()
        assert (await _login(client, "gary", "correct-horse")).status == 200
        jar.clear()
        assert (await _login(client, "gary", "wrong-password")).status == 401

    _with_client(flow)
    users, total = auth_db.list_users(page=1, limit=10)
    assert total == 1 and users[0]["role"] == "admin"


def test_setup_gives_both_accounts_a_chat_account_with_their_password(fresh_db):
    """12 Dec (a clean install of v2.0.0): the admin made here had no chat account. Now both get one, as an invited
    person does, when the chat server already runs; when it does not, setup still completes."""
    made = {}

    class Chat:
        def chat_account(self, username):
            return {"matrix_id": f"@{username}:example.org", "exists": False}

        def make_chat_account(self, username, password, display_name=""):
            made[username] = (password, display_name)
            return f"@{username}:example.org"

    async def main(factory):
        app = _app()
        if factory:
            app["people_factory"] = factory
        async with TestClient(TestServer(app), cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            r = await client.post("/api/setup/complete", json={**GARY, "second": BELA})
            return r.status, await r.json()

    status, body = asyncio.run(main(lambda: Chat()))
    assert status == 200
    assert made == {"gary": ("correct-horse", "Gary"), "bela": ("battery-staple", "Béla")}
    assert body["chat"]["gary"] == {"matrix_id": "@gary:example.org"}
    assert "correct-horse" not in str(auth_db.list_audit(limit=20))


def test_setup_completes_without_a_chat_server(fresh_db):
    class Down:
        def chat_account(self, username):
            return {"matrix_id": f"@{username}:example.org", "exists": None}

    async def main():
        app = _app()
        app["people_factory"] = lambda: Down()
        async with TestClient(TestServer(app), cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            r = await client.post("/api/setup/complete", json=GARY)
            return r.status, await r.json()

    status, body = asyncio.run(main())
    assert status == 200 and body["ok"] is True and "why" in body["chat"]["gary"]


def test_setup_puts_both_accounts_in_the_first_household_with_calendars(fresh_db):
    """12 Dec (a second clean install): the admin made here started "Not in a household · No agent", so the household
    agent left them out and they had no calendar. Now both join the first household (the households file says so, and
    the household agent takes them in at its next start) and get calendar accounts when the calendar server runs."""
    import os
    from gateway import households as hh
    made = {}

    class Cal:
        def running(self):
            return True

        def people(self):
            return ["bela"]                              # there already: left as it is

        def add_person(self, name, display_name="", password=""):
            made[name] = (display_name, password)

    async def main(factory):
        app = _app()
        if factory:
            app["calendar_factory"] = factory
        async with TestClient(TestServer(app), cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            r = await client.post("/api/setup/complete", json={**GARY, "second": BELA})
            return r.status, await r.json()

    status, body = asyncio.run(main(lambda: Cal()))
    assert status == 200 and body["household"] == hh.FIRST
    data = hh.read(os.environ)
    assert data["people"] == {"gary": hh.FIRST, "bela": hh.FIRST}
    assert hh.homes_of(data, {}) == {"gary": hh.FIRST, "bela": hh.FIRST}
    assert made == {"gary": ("Gary", "correct-horse")}
    assert body["calendar"] == {"gary": {"made": True}, "bela": {"why": "it was there already"}}
    assert "correct-horse" not in str(auth_db.list_audit(limit=20))


def test_setup_without_a_calendar_server_still_joins_the_household(fresh_db):
    import os
    from gateway import households as hh

    class Down:
        def running(self):
            return False

    async def main():
        app = _app()
        app["calendar_factory"] = lambda: Down()
        async with TestClient(TestServer(app), cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            r = await client.post("/api/setup/complete", json=GARY)
            return r.status, await r.json()

    status, body = asyncio.run(main())
    assert status == 200 and "why" in body["calendar"]["gary"]
    assert hh.read(os.environ)["people"] == {"gary": hh.FIRST}


def test_the_household_agent_takes_the_setup_admin_in(fresh_db, monkeypatch):
    """With the repository's agents/household.yaml (owners: []), the admin placed by setup becomes one of its people,
    with their chat id, when it starts (households.fit_owners)."""
    import os
    from gateway import households as hh
    asyncio.run(_post_setup())
    agent = {"role": "household", "owners": [], "matrix": {"enabled": True, "allowed_users": []}}
    hh.fit_owners(agent, os.environ, matrix_id=lambda u: f"@{u}:example.org")
    assert agent["owners"] == ["gary"] and agent["matrix"]["allowed_users"] == ["@gary:example.org"]


async def _post_setup():
    async with TestClient(TestServer(_app()), cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
        r = await client.post("/api/setup/complete", json=GARY)
        assert r.status == 200


def test_setup_with_optional_second_user(fresh_db):
    async def flow(client, jar):
        r = await client.post("/api/setup/complete", json={**GARY, "second": BELA})
        assert r.status == 200
        body = await r.json()
        assert body["second_user"]["email"] == "bela@example.com"
        assert body["second_user"]["username"] == "bela"   # accent folded
        assert body["second_user"]["role"] == "user"

        jar.clear()
        r = await _login(client, "bela@example.com", "battery-staple")
        assert r.status == 200
        login = await r.json()
        assert login["user"]["role"] == "user"
        assert login["user"]["display_name"] == "Béla"
        assert login["setup_required"] is False
        jar.clear()
        assert (await _login(client, "gary@example.com", "correct-horse")).status == 200

    _with_client(flow)
    _, total = auth_db.list_users(page=1, limit=10)
    assert total == 2


def test_second_call_to_setup_is_refused(fresh_db):
    async def flow(client, jar):
        assert (await client.post("/api/setup/complete", json=GARY)).status == 200
        jar.clear()

        intruder = {"name": "Mallory", "email": "m@example.com", "password": "hunter2-hunter2"}
        r = await client.post("/api/setup/complete", json=intruder)
        assert r.status == 409
        assert (await r.json())["error"] == "setup_already_completed"
        assert _cookie(jar, "access_token") is None   # no session handed out

        # Same answer when replaying the original payload.
        r = await client.post("/api/setup/complete", json={**GARY, "second": BELA})
        assert r.status == 409

        # /setup bounces to the dashboard once completed.
        r = await client.get("/setup", allow_redirects=False)
        assert r.status == 302 and r.headers["Location"] == "/"

    _with_client(flow)
    # Nothing changed: one user, original password, no Mallory, no Béla.
    users, total = auth_db.list_users(page=1, limit=10)
    assert total == 1
    assert auth_db.get_user_by_email("m@example.com") is None
    assert auth_db.get_user_by_email("bela@example.com") is None
    admin = auth_db.get_user_by_email("gary@example.com")
    assert verify_password(admin["password_hash"], "correct-horse")


def test_already_set_up_install_is_unaffected(fresh_db):
    """setup_completed true + existing users: setup neither runs nor edits."""
    auth_db.create_user("old@example.com", "old", hash_password("old-password"), role="admin")
    auth_db.mark_setup_completed()

    async def flow(client, jar):
        assert (await client.post("/api/setup/complete", json=GARY)).status == 409
        r = await _login(client, "old@example.com", "old-password")
        assert r.status == 200 and (await r.json())["setup_required"] is False

    _with_client(flow)
    assert auth_db.get_user_by_email("gary@example.com") is None


# ── Seeded admin, validation, wipe ─────────────────────────────────────────

def test_setup_takes_over_the_seeded_default_admin(fresh_db):
    """An admin seeded from LOGOS_ADMIN_EMAIL before setup must be replaced by setup,
    not left beside the real one with its old password."""
    from gateway.auth.password import hash_password
    auth_db.create_user(email="admin@example.com", username="admin",
                        password_hash=hash_password("admin"), role="admin", display_name="Admin")
    seeded = auth_db.get_primary_admin()
    assert seeded["email"] == "admin@example.com"

    async def flow(client, jar):
        assert (await client.post("/api/setup/complete", json=GARY)).status == 200
        jar.clear()
        assert (await _login(client, "admin@example.com", "admin")).status == 401
        assert (await _login(client, "admin", "admin")).status == 401
        assert (await _login(client, "gary@example.com", "correct-horse")).status == 200

    _with_client(flow)
    users, total = auth_db.list_users(page=1, limit=10)
    assert total == 1 and users[0]["id"] == seeded["id"]
    assert users[0]["username"] == "gary" and users[0]["display_name"] == "Gary"


@pytest.mark.parametrize("payload, error", [
    ({**GARY, "name": "  "}, "invalid_name"),
    ({**GARY, "email": "not-an-email"}, "invalid_email"),
    ({**GARY, "password": "short"}, "password_too_short"),
    ({**GARY, "password": None}, "password_too_short"),
    ({**GARY, "second": {**BELA, "password": "short"}}, "password_too_short"),
    ({**GARY, "second": {**BELA, "email": ""}}, "invalid_email"),
    ({**GARY, "second": {**BELA, "email": GARY["email"]}}, "duplicate_email"),
    ({**GARY, "second": {**BELA, "name": "gary"}}, "duplicate_name"),
    ({**GARY, "second": "bela"}, "invalid_account"),
])
def test_invalid_input_is_rejected_and_writes_nothing(fresh_db, payload, error):
    async def flow(client, jar):
        r = await client.post("/api/setup/complete", json=payload)
        assert r.status == 400
        body = await r.json()
        assert body["error"] == error and body["detail"]
        assert _cookie(jar, "access_token") is None
        r = await client.get("/api/setup/status")
        assert await r.json() == {"completed": False}

    _with_client(flow)
    assert auth_db.list_users(page=1, limit=10)[1] == 0


def test_blank_second_account_means_none(fresh_db):
    blank = {"name": "", "email": " ", "password": ""}

    async def flow(client, jar):
        r = await client.post("/api/setup/complete", json={**GARY, "second": blank})
        assert r.status == 200 and (await r.json())["second_user"] is None

    _with_client(flow)
    assert auth_db.list_users(page=1, limit=10)[1] == 1


def test_non_object_body_is_rejected(fresh_db):
    async def flow(client, jar):
        r = await client.post("/api/setup/complete", json=["gary"])
        assert r.status == 400
        r = await client.post("/api/setup/complete", data=b"{not json")
        assert r.status == 400

    _with_client(flow)
    assert not auth_db.is_setup_completed()


def test_username_from_name():
    f = setup_handlers.username_from_name
    assert f("Gary", "g@example.com") == "gary"
    assert f("Béla D.", "b@example.com") == "bela-d"
    assert f("日本", "nihon.go@example.com") == "nihon-go"
    assert f("!!!", "@") == "user"
    # Always passes the /auth/register username rule.
    for name in ("Gary", "Béla D.", "a b_c", "x" * 200):
        u = f(name, "e@example.com")
        assert u.replace("_", "").replace("-", "").isalnum() and len(u) <= 64


def test_there_is_no_wipe(fresh_db):
    """4 Dec: "Remove all accounts and start again" was removed from People, and its route with it."""
    assert not hasattr(http_api, "_handle_setup_wipe")
    async def flow(client, jar):
        assert (await client.post("/api/setup/complete", json={**GARY, "second": BELA})).status == 200
        csrf = {"X-CSRF-Token": _cookie(jar, "csrf_token")}
        r = await client.post("/api/setup/wipe", json={"confirm": "WIPE"}, headers=csrf)
        assert r.status in (404, 405)

    _with_client(flow)
    assert auth_db.is_setup_completed()
    assert auth_db.list_users(page=1, limit=10)[1] == 2


# ── The wizard is gone ─────────────────────────────────────────────────────

REMOVED_ENDPOINTS = (
    "probe", "scan", "pull", "compare", "compare/cancel-server", "test",
    "model-catalog", "validate-provider", "prewarm", "preload-model",
    "progress", "session", "env-probe", "reset",
)


def test_wizard_endpoints_are_gone():
    src = (GATEWAY_DIR / "http_api.py").read_text(encoding="utf-8")
    routed = set(re.findall(r'"/api/setup/([a-z/-]+)"', src))
    assert routed == {"status", "complete"}
    assert "/api/model-catalog" not in src   # fed only the wizard's model picker
    assert "/api/model-catalog" not in _PUBLIC_PATHS
    for name in REMOVED_ENDPOINTS:
        assert f"/api/setup/{name}" not in _PUBLIC_PATHS
    assert {"/setup", "/api/setup/status", "/api/setup/complete"} <= _PUBLIC_PATHS
    assert "/api/setup/wipe" not in _PUBLIC_PATHS and "/api/setup/wipe" not in src


def test_setup_module_is_account_creation_only():
    handlers = [n for n in dir(setup_handlers) if n.startswith("handle_")]
    assert handlers == ["handle_setup_complete"]
    src = (GATEWAY_DIR / "setup_handlers.py").read_text(encoding="utf-8")
    assert len(src.splitlines()) < 400
    for gone in ("spawn_sandbox", "provision_route", "prewarm", "searxng", "subprocess",
                 "_HARD_", "_BENCH_", "ClientSession"):
        assert gone not in src, gone


def test_setup_page_only_asks_for_accounts():
    html = (GATEWAY_DIR / "html" / "setup.html").read_text(encoding="utf-8")
    assert len(html.splitlines()) < 400
    assert set(re.findall(r"/api/[a-z/_-]+", html)) == {"/api/setup/complete"}
    assert "/static/tailwind.css" in html
    for gone in ("benchmark", "Benchmark", "sandbox", "Telegram", "Discord", "soul", "Ollama", "LM Studio"):
        assert gone not in html, gone
    # The dashboard no longer offers the "re-run wizard" action or its endpoint.
    main = (GATEWAY_DIR / "html" / "app.html").read_text(encoding="utf-8")
    assert "/api/setup/reset" not in main and "resetSetup" not in main


# ── No default admin; setup needs this machine or the one-time token ─────────

def test_no_default_admin_is_seeded():
    assert not (GATEWAY_DIR / "seed.py").exists()
    assert "run_seed" not in (GATEWAY_DIR / "http_api.py").read_text(encoding="utf-8")


def test_setup_token_gate(fresh_db, tmp_path):
    token = setup_handlers.ensure_setup_token(tmp_path)
    assert token and (tmp_path / ".setup_token").read_text() == token
    assert oct((tmp_path / ".setup_token").stat().st_mode & 0o777) == "0o600"
    assert setup_handlers.ensure_setup_token(tmp_path) == token            # stable across restarts
    assert setup_handlers.setup_allowed("127.0.0.1", None)                 # this machine
    assert setup_handlers.setup_allowed("::1", None)
    assert not setup_handlers.setup_allowed("192.0.2.50", None)          # the LAN needs the token
    assert not setup_handlers.setup_allowed("192.0.2.50", "wrong")
    assert not setup_handlers.setup_allowed("192.0.2.50", "")
    assert setup_handlers.setup_allowed("192.0.2.50", token)
    setup_handlers.complete_setup(GARY)
    assert not (tmp_path / ".setup_token").exists()                         # used up
    assert not setup_handlers.setup_allowed("192.0.2.50", token)
    assert setup_handlers.ensure_setup_token(tmp_path) is None


def test_bad_emails_are_rejected(fresh_db):
    for email in ("@", "a@", "@b.com", "a@b", "a b@c.com"):
        with pytest.raises(setup_handlers.SetupError):
            setup_handlers.complete_setup({**GARY, "email": email})
