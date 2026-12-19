"""Every agent's model, changed in one go (Models › Manage › Model PC, "Model in use").

``GET  /api/v2/models/agents-model``  what the agents use now, the models on offer, and a switch in progress
``POST /api/v2/models/agents-model``  ``{"model": id}``: every agent that answers on the local model server is set to
                                      that model, then restarted when it is idle, one at a time

For whoever manages Logos. It is the same change as an agent's own Model setting (gateway/agent_settings_api.py
``change``), made for each of them, so an agent can still be given another model afterwards on its own page. A model
fixed for all agents in ``agents/all.local.yaml`` (``scripts/logos-models local use``, an approved testing-ground
switch) is taken out first: it would win over what is picked here. An agent whose own ``agents/<name>.local.yaml``
fixes its model is left as it is, and said.
"""
from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from gateway.auth import rbac

logger = logging.getLogger(__name__)

RUNNING = ("saving", "restarting")


def _runtime(app: Any):
    from gateway import agent_chat
    return agent_chat.runtime_of(app.get("sandbox_backend"))


def agents_of(runtime: Any) -> Dict[str, Dict[str, Any]]:
    """The agents a switch is for: the household's own, answering on the local model server. name -> what is shown
    and checked ({display_name, model, fixed}). ``fixed``: why its model cannot be changed here, or "". Blocking."""
    from gateway import agent_runtime as ar
    out: Dict[str, Dict[str, Any]] = {}
    for name in sorted(runtime.defined()):
        try:
            agent, plain = runtime.load(name), runtime.load(name, settings=False)
        except Exception:
            continue
        if agent.get("role") == "test" or agent.get("sandbox", True) is False:
            continue
        if (plain.get("model") or {}).get("provider") != "lmstudio":
            continue
        fixed = ""
        own = runtime.definition_path(name).with_suffix(".local.yaml")
        try:
            import yaml
            data = (yaml.safe_load(own.read_text()) or {}) if own.exists() else {}
        except Exception:
            data = {}
        if isinstance(data, dict) and isinstance(data.get("model"), dict) and "default" in data["model"]:
            fixed = f"Set on this machine in agents/{own.name}, which comes first."
        out[name] = {"display_name": str(agent.get("display_name") or name),
                     "model": str((agent.get("model") or {}).get("default") or ""), "fixed": fixed,
                     "all_local": (runtime.definition_path(name).with_name(ar.ALL_LOCAL)).exists()}
    return out


def choices_of(runtime: Any, agents: Mapping[str, Mapping[str, Any]]) -> Optional[List[dict]]:
    """The models the server has, as an agent's own Model setting lists them; None when it does not answer. Blocking."""
    from gateway import agent_settings as S, agent_settings_api as A
    for name in agents:
        models = A.listing(runtime, runtime.load(name))
        return S.model_choices(models) if models is not None else None
    return None


def job_view(job: Optional[Mapping[str, Any]]) -> Optional[dict]:
    if not job:
        return None
    return {k: job.get(k) for k in ("state", "to", "by", "started", "finished")} | {"agents": dict(job.get("agents") or {})}


def view(runtime: Any, job: Optional[Mapping[str, Any]]) -> dict:
    """What the panel shows. Blocking."""
    from collections import Counter
    agents = agents_of(runtime)
    choices = choices_of(runtime, agents) if agents else None
    used = Counter(a["model"] for a in agents.values() if a["model"])
    return {"current": used.most_common(1)[0][0] if used else "", "mixed": len(used) > 1,
            "server_up": choices is not None,
            "choices": [{"id": c["id"], "loaded": c["loaded"], "vision": c["vision"]} for c in choices or []],
            "agents": [{"name": n, "display_name": a["display_name"], "model": a["model"], "fixed": a["fixed"]}
                       for n, a in agents.items()],
            "job": job_view(job)}


def set_all(runtime: Any, model_id: str, by: str) -> Dict[str, str]:
    """Keep ``model_id`` as every agent's model: name -> "" (kept, to restart), "same" (it had it already) or why
    not. Raises ``agent_settings.Invalid`` when the model cannot be used at all. Blocking."""
    from gateway import agent_settings as S, agent_settings_api as A, local_models
    agents = agents_of(runtime)
    if not agents:
        raise S.Invalid("No agent answers on the model server.")
    choices = choices_of(runtime, agents)
    if choices is None:
        raise S.Invalid("The model server is not answering, so the models cannot be checked. Try again when it is on.")
    if model_id not in {c["id"] for c in choices}:
        raise S.Invalid("That model is not on the model server. Pick one from the list.")
    # One model fixed for all of them (the command line, an approved test switch) would win over this: taken out.
    local_models.write_override(Path(runtime.repo) / "agents", "default")
    listing = A.listing(runtime, runtime.load(next(iter(agents))))
    out: Dict[str, str] = {}
    for name, a in agents.items():
        if a["fixed"]:
            out[name] = a["fixed"]
            continue
        before = str((runtime.load(name).get("model") or {}).get("default") or "")
        body = {"model": {"default": model_id, "context_length": S.AUTO}, "confirm": True}
        try:
            try:
                done = A.change(runtime, name, body, by, listing, admin=True, manager=True)
            except S.Invalid:                       # a definition that fixes its own window: the size it has is kept
                body["model"].pop("context_length")
                done = A.change(runtime, name, body, by, listing, admin=True, manager=True)
        except S.Invalid as e:
            out[name] = str(e)
            continue
        out[name] = "" if done.get("changed") or before != model_id else "same"
    return out


async def _restart(app: Any, runtime: Any, job: dict, names: List[str], user: Mapping[str, str], ip: Any) -> None:
    """Each agent whose model changed, restarted when it is idle, one at a time: the restart of its own settings page
    (so that page shows it too). A stopped agent stays stopped and has the model when it is started."""
    from gateway import agent_settings_api as A
    jobs = app.setdefault("agent_settings_jobs", {})
    try:
        for name in names:
            if await asyncio.to_thread(runtime.is_stopped, name):
                job["agents"][name] = "stopped: switched when started"
                continue
            while any(j.get("state") in A.RUNNING for d in (jobs, app.get("agent_power_jobs") or {}) for j in d.values()):
                job["agents"][name] = "waiting for another restart"
                await asyncio.sleep(A.POLL_S)
            one = {"state": "waiting", "message": "Starting…", "started": time.time(), "finished": None, "lines": [],
                   "by": user.get("username")}
            jobs[name] = one
            job["agents"][name] = "restarting"
            await A._apply(app, runtime, name, one, user, ip)
            job["agents"][name] = "switched" if one.get("state") == "done" else str(one.get("message") or "did not restart")
    except Exception as e:
        logger.exception("agents' model: the restarts stopped")
        job["error"] = type(e).__name__
    finally:
        job.update(state="done", finished=time.time())
        for key in ("models_overview", "activity_cache", "agent_settings_models"):
            app.pop(key, None)


@rbac.require_admin("models")
async def handle_get(request: Any) -> Any:
    from aiohttp import web
    runtime = _runtime(request.app)
    if runtime is None:
        return web.json_response({"current": "", "mixed": False, "server_up": False, "choices": [], "agents": [], "job": None})
    return web.json_response(await asyncio.to_thread(view, runtime, request.app.get("agents_model_job")))


@rbac.require_admin("models")
async def handle_post(request: Any) -> Any:
    from aiohttp import web
    from gateway import agent_settings as S, dashboard_api
    from gateway.auth import db as auth_db
    runtime = _runtime(request.app)
    if runtime is None:
        return web.json_response({"error": "There are no agents here."}, status=409)
    if (request.app.get("agents_model_job") or {}).get("state") in RUNNING:
        return web.json_response({"error": "The agents are being switched already."}, status=409)
    try:
        body = await request.json()
    except Exception:
        body = None
    model_id = str((body or {}).get("model") or "") if isinstance(body, dict) else ""
    if not model_id:
        return web.json_response({"error": "Pick a model."}, status=400)
    user = dashboard_api._user(request)
    job: Dict[str, Any] = {"state": "saving", "to": model_id, "by": user.get("username"), "started": time.time(),
                           "finished": None, "agents": {}}
    request.app["agents_model_job"] = job
    try:
        kept = await asyncio.to_thread(set_all, runtime, model_id, str(user.get("username") or ""))
    except S.Invalid as e:
        request.app["agents_model_job"] = None
        return web.json_response({"error": str(e)}, status=400)
    except Exception:
        request.app["agents_model_job"] = None
        raise
    todo = [n for n, why in kept.items() if why == ""]
    job["agents"] = {n: ("waiting until idle" if why == "" else "already on it" if why == "same" else why) for n, why in kept.items()}
    auth_db.write_audit_log(user["id"], "agents_model", target_type="model", target_id=model_id,
                            metadata={"agents": todo}, ip_address=request.remote)
    logger.info("agents' model: %s set %s for %s", user.get("username"), model_id, ", ".join(todo) or "nobody")
    try:                                  # the testing ground no longer tests it as a candidate: it is the one in use
        from gateway import testing_ground
        await asyncio.to_thread(testing_ground.made_current, testing_ground._store(request.app), model_id,
                                str(user.get("username") or ""))
    except Exception as e:
        logger.warning("agents' model: the testing ground was not told: %s", type(e).__name__)
    job["state"] = "restarting"
    task = asyncio.ensure_future(_restart(request.app, runtime, job, todo, user, request.remote))
    request.app.setdefault("agents_model_tasks", set()).add(task)
    task.add_done_callback(request.app["agents_model_tasks"].discard)
    return web.json_response(await asyncio.to_thread(view, runtime, job), status=202)


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/models/agents-model", handle_get)
    app.router.add_post("/api/v2/models/agents-model", require_csrf(handle_post))
