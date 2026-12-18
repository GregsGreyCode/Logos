"""Adding and removing people from the dashboard (backlog F38, docs/people.md).

What used to be done by hand for each new person (a dashboard account, ``agents/<name>.yaml`` and its
``.local.yaml``, ``scripts/logos-agent up``, a Matrix account, ``scripts/logos-calendar add-person``, the
household agent's owners) is one flow, People › Add a person:

1. An admin invites them (:func:`check_new_person`, :func:`new_token`): an account is made in the
   ``pending`` state (it cannot sign in) and a one-time link with a secret is shown to the admin once.
   Only the secret's SHA-256 is kept.
2. The person opens the link and chooses their password (:func:`accept_accounts`): their account
   becomes active, and the same password makes their chat (Matrix) and calendar accounts. The password
   is used there and then and never kept anywhere but as the usual hashes.
3. In the background (:meth:`People.set_up_agent`): their agent's definition is written from the
   template (:func:`template`) into a folder outside the repo (the repo is public; the definition names
   a person), its chat account and a direct chat with the person are made, it is started, and the
   household agent is restarted so it knows them.

Removing someone (:meth:`People.remove`) stops their agent, keeps a backup of its two volumes (brain and
home) in the graveyard for 30 days, restorable from their page (:meth:`People.restore`), after which it
is deleted for good (:meth:`People.purge_due`).

Everything that touches Docker, OpenShell, Matrix or the calendar goes through the injected runtime and
hosts, so tests use fakes.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import io
import json
import logging
import os
import re
import secrets
import shutil
import tarfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

import yaml

from gateway.auth.password import MIN_PASSWORD_LENGTH

#: A person's username: also their agent's name, their sandbox, volumes, chat and calendar names.
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
#: Names that are something else already (accounts of the servers, roles, test agents).
RESERVED = frozenset({"household", "admin", "root", "system", "logos", "logos-admin", "logos-service", "bench",
                      "bench-peer", "dev", "test", "everyone", "shared", "conduit", "continuwuity", "person"})
INVITE_DAYS = (1, 3, 7, 14)
DEFAULT_INVITE_DAYS = 7
GRAVE_DAYS = 30
MIN_PASSWORD = MIN_PASSWORD_LENGTH          # one number for every password (gateway/auth/password.py)
MAX_PASSWORD = 256
HELPER = "alpine:3"
SANDBOX_UID = "10000:10000"
#: Actions shown in the People screen's list of admin actions ("setup_wipe": the old Start again button, gone
#: 4 Dec; its rows stay readable). Household admin and household moves are role changes too.
AUDIT_ACTIONS = ("person_invited", "invite_renewed", "invite_cancelled", "invite_accepted", "person_setup",
                 "person_removed", "person_restored", "person_deleted", "create_user", "update_user",
                 "admin_set_password", "person_role_set", "household_admin_set", "household_admin_unset",
                 "household_member_moved", "password_reset_link", "password_reset_done", "setup_wipe",
                 "passkey_added", "passkey_removed",        # fingerprint sign-in, by the person themselves (5 Dec)
                 # an agent file brought into their agent, and the agent put back as it was (10 Dec, agent_import_api.py)
                 "agent_import_started", "agent_import_done", "agent_import_failed", "agent_import_put_back_started",
                 "agent_import_put_back_done", "agent_import_put_back_failed", "agent_import_copy_deleted",
                 # their agent as a file to take along (7 Dec, agent_export_api.py)
                 "agent_export_started", "agent_export_downloaded", "agent_export_deleted",
                 "app_lock_on", "app_lock_off",
                 "app_lock_pin_set", "app_lock_pin_removed", "app_lock_pin_locked_out")             # and their app lock on a device (gateway/auth/app_lock.py)

STEP_LABELS = {
    "account": "Account",
    "chat": "Chat account (the Logos chat)",
    "calendar": "Calendar",
    "definition": "Their agent's definition",
    "room": "A chat with their agent",
    "agent": "Their agent",
    "household": "Household agent",
}

logger = logging.getLogger(__name__)


class PeopleError(Exception):
    """Something a person should be told, in words."""


# ── small pure helpers ──────────────────────────────────────────────────────────────────────────

def new_token() -> str:
    """The secret in an invitation link: 256 bits."""
    return secrets.token_urlsafe(32)


def hash_token(raw: str) -> str:
    return hashlib.sha256((raw or "").encode()).hexdigest()


def slug(display_name: str) -> str:
    """"Anne-Marie Dupré" -> "anne-marie": a username suggestion (the admin can change it)."""
    import unicodedata
    plain = unicodedata.normalize("NFKD", display_name or "").encode("ascii", "ignore").decode().lower()
    first = plain.strip().split(" ")[0] if plain.strip() else ""
    out = re.sub(r"[^a-z0-9-]+", "-", first).strip("-")
    return re.sub(r"^[^a-z]+", "", out)[:31]


def password_problem(password: str) -> Optional[str]:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        return f"Choose a password of at least {MIN_PASSWORD} characters."
    if len(password) > MAX_PASSWORD:
        return "That password is too long."
    if password.strip() != password or not password.strip():
        return "A password cannot start or end with a space."
    return None


def check_new_person(username: str, display_name: str, email: str, runtime: Any, auth_db: Any,
                     graveyard: Optional["Graveyard"] = None) -> Optional[str]:
    """Why this person cannot be added under this name, or None."""
    if not display_name or len(display_name) > 60 or any(c in display_name for c in "\n\r\t<>"):
        return "Give their name (up to 60 characters)."
    if not NAME_RE.match(username or ""):
        return "A username is 2 to 31 lowercase letters, digits or dashes, starting with a letter."
    # household-*: the agents of the other households (F50, gateway/households.py agent_name).
    if username in RESERVED or username.endswith("-agent") or username.startswith(("logos", "household-")):
        return f"“{username}” is kept for Logos itself. Choose another username."
    if email and (len(email) > 254 or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email)):
        return "That email address does not look right."
    if auth_db.get_user_by_username(username):
        return f"Someone already signs in as “{username}”."
    if email and auth_db.get_user_by_email(email):
        return "Someone already has that email address."
    if runtime is not None:
        if username in runtime.defined():
            return f"There is already an agent called “{username}”."
        home, brain = f"logos-home-{username}", f"logos-brain-{username}"
        for vol in (home, brain):
            if runtime.runner.run(["docker", "volume", "inspect", vol]).returncode == 0:
                return f"An earlier agent called “{username}” still has its storage here ({vol}). Choose another username."
    if graveyard is not None and graveyard.get(username):
        return f"“{username}” was removed recently and can still be restored from their page."
    return None


def placeholder_email(username: str) -> str:
    """Accounts need an email; someone added without one signs in with their username."""
    return f"{username}@people.logos.invalid"


def base_agent(runtime: Any) -> Dict[str, Any]:
    """The agent a new person's agent copies its model, image and timezone from: the household agent,
    else the first agent that belongs to a person."""
    names = runtime.defined()
    order = (["household"] if "household" in names else []) + [n for n in names if n != "household"]
    for n in order:
        try:
            a = runtime.load(n)
        except Exception:
            continue
        if a.get("role") in ("test",) or a.get("sandbox") is False or not a.get("model"):
            continue
        return a
    raise PeopleError("There is no agent to copy the model settings from (agents/household.yaml).")


def template(runtime: Any, username: str, display_name: str, options: Mapping[str, Any],
             matrix_id: str = "", today: Optional[str] = None) -> Dict[str, Any]:
    """A new person's agent, like the first people's (agents/<person>.yaml), without the parts that are
    one household's own (the house speaker, the lights).

    The Claude advisor starts off (5 Dec, the household admin's call): ``advisor: {enabled: false, person: <them>}``,
    so turning it on later is only ``enabled: true`` and ``scripts/logos-agent up <them>``. Once on, nothing is
    spent unless they approve each question, within the advisor's default monthly budget. Never ``admin``: that
    stays the one admin set by hand."""
    base = base_agent(runtime)
    model = {k: base["model"][k] for k in ("provider", "base_url", "default", "context_length",
                                           "load_context_length", "gateway", "vision") if k in base["model"]}
    calendar = bool(options.get("calendar"))
    agent: Dict[str, Any] = {
        "name": username,
        "display_name": f"{display_name}'s agent",
        "owners": [username],
        "person": {"username": username, "display_name": display_name, "household": bool(options.get("household")),
                   "matrix_id": matrix_id, "added": today or _dt.date.today().isoformat()},
        "image": base["image"],
        "soul": "souls/general/soul.md",
        "policy": base.get("policy") or "infra/agent-image/policy.yaml",
        "providers": [],
        "timezone": base.get("timezone") or "UTC",
        "noticeboard": True,
        "voice": True,
        "model": model,
        "budget": {"monthly_usd": float((base.get("budget") or {}).get("monthly_usd", 10))},
        "web": {"enabled": True},
        "advisor": {"enabled": False, "person": username},        # off until switched on (docs/people.md)
        "consolidation": {"enabled": True, "schedule": "15 2 * * *"},
        "digest": {"enabled": True, "schedule": "0 18 * * 0"},
        "session_reset": {"mode": "daily", "at_hour": 3},
    }
    if matrix_id:
        agent["matrix"] = {"enabled": True, "e2ee": "required", "verified_only": True, "allowed_users": [matrix_id]}
    if calendar:
        agent["calendar"] = {"enabled": True, "person": username}
        if matrix_id:
            agent["briefing"] = {"enabled": True, "weekdays": "0 7 * * 1-5", "weekends": "0 9 * * 0,6"}
    if options.get("email"):
        agent["mail"] = {"enabled": True, "person": username}
    return agent


HEADER = ("# Written by Logos (People › Add a person) for {name}. It names a person, so it lives here,\n"
          "# outside the repo. Change it here; `scripts/logos-agent up {agent}` applies it.\n")


def write_definition(runtime: Any, agent: Mapping[str, Any]) -> Path:
    """Write a definition into the private folder: the folder 0700, the file 0600, atomically."""
    from gateway.agent_runtime import private_agents_dir
    folder = private_agents_dir(runtime.env)
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    os.chmod(folder.parent, 0o700)
    path = folder / f"{agent['name']}.yaml"
    text = HEADER.format(name=agent.get("person", {}).get("display_name") or agent["name"], agent=agent["name"])
    text += yaml.safe_dump(dict(agent), sort_keys=False, allow_unicode=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)
    return path


def read_definition(path: Path) -> Dict[str, Any]:
    return yaml.safe_load(path.read_text()) or {}


def parse_env(text: str) -> Dict[str, str]:
    return dict(l.split("=", 1) for l in (text or "").splitlines() if "=" in l and not l.startswith("#"))


# ── who can see what ───────────────────────────────────────────────────────────────────────────

def _owners(agent: Mapping[str, Any]) -> Optional[List[str]]:
    owners = agent.get("owners")
    if owners is None:
        return None
    if isinstance(owners, str):
        owners = [owners]
    return [str(o).strip().lower() for o in owners if str(o).strip()]


def visibility(username: str, agents: Mapping[str, Mapping[str, Any]], names: Mapping[str, str],
               homes: Any = "agents") -> Dict[str, Any]:
    """For the person's page: which agents they use, what their own agent can reach, and who can see
    what is theirs, in a few lines (the whole of it, for the signed-in person: Settings › Who can see what,
    gateway/visibility_api.py). ``agents`` are the loaded definitions shown on the dashboard; ``names`` maps
    usernames to display names; ``homes`` ``{person: household}`` (gateway/households.py homes; None: no households,
    everyone together), by default from the agents alone."""
    from gateway import households as hh
    if homes == "agents":
        homes = hh.homes_of(hh.implicit(agents), agents)
    who = lambda u: names.get(u, u)                                     # noqa: E731
    uses, own, reach, seen, reach_rows = [], None, [], [], []
    mine = None if homes is None else homes.get(username)

    def together(p: str) -> bool:
        """In the same household as this person (the calendar walls: calendar_host.py, view-* links within one)."""
        return homes is None or (mine is not None and homes.get(p) == mine)
    cal_people = {p for p in {(a.get("calendar") or {}).get("person") for a in agents.values()} - {None} if together(p)}
    for n, a in sorted(agents.items()):
        owners = _owners(a)
        if owners is not None and username not in owners:
            continue
        others = sorted(who(o) for o in (owners or []) if o != username)
        uses.append({"name": n, "display_name": str(a.get("display_name") or n),
                     "shared_with": others if owners is not None else ["everyone"],
                     "household": a.get("role") == "household"})
        if own is None and owners == [username] and a.get("role") not in ("household", "test"):
            own = n
    if own:
        a = agents[own]
        cal = a.get("calendar") or {}
        # 4 Dec: as rows (area, what), for the page's table; ``reach`` keeps the same words as one line each.
        rows = []
        if (a.get("matrix") or {}).get("enabled"):
            rows.append(("Chats in Logos", "Only with the people it is set to answer"))
        if cal.get("enabled"):
            others = sorted(who(p) for p in cal_people if p != username)
            rows.append(("Calendars", ", ".join(["Their own and their household's (read and change)"]
                                               + ([f"{', '.join(others)} (read only)"] if others else []))))
        if (a.get("mail") or {}).get("enabled"):
            rows.append(("Email", "Their own, read only (once they connect it in Settings › Email)"))
        if (a.get("house") or {}).get("enabled"):
            rows.append(("Home", "The lights and the shared lists"))
        if (a.get("web") or {}).get("enabled"):
            rows.append(("Web search", "Through the web reader (private names are kept out)"))
        if a.get("noticeboard"):
            rows.append(("Other agents", "Messages to and from them (the noticeboard)"))
        rows.append(("Never", "Your home network, the internet directly, the other agents' brains"))
        reach_rows = [{"area": r[0], "what": r[1]} for r in rows]
        reach = [f"{r[0]}: {r[1][0].lower()}{r[1][1:]}" if r[0] not in ("Never",) else f"Not {r[1][0].lower()}{r[1][1:]}"
                 for r in rows]
        seen.append({"what": f"{a.get('display_name') or own}: its chats and its brain",
                     "who": [who(username)], "note": "Admins get no exception."})
        if cal.get("enabled") and cal.get("person") == username:
            # The people of their household read and change it on the Calendar screen; their phones read it, read only
            # (calendar_host.py rights: view-* is r, linked only within one household); nobody in another household.
            # An event ticked Private is only a "Busy" block to them, everywhere.
            people = sorted(who(p) for p in cal_people if p != username)
            seen.append({"what": "Their own calendar",
                         "who": [f"{', '.join(people)}: read and change" if people
                                 # 13 Dec (fresh install): "Their own calendar · No one else" read oddly.
                                 else f"{who(username)} only, not shared"],
                         "note": "Only the people of their household, never another household; a Private event shows them only as busy. Which agents read it: "
                                 "Settings › Who can see what."})
        if (a.get("mail") or {}).get("enabled"):
            seen.append({"what": "Their email", "who": [f"{a.get('display_name') or own} only"],
                         "note": "Nothing sends, moves or deletes mail."})
    for u in uses:
        if u["household"]:
            seen.append({"what": f"Their chats with {u['display_name']}",
                         "who": [who(username)], "note": "Everyone it belongs to sees its scheduled jobs and shared "
                                                         "room; each person sees only their own conversations."})
    return {"uses": uses, "own_agent": own, "reach": reach, "reach_rows": reach_rows, "seen_by": seen}


# ── the graveyard: what is left of someone removed, for 30 days ─────────────────────────────────

class Graveyard:
    """``<people dir>/graveyard/<name>/``: ``meta.json``, ``home.tar.gz``, ``brain.tar.gz``,
    ``definition.yaml`` and, when they had a calendar, ``calendar-account`` (their password hash).
    Everything is 0600 in 0700 folders."""

    def __init__(self, env: Mapping[str, str]):
        from gateway.agent_runtime import people_dir
        self.root = people_dir(env) / "graveyard"

    def _dir(self, name: str) -> Path:
        if not NAME_RE.match(name or ""):
            raise PeopleError("not a username")
        return self.root / name

    def make(self, name: str) -> Path:
        d = self._dir(name)
        d.mkdir(parents=True, exist_ok=True)
        for p in (self.root.parent, self.root, d):
            os.chmod(p, 0o700)
        return d

    def write(self, name: str, file: str, data: bytes) -> Dict[str, Any]:
        path = self.make(name) / file
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    def read(self, name: str, file: str) -> bytes:
        return (self._dir(name) / file).read_bytes()

    def has(self, name: str, file: str) -> bool:
        return (self._dir(name) / file).exists()

    def get(self, name: str) -> Optional[Dict[str, Any]]:
        try:
            return json.loads((self._dir(name) / "meta.json").read_text())
        except (OSError, ValueError, PeopleError):
            return None

    def list(self) -> List[Dict[str, Any]]:
        if not self.root.is_dir():
            return []
        out = [self.get(p.name) for p in sorted(self.root.iterdir()) if p.is_dir()]
        return [m for m in out if m]

    def forget(self, name: str) -> None:
        d = self._dir(name)
        if d.exists():
            shutil.rmtree(d)


def check_archive(data: bytes) -> int:
    """The number of entries in a .tar.gz, or PeopleError when it does not read back whole."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            return sum(1 for _ in t)
    except (tarfile.TarError, OSError, EOFError) as e:
        raise PeopleError(f"the backup does not read back: {e}")


# ── the work itself ───────────────────────────────────────────────────────────────────────────

Steps = List[Dict[str, str]]


def step(steps: Steps, sid: str, state: str, detail: str = "") -> Steps:
    """Set one step (ok, failed, skipped, running, waiting) in the list kept for the person's page."""
    for s in steps:
        if s["id"] == sid:
            s.update(state=state, detail=detail)
            return steps
    steps.append({"id": sid, "label": STEP_LABELS.get(sid, sid), "state": state, "detail": detail})
    return steps


class People:
    """The blocking work of the People flow. ``runtime`` is an AgentRuntime; ``matrix`` and ``calendar``
    are factories ``(runtime) -> host`` (MatrixHost, CalendarHost) so tests can pass fakes."""

    def __init__(self, runtime: Any, auth_db: Any, matrix: Optional[Callable] = None,
                 calendar: Optional[Callable] = None, now: Callable[[], float] = time.time,
                 log: Callable[[str], None] = lambda m: None):
        self.rt = runtime
        self.db = auth_db
        self._matrix = matrix
        self._calendar = calendar
        self.now = now
        self.log = log
        self.graveyard = Graveyard(runtime.env)

    def matrix(self):
        if self._matrix:
            return self._matrix(self.rt)
        from gateway.matrix_host import MatrixHost
        return MatrixHost(self.rt)

    def calendar(self):
        if self._calendar:
            return self._calendar(self.rt)
        from gateway.calendar_host import CalendarHost
        return CalendarHost(self.rt)

    def save(self, username: str, steps: Steps) -> None:
        self.db.set_people_setup(username, steps)

    # What this Logos can set up at all, for the Add a person form.
    def offers(self) -> Dict[str, Any]:
        out = {"chat": False, "calendar": False, "household": False, "email": True, "matrix_server": ""}
        try:
            out["matrix_server"] = self.matrix().settings()["MATRIX_SERVER_NAME"]
            out["chat"] = True
        except Exception:
            pass
        try:
            out["calendar"] = bool(self.calendar().running())
        except Exception:
            pass
        out["household"] = "household" in self.rt.defined()
        # F50: with more than one household, which one they join (Settings › Households).
        try:
            from gateway import households as hh
            data = hh.read(self.rt.env)
            if data and len(data.get("households") or []) > 1:
                out["households"] = [{"id": x["id"], "name": x.get("name") or x["id"]} for x in data["households"]]
        except Exception:
            pass
        return out

    # ── a chat account for someone who has none (12 Dec) ─────────────────────────────────────
    # The admin made on the first-run setup page, and anyone whose Logos came before its chat server, have a Logos
    # login but no chat (Matrix) account. They get one as an invited person does: their username, the same password.

    def chat_account(self, username: str) -> Dict[str, Any]:
        """``{"matrix_id", "exists"}`` for this person; ``exists`` is None when the chat server did not answer.
        Raises when this Logos has no chat server set up."""
        mx = self.matrix()
        mxid = mx.user_id(username)
        try:
            exists: Optional[bool] = not mx.available(username)
        except Exception:
            exists = None
        return {"matrix_id": mxid, "exists": exists}

    def make_chat_account(self, username: str, password: str, display_name: str = "") -> str:
        """Their chat account, with the password they gave. Returns its Matrix ID; raises (MatrixError) when the name
        is taken or the server refuses."""
        return self.matrix().register_person(username, password, display_name)

    # ── 2. the person accepts: accounts that need their password ─────────────────────────────

    def accept_accounts(self, username: str, display_name: str, password: str, options: Mapping[str, Any]) -> Steps:
        """Their chat and calendar accounts, with the password they just chose. Runs while they wait;
        the password is not kept. Returns the steps so far."""
        steps = self.db.get_people_setup(username) or []
        step(steps, "account", "ok", "Signed in for the first time")
        if options.get("chat"):
            try:
                mxid = self.matrix().register_person(username, password, display_name)
                step(steps, "chat", "ok", f"{mxid}, with the same password")
            except Exception as e:
                step(steps, "chat", "failed", _plain(e))
        else:
            step(steps, "chat", "skipped", "Not asked for")
        if options.get("calendar"):
            try:
                self.calendar().add_person(username, display_name, password=password)
                step(steps, "calendar", "ok", "Own calendar and Household, with the same password")
            except Exception as e:
                step(steps, "calendar", "failed", _plain(e))
        else:
            step(steps, "calendar", "skipped", "Not asked for")
        for sid in ("definition", "room", "agent", "household"):
            if not any(s["id"] == sid for s in steps):
                step(steps, sid, "waiting")
        self.save(username, steps)
        return steps

    # ── 3. in the background: their agent ──────────────────────────────────────────────────────

    def set_up_agent(self, username: str, display_name: str, options: Mapping[str, Any]) -> Steps:
        """Write the definition (when there is none yet), make the agent's chat with the person, start
        the agent, and restart the household agent when it is running. Safe to run again."""
        from gateway.agent_runtime import private_agents_dir
        steps = self.db.get_people_setup(username) or []
        chat_ok = any(s["id"] == "chat" and s["state"] == "ok" for s in steps)
        cal_ok = any(s["id"] == "calendar" and s["state"] == "ok" for s in steps)
        path = private_agents_dir(self.rt.env) / f"{username}.yaml"
        # F50: in another household they do not join the first household's agent, but their own household's.
        first = not options.get("household_id") or options.get("household_id") == "household"
        try:
            # Their place in that household before the definition, and on a second run too (7 Dec: when it failed,
            # the definition was already written, so a retry "kept it from before", never placed them and said all was
            # well). Placed already: nothing is written.
            if not first:
                self._join_other_household(username, str(options["household_id"]))
            if path.exists():
                agent = read_definition(path)
                step(steps, "definition", "ok", "Kept from before")
            else:
                mxid = self.matrix().user_id(username) if chat_ok else ""
                agent = template(self.rt, username, display_name,
                                 {**options, "calendar": bool(options.get("calendar")) and cal_ok,
                                  "household": bool(options.get("household")) and first}, mxid)
                write_definition(self.rt, agent)
                step(steps, "definition", "ok", "Written outside the repo")
        except Exception as e:
            step(steps, "definition", "failed", _plain(e))
            for sid in ("room", "agent", "household"):
                step(steps, sid, "skipped", "Needs the definition")
            self.save(username, steps)
            return steps
        self.save(username, steps)

        mxid = (agent.get("person") or {}).get("matrix_id")
        if not mxid:
            step(steps, "room", "skipped", "No chat account")
        elif (agent.get("matrix") or {}).get("home_room"):
            step(steps, "room", "ok", "Made before")
        else:
            step(steps, "room", "running")
            self.save(username, steps)
            try:
                room = self._agent_room(username, mxid, agent)
                agent.setdefault("matrix", {})["home_room"] = room
                write_definition(self.rt, agent)
                step(steps, "room", "ok", "It is in their chats in Logos; reminders and briefings go there")
            except Exception as e:
                step(steps, "room", "failed", _plain(e))
        step(steps, "agent", "running", "Starting (a minute or two)")
        self.save(username, steps)
        try:
            code = self.rt.up(username, load_model=False)
            ph = self.rt.phase(username)
            step(steps, "agent", "ok" if code == 0 else "failed", "Running" if code == 0 else f"Did not start ({ph})")
        except Exception as e:
            step(steps, "agent", "failed", _plain(e))
        self.save(username, steps)
        self._household(steps, joining=bool(options.get("household")), hid=str(options.get("household_id") or "household"))
        self.save(username, steps)
        return steps

    def _join_other_household(self, username: str, hid: str) -> None:
        """F50: put them in another household (Settings › Households); its agent takes them as one of its people."""
        from gateway import households as hh
        agents = {n: self.rt.load(n) for n in self.rt.defined()}
        with hh.locked(self.rt.env):                    # one writer of the file at a time (7 Dec)
            data = hh.materialise(self.rt.env, agents)
            if (data.get("people") or {}).get(str(username).lower()) == hid and any(h.get("id") == hid for h in data["households"]):
                return                                  # there already (a second run)
            hh.move(data, username, hid)
            hh.write(self.rt.env, data)

    def _agent_room(self, username: str, person_mxid: str, agent: Optional[Mapping[str, Any]] = None) -> str:
        """Give the agent its chat account before its first start (so the room can be its home room from
        the first start), with its name (13 Dec: the invitation showed "sam-agent", named only at its first start),
        then make a direct chat with the person, from the agent's side."""
        login = self.agent_login(username)
        mx = self.matrix()
        if agent:
            try:
                from gateway.matrix_host import agent_display_name
                mx.set_display_name(login["LOGOS_MATRIX_USER_ID"], login["LOGOS_MATRIX_ACCESS_TOKEN"], agent_display_name(agent))
            except Exception as e:                       # a name is cosmetic: its first start sets it anyway
                logger.info("people: %s's agent was not named before its chat was made: %s", username, _plain(e))
        return mx.direct_room(login["LOGOS_MATRIX_ACCESS_TOKEN"], login["LOGOS_MATRIX_USER_ID"], person_mxid)

    def agent_login(self, username: str) -> Dict[str, str]:
        """The agent's chat login (``LOGOS_MATRIX_*``): the one it has, else a new account, kept as every agent's
        is (the secrets on the host, the rest in its home's .env). Household agents use it too (F50)."""
        from gateway.agent_runtime import volumes
        mx = self.matrix()
        home, _brain = volumes(username)
        self.rt.ensure_volume(home)
        from gateway import agent_secrets as sec
        cur = parse_env(self.rt.get(home, ".env"))
        host = sec.load(self.rt.env, username)           # E7: the login's secrets live on the host only
        login = {**cur, **{k: v for k, v in host.items() if k in sec.HOST_ONLY}}
        if not (login.get("LOGOS_MATRIX_ACCESS_TOKEN") and login.get("LOGOS_MATRIX_USER_ID")):
            fresh = {f"LOGOS_{k}": v for k, v in mx.agent_login(username, {}).items()}
            login.update(fresh)
            sec.update(self.rt.env, username, {k: v for k, v in fresh.items() if k in sec.HOST_ONLY})
            cur.update({k: v for k, v in fresh.items() if k not in sec.HOST_ONLY})
            self.rt.put(home, ".env", "".join(f"{k}={v}\n" for k, v in sorted(cur.items())), mode="0600")
        return login

    def _household(self, steps: Steps, joining: bool, hid: str = "household") -> None:
        agent = "household" if hid == "household" else f"household-{hid}"     # F50: their household's agent
        if agent not in self.rt.defined():
            step(steps, "household", "skipped", "There is no household agent" if hid == "household"
                 else "Their household has no household agent yet")
            return
        if not joining:
            step(steps, "household", "skipped", "Not asked for")
            return
        if self.rt.phase(agent) != "Ready":
            step(steps, "household", "ok", "Joined; it is not running on this machine, so it knows them from its next start")
            return
        step(steps, "household", "running", "Restarting it so it knows them (a minute)")
        try:
            code = self.rt.up(agent, load_model=False)
            step(steps, "household", "ok" if code == 0 else "failed",
                 "Joined: it answers them and reads their calendar" if code == 0 else "It did not come back; see Agents")
        except Exception as e:
            step(steps, "household", "failed", _plain(e))

    # ── removing someone, and bringing them back ───────────────────────────────────────────────

    def removable(self, username: str) -> Optional[str]:
        """Why their agent cannot be removed from here, or None."""
        if username in self.rt.defined() and not self.rt.is_private(username):
            return (f"Their agent is defined in the repo (agents/{username}.yaml); "
                    "it was set up by hand and is removed by hand.")
        return None

    def remove(self, username: str, by: str) -> Dict[str, Any]:
        """Stop their agent, keep its brain and home in the graveyard for 30 days, delete the volumes, and
        take them off the household agent, the calendar and their mail. Their account is suspended."""
        from gateway.agent_runtime import private_agents_dir, volumes
        user = self.db.get_user_by_username(username)
        if not user:
            raise PeopleError("No such person.")
        why = self.removable(username)
        if why:
            raise PeopleError(why)
        if self.graveyard.get(username):
            raise PeopleError("They were already removed.")
        now = int(self.now())
        self.db.update_user(user["id"], status="suspended")
        self.db.revoke_all_user_tokens(user["id"])
        self.db.revoke_invites(user["id"])
        path = private_agents_dir(self.rt.env) / f"{username}.yaml"
        agent = read_definition(path) if path.exists() else {}
        person = agent.get("person") or {}
        meta: Dict[str, Any] = {"username": username, "display_name": user.get("display_name") or username,
                                "agent": username if agent else None, "removed_at": now, "removed_by": by,
                                "delete_after": now + GRAVE_DAYS * 86400, "household": bool(person.get("household")),
                                "matrix_id": person.get("matrix_id") or "", "files": {}, "notes": []}
        meta["household_agents"] = self.household_agents_of(username)     # before they leave its owners
        self.graveyard.make(username)
        if agent:
            was_running = self._phase(username) == "Ready"
            self.rt.down(username)
            try:
                self._back_up(username, path, meta)
            except Exception as e:
                # Nothing was deleted, and it is as it was (7 Dec: they stayed suspended with their agent stopped and
                # no backup to restore from, with no way back from the People page).
                self._undo_remove(user, username, was_running)
                # They do sign in again: the sessions ended above stay ended (7 Dec: the message did not say so).
                why = str(e) if isinstance(e, PeopleError) else f"could not back up their agent ({_plain(e)}); nothing was deleted"
                raise PeopleError(f"{why}. They were not removed, but they were signed out everywhere: they sign in again")
            path.unlink()
            # The Brain screen's reader holds the brain's volume while it runs (brain_reader, 4 Dec): gone first.
            self.rt.runner.run(["docker", "rm", "-f", f"logos-brainfs-{username}"])
            for vol in volumes(username):
                if self.rt.runner.run(["docker", "volume", "inspect", vol]).returncode == 0:
                    self.rt.run(["docker", "volume", "rm", vol])
        cal = agent.get("calendar") or {}
        if cal.get("enabled") and cal.get("person") == username:
            try:
                line = self.calendar().remove_person(username)
                if line:
                    meta["files"]["calendar-account"] = self.graveyard.write(username, "calendar-account", line.encode())
            except Exception as e:
                meta["notes"].append(f"calendar: {_plain(e)}")
        try:
            # Every mailbox of theirs (10 Dec: since someone can have several, this asked for "the" one with no id,
            # failed, and left their sign-ins to their mail on the disk).
            from gateway import mail_host
            gone = [b["id"] for b in mail_host.boxes_of(self.rt.env, username) if mail_host.remove_box(self.rt.env, username, b["id"])]
            if gone:
                meta["notes"].append("their mailbox login was deleted; they connect it again after a restore")
        except Exception as e:
            meta["notes"].append(f"mail: {_plain(e)}")
        try:
            from gateway import spotify
            if spotify.disconnect(self.rt.env, username):
                meta["notes"].append("their Spotify login was deleted; they connect it again after a restore")
        except Exception as e:
            meta["notes"].append(f"spotify: {_plain(e)}")
        self._write_meta(username, meta)
        meta["notes"] += self.refresh_services()
        meta["notes"] += self._restart_household_agents(meta["household_agents"])
        self._write_meta(username, meta)
        return meta

    def _phase(self, username: str) -> str:
        try:
            return str(self.rt.phase(username))
        except Exception:
            return ""

    def _back_up(self, username: str, path: Path, meta: Dict[str, Any]) -> None:
        """Their agent's home, brain and definition into the graveyard, read back; raises when one could not be."""
        from gateway.agent_runtime import volumes
        for kind, vol in zip(("home", "brain"), volumes(username)):
            if self.rt.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
                meta["notes"].append(f"{vol} did not exist")
                continue
            p = self.rt.runner.run(["docker", "run", "--rm", "-v", f"{vol}:/v:ro", HELPER,
                                    "tar", "-C", "/v", "-czf", "-", "."], text=False)
            if p.returncode != 0:
                raise PeopleError(f"could not back up {vol}; nothing was deleted")
            check_archive(p.stdout)
            meta["files"][f"{kind}.tar.gz"] = self.graveyard.write(username, f"{kind}.tar.gz", p.stdout)
        meta["files"]["definition.yaml"] = self.graveyard.write(username, "definition.yaml", path.read_bytes())
        self._write_meta(username, meta)            # the backup is safe before anything is deleted

    def _undo_remove(self, user: Mapping[str, Any], username: str, was_running: bool) -> None:
        """A removal that stopped at the backup: their account as it was (they sign in again: the sessions that were
        ended stay ended, and an invitation not yet used is sent again), the half-made backup gone so Remove can be
        pressed again, and their agent started if it ran."""
        try:
            self.db.update_user(user["id"], status=user.get("status") or "active")
        except Exception:
            logger.exception("people: %s could not be made active again after a failed removal", username)
        try:
            self.graveyard.forget(username)
        except Exception:
            logger.exception("people: the half-made backup of %s could not be cleared", username)
        if was_running:
            try:
                self.rt.up(username, load_model=False)
            except Exception:
                logger.exception("people: %s's agent could not be started again after a failed removal", username)

    def household_agents_of(self, username: str) -> List[str]:
        """The household agents this person belongs to (F50: several households): every household agent with them among
        its owners, and their household's agent in the households file. The first household's first."""
        from gateway import households as hh
        username = str(username).lower()
        out: List[str] = []
        agents: Dict[str, dict] = {}
        for name in self.rt.defined():
            try:
                agents[name] = self.rt.load(name)
            except Exception:
                continue
        for name, a in sorted(agents.items(), key=lambda kv: (kv[0] != hh.FIRST, kv[0])):
            if hh.agent_home(a) and username in [str(o).lower() for o in a.get("owners") or []]:
                out.append(name)
        try:
            hid = (hh.homes(self.rt.env, agents) or {}).get(username)
        except Exception:
            hid = None
        if hid:
            name = hh.household_agents(agents).get(hid) or hh.agent_name(hid)
            if name in agents and name not in out:
                out.append(name)
        return out

    def _restart_household_agents(self, names: Sequence[str]) -> List[str]:
        """Restart (without the model) each of these household agents that runs here, so it takes in who its people
        are now. Returns what could not be done."""
        notes = []
        defined = set(self.rt.defined())
        for name in names:
            if name not in defined or self.rt.phase(name) != "Ready":
                continue
            try:
                if self.rt.up(name, load_model=False) != 0:
                    notes.append(f"{name}: did not come back; see Agents")
            except Exception as e:
                notes.append(f"{name}: {_plain(e)}")
        return notes

    def _write_meta(self, username: str, meta: Mapping[str, Any]) -> None:
        self.graveyard.write(username, "meta.json", json.dumps(meta, indent=1, sort_keys=True).encode())

    def refresh_services(self) -> List[str]:
        """After an agent is gone, the shared services forget its token (each restarts only if its
        configuration changed). Returns what could not be done."""
        from gateway import agent_runtime as ar
        notes = []
        for module, cls in (("noticeboard_host", "NoticeboardHost"), ("voice_host", "VoiceHost"),
                            ("calendar_host", "CalendarHost"), ("mail_host", "MailHost"), ("web_host", "WebHost"),
                            ("model_gateway", "ModelGateway")):
            try:
                getattr(ar._sibling(module), cls)(self.rt).up()
            except Exception as e:
                notes.append(f"{module}: {_plain(e)}")
        return notes

    def restore(self, username: str) -> Dict[str, Any]:
        """Bring someone back within the 30 days: their volumes, definition and calendar, their account
        (with the password they had), their agent started and the household agent told."""
        from gateway.agent_runtime import private_agents_dir, volumes
        meta = self.graveyard.get(username)
        if not meta:
            raise PeopleError("There is nothing to restore for them.")
        user = self.db.get_user_by_username(username)
        if not user:
            raise PeopleError("Their account is gone.")
        if meta.get("agent"):
            if username in self.rt.defined():
                raise PeopleError(f"An agent called {username} exists again; restore by hand.")
            for kind, vol in zip(("home", "brain"), volumes(username)):
                if not self.graveyard.has(username, f"{kind}.tar.gz"):
                    continue
                if self.rt.runner.run(["docker", "volume", "inspect", vol]).returncode == 0:
                    raise PeopleError(f"{vol} exists again; restore by hand.")
                data = self.graveyard.read(username, f"{kind}.tar.gz")
                check_archive(data)
                self.rt.ensure_volume(vol)
                p = self.rt.runner.run(["docker", "run", "--rm", "-i", "-v", f"{vol}:/v", HELPER,
                                        "tar", "-C", "/v", "-xzf", "-"], input=data, text=False)
                if p.returncode != 0:
                    raise PeopleError(f"could not unpack {vol}")
            folder = private_agents_dir(self.rt.env)
            folder.mkdir(parents=True, exist_ok=True)
            os.chmod(folder, 0o700)
            target = folder / f"{username}.yaml"
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(self.graveyard.read(username, "definition.yaml"))
        notes = []
        if self.graveyard.has(username, "calendar-account"):
            try:
                self.calendar().restore_person(self.graveyard.read(username, "calendar-account").decode())
            except Exception as e:
                notes.append(f"calendar: {_plain(e)}")
        self.db.update_user(user["id"], status="active")
        if meta.get("agent"):
            try:
                if self.rt.up(username, load_model=False) != 0:
                    notes.append("their agent did not start; see Agents")
            except Exception as e:
                notes.append(f"agent: {_plain(e)}")
        # Every household agent they were one of (a removal from before F50 recorded only the first's), and the one of
        # the household they are in now (they stay in the households file while removed).
        was = list(meta.get("household_agents") or (["household"] if meta.get("household") else []))
        notes += self._restart_household_agents(was + [n for n in self.household_agents_of(username) if n not in was])
        self.graveyard.forget(username)
        return {"username": username, "notes": notes}

    def purge_due(self) -> List[Dict[str, Any]]:
        """Delete for good everyone removed more than 30 days ago: the backup, their calendar, their chat
        accounts (closed), and their dashboard account."""
        done = []
        now = self.now()
        for meta in self.graveyard.list():
            if meta.get("delete_after", now + 1) > now:
                continue
            name = meta["username"]
            notes = []
            if self.graveyard.has(name, "calendar-account"):
                try:
                    self.calendar().purge_person(name)
                except Exception as e:
                    notes.append(f"calendar: {_plain(e)}")
            if meta.get("matrix_id"):
                for local in ([name, f"{name}-agent"] if meta.get("agent") else [name]):
                    try:
                        self.matrix().deactivate(local)
                    except Exception as e:
                        notes.append(f"chat @{local}: {_plain(e)}")
            if meta.get("agent"):
                # Its secrets on this machine (its chat password, its keys to the shared services) and what OpenShell
                # held of them. 10 Dec: nothing deleted them, so they stayed on the disk for good. Kept until now
                # because a restore starts the agent with them.
                try:
                    from gateway import agent_secrets
                    agent_secrets.remove(self.rt.env, name)
                    self.rt.drop_providers(name)
                except Exception as e:
                    notes.append(f"secrets: {_plain(e)}")
            user = self.db.get_user_by_username(name)
            if user and user.get("status") != "active":
                self.db.delete_user(user["id"])
                user = None
            if user is None:
                # Gone for good, so out of the households file too (they stay in it while only removed, for a
                # restore). 7 Dec: left there, the next person invited under this username was in their household
                # and one of its household admins, without anyone saying so.
                try:
                    from gateway import households as hh
                    with hh.locked(self.rt.env):
                        data = hh.read(self.rt.env)
                        if data is not None and not data.get("broken") and hh.forget(data, name):
                            hh.write(self.rt.env, data)
                except Exception as e:
                    notes.append(f"households: {_plain(e)}")
            self.db.set_people_setup(name, None)
            self.graveyard.forget(name)
            done.append({"username": name, "notes": notes})
        return done


def _plain(e: Exception) -> str:
    """An error for a person's page: one line, no long command output."""
    text = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
    return text[:300]
