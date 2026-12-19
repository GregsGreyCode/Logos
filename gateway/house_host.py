"""The house service's container (story H1): the agents' way to the lights.

``logos-house`` (:mod:`gateway.house_service`) is an MCP server on the Docker bridge, one token
per agent, like the calendar service. It holds the Home Assistant login; the agent never does.

Agents with ``house: {enabled: true}`` get it: the household agent, and the people's own
agents (decided 19 Nov, first household-only, then direct light control for both people).

Home Assistant's address and token are in ``~/.config/logos/home-assistant`` (mode 0600)::

    HA_URL=http://192.0.2.10
    HA_TOKEN=<long-lived token of a NON-admin Home Assistant user, e.g. logos-household>

The address must be an IP address: the container has no DNS. The file is copied into the
service's own volume and never enters a sandbox.

Optionally, ``~/.config/logos/home-assistant-admin`` (same format, mode 0600) holds a token of an
ADMIN Home Assistant user. It is used for one thing only: creating a new shared list (a "Local
To-do" config entry, which Home Assistant lets only admins add) when an agent calls
``create_list``. It goes into the same service-only volume, never into a sandbox, a log or a tool
answer. Without it, ``create_list`` says plainly that it needs turning on (docs/house.md).

A definition chooses what the agent may control::

    house:
      enabled: true
      domains: [light, scene, todo]  # [light, scene] is the default; todo (the lists) is supported too
      exclude: [light.balcony_balcony]   # entity ids the agent must leave alone

Switches and plugs (4 Dec): an agent with ``switch`` among its domains may turn switches on and off, but only
the ones the household's admin ticked in Settings › Switches and plugs. The ticked entity ids are kept in
``~/.config/logos/house-switches.json`` (mode 0600, this machine only, never in git), go into the service's
config as ``switches``, and the service holds the list: a switch not ticked does not exist for any agent. None
is ticked to start with. The screen's own list of every switch is read from the service with a token only
Logos has (``settings_token``, made from Logos's own key).

The robot vacuum (4 Dec): an agent with ``vacuum`` among its domains may send the home's robot vacuum to rooms,
but only when this machine has ``~/.config/logos/house-vacuum.json`` (mode 0600, this machine only, never in git:
it names the robot and the home's rooms). With no such file, or one that cannot be used, ``vacuum`` is taken out
of every agent's domains before the service's config is written, so the config, the tools and the sandbox rule
are exactly what they were without it. docs/house.md has the file's format.

Other devices (19 Dec): an agent with ``device`` among its domains may look at and set the home's dehumidifiers, fans,
TVs and speakers, but only when this machine has ``~/.config/logos/house-devices.json`` (mode 0600, this machine only,
never in git). With no such file, or one that cannot be used, ``device`` is taken out of every agent's domains, as for
the robot vacuum. docs/house.md has the file's format.

Personal lists (28 Nov): an agent with exactly one owner (``owners: [sam]``) and the
``todo`` domain also works on that person's own lists, which only they see. The service keeps
them in its own ``logos-lists`` volume (``/lists``, one ``<person>.json`` each, mode 0600), the
one thing it may write; the household agent (several owners) gets none.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

CONTAINER = "logos-house"
VOLUME = "logos-house"
LISTS_VOLUME = "logos-lists"             # personal lists (28 Nov): the service's only writable place
NETWORK = "logos-house"                  # its own bridge: it needs to reach Home Assistant on the LAN
IMAGE = "python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"  # 3.12-alpine
SERVICE_FILE = Path(__file__).with_name("house_service.py")
PORT = 8098
TOKEN_ENV = "LOGOS_HOUSE_TOKEN"
SETTINGS_FILE = "home-assistant"          # in ~/.config/logos
ADMIN_SETTINGS_FILE = "home-assistant-admin"   # optional: an admin token, only for creating lists
DEFAULT_DOMAINS = ["light", "scene"]
SUPPORTED_DOMAINS = ["light", "scene", "todo", "switch", "vacuum", "device"]   # todo: the shared lists; switch: the ticked
                                                                     # switches and plugs; vacuum: the robot, if set up
VACUUM_FILE = "house-vacuum.json"         # in ~/.config/logos: the robot vacuum, its rooms' names and the presets
VACUUM_TOOLS = ("vacuum_status", "clean_rooms", "vacuum_control")
DEVICES_FILE = "house-devices.json"       # in ~/.config/logos: which other devices the agents have (19 Dec)
DEVICE_TOOLS = ("list_devices", "control_device")
SWITCHES_FILE = "house-switches.json"     # in ~/.config/logos: the switches and plugs the admin ticked
SWITCHES_MAX = 100
SWITCH_ID = re.compile(r"switch\.[a-z0-9_]{1,200}")
CHANGES_KEEP = 20


class HouseError(Exception):
    pass


NOTES_FILE = "house-notes.md"     # in ~/.config/logos: what the agents should know about this home's lights


def uses_house(agent: Mapping[str, Any]) -> bool:
    """Any agent whose definition asks for it (the household agent, the people's own agents)."""
    return bool((agent.get("house") or {}).get("enabled"))


def config_dir(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or os.path.expanduser("~")) / ".config")
    return Path(base) / "logos"


def parse_env(text: str) -> dict:
    return dict(l.strip().split("=", 1) for l in text.splitlines() if "=" in l and not l.strip().startswith("#"))


def _read_settings(path: Path, missing: str) -> Dict[str, str]:
    try:
        values = parse_env(path.read_text())
    except OSError:
        raise HouseError(missing)
    url, token = values.get("HA_URL", "").strip(), values.get("HA_TOKEN", "").strip()
    if not url or not token:
        raise HouseError(f"{path} needs both HA_URL and HA_TOKEN")
    host = urllib.parse.urlsplit(url).hostname or ""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        raise HouseError(f"HA_URL must be an IP address (the house service has no DNS), not {host!r}")
    if path.stat().st_mode & 0o077:
        raise HouseError(f"{path} must be readable only by you (chmod 600)")
    return {"url": url.rstrip("/"), "token": token}


def ha_settings(env: Mapping[str, str]) -> Dict[str, str]:
    """``{"url", "token"}`` from ~/.config/logos/home-assistant; raises HouseError when unusable."""
    path = config_dir(env) / SETTINGS_FILE
    return _read_settings(path, f"no {path}: put HA_URL and HA_TOKEN (a non-admin Home Assistant user) in it")


def ha_configured(env: Mapping[str, str]) -> bool:
    """Whether this machine has Home Assistant set up at all (~/.config/logos/home-assistant exists). Home Assistant
    is optional: without it ``scripts/logos-agent up`` starts an agent that asks for the house without its tools."""
    return (config_dir(env) / SETTINGS_FILE).exists()


def ha_admin_settings(env: Mapping[str, str]) -> Dict[str, str]:
    """``{"url", "token"}`` from ~/.config/logos/home-assistant-admin, or ``{}`` when there is none
    (creating lists is then off). Raises HouseError when the file is there but unusable."""
    path = config_dir(env) / ADMIN_SETTINGS_FILE
    if not path.exists():
        return {}
    return _read_settings(path, f"cannot read {path}")


def agent_settings(agent: Mapping[str, Any]) -> Dict[str, List[str]]:
    house = agent.get("house") or {}
    domains = [str(d) for d in (house.get("domains") or DEFAULT_DOMAINS)]
    unknown = [d for d in domains if d not in SUPPORTED_DOMAINS]
    if unknown:
        raise HouseError(f"agent {agent.get('name')}: house.domains {unknown} are not supported "
                         f"(only {', '.join(SUPPORTED_DOMAINS)})")
    return {"domains": domains, "exclude": [str(e) for e in house.get("exclude") or []]}


def list_owner(agent: Mapping[str, Any]) -> str:
    """The person whose personal lists this agent works on: its one owner, or '' (the household agent,
    an agent with no owner or with several)."""
    owners = agent.get("owners")
    if agent.get("role") == "household" or not isinstance(owners, list) or len(owners) != 1:
        return ""
    person = str(owners[0] or "").strip()
    return person if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", person) else ""


def ticked_switches(env: Mapping[str, str]) -> List[str]:
    """The entity ids of the switches and plugs Logos may switch (Settings › Switches and plugs); [] with no file
    or an unreadable one: nothing is allowed unless it is plainly ticked."""
    try:
        data = json.loads((config_dir(env) / SWITCHES_FILE).read_text())
    except (OSError, ValueError):
        return []
    ids = data.get("switches") if isinstance(data, dict) else None
    return sorted({str(e) for e in ids or [] if isinstance(e, str) and SWITCH_ID.fullmatch(e)})[:SWITCHES_MAX]


def switch_changes(env: Mapping[str, str]) -> List[dict]:
    """Who ticked or unticked what, newest first (the last ``CHANGES_KEEP``)."""
    try:
        data = json.loads((config_dir(env) / SWITCHES_FILE).read_text())
    except (OSError, ValueError):
        return []
    rows = data.get("changes") if isinstance(data, dict) else None
    return [r for r in rows or [] if isinstance(r, dict)][:CHANGES_KEEP]


def save_switches(env: Mapping[str, str], ids: Any, by: str = "", now: Optional[float] = None) -> List[str]:
    """Write the ticked list whole (atomically, mode 0600) and note who changed what. Raises HouseError for anything
    that is not a switch's entity id, or for too many. Returns the list as kept."""
    import time as _time
    if not isinstance(ids, (list, tuple)) or any(not isinstance(e, str) or not SWITCH_ID.fullmatch(e) for e in ids):
        raise HouseError("Only switches and plugs can be chosen here.")
    new = sorted(set(ids))
    if len(new) > SWITCHES_MAX:
        raise HouseError(f"At most {SWITCHES_MAX} switches.")
    old = ticked_switches(env)
    changes = switch_changes(env)
    if new != old:
        changes.insert(0, {"by": str(by or ""), "at": float(_time.time() if now is None else now),
                           "added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new))})
    folder = config_dir(env)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / SWITCHES_FILE
    tmp = folder / (SWITCHES_FILE + ".tmp")
    tmp.write_text(json.dumps({"switches": new, "changes": changes[:CHANGES_KEEP]}, indent=1, sort_keys=True))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return new


def _service_module():
    """gateway/house_service.py, loaded by its path (this file may be loaded that way too): the one place that says
    what a robot vacuum config may hold."""
    import importlib.util
    import sys
    name = "logos_house_service"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, SERVICE_FILE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return mod


def vacuum_config(env: Mapping[str, str]) -> Optional[dict]:
    """This machine's robot vacuum (``house-vacuum.json``), checked whole by the house service's own rules, or None:
    no file, an unreadable one, one others can read, or one with a mistake in it. None means no agent has a robot."""
    path = config_dir(env) / VACUUM_FILE
    try:
        text = path.read_text()
        if path.stat().st_mode & 0o077:
            raise HouseError(f"{path} must be readable only by you (chmod 600)")
        return _service_module().vacuum_settings(json.loads(text))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, HouseError) as e:
        logging.getLogger(__name__).warning("house: the robot vacuum is off: %s", e)
        return None


def vacuum_problem(env: Mapping[str, str]) -> str:
    """Why the robot vacuum's file is not in use ("" when it is, or when there is none): the check by hand in docs/house.md."""
    path = config_dir(env) / VACUUM_FILE
    try:
        text = path.read_text()
        if path.stat().st_mode & 0o077:
            return f"{path} must be readable only by you (chmod 600)"
        _service_module().vacuum_settings(json.loads(text))
    except FileNotFoundError:
        return ""
    except (OSError, ValueError) as e:
        return f"{path}: {e}"
    return ""


def has_vacuum(agent: Mapping[str, Any], env: Mapping[str, str]) -> bool:
    """Whether this agent has the robot vacuum: its definition gives it ``vacuum`` and the machine has one set up."""
    return (uses_house(agent) and "vacuum" in ((agent.get("house") or {}).get("domains") or [])
            and vacuum_config(env) is not None)


def devices_config(env: Mapping[str, str]) -> Optional[dict]:
    """This machine's other devices (``house-devices.json``), checked whole by the house service's own rules, or None:
    no file, an unreadable one, one others can read, or one with a mistake in it. None means no agent has any."""
    path = config_dir(env) / DEVICES_FILE
    try:
        text = path.read_text()
        if path.stat().st_mode & 0o077:
            raise HouseError(f"{path} must be readable only by you (chmod 600)")
        return _service_module().device_settings(json.loads(text))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, HouseError) as e:
        logging.getLogger(__name__).warning("house: the other devices are off: %s", e)
        return None


def has_devices(agent: Mapping[str, Any], env: Mapping[str, str]) -> bool:
    """Whether this agent has the home's other devices: its definition gives it ``device`` and the machine has them on."""
    return (uses_house(agent) and "device" in ((agent.get("house") or {}).get("domains") or [])
            and devices_config(env) is not None)


def vacuum_notes(env: Mapping[str, str]) -> str:
    """What an agent is told about this home's robot (the presets the household named), from the machine's file;
    "" with none. Never in git."""
    cfg = vacuum_config(env)
    if not cfg or not cfg["presets"]:
        return ""
    lines = ["### This home's robot vacuum presets", "",
             "Presets the household named. Give `clean_rooms` the preset's name as its only room:", ""]
    for name, p in sorted(cfg["presets"].items()):
        rooms = "everywhere" if p["rooms"] == "everywhere" else ", ".join(
            f"room {r}" if isinstance(r, int) else r for r in p["rooms"])
        lines.append(f"- **{name}**: {rooms}" + (f"; {p['mode']} unless they say another word" if p.get("mode") else "")
                     + (f". {p['description']}" if p.get("description") else ""))
    return "\n".join(lines) + "\n"


def settings_token(env: Mapping[str, str]) -> str:
    """The token of Logos's own Settings › Switches and plugs screen: the one that may ask the house service for
    every switch Home Assistant has (to tick from). Made from Logos's own key, which never enters a sandbox. ""
    when there is no key (the screen then says the list cannot be read)."""
    try:
        from gateway import alert_text
        return hmac.new(alert_text.key(env), b"house-settings", hashlib.sha256).hexdigest()
    except (RuntimeError, OSError):
        return ""


DASHBOARD_TOKEN = "dashboard_token"     # in an agent's entry of the service's config: while it is lowered, and (4 Dec)
                                        # for every agent that works the lists (the Lists screen deletes a shared list with it)


def table_levels(env: Mapping[str, str]) -> Dict[str, Dict[str, str]]:
    """The permissions tables' Lights & scenes and Lists levels (Settings › Permissions, stage 2): ``{agent: {"light":
    "none" | "read", "scene": "none", "todo": "none" | "read", "personal": "none" | "read"}}``, only for agents with
    something lowered ({} with no table: exactly as before)."""
    from gateway import permission_table
    return permission_table.house_levels(env)


def dashboard_token(env: Mapping[str, str], agent: str) -> str:
    """The token Logos's own screens (Home's Lights and lists, the Lists screen) use for a lowered agent's lights and
    lists: its person switching their lights or ticking their list themselves is not the agent doing it, so the
    agent's lowered level does not apply to them. Made from Logos's own key, which never enters a sandbox: the agent
    cannot work it out. "" when there is no key."""
    try:
        from gateway import alert_text
        return hmac.new(alert_text.key(env), f"house-dashboard:{agent}".encode(), hashlib.sha256).hexdigest()
    except (RuntimeError, OSError):
        return ""


def kept_levels(agent: Mapping[str, Any], lv: Mapping[str, str]) -> Dict[str, str]:
    """The lowered levels that mean something for this agent: a kind of device its definition gives it; ``personal``
    (its person's own lists) only with the lists and one person of its own."""
    domains = agent_settings(agent)["domains"]
    return {d: v for d, v in sorted((lv or {}).items())
            if d in domains or (d == "personal" and "todo" in domains and list_owner(agent))}


def service_config(agents: Mapping[str, Mapping[str, Any]], tokens: Mapping[str, str],
                   ha: Mapping[str, str], admin: Mapping[str, str] = None,
                   levels: Optional[Mapping[str, Mapping[str, str]]] = None,
                   dashboard: Optional[Mapping[str, str]] = None,
                   switches: Optional[List[str]] = None, settings: str = "",
                   list_screens: Optional[Mapping[str, str]] = None, vacuum: Optional[dict] = None,
                   devices: Optional[dict] = None) -> dict:
    """``levels``: :func:`table_levels`; an agent in it gets ``levels`` (what the service refuses it) and, when
    ``dashboard`` has one for it, the ``dashboard_token`` of Logos's own screens. With none, the config is exactly
    what it was before there was a table. ``switches``: :func:`ticked_switches` (left out when none is ticked);
    ``settings``: :func:`settings_token` (left out when there is none). ``list_screens``: the dashboard token of each
    agent that works the lists, whether lowered or not: only a call with it (Logos's own Lists screen, its person
    pressing Delete) may delete a shared list (4 Dec), never the agent itself. ``vacuum``: :func:`vacuum_config`;
    with none, ``vacuum`` is taken out of every agent's domains and the config is exactly what it was before there
    was a robot. ``devices``: :func:`devices_config`, the same way for ``device``."""
    out = {"ha_url": ha["url"], "ha_token": ha["token"],
           "agents": {n: {"token": tokens[n], **agent_settings(a), **({"person": list_owner(a)} if list_owner(a) else {})}
                      for n, a in sorted(agents.items())}}
    if vacuum:
        out["vacuum"] = vacuum
    else:
        for entry in out["agents"].values():
            entry["domains"] = [d for d in entry["domains"] if d != "vacuum"]
    if devices:
        out["devices"] = devices
    else:
        for entry in out["agents"].values():
            entry["domains"] = [d for d in entry["domains"] if d != "device"]
    for n, lv in sorted((levels or {}).items()):
        if n in out["agents"] and lv:
            kept = {d: v for d, v in kept_levels(agents[n], lv).items()
                    if (d != "vacuum" or vacuum) and (d != "device" or devices)}
            if kept:
                out["agents"][n]["levels"] = kept
                if (dashboard or {}).get(n):
                    out["agents"][n][DASHBOARD_TOKEN] = dashboard[n]
    for n, tok in sorted((list_screens or {}).items()):
        if n in out["agents"] and tok and "todo" in out["agents"][n]["domains"]:
            out["agents"][n][DASHBOARD_TOKEN] = tok
    if switches:
        out["switches"] = sorted(switches)
    if settings:
        out["settings_token"] = settings
    if admin:                       # only for create_list; see ADMIN_SETTINGS_FILE
        out.update(ha_admin_url=admin["url"], ha_admin_token=admin["token"])
    return out


class HouseHost:
    """``runtime`` is an :class:`~gateway.agent_runtime.AgentRuntime`."""

    def __init__(self, runtime: Any):
        self.rt = runtime

    def bind_address(self) -> str:
        out = self.rt.run(["docker", "network", "inspect", "bridge", "-f",
                           "{{(index .IPAM.Config 0).Gateway}}"], check=False).strip()
        return out or "172.17.0.1"

    def url(self) -> str:
        return f"http://{self.bind_address()}:{PORT}/mcp"

    def agents(self) -> Dict[str, dict]:
        return {n: a for n in self.rt.defined() for a in [self.rt.load(n)] if uses_house(a)}

    def token_for(self, name: str) -> str:
        if hasattr(self.rt, "secret"):           # E7: the host store first (gateway/agent_secrets.py)
            return self.rt.secret(name, TOKEN_ENV)
        for line in self.rt.get(f"logos-home-{name}", ".env").splitlines():
            if line.startswith(TOKEN_ENV + "="):
                return line.split("=", 1)[1].strip()
        return ""

    def screen_token(self, name: str) -> str:
        """The token Logos's own screens use for this agent's lights and lists: the dashboard's own while the agent is
        lowered in Settings › Permissions (so the person still switches their lights and works their lists themselves),
        else the agent's."""
        try:
            lv = table_levels(self.rt.env).get(name) or {}
        except Exception:
            lv = {}
        try:                                    # as the service's config has it (service_config): what its definition gives
            lowered = bool(kept_levels(self.rt.load(name), lv))
        except Exception:
            lowered = bool(lv)
        return (dashboard_token(self.rt.env, name) if lowered else "") or self.token_for(name)

    def list_screen_token(self, name: str) -> str:
        """The token the Lists screen deletes a list with (4 Dec): always the dashboard's own for this agent, the one
        token that may delete a shared list (its person pressed Delete and said yes); the screen's usual one when
        there is no key to make it from."""
        return dashboard_token(self.rt.env, name) or self.screen_token(name)

    def _label(self) -> str:
        return self.rt.run(["docker", "inspect", CONTAINER, "-f", '{{index .Config.Labels "logos.house.stamp"}}'],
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
        ha = ha_settings(self.rt.env)
        try:
            admin = ha_admin_settings(self.rt.env)
        except HouseError as e:     # the lights and lists still work; only creating lists stays off
            logging.getLogger(__name__).warning("house: creating lists is off: %s", e)
            admin = {}
        levels = {n: lv for n, lv in table_levels(self.rt.env).items() if n in agents}
        dashboard = {n: dashboard_token(self.rt.env, n) for n in levels}
        screens = {n: dashboard_token(self.rt.env, n) for n, a in agents.items() if "todo" in agent_settings(a)["domains"]}
        config = json.dumps(service_config(agents, tokens, ha, admin, levels, dashboard,
                                           ticked_switches(self.rt.env), settings_token(self.rt.env), screens,
                                           vacuum_config(self.rt.env), devices_config(self.rt.env)),
                            indent=1, sort_keys=True, ensure_ascii=False)
        stamp = hashlib.sha256((config + SERVICE_FILE.read_text() + IMAGE).encode()).hexdigest()[:16]
        if self.running() and self._label() == stamp:
            return False
        if self.rt.runner.run(["docker", "volume", "inspect", VOLUME]).returncode != 0:
            self.rt.run(["docker", "volume", "create", VOLUME])
        self.rt.run(["docker", "run", "--rm", "-i", "--network", "none", "-v", f"{VOLUME}:/v", "alpine:3", "sh", "-c",
                     "cat > /v/config.json && chown -R 1000:1000 /v && chmod 0600 /v/config.json"], input=config)
        if self.rt.runner.run(["docker", "volume", "inspect", LISTS_VOLUME]).returncode != 0:
            self.rt.run(["docker", "volume", "create", LISTS_VOLUME])
        # Owned by the service's user and closed to everyone else; the files in it are 0600.
        self.rt.run(["docker", "run", "--rm", "--network", "none", "-v", f"{LISTS_VOLUME}:/l", "alpine:3", "sh", "-c",
                     "chown 1000:1000 /l && chmod 0700 /l"])
        if NETWORK not in self.rt.run(["docker", "network", "ls", "--format", "{{.Name}}"], check=False).split():
            self.rt.run(["docker", "network", "create", NETWORK])
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
        self.rt.run(["docker", "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped",
                     "--label", f"logos.house.stamp={stamp}", "--network", NETWORK, "--user", "1000:1000",
                     "--memory", "64m", "--read-only", "--cap-drop", "ALL",
                     # Home Assistant is reached by address; with no resolver nothing else can be looked up.
                     "--dns", "127.0.0.1",
                     "-p", f"{self.bind_address()}:{PORT}:{PORT}",
                     "-v", f"{VOLUME}:/data:ro", "-v", f"{SERVICE_FILE}:/app/house_service.py:ro",
                     "-v", f"{LISTS_VOLUME}:/lists",
                     "-e", "HOUSE_CONFIG=/data/config.json", "-e", f"HOUSE_PORT={PORT}", "-e", "HOUSE_LISTS=/lists",
                     "--entrypoint", "python3", IMAGE, "/app/house_service.py"])
        for _ in range(30):
            try:
                self.rt.runner.http(f"http://{self.bind_address()}:{PORT}/health", timeout=3)
                return True
            except Exception:
                self.rt.runner.sleep(1)
        raise TimeoutError("the house service did not start; see: docker logs " + CONTAINER)

    def down(self) -> None:
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
