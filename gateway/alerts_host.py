"""The homelab alerts service's container: the household agent's copy of the homelab's alerts.

``logos-alerts`` (:mod:`gateway.alerts_service`) keeps what Mimir's Alertmanager and homelab jobs
such as the weekly patcher send (they also still go to the admin's phone through Pushover), and lets
the household agent read it over MCP on the Docker bridge, with its own token, like the house
service. See docs/alerts.md.

Only the household agent can have it, and only when its definition says so::

    homelab_alerts:
      enabled: true

The homelab posts to the ingest port (``INGEST_PORT``, published on every address of this machine
unless ``LOGOS_ALERTS_INGEST_BIND`` says otherwise) with the ingest token in
``~/.config/logos/homelab-alerts-ingest-token`` (0600; made here on the first ``up``). That token
is never given to an agent; the agent's token only reads.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

CONTAINER = "logos-alerts"
VOLUME = "logos-alerts"
IMAGE = "python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"  # 3.12-alpine
SERVICE_FILE = Path(__file__).with_name("alerts_service.py")
PORT = 8102                         # MCP for the agent, on the Docker bridge
INGEST_PORT = 8103                  # Alertmanager and the patcher, from the LAN
TOKEN_ENV = "LOGOS_HOMELAB_ALERTS_TOKEN"
INGEST_TOKEN_FILE = "homelab-alerts-ingest-token"     # in ~/.config/logos
INGEST_BIND_ENV = "LOGOS_ALERTS_INGEST_BIND"
TOOLS = ("recent_alerts", "alert_history")


class AlertsError(Exception):
    pass


def uses_alerts(agent: Mapping[str, Any]) -> bool:
    """The household agent, when its definition asks for it. Never a person's own agent."""
    return agent.get("role") == "household" and bool((agent.get("homelab_alerts") or {}).get("enabled"))


def config_dir(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or os.path.expanduser("~")) / ".config")
    return Path(base) / "logos"


def ingest_token(env: Mapping[str, str]) -> str:
    """The token the homelab posts with: read, or made (0600) the first time."""
    path = config_dir(env) / INGEST_TOKEN_FILE
    if path.exists():
        if path.stat().st_mode & 0o077:
            raise AlertsError(f"{path} must be readable only by you (chmod 600)")
        token = path.read_text().strip()
        if token:
            return token
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token + "\n")
    print(f"alerts: made the ingest token in {path} (give it to Alertmanager and the patcher)")
    return token


def service_config(agents: Mapping[str, Mapping[str, Any]], tokens: Mapping[str, str], ingest: str) -> dict:
    return {"ingest_token": ingest, "agents": {n: {"token": tokens[n]} for n in sorted(agents)}}


def table_alerts_off(env: Optional[Mapping[str, str]]) -> list:
    """The agents whose "Homelab alerts" the household admin turned off (Settings › Permissions; [] with none, or when
    the tables cannot be read). This file is also loaded by path, so gateway/permission_table.py is found beside it
    when ``gateway`` is not importable."""
    if env is None:
        return []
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
        return pt.alerts_off(env)
    except Exception:
        return []


class AlertsHost:
    """``runtime`` is an :class:`~gateway.agent_runtime.AgentRuntime`."""

    def __init__(self, runtime: Any):
        self.rt = runtime

    def bind_address(self) -> str:
        out = self.rt.run(["docker", "network", "inspect", "bridge", "-f",
                           "{{(index .IPAM.Config 0).Gateway}}"], check=False).strip()
        return out or "172.17.0.1"

    def ingest_bind(self) -> str:
        return (self.rt.env.get(INGEST_BIND_ENV) or "0.0.0.0").strip()

    def url(self) -> str:
        return f"http://{self.bind_address()}:{PORT}/mcp"

    def agents(self) -> Dict[str, dict]:
        return {n: a for n in self.rt.defined() for a in [self.rt.load(n)] if uses_alerts(a)}

    def token_for(self, name: str) -> str:
        if hasattr(self.rt, "secret"):           # E7: the host store first (gateway/agent_secrets.py)
            return self.rt.secret(name, TOKEN_ENV)
        for line in self.rt.get(f"logos-home-{name}", ".env").splitlines():
            if line.startswith(TOKEN_ENV + "="):
                return line.split("=", 1)[1].strip()
        return ""

    def _label(self) -> str:
        return self.rt.run(["docker", "inspect", CONTAINER, "-f", '{{index .Config.Labels "logos.alerts.stamp"}}'],
                           check=False).strip()

    def running(self) -> bool:
        return CONTAINER in self.rt.run(["docker", "ps", "--filter", f"name=^{CONTAINER}$", "--format", "{{.Names}}"],
                                        check=False).split()

    def up(self) -> bool:
        """Start or update the service. True when it was (re)started."""
        agents = self.agents()
        tokens = {n: self.token_for(n) for n in agents}
        agents = {n: a for n, a in agents.items() if tokens[n]}       # joins on its first `up`
        if not agents:
            return False
        config = json.dumps(service_config(agents, tokens, ingest_token(self.rt.env)), indent=1, sort_keys=True)
        bind = self.ingest_bind()
        stamp = hashlib.sha256((config + SERVICE_FILE.read_text() + IMAGE + bind).encode()).hexdigest()[:16]
        if self.running() and self._label() == stamp:
            self.write_permissions()
            return False
        if self.rt.runner.run(["docker", "volume", "inspect", VOLUME]).returncode != 0:
            self.rt.run(["docker", "volume", "create", VOLUME])
        # The volume holds the config (0600) and the alerts database; the service's user owns it.
        self.rt.run(["docker", "run", "--rm", "-i", "--network", "none", "-v", f"{VOLUME}:/v", "alpine:3", "sh", "-c",
                     "cat > /v/config.json && chown -R 1000:1000 /v && chmod 0700 /v && chmod 0600 /v/config.json"],
                    input=config)
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
        self.rt.run(["docker", "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped",
                     "--label", f"logos.alerts.stamp={stamp}", "--user", "1000:1000",
                     "--memory", "64m", "--read-only", "--cap-drop", "ALL",
                     "--dns", "127.0.0.1",          # it calls nothing; with no resolver nothing can be looked up
                     "-p", f"{self.bind_address()}:{PORT}:{PORT}",
                     "-p", f"{bind}:{INGEST_PORT}:{INGEST_PORT}",
                     "-v", f"{VOLUME}:/data", "-v", f"{SERVICE_FILE}:/app/alerts_service.py:ro",
                     "-e", "ALERTS_CONFIG=/data/config.json", "-e", "ALERTS_DB=/data/alerts.db",
                     "-e", f"ALERTS_PORT={PORT}", "-e", f"ALERTS_INGEST_PORT={INGEST_PORT}",
                     "--entrypoint", "python3", IMAGE, "/app/alerts_service.py"])
        for _ in range(30):
            try:
                self.rt.runner.http(f"http://{self.bind_address()}:{PORT}/health", timeout=3)
                self.write_permissions()
                return True
            except Exception:
                self.rt.runner.sleep(1)
        raise TimeoutError("the alerts service did not start; see: docker logs " + CONTAINER)

    def write_permissions(self, force: bool = False) -> bool:
        """Tell the running service which agents' alerts are turned off (Settings › Permissions): a file apart from the
        config, read at each call, so a change needs no restart and the config stays what it was. At a start it is
        written only when something is turned off (no table: nothing is written); ``force`` writes it whatever it
        holds, as a change on the page does (so turning one back on empties it). True when written."""
        if not self.running():
            return False
        using = self.agents()
        off = [n for n in table_alerts_off(getattr(self.rt, "env", None)) if n in using]
        if not off and not force:
            return False
        self.rt.run(["docker", "run", "--rm", "-i", "--network", "none", "-v", f"{VOLUME}:/v", "alpine:3", "sh", "-c",
                     "cat > /v/permissions.json.new && chown 1000:1000 /v/permissions.json.new && "
                     "chmod 0600 /v/permissions.json.new && mv /v/permissions.json.new /v/permissions.json"],
                    input=json.dumps({"off": off}))
        return True

    def down(self) -> None:
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
