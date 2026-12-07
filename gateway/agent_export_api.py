"""The routes of exporting a person's agent (7 Dec; gateway/agent_export.py, docs/agent-export.md).

    GET    /api/v2/people/{username}/exports                 whether it can be made, the one being made, the finished ones
    POST   /api/v2/people/{username}/exports {passphrase}    start making one (a background job, as removing is)
    GET    /api/v2/people/{username}/exports/{id}/download   the file, streamed
    DELETE /api/v2/people/{username}/exports/{id}            delete it now

**Who may**: the person themselves, for their own agent, and whoever manages Logos (the ``people`` capability), for
anyone's. Not a household admin: the file holds everything the agent knows about its person. These are the first
routes that are "yourself, or an admin", so the check is in the handlers (:func:`_allowed`) and not a
``require_admin`` wrapper, whose registry is of routes a member is always refused (docs/roles.md says so too).

The passphrase is in memory while the file is made and nowhere else: never logged, never in the audit log, never in
the small file beside the export. A finished export is deleted after a week (:func:`agent_export.sweep`, each hour).
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, Optional

from aiohttp import web

import gateway.auth.db as auth_db
from gateway import agent_export as ax
from gateway.auth import rbac
from gateway.auth.middleware import check_rate_limit, require_csrf

logger = logging.getLogger(__name__)

MAX_PASSPHRASE = 256
SWEEP_EVERY_S = 3600
STARTS_PER_HOUR = 6


def _min() -> int:
    from gateway import people as pp
    return pp.MIN_PASSWORD


def passphrase_problem(passphrase: Any) -> Optional[str]:
    """The same least length as an account password: the file is only as safe as this."""
    if not isinstance(passphrase, str) or len(passphrase) < _min():
        return f"Choose a passphrase of at least {_min()} characters."
    if len(passphrase) > MAX_PASSPHRASE:
        return "That passphrase is too long."
    if passphrase.strip() != passphrase:
        return "A passphrase cannot start or end with a space."
    return None


def _exporter(app: web.Application) -> Optional[ax.Exporter]:
    if app.get("export_factory"):                    # tests
        return app["export_factory"]()
    from gateway import people_api
    rt = people_api._runtime(app)
    return ax.Exporter(rt, auth_db) if rt is not None else None


def _allowed(request: web.Request) -> dict:
    """The person the request is about, if whoever asks may export their agent: themselves, or whoever manages
    Logos. Anyone else is refused before being told whether there is such a person."""
    from gateway import people_api
    me = people_api._me(request)
    username = str(request.match_info["username"] or "")
    if not rbac.is_admin(me, "people"):
        if not me.get("username") or username != me["username"]:
            raise web.HTTPForbidden(text='{"error":"forbidden"}', content_type="application/json")
    user = people_api._target(username)
    if not ax.NAME_RE.match(user.get("username") or ""):
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    return user


def _job(app: web.Application, username: str) -> Optional[Dict[str, Any]]:
    return (app.get("export_jobs") or {}).get(username)


def _job_view(job: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not job:
        return None
    return {k: job[k] for k in ("state", "label", "error", "id", "started") if job.get(k) is not None}


async def handle_list(request: web.Request) -> web.Response:
    user = _allowed(request)
    username = user["username"]
    ex = _exporter(request.app)
    if ex is None:
        return web.json_response({"error": "unavailable", "message": "Agents are not run from this Logos."}, status=503)
    await asyncio.to_thread(ax.sweep, ex.env)
    job = _job(request.app, username)
    running = bool(job and job["state"] == "running")
    why = None if running else await asyncio.to_thread(ex.why_not, username)
    from gateway import people_api
    if not why and people_api._busy(request.app, username):
        why = "Something else is being done for them just now; try again in a moment."
    return web.json_response({
        "username": username, "display_name": user.get("display_name") or username,
        "can": not why and not running, "why_not": why, "min_passphrase": _min(), "keep_days": ax.KEEP_DAYS,
        "job": _job_view(job), "exports": await asyncio.to_thread(ax.exports, ex.env, username)})


async def handle_start(request: web.Request) -> web.Response:
    from gateway import people_api
    user = _allowed(request)
    username = user["username"]
    me = people_api._me(request)
    body = await people_api._body(request)
    problem = passphrase_problem(body.get("passphrase"))
    if problem:
        return people_api._refuse(problem)
    ex = _exporter(request.app)
    if ex is None:
        return people_api._refuse("Agents are not run from this Logos.", 503, "unavailable")
    job = _job(request.app, username)
    if (job and job["state"] == "running") or people_api._busy(request.app, username):
        return people_api._refuse("Something is already being done for them; wait for it to finish.", 409, "busy")
    why = await asyncio.to_thread(ex.why_not, username)
    if why:
        return people_api._refuse(why, 409, "nothing_to_export")
    if not check_rate_limit(me["id"] or request.remote or "unknown", max_requests=STARTS_PER_HOUR, window=3600, scope="agent-export"):
        return people_api._refuse("That is a lot of exports in an hour; try again later.", 429, "rate_limited")
    passphrase = body["passphrase"]
    job = {"state": "running", "label": "Starting", "error": None, "id": None, "started": int(time.time())}
    request.app.setdefault("export_jobs", {})[username] = job

    def progress(label: str) -> None:
        job["label"] = label

    async def run() -> None:
        # After any other People job, and no other meanwhile: a removal must not take the volumes from under it.
        async with people_api._lock(request.app):
            try:
                meta = await asyncio.to_thread(ex.build, username, passphrase, me.get("username") or "", progress)
                job.update(state="done", label="Ready", id=meta["id"])
                logger.info("agent export: %s made for %s (%d bytes)", meta["id"], username, meta["bytes"])
            except ax.ExportError as e:
                job.update(state="failed", error=str(e))
                logger.warning("agent export: for %s failed: %s", username, e)
            except Exception as e:                  # the reason goes to the log; never the passphrase
                job.update(state="failed", error="The export could not be made.")
                logger.warning("agent export: for %s failed: %s", username, type(e).__name__)
    job["task"] = asyncio.ensure_future(run())
    people_api._audit(request, "agent_export_started", user, username=username)
    return web.json_response({"ok": True, "job": _job_view(job)}, status=202)


def _file(request: web.Request, user: dict):
    ex = _exporter(request.app)
    export_id = str(request.match_info["id"] or "")
    path = ax.file_of(ex.env, user["username"], export_id) if ex is not None else None
    if path is None:
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    return ex, export_id, path


async def handle_download(request: web.Request) -> web.StreamResponse:
    from gateway import people_api
    user = _allowed(request)
    _ex, export_id, path = _file(request, user)
    day = time.strftime("%Y-%m-%d", time.gmtime(path.stat().st_mtime))
    people_api._audit(request, "agent_export_downloaded", user, username=user["username"], export=export_id)
    # Sent from the disk in pieces (never read whole), and kept by no cache on the way.
    return web.FileResponse(path, chunk_size=ax.CHUNK, headers={
        "Content-Type": "application/octet-stream", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'attachment; filename="{user["username"]}-agent-{day}{ax.SUFFIX}"'})


async def handle_delete(request: web.Request) -> web.Response:
    from gateway import people_api
    user = _allowed(request)
    ex, export_id, _path = _file(request, user)
    await asyncio.to_thread(ax.delete, ex.env, user["username"], export_id)
    job = _job(request.app, user["username"])
    if job and job.get("id") == export_id:
        request.app["export_jobs"].pop(user["username"], None)
    people_api._audit(request, "agent_export_deleted", user, username=user["username"], export=export_id)
    return web.json_response({"ok": True})


async def _startup(app: web.Application) -> None:
    """Each hour, delete the finished exports of more than a week ago."""
    async def loop() -> None:
        while True:
            try:
                ex = _exporter(app)
                if ex is not None:
                    gone = await asyncio.to_thread(ax.sweep, ex.env)
                    if gone:
                        logger.info("agent export: %d export(s) of more than %d days ago deleted", gone, ax.KEEP_DAYS)
            except Exception as e:
                logger.warning("agent export: clean-up failed: %s", type(e).__name__)
            await asyncio.sleep(SWEEP_EVERY_S)
    app["export_sweep"] = asyncio.ensure_future(loop())

    async def stop(_app: web.Application) -> None:
        app["export_sweep"].cancel()
    app.on_cleanup.append(stop)


def register(app: web.Application) -> None:
    app.router.add_get("/api/v2/people/{username}/exports", handle_list)
    app.router.add_post("/api/v2/people/{username}/exports", require_csrf(handle_start))
    app.router.add_get("/api/v2/people/{username}/exports/{id}/download", handle_download)
    app.router.add_delete("/api/v2/people/{username}/exports/{id}", require_csrf(handle_delete))
    app.on_startup.append(_startup)
