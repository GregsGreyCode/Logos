"""The app's own files: sent compressed, named early in the page, and kept by the browser under their build's name
(gateway/shell_files.py, 5 Dec)."""
import asyncio
import gzip
import os
import re
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import shell_files as sf
from gateway.auth.middleware import auth_middleware

REPO = Path(__file__).resolve().parents[2]
UI = REPO / "gateway" / "ui"


def _folder(tmp_path):
    ui = tmp_path / "ui"
    (ui / "vendor").mkdir(parents=True)
    (ui / "app.js").write_text("import { a } from './a.js';\nimport './side.js';\n// import './not.js';\n" + "x = 1;\n" * 300)
    (ui / "a.js").write_text("export { b } from './vendor/b.js';\nconst later = () => import('./later.js');\nexport const a = 1;\n" + "y();\n" * 300)
    (ui / "side.js").write_text("import x from '@pkg/thing';\n")
    (ui / "later.js").write_text("export default 1;\n")
    (ui / "not.js").write_text("export default 1;\n")
    (ui / "vendor" / "b.js").write_text("export const b = 2;\n")
    (ui / "vendor" / "thing.mjs").write_text("export default 3;\n")
    (ui / "app.css").write_text("body { color: red; }\n" * 200)
    (ui / "tiny.css").write_text("a{}")
    (ui / "font.woff2").write_bytes(os.urandom(2000))
    (ui / ".secret").write_text("no")
    return ui


def _fresh():
    sf._FIRST.clear(); sf._CHECKED.clear(); sf._BUILD.clear(); sf._GZ.clear()


def _serve(ui, calls):
    async def run():
        app = web.Application()
        sf.add(app, "/ui", ui, versions=True)
        async with TestClient(TestServer(app)) as c:
            return await calls(c)
    return asyncio.run(run())


def test_a_script_goes_out_compressed_to_a_browser_that_takes_it_and_plain_to_one_that_does_not(tmp_path):
    ui = _folder(tmp_path); _fresh()

    async def calls(c):
        # auto_decompress off: what is on the wire
        z = await c.get("/ui/app.js", headers={"Accept-Encoding": "gzip, br"}, auto_decompress=False)
        p = await c.get("/ui/app.js", headers={"Accept-Encoding": "identity"})
        no = await c.get("/ui/app.js", headers={"Accept-Encoding": "gzip;q=0"})
        return (z.headers, await z.read(), p.headers, await p.read(), no.headers.get("Content-Encoding"))
    zh, zbody, ph, pbody, refused = _serve(ui, calls)
    raw = (ui / "app.js").read_bytes()
    assert zh["Content-Encoding"] == "gzip" and gzip.decompress(zbody) == raw and len(zbody) < len(raw) / 3
    assert zh["Content-Type"].startswith("text/javascript") and zh["Cache-Control"] == "no-cache"
    assert "Accept-Encoding" in zh["Vary"] and "Accept-Encoding" in ph["Vary"]
    assert "Content-Encoding" not in ph and pbody == raw and refused is None
    assert zh["ETag"] != ph["ETag"], "the compressed copy has its own tag"


def test_not_changed_is_answered_short_for_each_copy(tmp_path):
    ui = _folder(tmp_path); _fresh()

    async def calls(c):
        z = await c.get("/ui/app.css", headers={"Accept-Encoding": "gzip"})
        same = await c.get("/ui/app.css", headers={"Accept-Encoding": "gzip", "If-None-Match": z.headers["ETag"]})
        other = await c.get("/ui/app.css", headers={"Accept-Encoding": "identity", "If-None-Match": z.headers["ETag"]})
        (ui / "app.css").write_text("body { color: blue; }\n" * 201)
        changed = await c.get("/ui/app.css", headers={"Accept-Encoding": "gzip", "If-None-Match": z.headers["ETag"]})
        return same.status, await same.read(), other.status, changed.status, await changed.text()
    same, body, other, changed, text = _serve(ui, calls)
    assert (same, body) == (304, b"")
    assert other == 200, "the plain copy is not the compressed one"
    assert changed == 200 and "blue" in text, "a changed file is sent again, compressed afresh"


def test_fonts_small_files_and_what_is_not_there(tmp_path):
    ui = _folder(tmp_path); _fresh()

    async def calls(c):
        font = await c.get("/ui/font.woff2", headers={"Accept-Encoding": "gzip"}, auto_decompress=False)
        tiny = await c.get("/ui/tiny.css", headers={"Accept-Encoding": "gzip"}, auto_decompress=False)
        out = [(await c.get(u)).status for u in ("/ui/nope.js", "/ui/.secret", "/ui/vendor", "/ui/%2e%2e/outside.txt", "/ui/vendor/../../outside.txt")]
        head = await c.head("/ui/app.js", headers={"Accept-Encoding": "gzip"})
        return font.headers, await font.read(), tiny.headers, out, head.status, head.headers.get("Content-Encoding")
    (tmp_path / "outside.txt").write_text("private")
    fh, fbody, th, out, head, head_enc = _serve(ui, calls)
    assert "Content-Encoding" not in fh and fbody == (ui / "font.woff2").read_bytes() and fh["Cache-Control"] == "no-cache"
    assert "Content-Encoding" not in th
    assert out == [404, 404, 404, 404, 404]
    assert (head, head_enc) == (200, "gzip")


def test_the_first_screens_scripts_are_read_from_the_imports_not_kept_by_hand(tmp_path):
    ui = _folder(tmp_path); _fresh()
    assert sf.first_modules(ui) == ["a.js", "side.js", "vendor/b.js"], "what loads with app.js: not import() calls, not comments"
    assert sf.first_modules(ui, bare={"@pkg/thing": "vendor/thing.mjs"})[-1] == "vendor/b.js"
    _fresh()
    assert "vendor/thing.mjs" in sf.first_modules(ui, bare={"@pkg/thing": "vendor/thing.mjs"})
    # A new import is picked up once the folder is looked at again, even when the edit falls in the same tick of
    # the file clock as the newest file (13 Dec: it did, now and then, on a busy machine, and the old list stayed).
    newest = max(os.stat(p).st_mtime_ns for p in ui.rglob("*.*js"))
    (ui / "a.js").write_text("import './later.js';\nexport const a = 1;\n")
    os.utime(ui / "a.js", ns=(newest, newest))
    sf._CHECKED.clear()
    assert sf.first_modules(ui, bare={"@pkg/thing": "vendor/thing.mjs"}) == ["a.js", "side.js", "later.js", "vendor/thing.mjs"]


def test_the_real_page_names_every_script_app_js_loads_with():
    _fresh()
    html = sf.app_page((REPO / "gateway/html/app.html").read_text(), UI)
    build = sf.build_id(UI)
    named = re.findall(r'<link rel="modulepreload" href="([^"]+)">', html)
    assert len(named) > 15 and all(n.startswith(f"/ui/v/{build}/") for n in named)
    files = {n.split(f"/ui/v/{build}/")[1] for n in named}
    # Home and what it draws from load at once; the other screens when first opened (5 Dec), so they are not named
    assert {"home.js", "calendar.js", "noticeboard.js"} <= files
    assert not files & {"settings.js", "chat.js", "chat-mx.js", "brain.js", "lists.js", "agents.js", "people.js", "models.js"}
    assert all((UI / f).is_file() for f in files)
    # every `import … from './x.js'` line of app.js itself is among them
    for spec in re.findall(r"^import [^\n]*? from '\./([^']+)';", (UI / "app.js").read_text(), re.M):
        assert spec in files, spec
    assert "matrix.js" not in " ".join(files), "the Matrix library is asked for later, by the chat"
    # the app's own script and style sheets are under the build's name; the import map and /static are not
    assert f'<script type="module" src="/ui/v/{build}/app.js"></script>' in html
    assert f'href="/ui/v/{build}/app.css"' in html and 'href="/ui/app.css"' not in html
    assert '"/ui/vendor/matrix/crypto/index.mjs"' in html and 'href="/static/logo.svg"' in html
    assert html.index(named[-1]) < html.index("/app.js\"></script>"), "before the app's own script"
    assert sf.with_preloads(sf.with_preloads(html, UI), UI) == html, "not added twice"


def test_under_the_builds_name_a_file_is_kept_for_good_and_under_another_name_not_at_all(tmp_path):
    ui = _folder(tmp_path); _fresh()
    build = sf.build_id(ui)
    assert re.fullmatch(r"[0-9a-f]{12}", build)

    async def calls(c):
        now = await c.get(f"/ui/v/{build}/app.js", headers={"Accept-Encoding": "gzip"})
        font = await c.get(f"/ui/v/{build}/font.woff2")
        old = await c.get("/ui/v/0123456789ab/app.js", headers={"Accept-Encoding": "gzip"})
        plain = await c.get("/ui/app.js")
        return (now.status, now.headers["Cache-Control"], now.headers.get("Content-Encoding"), font.headers["Cache-Control"],
                old.status, old.headers["Cache-Control"], plain.headers["Cache-Control"], await now.text() == await plain.text())
    assert _serve(ui, calls) == (200, sf.KEEP, "gzip", sf.KEEP, 200, "no-store", "no-cache", True)
    assert "immutable" in sf.KEEP and "max-age=31536000" in sf.KEEP


def test_the_builds_name_changes_with_any_file_and_not_with_a_restart(tmp_path):
    ui = _folder(tmp_path); _fresh()
    first = sf.build_id(ui)
    _fresh()
    assert sf.build_id(ui) == first, "the same files, the same name (a restart)"
    (ui / "vendor" / "b.js").write_text("export const b = 22;\n")
    assert sf.build_id(ui) == first, "looked at every few seconds at most"
    sf._BUILD.clear()
    second = sf.build_id(ui)
    assert second != first
    (ui / "new.css").write_text("x{}"); sf._BUILD.clear()
    third = sf.build_id(ui)
    (ui / "new.css").unlink(); sf._BUILD.clear()
    assert len({first, second, third}) == 3 and sf.build_id(ui) == second
    # so a page made after the change asks for everything under the new name
    html = '<link rel="stylesheet" href="/ui/app.css">\n<script type="module" src="/ui/app.js"></script>'
    assert f"/ui/v/{second}/app.js" in sf.app_page(html, ui) and first not in sf.app_page(html, ui)


def test_a_page_is_compressed_and_keeps_its_own_headers():
    async def run():
        app = web.Application()

        async def handle(request):
            return sf.page(request, "<!doctype html>" + "<p>hello</p>" * 200, {"Cache-Control": "no-store", "Vary": "Host"})
        app.router.add_get("/", handle)
        async with TestClient(TestServer(app)) as c:
            z = await c.get("/", headers={"Accept-Encoding": "gzip"}, auto_decompress=False)
            p = await c.get("/", headers={"Accept-Encoding": "identity"})
            return z.headers, await z.read(), p.headers, await p.text()
    zh, zbody, ph, ptext = asyncio.run(run())
    assert zh["Content-Encoding"] == "gzip" and gzip.decompress(zbody).decode() == ptext
    assert zh["Cache-Control"] == "no-store" and zh["Vary"] == "Host, Accept-Encoding" and zh["Content-Type"].startswith("text/html")
    assert "Content-Encoding" not in ph and ph["Vary"] == "Host, Accept-Encoding"


def test_opening_the_app_after_the_session_ran_out_gets_the_app_not_the_sign_in_page(monkeypatch):
    """Signed in on this device within the week (the csrf cookie): the app's page is sent and the app refreshes the
    session itself. Never signed in, or signed out: the sign-in page as before. Data is never sent without a session."""
    monkeypatch.setenv("LOGOS_JWT_SECRET", "test-secret-for-shell-files")

    async def run():
        app = web.Application(middlewares=[auth_middleware])

        async def ok(request):
            return web.Response(text="app", content_type="text/html")
        for path in ("/", "/calendar", "/other"):
            app.router.add_get(path, ok)
        app.router.add_get("/api/v2/me", ok)
        html = {"Accept": "text/html,application/xhtml+xml"}
        out = {}
        async with TestClient(TestServer(app)) as c:
            for name, path, cookies, headers in (
                    ("app, was signed in", "/", {"csrf_token": "x"}, html),
                    ("calendar, was signed in", "/calendar", {"csrf_token": "x"}, html),
                    ("app, expired token too", "/", {"csrf_token": "x", "access_token": "not.a.token"}, html),
                    ("app, never signed in", "/", {}, html),
                    ("calendar, never signed in", "/calendar", {}, html),
                    ("another page, was signed in", "/other", {"csrf_token": "x"}, html),
                    ("data, was signed in", "/api/v2/me", {"csrf_token": "x"}, {"Accept": "application/json"}),
                    ("data asked as a page", "/api/v2/me", {"csrf_token": "x"}, html)):
                r = await c.get(path, headers={**headers, "Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items())}, allow_redirects=False)
                out[name] = (r.status, r.headers.get("Location"))
        return out
    out = asyncio.run(run())
    assert out["app, was signed in"] == (200, None) and out["calendar, was signed in"] == (200, None)
    assert out["app, expired token too"][0] in (200, 302)      # a broken token is not an expired one: either is safe
    assert out["app, never signed in"] == (302, "/login") and out["calendar, never signed in"] == (302, "/calendar/login")
    assert out["another page, was signed in"] == (302, "/login")
    assert out["data, was signed in"][0] == 401 and out["data asked as a page"] == (302, "/login")


def test_logo_is_the_glyph_in_a_circle_and_the_bare_glyph_is_kept_for_masks():
    # logo.svg is the product mark: the glyph inside a circle. The agents' marks and the small inline marks draw the bare glyph
    # (a mask or a colour-cycled picture), so they use glyph.svg: a circle there would be a second circle, or a filled blob.
    from pathlib import Path
    assets = Path(__file__).resolve().parents[2] / "assets"
    logo, glyph = (assets / "logo.svg").read_text(), (assets / "glyph.svg").read_text()
    assert "<circle" in logo and "<circle" not in glyph
    assert glyph.split("<path d=")[1] == logo.split("<path d=")[1].replace("\n  </g>\n</svg>\n", "\n  </g>\n</svg>\n"), "the same glyph"
    css = (Path(__file__).resolve().parents[2] / "gateway" / "ui" / "app.css").read_text()
    assert 'mask: url("/static/glyph.svg")' in css and 'mask: url("/static/logo.svg")' not in css
