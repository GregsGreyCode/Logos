"""Run the noticeboard container and keep its list of agents current (S5.3).

The server itself is :mod:`gateway.noticeboard` (one stdlib-only file). It runs
in the agent image, which already has Python, with that file mounted read-only,
so there is no extra image to build or pull. It listens on the Docker bridge
address: sandboxes can reach it, the LAN cannot.

Every agent whose definition has ``noticeboard: true`` gets a token on its
first ``up`` (kept in its home volume) and appears in the noticeboard's config.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

CONTAINER = "logos-noticeboard"
VOLUME = "logos-noticeboard"
PORT = 8090                             # MCP: the two tools
POLL_PORT = 8092                        # plain GET /pending and /urgent for the sandbox scripts
HELPER = "alpine:3"
RUN_AS = "10000:10000"                  # `hermes` in the logos-agent image
TOKEN_ENV = "LOGOS_NOTICEBOARD_TOKEN"   # the agent's own token, kept in its home volume .env
SERVER_FILE = Path(__file__).with_name("noticeboard.py")
# How often each agent looks (the sandbox cron jobs, gateway/agent_runtime.py ensure_jobs). The noticeboard is told
# the same numbers, so it can say when a message will be read (a household request, 30 Nov: "when will my message be read?").
CHECK_SCHEDULE = "*/10 * * * *"         # the check: the model runs only when something new waits
URGENT_SCHEDULE = "* * * * *"           # urgent messages are shown to the person, no model


def uses_noticeboard(agent: Mapping[str, Any]) -> bool:
    return bool(agent.get("noticeboard"))


def every_minutes(cron: str) -> Optional[int]:
    """How many minutes apart a simple cron schedule runs ("*/10 * * * *" -> 10, "* * * * *" -> 1,
    "0 * * * *" -> 60), or None for anything less regular."""
    parts = str(cron or "").split()
    if len(parts) != 5 or parts[2:] != ["*", "*", "*"] or parts[1] != "*":
        return None
    minute = parts[0]
    if minute == "*":
        return 1
    if minute.startswith("*/") and minute[2:].isdigit() and int(minute[2:]) > 0:
        return int(minute[2:])
    if minute.isdigit():
        return 60
    return None


def agent_households(agents: Mapping[str, Mapping[str, Any]], homes: Optional[Mapping[str, str]]) -> Optional[Dict[str, str]]:
    """F50: each agent's household ("" for none): a household agent's own, a person's agent its person's. None when
    there are no households to keep apart (no households file): then every agent may write to every other, as before."""
    if homes is None:
        return None
    out = {}
    for name, agent in agents.items():
        if agent.get("role") == "household":
            out[name] = str(agent.get("household_id") or "household")
            continue
        owners = [str(o).lower() for o in agent.get("owners") or []] if isinstance(agent.get("owners"), list) else []
        found = {homes.get(o, "") for o in owners}
        out[name] = found.pop() if len(found) == 1 else ""
    return out


def table_board_off(env: Optional[Mapping[str, str]]) -> Dict[str, list]:
    """The kinds of message each agent may no longer send (Settings › Permissions, Agent-to-agent; {} with none, or when
    the tables cannot be read). This file is also loaded by path, so gateway/permission_table.py is found beside it
    when ``gateway`` is not importable."""
    if env is None:
        return {}
    try:
        try:
            from gateway import permission_table as pt
        except ImportError:
            import importlib.util
            import sys
            pt = sys.modules.get("logos_permission_table")
            if pt is None:
                spec = importlib.util.spec_from_file_location("logos_permission_table",
                                                              Path(__file__).with_name("permission_table.py"))
                pt = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = pt
                spec.loader.exec_module(pt)
        return pt.board_off(env)
    except Exception:
        return {}


def build_config(agents: Mapping[str, Mapping[str, Any]], tokens: Mapping[str, str],
                 households: Optional[Mapping[str, str]] = None,
                 no_send: Optional[Mapping[str, Any]] = None) -> dict:
    """``no_send``: ``{agent: [kinds]}`` the household admin turned off (the permissions table): that agent's entry gets
    ``no_send`` and the noticeboard refuses those kinds from it. With none, the config is exactly what it was."""
    return {"agents": {
        name: {"token": tokens[name],
               **({"no_send": sorted(no_send[name])} if no_send and no_send.get(name) else {}),
               **({"household": households.get(name, "")} if households is not None else {}),
               "display_name": str(agent.get("display_name") or name),
               "role": str(agent.get("role") or "person"),
               # An agent with no sandbox (the evals' stand-in) never checks on its own.
               "checks": agent.get("sandbox") is not False,
               "check_minutes": every_minutes(CHECK_SCHEDULE),
               "urgent_minutes": every_minutes(URGENT_SCHEDULE)}
        for name, agent in sorted(agents.items())}}


class NoticeboardHost:
    """``runtime`` is an :class:`~gateway.agent_runtime.AgentRuntime`."""

    def __init__(self, runtime: Any):
        self.rt = runtime

    def bind_address(self) -> str:
        out = self.rt.run(["docker", "network", "inspect", "bridge", "-f",
                           "{{(index .IPAM.Config 0).Gateway}}"], check=False).strip()
        return out or "172.17.0.1"

    def url(self) -> str:
        return f"http://{self.bind_address()}:{PORT}/mcp"

    def poll_url(self) -> str:
        return f"http://{self.bind_address()}:{POLL_PORT}"

    def agents(self) -> Dict[str, dict]:
        found = {}
        for name in self.rt.defined():
            agent = self.rt.load(name)
            if uses_noticeboard(agent):
                found[name] = agent
        return found

    def token_for(self, name: str) -> str:
        if hasattr(self.rt, "secret"):           # E7: the host store first (gateway/agent_secrets.py)
            return self.rt.secret(name, TOKEN_ENV)
        for line in self.rt.get(f"logos-home-{name}", ".env").splitlines():
            if line.startswith(TOKEN_ENV + "="):
                return line.split("=", 1)[1].strip()
        return ""

    def running(self) -> bool:
        out = self.rt.run(["docker", "ps", "--filter", f"name=^{CONTAINER}$", "--format", "{{.Names}}"],
                          check=False)
        return CONTAINER in out.split()

    def _label(self) -> str:
        return self.rt.run(["docker", "inspect", CONTAINER, "-f",
                            '{{index .Config.Labels "logos.noticeboard.stamp"}}'], check=False).strip()

    def households(self, agents: Mapping[str, Mapping[str, Any]]) -> Optional[Dict[str, str]]:
        """Which household each agent is in (F50); None without a households file (nothing kept apart)."""
        import importlib.util, sys
        mod = sys.modules.get("logos_households")
        if mod is None:
            spec = importlib.util.spec_from_file_location("logos_households", Path(__file__).with_name("households.py"))
            mod = importlib.util.module_from_spec(spec)
            sys.modules["logos_households"] = mod
            spec.loader.exec_module(mod)
        env = getattr(self.rt, "env", None)
        if env is None or mod.read(env) is None:
            return None
        every = {n: self.rt.load(n) for n in self.rt.defined()}
        return agent_households(agents, mod.homes(env, every))

    def up(self) -> bool:
        """Write the config and (re)start the container if the agents or the server code changed.
        Returns True when it was started or restarted."""
        agents = self.agents()
        tokens = {n: self.token_for(n) for n in agents}
        # An agent that has never been started has no token yet; it joins on its first `up`.
        agents = {n: a for n, a in agents.items() if tokens[n]}
        if not agents:
            raise ValueError("no agent on the noticeboard has a token yet (run scripts/logos-agent up <name> once)")
        config = json.dumps(build_config(agents, tokens, self.households(agents),
                                         table_board_off(getattr(self.rt, "env", None))), indent=1, sort_keys=True)
        image = next(iter(agents.values()))["image"]
        stamp = hashlib.sha256((config + SERVER_FILE.read_text() + image).encode()).hexdigest()[:16]
        if self.running() and self._label() == stamp:
            self.write_status()
            return False
        if self.rt.runner.run(["docker", "volume", "inspect", VOLUME]).returncode != 0:
            self.rt.run(["docker", "volume", "create", VOLUME])
        self.rt.run(["docker", "run", "--rm", "-i", "-v", f"{VOLUME}:/v", HELPER, "sh", "-c",
                     f"cat > /v/config.json && chown -R {RUN_AS} /v && chmod 0600 /v/config.json"], input=config)
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
        self.rt.run(["docker", "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped",
                     "--label", f"logos.noticeboard.stamp={stamp}", "--user", RUN_AS,
                     "-p", f"{self.bind_address()}:{PORT}:{PORT}",
                     "-p", f"{self.bind_address()}:{POLL_PORT}:{POLL_PORT}",
                     "-v", f"{VOLUME}:/data", "-v", f"{SERVER_FILE}:/app/noticeboard.py:ro",
                     "-e", "NOTICEBOARD_CONFIG=/data/config.json", "-e", "NOTICEBOARD_DB=/data/noticeboard.db",
                     "-e", f"NOTICEBOARD_PORT={PORT}", "-e", f"NOTICEBOARD_POLL_PORT={POLL_PORT}", "--entrypoint", "python3", image, "/app/noticeboard.py"])
        self.wait()
        self.write_status()
        return True

    def write_status(self) -> bool:
        """Tell the running noticeboard which agents are stopped on purpose (F12), so a message sent to
        one says so instead of promising a time. A file apart from the config, so a stop or a start
        needs no restart. True when written."""
        if not self.running():
            return False
        is_stopped = getattr(self.rt, "is_stopped", None)
        names = sorted(n for n in self.agents() if callable(is_stopped) and is_stopped(n))
        self.rt.run(["docker", "run", "--rm", "-i", "-v", f"{VOLUME}:/v", HELPER, "sh", "-c",
                     f"cat > /v/status.json && chown {RUN_AS} /v/status.json"],
                    input=json.dumps({"stopped": names}))
        return True

    def wait(self, tries: int = 30) -> None:
        url = f"http://{self.bind_address()}:{PORT}/health"
        for _ in range(tries):
            try:
                self.rt.runner.http(url, timeout=3)
                return
            except Exception:
                self.rt.runner.sleep(1)
        raise TimeoutError("the noticeboard did not start; see: docker logs " + CONTAINER)

    def down(self) -> None:
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)

    def status(self) -> str:
        if not self.running():
            return "noticeboard: not running"
        names = [n for n in sorted(self.agents()) if self.token_for(n)]
        return f"noticeboard: running at {self.url()}\n  agents: " + ", ".join(names)
