"""A person's agent as one file they can take with them (7 Dec; docs/agent-export.md).

Asked for by the owner: "agent export / import to bring in agents to households or remove them for users (imagine
someone getting divorced)". Removing someone (gateway/people.py) keeps a copy only this Logos can put back, for 30
days, and that copy holds the agent's secrets. This makes a file another Logos can read: what the agent knows and what
is the person's own, chosen part by part, and nothing that belongs to this install.

**What travels** (:data:`PARTS`): the brain with its history (a git bundle), memories and scheduled jobs, the
conversations (the agent's own record, a consistent copy of ``state.db``), the photos and documents people sent it
(the vault's files and their details), its skills, the choices of its definition that are the person's (its name,
its soul, its schedules), and the person's own things outside the agent: their calendars, their personal lists,
their voice profile, and their mailbox connection (a sign-in: marked ``credential`` and a part of its own, so
whoever imports can leave it out and connect the mailbox again).

**What never does**: ``.env``, ``config.yaml``, any token or secret of this install, the agent's Matrix identity
(``matrix-recovery-key``, its device and crypto store), ``plugins/`` and ``scripts/`` (they come from the image), the
vault's search index and thumbnails (made again by a job), anything shared by a household, and the permission
tables. The copy is made by naming what to take, never by taking a volume whole; what was copied is then read back
and refused if anything else is in it (:func:`check_tar`).

**The file** is encrypted with a passphrase chosen when it is made (:class:`Sealer`, :class:`Opener`): a key from
the passphrase with scrypt, then AES-256-GCM in pieces of 1 MiB, so it is written and read as a stream and a file of
many GB never sits in memory. Inside is a plain tar: ``manifest.json`` first, then ``parts/<file>`` for each part.

    LOGOSAGX                8 bytes
    version                 1 byte (1)
    header length           2 bytes, big endian
    header                  JSON: {"kdf": "scrypt", "n", "r", "p", "salt" (base64), "chunk"}
    then, until the end:    4 bytes length, then that many bytes: one piece, AES-256-GCM
                            nonce: 3 zero bytes, 1 byte (1 for the last piece, else 0), the piece's number (8 bytes)
                            associated data: everything above the first piece, as written

The first piece is always empty, so a wrong passphrase fails there, before anything is read; a file cut short has no last piece; pieces moved about have the wrong
number. The reader (:class:`Reader`) is what an import is written on.

The work is blocking and goes through the runtime's runner (docker), as gateway/people.py's does, so the tests need
no docker. The routes are gateway/agent_export_api.py.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import re
import secrets
import shutil
import struct
import tarfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

MAGIC = b"LOGOSAGX"
FORMAT = 1                      # the file's format, in its header and in its manifest
CHUNK = 1 << 20
SCRYPT_N, SCRYPT_R, SCRYPT_P = 1 << 17, 8, 1        # about 128 MiB and a third of a second: what a guess costs
_MAX_N, _MAX_R, _MAX_P = 1 << 20, 16, 4             # what a file may ask of whoever opens it
_TAG = 16
KEEP_DAYS = 7                   # a finished export is deleted after this long
SUFFIX = ".logos-agent"
ID_RE = re.compile(r"^[0-9a-f]{16}$")
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")     # gateway/people.py NAME_RE
HELPER = "alpine/git:latest"            # git and tar: the helper scripts/logos-backup-export uses
SQLITE_HELPER = "python:3.12-alpine"    # Python's sqlite3, for a consistent copy of a database in use
#: scripts/logos-backup-export SQLITE_COPY: SQLite's own backup of a database that may be written meanwhile, gzipped.
SQLITE_COPY = (
    "import gzip, shutil, sqlite3, sys, os\n"
    "src = sqlite3.connect('file:' + sys.argv[1] + '?mode=ro', uri=True)\n"
    "tmp = sys.argv[2] + '.tmp'\n"
    "dst = sqlite3.connect(tmp)\n"
    "src.backup(dst); dst.close(); src.close()\n"
    "with open(tmp, 'rb') as f, gzip.open(sys.argv[2], 'wb') as g: shutil.copyfileobj(f, g)\n"
    "os.remove(tmp)\n")

#: The parts, in the order they are in the file: (name, file, kind, what it is in plain words).
PARTS: Tuple[Tuple[str, str, str, str], ...] = (
    ("definition", "definition.json", "json", "Its name and the choices made for it"),
    ("brain", "brain.bundle", "git-bundle", "Its brain, with its history"),
    ("memories", "agent.tar.gz", "tar.gz", "Its memories and scheduled jobs"),
    ("conversations", "state.db.gz", "sqlite.gz", "Its conversations"),
    ("skills", "skills.tar.gz", "tar.gz", "Its skills"),
    ("vault", "vault.tar", "tar", "The photos and documents sent to it"),
    ("calendar", "calendar.tar.gz", "tar.gz", "Their calendars"),
    ("lists", "lists.json", "json", "Their personal lists"),
    ("voice", "voice-print.json", "json", "Their voice profile"),
    ("mail", "mail.tar", "tar", "Their mailbox connection (a sign-in to their mail)"),
)
#: Parts that hold a way in somewhere (the manifest says ``credential: true``; an import may leave them out).
CREDENTIALS = frozenset({"mail"})
#: What each tar part may hold, by where a member's name begins (None: anything of its own, never a link).
ALLOWED: Dict[str, Optional[Tuple[str, ...]]] = {
    "memories": ("memories", "cron/jobs.json"), "skills": ("skills",), "vault": ("vault/files", "vault/meta"),
    "calendar": None, "mail": None}
#: Never in any part, wherever it is: this install's secrets and the agent's Matrix identity.
FORBIDDEN_NAMES = frozenset({".env", "config.yaml", "matrix-recovery-key", "crypto.db", "service-password"})
#: The choices of a definition that are the person's own. Everything else (model, image, policy, budget, names, ids,
#: rooms) is the receiving Logos's to give.
PORTABLE = ("display_name", "soul", "consolidation", "digest", "briefing", "session_reset", "web", "noticeboard", "voice")


class ExportError(Exception):
    """Something whoever asked can be told as it is."""


class WrongPassphrase(ExportError):
    def __init__(self) -> None:
        super().__init__("That passphrase does not open this file.")


class Damaged(ExportError):
    def __init__(self, why: str = "it is damaged or was cut short") -> None:
        super().__init__(f"The file cannot be read: {why}.")


class UnknownFormat(ExportError):
    def __init__(self) -> None:
        super().__init__("The file was made by a newer Logos than this one, or is not an exported agent.")


# ── the encryption ───────────────────────────────────────────────────────────────────────────────────────────────

def _key(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(passphrase.encode("utf-8"))


def _nonce(number: int, last: bool) -> bytes:
    return b"\x00\x00\x00" + (b"\x01" if last else b"\x00") + struct.pack(">Q", number)


class Sealer:
    """Write through it, then :meth:`close`: what was written is in ``out``, encrypted, piece by piece."""

    def __init__(self, out: Any, passphrase: str, n: int = SCRYPT_N) -> None:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        salt = secrets.token_bytes(16)
        header = json.dumps({"kdf": "scrypt", "n": n, "r": SCRYPT_R, "p": SCRYPT_P,
                             "salt": base64.b64encode(salt).decode(), "chunk": CHUNK}, sort_keys=True).encode()
        self._head = MAGIC + bytes([FORMAT]) + struct.pack(">H", len(header)) + header
        self._aes = AESGCM(_key(passphrase, salt, n, SCRYPT_R, SCRYPT_P))
        self._out, self._buf, self._number, self._closed = out, bytearray(), 0, False
        out.write(self._head)
        self._piece(b"", False)                     # the first piece is empty: it tells a wrong passphrase from damage

    def _piece(self, data: bytes, last: bool) -> None:
        sealed = self._aes.encrypt(_nonce(self._number, last), bytes(data), self._head)
        self._out.write(struct.pack(">I", len(sealed)) + sealed)
        self._number += 1

    def write(self, data: bytes) -> int:
        self._buf += data
        while len(self._buf) > CHUNK:               # one piece is always kept back: the last is marked as the last
            self._piece(self._buf[:CHUNK], False)
            del self._buf[:CHUNK]
        return len(data)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._piece(self._buf, True)
            self._buf = bytearray()

    def flush(self) -> None:
        pass


def _exactly(src: Any, n: int) -> bytes:
    out = b""
    while len(out) < n:
        got = src.read(n - len(out))
        if not got:
            break
        out += got
    return out


class Opener(io.RawIOBase):
    """Read through it what a :class:`Sealer` wrote. :class:`WrongPassphrase` at the first piece, :class:`Damaged`
    for a file cut short, changed or put together again in another order, :class:`UnknownFormat` for another version."""

    def __init__(self, src: Any, passphrase: str) -> None:
        super().__init__()
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        start = _exactly(src, len(MAGIC) + 3)
        if len(start) < len(MAGIC) + 3 or start[:len(MAGIC)] != MAGIC or start[len(MAGIC)] != FORMAT:
            raise UnknownFormat()
        size = struct.unpack(">H", start[len(MAGIC) + 1:])[0]
        raw = _exactly(src, size)
        try:
            head = json.loads(raw)
            n, r, p = int(head["n"]), int(head["r"]), int(head["p"])
            salt = base64.b64decode(head["salt"], validate=True)
            self._chunk = int(head["chunk"])
        except (ValueError, KeyError, TypeError):
            raise Damaged()
        if head.get("kdf") != "scrypt":
            raise UnknownFormat()
        # A file does not get to ask for more work or memory than a real one ever would.
        if not (1 < n <= _MAX_N and n & (n - 1) == 0 and 0 < r <= _MAX_R and 0 < p <= _MAX_P
                and 8 <= len(salt) <= 64 and 0 < self._chunk <= 16 * CHUNK):
            raise Damaged()
        self._head = start + raw
        self._aes = AESGCM(_key(passphrase, salt, n, r, p))
        self._src, self._number, self._buf, self._done = src, 0, b"", False
        self._next = _exactly(src, 4)
        if self._piece() or self._done:             # the empty first piece: the passphrase is right, or it is not
            raise Damaged()

    def readable(self) -> bool:
        return True

    def _piece(self) -> bytes:
        from cryptography.exceptions import InvalidTag
        if len(self._next) < 4:
            raise Damaged()
        size = struct.unpack(">I", self._next)[0]
        if not _TAG <= size <= self._chunk + _TAG:
            raise Damaged()
        sealed = _exactly(self._src, size)
        if len(sealed) < size:
            raise Damaged()
        self._next = _exactly(self._src, 4)
        last = not self._next
        try:
            plain = self._aes.decrypt(_nonce(self._number, last), sealed, self._head)
        except InvalidTag:
            if self._number == 0:
                raise WrongPassphrase()
            raise Damaged()
        self._number += 1
        self._done = last
        return plain

    def readinto(self, b: Any) -> int:
        while not self._buf and not self._done:
            self._buf = self._piece()
        n = min(len(b), len(self._buf))
        b[:n] = self._buf[:n]
        self._buf = self._buf[n:]
        return n


# ── what is in a part ────────────────────────────────────────────────────────────────────────────────────────────

def _tar_mode(kind: str) -> Optional[str]:
    return {"tar": "r|", "tar.gz": "r|gz"}.get(kind)


def check_member(part: str, member: tarfile.TarInfo) -> None:
    """A member of a part's tar is a plain file or folder, under what the part may hold, and nothing of this
    install's own. :class:`Damaged` otherwise: such a file is refused whole, whoever made it."""
    name = member.name
    while name.startswith("./"):
        name = name[2:]
    name = "" if name == "." else name.rstrip("/")
    bits = [b for b in name.split("/") if b]
    if member.name.startswith("/") or ".." in member.name.split("/") or "\\" in member.name:
        raise Damaged(f"{part} holds a path that leaves its folder")
    if not (member.isfile() or member.isdir()):
        raise Damaged(f"{part} holds a link or a device ({name})")
    if any(b in FORBIDDEN_NAMES or b.endswith(".env") for b in bits):
        raise Damaged(f"{part} holds {bits[-1]}, which never travels")
    allowed = ALLOWED.get(part)
    if allowed is not None and bits and not any(name == a or name.startswith(a + "/") or a.startswith(name + "/")
                                                for a in allowed):
        raise Damaged(f"{part} holds {name}, which is not part of it")


def check_tar(part: str, kind: str, src: Any) -> int:
    """Read a part's tar through (``src``: a file object, read once) and :func:`check_member` each member. The
    number of members."""
    count = 0
    try:
        with tarfile.open(fileobj=src, mode=_tar_mode(kind)) as t:
            for member in t:
                check_member(part, member)
                count += 1
    except (tarfile.TarError, OSError, EOFError) as e:
        raise Damaged(f"{part} does not read back ({type(e).__name__})")
    return count


class _Hashing:
    """A file object read once, with the sha256 and the size of what went through."""

    def __init__(self, src: Any) -> None:
        self._src, self.sha, self.size = src, hashlib.sha256(), 0

    def read(self, n: int = -1) -> bytes:
        data = self._src.read(n if n and n > 0 else CHUNK)
        self.sha.update(data)
        self.size += len(data)
        return data

    def drain(self) -> None:
        while self.read(CHUNK):
            pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for piece in iter(lambda: f.read(CHUNK), b""):
            h.update(piece)
    return h.hexdigest()


# ── reading a file (what an import is written on) ───────────────────────────────────────────────────────────────

class Reader:
    """An exported agent, opened with its passphrase. Each call reads the file from its start, as a stream."""

    def __init__(self, path: Path, passphrase: str) -> None:
        self.path, self._passphrase = Path(path), passphrase

    def _open(self) -> Tuple[Any, tarfile.TarFile, dict]:
        f = self.path.open("rb")
        try:
            tar = tarfile.open(fileobj=io.BufferedReader(Opener(f, self._passphrase), CHUNK), mode="r|")
            first = tar.next()
            if first is None or first.name != "manifest.json" or not first.isfile() or first.size > 1 << 20:
                raise Damaged("it does not begin with its list of contents")
            manifest = json.loads(tar.extractfile(first).read())
        except ExportError:
            f.close()
            raise
        except (tarfile.TarError, ValueError, OSError, EOFError):
            f.close()
            raise Damaged()
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT or not isinstance(manifest.get("parts"), list):
            f.close()
            raise UnknownFormat()
        return f, tar, manifest

    def manifest(self) -> dict:
        f, tar, manifest = self._open()
        tar.close()
        f.close()
        return manifest

    def parts(self) -> Iterator[Tuple[dict, Any]]:
        """Each part in the file's order: ``(its manifest entry, a file object to read it once)``. What is read is
        checked against the entry's size and sha256 when the next part is asked for (:class:`Damaged`)."""
        f, tar, manifest = self._open()
        want = {str(p.get("file")): p for p in manifest["parts"] if isinstance(p, dict)}
        seen = set()
        try:
            while True:
                try:
                    member = tar.next()
                except (tarfile.TarError, OSError, EOFError):
                    raise Damaged()
                if member is None:
                    break
                name = member.name[len("parts/"):] if member.name.startswith("parts/") else ""
                entry = want.get(name)
                if entry is None or not member.isfile() or name in seen:
                    raise Damaged(f"it holds {member.name}, which its list of contents does not name")
                seen.add(name)
                src = _Hashing(tar.extractfile(member))
                yield entry, src
                src.drain()
                if src.size != entry.get("bytes") or src.sha.hexdigest() != entry.get("sha256"):
                    raise Damaged(f"{entry.get('name')} is not what was written")
            if seen != set(want):
                raise Damaged("a part its list of contents names is missing")
        finally:
            tar.close()
            f.close()

    def verify(self) -> dict:
        """Read the whole file: every part is there, is what was written, and its tar holds nothing it should not
        (:func:`check_tar`). The manifest."""
        for entry, src in self.parts():
            if _tar_mode(str(entry.get("kind"))):
                check_tar(str(entry.get("name")), str(entry.get("kind")), src)
        return self.manifest()

    def extract(self, name: str, dest: Path) -> dict:
        """Write one part to ``dest`` (0600), in one reading of the file; every part is checked on the way as
        :meth:`parts` checks, and a file that fails leaves nothing at ``dest``. Its manifest entry."""
        found = None
        try:
            for entry, src in self.parts():
                if entry.get("name") == name:
                    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "wb") as out:
                        shutil.copyfileobj(src, out, CHUNK)
                    found = entry
        except ExportError:
            Path(dest).unlink(missing_ok=True)
            raise
        if found is None:
            raise ExportError(f"The file has no {name}.")
        return found


# ── where finished exports are kept ─────────────────────────────────────────────────────────────────────────────

def folder(env: Mapping[str, str]) -> Path:
    """``<people dir>/exports``: a folder for each person (0700), their finished files (0600) and a small file
    beside each saying what it is."""
    from gateway.agent_runtime import people_dir
    return people_dir(env) / "exports"


# A person's folder (exports here, imports and import copies in agent_import) is made or found just before something
# is put in it, and the sweeps take the empty ones away: 13 Dec, a sweep run between the two took the folder from
# under a file being sent (the send failed with a 500). So making one marks it as just used, under this lock, and a
# sweep takes only a folder empty and unused for a while.
_FOLDERS = threading.Lock()
FOLDER_GRACE_S = 600


def make_folder(d: Path) -> None:
    """Make (or find) a person's folder and mark it as just used, so no sweep takes it before it is written in."""
    with _FOLDERS:
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.utime(d)


def drop_if_unused(d: Path, now: float) -> None:
    """Take away a person's folder that is empty and has not been used for :data:`FOLDER_GRACE_S`."""
    with _FOLDERS:
        try:
            if not any(d.iterdir()) and now - d.stat().st_mtime > FOLDER_GRACE_S:
                d.rmdir()
        except OSError:
            pass


def _dir(env: Mapping[str, str], username: str, make: bool = False) -> Path:
    if not NAME_RE.match(username or ""):
        raise ExportError("not a username")
    d = folder(env) / username
    if make:
        make_folder(d)
        os.chmod(folder(env), 0o700)
        os.chmod(d, 0o700)
    return d


def file_of(env: Mapping[str, str], username: str, export_id: str) -> Optional[Path]:
    """The finished file, or None when there is none by that id."""
    if not ID_RE.match(export_id or ""):
        return None
    p = _dir(env, username) / f"{export_id}{SUFFIX}"
    return p if p.is_file() else None


def exports(env: Mapping[str, str], username: str) -> List[dict]:
    """A person's finished exports, newest first (what the small file beside each says)."""
    out = []
    d = _dir(env, username)
    for meta in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            row = json.loads(meta.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(row, dict) and ID_RE.match(meta.stem) and (d / f"{meta.stem}{SUFFIX}").is_file():
            out.append(row)
    return sorted(out, key=lambda r: -float(r.get("created") or 0))


def delete(env: Mapping[str, str], username: str, export_id: str) -> bool:
    if not ID_RE.match(export_id or ""):
        return False
    d = _dir(env, username)
    was = False
    for p in (d / f"{export_id}{SUFFIX}", d / f"{export_id}.json"):
        if p.exists():
            p.unlink()
            was = True
    return was


def sweep(env: Mapping[str, str], now: Optional[float] = None) -> int:
    """Delete finished exports older than :data:`KEEP_DAYS`, and whatever a run that died left behind (a day old).
    How many files went. Never raises."""
    now = time.time() if now is None else now
    gone = 0
    try:
        people = [d for d in folder(env).iterdir() if d.is_dir()]
    except OSError:
        return 0
    for d in people:
        try:
            for p in sorted(d.iterdir()):
                if not p.exists():                  # went with its other half, a moment ago
                    continue
                age = now - p.stat().st_mtime
                if p.is_dir() and p.name.startswith(".work-") and age > 86400:
                    shutil.rmtree(p, ignore_errors=True)
                elif p.is_file() and p.name.endswith(".part") and age > 86400:
                    p.unlink()
                elif p.is_file() and p.suffix == ".json" and ID_RE.match(p.stem):
                    try:
                        made = float(json.loads(p.read_text()).get("created") or 0)
                    except (OSError, ValueError, TypeError, AttributeError):
                        made = p.stat().st_mtime
                    if now - made > KEEP_DAYS * 86400 and delete(env, d.name, p.stem):
                        gone += 1
                elif p.is_file() and p.name.endswith(SUFFIX) and not (d / f"{p.name[:-len(SUFFIX)]}.json").exists() and age > 86400:
                    p.unlink()                      # a file with nothing beside it to say what it is
        except OSError:
            continue
        drop_if_unused(d, now)
    return gone


# ── making one ──────────────────────────────────────────────────────────────────────────────────────────────────

def versions(repo: Path) -> Dict[str, str]:
    """This Logos's version and its agents' image (the hermes it runs), for the manifest: an import refuses a file
    from a newer one than it has."""
    out = {"logos": "", "agent_image": ""}
    try:
        m = re.search(r'^version\s*=\s*"([^"]+)"', (repo / "pyproject.toml").read_text(), re.M)
        out["logos"] = m.group(1) if m else ""
    except OSError:
        pass
    try:
        m = re.search(r"^FROM\s+(\S+)", (repo / "infra" / "agent-image" / "Dockerfile").read_text(), re.M)
        out["agent_image"] = m.group(1).split("@")[0] if m else ""
    except OSError:
        pass
    return out


def portable_definition(agent: Mapping[str, Any]) -> Dict[str, Any]:
    """The choices of a definition that travel (:data:`PORTABLE`), and which of the things a person can have were
    set up for them here (so an import can offer the same): never a name, an id, a room, a model or a policy."""
    out = {k: agent[k] for k in PORTABLE if k in agent}
    out["had"] = {k: bool((agent.get(k) or {}).get("enabled")) for k in ("matrix", "calendar", "mail")
                  if isinstance(agent.get(k), dict)}
    return out


def _script(person: str, has_cal: bool, has_lists: bool) -> str:
    """What the helper container does: copy what is named, and only that, into /x-out."""
    lines = [
        "set -e",
        "G='git -c safe.directory=*'",
        "if $G -C /x-brain rev-parse -q --verify HEAD >/dev/null 2>&1; then "
        "$G -C /x-brain bundle create /x-out/brain.bundle --all; fi",
        "cd /x-home",
        "set --; for p in memories cron/jobs.json; do if [ -e \"$p\" ]; then set -- \"$@\" \"$p\"; fi; done",
        "if [ $# -gt 0 ]; then tar -czf /x-out/agent.tar.gz \"$@\"; fi",
        # The vault's files and their details: not its search index, its thumbnails or what was deleted from it.
        "set --; for p in vault/files vault/meta; do if [ -e \"$p\" ]; then set -- \"$@\" \"$p\"; fi; done",
        "if [ $# -gt 0 ]; then tar -cf /x-out/vault.tar \"$@\"; fi",
        "if [ -d skills ]; then tar -czf /x-out/skills.tar.gz skills; fi",
    ]
    if has_cal:
        # Their own calendars only: the household's are linked into their folder (symlinks), and find without -L
        # does not go through a link. Radicale's cache is made again.
        lines.append(f"if [ -d /x-cal/collections/collection-root/{person} ]; then "
                     f"cd /x-cal/collections/collection-root/{person} && "
                     "find . -type f ! -path '*/.Radicale.cache/*' | tar -czf /x-out/calendar.tar.gz -T -; fi")
    if has_lists:
        lines.append(f"if [ -f /x-lists/{person}.json ]; then cp /x-lists/{person}.json /x-out/lists.json; fi")
    lines.append(f"chown -R {os.getuid()}:{os.getgid()} /x-out")
    return "\n".join(lines)


class Exporter:
    """The blocking work of an export. ``runtime``: an AgentRuntime (its runner is the only door to docker)."""

    def __init__(self, runtime: Any, auth_db: Any, now: Callable[[], float] = time.time, scrypt_n: int = SCRYPT_N) -> None:
        self.rt, self.db, self.now, self.scrypt_n = runtime, auth_db, now, scrypt_n
        self.env = runtime.env

    def agent_of(self, username: str) -> Optional[str]:
        """The person's own agent: the one of their name, else the only one that is theirs alone and of no
        household (a person set up by hand may have named it otherwise)."""
        from gateway import households as hh
        username = str(username or "").lower()
        names = list(self.rt.defined())
        mine = []
        for name in names:
            try:
                a = self.rt.load(name)
            except Exception:
                continue
            owners = [str(o).lower() for o in a.get("owners") or []] if isinstance(a.get("owners"), list) else []
            if owners == [username] and hh.agent_home(a) is None:
                mine.append(name)
        if username in mine:
            return username
        return mine[0] if len(mine) == 1 else None

    def _has_volume(self, name: str) -> bool:
        return self.rt.runner.run(["docker", "volume", "inspect", name]).returncode == 0

    def why_not(self, username: str) -> Optional[str]:
        """Why this person's agent cannot be exported, or None."""
        agent = self.agent_of(username)
        if not agent:
            return "They have no agent of their own here."
        from gateway.agent_runtime import volumes
        home, brain = volumes(agent)
        if not (self._has_volume(home) and self._has_volume(brain)):
            return "Their agent has never been started, so there is nothing to export yet."
        return None

    def _run(self, argv: List[str], what: str) -> None:
        p = self.rt.runner.run(argv)
        if p.returncode != 0:
            tail = str(p.stderr or p.stdout or "").strip()[-300:]
            logger.warning("agent export: %s failed: %s", what, tail)
            raise ExportError(f"{what} could not be copied.")

    def _host_parts(self, work: Path, username: str, agent: Mapping[str, Any]) -> None:
        """The parts that are on this machine itself, not in a volume."""
        (work / "definition.json").write_text(json.dumps(portable_definition(agent), indent=1, sort_keys=True, ensure_ascii=False))
        getter = getattr(self.db, "get_voice_prints", None)
        try:
            prints = getter() if getter else {}
        except Exception:
            prints = {}
        if prints.get(username):
            (work / "voice-print.json").write_text(json.dumps(prints[username]))
        from gateway import mail_host
        person = str((agent.get("mail") or {}).get("person") or username) if isinstance(agent.get("mail"), dict) else username
        try:
            boxes = sorted((mail_host.config_dir(self.env) / person).glob("*.json")) if mail_host.PERSON.match(person) else []
        except OSError:
            boxes = []
        boxes = [b for b in boxes if mail_host.BOX_ID.match(b.stem)]
        if boxes:
            with tarfile.open(work / "mail.tar", "w") as t:
                for b in boxes:
                    t.add(b, arcname=b.name, recursive=False)

    def _copy(self, work: Path, agent_name: str, person: str, progress: Callable[[str], None]) -> None:
        from gateway.agent_runtime import volumes
        home, brain = volumes(agent_name)
        has_cal, has_lists = self._has_volume("logos-calendar"), self._has_volume("logos-lists")
        mounts = ["-v", f"{brain}:/x-brain:ro", "-v", f"{home}:/x-home:ro", "-v", f"{work}:/x-out"]
        if has_cal:
            mounts += ["-v", "logos-calendar:/x-cal:ro"]
        if has_lists:
            mounts += ["-v", "logos-lists:/x-lists:ro"]
        progress("Copying its brain, memories, photos and documents")
        self._run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "sh", *mounts, HELPER, "-c",
                   _script(person, has_cal, has_lists)], "The agent's brain and files")
        progress("Copying its conversations")
        # Writable only because a reader of a database in WAL mode needs its -shm file; nothing is written to it.
        self._run(["docker", "run", "--rm", "--network", "none", "-u", "0", "-v", f"{home}:/x-home", "-v", f"{work}:/x-out",
                   "--entrypoint", "sh", SQLITE_HELPER, "-c",
                   "test -f /x-home/state.db || exit 0; python3 -c \"$0\" /x-home/state.db /x-out/state.db.gz "
                   f"&& chown {os.getuid()}:{os.getgid()} /x-out/state.db.gz", SQLITE_COPY], "The conversations")

    def _entries(self, work: Path) -> List[dict]:
        """What was copied, as the manifest lists it. A tar that holds anything it should not stops the export."""
        out = []
        for name, file, kind, what in PARTS:
            p = work / file
            if not p.is_file():
                continue
            if _tar_mode(kind):
                with p.open("rb") as f:
                    if check_tar(name, kind, f) == 0:
                        continue                    # nothing in it: not a part
            out.append({"name": name, "file": file, "kind": kind, "what": what, "bytes": p.stat().st_size,
                        "sha256": sha256_file(p), **({"credential": True} if name in CREDENTIALS else {})})
        return out

    def build(self, username: str, passphrase: str, by: str = "", progress: Optional[Callable[[str], None]] = None) -> dict:
        """Make the file for ``username``'s agent. What the small file beside it says (:func:`exports`)."""
        progress = progress or (lambda label: None)
        username = str(username or "").lower()
        why = self.why_not(username)
        if why:
            raise ExportError(why)
        agent_name = self.agent_of(username)
        agent = self.rt.load(agent_name)
        user = self.db.get_user_by_username(username) or {}
        cal = agent.get("calendar") if isinstance(agent.get("calendar"), dict) else {}
        person = str(cal.get("person") or username)
        if not NAME_RE.match(person):
            person = username
        export_id = secrets.token_hex(8)
        d = _dir(self.env, username, make=True)
        work = d / f".work-{export_id}"
        work.mkdir(mode=0o700)
        part, final = d / f"{export_id}{SUFFIX}.part", d / f"{export_id}{SUFFIX}"
        try:
            self._copy(work, agent_name, person, progress)
            self._host_parts(work, username, agent)
            for p in work.iterdir():
                os.chmod(p, 0o600)
            progress("Checking what was copied")
            entries = self._entries(work)
            if not any(e["name"] == "brain" for e in entries):
                raise ExportError("Their agent's brain is empty, so there is nothing to export yet.")
            created = int(self.now())
            manifest = {"format": FORMAT, **versions(Path(getattr(self.rt, "repo", "."))), "created": created,
                        "exported_by": by, "username": username, "agent": agent_name,
                        "display_name": str(user.get("display_name") or username),
                        "agent_display_name": str(agent.get("display_name") or agent_name), "parts": entries}
            progress("Encrypting the file")
            self._pack(part, passphrase, manifest, work)
            progress("Reading the file back")
            Reader(part, passphrase).verify()
            os.replace(part, final)
            meta = {"id": export_id, "username": username, "display_name": manifest["display_name"],
                    "agent": agent_name, "created": created, "expires": created + KEEP_DAYS * 86400, "by": by,
                    "bytes": final.stat().st_size,
                    "parts": [{k: e[k] for k in ("name", "what", "bytes", "credential") if k in e} for e in entries]}
            fd = os.open(d / f"{export_id}.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(meta, f, indent=1, sort_keys=True)
            return meta
        except BaseException:
            for p in (part, final):
                p.unlink(missing_ok=True)
            raise
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _pack(self, dest: Path, passphrase: str, manifest: dict, work: Path) -> None:
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as raw:
            sealer = Sealer(raw, passphrase, self.scrypt_n)
            with tarfile.open(fileobj=sealer, mode="w|") as tar:
                body = json.dumps(manifest, indent=1, sort_keys=True, ensure_ascii=False).encode()
                info = tarfile.TarInfo("manifest.json")
                info.size, info.mtime, info.mode = len(body), manifest["created"], 0o600
                tar.addfile(info, io.BytesIO(body))
                for e in manifest["parts"]:
                    info = tarfile.TarInfo(f"parts/{e['file']}")
                    info.size, info.mtime, info.mode = e["bytes"], manifest["created"], 0o600
                    with (work / e["file"]).open("rb") as f:
                        tar.addfile(info, f)
            sealer.close()

