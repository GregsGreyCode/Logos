"""The Calendar as an app of its own (4 Dec): /calendar is the one dashboard page with its own manifest, so a phone
can install it beside Logos. Its manifest and icons need no sign-in; the page itself does, like "/"."""
import asyncio
import json
import struct
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import calendar_app as C
from gateway.auth import middleware as M

REPO = Path(__file__).resolve().parents[2]
ASSETS = REPO / "assets"


def manifest(name):
    return json.loads((ASSETS / name).read_text())


def png_size(path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_calendar_manifest_is_installable_and_its_own_app():
    cal, main = manifest("calendar.webmanifest"), manifest("manifest.webmanifest")
    assert cal["id"] == "/calendar" and cal["start_url"] == "/calendar" and cal["scope"] == "/calendar"
    assert cal["display"] == "standalone" and cal["name"] == "Logos Calendar" and cal["short_name"] == "Calendar"
    # its own identity: Logos's is its start address (it names no id), and must stay as it was for those who installed it
    assert "id" not in main and main["start_url"] == "/#/chat" and main["scope"] == "/"
    assert cal["id"] != main["start_url"].split("#")[0]
    assert (cal["background_color"], cal["theme_color"]) == (main["background_color"], main["theme_color"])
    sizes = {i["sizes"]: i for i in cal["icons"]}
    for size in (192, 512):                                # what Chrome on Android needs for an app of its own
        icon = sizes[f"{size}x{size}"]
        assert icon["type"] == "image/png" and "maskable" in icon["purpose"] and "any" in icon["purpose"]
        assert icon["src"].startswith("/static/calendar-")
        assert png_size(ASSETS / icon["src"].split("/static/")[1]) == (size, size)
    assert not {i["src"] for i in cal["icons"]} & {i["src"] for i in main["icons"]}     # its own icon, not Logos's
    for icon in cal["icons"]:
        assert (ASSETS / icon["src"].split("/static/")[1]).is_file()
    assert png_size(ASSETS / "calendar-touch.png") == (180, 180)


def test_main_app_has_a_calendar_shortcut():
    (short,) = manifest("manifest.webmanifest")["shortcuts"]
    assert short["name"] == "Calendar" and short["url"] == "/#/calendar"
    assert (ASSETS / short["icons"][0]["src"].split("/static/")[1]).is_file()


def test_entry_page_is_the_same_page_with_the_calendar_manifest():
    page = (REPO / "gateway/html/app.html").read_text()
    out = C.calendar_entry_html(page)
    assert out.count('rel="manifest"') == 1 and '/static/calendar.webmanifest' in out
    assert '/static/manifest.webmanifest' not in out and "LOGOS_ENTRY = 'calendar'" in out and "#/calendar" in out
    assert '/static/calendar-touch.png' in out
    # nothing else differs: the same scripts and styles, in the same order
    strip = lambda s: [l for l in s.splitlines() if "manifest" not in l and "apple-touch" not in l and "<title>" not in l
                       and "LOGOS_ENTRY" not in l and "/static/logo.svg) center" not in l and "/static/calendar.svg) center" not in l]
    assert strip(out) == strip(page)
    # the logo that breathes while the scripts load is the Calendar's own (5 Dec)
    assert "url(/static/calendar.svg) center" in out and "url(/static/logo.svg) center" not in out
    assert '/static/manifest.webmanifest' in page and "LOGOS_ENTRY" not in page       # Logos itself is untouched
    with pytest.raises(ValueError):
        C.calendar_entry_html("<html><head><title>Other</title></head></html>")


def test_login_page_for_the_calendar_links_its_manifest():
    out = C.calendar_login_html((REPO / "gateway/html/login.html").read_text())
    assert out.count("/static/calendar.webmanifest") == 1
    assert "appHome()" in out and "'/' + keepHash()" not in out       # signing in returns to where it was entered
    assert 'src="/static/calendar.svg" alt="Logos Calendar" class="logo-img' in out      # its own logo, breathing too


def test_who_needs_to_sign_in(monkeypatch):
    assert M._login_for("/calendar") == "/calendar/login" and M._login_for("/") == "/login"
    assert M._login_for("/calendar/x") == "/login"
    assert "/calendar/login" in M._PUBLIC_PATHS and "/calendar" not in M._PUBLIC_PATHS
    monkeypatch.setattr(M, "get_user_from_request", lambda request: None)

    async def page(request):
        return web.Response(text="page")

    async def go():
        app = web.Application(middlewares=[M.auth_middleware])
        for path in ("/", "/calendar", "/calendar/login", "/login"):
            app.router.add_get(path, page)
        app.router.add_static("/static", str(ASSETS))
        async with TestClient(TestServer(app)) as c:
            html = {"Accept": "text/html"}
            r = await c.get("/calendar", headers=html, allow_redirects=False)
            assert r.status == 302 and r.headers["Location"] == "/calendar/login"
            r = await c.get("/", headers=html, allow_redirects=False)
            assert r.status == 302 and r.headers["Location"] == "/login"
            assert (await c.get("/calendar", allow_redirects=False)).status == 401          # not a page: no sign-in page
            assert (await c.get("/calendar/login", headers=html)).status == 200
            for name in ("calendar.webmanifest", "manifest.webmanifest", "calendar-192.png", "calendar-512.png", "calendar.svg"):
                assert (await c.get(f"/static/{name}")).status == 200, name                 # fetched without cookies
    asyncio.run(go())


def test_service_worker_keeps_the_calendar_page_too():
    sw = (REPO / "gateway/ui/sw.js").read_text()
    assert "const PAGES = ['/', '/calendar'];" in sw and "PAGES.includes(url.pathname) ? url.pathname : req" in sw


# ── The Calendar app on a host of its own (LOGOS_CALENDAR_HOST) ─────────────────────────────────────────────────
HOST = {"LOGOS_CALENDAR_HOST": "calendar.example.org"}


def test_host_manifest_is_that_hosts_own_app():
    own, cal = manifest("calendar-host.webmanifest"), manifest("calendar.webmanifest")
    assert own["id"] == "/" and own["start_url"] == "/" and own["scope"] == "/"
    assert own["display"] == "standalone" and own["name"] == "Logos Calendar" and own["short_name"] == "Calendar"
    assert own["icons"] == cal["icons"]                                         # the calendar's icon, not Logos's
    assert {k: v for k, v in own.items() if k not in ("id", "start_url", "scope")} == \
           {k: v for k, v in cal.items() if k not in ("id", "start_url", "scope")}


def test_no_calendar_host_unless_the_machine_names_one():
    assert C.calendar_host({}) == "" and C.calendar_host({"LOGOS_CALENDAR_HOST": "  "}) == ""
    for host in ("calendar.example.org", "logos.example.org", "", "127.0.0.1:8091"):
        assert not C.on_calendar_host(host, {})
    assert not C.on_calendar_host("", {"LOGOS_CALENDAR_HOST": ""})               # an empty Host never matches an empty setting


def test_which_requests_are_for_the_calendar_host():
    for said in ("calendar.example.org", "Calendar.Example.org", "https://calendar.example.org/", "calendar.example.org:443", "calendar.example.org."):
        assert C.calendar_host({"LOGOS_CALENDAR_HOST": said}) == "calendar.example.org", said
    for host in ("calendar.example.org", "CALENDAR.example.org", "calendar.example.org:8443", "calendar.example.org."):
        assert C.on_calendar_host(host, HOST), host
    for host in ("logos.example.org", "example.org", "xcalendar.example.org", "calendar.example.org.evil.test", "", "calendar.example.org/x@evil.test",
                 "127.0.0.1:8091", "[::1]:8091"):
        assert not C.on_calendar_host(host, HOST), host
    assert C.calendar_host({"LOGOS_CALENDAR_HOST": "not a host!"}) == ""         # nonsense is no host at all


def test_pages_on_the_calendar_host():
    page = (REPO / "gateway/html/app.html").read_text()
    out = C.calendar_host_entry_html(page)
    assert out.count('rel="manifest"') == 1 and C.HOST_MANIFEST in out and "/static/calendar.webmanifest" not in out
    assert "/static/manifest.webmanifest" not in out and "LOGOS_ENTRY = 'calendar'" in out and "LOGOS_ENTRY_ROOT = true" in out
    assert "LOGOS_ENTRY_ROOT" not in C.calendar_entry_html(page) and "LOGOS_ENTRY_ROOT" not in page
    login = C.calendar_host_login_html((REPO / "gateway/html/login.html").read_text())
    assert login.count(C.HOST_MANIFEST) == 1 and "/static/calendar.webmanifest" not in login
    assert "calendarApp() && !window.LOGOS_ENTRY_ROOT ? '/calendar/login' : '/login'" in (REPO / "gateway/ui/util.js").read_text()


def _served(monkeypatch, env):
    """What the real handlers answer for each host, with and without the setting."""
    from gateway import http_api as A
    from gateway.auth import db
    for k in ("LOGOS_CALENDAR_HOST",):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(db, "is_setup_completed", lambda: True)

    async def go():
        app = web.Application()
        app.router.add_get("/", A._handle_app)
        app.router.add_get("/login", A._handle_login_page)
        app.router.add_get("/calendar", A._handle_calendar_app)
        app.router.add_get("/calendar/login", A._handle_calendar_login)
        out = {}
        async with TestClient(TestServer(app)) as c:
            for host in ("logos.example.org", "calendar.example.org"):
                for path in ("/", "/login", "/calendar", "/calendar/login"):
                    r = await c.get(path, headers={"Host": host})
                    assert r.status == 200, (host, path)
                    out[host, path] = await r.text()
        return out
    return asyncio.run(go())


def test_unset_every_address_answers_as_before(monkeypatch):
    out = _served(monkeypatch, {})
    for path in ("/", "/login", "/calendar", "/calendar/login"):
        assert out["logos.example.org", path] == out["calendar.example.org", path], path     # the host changes nothing
        assert "calendar-host" not in out["logos.example.org", path] and "LOGOS_ENTRY_ROOT" not in out["logos.example.org", path]
    assert out["logos.example.org", "/"] == A_page() and "/static/calendar.webmanifest" in out["logos.example.org", "/calendar"]


def A_page():
    from gateway import http_api as A
    return A._app_html()             # the page as it is sent: its scripts named, under the build's name (5 Dec)


def test_set_the_calendar_host_is_the_calendar_app_and_the_main_host_is_untouched(monkeypatch):
    before, out = _served(monkeypatch, {}), _served(monkeypatch, HOST)
    for path in ("/", "/login", "/calendar", "/calendar/login"):
        assert out["logos.example.org", path] == before["logos.example.org", path], path     # Logos and its /calendar as they were
        assert out["calendar.example.org", path].count(C.HOST_MANIFEST) == 1, path
        assert "/static/calendar.webmanifest" not in out["calendar.example.org", path] and "/static/manifest.webmanifest" not in out["calendar.example.org", path]
    assert "LOGOS_ENTRY_ROOT = true" in out["calendar.example.org", "/"] and "<title>Logos Calendar</title>" in out["calendar.example.org", "/"]


def test_sign_in_cookies_stay_with_their_host():
    from gateway.auth import tokens as T
    for http_only in (True, False):
        c = T._cookie("access_token", "x", "/", 60, http_only=http_only)
        assert "Domain" not in c and "SameSite=Strict" in c                     # the calendar host has its own sign-in
