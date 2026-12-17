"""The real file serving in front of the screen checks' stand-in server, to time how the app opens.

    front.py <repo> <port> <stand-in port> [plain]

The app's page and files come from the dashboard's own code (gateway/shell_files.py: compressed, scripts named in
the page); everything else (the API) is passed to tests/ui/serve.py. With `plain` they are served the way they were
before 5 Dec (aiohttp's add_static, nothing compressed, no list in the page), to compare.
"""
import sys
from pathlib import Path

import aiohttp
from aiohttp import web

REPO, PORT, BACK = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
PLAIN = len(sys.argv) > 4 and sys.argv[4] == "plain"
sys.path.insert(0, str(REPO))
from gateway import shell_files  # noqa: E402

import os  # noqa: E402
UI, ASSETS = Path(os.environ.get("UI_DIR") or REPO / "gateway" / "ui"), REPO / "assets"   # UI_DIR: a copy a check may change
# As serve.py does: the stand-in Matrix client in place of the real one.
FAKE_MX = '<head><script type="importmap">{"imports": {"%s": "%s", "@matrix-org/matrix-sdk-crypto-wasm": "/ui/vendor/matrix/crypto/index.mjs"}}</script>'


async def app_page(request):
    html = (REPO / "gateway/html/app.html").read_text()
    if PLAIN:
        return web.Response(text=html.replace("<head>", FAKE_MX % ("/ui/mx.js", "/ui/__fake-mx.js"), 1), content_type="text/html", headers={"Cache-Control": "no-store"})
    mx = f"/ui/{shell_files.V}/{shell_files.build_id(UI)}/mx.js"       # where the app's scripts find ./mx.js now
    html = shell_files.app_page(html, UI).replace(f'<link rel="modulepreload" href="{mx}">\n', "")
    return shell_files.page(request, html.replace("<head>", FAKE_MX % (mx, mx.replace("mx.js", "__fake-mx.js")), 1), {"Cache-Control": "no-store"})


async def fake_mx(request):
    # Beside the app's other scripts, so the real client it builds on (and all that one imports) is found there too.
    text = (REPO / "tests/ui/fake-mx.js").read_text().replace("'/ui/mx.js?real'", "'./mx.js?real'")
    return web.Response(text=text, content_type="text/javascript", headers={"Cache-Control": shell_files.KEEP})


async def sw(request):
    return web.FileResponse(UI / "sw.js", headers={"Content-Type": "text/javascript", "Cache-Control": "no-cache"})


# DELAYS (19 Dec, start.mjs): '{"GET /api/v2/home": 3100, "/api/v2/agents": 3100}': the API answers that much later, as a
# real server does (a path alone: every method). The longest matching start wins.
import json as _json  # noqa: E402
DELAYS = _json.loads(os.environ.get("DELAYS") or "{}")


def _delay(request) -> float:
    best = (0, 0)
    for k, ms in DELAYS.items():
        meth, _, path = k.rpartition(" ")
        if (not meth or meth == request.method) and request.path.startswith(path) and len(path) > best[0]:
            best = (len(path), ms)
    return best[1] / 1000


async def passed(request):
    if DELAYS:
        import asyncio
        wait = _delay(request)
        if wait:
            await asyncio.sleep(wait)
    async with request.app["http"].request(request.method, f"http://127.0.0.1:{BACK}{request.rel_url}",
                                           data=await request.read(), headers={k: v for k, v in request.headers.items()
                                                                                if k.lower() in ("content-type", "cookie", "accept")}) as r:
        return web.Response(body=await r.read(), status=r.status,
                            headers={"Content-Type": r.headers.get("Content-Type", "application/octet-stream")})


async def start(app):
    app["http"] = aiohttp.ClientSession()


async def stop(app):
    await app["http"].close()

async def ask_again(request, response):       # as the dashboard does for /ui (http_api._ui_revalidate)
    if request.path.startswith("/ui/") and "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-cache"

app = web.Application()
app.on_response_prepare.append(ask_again)
app.on_startup.append(start); app.on_cleanup.append(stop)
app.router.add_get("/", app_page)
app.router.add_get("/sw.js", sw)
app.router.add_get("/ui/__fake-mx.js", passed)
app.router.add_get("/ui/v/{build}/__fake-mx.js", fake_mx)
if PLAIN:
    app.router.add_static("/ui", str(UI)); app.router.add_static("/static", str(ASSETS))
else:
    shell_files.add(app, "/ui", UI, versions=True); shell_files.add(app, "/static", ASSETS)
app.router.add_route("*", "/{rest:.*}", passed)
web.run_app(app, host="127.0.0.1", port=PORT, print=None)
