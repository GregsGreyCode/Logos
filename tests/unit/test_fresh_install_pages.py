"""13 Dec, third clean install: before setup has made the first account, the README's address (/) and the sign-in page
lead to the setup page, the token kept."""
import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer


def _get(monkeypatch, done: bool, paths):
    from gateway import http_api as A
    from gateway.auth import db
    monkeypatch.setattr(db, "is_setup_completed", lambda: done)

    async def go():
        app = web.Application()
        app.router.add_get("/", A._handle_app)
        app.router.add_get("/login", A._handle_login_page)
        out = {}
        async with TestClient(TestServer(app)) as c:
            for p in paths:
                r = await c.get(p, allow_redirects=False)
                out[p] = (r.status, r.headers.get("Location"))
        return out
    return asyncio.run(go())


def test_before_setup_every_entry_goes_to_setup(monkeypatch):
    out = _get(monkeypatch, False, ["/", "/login", "/login?token=abc"])
    assert out["/"] == (302, "/setup")
    assert out["/login"] == (302, "/setup")
    assert out["/login?token=abc"] == (302, "/setup?token=abc")


def test_after_setup_the_sign_in_page_is_served(monkeypatch):
    out = _get(monkeypatch, True, ["/login"])
    assert out["/login"] == (200, None)
