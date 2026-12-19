"""A crashed agent is started again, once, without anyone pressing Start (19 Dec 2026).

The household agent's sandbox died and it stayed down for over an hour, until someone saw the notification. Every
:data:`EVERY_S` the dashboard looks at the sandboxes; an agent whose sandbox is in Error at two looks in a row is
recreated with the same ``scripts/logos-agent up`` as Start on its page. Notifications says it is being restarted;
"is not running" (and its phone alert) comes only when that did not work (gateway/dashboard_api.py
``_agent_down_items``).

Left alone:

* an agent stopped on purpose, one with no sandbox (taken down on purpose), and test agents;
* one Logos itself has just failed to bring back (a deploy, a settings change): the same thing again would fail again;
* while a deploy runs, while any agent is stopping, starting or restarting (one at a time, as everywhere), and for
  :data:`BOOT_S` after this machine started (logos-agents-revive.service does those);
* one already tried for this crash, or one that crashed again within ``agent_outages.RETRY_AFTER_S`` of the last try:
  something is wrong with it, and a person is told.

The tries are kept in ``agent-outages.json``, so a restart of the dashboard does not start the count again.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Set

from gateway import agent_outages as ao

logger = logging.getLogger(__name__)

EVERY_S = 30.0
BOOT_S = 15 * 60.0
REASON = "crash"


def uptime() -> Optional[float]:
    """Seconds since this machine started, or None where that cannot be read."""
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _env(runtime: Any) -> Mapping[str, str]:
    env = getattr(runtime, "env", None)
    return env if isinstance(env, Mapping) else os.environ


def crashed(runtime: Any, now: float) -> Set[str]:
    """The agents to start again now: sandbox in Error, and nothing says to leave them alone."""
    env = _env(runtime)
    phases = runtime.phases()
    if not phases:
        return set()                    # OpenShell did not answer
    out: Set[str] = set()
    for name in runtime.defined():
        phase = phases.get(name)
        if phase == "Ready":
            ao.came_back(env, name)
            continue
        if phase != "Error" or not ao.may_try(env, name, now) or runtime.is_stopped(name):
            continue
        agent = runtime.load(name)
        if agent.get("sandbox") is not False and agent.get("role") != "test":
            out.add(name)
    return out


def _taken(app: Any) -> bool:
    from gateway import agent_settings_api as A
    return any(j.get("state") in A.RUNNING for key in ("agent_settings_jobs", "agent_power_jobs")
               for j in (app.get(key) or {}).values())


def hold(app: Any, env: Mapping[str, str], now: float) -> bool:
    """Not now: the machine has just started, a deploy runs, or an agent is being restarted already."""
    up = uptime()
    return (up is not None and up < BOOT_S) or _taken(app) or ao.any_planned(env, now) or ao.deploying(env, now)


async def restart(app: Any, runtime: Any, name: str) -> bool:
    """One try, holding the place that stops, starts and restarts share. True when the agent is back."""
    from gateway import agent_settings_api as A
    import gateway.auth.db as auth_db
    job: Dict[str, Any] = {"state": "restarting", "message": "Starting it again after a crash…", "started": time.time(),
                           "finished": None, "lines": [], "by": "Logos", "action": "start"}
    app.setdefault("agent_power_jobs", {})[name] = job         # no await since the look at hold()
    env = _env(runtime)
    rc = 1
    try:
        await asyncio.to_thread(ao.tried, env, name)
        logger.warning("agent %s: its sandbox is in Error; starting it again", name)
        rc = await A.run_up(runtime, name, job, reason=REASON)
        if rc == 0:
            await asyncio.to_thread(ao.came_back, env, name)
            logger.warning("agent %s: running again", name)
        else:
            logger.error("agent %s: did not come back (%s)", name, (job["lines"] or ["no reason given"])[-1])
    finally:
        job.update(state="done" if rc == 0 else "failed", finished=time.time(),
                   message="It is running again." if rc == 0 else "It did not start.")
        for key in ("models_overview", "activity_cache"):
            app.pop(key, None)
        auth_db.write_audit_log(None, "agent_revive", target_type="agent", target_id=name,
                                metadata={"result": job["state"], "seconds": int(job["finished"] - job["started"])})
    return rc == 0


async def look(app: Any, runtime: Any, before: Set[str]) -> Set[str]:
    """One look. ``before``: the agents the last look found crashed. Restarts at most one that still is, and returns
    the ones found now, for the next look."""
    found = await asyncio.to_thread(crashed, runtime, time.time())
    again = sorted(found & before)
    if again and not hold(app, _env(runtime), time.time()):
        await restart(app, runtime, again[0])
        found.discard(again[0])
    return found


async def start(app: Any) -> None:
    from gateway import agent_chat

    async def loop() -> None:
        before: Set[str] = set()
        while True:
            await asyncio.sleep(EVERY_S)
            try:
                backend = app.get("sandbox_backend")
                runtime = agent_chat.runtime_of(backend) if backend else None
                before = await look(app, runtime, before) if runtime is not None else set()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("agents: looking for crashed ones failed: %s", type(exc).__name__, exc_info=True)
    app["agent_revive"] = asyncio.create_task(loop())

    async def stop(_app: Any) -> None:
        _app["agent_revive"].cancel()
    app.on_cleanup.append(stop)
