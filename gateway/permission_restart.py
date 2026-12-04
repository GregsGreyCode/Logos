"""Settings › Permissions: the changes that wait for an agent to restart, and "Restart now" (4 Dec).

Some of what a lowered cell means is inside the agent's own sandbox: the tools it is shown and the routines it runs
(gateway/permission_table.py ``shape``). Those only change when the agent is set up again, so such a change *waits*,
the page says so in a banner for each agent, and whoever manages Logos presses Restart now:

    POST /api/v2/permissions/restart   {agent, household?, when_idle?}   start it (202), or say why not (409)
    GET  /api/v2/permissions/restart?agent=…                             how that is going
    POST /api/v2/permissions/discard   {agent, household?}               undo what waits (each cell put back)

It is the same restart as on an agent's own settings page (gateway/agent_settings_api.py: the same job list, so one
agent at a time; the same idle check; the same ``scripts/logos-agent up``), with ``--permissions-waiting`` so that this
restart, and no other, takes what waits. Nothing here restarts an agent by itself: only the admin's press does
(whoever manages Logos, or a household admin for an agent of a household they manage: checked here against the grid
the server works out, never what the browser said alone).

- Only when the agent is idle. In the middle of a reply the answer is 409 ``agent_busy``; the page then offers
  "Restart when idle" (``when_idle: true``), which waits for it, half an hour at most.
- When it comes back, what waited is in force (``up`` notes it in the table), and the agent's people are told.
- When it does not, Logos sets it up again as it was (a plain ``up``), the changes stay waiting, and the banner says why.

What waits is in the household's table file, so it is still there after the dashboard restarts; only the progress of
a restart under way is kept in memory, as for the agent settings.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Mapping, Optional

from aiohttp import web

from gateway import agent_settings_api as A
from gateway import permissions as P
from gateway.auth import rbac

logger = logging.getLogger(__name__)

IDLE_WAIT_S = 1800.0         # how long "Restart when idle" waits for the agent to be idle
TAKE = ("--permissions-waiting",)
ADMIN_ONLY = {"error": "forbidden",
              "message": "Only your household's admin or whoever manages Logos restarts an agent from here."}
NOT_YOURS = "You do not manage that household."


def _err(status: int, error: str, message: str, **extra: Any) -> web.Response:
    return web.json_response({"error": error, "message": message, **extra}, status=status)


def jobs_of(app: Any) -> Dict[str, dict]:
    """The restarts under way, shared with the agent settings: `up` also refreshes the shared services, so one at a time."""
    return app.setdefault("agent_settings_jobs", {})


def states(app: Any, names: List[str]) -> Dict[str, dict]:
    """``{agent: how its restart from this page is going}``, for the agents that have one (GET /api/v2/permissions)."""
    jobs = app.get("agent_settings_jobs") or {}
    return {n: view_of(jobs[n]) for n in names if (jobs.get(n) or {}).get("permissions")}


def view_of(job: Optional[Mapping[str, Any]]) -> dict:
    out = A.job_view(job)
    if job and job.get("reason"):
        out["reason"] = job["reason"]
    return out


def manages(grid: Mapping[str, Any], name: str) -> bool:
    """This person may change this agent here: the grid shown is of a household they manage (``admin``, as
    permissions.view works it out) and the agent is one of it."""
    return bool(grid.get("admin")) and any(a["name"] == name for a in grid.get("agents") or [])


def waiting_for(grid: Mapping[str, Any], name: str) -> Optional[Dict[str, Any]]:
    return next((w for w in grid.get("waiting") or [] if w["agent"] == name), None)


async def _busy(app: Any, runtime: Any, name: str) -> bool:
    check = app.get("permissions_busy") or A.is_busy
    return bool(await check(app, runtime, name))


def _why(job: Mapping[str, Any]) -> str:
    """The last thing `up` said, as the reason it did not work."""
    lines = [ln for ln in job.get("lines") or [] if ln.strip()]
    return lines[-1].strip()[:200] if lines else "it gave no reason"


async def run(app: Any, runtime: Any, name: str, waited: Mapping[str, Any], job: dict, user: Mapping[str, str],
              when_idle: bool, told: Any = None, ip: Any = None) -> None:
    """The restart itself, in the background: wait for idle (only when asked to), `up` with what waits, then either
    "in force" or the agent put back as it was. ``told``: an awaitable called with nothing once it worked."""
    from gateway import permission_table as pt
    shown, n = waited["display_name"], len(waited["changes"])
    up = app.get("permissions_up") or A.run_up
    try:
        deadline = time.monotonic() + IDLE_WAIT_S
        while await _busy(app, runtime, name):
            if not when_idle:
                job.update(state="failed", reason="agent_busy",
                           message=f"{shown} started a reply, so it was not restarted. The changes are still waiting.")
                return
            if time.monotonic() > deadline:
                job.update(state="failed", reason="agent_busy",
                           message=f"{shown} was busy for {int(IDLE_WAIT_S // 60)} minutes, so it was not restarted. "
                                   "The changes are still waiting.")
                return
            job.update(state="waiting", message=f"Waiting for {shown} to be idle…")
            await asyncio.sleep(A.POLL_S)
        job.update(state="restarting", message=f"Restarting {shown} with the new permissions: about a minute without replies.")
        rc = await up(runtime, name, job, TAKE)
        if rc == 0:
            await asyncio.to_thread(pt.note_built, runtime.env, name)        # `up` did already; again costs nothing
            job.update(state="done", message=f"{shown} is back. " + ("1 change is" if n == 1 else f"{n} changes are")
                                             + " now in force.")
            if told is not None:
                try:
                    await told()
                except Exception as e:
                    logger.warning("permissions: the people were not told of the restart: %s", type(e).__name__)
        else:
            why = _why(job)
            job.update(message=f"{shown} did not come back with the changes. Setting it up again as it was…")
            back = await up(runtime, name, job, ())
            job.update(state="failed", reason="failed", message=(
                f"{shown} did not come back with the changes, so Logos set it up again as it was. The changes are "
                f"still waiting. Why: {why}" if back == 0 else
                f"{shown} did not come back, with the changes or as it was. The changes are still waiting. Why: {why}"))
        for key in ("models_overview", "activity_cache"):
            if hasattr(app, "pop"):
                app.pop(key, None)
    except Exception as e:
        logger.exception("permissions: restarting %s failed", name)
        job.update(state="failed", reason="failed",
                   message=f"It did not work ({type(e).__name__}). The changes are still waiting.")
    finally:
        job["finished"] = time.time()
        try:
            import gateway.auth.db as auth_db
            auth_db.write_audit_log(str(user.get("id") or ""), "permission_restart", target_type="agent", target_id=name,
                                    metadata={"result": job["state"], "changes": n,
                                              "seconds": int(job["finished"] - job["started"])}, ip_address=ip)
        except Exception:
            pass


async def _context(request: web.Request):
    """(user, runtime, listed, body) or a Response."""
    from gateway import agent_chat
    from gateway import dashboard_api as d
    user = d._user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return _err(503, "no_backend", "Logos cannot reach its agents just now.")
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict) or not str(body.get("agent") or ""):
        return _err(400, "bad_request", "Send {agent}.")
    listed = await asyncio.to_thread(agent_chat.sync_definitions, runtime, d.auth_db)
    return user, runtime, listed, body


@rbac.require_admin("permissions_edit", body=ADMIN_ONLY)
async def handle_restart(request: web.Request) -> web.Response:
    """POST /api/v2/permissions/restart: the admin's Restart now for one agent."""
    got = await _context(request)
    if isinstance(got, web.Response):
        return got
    user, runtime, listed, body = got
    name, when_idle = str(body["agent"]), body.get("when_idle") is True
    try:
        grid = await asyncio.to_thread(P.view, runtime, listed, user, str(body.get("household") or "") or None)
    except PermissionError:
        return _err(403, "forbidden", NOT_YOURS)
    if not manages(grid, name):
        return _err(403, "forbidden", NOT_YOURS)
    waited = waiting_for(grid, name)
    if waited is None:
        return _err(409, "nothing_waiting", "Nothing is waiting for that agent to restart.")
    shown = waited["display_name"]
    jobs = jobs_of(request.app)
    other = next((n for d_ in (jobs, request.app.get("agent_power_jobs") or {}) for n, j in d_.items()
                  if j.get("state") in A.RUNNING), None)
    if other:
        return _err(409, "busy", "An agent is restarting already. Try again when it is back.", agent=other)
    if await asyncio.to_thread(runtime.is_stopped, name):
        return _err(409, "stopped", f"{shown} is stopped. Start it first; the changes stay waiting until then.")
    if not when_idle and await _busy(request.app, runtime, name):
        return _err(409, "agent_busy", f"{shown} is in the middle of a reply, so it was not restarted. "
                                       "It can be restarted as soon as it is idle.")
    job = {"state": "waiting", "message": "Starting…", "started": time.time(), "finished": None, "lines": [],
           "by": user["username"], "permissions": True, "household": grid.get("household")}
    jobs[name] = job

    async def told() -> None:
        from gateway import permission_notices as pn
        agents = await asyncio.to_thread(P.load_agents, runtime)
        members = pn.members_of(runtime.env, agents, grid.get("household"))
        await pn.tell(request.app, pn.build_restart(grid, listed, members, user, waited), runtime.env)

    tasks = request.app.setdefault("agent_settings_tasks", set())
    task = asyncio.create_task(run(request.app, runtime, name, waited, job, user, when_idle, told, request.remote))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return web.json_response(view_of(job), status=202)


async def handle_restart_get(request: web.Request) -> web.Response:
    """GET /api/v2/permissions/restart?agent=: how the restart is going (``idle`` when there is none from this page)."""
    from gateway import dashboard_api as d
    user = d._user(request)
    if not rbac.is_admin_anywhere(user, "permissions_edit"):
        return web.json_response(ADMIN_ONLY, status=403)
    job = (request.app.get("agent_settings_jobs") or {}).get(request.query.get("agent") or "")
    if job and not rbac.is_admin(user, "permissions_edit", household=job.get("household")):
        job = None                              # another household's restart is not theirs to watch
    return web.json_response(view_of(job if job and job.get("permissions") else None))


@rbac.require_admin("permissions_edit", body=ADMIN_ONLY)
async def handle_discard(request: web.Request) -> web.Response:
    """POST /api/v2/permissions/discard: one agent's waiting changes are undone, each cell put back to the level its
    sandbox was built with. It is an ordinary change (permissions.change: the same checks, the same log, the services
    told again), so where a service already refused, it stops refusing; the agent's people are told "put back"."""
    from gateway import people_api
    from gateway import dashboard_api as d
    got = await _context(request)
    if isinstance(got, web.Response):
        return got
    user, runtime, listed, body = got
    name = str(body["agent"])
    if (jobs_of(request.app).get(name) or {}).get("state") in A.RUNNING:
        return _err(409, "restarting", "It is restarting with these changes now.")
    apply = request.app.get("permissions_apply") or P.apply_services

    def work() -> Dict[str, Any]:
        grid = P.view(runtime, listed, user, str(body.get("household") or "") or None)
        if not manages(grid, name):
            raise PermissionError(name)
        waited = waiting_for(grid, name)
        if waited is None:
            return {**grid, "done": []}
        back = [{"agent": name, "cell": c["cell"], "level": c["from"]} for c in waited["changes"]]
        return P.change(runtime, listed, user, {"household": grid["household"], "changes": back}, apply)

    async with people_api._lock(request.app):
        try:
            out = await asyncio.to_thread(work)
        except PermissionError:
            return _err(403, "forbidden", NOT_YOURS)
        except P.Refusal as e:
            return _err(400, "refused", str(e))
        except RuntimeError as e:
            return _err(502, "not_applied", f"Nothing was changed: {e}.")
    try:
        from gateway import permission_notices as pn
        if out.get("done"):
            for e in out["done"]:
                d.auth_db.write_audit_log(str(user.get("id") or ""), "permission_changed", target_type="agent",
                                          target_id=e["agent"], ip_address=request.remote,
                                          metadata={"cell": e["cell"], "from": e["from"], "to": e["to"],
                                                    "household": out.get("household"), "discarded": True})
            agents = await asyncio.to_thread(P.load_agents, runtime)
            members = pn.members_of(runtime.env, agents, out.get("household"))
            await pn.tell(request.app, pn.build(out, listed, members, user, undo=True), runtime.env)
    except Exception as e:
        logger.warning("permissions: the people were not told of the discard: %s", type(e).__name__)
    out["restart"] = states(request.app, [a["name"] for a in out.get("agents") or []])
    return web.json_response(out)


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_post("/api/v2/permissions/restart", require_csrf(handle_restart))
    app.router.add_get("/api/v2/permissions/restart", handle_restart_get)
    app.router.add_post("/api/v2/permissions/discard", require_csrf(handle_discard))
