"""The Brain screen's endpoints. Reading (Brain phase 1, 4 Dec): the page listing with an ETag, this week's
changes apart from it, a page, search, backlinks, and each person's Pinned and Recent pages. Editing (phase 2,
5 Dec): saving a page with a merge when it changed underneath (409 with the clashing lines when both sides
changed the same ones), a new page in any folder, "someone is editing this page" notes for the agent, and a
page's history (who changed it, and each earlier version).

Who may see a brain is decided by ``dashboard_api._agent_or_404`` for every endpoint here, as for the
rest of the brain: the agent's owners only (its own person; the household agent's household), with no
exception for the person who manages Logos. A brain someone may not see answers 404.

Pinned and Recent are kept with the person's login (``user_settings.ui_prefs``: ``brain_pins`` and
``brain_recent``, ``{agent: [paths]}``), so they follow them from one device to another.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Dict, List

from aiohttp import web

from gateway import agent_chat, brain_reader
from gateway.auth.middleware import require_csrf

logger = logging.getLogger(__name__)

MAX_PINS = 50
MAX_RECENT = 12
INDEX_REFRESH_DELAY = 4.0          # seconds after the last change made here before the agent's page index is rebuilt
_AGENT_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


def _api():
    from gateway import dashboard_api
    return dashboard_api


def shelf_ok(value: Any) -> bool:
    """A valid ``brain_pins`` / ``brain_recent`` pref: ``{agent: [path, ...]}``, each path once."""
    def path_ok(p: Any) -> bool:
        if not isinstance(p, str):
            return False
        try:
            (brain_reader.safe_folder if p.endswith("/") else brain_reader.safe_path)(p)
        except brain_reader.BrainError:
            return False
        return True
    return (isinstance(value, dict) and len(value) <= 40
            and all(isinstance(k, str) and _AGENT_KEY.match(k) and isinstance(v, list) and len(v) <= MAX_PINS
                    and len(set(map(str, v))) == len(v) and all(path_ok(p) for p in v) for k, v in value.items()))


def _shelf(user_id: str, agent: str) -> Dict[str, List[str]]:
    raw = _api()._raw_ui(user_id)
    out = {}
    for key, name in (("brain_pins", "pins"), ("brain_recent", "recent")):
        v = raw.get(key)
        out[name] = [str(p) for p in (v.get(agent) or [])] if isinstance(v, dict) and isinstance(v.get(agent), list) else []
    return out


def _save_shelf(user_id: str, agent: str, key: str, paths: List[str]) -> None:
    api = _api()
    raw = api._raw_ui(user_id)
    cur = raw.get(key) if isinstance(raw.get(key), dict) else {}
    cur = {k: v for k, v in cur.items() if isinstance(v, list)}
    if paths:
        cur[agent] = paths
    else:
        cur.pop(agent, None)
    raw[key] = cur
    api.auth_db.update_user_settings(user_id, ui_prefs=json.dumps(raw, sort_keys=True))


def remember_opened(user_id: str, agent: str, path: str) -> None:
    """Recent: the pages this person opened in this brain, newest first."""
    if not user_id:
        return
    have = _shelf(user_id, agent)["recent"]
    if have[:1] == [path]:
        return
    _save_shelf(user_id, agent, "brain_recent", ([path] + [p for p in have if p != path])[:MAX_RECENT])


async def _call(request: web.Request, fn, *args):
    api = _api()
    name, _info, user = await api._agent_or_404(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return name, user, web.json_response({"error": "brain_unavailable", "message": "The brain could not be read."}, status=503)
    try:
        return name, user, await asyncio.to_thread(fn, runtime, name, *args)
    except brain_reader.PageMissing as e:
        return name, user, web.json_response({"error": "no_page", "message": str(e)}, status=404)
    except brain_reader.BrainError as e:
        return name, user, web.json_response({"error": "brain_unavailable", "message": str(e)}, status=404)


async def handle_index(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/brain — every page with its full folder path, every folder, the conflict
    copies and a ``version``. Sent with an ETag: asked again with If-None-Match, an unchanged brain is a 304."""
    _name, _user, out = await _call(request, brain_reader.list_index)
    if isinstance(out, web.Response):
        return out
    tag = f'"{out["version"]}"'
    headers = {"ETag": tag, "Cache-Control": "private, no-cache"}
    asked = [t.strip() for t in request.headers.get("If-None-Match", "").split(",")]
    if tag in asked or f"W/{tag}" in asked:
        return web.Response(status=304, headers=headers)
    return web.json_response(out, headers=headers)


async def handle_changes(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/brain/changes — this week's changes (git) and the conflict copies."""
    _name, _user, out = await _call(request, brain_reader.list_changes)
    return out if isinstance(out, web.Response) else web.json_response(out)


async def handle_page(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/brain/page?path=projects/Trip.md — its text, title, folder, ``modified``,
    ``version`` (sha256 of the text, what a save starts from), ``last_by`` (who last changed it) and ``key`` /
    ``agent_managed``. Opening it puts it first in Recent. With ``&rev=<commit>``: that earlier version."""
    rev = request.query.get("rev", "")
    name, user, out = await _call(request, brain_reader.read_page, request.query.get("path", ""), rev)
    if isinstance(out, web.Response) or rev:
        return out if isinstance(out, web.Response) else web.json_response(out)
    try:
        await asyncio.to_thread(remember_opened, user["id"], name, out["path"])
    except Exception:                                    # Recent is a nicety: never fail the page for it
        logger.warning("brain: could not remember a recent page", exc_info=True)
    return web.json_response(out)


async def handle_search(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/brain/search?q=boiler — pages whose words hold it (the first 40)."""
    def _search(runtime, name, q):
        return {"hits": brain_reader.search(runtime, name, q)}
    _name, _user, out = await _call(request, _search, request.query.get("q", ""))
    return out if isinstance(out, web.Response) else web.json_response(out)


async def handle_backlinks(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/brain/backlinks?path=… — the pages linking to it, each with its line."""
    _name, _user, out = await _call(request, brain_reader.backlinks, request.query.get("path", ""))
    return out if isinstance(out, web.Response) else web.json_response(out)


async def handle_shelf(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/brain/shelf — this person's Pinned and Recent pages in this brain."""
    name, _info, user = await _api()._agent_or_404(request)
    return web.json_response(await asyncio.to_thread(_shelf, user["id"], name))


async def handle_pin(request: web.Request) -> web.Response:
    """PUT /api/v2/agents/{name}/brain/pins {"path": "projects/Trip.md" or "projects/House/", "pinned": true}"""
    name, _info, user = await _api()._agent_or_404(request)
    try:
        body = await request.json()
        path, pinned = str(body["path"]), bool(body["pinned"])
        path = brain_reader.safe_folder(path) if path.endswith("/") else brain_reader.safe_path(path)
        if not path:
            raise brain_reader.BrainError("")
    except Exception:
        return web.json_response({"error": "invalid_request", "message": "That is not a page or folder of this brain."}, status=400)
    have = (await asyncio.to_thread(_shelf, user["id"], name))["pins"]
    pins = [p for p in have if p != path] + ([path] if pinned else [])
    if len(pins) > MAX_PINS:
        return web.json_response({"error": "too_many", "message": f"Up to {MAX_PINS} pins: unpin one first."}, status=400)
    await asyncio.to_thread(_save_shelf, user["id"], name, "brain_pins", pins)
    return web.json_response({"pins": pins})


# ── editing (Brain phase 2, 5 Dec) ─────────────────────────────────────────────

AUDIT_EVERY = 600                  # seconds: one "edited" audit row per person and page in this long (autosave saves often)
_audited: Dict[tuple, float] = {}


def _audit(user: Dict[str, str], action: str, target: str, ip: Any, every: float = 0) -> None:
    key = (user["id"], action, target)
    now = time.monotonic()
    if every and now - _audited.get(key, -every) < every:
        return
    _audited[key] = now
    if len(_audited) > 2000:
        for k in sorted(_audited, key=_audited.get)[:1000]:
            _audited.pop(k, None)
    _api().auth_db.write_audit_log(user["id"], action, target_type="brain_page", target_id=target, ip_address=ip)


def _who(user: Dict[str, str]) -> tuple:
    return (user.get("display_name") or user.get("username") or "someone",
            f"{user.get('username') or 'person'}@logos.local")


def _first_heading(text: str) -> str:
    return next((l for l in (text or "").splitlines() if l.startswith("# ")), "")


async def handle_save(request: web.Request) -> web.Response:
    """PUT /api/v2/agents/{name}/brain/page  {"path", "text", "base_text", "base_version"}

    Saves the person's edit of one existing page. ``base_text`` is the page as their editor last had it from the
    server (``base_version`` its sha256). If the page changed since (the agent wrote to it, or the same page was
    edited on another device), both changes are merged: a clean merge is saved and returned (``merged``, ``text``);
    if both changed the same lines nothing is saved and the answer is 409 ``conflict`` with the page as it is now
    (``theirs_text``, ``version``) and the clashing lines (``parts``) for the person to choose. A key page cannot be
    emptied (400 ``key_page``). Screens from before phase 2 send ``modified`` instead: a changed page is then 409
    ``page_changed``, as before. Each person's save goes into the brain's history under their name."""
    api = _api()
    name, info, user = await api._agent_or_404(request)
    try:
        body = await request.json()
        path, text = str(body["path"]), str(body["text"])
        base_text = body.get("base_text")
        base_text = None if base_text is None else str(base_text)
        base_version = str(body.get("base_version") or "") or None
        modified = body.get("modified")
        if base_text is None and base_version is None and modified is None:
            raise ValueError
        if base_version and base_text is not None and brain_reader.version_of(base_text) != base_version:
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_request", "message": "Open the page again before saving."}, status=400)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "brain_unavailable", "message": "The brain could not be reached."}, status=503)
    who, mail = _who(user)
    try:
        if base_text is None and base_version is None:
            saved = await asyncio.to_thread(brain_reader.write_page, runtime, name, path, text, int(modified))
        else:
            saved = await asyncio.to_thread(brain_reader.save_page, runtime, name, path, text, base_text=base_text,
                                            base_version=base_version, who=who, who_mail=mail,
                                            editing=bool(body.get("editing", True)))
    except brain_reader.PageConflict as e:
        return web.json_response({"error": "conflict", "message": str(e), "parts": e.parts,
                                  "theirs_text": e.theirs, "version": e.version}, status=409)
    except brain_reader.PageChanged as e:
        return web.json_response({"error": "page_changed", "message": str(e)}, status=409)
    except brain_reader.KeyPage as e:
        return web.json_response({"error": "key_page", "message": str(e)}, status=400)
    except brain_reader.PageMissing as e:
        return web.json_response({"error": "no_page", "message": str(e)}, status=404)
    except brain_reader.BrainError as e:
        return web.json_response({"error": "not_saved", "message": str(e)}, status=400)
    _audit(user, "brain_page_edit", f"{name}:{saved['path']}", request.remote, every=AUDIT_EVERY)
    # The agent's page index lists titles: rebuilt when the title may have changed (not on every autosave)
    if base_text is None or saved.get("merged") or _first_heading(base_text) != _first_heading(text):
        schedule_index(request.app, name, info["definition"])
    saved.pop("committed", None)
    return web.json_response({"ok": True, **saved})


async def handle_create(request: web.Request) -> web.Response:
    """POST /api/v2/agents/{name}/brain/page  {"folder": "projects/House", "title": "Garden"} — any folder of the
    brain ("" for its top); hidden folders are refused."""
    api = _api()
    name, info, user = await api._agent_or_404(request)
    try:
        body = await request.json()
        folder, title = str(body.get("folder") or ""), str(body["title"])
    except Exception:
        return web.json_response({"error": "invalid_request"}, status=400)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "brain_unavailable", "message": "The brain could not be reached."}, status=503)
    who, mail = _who(user)
    try:
        made = await asyncio.to_thread(brain_reader.create_page, runtime, name, folder, title, who, mail)
    except brain_reader.BrainError as e:
        return web.json_response({"error": "not_created", "message": str(e)}, status=400)
    _audit(user, "brain_page_create", f"{name}:{made['path']}", request.remote)
    schedule_index(request.app, name, info["definition"])
    return web.json_response({"ok": True, **made})


async def handle_editing(request: web.Request) -> web.Response:
    """POST /api/v2/agents/{name}/brain/editing  {"path", "open": true|false} — the editor is open on this page
    (sent when it opens and every minute or so), or was closed. Kept in the brain as a note the agent's rules read:
    a page someone is editing is left alone (its change goes to the inbox). Saves merge anyway: this only lowers
    the chance of a clash."""
    api = _api()
    name, _info, user = await api._agent_or_404(request)
    try:
        body = await request.json()
        path, open_ = brain_reader.safe_path(str(body["path"])), bool(body.get("open", True))
    except Exception:
        return web.json_response({"error": "invalid_request"}, status=400)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"ok": False})
    try:
        await asyncio.to_thread(brain_reader.mark_editing, runtime, name, path, _who(user)[0], open_)
    except brain_reader.BrainError:
        return web.json_response({"ok": False})
    return web.json_response({"ok": True})


async def handle_history(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/brain/history?path=… — who changed the page and when (the last 50 changes);
    ``who`` is a person's name, or ``agent`` for the agent's own hourly save."""
    _name, _user, out = await _call(request, brain_reader.history, request.query.get("path", ""))
    return out if isinstance(out, web.Response) else web.json_response(out)


# ── the agent's page index, rebuilt soon after a change made here ──────────────

INDEX_SCRIPT = ("[ -f /opt/data/scripts/brain_index.py ] || exit 0; export HERMES_HOME=/opt/data "
                "LOGOS_MEMORY_CHAR_LIMIT={limit}; python /opt/data/scripts/brain_index.py")


def refresh_agent_index(runtime: Any, name: str) -> None:
    """Run the agent's brain-index job now (it is hourly), so a page made or changed here is in the
    BRAIN INDEX its next conversation starts with. Blocks."""
    from gateway.agent_runtime import MEMORY_CHAR_LIMIT
    runtime.sbx(name, INDEX_SCRIPT.format(limit=MEMORY_CHAR_LIMIT))


def schedule_index(app: Any, name: str, definition: Dict[str, Any]) -> None:
    """After a page was saved or made through Logos: rebuild the agent's index a few seconds later (several
    saves in a row make one run). Quietly nothing when the agent has no index job or no sandbox."""
    if definition.get("brain_index") is False:
        return
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is None or not hasattr(runtime, "sbx"):
        return
    tasks = app.setdefault("brain_index_tasks", {})
    old = tasks.get(name)
    if old and not old.done():
        old.cancel()

    async def later():
        try:
            await asyncio.sleep(INDEX_REFRESH_DELAY)
            await asyncio.to_thread(refresh_agent_index, runtime, name)
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.warning("brain: could not rebuild %s's page index", name, exc_info=True)
    tasks[name] = asyncio.get_running_loop().create_task(later())


def register(app: web.Application) -> None:
    app.router.add_get("/api/v2/agents/{name}/brain", handle_index)
    app.router.add_get("/api/v2/agents/{name}/brain/changes", handle_changes)
    app.router.add_get("/api/v2/agents/{name}/brain/page", handle_page)
    app.router.add_get("/api/v2/agents/{name}/brain/search", handle_search)
    app.router.add_get("/api/v2/agents/{name}/brain/backlinks", handle_backlinks)
    app.router.add_get("/api/v2/agents/{name}/brain/shelf", handle_shelf)
    app.router.add_put("/api/v2/agents/{name}/brain/pins", require_csrf(handle_pin))
    app.router.add_put("/api/v2/agents/{name}/brain/page", require_csrf(handle_save))
    app.router.add_post("/api/v2/agents/{name}/brain/page", require_csrf(handle_create))
    app.router.add_post("/api/v2/agents/{name}/brain/editing", require_csrf(handle_editing))
    app.router.add_get("/api/v2/agents/{name}/brain/history", handle_history)
