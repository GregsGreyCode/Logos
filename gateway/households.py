"""Households (F50, decision D7): who belongs to which household on this Logos.

A household is a group of people with its own household agent, its own shared calendars and lists,
and walls: nobody outside a household sees its calendars (docs/households.md). One Logos can hold
several. This module is the data model; it reads and writes one small file and never touches Docker.

The file is ``<people dir>/households.json`` (0600, beside the people the dashboard added)::

    {"version": 1,
     "households": [{"id": "household", "name": "Household", "agent": "household", "addons": {}},
                    {"id": "rivers", "name": "The Rivers", "agent": null, "addons": {}, "admins": ["sam"]}],
     "people": {"sam": "rivers", "alex": ""}}

``admins`` (optional): the household admins of that household, made so by whoever manages Logos
(docs/roles.md). A household without it has none listed; whoever manages Logos is one of every household's.

``people`` holds only what an admin chose: ``"" `` is "in no household". Everyone else is placed by
the rule that was there before households existed: the owners of a household agent belong to that
agent's household. So an install that never had the file (every install before F50) is exactly one
household, the first, made of the household agent's owners, and nothing changes for it until an admin
acts. With no file and no household agent at all there are no walls (``homes`` is None: everyone).

A file that is there and cannot be read (a slip in a hand edit) is not "no file" (7 Dec): the walls stand with nobody
inside any household, and every change is refused until it is mended (:func:`read`, :data:`BROKEN_WHY`).
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional

#: The first household's id. It owns the calendars that were there before (``/household/...``) and the
#: agent called ``household``; its id never changes, so the paths stay as they are.
FIRST = "household"
FIRST_NAME = "Household"
#: The household the house speaker (and its wake words) belongs to unless configured otherwise (:func:`speaker_config`):
#: the first, the only one with the voice add-on for now.
SPEAKER_HOUSEHOLD = FIRST
SPEAKER_ENV = "LOGOS_SPEAKER_HOUSEHOLD"
ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,20}$")
MAX_NAME = 40
MAX_HOUSEHOLDS = 20

#: Add-ons (phase 4): optional features, switched on or off for each household. What each one means
#: is in docs/households.md. A household made before add-ons existed has them all as they were.
ADDONS = {
    "house": "Home Assistant: lights and scenes",
    "lists": "Shared lists",
    "voice": "House speaker and voice",
    "email": "Email for its people's agents",
    "drafts": "Calendar drafts from email",
    "widgets": "Home widgets",
}
#: What the first household has with no choice made: everything it had before.
FIRST_ADDONS = {k: True for k in ADDONS}
#: What a new household starts with: Lists (prepared until Home Assistant is on), email and drafts, widgets.
NEW_ADDONS = {"house": False, "lists": True, "voice": False, "email": True, "drafts": True, "widgets": True}


class HouseholdError(Exception):
    """Something an admin asked for that cannot be done; the message is for them."""


# ── the file ─────────────────────────────────────────────────────────────────────────────────

def _people_dir(env: Mapping[str, str]) -> Path:
    """As gateway/agent_runtime.people_dir (kept here too: the CLI loads these files by path)."""
    if env.get("LOGOS_PEOPLE_DIR"):
        return Path(env["LOGOS_PEOPLE_DIR"])
    return Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos") / "people"


def path(env: Mapping[str, str]) -> Path:
    return _people_dir(env) / "households.json"


#: What a households file that is there but cannot be read counts as (7 Dec): walls with nobody inside any. Before,
#: it counted as no file at all, so the walls fell (everyone saw everyone, or only the first household was left) and
#: the next change an admin made wrote that over the file: every household, admin and placement lost for good.
BROKEN_WHY = ("The households file cannot be read, so nothing was changed and nobody sees across households until it "
              "is put right: mend {path} by hand, or put back the copy kept beside it ({bak}).")
_warned: Dict[str, float] = {}


def _load(env: Mapping[str, str]) -> tuple:
    """``("none", None)`` with no file, ``("ok", data)``, or ``("broken", None)``: there, and not what it should be."""
    p = path(env)
    try:
        text = p.read_text()
    except FileNotFoundError:
        return "none", None
    except (OSError, ValueError):                   # no leave to read it, or not text
        return "broken", None
    try:
        data = json.loads(text)
    except ValueError:
        return "broken", None
    if not isinstance(data, dict) or not isinstance(data.get("households"), list):
        return "broken", None
    data.setdefault("people", {})
    return "ok", data


def broken(env: Mapping[str, str]) -> bool:
    """The file is there and cannot be read (:data:`BROKEN_WHY`)."""
    return _load(env)[0] == "broken"


def broken_why(env: Mapping[str, str]) -> str:
    p = path(env)
    return BROKEN_WHY.format(path=p, bak=p.with_suffix(".json.bak").name)


def read(env: Mapping[str, str]) -> Optional[dict]:
    """The file as saved, or None when there is none. One that is there and cannot be read is households with nobody
    in any (``{"households": [], "people": {}, "broken": True}``): the walls stand, and nothing writes over it
    (:func:`materialise`, :func:`write`)."""
    state, data = _load(env)
    if state != "broken":
        return data
    p = path(env)
    try:
        stamp = p.stat().st_mtime
    except OSError:
        stamp = 0.0
    if _warned.get(str(p)) != stamp:                # said once for each state of the file, not at every read
        _warned[str(p)] = stamp
        import logging
        logging.getLogger(__name__).error("households: %s cannot be read; nobody sees across households until it is mended", p)
    return {"households": [], "people": {}, "broken": True}


def write(env: Mapping[str, str], data: Mapping[str, Any]) -> None:
    """Save the file, keeping the one before as ``households.json.bak``. Refused while the file there cannot be
    read: a change is made on what was read, and nothing was."""
    if data.get("broken") or broken(env):
        raise HouseholdError(broken_why(env))
    p = path(env)
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = p.with_suffix(".tmp")
    old = os.umask(0o077)
    try:
        tmp.write_text(json.dumps({"version": 1, **data}, indent=1, sort_keys=True, ensure_ascii=False))
        if p.exists():
            bak = p.with_suffix(".json.bak")
            bak_tmp = p.with_suffix(".bak.tmp")
            bak_tmp.write_bytes(p.read_bytes())
            os.chmod(bak_tmp, 0o600)
            os.replace(bak_tmp, bak)
    finally:
        os.umask(old)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


@contextlib.contextmanager
def locked(env: Mapping[str, str]) -> Iterator[None]:
    """One writer of the file at a time (7 Dec): held around every read-change-write of it, across threads and
    processes (the dashboard, `logos-agent`), on ``households.lock`` beside it. A change read the file, worked, and
    wrote it whole, so two at once lost one: setting up a household agent held what it had read through its slow
    steps and put a move or a rename made meanwhile back as it was. Read the file again inside; never hold it over
    anything slow (a call to the chat or the calendar server); not to be taken twice by the same caller."""
    p = path(env).with_suffix(".lock")
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


# ── who is where ─────────────────────────────────────────────────────────────────────────────

def agent_home(agent: Mapping[str, Any]) -> Optional[str]:
    """The household a household agent serves: ``household_id`` in its definition, else the first."""
    if agent.get("role") != "household":
        return None
    return str(agent.get("household_id") or FIRST)


def _owners(agent: Mapping[str, Any]) -> List[str]:
    owners = agent.get("owners")
    return [str(o).lower() for o in owners] if isinstance(owners, list) else []


def household_agents(agents: Mapping[str, Mapping[str, Any]]) -> Dict[str, str]:
    """``{household id: agent name}`` for the household agents defined here (the first one of each)."""
    out: Dict[str, str] = {}
    for name in sorted(agents, key=lambda n: (n != FIRST, n)):
        hid = agent_home(agents[name])
        if hid and hid not in out:
            out[hid] = name
    return out


def implicit(agents: Mapping[str, Mapping[str, Any]]) -> Optional[dict]:
    """What an install without the file is: one household around the household agent, or None (no agent)."""
    by = household_agents(agents)
    if FIRST not in by:
        return None
    return {"households": [{"id": FIRST, "name": FIRST_NAME, "agent": by[FIRST], "addons": dict(FIRST_ADDONS)}],
            "people": {}}


def current(env: Mapping[str, str], agents: Mapping[str, Mapping[str, Any]]) -> Optional[dict]:
    """The households in force: the file, else the implicit one, else None (no walls)."""
    return read(env) or implicit(agents)


def homes_of(data: Optional[Mapping[str, Any]], agents: Mapping[str, Mapping[str, Any]]) -> Optional[Dict[str, str]]:
    """``{person: household id}``: what an admin chose, else the owners of a household agent go with it.
    People in no household are left out. None: no households at all (everyone sees everyone, as before)."""
    if data is None:
        return None
    ids = {h["id"] for h in data.get("households") or [] if isinstance(h, dict) and h.get("id")}
    out: Dict[str, str] = {}
    for name in sorted(agents, key=lambda n: (n != FIRST, n)):     # the first household's agent first
        hid = agent_home(agents[name])
        if hid in ids:
            for o in _owners(agents[name]):
                out.setdefault(o, hid)
    for person, hid in (data.get("people") or {}).items():
        person = str(person).lower()
        if hid in ids:
            out[person] = hid
        else:                                        # "" (no household), or one that was deleted
            out.pop(person, None)
    return out


def homes(env: Mapping[str, str], agents: Mapping[str, Mapping[str, Any]]) -> Optional[Dict[str, str]]:
    return homes_of(current(env, agents), agents)


def members(homes_map: Optional[Mapping[str, str]], hid: str) -> List[str]:
    return sorted(p for p, h in (homes_map or {}).items() if h == hid)


def agent_household(agent: Optional[Mapping[str, Any]], homes_map: Optional[Mapping[str, str]]) -> Optional[str]:
    """The household an agent belongs to, for deciding who may manage it: a household agent's own; a person's agent's
    owners' household when they are all in the same one. None: an agent of no household, of people in different
    households, or shared with everyone (only whoever manages Logos manages those). Stricter than the table an agent's
    cells are kept in (permissions.agent_household): nothing falls back to the first household here."""
    if not agent:
        return None
    hid = agent_home(agent)
    if hid:
        return hid
    owners = _owners(agent)
    if not owners or homes_map is None:
        return None
    hs = {homes_map.get(o) for o in owners}
    return hs.pop() if len(hs) == 1 and None not in hs else None


class Where:
    """Which household a person or an agent is in, worked out once (blocking: from loaded agents)."""

    def __init__(self, env: Mapping[str, str], agents: Mapping[str, Mapping[str, Any]]):
        self.agents = agents
        self.homes = homes(env, agents)

    def person(self, username: Any) -> Optional[str]:
        return None if self.homes is None else self.homes.get(str(username or "").lower())

    def agent(self, name: Any) -> Optional[str]:
        return agent_household(self.agents.get(str(name or "")), self.homes)


# ── household admins (docs/roles.md) ─────────────────────────────────────────────────────────

def admins_of(data: Optional[Mapping[str, Any]], hid: str) -> List[str]:
    """The household admins a household has (stored with it: ``admins``). Whoever manages Logos is one of every
    household's too, without being listed; a file from before household admins has none listed."""
    for h in (data or {}).get("households") or []:
        if isinstance(h, dict) and h.get("id") == hid:
            return sorted({str(u).lower() for u in h.get("admins") or [] if isinstance(u, str) and u})
    return []


def admin_households(data: Optional[Mapping[str, Any]], username: Any) -> List[str]:
    """The households this person is listed as a household admin of."""
    me = str(username or "").lower()
    if not me:
        return []
    return [str(h["id"]) for h in (data or {}).get("households") or []
            if isinstance(h, dict) and h.get("id") and me in admins_of(data, h["id"])]


def set_admin(data: dict, hid: str, username: str, on: bool, homes_map: Optional[Mapping[str, str]]) -> List[str]:
    """Make a person a household admin of their household, or no longer. Only someone in that household."""
    h = find(data, hid)
    username = str(username or "").lower()
    now = set(admins_of(data, hid))
    if on:
        if (homes_map or {}).get(username) != hid:
            raise HouseholdError("Only someone in this household can be its household admin.")
        now.add(username)
    else:
        now.discard(username)
    h["admins"] = sorted(now)
    return h["admins"]


#: Home Assistant's settings on this machine (as gateway/house_host.py config_dir and SETTINGS_FILE: this module is also
#: loaded by path, without the package).
HA_SETTINGS = "home-assistant"
NO_HA = "Home Assistant is not set up on this Logos: docs/house.md."


def ha_ready(env: Mapping[str, str]) -> bool:
    """Whether this machine has Home Assistant set up at all (~/.config/logos/home-assistant)."""
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or Path.home()) / ".config")
    return (Path(base) / "logos" / HA_SETTINGS).exists()


def addons_of(data: Optional[Mapping[str, Any]], hid: str, env: Optional[Mapping[str, str]] = None) -> Dict[str, bool]:
    """The add-ons a household has; with no households at all, everything (as before F50). ``env``: the add-ons in
    force on this machine: Home Assistant counts as off while it is not set up here (12 Dec: a clean install without it
    showed it on, and Home a Lights card no agent could work), so the lists are then kept by Logos (prepared). Without
    ``env``: as chosen (what is saved)."""
    if data is None:
        out = dict(FIRST_ADDONS)
    else:
        out = {k: False for k in ADDONS}
        for h in data.get("households") or []:
            if h.get("id") == hid:
                base = FIRST_ADDONS if hid == FIRST else NEW_ADDONS
                out = {k: bool((h.get("addons") or {}).get(k, base[k])) for k in ADDONS}
                break
    if env is not None and out.get("house") and not ha_ready(env):
        out["house"] = False
    return out


def addon_on(env: Mapping[str, str], agents: Mapping[str, Mapping[str, Any]], hid: Optional[str], addon: str) -> bool:
    """Whether a household has an add-on. A person in no household (``hid`` None) has none of the shared
    ones, except where no households exist at all."""
    data = current(env, agents)
    if data is None:
        return True
    if not hid:
        return False
    return addons_of(data, hid, env).get(addon, False)


def lists_mode(addons: Mapping[str, bool]) -> str:
    """Lists without Home Assistant are kept "prepared" (the default for a new household): Logos keeps them itself until
    Home Assistant is switched on for the household. ``off``, ``prepared`` or ``live``."""
    if not addons.get("lists"):
        return "off"
    return "live" if addons.get("house") else "prepared"


# ── changes an admin makes ───────────────────────────────────────────────────────────────────

def materialise(env: Mapping[str, str], agents: Mapping[str, Mapping[str, Any]],
                people: Iterable[str] = ()) -> dict:
    """The file's content, made from what is in force when there is no file yet. With no household agent
    either, everyone becomes a member of the first household, so the first change keeps what they saw."""
    data = read(env)
    if data is not None and data.get("broken"):
        raise HouseholdError(broken_why(env))
    if data is not None:
        return data
    data = implicit(agents)
    if data is None:
        data = {"households": [{"id": FIRST, "name": FIRST_NAME, "agent": None, "addons": dict(FIRST_ADDONS)}],
                "people": {str(p).lower(): FIRST for p in people}}
    return data


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower().replace("’", "").replace("'", "")).strip("-")
    s = re.sub(r"^(the-)", "", s)
    if not s or not s[0].isalpha():
        s = "h-" + s
    return s[:20].strip("-")


def clean_name(name: Any) -> str:
    name = " ".join(str(name or "").split())
    if not name or len(name) > MAX_NAME or any(c in name for c in "<>"):
        raise HouseholdError(f"Give it a name (up to {MAX_NAME} characters).")
    return name


def create(data: dict, name: Any, taken: Iterable[str] = ()) -> str:
    """Add an empty household called ``name``; returns its id. ``taken``: names already used by people or
    agents (a household's agent is later called ``household-<id>``)."""
    name = clean_name(name)
    hs = data.setdefault("households", [])
    if len(hs) >= MAX_HOUSEHOLDS:
        raise HouseholdError(f"{MAX_HOUSEHOLDS} households at most.")
    if any(h.get("name", "").casefold() == name.casefold() for h in hs):
        raise HouseholdError(f"There is already a household called {name}.")
    base = _slug(name)
    if len(base) < 2:
        base = "home"
    used = {h.get("id") for h in hs} | {str(t) for t in taken}
    hid, n = base, 2
    while hid in used or hid == FIRST or f"household-{hid}" in used:
        hid = f"{base[:17]}-{n}"
        n += 1
    if not ID_RE.match(hid):
        raise HouseholdError("That name cannot be used; try another.")
    hs.append({"id": hid, "name": name, "agent": None, "addons": dict(NEW_ADDONS), "created_at": int(time.time())})
    return hid


def find(data: Mapping[str, Any], hid: str) -> dict:
    for h in data.get("households") or []:
        if h.get("id") == hid:
            return h
    raise HouseholdError("There is no such household.")


def rename(data: dict, hid: str, name: Any) -> None:
    name = clean_name(name)
    if any(h.get("name", "").casefold() == name.casefold() and h.get("id") != hid for h in data.get("households") or []):
        raise HouseholdError(f"There is already a household called {name}.")
    find(data, hid)["name"] = name


def move(data: dict, username: str, hid: str) -> None:
    """Put a person in a household (``hid`` "" for none). It is recorded even when the household agent's
    owners would place them there anyway, so it holds if that agent changes."""
    if hid:
        find(data, hid)
    username = str(username).lower()
    data.setdefault("people", {})[username] = hid
    for h in data.get("households") or []:          # a household admin of the household they leave no longer is
        if isinstance(h, dict) and h.get("id") != hid and username in (h.get("admins") or []):
            h["admins"] = [u for u in h["admins"] if u != username]


def forget(data: dict, username: str) -> bool:
    """Take someone who is gone for good out of the file: where an admin placed them, and every household's
    admins (gateway/people.py purge_due). True when anything was there."""
    username = str(username or "").lower()
    was = False
    people = data.get("people") or {}
    for key in [p for p in people if str(p).lower() == username]:
        del people[key]
        was = True
    for h in data.get("households") or []:
        if isinstance(h, dict) and any(str(u).lower() == username for u in h.get("admins") or []):
            h["admins"] = [u for u in h["admins"] if str(u).lower() != username]
            was = True
    return was


def set_addons(data: dict, hid: str, changes: Mapping[str, Any], env: Optional[Mapping[str, str]] = None) -> Dict[str, bool]:
    """Change a household's add-ons. One it cannot have (:func:`blocked`) cannot be turned on; it can be turned off.
    ``env``: where the speaker's household is configured (none: the first household's, as before)."""
    h = find(data, hid)
    unknown = set(changes) - set(ADDONS)
    if unknown:
        raise HouseholdError("Unknown add-on: " + ", ".join(sorted(unknown)))
    for k, why in blocked(data, hid, env).items():
        if changes.get(k):
            raise HouseholdError(why)
    now = addons_of(data, hid)
    now.update({k: bool(v) for k, v in changes.items()})
    h["addons"] = now
    return now


def remove(data: dict, hid: str, homes_map: Optional[Mapping[str, str]]) -> None:
    """Delete an empty household without an agent. The first one stays."""
    h = find(data, hid)
    if hid == FIRST:
        raise HouseholdError("The first household stays.")
    if h.get("agent"):
        raise HouseholdError("It has a household agent; remove the agent first.")
    if members(homes_map, hid):
        raise HouseholdError("Move its people to another household first.")
    data["households"] = [x for x in data["households"] if x.get("id") != hid]
    data["people"] = {p: v for p, v in (data.get("people") or {}).items() if v != hid}


def person_matrix_ids(env: Mapping[str, str]) -> Dict[str, str]:
    """``{username: chat id}`` of the people added from the dashboard (their agents' definitions say it)."""
    import yaml
    folder = _people_dir(env) / "agents"
    out: Dict[str, str] = {}
    for p in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
        if p.stem.endswith(".local"):
            continue
        try:
            person = (yaml.safe_load(p.read_text()) or {}).get("person") or {}
        except Exception:
            continue
        if isinstance(person, dict) and person.get("username") and person.get("matrix_id"):
            out[str(person["username"]).lower()] = str(person["matrix_id"])
    return out


def _matrix_settings(env: Mapping[str, str]) -> Path:
    """As gateway/matrix_host.settings_file (kept here too: the CLI loads these files by path)."""
    if env.get("LOGOS_MATRIX_ENV"):
        return Path(env["LOGOS_MATRIX_ENV"])
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or os.path.expanduser("~")) / ".config")
    return Path(base) / "logos" / "matrix.env"


def matrix_id_of(env: Mapping[str, str]) -> Callable[[str], Optional[str]]:
    """``username -> @username:server``, the chat id of someone set up by hand (as gateway/matrix_host.user_id: from
    the chat server's settings file, without asking the server). None for everyone when there is no chat server set
    up here, or its file cannot be read."""
    server = ""
    try:
        for line in _matrix_settings(env).read_text().splitlines():
            if line.startswith("MATRIX_SERVER_NAME="):
                server = line.split("=", 1)[1].strip()
    except (OSError, ValueError):
        server = ""
    return (lambda username: f"@{str(username).lower()}:{server}") if server else (lambda username: None)


def chat_ids(env: Mapping[str, str], matrix_id: Optional[Callable[[str], Optional[str]]] = None
             ) -> Callable[[str], List[str]]:
    """``username -> the chat ids they may have``, the surest first: the one their agent's definition says (people
    added from the dashboard), then the one their username makes (people set up by hand). ``matrix_id``: instead of
    :func:`matrix_id_of` (tests; a caller that has the chat server at hand)."""
    said = person_matrix_ids(env)
    made = matrix_id or matrix_id_of(env)

    def of(username: str) -> List[str]:
        username = str(username).lower()
        try:
            guess = made(username)
        except Exception:                   # the chat server's settings could not be asked: only what is written
            guess = None
        return [str(i) for i in dict.fromkeys([said.get(username), guess]) if i]
    return of


def _low(ids: Iterable[Any]) -> set:
    return {str(i).lower() for i in ids if i}


def fit_owners(agent: dict, env: Mapping[str, str],
               matrix_id: Optional[Callable[[str], Optional[str]]] = None) -> None:
    """A household agent belongs to its household's people (F50): someone an admin moved to another household
    (or out of all) stops being one of its owners, and someone moved into it becomes one, with their chat id
    and busy times where known. With no households file nothing changes.

    Their chat id (7 Dec): the one their agent's definition says, else ``@username:server``, so someone set up by
    hand is taken out of ``allowed_users`` too (before, only people added from the dashboard were: the others kept
    their chat with the agent of the household they had left). An id written by hand that is neither is not found
    and stays: :func:`chat_id_left` says so to whoever moved them."""
    data = read(env)
    hid = agent_home(agent)
    if data is None or data.get("broken") or not hid:       # a file that cannot be read moves nobody in or out
        return
    chosen = {str(p).lower(): h for p, h in (data.get("people") or {}).items()}
    owners = [str(o).lower() for o in agent.get("owners") or []]
    gone = [o for o in owners if o in chosen and chosen[o] != hid]
    joined = sorted(p for p, h in chosen.items() if h == hid and p not in owners)
    if not gone and not joined:
        return
    agent["owners"] = [o for o in owners if o not in gone] + joined
    ids = chat_ids(env, matrix_id)
    mx = agent.get("matrix")
    if isinstance(mx, dict):
        out = _low(i for g in gone for i in ids(g))
        allowed = [u for u in mx.get("allowed_users") or [] if str(u).lower() not in out]
        for p in joined:
            mine = ids(p)
            if mine and not _low(allowed) & _low(mine):
                allowed.append(mine[0])
        mx["allowed_users"] = allowed
    cal = agent.get("calendar")
    if isinstance(cal, dict) and isinstance(cal.get("free_busy"), dict):
        busy = {k: v for k, v in cal["free_busy"].items() if k not in gone}
        for p in joined:                    # someone without a calendar is left out by the calendar service
            busy.setdefault(p, p.capitalize())
        cal["free_busy"] = busy


def chat_id_left(agent: Mapping[str, Any], username: str, env: Mapping[str, str],
                 matrix_id: Optional[Callable[[str], Optional[str]]] = None) -> bool:
    """Whoever leaves this household agent's household may still be in its ``allowed_users`` under an id Logos
    cannot tell is theirs (one written by hand that is not ``@username:server``). ``agent``: as loaded while they
    were still one of its owners. True when none of the ids there is one of theirs, and one of them is nobody
    else's among its owners either: that one may be theirs, and only a person can say."""
    mx = agent.get("matrix")
    if not isinstance(mx, dict) or not mx.get("enabled", True):
        return False
    username = str(username).lower()
    allowed = _low(mx.get("allowed_users") or [])
    ids = chat_ids(env, matrix_id)
    if not allowed or allowed & _low(ids(username)):
        return False
    others = _low(i for o in _owners(agent) if o != username for i in ids(o))
    return bool(allowed - others)


def definition_file(agent_name_: str, env: Mapping[str, str]) -> str:
    """Where a household agent's ``allowed_users`` are written, to name to an admin: its own definition when Logos
    wrote it (outside the repo), else the untracked file beside the one in the repo."""
    own = _people_dir(env) / "agents" / f"{agent_name_}.yaml"
    return str(own) if own.exists() else f"agents/{agent_name_}.local.yaml"


#: Add-ons only one household can have for now: Home Assistant (the first household's) and the house speaker (the
#: household it belongs to: :func:`speaker_home`, the first unless configured otherwise).
FIRST_ONLY = {"house": "Needs its own Home Assistant: not possible yet for another household.",
              "voice": "Needs its own speaker: not possible yet for another household."}


def speaker_home(data: Optional[Mapping[str, Any]], env: Optional[Mapping[str, str]] = None) -> str:
    """The household the house speaker belongs to, for its add-on: the one configured (``LOGOS_SPEAKER_HOUSEHOLD``,
    else ``"speaker"`` in ``data``, the households file), when that household exists; else the first."""
    ids = {h.get("id") for h in (data or {}).get("households") or [] if isinstance(h, dict)} if data else {FIRST}
    for raw in ((env or {}).get(SPEAKER_ENV), (data or {}).get("speaker")):
        hid = str(raw or "").strip()
        if hid and ID_RE.match(hid) and hid in ids:
            return hid
    return FIRST


def blocked(data: Optional[Mapping[str, Any]], hid: str, env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """The add-ons this household cannot turn on, with why: Home Assistant for any but the first, the speaker for any
    but the one the speaker belongs to (:func:`speaker_home`)."""
    out = {}
    if hid != FIRST:
        out["house"] = FIRST_ONLY["house"]
    elif env is not None and not ha_ready(env):
        out["house"] = NO_HA
    if hid != speaker_home(data, env):
        out["voice"] = FIRST_ONLY["voice"] if speaker_home(data, env) == FIRST else \
            "The house speaker belongs to another household."
    return out


def person_home(data: Mapping[str, Any], username: str, first_owners: Iterable[str]) -> Optional[str]:
    """A person's household without loading every agent (``first_owners``: the first household agent's owners as
    written): an admin's choice, else the first household for its agent's owners, else none."""
    chosen = {str(p).lower(): h for p, h in (data.get("people") or {}).items()}
    if username in chosen:
        return chosen[username] or None
    return FIRST if username in {str(o).lower() for o in first_owners} else None


def apply_addons(agent: dict, env: Mapping[str, str], first_owners=lambda: ()) -> None:
    """Switch off in a loaded definition what its household's add-ons leave out (F50 phase 4), so every part that
    reads definitions follows them: Home Assistant (lights, lists), the lists alone, the speaker, email, drafts.
    With no households file, or for an agent of no household, nothing changes."""
    data = read(env)
    if data is None or data.get("broken"):      # a file that cannot be read switches nothing off in a definition
        return
    hid = agent_home(agent)
    if hid is None:
        owners = _owners(agent)
        if len(owners) != 1:
            return
        hid = person_home(data, owners[0], first_owners())
    if not hid:
        return
    on = addons_of(data, hid, env)
    house = agent.get("house")
    if isinstance(house, dict):
        if not on["house"]:
            house["enabled"] = False
        elif not on["lists"]:
            house["domains"] = [d for d in house.get("domains") or [] if d != "todo"]
    if not on["voice"]:
        for k in ("speaker_name", "speaker_wake", "speaker_voice"):
            agent.pop(k, None)
    mail = agent.get("mail")
    if isinstance(mail, dict):
        if not on["email"]:
            mail["enabled"] = False
        if not on["drafts"]:
            mail["calendar"] = False


def agent_name(hid: str) -> str:
    """The household agent of a household: ``household`` for the first, ``household-<id>`` for the others."""
    return FIRST if hid == FIRST else f"household-{hid}"


def shared_dir(hid: Optional[str]) -> str:
    """Where a household's shared calendars live in the calendar server: ``household`` for the first
    (where they always were), ``household-<id>`` for the others."""
    return FIRST if not hid or hid == FIRST else f"household-{hid}"


# ── the house speaker's household ────────────────────────────────────────────────────────────

def speaker_config(env: Mapping[str, str]) -> Optional[str]:
    """The household the house speaker was explicitly given to: ``LOGOS_SPEAKER_HOUSEHOLD`` in the environment, else
    ``"speaker": "<id>"`` in the households file. Only a household that exists (or, with no file, the first). None:
    not configured, so the speaker goes with the agent that answers it (gateway/speaker_button.speaker_household),
    which is the first household on every install from before."""
    data = read(env)
    ids = {h.get("id") for h in (data or {}).get("households") or [] if isinstance(h, dict)} if data else {FIRST}
    for raw in (env.get(SPEAKER_ENV), (data or {}).get("speaker")):
        hid = str(raw or "").strip()
        if hid and ID_RE.match(hid) and hid in ids:
            return hid
    return None


def household_name(data: Optional[Mapping[str, Any]], hid: Optional[str]) -> str:
    """A household's name as people see it ("" for none)."""
    if not hid:
        return ""
    for h in (data or {}).get("households") or []:
        if isinstance(h, dict) and h.get("id") == hid:
            return str(h.get("name") or hid)
    return FIRST_NAME if hid == FIRST else hid
