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

The restart flow (4 Dec, docs/permissions.md "Restart flow"). Some of what a lowered cell means is in the agent's own
sandbox: the tools it is shown and the jobs it runs (:func:`shape`). The sandbox only changes when the agent is set up
again, so the file also keeps what each agent's sandbox was last built with::

    "sandbox": {"alex": {"email.read": "none"}}        (only there once something was built lowered)

``agents`` is what whoever manages Logos chose; ``sandbox`` is what the agent's sandbox has. Where the two differ in a
way that changes the tools it is shown, the change *waits for a restart* (:func:`waiting`). A service still refuses
from the moment of the change: that is the hard rule, the sandbox only follows. A cell nothing but the sandbox holds
(:data:`SANDBOX_ONLY`) is in force only once built (:func:`in_force`). Any restart takes what waits (4 Dec, later:
``logos-agent up`` builds the sandbox with what was chosen, :func:`sandbox_levels`, then :func:`note_built`), whether
it is Restart now on the Permissions page, a deploy or a change of the agent's settings; what it took is kept under
``took`` until the dashboard has told the agent's people (:func:`take_took`).

The routines do not wait (4 Dec, later): a managed job a lowered cell leaves with nothing to do is removed from the
running agent at once and put back at once when the cell is raised (gateway/agent_runtime.py ``sync_permission_jobs``),
and ``routines`` keeps the cells its jobs were last matched to, only while that differs from ``sandbox``::

    "routines": {"alex": {"calendar.from_email": "none"}}

When that could not be done (the agent was not running), the routine waits like a tool, for the next restart.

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

Whose table (7 Dec). An agent is bound by the table of the household it is in now and by no other (:func:`homes`;
the first household's for an agent of none), so someone who moves household is bound by the new one's table at once;
:func:`moved` takes what is left of the agent out of the old one. A table that cannot be read is enforced from its
last good copy; with no copy that reads, every agent of that household is refused everything (:data:`CLOSED`). Every
read-change-write holds the table's lock (:func:`locked`), across threads and across the gateway and ``logos-agent
up``, with a temporary file of its own.
"""
from __future__ import annotations

import contextlib
import fcntl
import importlib
import importlib.util
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional

logger = logging.getLogger(__name__)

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


# ── one writer at a time (7 Dec) ──────────────────────────────────────────────────────────────────────────────────
# A table has several writers: a person's change (the dashboard), the dashboard's own look every minute
# (:func:`take_took`) and ``logos-agent up``, which is another process (:func:`note_built`, :func:`note_routines`).
# Each read the whole table, changed it and wrote it whole, through one temporary file: one that began before another
# ended wrote over what the other had saved, and a permission the page had confirmed as lowered was lowered no more.
# So every read-change-write is done holding the table's lock (:func:`locked`), a file beside it locked with flock:
# that holds between threads and between processes. Never across something slow (a service restarting, people told).

_HELD = threading.local()


@contextlib.contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """Hold ``path`` (a lock file, made if it is not there) until the block ends. The same thread may take it again
    inside the block. gateway/permission_notices.py keeps its file with it too."""
    held = getattr(_HELD, "paths", None)
    if held is None:
        held = _HELD.paths = {}
    key = str(path)
    if held.get(key):
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        held[key] = 1
        try:
            yield
        finally:
            held.pop(key, None)
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def locked(env: Mapping[str, str], hid: str):
    """The lock of one household's table (``<hid>.lock`` beside it): around every load, change and :func:`save`."""
    return file_lock(_file(env, hid).with_suffix(".lock"))


def own_tmp(path: Path) -> Path:
    """A temporary file beside ``path`` that no other writer has: its name carries this process and thread."""
    return path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")


def _clean(raw: Any) -> Dict[str, Any]:
    agents: Dict[str, Dict[str, str]] = {}
    built: Dict[str, Dict[str, str]] = {}
    log: List[dict] = []
    routines: Dict[str, Dict[str, str]] = {}
    took: List[dict] = []
    if isinstance(raw, dict):
        for name, cells in (raw.get("agents") or {}).items() if isinstance(raw.get("agents"), dict) else []:
            if _NAME.match(str(name)) and isinstance(cells, dict):
                kept = {str(c): str(v) for c, v in cells.items() if _CELL.match(str(c)) and v in LEVEL_IDS}
                if kept:
                    agents[str(name)] = kept
        log = [e for e in raw.get("log") or [] if isinstance(e, dict)][-LOG_KEEP:]
        for name, cells in (raw.get("sandbox") or {}).items() if isinstance(raw.get("sandbox"), dict) else []:
            if _NAME.match(str(name)) and isinstance(cells, dict):
                kept = {str(c): str(v) for c, v in _sandbox_part(cells).items() if v in LEVEL_IDS}
                if kept:
                    built[str(name)] = kept
        for name, cells in (raw.get("routines") or {}).items() if isinstance(raw.get("routines"), dict) else []:
            if _NAME.match(str(name)) and isinstance(cells, dict):
                kept = {str(c): str(v) for c, v in cells.items() if c in _JOB_CELL_IDS and v in LEVEL_IDS}
                if kept != _job_part(built.get(str(name))):      # the same as its sandbox: nothing to keep
                    routines[str(name)] = kept
        took = [e for e in raw.get("took") or [] if isinstance(e, dict) and _NAME.match(str(e.get("agent") or ""))
                and isinstance(e.get("changes"), list)][-LOG_KEEP:]
    # "sandbox" is only there once an agent was built lowered: a table nobody restarted from is as before.
    return {"agents": agents, "log": log, **({"sandbox": built} if built else {}),
            **({"routines": routines} if routines else {}), **({"took": took} if took else {})}


class Unreadable(RuntimeError):
    """A household's table is there but cannot be read (not JSON, not a table, no permission). Nothing is written on
    top of it: the message is for whoever was changing something ("Nothing was changed: …")."""

    def __init__(self, hid: str) -> None:
        super().__init__("the permissions of this household could not be read")
        self.hid = hid


_WARNED: set = set()        # the files already said to be unreadable, once each until they read again


def _read(env: Mapping[str, str], hid: str, path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """The table as it is on disk, cleaned; None with no file. :class:`Unreadable` for one that is there and cannot
    be read. ``path``: a copy of it to read instead (:func:`_last_good`)."""
    main = path is None
    path = path or _file(env, hid)
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Unreadable(hid) from e
    if not isinstance(raw, dict):
        raise Unreadable(hid)
    if main:
        _WARNED.discard(str(path))
    return _clean(raw)


def _last_good(env: Mapping[str, str], hid: str) -> Optional[Dict[str, Any]]:
    """The table as it was last saved, from the copies :func:`save` keeps beside it: ``<hid>.json.good`` (the same
    as what was saved), else ``<hid>.json.bak`` (the one before that). None when neither can be read."""
    for suffix in (".json.good", ".json.bak"):
        try:
            got = _read(env, hid, _file(env, hid).with_suffix(suffix))
        except Unreadable:
            continue
        if got is not None:
            return got
    return None


def _enforced(env: Mapping[str, str], hid: str) -> tuple:
    """``(table, state)`` for whoever enforces. ``state``: "" (read, or no file: an empty table), "copy" (it cannot
    be read: this is its last good copy), "lost" (it cannot be read and no copy of it can: an empty table here, and
    every agent of the household is refused everything, :func:`overrides`)."""
    try:
        return _read(env, hid) or {"agents": {}, "log": []}, ""
    except Unreadable:
        path = str(_file(env, hid))
        kept = _last_good(env, hid)
        if path not in _WARNED:
            _WARNED.add(path)
            if kept is not None:
                logger.error("permissions: %s cannot be read: its last good copy is in force, and nothing can be "
                             "changed until it is put right (copy %s.good over it)", path, path)
            else:
                logger.error("permissions: %s cannot be read and no copy of it is kept: every agent of this household "
                             "is refused everything this table could lower until it is put right", path)
        return (kept, "copy") if kept is not None else ({"agents": {}, "log": []}, "lost")
    except (OSError, ValueError):
        return {"agents": {}, "log": []}, ""


def state(env: Mapping[str, str], hid: str) -> str:
    """"" for a table that reads (or is not there), "copy" for one that cannot be read and is enforced from its last
    good copy, "lost" for one with no copy either: every agent of the household is then refused everything. For the
    page, which says so (gateway/permissions.py view)."""
    try:
        return _enforced(env, hid)[1]
    except Exception:
        return ""


def load(env: Mapping[str, str], hid: str, strict: bool = False) -> Dict[str, Any]:
    """The household's table (``{"agents": {}, "log": []}`` with none).

    ``strict``, for whoever is about to save: a table that is there and cannot be read raises :class:`Unreadable`
    (7 Dec: it came back empty, the change was saved on top of it and every lowered cell of the household was gone,
    the ``.bak`` one save later).

    Without it, for whoever enforces: a table that cannot be read is read from its last good copy, so what was
    lowered stays lowered (the owner's decision, 7 Dec: an unreadable table must not open anything; before, it read
    as empty and every agent of the household had what its definition says). With no copy either it reads as empty
    here, and the readers refuse every agent of that household everything (:func:`overrides`, :data:`CLOSED`): the
    table names the agents it lowers, so with nothing to read the only safe answer is all of the household's."""
    if strict:
        try:
            return _read(env, hid) or {"agents": {}, "log": []}
        except (OSError, ValueError):
            return {"agents": {}, "log": []}
    return _enforced(env, hid)[0]


def _copy(src: Path, dst: Path) -> None:
    tmp = own_tmp(dst)
    shutil.copy2(src, tmp)
    os.chmod(tmp, 0o600)
    os.replace(tmp, dst)


def save(env: Mapping[str, str], hid: str, data: Mapping[str, Any]) -> None:
    """Write it whole, atomically (a temporary file of this writer's own, then a rename); the one before is kept as
    ``<hid>.json.bak`` and what was written as ``<hid>.json.good`` (what is enforced if the table itself is later
    damaged, :func:`load`). Never on top of a table that cannot be read (:class:`Unreadable`), and such a file is
    never copied over a copy. Whoever changes a table holds :func:`locked` from its load to here."""
    path = _file(env, hid)
    with locked(env, hid):
        if _read(env, hid) is not None:
            _copy(path, path.with_suffix(".json.bak"))
        tmp = own_tmp(path)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(_clean(data), f, indent=1, sort_keys=True)
            f.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        _copy(path, path.with_suffix(".json.good"))


def _for_writing(env: Mapping[str, str], hid: str, what: str) -> Optional[Dict[str, Any]]:
    """The table for a writer that is not a person's change (`up`, the dashboard's look): None, with a line in the
    log, when it cannot be read, so that household is left as it is and the others are still done."""
    try:
        return load(env, hid, strict=True)
    except Unreadable:
        logger.warning("permissions: %s.json cannot be read, so %s was not written down for it", hid, what)
        return None


def households(env: Mapping[str, str]) -> List[str]:
    try:
        return sorted(p.stem for p in folder(env).glob("*.json") if _HID.match(p.stem))
    except OSError:
        return []


# ── whose table binds an agent (7 Dec) ────────────────────────────────────────────────────────────────────────────
# An agent is bound by the table of the household it is in now, and by no other (the owner's rule: "when they're in
# the new household they are bound by the new table"). Before, every household's table was read together, so a
# person who moved household kept what the old household's admin had lowered: in force, shown on no page, and not to
# be undone from one. Which household that is, is worked out as the page does (gateway/permissions.agent_household):
# a household agent's own; a person's agent's person's; the first for an agent of no household (an install without
# households is one household, the first), so the table the page shows and writes is the one that binds.

#: The first household (gateway/households.FIRST; a test holds the two together): its table also keeps the cells of
#: an agent of no household.
FIRST = "household"
#: Every cell that can be lowered (gateway/permissions.EDITABLE; a test holds the two together), each at No access:
#: what every agent of a household is held to while its table cannot be read and no copy of it can (:func:`overrides`).
CELLS = (
    "agents.messages", "agents.requests", "agents.shared_change",
    "calendar.from_email", "calendar.household_read", "calendar.household_write", "calendar.other_read",
    "calendar.other_write", "calendar.own_read", "calendar.own_write", "calendar.people_read", "calendar.shared_types",
    "calendar.types", "devices.other", "devices.switches", "devices.vacuum", "email.draft", "email.read", "lights.lights", "lights.quick",
    "lights.scenes", "lists.household", "lists.personal", "model.advisor", "network.alerts", "network.connectors",
    "network.homelab", "setup.chat", "skills.library", "speaker.answers", "speaker.private", "speaker.say", "timers.timers",
    "web.search", "web.tables", "web.shopping",
)
CLOSED = {cell: "none" for cell in CELLS}

_HOMES: Dict[tuple, tuple] = {}     # (where the definitions are, the households file) -> (what they were, the answer)
_NO_HOMES: set = set()              # said once: the households of the agents could not be worked out


def _sibling(name: str) -> Any:
    """A module beside this file, as ``gateway.<name>`` or loaded by path (this file is loaded both ways)."""
    for key in (f"gateway.{name}", f"logos_{name}"):
        if key in sys.modules:
            return sys.modules[key]
    try:
        return importlib.import_module(f"gateway.{name}")
    except Exception:
        spec = importlib.util.spec_from_file_location(f"logos_{name}", Path(__file__).with_name(f"{name}.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        try:
            spec.loader.exec_module(mod)
        except BaseException:
            sys.modules.pop(spec.name, None)
            raise
        return mod


def home_of(hh: Any, data: Optional[Mapping[str, Any]], agent: Mapping[str, Any]) -> str:
    """The household whose table binds an agent (``hh``: gateway/households.py; ``data``: its file as read). The
    same answer as gateway/permissions.agent_household, without the rest of the dashboard."""
    if data is None:
        return FIRST
    hid = hh.agent_home(agent)
    if data.get("broken"):                  # the households file cannot be read: nobody's household is known
        return str(hid or FIRST)
    owners = hh._owners(agent)
    if not hid and len(owners) == 1:
        hid = {str(p).lower(): h for p, h in (data.get("people") or {}).items()}.get(owners[0])
    # A household that is no longer in the file is no household: the first one's table, as for an agent of none.
    real = {str(h.get("id")) for h in data.get("households") or [] if isinstance(h, dict)}
    return str(hid) if hid and str(hid) in real else FIRST


def homes(env: Mapping[str, str]) -> Optional[Dict[str, str]]:
    """``{agent: the household whose table binds it}`` for every agent defined on this machine, from the definitions
    as ``logos-agent up`` loads them and the households file; kept until one of those files changes. None when it
    cannot be worked out (said once in the log): then, and for an agent that is not in it, every table that names the
    agent binds it, as before 7 Dec, which can only refuse more. ``LOGOS_REPO`` (in ``env``, else in the process's
    own environment): where the definitions are when not in this checkout (the tests' own agents)."""
    try:
        ar, hh = _sibling("agent_runtime"), _sibling("households")
        repo = Path(env.get("LOGOS_REPO") or os.environ.get("LOGOS_REPO") or ar.REPO)
        file = hh.path(env)
        seen = [file] + sorted((repo / "agents").glob("*.yaml")) + sorted(ar.private_agents_dir(env).glob("*.yaml"))
        was = []
        for p in seen:
            try:
                st = p.stat()
                was.append((str(p), st.st_mtime_ns, st.st_size))
            except OSError:
                was.append((str(p), 0, 0))
        key, sig = (str(repo), str(file)), tuple(was)
        hit = _HOMES.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1]
        rt = ar.AgentRuntime(repo, env=env)
        data = hh.read(env)
        if data is not None and data.get("broken"):
            # The households file cannot be read: whose table binds whom cannot be said, so every table that names
            # an agent binds it (which can only refuse more) until the file is put right.
            _HOMES[key] = (sig, None)
            return None
        out: Dict[str, str] = {}
        for name in rt.defined():
            try:
                out[name] = home_of(hh, data, rt.load(name))
            except Exception:
                continue                    # one that does not load: every table that names it binds it
        if len(_HOMES) > 64:
            _HOMES.clear()
        _HOMES[key] = (sig, out)
        return out
    except Exception as e:
        why = type(e).__name__
        if why not in _NO_HOMES:
            _NO_HOMES.add(why)
            logger.warning("permissions: the agents' households could not be worked out (%s): every table that "
                           "names an agent binds it", why)
        return None


def binds(where: Optional[Mapping[str, str]], agent: str, hid: str) -> bool:
    """Whether household ``hid``'s table binds ``agent`` (``where``: :func:`homes`)."""
    return where is None or agent not in where or where[agent] == hid


def _bound(env: Mapping[str, str], agent: Optional[str] = None) -> Iterator[tuple]:
    """``(household id, its table, agents refused everything)`` for each table: the last is the household's agents
    when its table cannot be read and no copy of it can (else none). With ``agent``: only the tables that bind it."""
    where = homes(env)
    for hid in households(env):
        if agent is not None and not binds(where, agent, hid):
            continue
        data, how = _enforced(env, hid)
        closed = sorted(n for n, h in (where or {}).items() if h == hid) if how == "lost" else []
        yield hid, data, closed, where


def overrides(env: Mapping[str, str]) -> Dict[str, Dict[str, str]]:
    """What is in force, ``{agent: {cell: level}}``: for each agent the overrides of its own household's table
    (:func:`homes`), and of no other. Every agent of a household whose table cannot be read, with no copy that can,
    has every cell at No access (:data:`CLOSED`) until the file is put right; a table that is simply not there
    lowers nothing, as ever."""
    out: Dict[str, Dict[str, str]] = {}
    for hid, data, closed, where in _bound(env):
        for name, cells in data["agents"].items():
            if binds(where, name, hid):
                out.setdefault(name, {}).update(cells)
        for name in closed:
            out[name] = dict(CLOSED)
    return out


def calendar_levels(env: Mapping[str, str]) -> Dict[str, Dict[str, str]]:
    """What the calendar service's config is built with (gateway/calendar_host.apply_levels): the calendar cells only.
    A calendar that may not be read cannot be changed either."""
    out: Dict[str, Dict[str, str]] = {}
    for name, cells in overrides(env).items():
        # (not "Calendar events from email": the mail service holds that one, gateway/mail_host.service_config)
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
    "personal": "none" | "read", "switch": "none" | "read", "vacuum": "none" | "read", "device": "none" | "read"}`` (a kind that is not there is as the definition gives it). A scene sets lights, so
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
        for cell, kind in (("lists.household", "todo"), ("lists.personal", "personal"), ("devices.switches", "switch"),
                           ("devices.vacuum", "vacuum"), ("devices.other", "device")):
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


def tables_off(env: Mapping[str, str]) -> List[str]:
    """The agents whose "Restaurant booking links" is at No access (gateway/web_host.reader_config: the web reader
    then refuses their ``find_table``; searching and reading pages stay)."""
    return sorted(name for name, cells in overrides(env).items() if cells.get("web.tables") == "none")


def shopping_off(env: Mapping[str, str]) -> List[str]:
    """The agents whose "Finding things to buy" is at No access (gateway/web_host.reader_config: the web reader
    then refuses their ``find_product``; searching and reading pages stay)."""
    return sorted(name for name, cells in overrides(env).items() if cells.get("web.shopping") == "none")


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


# ── what waits for a restart: the agent's own sandbox ─────────────────────────────────────────────────────────────
# The one place that says what a lowered cell changes inside the agent's sandbox. gateway/agent_runtime.py builds from
# it (config_text: the tools; ensure_jobs: the jobs), the Permissions page counts with it what waits for a restart.
# Nothing here is the guarantee: each service refuses a lowered agent at every call, whatever its sandbox shows.

#: ``(cell, the levels it holds at, MCP server, its tools or "*" for all of them)``: tools the agent is no longer shown.
#: The names are the services' own (unit tests check each one exists there).
TOOLS_OFF = (
    ("email.read", ("none",), "mail", "*"),
    ("email.draft", ("none", "suggest"), "mail", ("mail_save_draft",)),
    ("calendar.from_email", ("none",), "mail", ("mail_for_calendar", "mail_calendar_done")),
    ("web.search", ("none",), "logos_web", ("search_web", "read_page", "find_table", "find_product")),
    ("web.tables", ("none",), "logos_web", ("find_table",)),
    ("web.shopping", ("none",), "logos_web", ("find_product",)),
    ("lights.lights", ("none",), "house", ("list_lights", "set_lights", "list_scenes", "activate_scene")),
    ("lights.lights", ("read",), "house", ("set_lights", "list_scenes", "activate_scene")),
    ("lights.scenes", ("none",), "house", ("list_scenes", "activate_scene")),
    ("devices.switches", ("none",), "house", ("list_switches", "set_switches")),
    ("devices.switches", ("read",), "house", ("set_switches",)),
    ("devices.vacuum", ("none",), "house", ("vacuum_status", "clean_rooms", "vacuum_control")),
    ("devices.vacuum", ("read",), "house", ("clean_rooms", "vacuum_control")),
    ("devices.other", ("none",), "house", ("list_devices", "control_device")),
    ("devices.other", ("read",), "house", ("control_device",)),
    ("network.alerts", ("none",), "homelab_alerts", "*"),
    ("model.advisor", ("none",), "advisor", ("ask_advisor", "request_more_budget")),
)
#: The list tools serve both kinds of list (shared and personal), so they only go when both kinds are lowered.
LIST_READ_TOOLS = ("list_items",)
LIST_WRITE_TOOLS = ("add_items", "create_list", "change_item", "move_item", "tick_items", "remove_items", "move_list",
                    "delete_list")
#: ``(cell, levels, Logos plugin)``: a plugin that is nothing but the tools of that cell.
PLUGINS_OFF = (
    ("network.homelab", ("none",), "logos-homelab"),
    ("skills.library", ("none",), "logos-skills-library"),
    ("speaker.say", ("none",), "logos-speaker-say"),
)
#: The routines: ``(managed job, cell, the levels at which the job is not installed, whose agent: "person",
#: "household" or "" for both)``. A job is left out while any of its cells is at such a level, and comes back once
#: the cell is raised: at once in a running agent (sync_permission_jobs), else with its next start. Only jobs that could do nothing but be refused are here: the briefing still has
#: the weather without a calendar, and the noticeboard check must go on answering what the agent was asked.
JOB_CELLS = (
    ("mail-calendar", "email.read", ("none",), ""),
    ("mail-calendar", "calendar.from_email", ("none",), ""),
    ("plan-kinds", "calendar.own_read", ("none",), "person"),
    ("plan-kinds", "calendar.own_write", ("none",), "person"),
    ("plan-kinds", "calendar.household_read", ("none",), "household"),
    ("plan-kinds", "calendar.household_write", ("none",), "household"),
    ("lists-mirror", "lists.household", ("none",), "household"),
)
#: Cells nothing but the agent's own sandbox would hold (no service of Logos to refuse at each call): a change of one
#: is not in force at all until the agent restarts (kind "level"; :func:`in_force`). None today: every cell that can
#: be lowered is refused by a service or by Logos from the moment of the change, and only its sandbox follows.
SANDBOX_ONLY: tuple = ()
SANDBOX_CELLS = tuple(sorted({r[0] for r in TOOLS_OFF + PLUGINS_OFF} | {r[1] for r in JOB_CELLS}
                             | {"lists.household", "lists.personal"}))


_JOB_CELL_IDS = frozenset(r[1] for r in JOB_CELLS)
#: What each such routine is called on the page and in a notification.
JOB_NAMES = {"mail-calendar": "calendar events from email", "plan-kinds": "kinds of plan", "lists-mirror": "the lists' copy in its brain"}


#: Why such a routine is paused, after the agent's name on the Routines page ("Paused: Alex can't read email now").
#: One for every cell of :data:`JOB_CELLS` (tested).
JOB_REASONS = {
    "email.read": "can't read email now",
    "calendar.from_email": "can't take dates from email now",
    "calendar.own_read": "can't see the calendar now",
    "calendar.own_write": "can't change the calendar now",
    "calendar.household_read": "can't see the household calendar now",
    "calendar.household_write": "can't change the household calendar now",
    "lists.household": "can't use the shared lists now",
}


def why_paused(levels: Optional[Mapping[str, str]], job: str, role: str = "person") -> str:
    """The cell that leaves ``job`` out at these levels (the first in :data:`JOB_CELLS`' order), or "" when none does."""
    lv = levels or {}
    return next((cell for j, cell, at, whose in JOB_CELLS if j == job and whose in ("", role) and lv.get(cell) in at), "")


def paused_routines(env: Mapping[str, str], agent: str, role: str = "person", has: Any = None) -> List[Dict[str, Any]]:
    """The routines Settings › Permissions has paused for one agent, for the Routines page: ``[{"job", "name", "cell",
    "why", "waits"}]`` in :data:`JOB_CELLS`' order. ``has(job)``: whether the agent's definition gives it that routine
    at all (one it never had is not "paused"). ``waits``: chosen, but the running agent still has the job (it could
    not be reached; it stops with its next start). Nothing is deleted: raising the cell brings the job back. Never
    raises."""
    try:
        chosen = sandbox_levels(env, agent)
        ran: Dict[str, str] = {}
        for _hid, data, _closed, _where in _bound(env, agent):
            ran.update(routine_levels(data, agent))
        off, running_off = set(shape(chosen, role)["jobs"]), set(shape(ran, role)["jobs"])
        out = []
        for job in dict.fromkeys(j for j, *_ in JOB_CELLS):
            if job not in off or (has is not None and not has(job)):
                continue
            cell = why_paused(chosen, job, role)
            out.append({"job": job, "name": JOB_NAMES[job], "cell": cell, "why": JOB_REASONS.get(cell, "can't do this now"),
                        "waits": job not in running_off})
        return out
    except Exception:
        return []


def _job_part(cells: Optional[Mapping[str, str]]) -> Dict[str, str]:
    return {c: v for c, v in (cells or {}).items() if c in _JOB_CELL_IDS}


def shape(levels: Optional[Mapping[str, str]], role: str = "person") -> Dict[str, Any]:
    """What an agent's sandbox is built with for these lowered cells (``{cell: level}``; a cell not there is as its
    definition gives it). ``role``: "household" for the household agent. ``{"servers": [MCP servers left out],
    "tools": {server: [tools not shown]}, "plugins": [Logos plugins left out], "jobs": [managed jobs not installed]}``,
    every list sorted (and every one empty with nothing lowered: the sandbox exactly as before)."""
    lv = {c: v for c, v in (levels or {}).items() if v in LEVEL_IDS}
    servers, tools = set(), {}
    for cell, at, server, names in TOOLS_OFF:
        if lv.get(cell) in at:
            if names == "*":
                servers.add(server)
            else:
                tools.setdefault(server, set()).update(names)
    shared = lv.get("lists.household")
    own = "none" if role == "household" else lv.get("lists.personal")       # the household agent has no person
    if shared in ("none", "read") and own in ("none", "read"):
        gone = LIST_WRITE_TOOLS + (LIST_READ_TOOLS if shared == own == "none" else ())
        tools.setdefault("house", set()).update(gone)
    return {"servers": sorted(servers),
            "tools": {s: sorted(t) for s, t in sorted(tools.items()) if s not in servers},
            "plugins": sorted({p for cell, at, p in PLUGINS_OFF if lv.get(cell) in at}),
            "jobs": sorted({job for job, cell, at, whose in JOB_CELLS if lv.get(cell) in at and whose in ("", role)})}


def _sandbox_part(cells: Optional[Mapping[str, str]]) -> Dict[str, str]:
    return {c: v for c, v in (cells or {}).items() if c in SANDBOX_CELLS or c in SANDBOX_ONLY}


def _tools(levels: Optional[Mapping[str, str]], role: str) -> Dict[str, Any]:
    return {k: v for k, v in shape(levels, role).items() if k != "jobs"}


def _jobs(levels: Optional[Mapping[str, str]], role: str) -> List[str]:
    return shape(levels, role)["jobs"]


def cell_changes_tools(cell: str) -> bool:
    """Whether lowering this cell can change the tools the agent is shown (so it can wait for a restart)."""
    return cell in SANDBOX_ONLY or cell in {r[0] for r in TOOLS_OFF + PLUGINS_OFF} | {"lists.household", "lists.personal"}


def routine_levels(data: Mapping[str, Any], agent: str) -> Dict[str, str]:
    """The cells the running agent's routines were last matched to: ``routines`` when it says, else as its sandbox
    was built."""
    kept = data.get("routines") or {}
    return dict(kept[agent]) if agent in kept else _job_part((data.get("sandbox") or {}).get(agent))


def _one(base: Mapping[str, str], cell: str, level: str) -> Dict[str, str]:
    return {**base, cell: level} if level else {c: v for c, v in base.items() if c != cell}


def waiting(data: Mapping[str, Any], agent: str, role: str = "person") -> List[Dict[str, str]]:
    """The changes of one agent that wait for it to restart, ``[{"cell", "from", "to", "kind"}]``: the cells chosen
    (``agents``) that differ from what its sandbox was built with (``sandbox``) in a way that changes the tools it is
    shown, and the cells whose routine could not be matched at once (``routines``). ``from`` and ``to`` are levels, ""
    for "as its definition gives it". ``kind``: "level" for a cell only the sandbox holds (nothing is in force yet),
    "follows" where a service already refuses and the tools only follow, "routine" where only its routine is still
    to be stopped or brought back."""
    want = _sandbox_part((data.get("agents") or {}).get(agent))
    have = _sandbox_part((data.get("sandbox") or {}).get(agent))
    ran = routine_levels(data, agent)
    out = []
    for cell in sorted(set(want) | set(have) | set(ran)):
        a, b = have.get(cell, ""), want.get(cell, "")
        # This cell counts when taking it alone changes the sandbox, from either side.
        if a != b and (cell in SANDBOX_ONLY or _tools(_one(have, cell, b), role) != _tools(have, role)
                       or _tools(_one(want, cell, a), role) != _tools(want, role)):
            out.append({"cell": cell, "from": a, "to": b, "kind": "level" if cell in SANDBOX_ONLY else "follows"})
            continue
        if cell not in _JOB_CELL_IDS:
            continue
        a, wj = ran.get(cell, ""), _job_part(want)
        if a != b and (_jobs(_one(ran, cell, b), role) != _jobs(ran, role) or _jobs(_one(wj, cell, a), role) != _jobs(wj, role)):
            out.append({"cell": cell, "from": a, "to": b, "kind": "routine"})
    return out


def in_force(data: Mapping[str, Any]) -> Dict[str, Dict[str, str]]:
    """The overrides in force, ``{agent: {cell: level}}``: what was chosen, but a cell only the sandbox holds
    (:data:`SANDBOX_ONLY`) as the sandbox was last built."""
    out: Dict[str, Dict[str, str]] = {}
    built = data.get("sandbox") or {}
    for name in set(data.get("agents") or {}) | set(built):
        cells = {c: v for c, v in ((data.get("agents") or {}).get(name) or {}).items() if c not in SANDBOX_ONLY}
        cells.update({c: v for c, v in (built.get(name) or {}).items() if c in SANDBOX_ONLY})
        if cells:
            out[name] = cells
    return out


def sandbox_levels(env: Mapping[str, str], agent: str, as_built: bool = False) -> Dict[str, str]:
    """The lowered cells one agent's sandbox is built with (for :func:`shape`): what was chosen, so any restart takes
    what waits; with ``as_built`` what it was last built with (only when a restart with the changes failed and the
    agent is set up again as it was). Only its own household's table (:func:`homes`); one that cannot be read, with
    no copy that can, builds it without anything a cell could take away (:data:`CLOSED`). Never raises."""
    try:
        out: Dict[str, str] = {}
        for _hid, data, closed, _where in _bound(env, agent):
            if agent in closed:
                return _sandbox_part(CLOSED)
            out.update(_sandbox_part((data.get("sandbox" if as_built else "agents") or {}).get(agent)))
        return out
    except Exception:
        return {}


def note_built(env: Mapping[str, str], agent: str, role: str = "person", as_built: bool = False,
               now: Optional[float] = None) -> List[Dict[str, str]]:
    """Called by ``logos-agent up`` once the sandbox is Ready: it now has what was chosen, so nothing waits. Returns
    what was waiting (``[{"cell", "from", "to", "kind"}]``) and keeps it under ``took`` for the dashboard to tell the
    agent's people (:func:`take_took`); nothing is kept when nothing waited. ``as_built``: the sandbox was set up as
    it was last built; only its routines match what was chosen (they always do)."""
    moved: List[Dict[str, str]] = []
    where = homes(env)
    for hid in households(env):
        if not binds(where, agent, hid):
            continue                            # another household's table: it was not built from that one
        with locked(env, hid):
            data = _for_writing(env, hid, f"what {agent} was built with")
            if data is None:
                continue
            want = _sandbox_part((data.get("agents") or {}).get(agent))
            have = _sandbox_part((data.get("sandbox") or {}).get(agent))
            if as_built:
                _set_routines(data, agent, _job_part(want), have)
                save(env, hid, data)
                continue
            if want == have and agent not in (data.get("routines") or {}):
                continue
            was = waiting(data, agent, role)
            moved += was
            built = dict(data.get("sandbox") or {})
            if want:
                built[agent] = want
            else:
                built.pop(agent, None)
            kept = {n: c for n, c in (data.get("routines") or {}).items() if n != agent}
            took = list(data.get("took") or [])
            if was:
                took.append({"agent": agent, "at": int(time.time() if now is None else now), "changes": was})
            save(env, hid, {**data, "sandbox": built, "routines": kept, "took": took})
    return moved


def _set_routines(data: Dict[str, Any], agent: str, cells: Mapping[str, str], have: Mapping[str, str]) -> None:
    kept = {n: c for n, c in (data.get("routines") or {}).items() if n != agent}
    if dict(cells) != _job_part(have):
        kept[agent] = dict(cells)
    data["routines"] = kept


def note_routines(env: Mapping[str, str], agent: str) -> None:
    """The running agent's routines were just matched to what was chosen (``sync_permission_jobs``): nothing of them
    waits."""
    where = homes(env)
    for hid in households(env):
        if not binds(where, agent, hid):
            continue
        with locked(env, hid):
            data = _for_writing(env, hid, f"the routines of {agent}")
            if data is None:
                continue
            want = _job_part(_sandbox_part((data.get("agents") or {}).get(agent)))
            if routine_levels(data, agent) == want:
                continue
            _set_routines(data, agent, want, _sandbox_part((data.get("sandbox") or {}).get(agent)))
            save(env, hid, data)


def take_took(env: Mapping[str, str], skip: Any = ()) -> List[Dict[str, Any]]:
    """What restarts took since the last look, ``[{"household", "agent", "at", "changes"}]``, taken out of the tables
    (the dashboard tells the agents' people once). ``skip``: agents left for later (a restart of theirs from the page
    is still under way and tells by itself). Never raises."""
    out: List[Dict[str, Any]] = []
    try:
        for hid in households(env):
            with locked(env, hid):
                data = _for_writing(env, hid, "what a restart took")
                if data is None:
                    continue
                took = data.get("took") or []
                mine = [e for e in took if e.get("agent") not in skip]
                if not mine:
                    continue
                save(env, hid, {**data, "took": [e for e in took if e.get("agent") in skip]})
            out += [{**e, "household": hid} for e in mine]
    except Exception:
        pass
    return out


def moved(env: Mapping[str, str], agent: str, old_hid: Optional[str], new_hid: Optional[str] = None,
          by: str = "", now: Optional[float] = None) -> Dict[str, str]:
    """An agent's person moved household (or left one): its cells leave the old household's table. The old table has
    not bound it since the move (:func:`homes`); this takes what is left of it there (what was lowered, what its
    sandbox was built with, its routines, what a restart of it took), with a line in that table's log saying it left
    and for where, so nothing of it comes back if the person ever returns. Nothing is carried to the new household:
    its admin starts from the agent's definition. Returns what was lowered there, ``{cell: level}`` (empty when it
    had nothing). ``old_hid`` and ``new_hid`` are the person's households before and after, as the households file
    has them (none: the first household's table, where the cells of an agent of no household are kept).
    :class:`Unreadable` when the old table cannot be read (nothing is written on it)."""
    old_hid, new_hid = str(old_hid or FIRST), str(new_hid or FIRST)
    if old_hid == new_hid or not _NAME.match(agent or "") or not _HID.match(old_hid):
        return {}
    with locked(env, old_hid):
        data = load(env, old_hid, strict=True)
        had = dict((data.get("agents") or {}).get(agent) or {})
        parts = [k for k in ("agents", "sandbox", "routines") if agent in (data.get(k) or {})]
        took = [e for e in data.get("took") or [] if e.get("agent") != agent]
        if not parts and len(took) == len(data.get("took") or []):
            return {}
        for k in parts:
            data[k] = {n: c for n, c in data[k].items() if n != agent}
        data["took"] = took
        data["log"] = (list(data.get("log") or []) + [{
            "at": int(time.time() if now is None else now), "by": str(by or ""), "agent": agent, "cell": "",
            "from": "", "to": "", "left": new_hid, "had": had}])[-LOG_KEEP:]
        save(env, old_hid, data)
    return had
