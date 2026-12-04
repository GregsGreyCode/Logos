"""Settings › Permissions, stage 2 (4 Dec): the household's permissions table.

One small file per household, kept by Logos on this machine (never in the repository), beside the other per-household
choices (``<LOGOS_HOME>/speaker-button/<household>.json``)::

    <LOGOS_HOME>/permissions/<household id>.json      (0600, the folder 0700)
    {"agents": {"alex": {"calendar.household_write": "suggest"}},
     "log": [{"at": 1764849600, "by": "robin", "agent": "alex", "cell": "calendar.household_write",
              "from": "tell", "to": "suggest"}]}

``agents`` holds only overrides: a cell that is not there is exactly what the agent's definition gives it (no file at
all: today's behaviour). A level is only ever lower than the definition's (gateway/permissions.py offers no more), so
the table can take away, never add. ``log`` keeps the last changes (who, when, from, to), for Undo and for the page.

Standard library only: gateway/calendar_host.py reads it (:func:`calendar_levels`) when it writes the calendar
service's config, and that file is also loaded by path. gateway/house_host.py reads :func:`house_levels` the same way
for the house service's config (the lights, the scenes and the lists), and quick commands ask :func:`quick_off`.
The speaker asks :func:`speaker_off` at each turn and each time an agent wants to speak up, and gateway/wake_host.py
reads :func:`speaker_levels` when it writes the wake words. The web reader's config takes :func:`web_off`
(gateway/web_host.py); the agents' timer tool asks :func:`timers_off` at each call (gateway/timers_api.py). The noticeboard's
config takes :func:`board_off` (gateway/noticeboard_host.py). The skills library asks :func:`level_of` at each
search and take (gateway/skills_library.py), and the homelab gate at each call (gateway/homelab_gate.py). The
alerts service is given :func:`alerts_off` in a file beside its config (gateway/alerts_host.py), read at each call; the advisor
:func:`advisor_off` the same way (gateway/advisor_host.py).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

LEVEL_IDS = ("none", "read", "suggest", "tell", "act")
LOG_KEEP = 50
_HID = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_CELL = re.compile(r"^[a-z_]+\.[a-z_]+$")


def folder(env: Mapping[str, str]) -> Path:
    return Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos") / "permissions"


def _file(env: Mapping[str, str], hid: str) -> Path:
    if not _HID.match(hid or ""):
        raise ValueError("bad household id")
    return folder(env) / f"{hid}.json"


def _clean(raw: Any) -> Dict[str, Any]:
    agents: Dict[str, Dict[str, str]] = {}
    log: List[dict] = []
    if isinstance(raw, dict):
        for name, cells in (raw.get("agents") or {}).items() if isinstance(raw.get("agents"), dict) else []:
            if _NAME.match(str(name)) and isinstance(cells, dict):
                kept = {str(c): str(v) for c, v in cells.items() if _CELL.match(str(c)) and v in LEVEL_IDS}
                if kept:
                    agents[str(name)] = kept
        log = [e for e in raw.get("log") or [] if isinstance(e, dict)][-LOG_KEEP:]
    return {"agents": agents, "log": log}


def load(env: Mapping[str, str], hid: str) -> Dict[str, Any]:
    """The household's table (``{"agents": {}, "log": []}`` with none, or one that cannot be read). Never raises."""
    try:
        return _clean(json.loads(_file(env, hid).read_text()))
    except (OSError, ValueError):
        return {"agents": {}, "log": []}


def save(env: Mapping[str, str], hid: str, data: Mapping[str, Any]) -> None:
    """Write it whole, atomically (a temporary file, then a rename); the one before is kept as ``<hid>.json.bak``."""
    path = _file(env, hid)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists():
        shutil.copy2(path, path.with_suffix(".json.bak"))
        os.chmod(path.with_suffix(".json.bak"), 0o600)
    tmp = path.with_suffix(".json.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(_clean(data), f, indent=1, sort_keys=True)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def households(env: Mapping[str, str]) -> List[str]:
    try:
        return sorted(p.stem for p in folder(env).glob("*.json") if _HID.match(p.stem))
    except OSError:
        return []


def overrides(env: Mapping[str, str]) -> Dict[str, Dict[str, str]]:
    """Every household's overrides, ``{agent: {cell: level}}`` (an agent is in one household's table)."""
    out: Dict[str, Dict[str, str]] = {}
    for hid in households(env):
        for name, cells in load(env, hid)["agents"].items():
            out.setdefault(name, {}).update(cells)
    return out


def calendar_levels(env: Mapping[str, str]) -> Dict[str, Dict[str, str]]:
    """What the calendar service's config is built with (gateway/calendar_host.apply_levels): the calendar cells only.
    A calendar that may not be read cannot be changed either."""
    out: Dict[str, Dict[str, str]] = {}
    for name, cells in overrides(env).items():
        # (not "Suggestions from email": the mail service holds that one, gateway/mail_host.service_config)
        cal = {c: v for c, v in cells.items() if c.startswith("calendar.") and c != "calendar.from_email"}
        for group in ("own", "household", "other"):
            if cal.get(f"calendar.{group}_read") == "none":
                cal[f"calendar.{group}_write"] = "none"
        if cal:
            out[name] = cal
    return out


def house_levels(env: Mapping[str, str]) -> Dict[str, Dict[str, str]]:
    """What the house service's config is built with (gateway/house_host.service_config): for each agent with a
    Lights & scenes or a Lists cell lowered, ``{"light": "none" | "read", "scene": "none", "todo": "none" | "read",
    "personal": "none" | "read"}`` (a kind that is not there is as the definition gives it). A scene sets lights, so
    lights that may not be switched take the scenes away too. ``todo`` is the household's shared lists, ``personal``
    its person's own; neither needs the other."""
    out: Dict[str, Dict[str, str]] = {}
    for name, cells in overrides(env).items():
        lv: Dict[str, str] = {}
        light = cells.get("lights.lights")
        if light in ("none", "read"):
            lv["light"] = light
            lv["scene"] = "none"
        if cells.get("lights.scenes") == "none":
            lv["scene"] = "none"
        for cell, kind in (("lists.household", "todo"), ("lists.personal", "personal")):
            if cells.get(cell) in ("none", "read"):
                lv[kind] = cells[cell]
        if lv:
            out[name] = lv
    return out


def quick_off(env: Mapping[str, str], agent: str) -> bool:
    """Quick commands turned off for this agent (gateway/fast_home_api.py asks before each one): the cell itself at
    No access, or its lights lowered (a quick command switches the lights with the agent's own login)."""
    cells = overrides(env).get(agent) or {}
    return cells.get("lights.quick") == "none" or cells.get("lights.lights") in ("none", "read")


def lists_off(env: Mapping[str, str], agent: str) -> bool:
    """The agent may not change the household's shared lists (Household lists at Read or No access): no list wording
    is learnt as a quick command for it then (gateway/fast_home_api.py). The house service is what refuses the change
    itself; this only keeps Logos from offering to remember words for something it would refuse."""
    cells = overrides(env).get(agent) or {}
    return cells.get("lists.household") in ("none", "read")


#: The Agent-to-agent cells and the kinds of noticeboard message each one covers (gateway/noticeboard.py KINDS).
#: An ``answer`` is in none of them: an agent can always answer what it was asked.
BOARD_KINDS = {"agents.messages": ("fyi",), "agents.requests": ("question", "reminder"),
               "agents.shared_change": ("shared_change",)}


def board_off(env: Mapping[str, str]) -> Dict[str, List[str]]:
    """``{agent: [kinds]}``: the kinds of message each agent may no longer send on the noticeboard, for the agents with
    an Agent-to-agent cell at No access (gateway/noticeboard_host.build_config; the noticeboard refuses them)."""
    out: Dict[str, List[str]] = {}
    for name, cells in overrides(env).items():
        kinds = sorted(k for cell, ks in BOARD_KINDS.items() if cells.get(cell) == "none" for k in ks)
        if kinds:
            out[name] = kinds
    return out


def level_of(env: Mapping[str, str], agent: str, cell: str) -> str:
    """The level one cell was lowered to for an agent ("" when it was not). For the cells Logos's own code asks about
    at each call. Never raises: a table that cannot be read lowers nothing."""
    try:
        return str((overrides(env).get(agent) or {}).get(cell) or "")
    except Exception:
        return ""


def alerts_off(env: Mapping[str, str]) -> List[str]:
    """The agents whose "Homelab alerts" is at No access (gateway/alerts_host.py writes them beside the alerts
    service's config; that service then refuses their two tools)."""
    return sorted(name for name, cells in overrides(env).items() if cells.get("network.alerts") == "none")


def advisor_off(env: Mapping[str, str]) -> List[str]:
    """The agents whose "Ask Claude" is at No access (gateway/advisor_host.py writes them beside the advisor's
    config; the advisor then refuses their new questions)."""
    return sorted(name for name, cells in overrides(env).items() if cells.get("model.advisor") == "none")


def timers_off(env: Mapping[str, str], agent: str) -> bool:
    """An agent's "Timers and alarms" turned off in Settings › Permissions. Asked each time the agent uses its timer
    tool (gateway/timers_api.agent_op), so a change holds from the next call on. Never raises: a table that cannot be
    read turns nothing off."""
    try:
        return (overrides(env).get(agent) or {}).get("timers.timers") == "none"
    except Exception:
        return False


def web_off(env: Mapping[str, str]) -> List[str]:
    """The agents whose "Search and read the web" is at No access (gateway/web_host.reader_config: the web reader
    then refuses their ``search_web`` and ``read_page``; the weather and the homelab's notes stay)."""
    return sorted(name for name, cells in overrides(env).items() if cells.get("web.search") == "none")


#: The Speaker cells the household admin may turn off, and what each is called where it is checked.
SPEAKER_CELLS = {"speaker.answers": "answers", "speaker.say": "say", "speaker.private": "private"}


def speaker_levels(env: Mapping[str, str]) -> Dict[str, Dict[str, str]]:
    """For each agent with a Speaker cell at No access, ``{"answers": "none", "say": "none", "private": "none"}``
    (only those turned off are there). ``answers``: nothing wakes it at the house speaker and it answers nothing
    there; ``say``: it never speaks up by itself; ``private``: nothing private is said aloud, even with its
    person recognised and at home."""
    out: Dict[str, Dict[str, str]] = {}
    for name, cells in overrides(env).items():
        lv = {what: "none" for cell, what in SPEAKER_CELLS.items() if cells.get(cell) == "none"}
        if lv:
            out[name] = lv
    return out


def speaker_off(env: Mapping[str, str], agent: str, what: str) -> bool:
    """One of an agent's Speaker cells (``answers``, ``say`` or ``private``) turned off in Settings › Permissions.
    Asked at each turn at the speaker and each time an agent wants to speak up, so a change holds from the next one
    on. Never raises: a table that cannot be read turns nothing off (as for the services)."""
    try:
        return (speaker_levels(env).get(agent) or {}).get(what) == "none"
    except Exception:
        return False


def put(data: Dict[str, Any], agent: str, cell: str, level: str, base: str, by: str,
        now: Optional[float] = None) -> Optional[dict]:
    """Set one cell in ``data`` (a loaded table): the definition's own level (``base``) takes the override away. Returns
    the log entry, or None when nothing changed. ``from`` is what it was before (the override, else ``base``)."""
    if level not in LEVEL_IDS or not _NAME.match(agent or "") or not _CELL.match(cell or ""):
        raise ValueError("bad change")
    cells = data.setdefault("agents", {}).setdefault(agent, {})
    was = cells.get(cell, base)
    if was == level:
        if not cells:
            data["agents"].pop(agent, None)
        return None
    if level == base:
        cells.pop(cell, None)
    else:
        cells[cell] = level
    if not cells:
        data["agents"].pop(agent, None)
    entry = {"at": int(now if now is not None else time.time()), "by": by, "agent": agent, "cell": cell,
             "from": was, "to": level}
    data.setdefault("log", []).append(entry)
    data["log"] = data["log"][-LOG_KEEP:]
    return entry
