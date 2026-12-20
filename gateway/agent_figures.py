"""One agent at a glance (7 Dec: "does the activity page show how big the agent is, how many files in its vault, how
many active routines?"): the disk it uses, its vault and brain, and its routines on and off. Counts and sizes only,
never a name or a word. Since 20 Dec also what its sandbox uses of this machine now (gateway/container_stats.py) and how
often it was restarted. Shown at the top of its Activity page (GET /api/v2/agents/{name}/figures) and in /metrics
(``logos_routines``). The disk, vault and brain numbers are the ones /metrics already reads (gateway/vault_stats.py,
gateway/agent_stats.py), kept five minutes, so opening the page costs nothing more than a scrape.
"""
from __future__ import annotations

import asyncio
import os
from typing import Any, Dict, Mapping, Optional

# The kinds of routine, as the Routines page has them: Logos's own with a time people set (briefing, digest, what
# changed), the ones someone asked the agent for, and the spoken ones ("When you say").
KINDS = ("built_in", "timed", "spoken")


def routines(app: Any, runtime: Any, agent: str) -> Dict[str, Dict[str, int]]:
    """``{kind: {on, off}}`` for the kinds that could be read; a kind that could not is left out. Blocking."""
    from gateway import agent_runtime as ar, agent_stats, dashboard_api, routines_api
    out: Dict[str, Dict[str, int]] = {}
    try:
        view = dashboard_api.routines_view(runtime, agent)
        out["built_in"] = {"on": sum(1 for r in view.values() if r.get("enabled", True)),
                           "off": sum(1 for r in view.values() if not r.get("enabled", True))}
    except Exception:
        pass
    jobs = agent_stats.schedule(runtime, agent)
    if jobs is not None:
        asked = [j for j in jobs if j["name"] not in ar.MANAGED_JOBS and j["state"] != "completed"]
        out["timed"] = {"on": sum(1 for j in asked if j["on"]), "off": sum(1 for j in asked if not j["on"])}
    try:
        rows = routines_api.store(app, agent).all()
        out["spoken"] = {"on": sum(1 for r in rows if r.get("enabled", True)), "off": sum(1 for r in rows if not r.get("enabled", True))}
    except Exception:
        pass
    return out


def fixed_prompt(app: Any, runtime: Any, agent: str) -> Optional[Dict[str, Any]]:
    """{fixed, estimated, window_min}: tokens sent with every request before any conversation (what the model guard
    measured, else an estimate from the agent's files), and the window that needs. None when not known. Blocking."""
    from gateway import model_fit, model_stats
    stats = app.get("model_stats") if app is not None else None
    if stats is None:
        return None
    try:
        definition = runtime.load(agent)
        shown = str(definition.get("display_name") or agent)
        f = stats.floor_of(agent) or stats.floor_of(shown)
        if f is None:
            from gateway import agent_settings
            persona = agent_settings.own_soul(runtime.repo, runtime.env, definition)
            total = runtime.soul_text(definition)
            import yaml
            servers = list((yaml.safe_load(runtime.config_text(agent, definition)) or {}).get("mcp_servers") or {})
            e = model_stats.estimate(len(persona), max(0, len(total) - len(persona)), servers, stats.learned())
            f = {**e, "need_fixed": e["fixed"], "estimated": True}
        n = model_fit.window_need(f["need_fixed"])
        return {"fixed": f["fixed"], "estimated": bool(f["estimated"]), "window_min": n["window_min"]} if n else None
    except Exception:
        return None


def restarts(runtime: Any, agent: str) -> Dict[str, int]:
    """``{all, crashes}``: the times it was down and came back in the outage history (30 days: gateway/agent_outages.py),
    and how many of those nobody had planned. Blocking."""
    from gateway import agent_outages as ao
    env = getattr(runtime, "env", None)
    mine = [h for h in ao.history(env if isinstance(env, Mapping) else os.environ) if h["agent"] == agent]
    return {"all": len(mine), "crashes": sum(1 for h in mine if h.get("reason") in (ao.CRASH, ao.UNEXPECTED))}


def figures(app: Any, runtime: Any, agent: str) -> Dict[str, Any]:
    """Everything the Activity page shows of one agent; what could not be read is left out, never guessed. Blocking."""
    from gateway import agent_stats, container_stats, vault_stats
    out: Dict[str, Any] = {}
    vault: Optional[Dict[str, int]] = vault_stats.read(runtime, agent)
    if vault:
        if "home_kb" in vault:
            out["home_bytes"] = vault["home_kb"] * 1024
        out["vault_files"], out["vault_bytes"] = vault.get("files", 0), vault.get("bytes", 0)
    brain = agent_stats.brain(runtime, agent)
    if brain:
        out["brain_pages"], out["brain_bytes"] = brain.get("pages", 0), brain.get("kb", 0) * 1024
    out["routines"] = routines(app, runtime, agent)
    out["restarts"] = restarts(runtime, agent)
    now = container_stats.agent_now(runtime, agent)
    if now:
        out["now"] = now
    prompt = fixed_prompt(app, runtime, agent)
    if prompt:
        out["prompt"] = prompt
    return out


async def handle_figures(request: Any) -> Any:
    """GET /api/v2/agents/{name}/figures — for whoever may open the agent's Activity page (its people; whoever manages
    Logos, or a household admin for their household's agents)."""
    from aiohttp import web
    from gateway import dashboard_api
    name = request.match_info["name"]
    _user, runtime, viewable, _admin_of = await dashboard_api._timeline_scope(request)
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    if name not in viewable:
        return web.json_response({"error": "not_found"}, status=404)
    return web.json_response(await asyncio.to_thread(figures, request.app, runtime, name))
