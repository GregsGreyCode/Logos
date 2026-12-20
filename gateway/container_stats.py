"""What each agent's sandbox and each Logos service uses of this machine: processor time and memory (20 Dec 2026).

Read from the kernel's own counters (cgroup v2 files, readable by anyone on the machine) rather than ``docker stats``,
which takes seconds and work for every container. Docker is asked only which containers run. On a machine without those
files (cgroup v1, Docker Desktop, rootless) there is nothing to read: the figures are left out, never guessed.

Shown on the agent's page (gateway/agent_figures.py) and in /metrics (gateway/metrics.py). Numbers only.

- Memory is what cannot be given back at once: the total less the files kept only as a cache, as ``docker stats`` counts.
- An agent's figures are its sandbox's; OpenShell's small supervisor beside it (about 40 MB) counts as a service.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT = Path("/sys/fs/cgroup")
PLACES = ("system.slice/docker-{id}.scope", "docker/{id}")      # systemd's cgroup driver, and Docker's own
SANDBOX = re.compile(r"^openshell-[a-z0-9]+--(?P<agent>.+)-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?P<sup>-supervisor)?$")


def who(container: str) -> Optional[Tuple[str, str]]:
    """("agent", name) for a sandbox, ("service", name) for one of Logos's own, None for anything else here."""
    m = SANDBOX.match(container)
    if m:
        return ("service", f"supervisor-{m['agent']}") if m["sup"] else ("agent", m["agent"])
    return ("service", container[len("logos-"):]) if container.startswith("logos-") else None


def _fields(text: str) -> Dict[str, int]:
    return {p[0]: int(p[1]) for p in (ln.split() for ln in text.splitlines()) if len(p) == 2 and p[1].isdigit()}


def read_one(cid: str, root: Path = ROOT) -> Optional[Dict[str, Any]]:
    """{memory, limit (None: no limit), cpu_seconds, cpus (None: no limit)} of one container; None when not readable."""
    for place in PLACES:
        d = root / place.format(id=cid)
        try:
            used = int((d / "memory.current").read_text())
            cache = _fields((d / "memory.stat").read_text()).get("inactive_file", 0)
            limit = (d / "memory.max").read_text().strip()
            cpu = _fields((d / "cpu.stat").read_text())["usage_usec"] / 1e6
        except (OSError, ValueError, KeyError):
            continue
        try:
            quota, period = (d / "cpu.max").read_text().split()
            cpus = None if quota == "max" else int(quota) / int(period)
        except (OSError, ValueError, ZeroDivisionError):
            cpus = None
        return {"memory": max(0, used - cache), "limit": None if limit == "max" else int(limit),
                "cpu_seconds": cpu, "cpus": cpus}
    return None


def containers(runtime: Any) -> List[Tuple[str, str, str]]:
    """[(kind, name, container id)] of the agents and services running now. Blocking."""
    out = runtime.run(["docker", "ps", "--no-trunc", "--format", "{{.ID}} {{.Names}}"], check=False) or ""
    found = []
    for line in out.splitlines():
        cid, _, name = line.strip().partition(" ")
        w = who(name)
        if w and re.fullmatch(r"[0-9a-f]{64}", cid):
            found.append((*w, cid))
    return sorted(found)


def read(runtime: Any, root: Path = ROOT) -> List[Dict[str, Any]]:
    """Everything running: [{kind, name, memory, limit, cpu_seconds, cpus}]. Blocking."""
    try:
        rows = [(k, n, read_one(cid, root)) for k, n, cid in containers(runtime)]
    except Exception:
        return []
    return [{"kind": k, "name": n, **r} for k, n, r in rows if r]


def agent_now(runtime: Any, agent: str, root: Path = ROOT, sleep: Callable[[float], None] = time.sleep,
              clock: Callable[[], float] = time.monotonic, over: float = 1.0) -> Optional[Dict[str, Any]]:
    """One agent's use now: {memory, limit, cpu (1.0: one whole core, over about a second), cpus}. Blocking."""
    try:
        cid = next((c for k, n, c in containers(runtime) if k == "agent" and n == agent), None)
    except Exception:
        return None
    first, at = (read_one(cid, root) if cid else None), clock()
    if first is None:
        return None
    sleep(over)
    last, took = read_one(cid, root), clock() - at
    if last is None or took <= 0:                       # it went away meanwhile
        return None
    return {"memory": last["memory"], "limit": last["limit"], "cpus": last["cpus"],
            "cpu": max(0.0, round((last["cpu_seconds"] - first["cpu_seconds"]) / took, 4))}
