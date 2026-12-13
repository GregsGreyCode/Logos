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


def folder(env: Optional[Mapping[str, str]] = None) -> Path:
    """Where the export writes: LOGOS_BACKUP_DIR (the dashboard has ~/.logos/.env in its environment), else ~/backup-export."""
    env = os.environ if env is None else env
    value = str(env.get("LOGOS_BACKUP_DIR") or "").strip()
    return Path(value).expanduser() if value else Path.home() / "backup-export"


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
    return {"finished": finished, "agents": sorted(str(a) for a in (m.get("agents") or []) if isinstance(a, str)),
            "files": len(files) + 1,                         # and manifest.json itself
            "bytes": sum(int(f.get("bytes") or 0) for f in files.values() if isinstance(f, dict))}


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


def status(now: Optional[float] = None, env: Optional[Mapping[str, str]] = None, run: Runner = _run) -> Dict[str, Any]:
    """Everything the page shows about Logos's own backup (no Proxmox rows: those are the widget's)."""
    now = time.time() if now is None else now
    base = folder(env)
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
            "agents": (manifest or {}).get("agents") or [], "late_h": LATE_H, "failed_h": FAILED_H}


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


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/backups", handle_get)
    app.router.add_post("/api/v2/backups/run", require_csrf(handle_run))
