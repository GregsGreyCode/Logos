"""Settings › Shopify: connect the household's own Shopify key without a terminal (12 Dec; docs/shopping.md).

``GET /api/v2/shopify``  ->  {saved, api_key, profile, state}: ``state`` is ``none`` (nothing saved: Shop MCP without a
key), ``connected``, ``refused`` (Shopify said no to the key) or ``profile`` (Shopify could not fetch the agent
profile). **The client secret is never sent back**: once saved, the browser only learns that it is.
``PUT /api/v2/shopify {api_key, client_secret?, profile?}``  writes ``~/.config/logos/shopify`` (mode 0600) and
rebuilds the web reader, which copies it into its own volume. A blank secret keeps the saved one; a blank profile means
the built-in one. ``POST /api/v2/shopify/test`` (the same body) makes ONE token request, never a search, and saves
nothing. ``DELETE`` removes the file.

Any admin (the capability ``shopify``): whoever manages Logos or a household admin; the reader is one for the install.
Standard library and aiohttp only.
"""
from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

from aiohttp import web

from gateway import shopify_agent as sa
from gateway.auth import rbac

TTL = 600                                   # the saved key is tried with a token request at most this often
MAX_FIELD = 300


def _user(request):
    from gateway.dashboard_api import _user as u
    return u(request)


def _runtime(request: web.Request):
    from gateway import agent_chat
    return agent_chat.runtime_of(request.app.get("sandbox_backend"))


def _env(request: web.Request) -> Mapping[str, str]:
    return getattr(_runtime(request), "env", None) or os.environ


def path_of(env: Mapping[str, str]) -> Path:
    from gateway.web_host import config_dir
    return config_dir(env) / sa.KEY_FILE


def read(env: Mapping[str, str]) -> Dict[str, str]:
    """The saved lines as written ({} with none)."""
    try:
        text = path_of(env).read_text()
    except OSError:
        return {}
    out = {}
    for line in text.splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def write(env: Mapping[str, str], api_key: str, secret: str, profile: str) -> None:
    lines = [f"SHOPIFY_CLIENT_ID={api_key}", f"SHOPIFY_CLIENT_SECRET={secret}"]
    if profile:
        lines.append(f"SHOPIFY_AGENT_PROFILE={profile}")
    path = path_of(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    old = os.umask(0o077)
    try:
        tmp.write_text("\n".join(lines) + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        os.umask(old)


def clean(body: Any, env: Mapping[str, str]) -> Tuple[str, str, str]:
    """(api key, secret, profile) from a request: a blank secret is the saved one. ValueError says what is wrong."""
    b = body if isinstance(body, dict) else {}
    saved = read(env)
    api_key = str(b.get("api_key") or "").strip()
    secret = str(b.get("client_secret") or "").strip() or saved.get("SHOPIFY_CLIENT_SECRET", "")
    profile = str(b.get("profile") or "").strip()
    for v in (api_key, secret, profile):
        if len(v) > MAX_FIELD or any(c.isspace() or ord(c) < 32 for c in v):
            raise ValueError("A field has spaces or is too long.")
    if not api_key:
        raise ValueError("Enter the API key.")
    if not secret:
        raise ValueError("Enter the client secret.")
    if not sa.parse_key(f"SHOPIFY_CLIENT_ID={api_key}\nSHOPIFY_CLIENT_SECRET={secret}\n"
                        + (f"SHOPIFY_AGENT_PROFILE={profile}\n" if profile else "")):
        raise ValueError("The profile address must start with https://.")
    return api_key, secret, profile


def check(api_key: str, secret: str, profile: str) -> Tuple[str, str]:
    """Blocking: ONE token request. (state, words): ``connected`` or ``refused``, or ``unreachable``."""
    key = {"client_id": api_key, "client_secret": secret, "profile": profile or sa.DEFAULT_PROFILE}
    try:
        sa.Shopify(key=key).access_token()
    except sa.KeyRefused:
        return "refused", "Key refused"
    except (sa.Down, sa.Busy):
        return "unreachable", "Could not reach Shopify just now"
    return "connected", "Connected"


def apply_reader(runtime: Any) -> str:
    """Blocking: the reader rebuilt with the file as it is now (it copies it into its volume); only it restarts."""
    from gateway.web_host import WebHost
    if runtime is None:
        return "no agents here: it applies when they start"
    WebHost(runtime).up()
    return "applied"


def reader_problem(app: web.Application) -> str:
    """What the reader last met on the keyed route ("key", "profile" or ""); "" when it cannot be asked."""
    try:
        from gateway import shop_api
        status, body = shop_api._ask(app, "GET", "-status")
    except Exception:
        return ""
    return str(body.get("problem") or "") if status == 200 else ""


async def state_of(request: web.Request, force: bool = False) -> str:
    env = _env(request)
    saved = read(env)
    if not (saved.get("SHOPIFY_CLIENT_ID") and saved.get("SHOPIFY_CLIENT_SECRET")):
        return "none"
    cache = request.app.setdefault("shopify_state", {})
    now = time.time()
    if force or not cache or now - cache["at"] > TTL:
        s, _ = await asyncio.to_thread(check, saved["SHOPIFY_CLIENT_ID"], saved["SHOPIFY_CLIENT_SECRET"], saved.get("SHOPIFY_AGENT_PROFILE", ""))
        cache.update(at=now, state=s)
    state = cache["state"]
    if state == "connected":
        problem = await asyncio.to_thread(reader_problem, request.app)
        if problem == "profile":
            return "profile"
        if problem == "key":
            return "refused"
    return state


def _view(env: Mapping[str, str], state: str) -> Dict[str, Any]:
    saved = read(env)
    return {"saved": state != "none", "api_key": saved.get("SHOPIFY_CLIENT_ID", ""),
            "profile": saved.get("SHOPIFY_AGENT_PROFILE", ""), "state": state}


async def _json(request: web.Request) -> Any:
    try:
        return await request.json()
    except Exception:
        return {}


@rbac.require_admin("shopify", who=lambda r: _user(r))
async def handle_get(request: web.Request) -> web.Response:
    return web.json_response(_view(_env(request), await state_of(request)))


@rbac.require_admin("shopify", who=lambda r: _user(r))
async def handle_put(request: web.Request) -> web.Response:
    env = _env(request)
    try:
        api_key, secret, profile = clean(await _json(request), env)
    except ValueError as e:
        return web.json_response({"error": "refused", "message": str(e)}, status=400)
    await asyncio.to_thread(write, env, api_key, secret, profile)
    request.app.pop("shopify_state", None)
    try:
        await asyncio.to_thread(apply_reader, _runtime(request))
    except Exception:
        return web.json_response({"error": "not_applied", "message": "Saved, but the web reader did not restart. Try Save again."}, status=502)
    return web.json_response(_view(env, await state_of(request, force=True)))


@rbac.require_admin("shopify", who=lambda r: _user(r))
async def handle_test(request: web.Request) -> web.Response:
    try:
        api_key, secret, profile = clean(await _json(request), _env(request))
    except ValueError as e:
        return web.json_response({"error": "refused", "message": str(e)}, status=400)
    state, words = await asyncio.to_thread(check, api_key, secret, profile)
    return web.json_response({"state": state, "message": words})


@rbac.require_admin("shopify", who=lambda r: _user(r))
async def handle_delete(request: web.Request) -> web.Response:
    env = _env(request)
    try:
        await asyncio.to_thread(path_of(env).unlink)
    except FileNotFoundError:
        pass
    request.app.pop("shopify_state", None)
    try:
        await asyncio.to_thread(apply_reader, _runtime(request))
    except Exception:
        return web.json_response({"error": "not_applied", "message": "Removed, but the web reader did not restart."}, status=502)
    return web.json_response(_view(env, "none"))


def register(app: web.Application) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/shopify", handle_get)
    app.router.add_put("/api/v2/shopify", require_csrf(handle_put))
    app.router.add_post("/api/v2/shopify/test", require_csrf(handle_test))
    app.router.add_delete("/api/v2/shopify", require_csrf(handle_delete))
