"""Bringing in an exported agent (10 Dec; docs/agent-export.md, the other half of gateway/agent_export.py).

Asked for by the owner: "import export of agents should be a thing in the onboarding", and, about running set-up
again: "does this redo onboarding wipe my old agent? We don't want that." So someone who joins a household can bring
the agent they had on another Logos, into **their own agent here**, and nobody loses an agent by accident.

**Two steps.** The file is sent and kept in a private place (``<people dir>/imports/<username>/``, 0600 in 0700
folders, at most a day), and opened with its passphrase (:meth:`Importer.open`): what is in it, where it is from, and
what each part would do here. Then the parts that were chosen are put back (:meth:`Importer.apply`). The passphrase is
given again for the second step and kept nowhere in between.

**Nobody loses an agent** (:meth:`Importer.apply`):

- An agent that already has conversations or notes of its own is only touched with ``replace=True``.
- Before anything is written, the agent is stopped and both its volumes are copied whole into
  ``<people dir>/import-copies/<username>/<id>/`` (as a removed person's are kept, gateway/people.py, and for as
  long: 30 days), and read back. If that copy cannot be made, nothing is brought in.
- If a part fails, the volumes are put back from that copy, what was added elsewhere is taken out again, and the
  agent is started as it was.
- The copy can be put back later too (:meth:`Importer.put_back`), which first keeps a copy of what is there then.

**Replace or add, part by part** (:data:`HOW`): the brain and the memories replace what is here (two brains or two
memory files cannot be joined by a machine; the old brain stays in its own git history, in a branch); conversations
only come into an agent that has none (two records of conversations cannot be joined, and the agent's open
conversations point into the one it has); everything else only adds, and never writes over what is here.

**Ids of the other Logos** never arrive: scheduled jobs speak in this agent's own chat (or nowhere, without chat),
the jobs Logos makes itself are left out (it makes its own at the next start), and the rooms, threads and people of
another chat server are taken out of the conversations.

Every tar is unpacked through :func:`agent_export.check_member`: what a helper container unpacks is a tar written
here from the members that passed, never the file's own. The work is blocking and goes through the runtime's runner,
as the export's does, so the tests need no docker. The routes are gateway/agent_import_api.py.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import tarfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from gateway import agent_export as ax

logger = logging.getLogger(__name__)

KEEP_DAYS = 30                          # the copy of the agent as it was (gateway/people.py GRAVE_DAYS)
UPLOAD_KEEP_S = 86400                   # a file sent and never brought in
MAX_BYTES = 200 << 30                   # no file is larger than this, whatever the disk has
INITIAL_COMMITS = 1                     # a brain nobody has written in: "Start the brain"
SANDBOX_UID = "10000:10000"             # gateway/agent_runtime.py SANDBOX_UID
MISSING = "Missing"
UPLOAD = "upload" + ax.SUFFIX
_JSON_CAP = {"definition": 1 << 20, "lists": 16 << 20, "voice": 64 << 20}
_JOBS_CAP = 16 << 20
_BOX_CAP = 1 << 20
_BOX_FILE = re.compile(r"^([0-9a-f]{8})\.json$")
_CAL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@%+=~-]{0,199}$")
_SERVER = re.compile(r"^[A-Za-z0-9.:\[\]-]{1,255}$")

#: What each part does to what is here: (replace or add, in a few words for the page).
HOW: Dict[str, Tuple[str, str]] = {
    "definition": ("add", "Its name only"),
    "brain": ("replace", "Replaces its brain; the old one stays in its history"),
    "memories": ("replace", "Replaces its memories; adds its own scheduled jobs"),
    "conversations": ("replace", "Only into an agent with no conversations yet"),
    "skills": ("add", "Adds the skills that are not here"),
    "vault": ("add", "Adds the files that are not here"),
    "calendar": ("add", "Adds the events that are not here"),
    "lists": ("add", "Adds the lists that are not here"),
    "voice": ("add", "Only when they have no voice profile here"),
    "mail": ("add", "Adds the mailboxes that are not here"),
}
#: The parts that live in the agent's own two volumes.
IN_VOLUMES = ("brain", "memories", "conversations", "skills", "vault")


class Refused(ax.ExportError):
    """Not brought in, and why, in words for whoever asked. ``code``: a word the page can act on."""

    def __init__(self, message: str, code: str = "refused") -> None:
        super().__init__(message)
        self.code = code


# ── where things are kept ───────────────────────────────────────────────────────────────────────────────────────

def folder(env: Mapping[str, str]) -> Path:
    """``<people dir>/imports``: for each person the one file they sent (0600) and what was said of it."""
    from gateway.agent_runtime import people_dir
    return people_dir(env) / "imports"


def copies_folder(env: Mapping[str, str]) -> Path:
    """``<people dir>/import-copies``: the agents as they were before something was brought into them."""
    from gateway.agent_runtime import people_dir
    return people_dir(env) / "import-copies"


# A person's folder is made (or found) just before something is put in it, and the sweep takes the empty ones away:
# 13 Dec, a sweep run between the two took the folder from under a file being sent (the send failed with a 500). So
# making one marks it as just used, under this lock, and the sweep takes only a folder empty and unused for a while.
_FOLDERS = threading.Lock()
FOLDER_GRACE_S = 600


def _dir(root: Path, username: str, make: bool = False) -> Path:
    if not ax.NAME_RE.match(username or ""):
        raise Refused("not a username")
    d = root / username
    if make:
        with _FOLDERS:
            d.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.utime(d)
        for p in (root.parent, root, d):
            os.chmod(p, 0o700)
    return d


def _drop_if_unused(d: Path, now: float) -> None:
    """Take away a person's folder that is empty and has not been used for :data:`FOLDER_GRACE_S`."""
    with _FOLDERS:
        try:
            if not any(d.iterdir()) and now - d.stat().st_mtime > FOLDER_GRACE_S:
                d.rmdir()
        except OSError:
            pass


def _write(path: Path, data: Any) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)


def _read(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def room(env: Mapping[str, str]) -> int:
    """The largest file that can be taken now: half of what the disk has free (the parts are unpacked beside it,
    and the agent is copied first), and never more than :data:`MAX_BYTES`."""
    root = folder(env)
    at = root
    while not at.exists() and at != at.parent:
        at = at.parent
    try:
        free = shutil.disk_usage(at).free
    except OSError:
        return 0
    return max(0, min(MAX_BYTES, free // 2))


def begin_upload(env: Mapping[str, str], username: str) -> Tuple[str, Path]:
    """A new file is coming: whatever they sent before is forgotten. ``(its id, where to write it)``."""
    d = _dir(folder(env), username, make=True)
    forget_upload(env, username)
    return secrets.token_hex(8), d / f"{UPLOAD}.part"


def finish_upload(env: Mapping[str, str], username: str, upload_id: str, by: str = "", now: Optional[float] = None) -> dict:
    d = _dir(folder(env), username)
    part = d / f"{UPLOAD}.part"
    os.chmod(part, 0o600)
    os.replace(part, d / UPLOAD)
    meta = {"id": upload_id, "username": username, "bytes": (d / UPLOAD).stat().st_size,
            "sent": int(time.time() if now is None else now), "by": by}
    _write(d / "upload.json", meta)
    return meta


def upload_of(env: Mapping[str, str], username: str, upload_id: Optional[str] = None) -> Optional[dict]:
    """What is known of the file they sent (and, with ``upload_id``, only if it is that one)."""
    d = _dir(folder(env), username)
    meta = _read(d / "upload.json")
    if not meta or not (d / UPLOAD).is_file() or not ax.ID_RE.match(str(meta.get("id") or "")):
        return None
    if upload_id is not None and meta["id"] != upload_id:
        return None
    return meta


def forget_upload(env: Mapping[str, str], username: str) -> bool:
    d = _dir(folder(env), username)
    was = False
    for p in (d / UPLOAD, d / f"{UPLOAD}.part", d / "upload.json"):
        if p.exists():
            p.unlink()
            was = True
    return was


def copies(env: Mapping[str, str], username: str) -> List[dict]:
    """The copies kept of this person's agent as it was, newest first."""
    d = _dir(copies_folder(env), username)
    out = []
    for p in sorted(d.iterdir()) if d.is_dir() else []:
        meta = _read(p / "meta.json") if p.is_dir() and ax.ID_RE.match(p.name) else None
        if meta and meta.get("complete"):
            out.append(meta)
    return sorted(out, key=lambda m: -float(m.get("made") or 0))


def set_copy_aside(env: Mapping[str, str], username: str, copy_id: str) -> Optional[Path]:
    """One rename, so that a copy is no longer one from this moment (:func:`copies` lists only folders named as an
    id): where it is now, or None when there is no such copy. :func:`delete_aside` deletes it."""
    d = _dir(copies_folder(env), username)
    if not ax.ID_RE.match(copy_id or "") or not any(c["id"] == copy_id for c in copies(env, username)):
        return None
    aside = d / f".gone-{copy_id}"
    try:
        os.rename(d / copy_id, aside)
    except OSError:
        return None
    return aside


def delete_aside(aside: Path) -> None:
    """What :func:`set_copy_aside` set aside, deleted, with their folder of copies when it was the last."""
    shutil.rmtree(aside, ignore_errors=True)
    try:
        aside.parent.rmdir()
    except OSError:
        pass


def delete_copy(env: Mapping[str, str], username: str, copy_id: str) -> bool:
    """Delete one copy now, before its 30 days are over. False when there is no such copy."""
    aside = set_copy_aside(env, username, copy_id)
    if aside is None:
        return False
    delete_aside(aside)
    return True


def sweep(env: Mapping[str, str], now: Optional[float] = None) -> int:
    """Delete the copies of more than :data:`KEEP_DAYS` ago, and the files sent more than a day ago that were never
    brought in (with what a run that died left behind). How many copies went. Never raises."""
    now = time.time() if now is None else now
    gone = 0
    try:
        for d in [p for p in copies_folder(env).iterdir() if p.is_dir()]:
            for c in [p for p in d.iterdir() if p.is_dir()]:
                meta = _read(c / "meta.json") or {}
                after = float(meta.get("delete_after") or 0) or c.stat().st_mtime + KEEP_DAYS * 86400
                if now > after:
                    shutil.rmtree(c, ignore_errors=True)
                    gone += 1 if meta.get("complete") else 0
            _drop_if_unused(d, now)
    except OSError:
        pass
    try:
        for d in [p for p in folder(env).iterdir() if p.is_dir()]:
            for p in list(d.iterdir()):
                if now - p.stat().st_mtime <= UPLOAD_KEEP_S:
                    continue
                if p.is_dir() and p.name.startswith(".work-"):
                    shutil.rmtree(p, ignore_errors=True)
                elif p.is_file():
                    p.unlink()
            _drop_if_unused(d, now)
    except OSError:
        pass
    return gone


# ── is the file one this Logos can take ─────────────────────────────────────────────────────────────────────────

def _numbers(text: str) -> Optional[Tuple[int, ...]]:
    m = re.search(r"\d+(?:\.\d+)*", text or "")
    return tuple(int(x) for x in m.group(0).split(".")) if m else None


def _newer(theirs: str, ours: str) -> bool:
    a, b = _numbers(theirs), _numbers(ours)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def _image(text: str) -> Tuple[str, str]:
    """("hermes-agent", "v0.23.1") of "registry.example.org/x/hermes-agent:v0.23.1"."""
    last = str(text or "").split("@")[0].rsplit("/", 1)[-1]
    name, _, tag = last.partition(":")
    return name, tag


def check_versions(manifest: Mapping[str, Any], ours: Mapping[str, str]) -> None:
    """:class:`Refused` for a file from a newer Logos, or whose agent ran a newer (or another) agent image, than
    this one has: what it holds may be in a shape this one does not know."""
    theirs = str(manifest.get("logos") or "")
    if _newer(theirs, ours.get("logos") or ""):
        raise Refused(f"The file was made by a newer Logos ({theirs}) than this one ({ours.get('logos')}). "
                      "Update this Logos, then bring it in.", "newer")
    (their_name, their_tag), (our_name, our_tag) = _image(str(manifest.get("agent_image") or "")), _image(ours.get("agent_image") or "")
    if their_name and our_name and their_name != our_name:
        raise Refused(f"The file is of another kind of agent ({their_name}) than this Logos runs ({our_name}).", "newer")
    if _newer(their_tag, our_tag):
        raise Refused(f"The file's agent ran a newer version ({their_tag}) than the agents here ({our_tag}). "
                      "Update this Logos, then bring it in.", "newer")


# ── reading the parts, through check_member ─────────────────────────────────────────────────────────────────────

def _plain(name: str) -> str:
    while name.startswith("./"):
        name = name[2:]
    return "" if name == "." else name.rstrip("/")


def _all(src: Any, cap: int, what: str) -> bytes:
    out = b""
    while True:
        piece = src.read(ax.CHUNK)
        if not piece:
            return out
        out += piece
        if len(out) > cap:
            raise ax.Damaged(f"{what} is larger than it can be")


def _json(src: Any, cap: int, what: str) -> Any:
    try:
        return json.loads(_all(src, cap, what))
    except ValueError:
        raise ax.Damaged(f"{what} cannot be read")


def clean_tar(part: str, kind: str, src: Any, dest: Path, take: Optional[Callable[[str, tarfile.TarInfo, Any], Optional[bool]]] = None) -> List[str]:
    """Read a part's tar once, each member through :func:`agent_export.check_member`, and write what passes to
    ``dest`` as a plain tar of files and folders (owner-only, no owners' names): the only tar a helper unpacks.
    ``take(name, member, file)``: True when it has dealt with the member itself, False to leave it out. The names
    of the files written."""
    names: List[str] = []
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w") as out, \
                tarfile.open(fileobj=src, mode=ax._tar_mode(kind)) as t:
            for member in t:
                ax.check_member(part, member)
                name = _plain(member.name)
                if not name:
                    continue
                f = t.extractfile(member) if member.isfile() else None
                if take is not None:
                    done = take(name, member, f)
                    if done is not None:
                        continue
                info = tarfile.TarInfo(name)
                info.mtime, info.uid, info.gid, info.uname, info.gname = member.mtime, 0, 0, "", ""
                if member.isdir():
                    info.type, info.mode = tarfile.DIRTYPE, 0o700
                    out.addfile(info)
                else:
                    info.size, info.mode = member.size, 0o700 if member.mode & 0o100 else 0o600
                    out.addfile(info, f)
                    names.append(name)
    except (tarfile.TarError, OSError, EOFError) as e:
        raise ax.Damaged(f"{part} does not read back ({type(e).__name__})")
    return names


# ── the scheduled jobs: only the agent's own, speaking here ─────────────────────────────────────────────────────

def _job_list(data: Any) -> List[dict]:
    found = data.get("jobs", data) if isinstance(data, dict) else data
    found = list(found.values()) if isinstance(found, dict) else found
    return [j for j in found if isinstance(j, dict)] if isinstance(found, list) else []


def merge_jobs(here: Optional[str], theirs: str, chat: bool) -> Tuple[Optional[str], List[str], List[str]]:
    """The agent's own scheduled jobs from the file, added to the ones here: ``(the new jobs file or None when it
    stays as it is, the names added, the names left out)``.

    Left out: the jobs Logos makes itself (it makes its own at the next start, with this install's scripts and
    times), a job that runs a script (scripts never travel), and one that is here already (the same id or name).
    A job that spoke in a chat speaks in this agent's own chat (``deliver: matrix``, which is its home room; Logos
    then gives it that chat as its origin, infra/agent-jobs/carry_monitor_state.py) and, with no chat here, nowhere
    (``local``). The room, thread and person it spoke to on the other Logos (``origin``) are dropped."""
    from gateway.agent_runtime import MANAGED_JOBS
    try:
        theirs_data = json.loads(theirs)
    except ValueError:
        raise ax.Damaged("its scheduled jobs cannot be read")
    try:
        here_data = json.loads(here) if here else None
    except ValueError:
        raise Refused("The agent's scheduled jobs here cannot be read, so none were added.")
    have = _job_list(here_data)
    ids, names = {str(j.get("id")) for j in have}, {str(j.get("name")) for j in have if j.get("name")}
    added, left, new = [], [], []
    for job in _job_list(theirs_data):
        label = str(job.get("name") or job.get("id") or "a job")
        jid = str(job.get("id") or "")
        if (not re.match(r"^[0-9A-Za-z_-]{4,64}$", jid) or job.get("name") in MANAGED_JOBS or job.get("script") or job.get("monitor_script")
                or jid in ids or (job.get("name") and str(job["name"]) in names)):
            left.append(label)
            continue
        job = dict(job)
        job.pop("origin", None)
        for key in ("deliver", "failure_deliver"):
            if key in job or key == "deliver":
                was = [w.strip() for w in str(job.get(key) or "local").split(",")]
                job[key] = "matrix" if chat and any(w and w != "local" for w in was) else "local"
        ids.add(jid)
        names.add(str(job.get("name") or ""))
        new.append(job)
        added.append(label)
    if not new:
        return None, added, left
    if isinstance(here_data, dict) and isinstance(here_data.get("jobs"), dict):
        here_data["jobs"].update({j["id"]: j for j in new})
        out: Any = here_data
    elif isinstance(here_data, dict) and isinstance(here_data.get("jobs"), list):
        here_data["jobs"] = here_data["jobs"] + new
        out = here_data
    elif isinstance(here_data, list):
        out = here_data + new
    else:
        out = {"jobs": new}
    return json.dumps(out, indent=2, ensure_ascii=False), added, left


def merge_lists(here: Optional[str], theirs: Any, person: str) -> Tuple[Optional[str], int, int]:
    """Their personal lists from the file, added to the ones here by name: ``(the new file or None, how many were
    added, how many are here already)``. A list here is never changed."""
    try:
        here_data = json.loads(here) if here else {}
    except ValueError:
        raise Refused("Their lists here cannot be read, so none were added.")
    have = [l for l in (here_data.get("lists") if isinstance(here_data, dict) else None) or [] if isinstance(l, dict)]
    names = {str(l.get("name") or "").strip().casefold() for l in have}
    new = []
    kept = 0
    for l in (theirs.get("lists") if isinstance(theirs, dict) else None) or []:
        if not isinstance(l, dict) or not str(l.get("name") or "").strip() or not isinstance(l.get("items", []), list):
            continue
        key = str(l["name"]).strip().casefold()
        if key in names:
            kept += 1
            continue
        names.add(key)
        new.append({**l, "owner": person})
    if not new:
        return None, 0, kept
    return json.dumps({"version": 1, "owner": person, "lists": have + new}, ensure_ascii=False, indent=1), len(new), kept


# ── what the helper containers do ───────────────────────────────────────────────────────────────────────────────

_OWN = f'own() {{ chown -R -h {SANDBOX_UID} "$@" || [ "$(id -u)" != 0 ]; }}'
_NO_LINKS = ('for d in memories cron skills vault vault/files vault/meta; do '
             'if [ -L "/x-home/$d" ]; then echo "link: $d" >&2; exit 5; fi; done')

#: How many things people said to it are in its conversations here: not what a scheduled job was told, nor what one
#: sent into a chat. -1 when the database is not one this can read (then it counts as having some).
COUNT_SAID = (
    "import sqlite3, sys\n"
    "try:\n"
    "    c = sqlite3.connect('file:' + sys.argv[1] + '?mode=ro', uri=True)\n"
    "    try:\n"
    "        n = c.execute(\"select count(*) from messages m join sessions s on s.id = m.session_id where m.role = 'user' \"\n"
    "                      \"and coalesce(s.source, '') != 'cron' and coalesce(m.content, '') not like '[Cron delivery:%'\").fetchone()[0]\n"
    "    except sqlite3.Error:\n"
    "        n = c.execute('select count(*) from messages').fetchone()[0]\n"
    "except sqlite3.Error:\n"
    "    n = -1\n"
    "print(n)\n")

#: The conversations from the file become the agent's: unpacked beside the database, checked, the rooms, threads and
#: people of another chat server taken out (with the conversation's key and origin, which name them too), and only then
#: put in its place (with what the old one left beside it gone). A room is another server's when its id names another
#: server, and, for a room whose id names none (newer rooms: "!" and letters), when the person in it is not of this one.
PUT_CONVERSATIONS = (
    "import gzip, os, shutil, sqlite3, sys\n"
    "src, home, server = sys.argv[1], sys.argv[2], sys.argv[3]\n"
    "tmp = os.path.join(home, 'state.db.import')\n"
    "def clear(base):\n"
    "    for p in (base, base + '-wal', base + '-shm', base + '-journal'):\n"
    "        if os.path.exists(p): os.remove(p)\n"
    "clear(tmp)\n"
    "dropped = 0\n"
    "try:\n"
    "    with gzip.open(src, 'rb') as g, open(tmp, 'wb') as f: shutil.copyfileobj(g, f)\n"
    "    db = sqlite3.connect(tmp)\n"
    "    db.execute('pragma trusted_schema = off')\n"
    "    if db.execute('pragma integrity_check').fetchone()[0] != 'ok': raise ValueError('damaged')\n"
    "    tables = {r[0] for r in db.execute(\"select name from sqlite_master where type = 'table'\")}\n"
    "    if 'messages' not in tables: raise ValueError('no messages')\n"
    "    cols = {r[1]: r[3] for r in db.execute('pragma table_info(sessions)')} if 'sessions' in tables else {}\n"
    "    room, who = \"coalesce(chat_id, '')\", \"coalesce(user_id, '')\"\n"
    "    tests, args = [], []\n"
    "    if 'chat_id' in cols and not server:\n"
    "        tests.append(room + \" like '!%'\")\n"
    "    elif 'chat_id' in cols:\n"
    "        tests.append('(' + room + \" like '!%:%' and \" + room + ' not like ?)')\n"
    "        args.append('%:' + server)\n"
    "        # A newer room's id names no server ('!' and letters only): it is this server's only when the person\n"
    "        # who spoke in it is.\n"
    "        if 'user_id' in cols:\n"
    "            tests.append('(' + room + \" like '!%' and \" + room + \" not like '!%:%' and \" + who + ' not like ?)')\n"
    "            args.append('@%:' + server)\n"
    "        else:\n"
    "            tests.append('(' + room + \" like '!%' and \" + room + \" not like '!%:%')\")\n"
    "    if 'user_id' in cols and not server:\n"
    "        tests.append(who + \" like '@%:%'\")\n"
    "    elif 'user_id' in cols:\n"
    "        tests.append('(' + who + \" like '@%:%' and \" + who + ' not like ?)')\n"
    "        args.append('%:' + server)\n"
    "    if tests:\n"
    "        # session_key and origin_json name the room, thread and person too.\n"
    "        sets = ', '.join('%s = %s' % (c, \"''\" if cols[c] else 'null')\n"
    "                         for c in ('chat_id', 'thread_id', 'user_id', 'session_key', 'origin_json') if c in cols)\n"
    "        dropped = db.execute('update sessions set ' + sets + ' where ' + ' or '.join(tests), args).rowcount\n"
    "        db.commit()\n"
    "    try: db.execute('pragma wal_checkpoint(truncate)')\n"
    "    except sqlite3.Error: pass\n"
    "    db.close()\n"
    "except (OSError, EOFError, ValueError, sqlite3.Error) as e:\n"
    "    clear(tmp)\n"
    "    print('conversations: ' + type(e).__name__, file=sys.stderr)\n"
    "    sys.exit(3)\n"
    "for p in (tmp + '-wal', tmp + '-shm', tmp + '-journal'):\n"
    "    if os.path.exists(p): os.remove(p)\n"
    "dest = os.path.join(home, 'state.db')\n"
    "for p in (dest + '-wal', dest + '-shm', dest + '-journal'):\n"
    "    if os.path.exists(p): os.remove(p)\n"
    "os.chmod(tmp, 0o600)\n"
    "os.replace(tmp, dest)\n"
    "print(dropped)\n")


def _look_script(person: str, has_cal: bool, has_lists: bool) -> str:
    """What is here, read only: how much the brain was written in, the jobs, which vault and calendar files there
    are (so the ones from the file that are here already are never written), the lists."""
    lines = [
        "set -e",
        "G='git -c safe.directory=*'",
        "n=0",
        "if $G -C /x-brain rev-parse -q --verify HEAD >/dev/null 2>&1; then n=$($G -C /x-brain rev-list --count HEAD); fi",
        "echo \"commits=$n\" > /x-out/facts",
        "cd /x-home",
        "for d in memories cron skills vault vault/files vault/meta; do if [ -L \"$d\" ]; then echo \"link=$d\" >> /x-out/facts; fi; done",
        "if [ -f cron/jobs.json ]; then cp cron/jobs.json /x-out/jobs.json; fi",
        ": > /x-out/vault.list",
        "for d in vault/files vault/meta; do if [ -d \"$d\" ]; then find \"$d\" -type f >> /x-out/vault.list; fi; done",
    ]
    if has_cal:
        lines.append(f"if [ -d /x-cal/collections/collection-root/{person} ]; then "
                     f"cd /x-cal/collections/collection-root/{person} && echo calendar=1 >> /x-out/facts && "
                     "find . -type f ! -path '*/.Radicale.cache/*' > /x-out/calendar.list && "
                     "find . -mindepth 1 -maxdepth 1 -type l > /x-out/calendar.links; fi")
    if has_lists:
        lines.append(f"if [ -f /x-lists/{person}.json ]; then cp /x-lists/{person}.json /x-out/lists.json; fi")
    lines.append(f"chown -R {os.getuid()}:{os.getgid()} /x-out")
    return "\n".join(lines)


def _brain_script(branch: str) -> str:
    """The brain from the file becomes the brain: what is here is committed and stays in ``branch``, then the
    working tree and the current branch are the file's. A brain with a link or another repository in it is refused
    before anything changes (exit 4); a bundle that does not read, exit 3."""
    return "\n".join([
        "set -e",
        # Nothing the brain's own settings name is run: no hooks, no watcher, no signing.
        "G='git -c safe.directory=* -c user.name=logos -c user.email=logos@localhost -c core.hooksPath=/dev/null "
        "-c core.fsmonitor=false -c commit.gpgsign=false'",
        "cd /x-brain",
        "if [ ! -d .git ]; then $G init -q -b main .; fi",
        "$G bundle verify -q /x-in/brain.bundle >/dev/null 2>&1 || exit 3",
        "$G fetch -q /x-in/brain.bundle HEAD >/dev/null 2>&1 || exit 3",
        "new=$($G rev-parse FETCH_HEAD)",
        "if $G ls-tree -r \"$new\" | grep -Eq '^(120000|160000) '; then exit 4; fi",
        "if $G rev-parse -q --verify HEAD >/dev/null 2>&1; then",
        "  $G add -A",
        "  $G diff --cached --quiet || $G commit -q -m 'Before another brain was brought in'",
        f"  $G branch -f {branch} HEAD",
        "fi",
        "$G reset -q --hard \"$new\"",
        f"chown -R -h {SANDBOX_UID} /x-brain || [ \"$(id -u)\" != 0 ]",
    ])


def _memories_script(memories: bool, jobs: bool) -> str:
    lines = ["set -e", _OWN, _NO_LINKS]
    if memories:
        lines += ["rm -rf /x-home/memories", "tar -C /x-home -xf /x-in/memories.tar", "own /x-home/memories"]
    if jobs:
        lines += ["mkdir -p /x-home/cron", "cp /x-in/jobs-new.json /x-home/cron/jobs.json.import",
                  "chmod 600 /x-home/cron/jobs.json.import", "own /x-home/cron/jobs.json.import",
                  "mv /x-home/cron/jobs.json.import /x-home/cron/jobs.json"]
    return "\n".join(lines)


#: A skill is a folder with a SKILL.md: each one from the file that has no folder of that name here is copied in
#: whole, and one that is here is left exactly as it is (never two skills mixed in one folder).
_SKILLS_SCRIPT = "\n".join([
    "set -e", _OWN, _NO_LINKS,
    "rm -rf /x-home/.import-skills", "mkdir /x-home/.import-skills",
    "tar -C /x-home/.import-skills -xf /x-in/skills.tar",
    "cd /x-home/.import-skills", ": > .added", ": > .here",
    "if [ -d skills ]; then find skills -name SKILL.md | sort | while IFS= read -r f; do d=$(dirname \"$f\"); "
    "if [ -e \"/x-home/$d\" ] || [ -L \"/x-home/$d\" ]; then echo \"$d\" >> .here; else "
    "mkdir -p \"/x-home/$(dirname \"$d\")\" && cp -R \"$d\" \"/x-home/$d\" && echo \"$d\" >> .added; fi; done; fi",
    "echo \"added=$(wc -l < .added | tr -d ' ')\"", "echo \"here=$(wc -l < .here | tr -d ' ')\"",
    "cd /x-home", "rm -rf /x-home/.import-skills", "if [ -d skills ]; then own /x-home/skills; fi",
])

_VAULT_SCRIPT = "\n".join(["set -e", _OWN, _NO_LINKS, "tar -C /x-home -xf /x-in/vault.tar",
                           "if [ -d /x-home/vault ]; then own /x-home/vault; fi"])


def _calendar_script(person: str) -> str:
    """The events that are not here, into their folder on the calendar server, as its own files are owned, and
    committed in its history as every change there is."""
    return "\n".join([
        "set -e",
        f"cd /x-cal/collections/collection-root/{person}",
        "o=$(stat -c %u:%g .)",
        "tar -xf /x-in/calendar.tar",
        "find . ! -type l -user \"$(id -u)\" -exec chown \"$o\" {} +",
        "cd /x-cal/collections",
        "G='git -c safe.directory=* -c user.name=Logos -c user.email=logos@logos.invalid'",
        f"if [ -d .git ]; then $G add -A -- collection-root/{person} && "
        f"($G diff --cached --quiet || $G commit -q -m 'Calendars brought in for {person}'); fi",
    ])


def _calendar_undo_script(person: str) -> str:
    return "\n".join([
        "set -e",
        f"cd /x-cal/collections/collection-root/{person}",
        "while IFS= read -r f; do rm -f -- \"./$f\"; done < /x-in/calendar-added.list",
        "find . -mindepth 1 -depth -type d -empty -exec rmdir {} +",
        "cd /x-cal/collections",
        "G='git -c safe.directory=* -c user.name=Logos -c user.email=logos@logos.invalid'",
        f"if [ -d .git ]; then $G add -A -- collection-root/{person} && "
        f"($G diff --cached --quiet || $G commit -q -m 'Calendars brought in for {person}: taken out again'); fi",
    ])


def _lists_script(person: str, file: Optional[str]) -> str:
    """Their lists file, written whole beside the one that is there and moved over it (``file`` None: there was
    none before, so there is none again). It fails, and changes nothing, when a folder is where the file or the
    one written beside it should be: ``cp`` and ``mv`` would put the file inside that folder and say it went well."""
    t, d = f"/x-lists/.{person}.import", f"/x-lists/{person}.json"
    clear = f'if [ -d {t} ] || [ -d {d} ]; then echo "a folder is in the way of their lists" >&2; exit 4; fi'
    if file is None:
        return "\n".join(["set -e", clear, f"rm -f {d}"])
    return "\n".join([
        "set -e", clear, "o=$(stat -c %u:%g /x-lists)", f"trap 'rm -f {t}' EXIT",
        f"cp -T /x-in/{file} {t}", f"chmod 600 {t}", f"chown \"$o\" {t}", f"mv -T {t} {d}",
    ])


# ── the work ────────────────────────────────────────────────────────────────────────────────────────────────────

class Importer:
    """The blocking work of bringing an agent in. ``runtime``: an AgentRuntime (its runner is the only door to
    docker). ``mail_changed``: called after a mailbox was added (by default the mail service takes its new list)."""

    def __init__(self, runtime: Any, auth_db: Any, now: Callable[[], float] = time.time,
                 mail_changed: Optional[Callable[[], None]] = None) -> None:
        self.rt, self.db, self.now = runtime, auth_db, now
        self.env = runtime.env
        self.exporter = ax.Exporter(runtime, auth_db, now=now)
        self._mail_changed = mail_changed

    # ── who, and what they have here ──

    def agent_of(self, username: str) -> Optional[str]:
        return self.exporter.agent_of(username)

    def why_not(self, username: str) -> Optional[str]:
        """Why nothing can be brought into this person's agent, or None."""
        agent = self.agent_of(username)
        if not agent:
            return "They have no agent of their own here."
        from gateway.agent_runtime import volumes
        if not all(self.exporter._has_volume(v) for v in volumes(agent)):
            return "Their agent has not been started yet. Try again once it is running."
        return None

    def _ctx(self, username: str) -> Dict[str, Any]:
        username = str(username or "").lower()
        why = self.why_not(username)
        if why:
            raise Refused(why, "no_agent")
        from gateway.agent_runtime import volumes
        name = self.agent_of(username)
        agent = self.rt.load(name)
        cal = agent.get("calendar") if isinstance(agent.get("calendar"), dict) else {}
        person = str(cal.get("person") or username)
        if not ax.NAME_RE.match(person):
            person = username
        mail = agent.get("mail") if isinstance(agent.get("mail"), dict) else {}
        matrix = agent.get("matrix") if isinstance(agent.get("matrix"), dict) else {}
        server = ""
        for mxid in (matrix.get("home_room"), (agent.get("person") or {}).get("matrix_id") if isinstance(agent.get("person"), dict) else "",
                     *(matrix.get("allowed_users") or [] if isinstance(matrix.get("allowed_users"), list) else [])):
            if isinstance(mxid, str) and ":" in mxid and _SERVER.match(mxid.split(":", 1)[1]):
                server = mxid.split(":", 1)[1]
                break
        home, brain = volumes(name)
        return {"username": username, "agent": name, "definition": agent, "person": person, "home": home, "brain": brain,
                "chat": bool(matrix.get("enabled")), "server": server,
                "mail": str(mail.get("person") or username) if mail.get("enabled") else "",
                "has_cal": self.exporter._has_volume("logos-calendar"), "has_lists": self.exporter._has_volume("logos-lists")}

    def _run(self, argv: List[str], what: str, codes: Optional[Mapping[int, str]] = None) -> str:
        p = self.rt.runner.run(argv)
        if p.returncode != 0:
            tail = str(p.stderr or p.stdout or "").strip()[-300:]
            logger.warning("agent import: %s failed (%s): %s", what, p.returncode, tail)
            if codes and p.returncode in codes:
                raise ax.Damaged(codes[p.returncode])
            raise Refused(f"{what} could not be put back.")
        return str(p.stdout or "")

    def _helper(self, mounts: List[str], script: str) -> List[str]:
        return ["docker", "run", "--rm", "--network", "none", "--entrypoint", "sh", *mounts, ax.HELPER, "-c", script]

    def _look(self, ctx: Mapping[str, Any], out: Path) -> Dict[str, Any]:
        """What the agent has here, into ``out`` (the jobs, the lists, which files) and as a few facts."""
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(mode=0o700, parents=True)
        mounts = ["-v", f"{ctx['brain']}:/x-brain:ro", "-v", f"{ctx['home']}:/x-home:ro", "-v", f"{out}:/x-out"]
        if ctx["has_cal"]:
            mounts += ["-v", "logos-calendar:/x-cal:ro"]
        if ctx["has_lists"]:
            mounts += ["-v", "logos-lists:/x-lists:ro"]
        p = self.rt.runner.run(self._helper(mounts, _look_script(ctx["person"], ctx["has_cal"], ctx["has_lists"])))
        if p.returncode != 0:
            logger.warning("agent import: looking at %s failed: %s", ctx["agent"], str(p.stderr or "").strip()[-300:])
            raise Refused("The agent here could not be read just now.")
        facts: Dict[str, Any] = {"links": []}
        try:
            for line in (out / "facts").read_text().splitlines():
                key, _, value = line.partition("=")
                if key == "link":
                    facts["links"].append(value)
                else:
                    facts[key] = value
        except OSError:
            raise Refused("The agent here could not be read just now.")
        # Writable only because a reader of a database in WAL mode needs its -shm file; nothing is written to it.
        p = self.rt.runner.run(["docker", "run", "--rm", "--network", "none", "-u", "0", "-v", f"{ctx['home']}:/x-home",
                                "--entrypoint", "sh", ax.SQLITE_HELPER, "-c",
                                "test -f /x-home/state.db || { echo 0; exit 0; }; python3 -c \"$0\" /x-home/state.db", COUNT_SAID])
        try:
            said = int(str(p.stdout or "").strip().splitlines()[-1]) if p.returncode == 0 else -1
        except (ValueError, IndexError):
            said = -1
        try:
            commits = int(facts.get("commits") or 0)
        except ValueError:
            commits = INITIAL_COMMITS + 1
        getter = getattr(self.db, "get_voice_prints", None)
        try:
            voice = bool((getter() if getter else {}).get(ctx["username"]))
        except Exception:
            voice = False
        return {"conversations": said, "brain_commits": max(0, commits - INITIAL_COMMITS),
                "fresh": said == 0 and commits <= INITIAL_COMMITS, "calendar": facts.get("calendar") == "1",
                "links": facts["links"], "voice": voice}

    def state(self, username: str) -> Dict[str, Any]:
        """For the page: whether their agent is new, and what it has (a number of things said to it, a number of
        times its brain was written in)."""
        ctx = self._ctx(username)
        d = _dir(folder(self.env), ctx["username"], make=True)
        work = d / f".work-look-{secrets.token_hex(4)}"
        try:
            facts = self._look(ctx, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return {"fresh": facts["fresh"], "has": {"conversations": facts["conversations"], "brain_commits": facts["brain_commits"]}}

    def _cannot(self, ctx: Mapping[str, Any], facts: Mapping[str, Any]) -> Dict[str, str]:
        """The parts that cannot be brought in here, each with why."""
        out: Dict[str, str] = {}
        if facts["conversations"] != 0:
            out["conversations"] = "This agent has conversations of its own; two records of conversations cannot be joined."
        if not ctx["has_cal"] or not facts["calendar"]:
            out["calendar"] = "They have no calendar here."
        if not ctx["has_lists"]:
            out["lists"] = "Personal lists are not set up here."
        if facts["voice"]:
            out["voice"] = "They have a voice profile here already."
        if not ctx["mail"]:
            out["mail"] = "Email is not set up for their agent here."
        return out

    # ── step one: what is in the file ──

    def _reader(self, username: str, upload_id: str, passphrase: str) -> Tuple[ax.Reader, dict, dict]:
        meta = upload_of(self.env, username, upload_id)
        if not meta:
            raise Refused("That file is no longer here. Send it again.", "no_file")
        reader = ax.Reader(_dir(folder(self.env), username) / UPLOAD, passphrase)
        manifest = reader.manifest()
        check_versions(manifest, ax.versions(Path(getattr(self.rt, "repo", "."))))
        return reader, manifest, meta

    def open(self, username: str, upload_id: str, passphrase: str) -> Dict[str, Any]:
        """Open the file they sent and read all of it (:meth:`agent_export.Reader.verify`). What it is, what is in
        it, and what each part would do here. :class:`agent_export.ExportError` says why not, as it is."""
        ctx = self._ctx(username)
        reader, manifest, meta = self._reader(ctx["username"], upload_id, passphrase)
        reader.verify()
        work = _dir(folder(self.env), ctx["username"]) / f".work-look-{secrets.token_hex(4)}"
        try:
            facts = self._look(ctx, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        cannot = self._cannot(ctx, facts)
        known = {name: what for name, _file, _kind, what in ax.PARTS}
        parts = []
        for e in manifest["parts"]:
            name = str(e.get("name") or "") if isinstance(e, dict) else ""
            if name not in known:
                continue
            parts.append({"name": name, "what": known[name], "bytes": int(e.get("bytes") or 0), "how": HOW[name][0],
                          "does": HOW[name][1], "can": name not in cannot,
                          **({"why_not": cannot[name]} if name in cannot else {}),
                          **({"credential": True} if name in ax.CREDENTIALS else {})})
        return {"id": meta["id"], "bytes": meta["bytes"],
                "from": {k: manifest.get(k) for k in ("username", "display_name", "agent_display_name", "logos", "agent_image", "created", "exported_by")},
                "parts": parts, "fresh": facts["fresh"],
                "has": {"conversations": facts["conversations"], "brain_commits": facts["brain_commits"]},
                "needs_replace": not facts["fresh"], "keep_days": KEEP_DAYS}

    # ── step two: putting the chosen parts back ──

    def _chosen(self, manifest: Mapping[str, Any], parts: Any) -> List[str]:
        there = [str(e.get("name")) for e in manifest["parts"] if isinstance(e, dict)]
        if not isinstance(parts, (list, tuple)) or not parts or not all(isinstance(p, str) for p in parts):
            raise Refused("Say which parts to bring in.", "no_parts")
        unknown = [p for p in parts if p not in there or p not in HOW]
        if unknown:
            raise Refused(f"The file has no {unknown[0]}.", "no_parts")
        return [name for name, _f, _k, _w in ax.PARTS if name in parts]

    def _may(self, ctx: Mapping[str, Any], facts: Mapping[str, Any], chosen: List[str], replace: bool) -> None:
        if facts["links"]:
            raise Refused("The agent's storage here has a link where a folder should be; nothing was brought in.", "storage")
        cannot = self._cannot(ctx, facts)
        for name in chosen:
            if name in cannot:
                raise Refused(cannot[name] + " Leave that part out.", "part")
        if not facts["fresh"] and not replace:
            raise Refused("This agent already has conversations or notes of its own. Say that they may be replaced; "
                          f"a copy of the agent as it is now is kept for {KEEP_DAYS} days.", "needs_replace")

    def check(self, username: str, upload_id: str, passphrase: str, parts: Any, replace: bool = False) -> List[str]:
        """Everything that can refuse before the agent is touched: the file, the parts, the agent as it is now.
        The parts, in the order they are put back."""
        ctx = self._ctx(username)
        _reader, manifest, _meta = self._reader(ctx["username"], upload_id, passphrase)
        chosen = self._chosen(manifest, parts)
        work = _dir(folder(self.env), ctx["username"]) / f".work-look-{secrets.token_hex(4)}"
        try:
            self._may(ctx, self._look(ctx, work), chosen, bool(replace))
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return chosen

    def _phase(self, name: str) -> str:
        try:
            return str(self.rt.phase(name))
        except Exception:
            return ""

    def _stop(self, name: str) -> bool:
        """Stop the agent if it runs (an agent stopped on purpose, or never started, is left so). Whether it was."""
        if self._phase(name) in (MISSING, "Stopped"):
            return False
        self.rt.down(name)
        return True

    def _start(self, name: str, notes: List[str]) -> None:
        try:
            if self.rt.up(name, load_model=False) != 0:
                notes.append("The agent did not start again; see Agents.")
        except Exception as e:
            logger.warning("agent import: %s did not start again: %s", name, type(e).__name__)
            notes.append("The agent did not start again; see Agents.")

    def _extract(self, reader: ax.Reader, chosen: List[str], work: Path, now: Path, ctx: Mapping[str, Any]) -> Dict[str, Any]:
        """One reading of the file: each chosen part into ``work``, in the shape it is put back in."""
        got: Dict[str, Any] = {}

        def lines(name: str) -> set:
            try:
                return {_plain(l) for l in (now / name).read_text().splitlines() if _plain(l)}
            except OSError:
                return set()
        for entry, src in reader.parts():
            name, kind = str(entry.get("name")), str(entry.get("kind"))
            if name not in chosen:
                continue
            if name in _JSON_CAP:
                got[name] = _json(src, _JSON_CAP[name], name)
            elif name == "brain":
                self._save(src, work / "brain.bundle")
                got[name] = True
            elif name == "conversations":
                self._save(src, work / "state.db.gz")
                got[name] = True
            elif name == "memories":
                jobs: List[bytes] = []

                def take(n: str, member: tarfile.TarInfo, f: Any) -> Optional[bool]:
                    if n == "cron/jobs.json" and f is not None:
                        jobs.append(_all(f, _JOBS_CAP, "its scheduled jobs"))
                        return True
                    return None if n == "memories" or n.startswith("memories/") else False
                files = clean_tar(name, kind, src, work / "memories.tar", take)
                got[name] = {"files": len(files), "jobs": jobs[0].decode("utf-8", "replace") if jobs else None}
            elif name == "skills":
                got[name] = {"files": len(clean_tar(name, kind, src, work / "skills.tar"))}
            elif name == "vault":
                here = lines("vault.list")
                dirs = {d for f in here for d in _parents(f)}
                seen = {"here": 0}

                def take(n: str, member: tarfile.TarInfo, f: Any) -> Optional[bool]:      # noqa: F811
                    if member.isdir():
                        return False if n in dirs else None
                    if n in here:
                        seen["here"] += 1 if n.startswith("vault/files/") else 0
                        return False
                    return None
                files = clean_tar(name, kind, src, work / "vault.tar", take)
                got[name] = {"added": len([f for f in files if f.startswith("vault/files/")]), "here": seen["here"]}
            elif name == "calendar":
                here, links = lines("calendar.list"), lines("calendar.links")
                dirs = {d for f in here for d in _parents(f)}
                seen = {"here": 0, "left": 0}

                def take(n: str, member: tarfile.TarInfo, f: Any) -> Optional[bool]:      # noqa: F811
                    bits = n.split("/")
                    if member.isdir():
                        return False if n in dirs or len(bits) != 1 or not _CAL_NAME.match(n) or n in links else None
                    # A calendar is a folder of events (and what it is called); a folder that is a link here is the
                    # household's calendar, never theirs to write into.
                    if (len(bits) != 2 or not all(_CAL_NAME.match(b) or b == ".Radicale.props" for b in bits) or bits[0] in links
                            or bits[0].startswith(".") or not (bits[1].endswith(".ics") or bits[1] == ".Radicale.props")):
                        seen["left"] += 1
                        return False
                    if n in here:
                        seen["here"] += 0 if bits[1] == ".Radicale.props" else 1
                        return False
                    return None
                files = clean_tar(name, kind, src, work / "calendar.tar", take)
                (work / "calendar-added.list").write_text("".join(f + "\n" for f in files))
                got[name] = {"added": len([f for f in files if f.endswith(".ics")]), "here": seen["here"], "left": seen["left"],
                             "files": len(files)}
            elif name == "mail":
                boxes: Dict[str, dict] = {}

                def take(n: str, member: tarfile.TarInfo, f: Any) -> Optional[bool]:      # noqa: F811
                    m = _BOX_FILE.match(n)
                    if m and f is not None:
                        try:
                            box = json.loads(_all(f, _BOX_CAP, "a mailbox"))
                        except ValueError:
                            raise ax.Damaged("a mailbox connection cannot be read")
                        if isinstance(box, dict):
                            boxes[m.group(1)] = box
                    return False
                clean_tar(name, kind, src, work / "mail.tar", take)
                (work / "mail.tar").unlink(missing_ok=True)
                got[name] = boxes
        missing = [n for n in chosen if n not in got]
        if missing:
            raise ax.Damaged(f"{missing[0]} is not in it")
        return got

    @staticmethod
    def _save(src: Any, dest: Path) -> None:
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(src, out, ax.CHUNK)

    # ── the copy of the agent as it was ──

    def _keep(self, ctx: Mapping[str, Any], now_dir: Path, by: str, why: str, source: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        """Both volumes of the agent, whole, into a new folder of copies, read back; with their lists and the
        choices made for the agent on its settings page. :class:`Refused` when any of it could not be kept (and
        then nothing of the copy stays)."""
        from gateway import agent_settings
        copy_id = secrets.token_hex(8)
        d = _dir(copies_folder(self.env), ctx["username"], make=True) / copy_id
        d.mkdir(mode=0o700)
        made = int(self.now())
        meta: Dict[str, Any] = {"id": copy_id, "username": ctx["username"], "agent": ctx["agent"], "made": made,
                                "delete_after": made + KEEP_DAYS * 86400, "by": by, "why": why, "files": {}}
        if source:
            meta["from"] = {k: source.get(k) for k in ("username", "agent_display_name", "created")}
        try:
            for vol, file, flags in ((ctx["brain"], "brain.tar.gz", "-czf"), (ctx["home"], "home.tar", "-cf")):
                p = self.rt.runner.run(self._helper(["-v", f"{vol}:/x-vol:ro", "-v", f"{d}:/x-out"],
                                                    f"tar -C /x-vol {flags} /x-out/{file} . && chown {os.getuid()}:{os.getgid()} /x-out/{file}"))
                if p.returncode != 0 or not (d / file).is_file():
                    logger.warning("agent import: the copy of %s failed: %s", vol, str(p.stderr or "").strip()[-300:])
                    raise Refused("copy")
                os.chmod(d / file, 0o600)
                try:
                    with tarfile.open(d / file, mode="r|*") as t:
                        count = sum(1 for _ in t)
                except (tarfile.TarError, OSError, EOFError):
                    raise Refused("copy")
                meta["files"][file] = {"bytes": (d / file).stat().st_size, "entries": count}
            if (now_dir / "lists.json").is_file():
                shutil.copyfile(now_dir / "lists.json", d / "lists.json")
                os.chmod(d / "lists.json", 0o600)
            meta["settings"] = agent_settings.overlay(self.env, ctx["agent"])
            meta["bytes"] = sum(f["bytes"] for f in meta["files"].values())
            meta["complete"] = True
            _write(d / "meta.json", meta)
        except BaseException as e:
            shutil.rmtree(d, ignore_errors=True)
            if isinstance(e, Refused) or not isinstance(e, Exception):
                raise
            logger.warning("agent import: the copy of %s failed: %s", ctx["agent"], type(e).__name__)
            raise Refused("copy")
        return meta

    def _volumes_back(self, ctx: Mapping[str, Any], copy_id: str) -> None:
        """Both volumes as the copy has them: emptied, then unpacked."""
        d = _dir(copies_folder(self.env), ctx["username"]) / copy_id
        for vol, file, flags in ((ctx["brain"], "brain.tar.gz", "-xzf"), (ctx["home"], "home.tar", "-xf")):
            if not (d / file).is_file():
                raise Refused(f"The copy has no {file}.")
            self._run(self._helper(["-v", f"{vol}:/x-vol", "-v", f"{d}:/x-in:ro"],
                                   f"set -e\nfind /x-vol -mindepth 1 -maxdepth 1 -exec rm -rf {{}} +\ntar -C /x-vol {flags} /x-in/{file}"),
                      "The agent as it was")

    # ── each part ──

    def _put_definition(self, ctx, got, work, now, undo) -> str:
        from gateway import agent_settings as S
        from gateway import agent_settings_api
        name = got["definition"].get("display_name") if isinstance(got["definition"], dict) else None
        if not isinstance(name, str) or not name.strip():
            return "Nothing of it is used here"
        current = str(ctx["definition"].get("display_name") or ctx["agent"])
        try:
            value = S.check_display_name(name)
            if S.name_key(value) != S.name_key(current):
                S.check_not_taken(value, agent_settings_api.taken_names(self.rt, ctx["agent"]))
        except S.Invalid as e:
            return f"Its name stays {current}: {e}"
        if value == current:
            return f"Its name is {current} already"
        before = S.overlay(self.env, ctx["agent"])
        undo.append(("its name", lambda: S.save_overlay(self.env, ctx["agent"], before)))
        S.save_overlay(self.env, ctx["agent"], {**before, "display_name": value})
        return f"Its name is now {value}"

    def _put_brain(self, ctx, got, work, now, undo) -> str:
        branch = "before-import-" + time.strftime("%Y%m%d-%H%M%S", time.gmtime(self.now()))
        self._run(self._helper(["-v", f"{ctx['brain']}:/x-brain", "-v", f"{work}:/x-in:ro"], _brain_script(branch)),
                  "Its brain", {3: "its brain is not a history that can be read", 4: "its brain holds a link or another repository"})
        return f"Replaced; the brain it had is kept in its history as {branch}"

    def _put_memories(self, ctx, got, work, now, undo) -> str:
        m = got["memories"]
        new, added, left = None, [], []
        if m["jobs"]:
            here = (now / "jobs.json").read_text() if (now / "jobs.json").is_file() else None
            new, added, left = merge_jobs(here, m["jobs"], ctx["chat"])
            if new is not None:
                (work / "jobs-new.json").write_text(new)
        if m["files"] or new is not None:
            self._run(self._helper(["-v", f"{ctx['home']}:/x-home", "-v", f"{work}:/x-in:ro"],
                                   _memories_script(bool(m["files"]), new is not None)), "Its memories")
        said = ["Memories replaced" if m["files"] else "No memories in the file"]
        if added or left:
            said.append(f"{len(added)} scheduled job{'s' if len(added) != 1 else ''} added"
                        + (f", {len(left)} left out (made by Logos itself, or here already)" if left else ""))
        return "; ".join(said)

    def _put_conversations(self, ctx, got, work, now, undo) -> str:
        out = self._run(["docker", "run", "--rm", "--network", "none", "-u", "0", "-v", f"{ctx['home']}:/x-home", "-v", f"{work}:/x-in:ro",
                         "--entrypoint", "sh", ax.SQLITE_HELPER, "-c",
                         f"python3 -c \"$0\" /x-in/state.db.gz /x-home '{ctx['server']}' && "
                         f"{{ chown {SANDBOX_UID} /x-home/state.db || [ \"$(id -u)\" != 0 ]; }}", PUT_CONVERSATIONS],
                        "Its conversations", {3: "its conversations are not a database that can be read"})
        try:
            dropped = int(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            dropped = 0
        return "Brought in" + (f"; {dropped} of them no longer name a room of the other Logos" if dropped else "")

    def _put_skills(self, ctx, got, work, now, undo) -> str:
        out = self._run(self._helper(["-v", f"{ctx['home']}:/x-home", "-v", f"{work}:/x-in:ro"], _SKILLS_SCRIPT), "Its skills")
        n = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
        return f"{n.get('added', '0')} added, {n.get('here', '0')} here already"

    def _put_vault(self, ctx, got, work, now, undo) -> str:
        self._run(self._helper(["-v", f"{ctx['home']}:/x-home", "-v", f"{work}:/x-in:ro"], _VAULT_SCRIPT), "Its photos and documents")
        return f"{got['vault']['added']} added, {got['vault']['here']} here already"

    def _put_calendar(self, ctx, got, work, now, undo) -> str:
        c = got["calendar"]
        if c["files"]:
            mounts = ["-v", "logos-calendar:/x-cal", "-v", f"{work}:/x-in:ro"]
            undo.append(("their calendars", lambda: self._run(self._helper(mounts, _calendar_undo_script(ctx["person"])), "Their calendars")))
            self._run(self._helper(mounts, _calendar_script(ctx["person"])), "Their calendars")
        return f"{c['added']} event{'s' if c['added'] != 1 else ''} added, {c['here']} here already" + (
            f", {c['left']} left out (not an event of a calendar of their own)" if c["left"] else "")

    def _put_lists(self, ctx, got, work, now, undo) -> str:
        had = (now / "lists.json").is_file()
        new, added, kept = merge_lists((now / "lists.json").read_text() if had else None, got["lists"], ctx["person"])
        if new is not None:
            (work / "lists-new.json").write_text(new)
            if had:
                shutil.copyfile(now / "lists.json", work / "lists-old.json")
            mounts = ["-v", "logos-lists:/x-lists", "-v", f"{work}:/x-in:ro"]
            # The file is moved over theirs as the script's last step: a script that failed wrote nothing, so there
            # is nothing to take out again (and the way back would only meet what stopped the way in). Only when it
            # is not known how the script ended (the run itself broke) is the file as it was put back to be sure.
            wrote = {"it": True}

            def back() -> None:
                if wrote["it"]:
                    self._run(self._helper(mounts, _lists_script(ctx["person"], "lists-old.json" if had else None)), "Their lists")
            undo.append(("their lists", back))
            try:
                self._run(self._helper(mounts, _lists_script(ctx["person"], "lists-new.json")), "Their lists")
            except ax.ExportError:
                wrote["it"] = False
                raise
        return f"{added} added, {kept} here already"

    def _put_voice(self, ctx, got, work, now, undo) -> str:
        from gateway import voiceprint as vp
        try:
            profile = vp.Profile.from_json(got["voice"])
        except (ValueError, TypeError, AttributeError):
            raise ax.Damaged("their voice profile cannot be read")
        # The level at which a voice counts as theirs was tuned for another house's speaker and the voices there:
        # here it collects again before anything is decided by it.
        profile.state = vp.LEARNING
        undo.append(("their voice profile", lambda: self.db.set_voice_print(ctx["username"], None)))
        self.db.set_voice_print(ctx["username"], profile.to_json())
        return "Brought in; it learns this house's speaker again before it is used"

    def _put_mail(self, ctx, got, work, now, undo) -> str:
        from gateway import mail_host
        person = ctx["mail"]
        added, kept, bad = [], 0, 0
        undo.append(("their mailboxes", lambda: [mail_host.remove_box(self.env, person, b) for b in added]))
        for _old_id, box in sorted(got["mail"].items()):
            if not mail_host.usable(box):
                bad += 1
            elif any(mail_host.same_mailbox(b, box) for b in mail_host.boxes_of(self.env, person)):
                kept += 1
            else:
                added.append(mail_host.save_box(self.env, person, {k: v for k, v in box.items() if k != "id"})["id"])
        if added:
            try:
                if self._mail_changed is not None:
                    self._mail_changed()
                else:
                    mail_host.MailHost(self.rt).up()
            except Exception as e:
                logger.warning("agent import: the mail service did not take the new mailbox: %s", type(e).__name__)
        return (f"{len(added)} mailbox{'es' if len(added) != 1 else ''} connected, {kept} here already"
                + (f", {bad} that cannot be used left out" if bad else ""))

    def apply(self, username: str, upload_id: str, passphrase: str, parts: Any, replace: bool = False, by: str = "",
              progress: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
        """Put the chosen parts of the file they sent into their agent. What was done, part by part, and the copy
        that was kept of the agent as it was. :class:`agent_export.ExportError` (its message says whether anything
        changed) when it could not be."""
        progress = progress or (lambda label: None)
        ctx = self._ctx(username)
        reader, manifest, _meta = self._reader(ctx["username"], upload_id, passphrase)
        chosen = self._chosen(manifest, parts)
        d = _dir(folder(self.env), ctx["username"], make=True)
        work = d / f".work-{secrets.token_hex(8)}"
        work.mkdir(mode=0o700)
        now_dir = work / "now"
        notes: List[str] = []
        stopped = False
        try:
            progress("Looking at the agent here")
            self._may(ctx, self._look(ctx, now_dir), chosen, bool(replace))        # before it is stopped for nothing
            progress("Stopping the agent")
            stopped = self._stop(ctx["agent"])
            self._may(ctx, self._look(ctx, now_dir), chosen, bool(replace))        # as it is now that nothing changes
            progress("Reading the file")
            try:
                got = self._extract(reader, chosen, work, now_dir, ctx)
            except ax.ExportError as e:
                raise Refused(f"{e} Nothing was brought in.", "damaged")
            progress("Keeping a copy of the agent as it is")
            try:
                copy = self._keep(ctx, now_dir, by, "import", manifest)
            except Refused:
                raise Refused("A copy of the agent as it is could not be made, so nothing was brought in.", "copy")
            undo: List[Tuple[str, Callable[[], Any]]] = []
            done: List[Dict[str, str]] = []
            known = {name: what for name, _file, _kind, what in ax.PARTS}
            try:
                for name in chosen:
                    progress(f"Putting back: {known[name][0].lower()}{known[name][1:]}")
                    if name in IN_VOLUMES and not any(u[0] == "the agent" for u in undo):
                        undo.append(("the agent", lambda: self._volumes_back(ctx, copy["id"])))
                    done.append({"name": name, "what": known[name], "how": HOW[name][0],
                                 "result": getattr(self, f"_put_{name}")(ctx, got, work, now_dir, undo)})
            except Exception as e:
                why = str(e) if isinstance(e, ax.ExportError) else "Something went wrong while a part was put back."
                if not isinstance(e, ax.ExportError):
                    logger.warning("agent import: for %s failed: %s", ctx["username"], type(e).__name__)
                progress("Putting the agent back as it was")
                failed = []
                for what, back in reversed(undo):
                    try:
                        back()
                    except Exception as e2:
                        logger.warning("agent import: %s could not be put back: %s", what, type(e2).__name__)
                        failed.append(what)
                if failed:
                    raise Refused(f"{why} Putting back {', '.join(failed)} as before did not work either. The copy made "
                                  f"before anything changed is kept for {KEEP_DAYS} days ({copy['id']}); whoever manages "
                                  "Logos can put it back.", "rolled_back_partly")
                shutil.rmtree(_dir(copies_folder(self.env), ctx["username"]) / copy["id"], ignore_errors=True)
                raise Refused(f"{why} Nothing was brought in: the agent is as it was.", "rolled_back")
        finally:
            shutil.rmtree(work, ignore_errors=True)
            if stopped:
                progress("Starting the agent")
                self._start(ctx["agent"], notes)
        forget_upload(self.env, ctx["username"])
        return {"ok": True, "username": ctx["username"], "agent": ctx["agent"], "parts": done, "notes": notes,
                "copy": {k: copy[k] for k in ("id", "made", "delete_after", "bytes")}, "keep_days": KEEP_DAYS}

    def put_back(self, username: str, copy_id: str, by: str = "", progress: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
        """The agent's two volumes as a copy has them (what was added to their calendars, lists and mailboxes
        stays: nothing there was written over). What is there now is copied first, like before an import."""
        progress = progress or (lambda label: None)
        ctx = self._ctx(username)
        if not ax.ID_RE.match(copy_id or "") or not any(c["id"] == copy_id for c in copies(self.env, ctx["username"])):
            raise Refused("There is no such copy.", "no_copy")
        d = _dir(folder(self.env), ctx["username"], make=True)
        work = d / f".work-{secrets.token_hex(8)}"
        notes: List[str] = []
        stopped = False
        try:
            progress("Stopping the agent")
            stopped = self._stop(ctx["agent"])
            self._look(ctx, work / "now")
            progress("Keeping a copy of the agent as it is")
            try:
                copy = self._keep(ctx, work / "now", by, "put back")
            except Refused:
                raise Refused("A copy of the agent as it is could not be made, so nothing was changed.", "copy")
            progress("Putting the agent back as it was")
            try:
                self._volumes_back(ctx, copy_id)
            except Exception:
                try:
                    self._volumes_back(ctx, copy["id"])
                except Exception:
                    raise Refused(f"The copy could not be put back, and the agent may be incomplete. What it was a moment ago "
                                  f"is kept ({copy['id']}).", "rolled_back_partly")
                raise Refused("The copy could not be put back. The agent is as it was.", "rolled_back")
        finally:
            shutil.rmtree(work, ignore_errors=True)
            if stopped:
                progress("Starting the agent")
                self._start(ctx["agent"], notes)
        return {"ok": True, "username": ctx["username"], "agent": ctx["agent"], "put_back": copy_id, "notes": notes,
                "copy": {k: copy[k] for k in ("id", "made", "delete_after", "bytes")}, "keep_days": KEEP_DAYS}


def _parents(name: str) -> List[str]:
    bits = name.split("/")
    return ["/".join(bits[:i]) for i in range(1, len(bits))]
