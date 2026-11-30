"""Run the embedder container for the vault's search by meaning (F47 phase 2).

The server is :mod:`gateway.embed`; its image (infra/embed/Dockerfile) carries onnxruntime and
bge-small-en-v1.5. It listens on the Docker bridge address: sandboxes can reach it, the LAN cannot.
One container serves every agent; it keeps nothing, so it needs no tokens and no volume.

Where the vectors are made is chosen here, never in the repo, in ``~/.config/logos/embed``::

    EMBED_URL=http://192.0.2.50:8080/v1   # optional: another machine at home (the AI PC); private address only
    EMBED_MODEL=bge-small-en-v1.5         # the model to ask that machine for
    EMBED_QUERY_PREFIX=                   # optional: how that model wants a search worded
    EMBED_THREADS=2                       # optional: CPU threads for the model made here

Without the file (or without EMBED_URL) the model runs here, on the CPU. Agents always talk to this
container, so moving the embedder is a restart of it (``scripts/logos-agent up`` of any agent with a
vault), not a change to any sandbox. It starts on the ``up`` of an agent with a vault.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

CONTAINER = "logos-embed"
IMAGE = "logos-embed:1"                 # built locally from infra/embed on first use
PORT = 8108
RUN_AS = "10000:10000"
MEMORY = "1g"                           # bge-small in use is about 300 MB; a ceiling, not a reservation
CPUS = "2"                              # never more than two cores, so people's chats stay quick
SETTINGS_FILE = "embed"                 # in ~/.config/logos
KEYS = ("EMBED_URL", "EMBED_MODEL", "EMBED_QUERY_PREFIX", "EMBED_DOC_PREFIX", "EMBED_THREADS")
SERVER_FILE = Path(__file__).with_name("embed.py")
BUILD_DIR = Path(__file__).resolve().parent.parent / "infra" / "embed"
URL_ENV = "LOGOS_EMBED_URL"             # in the agent's .env, for the vault_search tool and the digest job


class EmbedError(Exception):
    pass


def uses_embed(agent: Mapping[str, Any]) -> bool:
    """An agent with a vault searches it by meaning, unless its yaml says ``vault_search: words``."""
    return bool(agent.get("vault", True)) and agent.get("vault_search", "meaning") != "words"


def config_dir(env: Mapping[str, str]) -> Path:
    home = Path(env.get("HOME") or os.path.expanduser("~"))
    return Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "logos"


def parse_env(text: str) -> dict:
    return {k.strip(): v.split("#", 1)[0].strip() for k, v in
            (l.split("=", 1) for l in text.splitlines() if "=" in l and not l.strip().startswith("#"))}


def settings(env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """The chosen settings (empty: the model runs here). A non-private EMBED_URL is refused."""
    env = os.environ if env is None else env
    path = config_dir(env) / SETTINGS_FILE
    try:
        values = parse_env(path.read_text())
    except OSError:
        return {}
    out = {k: values[k] for k in KEYS if values.get(k)}
    if out.get("EMBED_URL"):
        import importlib.util                       # by path: the CLI loads these files without the package
        spec = importlib.util.spec_from_file_location("logos_embed_server", SERVER_FILE)
        embed = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(embed)
        try:
            out["EMBED_URL"] = embed.private_url(out["EMBED_URL"])
        except ValueError as e:
            raise EmbedError(f"{path}: {e}")
    if out.get("EMBED_THREADS") and not out["EMBED_THREADS"].isdigit():
        raise EmbedError(f"{path}: EMBED_THREADS must be a number")
    return out


class EmbedHost:
    """``runtime`` is an :class:`~gateway.agent_runtime.AgentRuntime`."""

    def __init__(self, runtime: Any, env: Optional[Mapping[str, str]] = None):
        self.rt = runtime
        self.env = getattr(runtime, "env", None) if env is None else env
        if self.env is None:
            self.env = os.environ

    def bind_address(self) -> str:
        out = self.rt.run(["docker", "network", "inspect", "bridge", "-f",
                           "{{(index .IPAM.Config 0).Gateway}}"], check=False).strip()
        return out or "172.17.0.1"

    def base_url(self) -> str:
        """What the agent is given as ``LOGOS_EMBED_URL``."""
        return f"http://{self.bind_address()}:{PORT}/v1"

    def running(self) -> bool:
        out = self.rt.run(["docker", "ps", "--filter", f"name=^{CONTAINER}$", "--format", "{{.Names}}"],
                          check=False)
        return CONTAINER in out.split()

    def _label(self) -> str:
        return self.rt.run(["docker", "inspect", CONTAINER, "-f",
                            '{{index .Config.Labels "logos.embed.stamp"}}'], check=False).strip()

    def ensure_image(self) -> bool:
        """Build the image when it is missing. True when it was built (a few minutes, once)."""
        if self.rt.runner.run(["docker", "image", "inspect", IMAGE]).returncode == 0:
            return False
        self.rt.run(["docker", "build", "-q", "-t", IMAGE, str(BUILD_DIR)])
        return True

    def up(self) -> bool:
        """(Re)start the container if its settings or code changed. True when it was (re)started."""
        conf = settings(self.env)
        dockerfile = (BUILD_DIR / "Dockerfile").read_text()
        stamp = hashlib.sha256((json.dumps(conf, sort_keys=True) + SERVER_FILE.read_text() + dockerfile)
                               .encode()).hexdigest()[:16]
        if self.running() and self._label() == stamp:
            return False
        self.ensure_image()
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
        argv = ["docker", "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped",
                "--label", f"logos.embed.stamp={stamp}", "--user", RUN_AS,
                "--memory", MEMORY, "--cpus", CPUS, "--read-only", "--tmpfs", "/tmp",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                # No resolver: it cannot look a name up (EMBED_URL is an address), which also stops
                # onnxruntime's telemetry.
                "--dns", "127.0.0.1",
                "-p", f"{self.bind_address()}:{PORT}:{PORT}",
                "-v", f"{SERVER_FILE}:/app/embed.py:ro", "-e", f"EMBED_PORT={PORT}", "-e", "HOME=/tmp"]
        for k, v in sorted(conf.items()):
            argv += ["-e", f"{k}={v}"]
        self.rt.run(argv + [IMAGE, "python", "/app/embed.py"])
        self.wait()
        return True

    def wait(self, tries: int = 30) -> None:
        url = f"http://{self.bind_address()}:{PORT}/health"
        for _ in range(tries):
            try:
                self.rt.runner.http(url, timeout=3)
                return
            except Exception:
                self.rt.runner.sleep(1)
        raise TimeoutError("the embedder did not start; see: docker logs " + CONTAINER)

    def down(self) -> None:
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
