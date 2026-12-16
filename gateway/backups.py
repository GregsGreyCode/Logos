"""Settings › Backups (13 Dec): how Logos's nightly backup is doing, for whoever manages Logos.

The nightly export (``scripts/logos-backup-export``, run by ``infra/systemd/logos-backup-export.{service,timer}``,
docs/backups.md) writes one copy to ``$LOGOS_BACKUP_DIR/latest`` (default ``~/backup-export``) with a
``manifest.json``, and ``logos_backup_export.prom`` next to it. This reads all of that, and systemd, into one status:

- **when it last worked**: the ``.prom`` file's time (it outlives a reboot, which systemd's own record does not),
  else the manifest's;
- **whether the last run failed**: systemd's ``Result`` of the service, when that run is newer than the last success;
- **the one rule** (:func:`rule`), used by this page, the Backups widget on Home (gateway/widgets.py), the Health row
  (gateway/health.py, through ``logos doctor``'s check, logos_cli/doctor_checks.py): ok up to ``LATE_H`` hours since
  the last success, late up to ``FAILED_H``, failed after that or when the last run failed; never when none has
  worked yet;
- size, how many files and which agents are in it (the manifest), the next run (the timer), the folder;
- **where the folder is** (:func:`where`): ``network`` (a share), ``other_disk`` (a local disk other than the one
  ``~/.logos`` is on: a disk failure spares it, the machine dying does not), ``same_disk`` (one disk failure loses
  Logos and its backup together: the page and ``logos doctor`` warn) or ``unknown``. Read from the folder's device and
  /proc/self/mountinfo in a thread with a time limit (a dead share must not hang the page), remembered for a while.

The Proxmox machine-backup rows come from the Backups widget (gateway/widgets.py ``fetch_backups``), when Servers is
set up there.

**Back up now** (stage 2): starts the same service the timer does (``systemctl --user start --no-block``), for whoever
manages Logos, at most once every ``MIN_GAP_S`` and never while one runs; the page asks again until it ends.

**Agents** (stage 3, :func:`agents_overview`, ``GET /api/v2/backups/agents``): one row per person's agent: what of it the
last backup has (from the manifest's file names), their finished exports (gateway/agent_export.py: a week, never in the
backup: they carry mail sign-ins) and the 30-day copies kept of it (someone removed, gateway/people.py; before an import
or a put back, gateway/agent_import.py), each with whether the backup has it (the manifest's ``kept``). Read only: the
rows open the existing screens, as far as whoever asks may use them there.

**Set on the page** (16 Dec; ``~/.logos/backups.json``, ``PUT /api/v2/backups/settings``): the folder (tried before it
is saved), the time of night (a drop-in on the timer) and how many nights are kept (1, 7 or 30: the export moves the
copy it replaces to a folder named by its day and drops the oldest).

Restoring is done on the server (docs/backups.md, "Restoring"); the page only says so.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from gateway.auth import rbac

logger = logging.getLogger(__name__)

SERVICE = "logos-backup-export.service"
TIMER = "logos-backup-export.timer"
PROM = "logos_backup_export.prom"
LATE_H, FAILED_H = 26, 50           # hours since the last success: late after the first, failed after the second
OK, LATE, FAILED, NEVER = "ok", "late", "failed", "never"
WORDS = {LATE: "late", FAILED: "failed", NEVER: "never ran"}       # the widget's word for a backup that is not ok

MIN_GAP_S = 600                     # Back up now: at most once every ten minutes
STARTING_S = 30                     # just started: running, though systemd may not say so yet

Runner = Callable[[List[str]], str]


def rule(last_ok: Optional[float], now: float, last_run_failed: bool = False) -> str:
    """The one rule: ok, late, failed or never (see the module's notes)."""
    if last_run_failed:
        return FAILED
    if not last_ok:
        return NEVER
    age = now - float(last_ok)
    if age > FAILED_H * 3600:
        return FAILED
    if age > LATE_H * 3600:
        return LATE
    return OK


# ── what is set on the page (16 Dec): the folder, the time of night, how many nights are kept ──
#
# ``~/.logos/backups.json`` ({"folder", "time", "keep"}; any may be missing). The page writes it; this module, the
# export itself (scripts/logos-backup-export) and ``logos doctor`` read it. A folder set here comes before
# LOGOS_BACKUP_DIR (the way it was set until then, still honoured); the time is put on the timer as a drop-in.

SETTINGS = "backups.json"
DEFAULT_TIME = "01:30"              # infra/systemd/logos-backup-export.timer
KEEPS = (1, 7, 30)                  # nights kept: the newest as ``latest``, the others in folders named by their day
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def settings_path(home: Optional[Path] = None) -> Path:
    return (home or Path.home()) / ".logos" / SETTINGS


def read_settings(home: Optional[Path] = None) -> Dict[str, Any]:
    """What the page has set, cleaned: only what is valid is given."""
    try:
        raw = json.loads(settings_path(home).read_text())
    except (OSError, ValueError):
        return {}
    out: Dict[str, Any] = {}
    if isinstance(raw, dict):
        if isinstance(raw.get("folder"), str) and raw["folder"].strip().startswith("/"):
            out["folder"] = raw["folder"].strip()
        if isinstance(raw.get("time"), str) and _TIME.match(raw["time"]):
            out["time"] = raw["time"]
        if raw.get("keep") in KEEPS:
            out["keep"] = raw["keep"]
    return out


def write_settings(changes: Mapping[str, Any], home: Optional[Path] = None) -> Dict[str, Any]:
    now = {**read_settings(home), **changes}
    path = settings_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(now, indent=1) + "\n")
    os.replace(tmp, path)
    return now


def folder(env: Optional[Mapping[str, str]] = None, settings: Optional[Mapping[str, Any]] = None) -> Path:
    """Where the export writes: the folder set on the page, else LOGOS_BACKUP_DIR (the dashboard has ~/.logos/.env in
    its environment), else ~/backup-export. With an ``env`` given and no ``settings``, the file is not read (tests)."""
    if settings is None:
        settings = read_settings() if env is None else {}
    env = os.environ if env is None else env
    value = str(settings.get("folder") or env.get("LOGOS_BACKUP_DIR") or "").strip()
    return Path(value).expanduser() if value else Path.home() / "backup-export"


def check_folder(text: str, data: Optional[Path] = None, timeout: float = 5.0) -> Dict[str, Any]:
    """A folder typed on the page: {"folder", "where"} when the export can write there, else {"error": words}.
    It must be a full path to a folder that exists (or whose parent does: it is made), that Logos can write to and
    that is not inside Logos's own data. Tried in a thread with a time limit: a dead share must not hang the page."""
    value = (text or "").strip()
    if not value or any(ord(c) < 32 for c in value) or len(value) > 1024:
        return {"error": "Type the folder's full path."}
    path = Path(value).expanduser()
    if not path.is_absolute():
        return {"error": "Type the folder's full path, starting with /."}
    path = Path(os.path.normpath(str(path)))
    data = data or Path.home() / ".logos"
    box: List[Dict[str, Any]] = []

    def work() -> None:
        try:
            real, real_data = path.resolve(), data.resolve()
            if real == real_data or real_data in real.parents:
                box.append({"error": "That is inside Logos's own data: pick a folder outside it."})
                return
            if real == Path("/"):
                box.append({"error": "Pick a folder, not the whole disk."})
                return
            if not path.exists():
                if not path.parent.is_dir():
                    box.append({"error": "That folder does not exist on the server."})
                    return
                path.mkdir(mode=0o700)
            if not path.is_dir():
                box.append({"error": "That is a file, not a folder."})
                return
            probe = path / f".logos-write-test-{os.getpid()}"
            probe.write_text("")
            probe.unlink()
            box.append({"folder": str(path)})
        except PermissionError:
            box.append({"error": "Logos is not allowed to write there."})
        except OSError as e:
            box.append({"error": f"That folder cannot be used: {e.strerror or type(e).__name__}."})

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    if not box:
        return {"error": "That folder did not answer. Is the share mounted?"}
    if "folder" in box[0]:
        _WHERE.clear()
        box[0]["where"] = where(path, data)
    return box[0]


# The time of night: a drop-in on the timer (it outlives an update, which replaces the timer's own file).
DROPIN = "logos-time.conf"


def timer_dropin(home: Optional[Path] = None) -> Path:
    return (home or Path.home()) / ".config" / "systemd" / "user" / f"{TIMER}.d" / DROPIN


def set_time(hhmm: str, home: Optional[Path] = None, run: Callable[[List[str]], int] = None) -> Optional[str]:
    """Move the nightly run to ``hhmm`` (the server's clock). An error in words, or None."""
    if not _TIME.match(hhmm or ""):
        return "That is not a time."
    run = run or (lambda argv: subprocess.run(argv, capture_output=True, timeout=20).returncode)
    path = timer_dropin(home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# Set in Settings › Backups (gateway/backups.py).\n[Timer]\nOnCalendar=\nOnCalendar=*-*-* {hhmm}:00\n")
        if run(["systemctl", "--user", "daemon-reload"]) != 0 or run(["systemctl", "--user", "restart", TIMER]) != 0:
            return "The time was saved, but the timer did not take it."
    except (OSError, subprocess.SubprocessError) as e:
        return f"The time could not be set: {type(e).__name__}"
    return None


_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def copies(base: Path) -> int:
    """How many nights are in the folder: ``latest`` and the earlier ones the export kept (folders named by their day)."""
    try:
        return sum(1 for d in base.iterdir() if (d.name == "latest" or _DAY.match(d.name)) and (d / "manifest.json").is_file())
    except OSError:
        return 0


# ── where the folder is ──────────────────────────────────────────────────────────────────────

NETWORK, OTHER_DISK, SAME_DISK, UNKNOWN = "network", "other_disk", "same_disk", "unknown"
NETWORK_FS = {"nfs", "nfs4", "cifs", "smb3", "smbfs", "9p", "sshfs", "fuse.sshfs", "ceph", "fuse.ceph", "glusterfs",
              "fuse.glusterfs", "afs", "ncpfs", "davfs", "fuse.davfs2", "fuse.rclone", "fuse.s3fs", "lustre", "beegfs"}
WHERE_TIMEOUT_S = 3.0
WHERE_KEEP_S = 600                  # remembered this long (the page asks every few seconds while a backup runs)


def _unescape(field: str) -> str:
    """mountinfo writes a space as \\040 (and tab, newline, backslash the same way)."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def parse_mountinfo(text: str) -> List[Dict[str, Any]]:
    """/proc/self/mountinfo as {dev: (major, minor), point, fstype, source}, in order (a later mount sits on top)."""
    out = []
    for line in (text or "").splitlines():
        parts = line.split()
        if "-" not in parts or len(parts) < 7:
            continue
        dash = parts.index("-")
        try:
            major, minor = (int(x) for x in parts[2].split(":"))
        except ValueError:
            continue
        rest = parts[dash + 1:]
        out.append({"dev": (major, minor), "point": _unescape(parts[4]), "fstype": rest[0] if rest else "",
                    "source": _unescape(rest[1]) if len(rest) > 1 else ""})
    return out


def _mount_of(path: str, dev: int, mounts: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The mount a path is on: the one with its device (the top one, the longest place), else the longest place."""
    def under(m):
        p = m["point"].rstrip("/") or "/"
        return p == "/" or path == p or path.startswith(p + "/")
    found = [m for m in mounts if under(m)]
    same = [m for m in found if m["dev"] == (os.major(dev), os.minor(dev))]
    pick = same or found
    if not pick:
        return None
    longest = max(len(m["point"]) for m in pick)
    return [m for m in pick if len(m["point"]) == longest][-1]


def _disks(dev: int, source: str, sys_root: Path, stat: Callable[[str], os.stat_result]) -> Optional[frozenset]:
    """The whole disks a device lives on: a partition is its disk, LVM/RAID/crypt the disks under it. None: can't tell."""
    major, minor = os.major(dev), os.minor(dev)
    if major == 0:                                           # btrfs, zfs and the like: no block device of their own
        if not source.startswith("/dev/"):
            return None
        try:
            rdev = stat(source).st_rdev
        except OSError:
            return None
        major, minor = os.major(rdev), os.minor(rdev)
        if major == 0:
            return None
    node = sys_root / "dev" / "block" / f"{major}:{minor}"
    if not node.exists():
        return None

    def down(p: Path, depth: int = 0) -> set:
        p = p.resolve()
        slaves = sorted((p / "slaves").iterdir()) if (p / "slaves").is_dir() else []
        if slaves and depth < 8:
            return set().union(*(down(s, depth + 1) for s in slaves))
        return {p.parent.name if (p / "partition").exists() else p.name}
    try:
        return frozenset(down(node))
    except OSError:
        return None


def classify(folder: Path, data: Path, mountinfo: str, stat: Callable[[str], os.stat_result] = os.stat,
             sys_root: Path = Path("/sys")) -> str:
    """network, other_disk, same_disk or unknown, for the backup folder against the Logos data (no time limit: see where)."""
    def near(p: Path) -> Optional[Path]:                     # the folder, or the nearest part of its path that exists
        p = Path(os.path.realpath(str(p)))
        for q in (p, *p.parents):
            try:
                stat(str(q))
                return q
            except OSError:
                continue
        return None
    f, d = near(folder), near(data)
    if f is None or d is None:
        return UNKNOWN
    mounts = parse_mountinfo(mountinfo)
    fdev, ddev = stat(str(f)).st_dev, stat(str(d)).st_dev
    fm = _mount_of(str(f), fdev, mounts)
    if fm is None or fm["fstype"] == "autofs":               # an automount not mounted after all: can't tell
        return UNKNOWN
    if fm["fstype"] in NETWORK_FS:
        return NETWORK
    if fm["fstype"].startswith("fuse") or fm["fstype"] in ("tmpfs", "ramfs", "overlay"):
        return UNKNOWN
    if fdev == ddev:
        return SAME_DISK
    dm = _mount_of(str(d), ddev, mounts)
    fd, dd = _disks(fdev, fm["source"], sys_root, stat), _disks(ddev, (dm or {}).get("source", ""), sys_root, stat)
    if fd is None or dd is None:
        return OTHER_DISK if fm["source"] != (dm or {}).get("source") and fm["source"].startswith("/dev/") else UNKNOWN
    return SAME_DISK if fd & dd else OTHER_DISK


_WHERE: Dict[str, Any] = {}         # folder -> (when, answer); "busy" -> a probe that has not come back


def where(folder: Path, data: Optional[Path] = None, timeout: float = WHERE_TIMEOUT_S, now: Optional[float] = None,
          probe: Optional[Callable[[], str]] = None) -> str:
    """Where the backup folder is (see classify), within ``timeout`` (else unknown), remembered for WHERE_KEEP_S.
    Never more than one probe at a time: one stuck on a dead share answers unknown until it returns."""
    now = time.time() if now is None else now
    key = str(folder)
    kept = _WHERE.get(key)
    if kept and now - kept[0] < WHERE_KEEP_S:
        return kept[1]
    busy = _WHERE.get("busy")
    if busy is not None and busy.is_alive():
        return UNKNOWN
    data = data or Path.home() / ".logos"

    def run() -> str:
        if probe:
            return probe()
        try:
            os.stat(folder)                                  # an automount mounts here, if it is one
        except OSError:
            pass
        with open("/proc/self/mountinfo") as fh:
            return classify(folder, data, fh.read())
    box: List[str] = []

    def go():
        try:
            box.append(run())
        except Exception as e:                               # never the page's problem
            logger.info("backups: where the folder is could not be told (%s)", type(e).__name__)
            box.append(UNKNOWN)
    t = threading.Thread(target=go, daemon=True, name="backups-where")
    _WHERE["busy"] = t
    t.start()
    t.join(timeout)
    if not box:
        return UNKNOWN
    _WHERE[key] = (now, box[0])
    return box[0]


def read_prom(base: Path) -> Dict[str, Optional[float]]:
    out: Dict[str, Optional[float]] = {"last_ok": None, "bytes": None}
    try:
        for line in (base / PROM).read_text().splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] == "logos_backup_export_last_success_timestamp_seconds":
                out["last_ok"] = float(parts[1]) or None
            elif len(parts) == 2 and parts[0] == "logos_backup_export_bytes":
                out["bytes"] = float(parts[1])
    except (OSError, ValueError):
        pass
    return out


def read_manifest(base: Path) -> Optional[Dict[str, Any]]:
    try:
        m = json.loads((base / "latest" / "manifest.json").read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict):
        return None
    files = m.get("files") if isinstance(m.get("files"), dict) else {}
    finished = None
    try:
        import calendar
        finished = calendar.timegm(time.strptime(str(m.get("finished") or ""), "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        pass
    kept = [k for k in (m.get("kept") or []) if isinstance(k, dict) and isinstance(k.get("person"), str)]
    return {"finished": finished, "agents": sorted(str(a) for a in (m.get("agents") or []) if isinstance(a, str)),
            "files": len(files) + 1,                         # and manifest.json itself
            "bytes": sum(int(f.get("bytes") or 0) for f in files.values() if isinstance(f, dict)),
            "names": sorted(str(n) for n in files), "kept": kept}


def _run(argv: List[str]) -> str:
    return subprocess.run(argv, capture_output=True, text=True, timeout=5).stdout


def unit_state(run: Runner = _run) -> Optional[Dict[str, Any]]:
    """The service as systemd has it: installed, running, the last run's result and end. None: systemd not asked."""
    try:
        out = run(["systemctl", "--user", "show", SERVICE, "--timestamp=unix", "-p", "LoadState", "-p", "ActiveState",
                   "-p", "Result", "-p", "ExecMainStartTimestamp", "-p", "ExecMainExitTimestamp"])
    except (OSError, subprocess.SubprocessError):
        return None
    v = dict(line.split("=", 1) for line in (out or "").splitlines() if "=" in line)
    if not v:
        return None
    stamp = lambda k: int(v.get(k, "").lstrip("@")) if v.get(k, "").lstrip("@").isdigit() else None   # noqa: E731
    return {"installed": v.get("LoadState") == "loaded", "running": v.get("ActiveState") in ("activating", "deactivating"),
            "result": v.get("Result") or "", "started": stamp("ExecMainStartTimestamp"), "ended": stamp("ExecMainExitTimestamp")}


def next_run(run: Runner = _run) -> Optional[float]:
    """When the timer fires next (seconds), from ``systemctl list-timers -o json``; None when it is not set."""
    try:
        timers = json.loads(run(["systemctl", "--user", "list-timers", "--all", "-o", "json", TIMER]) or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    for t in timers if isinstance(timers, list) else []:
        if isinstance(t, dict) and t.get("unit") == TIMER and isinstance(t.get("next"), (int, float)) and t["next"] > 0:
            return t["next"] / 1e6
    return None


def status(now: Optional[float] = None, env: Optional[Mapping[str, str]] = None, run: Runner = _run,
           settings: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Everything the page shows about Logos's own backup (no Proxmox rows: those are the widget's)."""
    now = time.time() if now is None else now
    if settings is None:
        settings = read_settings() if env is None else {}
    base = folder(env, settings)
    prom, manifest, unit = read_prom(base), read_manifest(base), unit_state(run)
    last_ok = prom["last_ok"] or (manifest or {}).get("finished")
    failed_run = bool(unit and unit["result"] not in ("", "success") and unit["ended"]
                      and (not last_ok or unit["ended"] > last_ok))
    state = rule(last_ok, now, failed_run)
    return {"state": state, "installed": bool(unit and unit["installed"]) or bool(last_ok),
            "running": bool(unit and unit["running"]),
            "last_ok": last_ok, "age_h": round((now - last_ok) / 3600, 1) if last_ok else None,
            "last_failed": unit["ended"] if failed_run else None,
            "next_run": next_run(run), "folder": str(base), "where": where(base),
            "bytes": (manifest or {}).get("bytes") or prom["bytes"], "files": (manifest or {}).get("files"),
            "agents": (manifest or {}).get("agents") or [], "late_h": LATE_H, "failed_h": FAILED_H,
            "time": settings.get("time") or DEFAULT_TIME, "keep": settings.get("keep") or 1, "keeps": list(KEEPS),
            "copies": copies(base)}


def widget_row(s: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The Backups widget's row for Logos's own export (None when it is not set up here)."""
    if not s.get("installed"):
        return None
    ok = s["state"] == OK
    return {"name": "Logos export", "kind": "logos", "ran": s.get("last_failed") or s.get("last_ok") or None, "ok": ok,
            "detail": "" if ok else WORDS[s["state"]]}


def start(run: Callable[[List[str]], int] = None) -> Optional[str]:
    """Start the export now, as the timer would. An error in words, or None."""
    run = run or (lambda argv: subprocess.run(argv, capture_output=True, timeout=20).returncode)
    try:
        rc = run(["systemctl", "--user", "start", "--no-block", SERVICE])
    except (OSError, subprocess.SubprocessError) as e:
        return f"The backup could not start: {type(e).__name__}"
    return None if rc == 0 else "The backup could not start."


def with_asked(s: Dict[str, Any], asked: Optional[float], now: float) -> Dict[str, Any]:
    """What Back up now adds: when it was last pressed, whether that run has ended and how, and the wait before the next."""
    out = dict(s)
    if asked:
        ended_ok = bool(s.get("last_ok") and s["last_ok"] >= asked)
        ended_bad = bool(s.get("last_failed") and s["last_failed"] >= asked)
        if not (ended_ok or ended_bad) and now - asked < STARTING_S:
            out["running"] = True
        out["asked"] = {"at": asked, "result": "done" if ended_ok else "failed" if ended_bad else
                        ("running" if out["running"] else "")}
    out["wait_s"] = max(0, int(asked + MIN_GAP_S - now)) if asked else 0
    return out


# ── Agents (stage 3): each person's agent and what of it the backup has ─────────────────────

#: The files of an agent in the export (scripts/logos-backup-export), as the page names them.
PARTS = (("brain", "brain-{}.bundle"), ("memories", "agent-{}.tar.gz"), ("files", "vault-{}.tar"),
         ("conversations", "state-{}.db.gz"))


def parts_of(agent: str, names: Any) -> List[str]:
    names = set(names or ())
    return [part for part, f in PARTS if f.format(agent) in names]


def _kept_in(manifest_kept: List[Mapping[str, Any]], person: str, why: str, made: Any, copy_id: Any) -> bool:
    for k in manifest_kept:
        if k.get("person") != person or not k.get("in_backup"):
            continue
        if why == "removed" and k.get("why") == "removed" and k.get("made") == made:
            return True
        if why != "removed" and copy_id and k.get("id") == copy_id:
            return True
    return False


def agents_overview(manifest: Optional[Mapping[str, Any]], people: List[Mapping[str, Any]], removed: List[Mapping[str, Any]],
                    exports: Mapping[str, List[Mapping[str, Any]]], copies: Mapping[str, List[Mapping[str, Any]]],
                    me: Mapping[str, Any], may_people: bool, import_on: bool, now: float) -> Dict[str, Any]:
    """One row per person's agent: what of it last night's backup has, their finished exports, and the copies kept of it
    (why, until when, whether the backup has them). ``people``: [{username, display_name, agent}] with an agent of their
    own; ``removed``: the graveyard's records; ``exports`` and ``copies``: by username. Then a row for each other agent
    the backup has (a household's). ``open``: whoever asks may open their export sheet and kept copies (whoever manages
    people, or it is their own); ``put_back``: where Put back is for them (``people``: their page; ``copies``: the sheet
    of kept copies), when they may."""
    manifest = manifest or {}
    names, mkept = manifest.get("names") or [], manifest.get("kept") or []
    in_backup = set(manifest.get("agents") or [])
    rows: Dict[str, Dict[str, Any]] = {}

    def row(username: str, display: str, agent: Optional[str]) -> Dict[str, Any]:
        r = rows.get(username)
        if r is None:
            r = rows[username] = {"username": username, "display_name": display or username, "agent": agent,
                                  "removed": False, "parts": [], "exports": {"count": 0}, "kept": [],
                                  "open": bool(may_people or username == me.get("username")),
                                  "self": username == me.get("username")}
        if agent and not r["agent"]:
            r["agent"] = agent
        return r

    for p in people:
        row(str(p["username"]), str(p.get("display_name") or ""), p.get("agent"))
    for g in removed:
        r = row(str(g["username"]), str(g.get("display_name") or ""), g.get("agent"))
        r["removed"] = True
        r["kept"].append({"why": "removed", "made": g.get("removed_at"), "kept_until": g.get("delete_after"),
                          "in_backup": _kept_in(mkept, r["username"], "removed", g.get("removed_at"), None)})
    for username, list_ in copies.items():
        r = row(username, "", None)
        for c in list_:
            r["kept"].append({"why": c.get("why") or "import", "made": c.get("made"), "kept_until": c.get("delete_after"),
                              "bytes": c.get("bytes"), "in_backup": _kept_in(mkept, username, "import", c.get("made"), c.get("id"))})
    for username, list_ in exports.items():
        if not list_:
            continue
        r = row(username, "", None)
        made = [float(e.get("created") or 0) for e in list_]
        r["exports"] = {"count": len(list_), "newest": max(made), "oldest": min(made),
                        "expires": min(float(e.get("expires") or 0) for e in list_)}
    for r in rows.values():
        agent = r["agent"]
        r["parts"] = parts_of(agent, names) if agent and agent in in_backup else []
        r["kept"].sort(key=lambda k: -(k.get("made") or 0))
        r["in_backup_kept"] = sum(1 for k in mkept if k.get("person") == r["username"] and k.get("in_backup"))
        if r["removed"] and may_people:
            r["put_back"] = "people"
        elif any(k["why"] != "removed" for k in r["kept"]) and r["open"] and import_on:
            r["put_back"] = "copies"
        else:
            r["put_back"] = None
    out = sorted(rows.values(), key=lambda r: (r["removed"], r["display_name"].lower()))
    mine = {r["agent"] for r in out if r["agent"]}
    for agent in sorted(in_backup - mine):
        out.append({"username": None, "display_name": agent, "agent": agent, "removed": False,
                    "parts": parts_of(agent, names), "exports": {"count": 0}, "kept": [], "open": False, "self": False,
                    "put_back": None, "in_backup_kept": 0})
    return {"finished": manifest.get("finished"), "agents": out}


def gather_agents(env: Mapping[str, str], rt: Any, db: Any, me: Mapping[str, Any], may_people: bool,
                  import_on: bool, now: Optional[float] = None) -> Dict[str, Any]:
    """The inputs of :func:`agents_overview`, read from where Logos keeps them (blocking: from a thread)."""
    from gateway import agent_export as ax
    from gateway import agent_import as ai
    from gateway.people import Graveyard
    now = time.time() if now is None else now
    people: List[Dict[str, Any]] = []
    if rt is not None:
        ex = ax.Exporter(rt, db)
        try:
            users = db.list_users(limit=10000)[0]
        except Exception as e:
            logger.info("backups: the people could not be listed (%s)", type(e).__name__)
            users = []
        for u in users:
            if u.get("status") != "active" or not ax.NAME_RE.match(u.get("username") or ""):
                continue
            agent = ex.agent_of(u["username"])
            if agent:
                people.append({"username": u["username"], "display_name": u.get("display_name") or u["username"], "agent": agent})
    names = {p["username"]: p["display_name"] for p in people}
    removed = Graveyard(env).list()

    def folders(root: Path) -> List[str]:
        try:
            return sorted(p.name for p in root.iterdir() if p.is_dir() and ax.NAME_RE.match(p.name))
        except OSError:
            return []
    exports = {u: ax.exports(env, u) for u in folders(ax.folder(env))}
    copies = {u: ai.copies(env, u) for u in folders(ai.copies_folder(env))}
    for u in list(exports) + list(copies):
        if u not in names and rt is not None:
            got = db.get_user_by_username(u) or {}
            names[u] = got.get("display_name") or u
    out = agents_overview(read_manifest(folder(env)), people, removed, exports, copies, me, may_people, import_on, now)
    for r in out["agents"]:
        if r["username"] and r["display_name"] == r["username"] and names.get(r["username"]):
            r["display_name"] = names[r["username"]]
    # What each agent is called (16 Dec: the rows named the people, "Gary", where the household says "Quill"): the
    # name its definition gives it, as the mail and routines pages have it. None when it has no name of its own.
    for r in out["agents"]:
        r["agent_name"] = None
        if rt is not None and r.get("agent") and not r.get("removed"):
            try:
                a = rt.load(r["agent"])
                called = str(a.get("speaker_name") or a.get("display_name") or "").strip()
                r["agent_name"] = called if called and called != r["agent"] else None
            except Exception:
                pass
    out["export_keep_days"], out["kept_days"] = ax.KEEP_DAYS, ai.KEEP_DAYS
    return out


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────

async def machine_backups(app: Any) -> List[Dict[str, Any]]:
    """Proxmox's backup runs, from the Backups widget (only when Servers is set up there)."""
    from gateway import widgets as _widgets
    ws = app.get("widgets") if hasattr(app, "get") else None
    if ws is None or not ws.conf("servers"):
        return []
    try:
        data = await ws.get(_widgets.KINDS["backups"])
    except Exception as e:                                   # never the page's problem
        logger.info("backups: the machine backups could not be asked (%s)", type(e).__name__)
        return []
    return [{k: i.get(k) for k in ("name", "ran", "ok", "detail")}
            for i in (data.get("items") or []) if i.get("kind") == "machine"]


@rbac.require_admin("health")
async def handle_get(request: Any) -> Any:
    """GET /api/v2/backups — the nightly backup's status, and the machine backups when there are any."""
    from aiohttp import web
    out = with_asked(await asyncio.to_thread(status), request.app.get(ASKED), time.time())
    out["machines"] = await machine_backups(request.app)
    return web.json_response(out)


ASKED = "backups_asked"             # app key: when Back up now last started a run


@rbac.require_admin("health")
async def handle_agents(request: Any) -> Any:
    """GET /api/v2/backups/agents — each person's agent: what of it the backup has, their exports, the copies kept.
    Read only. Who may open the export sheet or Put back is not widened: ``open`` and ``put_back`` say what the asker
    may do there (gateway/agent_export_api.py's rule), and those screens check again."""
    from aiohttp import web
    from gateway import people_api
    import gateway.auth.db as auth_db
    me = people_api._me(request)
    may_people = rbac.is_admin(me, "people")
    import_on = os.environ.get("LOGOS_AGENT_IMPORT") == "1"
    if request.app.get("backups_agents_factory"):            # tests
        return web.json_response(request.app["backups_agents_factory"](me, may_people, import_on))
    rt = people_api._runtime(request.app)
    env = rt.env if rt is not None else os.environ
    out = await asyncio.to_thread(gather_agents, env, rt, auth_db, me, may_people, import_on)
    return web.json_response(out)


@rbac.require_admin("health")
async def handle_run(request: Any) -> Any:
    """POST /api/v2/backups/run — Back up now: 202 started; 409 while one runs; 429 within ten minutes of the last."""
    from aiohttp import web
    now = time.time()
    s = with_asked(await asyncio.to_thread(status), request.app.get(ASKED), now)
    if s["running"]:
        return web.json_response({"error": "running", "message": "A backup is running already."}, status=409)
    if s["wait_s"] > 0:
        return web.json_response({"error": "too_soon", "wait_s": s["wait_s"],
                                  "message": f"Started a moment ago: again in {max(1, round(s['wait_s'] / 60))} min."}, status=429)
    err = await asyncio.to_thread(start)
    if err:
        logger.warning("backups: %s", err)
        return web.json_response({"error": "not_started", "message": err}, status=502)
    request.app[ASKED] = now
    logger.info("backups: started from the app")
    return web.json_response({"started": True, "running": True}, status=202)


@rbac.require_admin("health")
async def handle_settings(request: Any) -> Any:
    """PUT /api/v2/backups/settings — {"time": "HH:MM"}, {"keep": 1|7|30} or {"folder": "/path", "sure": bool}, one or
    more. The folder is tried first (it must exist and take a file); one on Logos's own disk needs ``sure`` (409
    ``same_disk`` otherwise, so the page can warn before it is saved). Answers the status, as GET does."""
    from aiohttp import web
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return web.json_response({"error": "bad_request", "message": "Nothing to save."}, status=400)
    home = request.app.get("backups_home")                   # tests
    run = request.app.get("backups_run")
    changes: Dict[str, Any] = {}
    if "keep" in body:
        if body["keep"] not in KEEPS:
            return web.json_response({"error": "bad_keep", "message": "Keep 1, 7 or 30 nights."}, status=400)
        changes["keep"] = body["keep"]
    if "time" in body and not (isinstance(body["time"], str) and _TIME.match(body["time"])):
        return web.json_response({"error": "bad_time", "message": "That is not a time."}, status=400)
    if "folder" in body:
        got = await asyncio.to_thread(check_folder, str(body.get("folder") or ""), (home / ".logos") if home else None)
        if got.get("error"):
            return web.json_response({"error": "bad_folder", "message": got["error"]}, status=400)
        if got["where"] == SAME_DISK and not body.get("sure"):
            return web.json_response({"error": "same_disk", "folder": got["folder"],
                                      "message": "That is on the disk Logos runs on: a disk failure loses Logos and its backup together."}, status=409)
        changes["folder"] = got["folder"]
    if "time" in body:
        err = await asyncio.to_thread(set_time, body["time"], home, run)
        if err:
            logger.warning("backups: %s", err)
            return web.json_response({"error": "time_not_set", "message": err}, status=502)
        changes["time"] = body["time"]
    if not changes:
        return web.json_response({"error": "bad_request", "message": "Nothing to save."}, status=400)
    await asyncio.to_thread(write_settings, changes, home)
    logger.info("backups: settings changed from the app (%s)", ", ".join(sorted(changes)))
    if home:
        return web.json_response({"saved": read_settings(home)})
    out = with_asked(await asyncio.to_thread(status), request.app.get(ASKED), time.time())
    out["machines"] = await machine_backups(request.app)
    return web.json_response(out)


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/backups", handle_get)
    app.router.add_get("/api/v2/backups/agents", handle_agents)
    app.router.add_post("/api/v2/backups/run", require_csrf(handle_run))
    app.router.add_put("/api/v2/backups/settings", require_csrf(handle_settings))
