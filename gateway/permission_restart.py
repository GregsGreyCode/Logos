"""Settings › Permissions: the changes that wait for an agent to restart, and "Restart now" (4 Dec).

Some of what a lowered cell means is inside the agent's own sandbox: the tools it is shown and the routines it runs
(gateway/permission_table.py ``shape``). Those only change when the agent is set up again, so such a change *waits*,
the page says so in a banner for each agent, and whoever manages Logos presses Restart now:

    POST /api/v2/permissions/restart   {agent, household?, when_idle?}   start it (202), or say why not (409)
    GET  /api/v2/permissions/restart?agent=…                             how that is going
    POST /api/v2/permissions/restart/cancel {agent, household?}          stop waiting for it to be idle
    POST /api/v2/permissions/discard   {agent, household?}               undo what waits (each cell put back)

It is the same restart as on an agent's own settings page (gateway/agent_settings_api.py: the same job list, so one
agent at a time; the same idle check; the same ``scripts/logos-agent up``). Any restart of the agent takes what waits
(a deploy, a change of its settings: ``up`` builds the sandbox with what was chosen); this one is there so that
nobody has to wait for one. Nothing here restarts an agent by itself: only the admin's press does
(whoever manages Logos, or a household admin for an agent of a household they manage: checked here against the grid
the server works out, never what the browser said alone).

- Only when the agent is idle. In the middle of a reply the answer is 409 ``agent_busy``; the page then offers
  "Restart when idle" (``when_idle: true``), which waits for it, half an hour at most. While it only waits it holds
  nothing (7 Dec: it held the one-restart-at-a-time place, so for half an hour no agent could be stopped, started or
  restarted): its job is ``queued``, which the page is shown as "waiting", and it takes the place only when it
  restarts. It ends at once when it is cancelled (POST …/restart/cancel), when its agent is stopped, when the
  agent's settings are applied or another restart of it is asked for, and when what waited is discarded.
- When it comes back, what waited is in force (``up`` notes it in the table), and the agent's people are told.
- When it does not, Logos sets it up again as it was (``up --permissions-as-built``), the changes stay waiting, and
  the banner says why.
- A restart that was not from here took what waited too: ``up`` leaves a note in the table, and the dashboard tells
  the agent's people within a minute (:func:`tell_took`, looked at every :data:`TOOK_S`).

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
TAKE: tuple = ()                 # every `up` takes what waits
AS_BUILT = ("--permissions-as-built",)
CANCELLED = "cancelled"      # a wait for idle that was stopped: over, kept nowhere, not a failure
QUEUED = "queued"            # waiting for the agent to be idle: not one of A.RUNNING, so nothing else waits for it
TOOK_S = 60.0                # how often the dashboard looks for what a restart from elsewhere took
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
    if out.get("state") == QUEUED:
        out.update(state="waiting", can_cancel=True)        # to the page it waits, as before; it may be cancelled
    if job and job.get("reason"):
        out["reason"] = job["reason"]
    return out


def manages(grid: Mapping[str, Any], name: str) -> bool:
    """This person may change this agent here: the grid shown is of a household they manage (``admin``, as
    permissions.view works it out) and the agent is one of it."""
    return bool(grid.get("admin")) and any(a["name"] == name for a in grid.get("agents") or [])


def _taken(app: Any, but: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    """The agent that is stopping, starting or restarting just now (the one place), or None."""
    return next((n for d_ in (jobs_of(app), app.get("agent_power_jobs") or {}) for n, j in d_.items()
                 if j is not but and j.get("state") in A.RUNNING), None)


def cancel(app: Any, name: str, message: str = "") -> bool:
    """End a restart that only waits for its agent to be idle. True when there was one."""
    job = jobs_of(app).get(name)
    if not job or job.get("state") != QUEUED:
        return False
    # Not a failure (7 Dec: it was kept as one, so the page opened later showed a red banner for a wait someone had
    # stopped on purpose): the job is over and is forgotten; what waits is in the table, and the page shows that.
    job.update(state=CANCELLED, reason="cancelled", message=message or "Not restarted. The changes are still waiting.")
    jobs_of(app).pop(name, None)
    return True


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
              when_idle: bool, told: Any = None, ip: Any = None, still: Any = None) -> None:
    """The restart itself, in the background: wait for idle (only when asked to), `up` with what waits, then either
    "in force" or the agent put back as it was. ``told``: an awaitable called with nothing once it worked.
    ``still``: an awaitable that says whether anything still waits for the agent; asked before a restart that waited
    for idle begins (7 Dec: a deploy, a change of its settings or a Restart now may have taken it meanwhile, and the
    agent was restarted a second time for nothing)."""
    from gateway import permission_table as pt
    shown, n = waited["display_name"], len(waited["changes"])
    up = app.get("permissions_up") or A.run_up
    try:
        deadline = time.monotonic() + IDLE_WAIT_S
        sure = False                # what waits was looked at again in this turn of the loop
        while True:
            if when_idle and (job.get("state") != QUEUED or jobs_of(app).get(name) is not job):
                # Cancelled, or the agent's settings were applied or another restart of it asked for meanwhile.
                if job.get("state") == QUEUED:
                    job.update(state=CANCELLED, reason="cancelled", message="Not restarted: another restart took its place.")
                return
            if await _busy(app, runtime, name):
                if not when_idle:
                    job.update(state="failed", reason="agent_busy",
                               message=f"{shown} started a reply, so it was not restarted. The changes are still waiting.")
                    return
                waits = f"Waiting for {shown} to be idle…"
            elif not when_idle:
                break                                   # Restart now: the place is its own since the press
            elif await asyncio.to_thread(runtime.is_stopped, name):
                if job.get("state") == QUEUED:
                    job.update(state="failed", reason="stopped",
                               message=f"{shown} was stopped, so it was not restarted. The changes stay waiting until it is started.")
                return
            elif job.get("state") != QUEUED or jobs_of(app).get(name) is not job:
                continue                                # cancelled while that was looked at: said at the top
            elif _taken(app, job):
                waits = "Waiting for another agent to finish restarting…"
            elif still is not None and not sure:
                if not await _still(still):
                    job.update(state="done", reason="already", message=f"{shown} was restarted meanwhile, so "
                               + ("the change is" if n == 1 else "the changes are") + " in force already.")
                    return
                sure = True
                continue                                # idle, stopped and the place are looked at again after that wait
            else:
                break                                   # idle and the place is free: taken just below, with no await between
            if time.monotonic() > deadline:
                job.update(state="failed", reason="agent_busy",
                           message=f"{shown} was busy for {int(IDLE_WAIT_S // 60)} minutes, so it was not restarted. "
                                   "The changes are still waiting.")
                return
            job.update(message=waits)
            sure = False
            await asyncio.sleep(A.POLL_S)
        job.update(state="restarting", message=f"Restarting {shown} with the new permissions: about a minute without replies.")
        rc = await up(runtime, name, job, TAKE, reason="permissions")
        if rc == 0:
            if told is not None:                # before it reads "done": the page then finds its people told
                try:
                    await told()
                except Exception as e:
                    logger.warning("permissions: the people were not told of the restart: %s", type(e).__name__)
            job.update(state="done", message=f"{shown} is back. " + ("1 change is" if n == 1 else f"{n} changes are")
                                             + " now in force.")
        else:
            why = _why(job)
            job.update(message=f"{shown} did not come back with the changes. Setting it up again as it was…")
            back = await up(runtime, name, job, AS_BUILT, reason="permissions")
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


async def _still(still: Any) -> bool:
    """Whether anything still waits (``still``); when that cannot be found out, it is taken to."""
    try:
        return bool(await still())
    except Exception as e:
        logger.warning("permissions: what waits could not be looked at again: %s", type(e).__name__)
        return True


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
    # One at a time. The place is looked for and taken in one go, after everything that is waited for (7 Dec: the
    # look came first, so two presses at once both found it free and two `up`s ran together). A restart that waits
    # for idle takes it only when it restarts (run).
    def taken() -> Optional[web.Response]:
        other = _taken(request.app)
        if other and (not when_idle or other == name):
            return _err(409, "busy", "An agent is restarting already. Try again when it is back.", agent=other)
        return None
    if taken() is not None:
        return taken()
    if await asyncio.to_thread(runtime.is_stopped, name):
        return _err(409, "stopped", f"{shown} is stopped. Start it first; the changes stay waiting until then.")
    if not when_idle and await _busy(request.app, runtime, name):
        return _err(409, "agent_busy", f"{shown} is in the middle of a reply, so it was not restarted. "
                                       "It can be restarted as soon as it is idle.")
    if taken() is not None:                             # no await from here to the place being taken
        return taken()
    cancel(request.app, name, "Not restarted: another restart took its place.")      # one that only waited for idle
    job = {"state": QUEUED if when_idle else "restarting", "message": "Starting…", "started": time.time(),
           "finished": None, "lines": [], "by": user["username"], "permissions": True, "household": grid.get("household")}
    jobs[name] = job

    async def told() -> None:
        await tell_took(request.app, runtime, {name: user})

    async def still() -> bool:
        again = await asyncio.to_thread(P.view, runtime, listed, user, grid.get("household"))
        return waiting_for(again, name) is not None

    tasks = request.app.setdefault("agent_settings_tasks", set())
    task = asyncio.create_task(run(request.app, runtime, name, waited, job, user, when_idle, told, request.remote, still))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return web.json_response(view_of(job), status=202)


@rbac.require_admin("permissions_edit", body=ADMIN_ONLY)
async def handle_cancel(request: web.Request) -> web.Response:
    """POST /api/v2/permissions/restart/cancel: stop waiting for the agent to be idle. Nothing is restarted and what
    waits stays waiting. A restart that has begun cannot be cancelled (409)."""
    got = await _context(request)
    if isinstance(got, web.Response):
        return got
    user, runtime, listed, body = got
    name = str(body["agent"])
    try:
        grid = await asyncio.to_thread(P.view, runtime, listed, user, str(body.get("household") or "") or None)
    except PermissionError:
        return _err(403, "forbidden", NOT_YOURS)
    if not manages(grid, name):
        return _err(403, "forbidden", NOT_YOURS)
    job = jobs_of(request.app).get(name)
    if job and job.get("permissions") and job.get("state") in A.RUNNING:
        return _err(409, "restarting", "It is restarting now, which cannot be stopped halfway.")
    if not (job and job.get("permissions") and cancel(request.app, name, "Not restarted: you stopped the wait. "
                                                                         "The changes are still waiting.")):
        return _err(409, "nothing_waiting", "Nothing is waiting for that agent to be idle.")
    # No restart from this page any more ("idle"): the page goes back to what waits, with both ways to restart.
    return web.json_response({"state": "idle", "cancelled": True,
                              "message": "Stopped waiting. Nothing was restarted, and the changes are still waiting."})


async def tell_took(app: Any, runtime: Any, by: Optional[Mapping[str, Mapping[str, str]]] = None) -> int:
    """Tell the agents' people what a restart took (permission_table ``took``, noted by ``up``): once each. ``by``:
    ``{agent: who pressed Restart now}``; an agent with a restart from this page still under way is left for that
    restart to tell. Returns how many agents it told of. Never raises."""
    from gateway import agent_chat, permission_notices as pn, permission_table as pt
    by = dict(by or {})
    try:
        running = {n for n, j in jobs_of(app).items() if j.get("permissions") and j.get("state") in A.RUNNING
                   and n not in by}
        took = await asyncio.to_thread(pt.take_took, runtime.env, running)
        if not took:
            return 0
        from gateway import dashboard_api as d
        listed = await asyncio.to_thread(agent_chat.sync_definitions, runtime, d.auth_db)
        agents = await asyncio.to_thread(P.load_agents, runtime)
        many = len(await asyncio.to_thread(pt.households, runtime.env)) > 1
        told = 0
        for e in took:
            name = str(e["agent"])
            if name not in agents:
                continue
            grid = await asyncio.to_thread(P.gather, runtime, [name], agents, e["household"])
            grid.update(household=e["household"], households=[{}, {}] if many else [])
            names, _levels, shown = pn.labels_of(grid)
            waited = {"agent": name, "display_name": shown.get(name, name),
                      "changes": [{**c, "name": names.get(str(c.get("cell")), str(c.get("cell")))}
                                  for c in e["changes"] if isinstance(c, Mapping)]}
            members = pn.members_of(runtime.env, agents, e["household"])
            await pn.tell(app, pn.build_restart(grid, listed, members, by.get(name), waited), runtime.env)
            told += 1
        return told
    except Exception as err:
        logger.warning("permissions: the people were not told of a restart: %s", type(err).__name__)
        return 0


async def start(app: Any) -> None:
    """The dashboard's look, every minute, for what a restart from elsewhere took (a deploy, `logos-agent up`)."""
    async def loop() -> None:
        from gateway import agent_chat
        await asyncio.sleep(20)
        while True:
            try:
                runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
                if runtime is not None:
                    await tell_took(app, runtime)
            except asyncio.CancelledError:
                raise
            except Exception as err:
                logger.warning("permissions: looking for restarts failed: %s", type(err).__name__)
            await asyncio.sleep(TOOK_S)
    app["permission_took"] = asyncio.create_task(loop())

    async def stop(_app: Any) -> None:
        _app["permission_took"].cancel()
    app.on_cleanup.append(stop)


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
    queued = jobs_of(request.app).get(name) if (jobs_of(request.app).get(name) or {}).get("state") == QUEUED else None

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
        except P.HalfApplied as e:                  # the table was put back, a service was not: its own words
            return _err(502, "not_applied", f"{e}.")
        except RuntimeError as e:
            return _err(502, "not_applied", f"Nothing was changed: {e}.")
    if queued is not None and jobs_of(request.app).get(name) is queued and waiting_for(out, name) is None:
        # A restart that waited for idle has nothing left to restart for: it ends, and the page shows none.
        cancel(request.app, name, "Not restarted: what waited was discarded.")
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
    app.router.add_post("/api/v2/permissions/restart/cancel", require_csrf(handle_cancel))
    app.router.add_get("/api/v2/permissions/restart", handle_restart_get)
    app.router.add_post("/api/v2/permissions/discard", require_csrf(handle_discard))
    app.on_startup.append(start)
