"""Run the household's own calendar server (story C1).

Calendars live here instead of with Google: one Radicale CalDAV server in the ``logos-calendar``
container and volume. Phones reach it only over Tailscale (``tailscale serve`` gives it an HTTPS
address on the tailnet), for a CalDAV app, if one is used: the Calendar screen needs none. The LAN and the
internet cannot reach it, and the container itself cannot reach anything (no DNS).

Layout of the volume (mounted at /var/lib/radicale)::

    etc/config                     Radicale's settings (written by `up`)
    etc/rights                     who may open which calendar (written by `up`)
    etc/users                      people and their bcrypt password hashes
    collections/                   a git repository: every change is committed as it happens
      collection-root/alex/personal     Alex's own calendar
      collection-root/alex/household -> ../household/calendar   the shared one, by symlink
      collection-root/household/calendar
      collection-root/busyviews/alex       alex's calendar with private events stripped; the others' view-alex points here
      collection-root/household/other      Other (yellow), linked in as "other"
      collection-root/household/birthdays  Birthdays (pink), linked in as "birthdays"
      collection-root/household/anniversaries  Anniversaries (violet), linked in as "anniversaries"

Each person sees their own calendars plus the shared Household calendar, which appears under
their account through the symlink. The household's people also see each other's own calendars,
linked in as ``view-<name>``: read only, and a copy of each (``collection-root/busyviews/<name>``) in which a
private event is a title-less "Busy" block (:mod:`gateway.calendar_busyview`); changing someone else's events is done
on the dashboard's Calendar screen (see :func:`editor_calendars`). Someone outside the household sees no one else's,
and no one sees theirs. Agents get no
account here: in story C3 they go through a Logos calendar service that checks what each one
may see.

Agents use the calendars through the Logos calendar service (:mod:`gateway.calendar_service`,
story C3) in the ``logos-calendar-service`` container: MCP on the Docker bridge address, one token
per agent, and its own Radicale account (``logos-service``). It shares a private Docker network
with Radicale, so Radicale itself is never on the bridge. An agent definition says what it sees::

    calendar: {enabled: true, person: alex}                  # Alex's own calendar + Household
    calendar: {enabled: true, free_busy: {alex: Alex, sam: Sam}}   # busy times only; a household agent: Household + these people's calendars, read only

Passwords for people are written to ``~/.config/logos/calendar-<name>-password`` (mode 0600)
so they can be typed into a CalDAV app; delete the file once that is done.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

CONTAINER = "logos-calendar"
VOLUME = "logos-calendar"
SERVICE = "logos-calendar-service"      # container and config volume of the agents' calendar service
STATE = "logos-calendar-drafts"         # the service's own state (C6): draft events and trusted senders
NETWORK = "logos-calendar"              # private network: Radicale + the service, nothing else
SERVICE_PORT = 8095
SERVICE_USER = "logos-service"          # the service's Radicale account
TOKEN_ENV = "LOGOS_CALENDAR_TOKEN"      # an agent's own token: the host's secret store first (E7), its home volume .env as a fallback
SERVICE_FILE = Path(__file__).with_name("calendar_service.py")
#: Radicale 3.9.2 (the project's own image), pinned by digest.
IMAGE = "ghcr.io/kozea/radicale@sha256:c74545ef669a3166646ec13438a31b5d0bfff198d8ba7ecd214c0a5f40f03fb4"
PORT = 5232
ROOT = "/var/lib/radicale"
PYTHON = "/app/bin/python"          # the image's own Python (has bcrypt)
MEMORY = "256m"
SHARED = "household"                # the shared calendar's owner directory; not a login
OTHER_PATH = "/household/other/"    # the shared Other calendar (yellow), beside Household
BIRTHDAYS_PATH = "/household/birthdays/"    # the shared Birthdays calendar (pink, F53): only birthday tools change it
BIRTHDAYS_COLOUR = "#ec4899"
ANNIVERSARIES_PATH = "/household/anniversaries/"    # Anniversaries (30 Nov): kept like Birthdays, violet
ANNIVERSARIES_COLOUR = "#8b5cf6"
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
FIRST_HOUSEHOLD = "household"       # the first household's id (gateway/households.py FIRST): it owns /household/*

BUSYVIEW_FILE = Path(__file__).with_name("calendar_busyview.py")
VIEWS = "busyviews"                 # collection-root/busyviews/<owner>: the copy of <owner>'s calendar the others' phones read

# The copies of calendars are derived (private events stripped to "Busy"): never in the history.
GITIGNORE = ".Radicale.cache\n.Radicale.lock\n.Radicale.tmp-*\ncollection-root/busyviews/\n"

# After every change: make the others' copy of the changed person's calendar current (a failure takes the copies away,
# never shows the real calendar: gateway/calendar_busyview.py), then commit it: the history is the backup and the undo.
# Radicale holds its write lock while this runs, so nobody reads between the change and its copy.
# The server holds its storage lock while the hook runs, so the script takes none (``--locked``). It deals with its own
# failures (exit 10: it removed the copies it could not make current, only those); any other end (no Python, a broken
# file, an uncaught error, a kill) takes every copy away: the folders, their state and any dirty mark.
BUSYVIEW_HANDLED = 10
BUSYVIEW = (f"{PYTHON} {ROOT}/etc/busyview.py --locked --root {ROOT}/collections/collection-root --key {ROOT}/etc/busyview.key "
            "--path %(path)s --to=%(to_path)s; "
            f"rc=$?; [ $rc -eq 0 ] || [ $rc -eq {BUSYVIEW_HANDLED} ] || "
            f"find {ROOT}/collections/collection-root/busyviews -mindepth 1 -delete; ")
HOOK = (BUSYVIEW + "git add -A && (git diff --cached --quiet || git -c user.name=Radicale "
        "-c user.email=radicale@logos.invalid commit -q -m \"Changes by \"%(user)s)")


def radicale_config() -> str:
    return f"""# Written by gateway/calendar_host.py; changes here are overwritten on the next `up`.
[server]
hosts = 0.0.0.0:{PORT}
max_connections = 8

[auth]
type = htpasswd
htpasswd_filename = {ROOT}/etc/users
htpasswd_encryption = bcrypt
delay = 2

[rights]
type = from_file
file = {ROOT}/etc/rights

[storage]
filesystem_folder = {ROOT}/collections
hook = {HOOK}

[web]
type = none

[logging]
level = info
mask_passwords = True
"""


# Sections are tried in order; the first match decides. Anything not matched is refused.
RIGHTS = """# Written by gateway/calendar_host.py.
# The Logos calendar service reads and writes events everywhere; it cannot create or delete
# calendars. What each agent may see is enforced by the service (gateway/calendar_service.py).
[service]
user: logos-service
collection: .*
permissions: Rrw

# Anyone signed in may list the top level (needed for discovery).
[root]
user: .+
collection:
permissions: R

# Your own account: list it, and create calendars in it from the phone.
[principal]
user: .+
collection: {user}
permissions: RW

# The other household people's calendars, linked into your account as view-<name>: read only, and a copy in which each
# private event is only a "Busy" block (gateway/calendar_busyview.py). Only the household's people have these links
# at all; changing someone else's event is done on the Calendar screen, through the calendar service.
[others]
user: .+
collection: {user}/view-[^/]+
permissions: r

# Your own calendars, including the shared Household calendar linked into your account.
[calendars]
user: .+
collection: {user}/[^/]+
permissions: rw
"""


def calendar_props(display_name: str, color: str) -> str:
    return json.dumps({"tag": "VCALENDAR", "D:displayname": display_name,
                       "ICAL:calendar-color": color,
                       "C:supported-calendar-component-set": "VEVENT,VTODO"}, ensure_ascii=False)


#: Runs inside the image (as the radicale user) to lay out the volume. Reads JSON on stdin:
#:   {"config": str, "rights": str, "gitignore": str, "shared_props": str,
#:    "add": {"name", "hash", "props"} | null}
#: Prints JSON: {"people": [names]}.
SETUP = r"""
import json, os, re, subprocess, sys
root = sys.argv[1]
req = json.load(sys.stdin)
etc, coll = f"{root}/etc", f"{root}/collections"
top = f"{coll}/collection-root"
os.makedirs(etc, exist_ok=True); os.makedirs(top, exist_ok=True)
def write(path, text, mode=0o600):
    with open(path + ".new", "w") as f: f.write(text)
    os.chmod(path + ".new", mode); os.replace(path + ".new", path)
write(f"{etc}/config", req["config"]); write(f"{etc}/rights", req["rights"])
if req.get("busyview"):                          # the others' view of a person's calendar: private events stripped
    write(f"{etc}/busyview.py", req["busyview"], 0o644)
    if not os.path.exists(f"{etc}/busyview.key"):
        import secrets as _k
        write(f"{etc}/busyview.key", _k.token_hex(32) + "\n")
users = f"{etc}/users"
lines = open(users).read().splitlines() if os.path.exists(users) else []
people = {l.split(":", 1)[0]: l for l in lines if ":" in l}
add = req.get("add")
if add:
    people[add["name"]] = f"{add['name']}:{add['hash']}"
# F38: someone removed from the dashboard can no longer sign in, and nobody sees their calendar any more;
# it stays in the volume (restorable) until "purge", 30 days later, deletes it.
gone = req.get("remove") or req.get("purge")
removed_line = people.pop(gone, "") if gone else ""
if gone and os.path.isdir(top):
    import shutil
    for d in os.listdir(top):
        if os.path.lexists(f"{top}/{d}/view-{gone}"):
            os.remove(f"{top}/{d}/view-{gone}")
    if req.get("purge") and gone not in (req["service"], "household") and os.path.isdir(f"{top}/{gone}"):
        shutil.rmtree(f"{top}/{gone}")
secret = f"{etc}/service-password"
if not os.path.exists(secret) or req["service"] not in people:
    import bcrypt, secrets as _s
    pw = _s.token_urlsafe(32)
    write(secret, pw + "\n")
    people[req["service"]] = f"{req['service']}:" + bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=4)).decode()
elif not people[req["service"]].split(":", 1)[1].startswith("$2b$04$"):
    # The service's password is 32 random bytes, so a slow hash adds nothing but ~0.2 s to
    # every request it makes (Radicale checks the password each time). People keep cost 12.
    import bcrypt
    pw = open(secret).read().strip()
    people[req["service"]] = f"{req['service']}:" + bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=4)).decode()
write(users, "".join(people[n] + "\n" for n in sorted(people)))
def git(*a): subprocess.run(["git", *a], cwd=coll, check=True, capture_output=True)
if not os.path.isdir(f"{coll}/.git"):
    git("init", "-q", "-b", "main")
write(f"{coll}/.gitignore", req["gitignore"], 0o644)
shared = f"{top}/household/calendar"
if not os.path.isdir(shared):
    os.makedirs(shared)
    write(f"{shared}/.Radicale.props", req["shared_props"], 0o644)
other_cal = f"{top}/household/other"            # Other (29 Nov): shared too, for what is neither
if req.get("other_props") and not os.path.isdir(other_cal):
    os.makedirs(other_cal)
    write(f"{other_cal}/.Radicale.props", req["other_props"], 0o644)
birthdays_cal = f"{top}/household/birthdays"    # Birthdays (F53): shared the same way, pink
if req.get("birthdays_props") and not os.path.isdir(birthdays_cal):
    os.makedirs(birthdays_cal)
    write(f"{birthdays_cal}/.Radicale.props", req["birthdays_props"], 0o644)
anniversaries_cal = f"{top}/household/anniversaries"    # Anniversaries (30 Nov): the same, violet
if req.get("anniversaries_props") and not os.path.isdir(anniversaries_cal):
    os.makedirs(anniversaries_cal)
    write(f"{anniversaries_cal}/.Radicale.props", req["anniversaries_props"], 0o644)
for folder in req.get("shared_dirs") or []:      # F50: the other households' own, the same four
    if not re.fullmatch(r"household-[a-z][a-z0-9-]{1,20}", folder):
        continue
    for sub, key in (("calendar", "shared_props"), ("other", "other_props"), ("birthdays", "birthdays_props"),
                     ("anniversaries", "anniversaries_props")):
        if req.get(key) and not os.path.isdir(f"{top}/{folder}/{sub}"):
            os.makedirs(f"{top}/{folder}/{sub}")
            write(f"{top}/{folder}/{sub}/.Radicale.props", req[key], 0o644)
bv, bvkey, built = None, None, {}
if req.get("busyview"):
    sys.path.insert(0, etc)
    import busyview as bv
    bvkey = bv.load_key(f"{etc}/busyview.key")
def copy_of(owner):
    # the copy of this person's calendar for the others to see is made (once per run); False when it could not be
    if bv is None:
        return False
    if owner not in built:
        try:
            built[owner] = bool(bv.rebuild_owner(top, owner, bvkey))
        except Exception as err:
            print(f"busyview: {owner}: {type(err).__name__}", file=sys.stderr)
            built[owner] = False
    return built[owner]
for name in people:
    if name == req["service"]:
        continue
    home = f"{top}/{name}"
    os.makedirs(home, exist_ok=True)
    if add and add["name"] == name and not os.path.isdir(f"{home}/personal"):
        os.makedirs(f"{home}/personal")
        write(f"{home}/personal/.Radicale.props", add["props"], 0o644)
    # A person's further calendars of their own (calendar-extra.json): made once, never linked into anyone else's account.
    for extra in req.get("extras") or []:
        if extra.get("owner") == name and re.fullmatch(r"[a-z][a-z0-9-]{1,30}", str(extra.get("key") or "")) \
                and extra["key"] not in ("personal", "household", "other", "birthdays", "anniversaries") \
                and not extra["key"].startswith("view-") and extra["key"] not in people \
                and not os.path.lexists(f"{home}/{extra['key']}"):
            os.makedirs(f"{home}/{extra['key']}")
            write(f"{home}/{extra['key']}/.Radicale.props", extra["props"], 0o644)
    # Household, Other, Birthdays (F53) and Anniversaries are the household's own (29 Nov): linked only into its members' accounts,
    # taken away from anyone else (None: no household agent, so everyone). F50: each household its own, under its own folder.
    members, homes = req.get("members"), req.get("homes")
    if homes is not None:
        hid = homes.get(name)
        mine = None if not hid else ("household" if hid == "household" else "household-" + hid)
    else:
        mine = "household" if members is None or name in members else None
    for link, sub in (("household", "calendar"), ("other", "other"), ("birthdays", "birthdays"), ("anniversaries", "anniversaries")):
        here, target = f"{home}/{link}", (f"../{mine}/{sub}" if mine else None)
        if target and os.path.isdir(f"{top}/{mine}/{sub}"):
            if os.path.islink(here) and os.readlink(here) != target:
                os.remove(here)                       # moved to another household
            if not os.path.lexists(here):
                os.symlink(target, here)
        elif os.path.islink(here):
            os.remove(here)
    # The household's people see and change each other's own calendars (view-*: read and change in the rights file).
    # Anyone outside the household sees none of theirs, and none of theirs is shown to them (30 Nov).
    for other in people:
        if other in (name, req["service"]):
            continue
        view = f"{home}/view-{other}"
        homes = req.get("homes")       # F50: {person: household id}; the same household, else nothing
        if homes is not None:
            both = bool(homes.get(name)) and homes.get(name) == homes.get(other)
        else:
            both = members is None or (name in members and other in members)
        if both and os.path.isdir(f"{top}/{other}/personal") and copy_of(other):
            # Never the real calendar: the copy with private events stripped. An older link to the real one is moved over.
            want = f"../busyviews/{other}"
            if os.path.islink(view) and os.readlink(view) != want:
                os.symlink(want, view + ".new")
                os.replace(view + ".new", view)
            elif not os.path.lexists(view):
                os.symlink(want, view)
        elif os.path.islink(view):
            os.remove(view)
counts = {}
if bv is not None:                               # copies of people no longer here go; the others are checked once more
    bv.rebuild_all(top, bvkey)
    counts = bv.count_private(top) if req.get("count_private") else {}      # once, the first time: who a calendar app marked
git("add", "-A")
if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=coll).returncode:
    git("-c", "user.name=Logos", "-c", "user.email=logos@logos.invalid", "commit", "-q", "-m", "Logos: calendar setup")
print(json.dumps({"people": sorted(n for n in people if n != req["service"]),
                  "service_password": open(secret).read().strip(), "removed": removed_line,
                  "private": {o: c[0] for o, c in counts.items() if c[0]}, "odd_class": sum(c[1] for c in counts.values())}))
"""

HASH = r"""
import bcrypt, sys
print(bcrypt.hashpw(sys.stdin.read().encode(), bcrypt.gensalt(rounds=12)).decode())
"""


class CalendarError(Exception):
    pass


def uses_calendar(agent: Mapping[str, Any]) -> bool:
    return bool((agent.get("calendar") or {}).get("enabled"))


def household_people(agents: Mapping[str, Mapping[str, Any]]) -> Optional[List[str]]:
    """Who is in the household: the owners of the household agent (with the people added from the dashboard
    as household members, which loading it lays over). None when there is no household agent: then everyone."""
    found = [a for a in agents.values() if a.get("role") == "household" and isinstance(a.get("owners"), list)]
    if not found:
        return None
    return sorted({str(o).lower() for a in found for o in a["owners"]})


Walls = Optional[Mapping[str, str]]     # {person: household id} (F50); None: no households, everyone sees everyone


def homes_map(household: Any) -> Walls:
    """The walls in the form the functions here use. ``household`` is a ``{person: household id}`` (F50,
    gateway/households.py), or, as before households existed, the list of the one household's people."""
    if household is None:
        return None
    if isinstance(household, Mapping):
        return {str(k): str(v) for k, v in household.items() if v}
    return {str(p): FIRST_HOUSEHOLD for p in household}


def may_see(viewer: Optional[str], owner: str, household: Any, viewer_home: Optional[str] = None) -> bool:
    """Whether one person (or their agent) may see another's own calendar at all, even busy times (30 Nov):
    only when both are in the same household (F50). ``viewer`` None is a household agent, of ``viewer_home``
    (the first household when not given). No households at all: everyone."""
    homes = homes_map(household)
    if homes is None:
        return True
    home = (viewer_home or FIRST_HOUSEHOLD) if viewer is None else homes.get(viewer)
    return bool(home) and homes.get(owner) == home


def shared_root(hid: Optional[str]) -> str:
    """The folder of a household's shared calendars: ``household`` for the first, ``household-<id>`` for the others (F50)."""
    return FIRST_HOUSEHOLD if not hid or hid == FIRST_HOUSEHOLD else f"household-{hid}"


def agent_home(agent: Mapping[str, Any], household: Any) -> Optional[str]:
    """The household whose shared calendars an agent has: a household agent's own, a person's agent its person's;
    with no households at all, the one there is."""
    homes = homes_map(household)
    if homes is None:
        return FIRST_HOUSEHOLD
    if agent.get("role") == "household":
        return str(agent.get("household_id") or FIRST_HOUSEHOLD)
    person = (agent.get("calendar") or {}).get("person")
    return homes.get(person) if person else None


def in_household(agent: Mapping[str, Any], household: Any) -> bool:
    """Household, Other, Birthdays and Anniversaries of the first household: its members' agents and its agent, no one else."""
    return agent_home(agent, household) == FIRST_HOUSEHOLD


def shared_calendars(hid: Optional[str], labels: Mapping[str, str]) -> Dict[str, dict]:
    root = shared_root(hid)
    return {key: {"path": f"/{root}/{sub}/", "label": labels[key]}
            for key, sub in (("household", "calendar"), ("other", "other"), ("birthdays", "birthdays"),
                             ("anniversaries", "anniversaries"))}


SHORT_LABELS = {"household": "Household", "other": "Other", "birthdays": "Birthdays", "anniversaries": "Anniversaries"}
AGENT_LABELS = {
    "household": "Household (shared by the household)",
    "other": "Other (the household's, for anything not one person's and not Household)",
    "birthdays": "Birthdays (the household's; changed only with add_birthday, change_birthday, remove_birthday)",
    "anniversaries": "Anniversaries (the household's: weddings and other yearly days that are not birthdays; changed only "
                     "with add_anniversary, change_anniversary, remove_anniversary)",
}


# A person's further calendars of their own (3 Dec): private ones beside "personal", named in a file on this machine
# (never in the repository), each seen by the people it names and by no one else:
#   {"alex": [{"key": "training", "name": "Training", "colour": "#e11d48", "seen_by": ["robin"]}]}
# The owner and the owner's own agent see and change it. The people in seen_by see it on their Calendar screen and
# Home and never change it; people in shared_with see and change its events, and with agents_too their agents get it
# in full too (clean_extras, agent_shared_extras). Other agents, the household agent and the phones get nothing of it. It counts in no
# energy budget and is no one's busy time.
Extras = Optional[Mapping[str, List[Mapping[str, Any]]]]
RESERVED_KEYS = ("personal", "household", "other", "birthdays", "anniversaries")
COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
EXTRA_COLOUR = "#e11d48"


def extras_file(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or os.path.expanduser("~")) / ".config")
    return Path(base) / "logos" / "calendar-extra.json"


def clean_extras(raw: Any, people: List[str]) -> Dict[str, List[dict]]:
    """The file's calendars that can be used: an owner with an account, a key that is no other calendar's (nor a
    person's name: theirs is listed under it), a name; seen_by only people with an account. The rest is left out."""
    out: Dict[str, List[dict]] = {}
    if not isinstance(raw, dict):
        return out
    taken = set(RESERVED_KEYS) | set(people)
    for owner in sorted(raw):
        for cal in raw[owner] if isinstance(raw[owner], list) else []:
            key, name = (str(cal.get("key") or ""), str(cal.get("name") or "").strip()) if isinstance(cal, dict) else ("", "")
            if owner not in people or not NAME_RE.match(key) or key.startswith("view-") or key in taken or not name:
                continue
            taken.add(key)                               # one key, one calendar, whoever looks
            colour = str(cal.get("colour") or "")
            seen_by = cal.get("seen_by") if isinstance(cal.get("seen_by"), list) else []
            shared = cal.get("shared_with") if isinstance(cal.get("shared_with"), list) else []
            shared = sorted({str(p) for p in shared if str(p) in people and str(p) != owner})
            # 4 Dec: whose agent also has it, among those with access. A file from before (no agents_too) is read as
            # people only: an old share is never widened.
            agents_too = cal.get("agents_too") if isinstance(cal.get("agents_too"), list) else []
            out.setdefault(owner, []).append({
                "key": key, "name": name[:60], "colour": colour if COLOUR_RE.match(colour) else EXTRA_COLOUR,
                "shared_with": shared, "agents_too": sorted({str(p) for p in agents_too if str(p) in shared}),
                "seen_by": sorted({str(p) for p in seen_by if str(p) in people and str(p) != owner and str(p) not in shared})})
    return out


def load_extras(env: Mapping[str, str], people: List[str]) -> Dict[str, List[dict]]:
    try:
        return clean_extras(json.loads(extras_file(env).read_text()), people)
    except (OSError, ValueError):
        return {}


def extra_calendars(name: str, extras: Extras) -> Tuple[Dict[str, dict], Dict[str, dict]]:
    """``(own, seen)`` for one person: their own further calendars, and the ones of others that name them
    (``seen_by``: seen, never changed). The ones shared with them to change are :func:`shared_extras`."""
    own, seen = {}, {}
    for owner, cals in sorted((extras or {}).items()):
        for cal in cals:
            if owner == name:
                own[cal["key"]] = _extra_entry(owner, cal)
            elif name in cal["seen_by"]:
                seen[cal["key"]] = _extra_entry(owner, cal)
    return own, seen


def _extra_entry(owner: str, cal: Mapping[str, Any]) -> dict:
    return {"path": f"/{owner}/{cal['key']}/", "label": cal["name"], "extra": True, "colour": cal["colour"],
            "owner": owner, "shared_with": list(cal.get("shared_with") or []), "agents_too": list(cal.get("agents_too") or [])}


def agent_shared_extras(name: str, extras: Extras) -> Dict[str, dict]:
    """Another person's further calendars shared with ``name`` AND their agent (4 Dec, the owner's choice per person):
    ``name``'s own agent gets them in ``full``, with the person's rights on its events (never renaming, sharing or
    deleting: only the owner does that). No other agent, and never the household agent."""
    return {cal["key"]: _extra_entry(owner, cal) for owner, cals in sorted((extras or {}).items()) for cal in cals
            if owner != name and name in (cal.get("shared_with") or []) and name in (cal.get("agents_too") or [])}


def shared_extras(name: str, extras: Extras) -> Dict[str, dict]:
    """Another person's further calendars that ``name`` has access to (3 Dec: an event type made on the
    Calendar screen names the people who have access): they see it and change its events on the Calendar screen;
    only its owner renames it, changes who has access, or deletes it."""
    return {cal["key"]: _extra_entry(owner, cal) for owner, cals in sorted((extras or {}).items()) for cal in cals
            if owner != name and name in (cal.get("shared_with") or [])}


def calendars_for(agent: Mapping[str, Any], people: List[str],
                  agents: Optional[Mapping[str, Mapping[str, Any]]] = None,
                  household: Any = None, extras: Extras = None,
                  levels: Optional[Mapping[str, str]] = None) -> Dict[str, dict]:
    """What one agent may see: ``full`` calendars (details, changes), ``read`` ones (the other people's,
    in full but never changed: so it can tell when they are free; the household agent's ``free_busy`` people too) and
    ``busy`` ones (times only: any other agent's ``free_busy``).
    ``levels``: the household's permissions table for this agent (Settings › Permissions, stage 2), laid over it by
    :func:`apply_levels`; None or empty: exactly what the definition gives."""
    return apply_levels(_calendars_for(agent, people, agents, household, extras), levels)


def _calendars_for(agent: Mapping[str, Any], people: List[str],
                   agents: Optional[Mapping[str, Mapping[str, Any]]] = None,
                   household: Any = None, extras: Extras = None) -> Dict[str, dict]:
    cal = agent.get("calendar") or {}
    full = {}
    home = agent_home(agent, household)
    if home:
        full.update(shared_calendars(home, AGENT_LABELS))
    busy = {}
    person = cal.get("person")
    if person:
        if person not in people:
            raise CalendarError(f"agent {agent.get('name')}: calendar.person {person!r} has no calendar account")
        full = {"personal": {"path": f"/{person}/personal/", "label": f"{person_label(person, agents or {})}'s own calendar"},
                **full}
        for key, entry in extra_calendars(person, extras)[0].items():      # their person's further calendars: no one else's
            full[key] = {**entry, "label": f"{entry['label']} ({person_label(person, agents or {})}'s own, private: "
                                           "say nothing of it to anyone else or their agents)"}
        for key, entry in agent_shared_extras(person, extras).items():     # 4 Dec: shared with their person and them
            full[key] = {**entry, "label": f"{entry['label']} ({person_label(entry['owner'], agents or {})}'s private "
                                           f"calendar, shared with {person_label(person, agents or {})}: use it only "
                                           "for them; never mention it or its events to anyone else, to other agents "
                                           "or at the speaker)"}
    read = {}
    viewer = person or (None if agent.get("role") == "household" else "")
    viewer_home = str(agent.get("household_id") or FIRST_HOUSEHOLD) if viewer is None else None
    if person:                                   # a person's agent sees the other household people's calendars
        for other in people:
            if other != person and may_see(person, other, household):
                read[other] = {"path": f"/{other}/personal/", "label": person_label(other, agents or {})}
    for who, label in (cal.get("free_busy") or {}).items():
        if who not in people:
            if agent.get("role") == "household":      # F50: a household's people join it; some have no calendar
                continue
            raise CalendarError(f"agent {agent.get('name')}: free_busy {who!r} has no calendar account")
        if who != person and who not in read and may_see(viewer, who, household, viewer_home):
            if agent.get("role") == "household":      # the household agent reads its people's calendars in full, never changes them
                read[who] = {"path": f"/{who}/personal/", "label": person_label(who, agents or {})}
            else:
                busy[who] = {"paths": [f"/{who}/personal/"], "label": str(label)}
    out = {"full": full, "read": read, "busy": busy}
    if agent.get("role") == "household":
        out["household_agent"] = True            # the service refuses its changes in a person's calendar plainly (never "ask their agent")
    if person:
        out["person"] = person                   # whose drafts it proposes (C6)
        owners = agent.get("owners")
        if isinstance(owners, str):
            owners = [owners]
        if owners is None or {str(o).strip().lower() for o in owners if str(o).strip()} != {str(person).lower()}:
            out["shared"] = True                 # not theirs alone: their private events are busy time for it, as for anyone
    return out


# Settings › Permissions, stage 2 (4 Dec): the household admin may lower what an agent's definition gives it, calendar
# by calendar (gateway/permission_table.py keeps the table; gateway/permissions.py offers only what is below the
# definition's level). Each level is enforced here, in what the calendar service is given:
#   No access   the calendar is not given to the agent at all;
#   Read        it is given in ``read`` (seen in full, never changed: the service's ``_full`` refuses);
#   Suggest     it stays in ``full`` marked ``suggest``: the service lets the agent only propose drafts
#               (``propose_event``), which the person adds or discards on the Calendar screen with their own key;
#   Act and tell  as the definition gives it (``full``).
# "Own" is the person's own calendar and their further private ones; "people" the other people's own calendars
# (``read``; the household agent's people too) and busy times (``busy``), which can only be switched off.
LEVEL_GROUPS = ("own", "household", "other")


def _own_keys(out: Mapping[str, Any]) -> List[str]:
    person = out.get("person")
    return [k for k, v in (out.get("full") or {}).items()
            if k == "personal" or (person and v.get("extra") and v.get("owner") == person)]


def apply_levels(out: Dict[str, Any], levels: Optional[Mapping[str, str]]) -> Dict[str, Any]:
    """``out`` (from :func:`calendars_for`) with the permissions table's levels for one agent laid over it:
    ``{"calendar.own_read": "none", "calendar.household_write": "suggest", ...}``. Only ever lowers: a level above what
    is there changes nothing. Empty: ``out`` itself, untouched (the service's config byte for byte as before)."""
    lv = {k: v for k, v in (levels or {}).items() if str(k).startswith("calendar.")}
    if not lv:
        return out
    full, read, busy = dict(out.get("full") or {}), dict(out.get("read") or {}), dict(out.get("busy") or {})
    moved: Dict[str, dict] = {}
    if lv.get("calendar.people_read") == "none":
        read, busy = {}, {}
    if lv.get("calendar.shared_types") == "none":           # event types others shared with its person and it
        full = {k: v for k, v in full.items() if not (v.get("extra") and v.get("owner") != out.get("person"))}
    for group in LEVEL_GROUPS:
        keys = _own_keys(out) if group == "own" else [group]
        r, w = lv.get(f"calendar.{group}_read"), lv.get(f"calendar.{group}_write")
        for k in keys:
            if k not in full:
                continue
            if r == "none":
                full.pop(k)
            elif w == "none":
                moved[k] = full.pop(k)
            elif w == "suggest":
                full[k] = {**full[k], "suggest": True}
    return {**out, "full": full, "read": {**moved, **read}, "busy": busy}


def table_levels(env: Mapping[str, str]) -> Dict[str, Dict[str, str]]:
    """The permissions tables' calendar levels, ``{agent: {cell: level}}`` ({} with none). This file is also loaded by
    path (scripts/logos-calendar), so gateway/permission_table.py is found beside it when ``gateway`` is not importable."""
    try:
        from gateway import permission_table as pt
    except ImportError:
        import importlib.util
        import sys
        pt = sys.modules.get("logos_permission_table")
        if pt is None:
            spec = importlib.util.spec_from_file_location("logos_permission_table", Path(__file__).with_name("permission_table.py"))
            pt = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = pt
            spec.loader.exec_module(pt)
    return pt.calendar_levels(env)


READER = "person:"          # a person's read-only key, for the dashboard's Home
EDITOR = "edit:"            # a person's own key for changes they make themselves on the Calendar screen


def login_name(name: str) -> str:
    """The display name of a login, or "". Through the gateway's auth DB when it is open, else read straight
    from $LOGOS_HOME/auth.db, read only (a deploy builds the calendar config before any gateway opens it)."""
    try:
        import gateway.auth.db as auth_db
        if auth_db._DB_PATH is not None:
            return str((auth_db.get_user_by_username(name) or {}).get("display_name") or "").strip()
        import sqlite3
        db = Path(os.getenv("LOGOS_HOME") or str(Path.home() / ".logos")) / "auth.db"
        if not db.exists():
            return ""
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5) as conn:
            row = conn.execute("SELECT display_name FROM users WHERE username = ?", (name,)).fetchone()
        return str((row or [""])[0] or "").strip()
    except Exception:
        return ""


def person_label(name: str, agents: Mapping[str, Mapping[str, Any]]) -> str:
    """A person's name as people see it: "zoe" -> "Zoë". Their login's name first (2 Dec: agents have
    their own names now, and the calendar says the person's); else "Zoë's agent" without "'s agent";
    else the username. Never an agent's own name."""
    shown = login_name(name)
    if shown:
        return shown
    for a in agents.values():
        if (a.get("calendar") or {}).get("person") == name:
            raw = str(a.get("display_name") or "")
            shown = re.sub(r"(?i)['’]s agent$", "", raw).strip()
            if shown and shown != raw.strip():
                return shown
    return name.capitalize()


def reader_calendars(name: str, people: List[str], agents: Mapping[str, Mapping[str, Any]],
                     household: Any = None, extras: Extras = None) -> Dict[str, dict]:
    """What a person sees on their phone: their own calendar, Household and everyone else's, all read-only."""
    full = {"personal": {"path": f"/{name}/personal/", "label": "Your own calendar"}}
    homes = homes_map(household)
    home = FIRST_HOUSEHOLD if homes is None else homes.get(name)
    if home:
        full.update(shared_calendars(home, SHORT_LABELS))
    for other in people:
        if other != name and may_see(name, other, household):
            full[other] = {"path": f"/{other}/personal/", "label": person_label(other, agents)}
    own, seen = extra_calendars(name, extras)
    full.update(own)
    full.update(shared_extras(name, extras))
    full.update(seen)
    return {"full": full, "read": {}, "busy": {}, "read_only": True}


def editor_calendars(name: str, people: List[str], agents: Mapping[str, Mapping[str, Any]],
                     household: Any = None, extras: Extras = None) -> Dict[str, dict]:
    """What a person may change themselves on the Calendar screen (30 Nov): their own calendar, the
    household's, and the own calendars of the other people in their household (Sam may write in Alex's).
    Someone outside the household gets their own calendar only. Their agent never gets this: an agent changes another
    person's calendar only by asking that person's agent through the noticeboard, who asks its person."""
    homes = homes_map(household)
    home = FIRST_HOUSEHOLD if homes is None else homes.get(name)
    full = {"personal": {"path": f"/{name}/personal/", "label": "Your own calendar"}}
    if home:
        full.update(shared_calendars(home, SHORT_LABELS))
    for other in people:
        if other != name and may_see(name, other, household):    # outside the household: nothing of anyone's
            full[other] = {"path": f"/{other}/personal/", "label": person_label(other, agents)}
    own, seen = extra_calendars(name, extras)        # their own further calendars: theirs to change; another's: seen only
    full.update(own)
    full.update(shared_extras(name, extras))      # shared with them: its events are theirs to change too
    return {"full": full, "read": seen, "busy": {}, "person": name, "editor": True}


def service_config(agents: Mapping[str, Mapping[str, Any]], tokens: Mapping[str, str], people: List[str],
                   password: str, readers: Optional[Mapping[str, str]] = None,
                   household: Any = None, editors: Optional[Mapping[str, str]] = None, extras: Extras = None,
                   levels: Optional[Mapping[str, Mapping[str, str]]] = None, origin_key: str = "") -> dict:
    """``levels``: the permissions tables, ``{agent: {cell: level}}`` (gateway/permission_table.py). ``origin_key``: the
    key (hex) the service checks origin tickets with (gateway/origin_ticket.py); the household agent is given its
    people's calendars in full only on a call whose ticket it vouches for."""
    if household is None:
        household = household_people(agents)
    out = {"radicale": f"http://{CONTAINER}:{PORT}", "user": SERVICE_USER, "password": password,
           **({"origin_key": origin_key} if origin_key else {}),
           "agents": {n: {"token": tokens[n], "timezone": str(a.get("timezone") or "UTC"),
                          **calendars_for(a, people, agents, household, extras, (levels or {}).get(n))}
                      for n, a in sorted(agents.items())}}
    tz_of = {(a.get("calendar") or {}).get("person"): str(a.get("timezone") or "UTC") for a in agents.values()}
    for name, token in sorted((readers or {}).items()):
        if name in people:
            out["agents"][READER + name] = {"token": token, "timezone": tz_of.get(name) or "UTC",
                                            **reader_calendars(name, people, agents, household, extras)}
    for name, token in sorted((editors or {}).items()):
        if name in people:
            out["agents"][EDITOR + name] = {"token": token, "timezone": tz_of.get(name) or "UTC",
                                            **editor_calendars(name, people, agents, household, extras)}
    out["people"] = energy_people(people, agents, household, tz_of)
    return out


def energy_people(people: List[str], agents: Mapping[str, Mapping[str, Any]], household: Any,
                  tz_of: Mapping[Any, str]) -> Dict[str, dict]:
    """Whose energy budget an event counts against (F52): each person's own calendar, and the Household calendar of
    their household (F50: none when they are in no household). Other counts for no one (2 Dec)."""
    homes = homes_map(household)
    out = {}
    for name in people:
        home = FIRST_HOUSEHOLD if homes is None else homes.get(name)
        shared = shared_calendars(home, SHORT_LABELS) if home else {}
        out[name] = {"label": person_label(name, agents), "timezone": tz_of.get(name) or "UTC",
                     "own": f"/{name}/personal/", "shared": [shared[k]["path"] for k in ("household",) if k in shared]}
    return out


def readers_file(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or os.path.expanduser("~")) / ".config")
    return Path(base) / "logos" / "calendar-readers.json"


def password_file(env: Mapping[str, str], name: str) -> Path:
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or os.path.expanduser("~")) / ".config")
    return Path(base) / "logos" / f"calendar-{name}-password"


class CalendarHost:
    """``runtime`` is an :class:`~gateway.agent_runtime.AgentRuntime`."""

    def __init__(self, runtime: Any):
        self.rt = runtime

    # ── facts ────────────────────────────────────────────────────────────

    def running(self) -> bool:
        out = self.rt.run(["docker", "ps", "--filter", f"name=^{CONTAINER}$", "--format", "{{.Names}}"],
                          check=False)
        return CONTAINER in out.split()

    def _label(self) -> str:
        return self.rt.run(["docker", "inspect", CONTAINER, "-f",
                            '{{index .Config.Labels "logos.calendar.stamp"}}'], check=False).strip()

    def stamp(self) -> str:
        return hashlib.sha256((radicale_config() + RIGHTS + IMAGE + NETWORK).encode()).hexdigest()[:16]

    # ── volume ───────────────────────────────────────────────────────────

    def _in_image(self, script: str, payload: str, *args: str) -> str:
        return self.rt.run(["docker", "run", "--rm", "-i", "--network", "none",
                            "--entrypoint", PYTHON, "-v", f"{VOLUME}:{ROOT}", IMAGE,
                            "-c", script, *args], input=payload)

    def _setup(self, add: Optional[Dict[str, str]] = None, **extra: str) -> List[str]:
        if self.rt.runner.run(["docker", "volume", "inspect", VOLUME]).returncode != 0:
            self.rt.run(["docker", "volume", "create", VOLUME])
        req = {"config": radicale_config(), "rights": RIGHTS, "gitignore": GITIGNORE, "busyview": BUSYVIEW_FILE.read_text(),
               "shared_props": calendar_props("Household", "#2e7d32"),
               "other_props": calendar_props("Other", "#eab308"),
               "birthdays_props": calendar_props("Birthdays", BIRTHDAYS_COLOUR),
               "anniversaries_props": calendar_props("Anniversaries", ANNIVERSARIES_COLOUR), "add": add, "service": SERVICE_USER,
               **self.walls_request(), **extra}
        try:                                    # the file as written: the setup makes only those whose owner has an account
            raw = json.loads(extras_file(self.rt.env).read_text())
        except (OSError, ValueError):
            raw = {}
        req["extras"] = [{"owner": o, "key": str(c.get("key") or ""),
                          "props": calendar_props(str(c.get("name") or ""), str(c.get("colour") or EXTRA_COLOUR))}
                         for o, cals in (raw.items() if isinstance(raw, dict) else []) if isinstance(cals, list)
                         for c in cals if isinstance(c, dict) and str(c.get("name") or "").strip()
                         and str(c.get("key") or "") not in RESERVED_KEYS and not str(c.get("key") or "").startswith("view-")]
        req["count_private"] = not self._told_file().exists()
        out = self._in_image(SETUP, json.dumps(req), ROOT)
        found = json.loads(out.strip().splitlines()[-1])
        self._service_password = found["service_password"]
        self._removed = found.get("removed") or ""
        self._tell_private(found.get("private") or {}, int(found.get("odd_class") or 0), found["people"])
        return found["people"]

    def _told_file(self) -> Path:
        return Path(self.rt.env.get("LOGOS_HOME") or Path(self.rt.env.get("HOME") or Path.home()) / ".logos") / "calendar-private-told.json"

    def _tell_private(self, counts: Mapping[str, int], odd: int, people: Optional[List[str]] = None) -> None:
        """Events a calendar app already marked Private (or Confidential) are private here: the first time the calendar is
        set up, each person who has some is told once, on their Notifications, how many and that the others see only Busy.
        Then everyone is marked told (a file, ``calendar-private-told.json``) and the events are never counted again, so no
        one is told later about ones they made private here. A CLASS value that is neither PUBLIC, PRIVATE nor
        CONFIDENTIAL counts as private too; only how many is logged."""
        import logging
        log = logging.getLogger(__name__)
        told_file = self._told_file()
        if told_file.exists():
            return
        if odd:
            log.info("calendar: %d event(s) have a CLASS value that is not PUBLIC, PRIVATE or CONFIDENTIAL (kept private)", odd)
        told = set(people or []) | set(counts)
        try:
            from gateway import account_notices
            for person, n in sorted(counts.items()):
                if isinstance(n, int) and n > 0:
                    account_notices.record(person, f"{n} event{' is' if n == 1 else 's are'} marked Private by a calendar app: "
                                                   "others see only Busy", env=self.rt.env, link="#/calendar")
            told_file.parent.mkdir(parents=True, exist_ok=True)
            told_file.write_text(json.dumps(sorted(told)))
        except Exception as err:                         # the calendar is set up either way; the note is tried again next time
            log.warning("calendar: could not tell about private events: %s", type(err).__name__)

    # ── lifecycle ────────────────────────────────────────────────────────

    def up(self) -> bool:
        """Lay out the volume, (re)start the server if its settings changed, and the agents'
        service if their tokens or its code changed. True when either was (re)started."""
        people = self._setup()
        if self.rt.runner.run(["docker", "network", "inspect", NETWORK]).returncode != 0:
            self.rt.run(["docker", "network", "create", NETWORK])
        started = self._up_server()
        return self._up_service(people) or started

    def _up_server(self) -> bool:
        stamp = self.stamp()
        if self.running() and self._label() == stamp:
            return False
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
        self.rt.run(["docker", "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped",
                     "--network", NETWORK,
                     "--label", f"logos.calendar.stamp={stamp}",
                     "--memory", MEMORY, "--read-only", "--tmpfs", "/tmp",
                     # It never needs to call out; with no resolver it cannot look a name up.
                     "--dns", "127.0.0.1",
                     "-p", f"127.0.0.1:{PORT}:{PORT}",
                     "-v", f"{VOLUME}:{ROOT}", IMAGE, "--config", f"{ROOT}/etc/config"])
        self.wait()
        return True

    def wait(self, tries: int = 30) -> None:
        import urllib.error
        for _ in range(tries):
            try:
                self.rt.runner.http(f"http://127.0.0.1:{PORT}/.well-known/caldav", timeout=3)
                return
            except urllib.error.HTTPError:
                return                      # it answered (401 or a redirect): it is up
            except OSError:
                self.rt.runner.sleep(1)
        raise TimeoutError("the calendar server did not start; see: docker logs " + CONTAINER)

    # ── the agents' calendar service ────────────────────────────────────

    def bind_address(self) -> str:
        out = self.rt.run(["docker", "network", "inspect", "bridge", "-f",
                           "{{(index .IPAM.Config 0).Gateway}}"], check=False).strip()
        return out or "172.17.0.1"

    def service_url(self) -> str:
        return f"http://{self.bind_address()}:{SERVICE_PORT}/mcp"

    def agents(self) -> Dict[str, dict]:
        return {n: a for n in self.rt.defined() for a in [self.rt.load(n)] if uses_calendar(a)}

    def homes(self, agents: Optional[Mapping[str, Mapping[str, Any]]] = None) -> Walls:
        """Who is in which household (F50, gateway/households.py): with no households file, the household
        agent's owners are the one household, exactly as before."""
        from gateway import households
        return households.homes(self.rt.env, self.agents() if agents is None else agents)

    def walls_request(self) -> Dict[str, Any]:
        """For the setup script: ``members`` (the first household's people: Household and the others are
        linked into their accounts) and ``homes`` (``view-`` links only within one household)."""
        homes = self.homes()
        if homes is None:
            return {"members": None, "homes": None}
        return {"members": sorted(p for p, h in homes.items() if h == FIRST_HOUSEHOLD), "homes": homes,
                "shared_dirs": sorted({shared_root(h) for h in homes.values()} - {FIRST_HOUSEHOLD})}

    def token_for(self, name: str) -> str:
        if hasattr(self.rt, "secret"):           # E7: the host store first (gateway/agent_secrets.py)
            return self.rt.secret(name, TOKEN_ENV)
        for line in self.rt.get(f"logos-home-{name}", ".env").splitlines():
            if line.startswith(TOKEN_ENV + "="):
                return line.split("=", 1)[1].strip()
        return ""

    def _service_label(self) -> str:
        return self.rt.run(["docker", "inspect", SERVICE, "-f",
                            '{{index .Config.Labels "logos.calendar.stamp"}}'], check=False).strip()

    def _service_running(self) -> bool:
        out = self.rt.run(["docker", "ps", "--filter", f"name=^{SERVICE}$", "--format", "{{.Names}}"], check=False)
        return SERVICE in out.split()

    def _up_service(self, people: List[str]) -> bool:
        agents = {n: a for n, a in self.agents().items()}
        household = self.homes(agents)                  # before the agents without a token yet are left out
        tokens = {n: self.token_for(n) for n in agents}
        agents = {n: a for n, a in agents.items() if tokens[n]}  # joins on its first `up`
        if not agents and not people:
            return False
        # With no agent up yet it still runs for the people (13 Dec: on a fresh install the Calendar page said "no
        # calendar for you yet" and the energy budget could not be read until the first `logos-agent up`).
        config = json.dumps(service_config(agents, tokens, people, self._service_password,
                                           self.reader_tokens(people), household,
                                           self.reader_tokens(people, EDITOR), load_extras(self.rt.env, people),
                                           table_levels(self.rt.env), self.origin_key()), indent=1,
                            sort_keys=True, ensure_ascii=False)
        stamp = hashlib.sha256((config + SERVICE_FILE.read_text() + IMAGE).encode()).hexdigest()[:16]
        if self._service_running() and self._service_label() == stamp:
            return False
        for vol in (SERVICE, STATE):
            if self.rt.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
                self.rt.run(["docker", "volume", "create", vol])
        self.rt.run(["docker", "run", "--rm", "-i", "-v", f"{SERVICE}:/v", "-v", f"{STATE}:/s", "alpine:3", "sh", "-c",
                     "cat > /v/config.json && chown -R 1000:1000 /v /s && chmod 0600 /v/config.json && chmod 0700 /s"],
                     input=config)
        self.rt.run(["docker", "rm", "-f", SERVICE], check=False)
        self.rt.run(["docker", "run", "-d", "--name", SERVICE, "--restart", "unless-stopped",
                     "--label", f"logos.calendar.stamp={stamp}", "--network", NETWORK,
                     "--memory", MEMORY, "--read-only", "--tmpfs", "/tmp", "--dns", "127.0.0.1",
                     "-p", f"{self.bind_address()}:{SERVICE_PORT}:{SERVICE_PORT}",
                     "-v", f"{SERVICE}:/data:ro", "-v", f"{STATE}:/state", "-v", f"{SERVICE_FILE}:/app/calendar_service.py:ro",
                     "-e", "CALENDAR_CONFIG=/data/config.json", "-e", f"CALENDAR_PORT={SERVICE_PORT}",
                     "-e", "CALENDAR_STATE=/state",
                     "--entrypoint", PYTHON, IMAGE, "/app/calendar_service.py"])
        for _ in range(30):
            try:
                self.rt.runner.http(f"http://{self.bind_address()}:{SERVICE_PORT}/health", timeout=3)
                return True
            except Exception:
                self.rt.runner.sleep(1)
        raise TimeoutError("the calendar service did not start; see: docker logs " + SERVICE)

    def origin_key(self) -> str:
        """The key (hex) origin tickets are checked with, derived from the alert key; "" when it cannot be made (the
        service then gives the household agent busy times only)."""
        try:
            from gateway import alert_text, origin_ticket
            return origin_ticket.key_for(alert_text.key(self.rt.env)).hex()
        except Exception as err:
            if not getattr(self, "_key_said", False):
                self._key_said = True
                print(f"calendar: the origin-ticket key could not be made ({type(err).__name__}): the household agent "
                      "reads its people's calendars as busy times only until it can", file=sys.stderr)
            return ""

    def reader_tokens(self, people: List[str], kind: str = "") -> Dict[str, str]:
        """Each person's read-only key (made on first use), kept in a 0600 file on this machine; with
        ``kind=EDITOR`` their key for changes they make themselves (kept in the same file as "edit:<name>")."""
        path = readers_file(self.rt.env)
        try:
            tokens = json.loads(path.read_text())
        except (OSError, ValueError):
            tokens = {}
        missing = [p for p in people if not tokens.get(kind + p)]
        if missing:
            for p in missing:
                tokens[kind + p] = secrets.token_urlsafe(32)
            path.parent.mkdir(parents=True, exist_ok=True)
            old = os.umask(0o077)
            try:
                path.write_text(json.dumps(tokens, indent=1, sort_keys=True))
            finally:
                os.umask(old)
            path.chmod(0o600)
        return {p: tokens[kind + p] for p in people}

    def reader_token(self, name: str, kind: str = "") -> str:
        """The person's read-only key, if the calendar service knows them (Home reads with it); with
        ``kind=EDITOR`` their key for their own changes on the Calendar screen."""
        try:
            return str(json.loads(readers_file(self.rt.env).read_text()).get(kind + name) or "")
        except (OSError, ValueError):
            return ""

    def down(self) -> None:
        self.rt.run(["docker", "rm", "-f", SERVICE], check=False)
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)

    # ── people ───────────────────────────────────────────────────────────

    def add_person(self, name: str, display_name: str = "", color: str = "#1565c0",
                   reset: bool = False, password: str = "") -> Optional[Path]:
        """Create (or with ``reset``, re-password) a person. Writes their new password to a 0600
        file and returns its path. Their own calendar and the Household link are created too.

        With ``password`` (F38: the one the person chose when they accepted their invitation), that is
        their calendar password: nothing is written to a file and None is returned."""
        if not NAME_RE.match(name) or name in (SHARED, SERVICE_USER, VIEWS):
            raise CalendarError(f"{name!r} is not a usable name (lowercase letters, digits, dashes)")
        if name in self.people() and not reset:
            raise CalendarError(f"{name} already exists (use scripts/logos-calendar reset-password <name> for a new password)")
        chosen = bool(password)
        password = password or secrets.token_urlsafe(18)
        hashed = self._in_image(HASH, password).strip()
        if not hashed.startswith("$2"):
            raise CalendarError("could not hash the password")
        self._setup({"name": name, "hash": hashed,
                     "props": calendar_props(display_name or name.capitalize(), color)})
        if chosen:
            return None
        path = password_file(self.rt.env, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(password + "\n")
        return path

    def add_calendar(self, owner: str, key: str, name: str, seen_by: Optional[List[str]] = None, colour: str = "",
                     shared_with: Optional[List[str]] = None, agents_too: Optional[List[str]] = None) -> None:
        """A further private calendar of ``owner``'s own (see :data:`Extras`): written to the file on this machine
        (0600), made in the volume, and the calendar service told. Given again, its name, colour and who sees it
        change. ``shared_with``: the people who have access (see it and change its events); None keeps who had it.
        ``agents_too``: those of them whose own agent has it too (4 Dec); None keeps it for those who still have access."""
        people = self.people()
        name = str(name or "").strip()
        if owner not in people:
            raise CalendarError(f"{owner} has no calendar account")
        if not NAME_RE.match(key) or key.startswith("view-") or key in RESERVED_KEYS or key in people:
            raise CalendarError(f"{key!r} is not a usable key (lowercase letters, digits, dashes; not another calendar's or a person's name)")
        if not name:
            raise CalendarError("the calendar needs a name")
        if colour and not COLOUR_RE.match(colour):
            raise CalendarError(f"{colour!r} is not a colour (#rrggbb)")
        unknown = [p for p in list(seen_by or []) + list(shared_with or []) if p not in people]
        if unknown:
            raise CalendarError(f"{', '.join(unknown)}: no calendar account")
        path = extras_file(self.rt.env)
        try:
            raw = json.loads(path.read_text())
        except (OSError, ValueError):
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        if any(c.get("key") == key for o, cals in raw.items() if o != owner for c in cals):
            raise CalendarError(f"{key!r} is already someone else's calendar")
        was = next((c for c in raw.get(owner) or [] if isinstance(c, dict) and c.get("key") == key), {})
        mine = [c for c in raw.get(owner) or [] if c.get("key") != key]
        entry = {"key": key, "name": name, "colour": colour or was.get("colour") or EXTRA_COLOUR,
                 "seen_by": sorted(set(seen_by or []) - {owner})}
        shared = was.get("shared_with") if shared_with is None else shared_with
        if shared:
            entry["shared_with"] = sorted(set(shared) - {owner})
            agents = was.get("agents_too") if agents_too is None else agents_too
            agents = sorted(set(agents or []) & set(entry["shared_with"])) if isinstance(agents, list) else []
            if agents:
                entry["agents_too"] = agents
        mine.append(entry)
        raw[owner] = mine
        self._write_extras(raw)
        self.up()

    def _write_extras(self, raw: Mapping[str, Any]) -> None:
        path = extras_file(self.rt.env)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(raw, indent=1, sort_keys=True, ensure_ascii=False) + "\n")

    def remove_calendar(self, owner: str, key: str) -> None:
        """Take one of ``owner``'s further calendars away: out of the file, so no one sees it any more. Whatever is
        still in it stays in the volume (the Calendar screen moves or deletes its events first)."""
        try:
            raw = json.loads(extras_file(self.rt.env).read_text())
        except (OSError, ValueError):
            raw = {}
        mine = [c for c in (raw.get(owner) if isinstance(raw, dict) else None) or [] if isinstance(c, dict)]
        if not any(c.get("key") == key for c in mine):
            raise CalendarError(f"{owner} has no calendar {key!r}")
        raw[owner] = [c for c in mine if c.get("key") != key]
        if not raw[owner]:
            del raw[owner]
        self._write_extras(raw)
        self.up()

    def new_key(self, name: str) -> str:
        """A key for a calendar made on the Calendar screen: from its name, with a few random letters, so a new
        one never lands on the folder of one deleted before (whose events would come back)."""
        slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower().encode("ascii", "ignore").decode()).strip("-")[:18].strip("-")
        if not slug or not slug[0].isalpha():
            slug = "type"
        return f"{slug}-{secrets.token_hex(2)}"

    def types_for(self, name: str) -> Dict[str, Any]:
        """What the Calendar screen's event types pop-up shows ``name``: the further calendars they own or have
        access to (with who has access), and the people they may give access to (their household's)."""
        people = self.people()
        agents = self.agents()
        household = self.homes(agents)
        extras = load_extras(self.rt.env, people)
        own, _ = extra_calendars(name, extras)
        out = [{"key": k, "name": v["label"], "colour": v["colour"], "owner": v["owner"], "mine": v["owner"] == name,
                "shared_with": v["shared_with"], "agents_too": v["agents_too"]}
               for k, v in list(own.items()) + list(shared_extras(name, extras).items())]
        peers = [p for p in people if p != name and may_see(name, p, household)]
        mine = {str((a.get("calendar") or {}).get("person")) for a in agents.values() if a.get("role") != "household"}
        return {"types": out, "people": [{"username": p, "name": person_label(p, agents), "agent": p in mine}
                                         for p in [name] + peers]}

    def remove_person(self, name: str) -> str:
        """F38: they can no longer sign in, and nobody sees their calendar any more (it stays in the volume).
        Returns their account line (name and password hash), for putting it back with :meth:`restore_person`."""
        if not NAME_RE.match(name) or name in (SHARED, SERVICE_USER, VIEWS):
            raise CalendarError(f"{name!r} is not a usable name")
        self._setup(remove=name)
        return self._removed

    def restore_person(self, line: str) -> None:
        """Put back an account line from :meth:`remove_person`; their calendar was kept, so it is theirs again."""
        name, _, hashed = (line or "").strip().partition(":")
        if not NAME_RE.match(name) or name in (SHARED, SERVICE_USER, VIEWS) or not hashed.startswith("$2"):
            raise CalendarError("that is not a calendar account line")
        self._setup({"name": name, "hash": hashed, "props": calendar_props(name.capitalize(), "#1565c0")})

    def purge_person(self, name: str) -> None:
        """Delete their calendar for good (the history in the volume's git keeps what it was)."""
        if not NAME_RE.match(name) or name in (SHARED, SERVICE_USER, VIEWS):
            raise CalendarError(f"{name!r} is not a usable name")
        self._setup(purge=name)
        path = readers_file(self.rt.env)               # and their read-only key for Home
        try:
            tokens = json.loads(path.read_text())
        except (OSError, ValueError):
            return
        if [tokens.pop(k, None) for k in (name, EDITOR + name)] != [None, None]:
            path.write_text(json.dumps(tokens, indent=1, sort_keys=True))
            path.chmod(0o600)

    def people(self) -> List[str]:
        if self.rt.runner.run(["docker", "volume", "inspect", VOLUME]).returncode != 0:
            return []
        text = self._in_image("import sys,os;p=sys.argv[1];print(open(p).read() if os.path.exists(p) else '')",
                              "", f"{ROOT}/etc/users")
        return sorted(n for n in (l.split(":", 1)[0] for l in text.splitlines() if ":" in l) if n != SERVICE_USER)

    def status(self) -> str:
        if not self.running():
            return "calendar: not running"
        agents = [n for n in sorted(self.agents()) if self.token_for(n)]
        return (f"calendar: running on 127.0.0.1:{PORT} (reach it through tailscale serve)\n"
                f"  people: {', '.join(self.people()) or 'none yet'}\n"
                f"  agents' service: {'running at ' + self.service_url() if self._service_running() else 'not running'}"
                f" ({', '.join(agents) or 'no agents yet'})")
