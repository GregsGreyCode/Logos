"""The routes of bringing an exported agent in (10 Dec; gateway/agent_import.py, docs/agent-export.md).

    GET    /api/v2/people/{username}/imports                       whether it can be done, the file they sent, the job,
                                                                   the copies kept; with ?look=1 also whether their
                                                                   agent is new and what it has (it is read for that)
    POST   /api/v2/people/{username}/imports                       the file itself as the body: kept, never opened here
    POST   /api/v2/people/{username}/imports/{id}/open   {passphrase}                  what is in it
    POST   /api/v2/people/{username}/imports/{id}/apply  {passphrase, parts, replace}  put the chosen parts back (a job)
    DELETE /api/v2/people/{username}/imports/{id}                  forget the file
    POST   /api/v2/people/{username}/imports/copies/{copy}/restore the agent as it was before an import (a job)
    DELETE /api/v2/people/{username}/imports/copies/{copy}         delete one copy now, before its 30 days are over

**Who may**: as for exporting (:func:`agent_export_api._allowed`): the person themselves, for their own agent, and
whoever manages Logos, for anyone's. Not a household admin.

The file is written to the disk as it arrives and read from there in pieces: one of many GB is never in memory. The
passphrase comes with each of the two steps and is kept nowhere: not in a log, not in the audit log, not beside the
file. ``replace`` must be true for an agent that already has conversations or notes of its own.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Dict, Optional

from aiohttp import web

import gateway.auth.db as auth_db
from gateway import agent_export as ax
from gateway import agent_import as ai
from gateway.agent_export_api import MAX_PASSPHRASE, _allowed
from gateway.auth.middleware import check_rate_limit, require_csrf

logger = logging.getLogger(__name__)

UPLOADS_PER_HOUR = 6
OPENS_PER_HOUR = 30                 # each is a guess at a passphrase
STARTS_PER_HOUR = 6
SWEEP_EVERY_S = 3600


def _importer(app: web.Application) -> Optional[ai.Importer]:
    if app.get("import_factory"):                    # tests
        return app["import_factory"]()
    # A trial switch (10 Dec): bringing an agent in replaces things, and has only been tried with stand-ins. Off
    # unless this Logos's environment says LOGOS_AGENT_IMPORT=1; the row in Settings stays hidden while it is off.
    if os.environ.get("LOGOS_AGENT_IMPORT") != "1":
        return None
    from gateway import people_api
    rt = people_api._runtime(app)
    return ai.Importer(rt, auth_db) if rt is not None else None


def _job(app: web.Application, username: str) -> Optional[Dict[str, Any]]:
    return (app.get("import_jobs") or {}).get(username)


def _job_view(job: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not job:
        return None
    return {k: job[k] for k in ("kind", "state", "label", "error", "code", "result", "started") if job.get(k) is not None}


def _running(app: web.Application, username: str) -> bool:
    from gateway import people_api
    job = _job(app, username)
    other = (app.get("export_jobs") or {}).get(username)
    return bool((job and job["state"] == "running") or (other and other["state"] == "running") or people_api._busy(app, username))


def _refusal(e: ax.ExportError) -> web.Response:
    """An opening or a check that said no, as it is: the words are for whoever asked."""
    from gateway import people_api
    if isinstance(e, ax.WrongPassphrase):
        return people_api._refuse(str(e), 400, "wrong_passphrase")
    if isinstance(e, ax.UnknownFormat):
        return people_api._refuse(str(e), 400, "unknown_format")
    if isinstance(e, ax.Damaged):
        return people_api._refuse(str(e), 400, "damaged")
    code = getattr(e, "code", "refused")
    return people_api._refuse(str(e), 404 if code in ("no_file", "no_copy") else 409, code)


def _passphrase(body: Dict[str, Any]) -> Optional[str]:
    p = body.get("passphrase")
    return p if isinstance(p, str) and 0 < len(p) <= MAX_PASSPHRASE else None


def _me_key(request: web.Request, me: Dict[str, Any]) -> str:
    return str(me.get("id") or request.remote or "unknown")


async def handle_state(request: web.Request) -> web.Response:
    user = _allowed(request)
    username = user["username"]
    im = _importer(request.app)
    if im is None:
        return web.json_response({"error": "unavailable", "message": "Agents are not run from this Logos."}, status=503)
    await asyncio.to_thread(ai.sweep, im.env)
    job = _job(request.app, username)
    running = bool(job and job["state"] == "running")
    why = None if running else await asyncio.to_thread(im.why_not, username)
    if not why and not running and _running(request.app, username):
        why = "Something else is being done for them just now; try again in a moment."
    state: Dict[str, Any] = {}
    if not why and not running and request.query.get("look"):       # reading the agent takes a moment: only when asked
        try:
            state = await asyncio.to_thread(im.state, username)
        except ax.ExportError as e:
            why = str(e)
    upload = await asyncio.to_thread(ai.upload_of, im.env, username)
    return web.json_response({
        "username": username, "display_name": user.get("display_name") or username,
        "can": not why and not running, "why_not": why, "keep_days": ai.KEEP_DAYS,
        "max_bytes": await asyncio.to_thread(ai.room, im.env), **state,
        "upload": {k: upload[k] for k in ("id", "bytes", "sent")} if upload else None, "job": _job_view(job),
        "copies": [{k: c.get(k) for k in ("id", "made", "delete_after", "bytes", "why")}
                   for c in await asyncio.to_thread(ai.copies, im.env, username)]})


async def handle_upload(request: web.Request) -> web.Response:
    """The file, as the request's body, straight to the disk. Nothing is opened: that needs the passphrase."""
    from gateway import people_api
    user = _allowed(request)
    username = user["username"]
    me = people_api._me(request)
    im = _importer(request.app)
    if im is None:
        return people_api._refuse("Agents are not run from this Logos.", 503, "unavailable")
    if _running(request.app, username):
        return people_api._refuse("Something is already being done for them; wait for it to finish.", 409, "busy")
    why = await asyncio.to_thread(im.why_not, username)
    if why:
        return people_api._refuse(why, 409, "no_agent")
    if not check_rate_limit(_me_key(request, me), max_requests=UPLOADS_PER_HOUR, window=3600, scope="agent-import-upload"):
        return people_api._refuse("That is a lot of files in an hour; try again later.", 429, "rate_limited")
    limit = await asyncio.to_thread(ai.room, im.env)
    too_big = people_api._refuse("There is not enough room on this Logos's disk for that file.", 413, "too_big")
    if request.content_length is not None and request.content_length > limit:
        return too_big
    upload_id, part = await asyncio.to_thread(ai.begin_upload, im.env, username)
    size, head, refused = 0, b"", None
    try:
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            async for chunk in request.content.iter_chunked(ax.CHUNK):
                if len(head) < len(ax.MAGIC):
                    head += chunk[:len(ax.MAGIC) - len(head)]
                    if not ax.MAGIC.startswith(head):
                        refused = people_api._refuse(str(ax.UnknownFormat()), 400, "unknown_format")
                        break
                size += len(chunk)
                if size > limit:
                    refused = too_big
                    break
                await asyncio.to_thread(f.write, chunk)
        if refused is None and len(head) < len(ax.MAGIC):
            refused = people_api._refuse(str(ax.UnknownFormat()), 400, "unknown_format")
        if refused is not None:
            part.unlink(missing_ok=True)
            return refused
        meta = await asyncio.to_thread(ai.finish_upload, im.env, username, upload_id, me.get("username") or "")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    logger.info("agent import: a file of %d bytes was sent for %s", meta["bytes"], username)
    return web.json_response({"ok": True, "upload": {k: meta[k] for k in ("id", "bytes", "sent")}}, status=201)


async def handle_open(request: web.Request) -> web.Response:
    from gateway import people_api
    user = _allowed(request)
    username = user["username"]
    me = people_api._me(request)
    body = await people_api._body(request)
    passphrase = _passphrase(body)
    if passphrase is None:
        return people_api._refuse("Give the file's passphrase.")
    im = _importer(request.app)
    if im is None:
        return people_api._refuse("Agents are not run from this Logos.", 503, "unavailable")
    if _running(request.app, username):
        return people_api._refuse("Something is already being done for them; wait for it to finish.", 409, "busy")
    if not check_rate_limit(_me_key(request, me), max_requests=OPENS_PER_HOUR, window=3600, scope="agent-import-open"):
        return people_api._refuse("That is a lot of tries in an hour; try again later.", 429, "rate_limited")
    try:
        return web.json_response(await asyncio.to_thread(im.open, username, str(request.match_info["id"]), passphrase))
    except ax.ExportError as e:
        return _refusal(e)
    except Exception as e:                          # the reason goes to the log; never the passphrase
        logger.warning("agent import: opening the file for %s failed: %s", username, type(e).__name__)
        return people_api._refuse("The file could not be opened.", 500, "failed")


def _start(request: web.Request, user: dict, kind: str, work, audit: Dict[str, Any]) -> web.Response:
    """Run ``work(progress)`` (blocking) as this person's job, after any other People job and with none meanwhile."""
    from gateway import people_api
    app, username = request.app, user["username"]
    by = (request.get("current_user") or {}).get("sub")
    job: Dict[str, Any] = {"kind": kind, "state": "running", "label": "Starting", "error": None, "code": None, "result": None,
                           "started": int(time.time())}
    app.setdefault("import_jobs", {})[username] = job

    def progress(label: str) -> None:
        job["label"] = label

    def note(action: str) -> None:
        try:
            auth_db.write_audit_log(by, action, target_type="user", target_id=user["id"], metadata={"username": username, **audit})
        except Exception:
            logger.warning("agent import: %s for %s could not be written to the audit log", action, username)

    async def run() -> None:
        async with people_api._lock(app):
            try:
                result = await asyncio.to_thread(work, progress)
                job.update(state="done", label="Done", result=result)
                logger.info("agent import: %s for %s done", kind, username)
                note(f"agent_{kind}_done")
            except ax.ExportError as e:
                job.update(state="failed", error=str(e), code=getattr(e, "code", "refused"))
                logger.warning("agent import: %s for %s failed: %s", kind, username, e)
                note(f"agent_{kind}_failed")
            except Exception as e:                  # the reason goes to the log; never the passphrase
                job.update(state="failed", error="It could not be done. Nothing more is known here; whoever manages Logos can look.",
                           code="failed")
                logger.warning("agent import: %s for %s failed: %s", kind, username, type(e).__name__)
                note(f"agent_{kind}_failed")
    job["task"] = asyncio.ensure_future(run())
    people_api._audit(request, f"agent_{kind}_started", user, username=username, **audit)
    return web.json_response({"ok": True, "job": _job_view(job)}, status=202)


async def handle_apply(request: web.Request) -> web.Response:
    from gateway import people_api
    user = _allowed(request)
    username = user["username"]
    me = people_api._me(request)
    body = await people_api._body(request)
    passphrase = _passphrase(body)
    if passphrase is None:
        return people_api._refuse("Give the file's passphrase.")
    parts, replace = body.get("parts"), body.get("replace") is True
    im = _importer(request.app)
    if im is None:
        return people_api._refuse("Agents are not run from this Logos.", 503, "unavailable")
    if _running(request.app, username):
        return people_api._refuse("Something is already being done for them; wait for it to finish.", 409, "busy")
    upload_id = str(request.match_info["id"])
    try:                                            # every refusal that needs nothing stopped, said at once
        chosen = await asyncio.to_thread(im.check, username, upload_id, passphrase, parts, replace)
    except ax.ExportError as e:
        return _refusal(e)
    if not check_rate_limit(_me_key(request, me), max_requests=STARTS_PER_HOUR, window=3600, scope="agent-import"):
        return people_api._refuse("That is a lot of imports in an hour; try again later.", 429, "rate_limited")
    by = me.get("username") or ""
    return _start(request, user, "import",
                  lambda progress: im.apply(username, upload_id, passphrase, chosen, replace, by, progress),
                  {"parts": chosen, "replace": replace})


async def handle_forget(request: web.Request) -> web.Response:
    from gateway import people_api
    user = _allowed(request)
    im = _importer(request.app)
    if im is None or not await asyncio.to_thread(ai.upload_of, im.env, user["username"], str(request.match_info["id"])):
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    if _running(request.app, user["username"]):
        return people_api._refuse("It is being brought in just now.", 409, "busy")
    await asyncio.to_thread(ai.forget_upload, im.env, user["username"])
    return web.json_response({"ok": True})


async def handle_restore(request: web.Request) -> web.Response:
    from gateway import people_api
    user = _allowed(request)
    username = user["username"]
    me = people_api._me(request)
    im = _importer(request.app)
    copy_id = str(request.match_info["copy"])
    if im is None or not any(c["id"] == copy_id for c in await asyncio.to_thread(ai.copies, im.env, username)):
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    if _running(request.app, username):
        return people_api._refuse("Something is already being done for them; wait for it to finish.", 409, "busy")
    by = me.get("username") or ""
    return _start(request, user, "import_put_back", lambda progress: im.put_back(username, copy_id, by, progress), {"copy": copy_id})


async def handle_delete_copy(request: web.Request) -> web.Response:
    """One copy deleted now. Not while anything is being done for them: a copy being put back, or the one an import
    would fall back on, is not taken from under it."""
    from gateway import people_api
    user = _allowed(request)
    username = user["username"]
    im = _importer(request.app)
    copy_id = str(request.match_info["copy"])
    if im is None or not any(c["id"] == copy_id for c in await asyncio.to_thread(ai.copies, im.env, username)):
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    if _running(request.app, username):
        return people_api._refuse("Something is being done for them just now; wait for it to finish.", 409, "busy")
    # Set aside here, with no await since the look above: a put back that starts after this no longer finds it.
    aside = ai.set_copy_aside(im.env, username, copy_id)
    if aside is None:
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    await asyncio.to_thread(ai.delete_aside, aside)
    logger.info("agent import: a copy of %s's agent was deleted", username)
    people_api._audit(request, "agent_import_copy_deleted", user, username=username, copy=copy_id)
    return web.json_response({"ok": True})


async def _startup(app: web.Application) -> None:
    """Each hour, delete the copies of more than 30 days ago and the files sent and never brought in."""
    async def loop() -> None:
        while True:
            try:
                im = _importer(app)
                if im is not None:
                    gone = await asyncio.to_thread(ai.sweep, im.env)
                    if gone:
                        logger.info("agent import: %d cop(ies) of more than %d days ago deleted", gone, ai.KEEP_DAYS)
            except Exception as e:
                logger.warning("agent import: clean-up failed: %s", type(e).__name__)
            await asyncio.sleep(SWEEP_EVERY_S)
    app["import_sweep"] = asyncio.ensure_future(loop())

    async def stop(_app: web.Application) -> None:
        app["import_sweep"].cancel()
    app.on_cleanup.append(stop)


def register(app: web.Application) -> None:
    app.router.add_get("/api/v2/people/{username}/imports", handle_state)
    app.router.add_post("/api/v2/people/{username}/imports", require_csrf(handle_upload))
    app.router.add_post("/api/v2/people/{username}/imports/{id}/open", require_csrf(handle_open))
    app.router.add_post("/api/v2/people/{username}/imports/{id}/apply", require_csrf(handle_apply))
    app.router.add_delete("/api/v2/people/{username}/imports/{id}", require_csrf(handle_forget))
    app.router.add_post("/api/v2/people/{username}/imports/copies/{copy}/restore", require_csrf(handle_restore))
    app.router.add_delete("/api/v2/people/{username}/imports/copies/{copy}", require_csrf(handle_delete_copy))
    app.on_startup.append(_startup)
