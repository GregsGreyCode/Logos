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
- size, how many files and which agents are in it (the manifest), the next run (the timer), the folder.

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
import subprocess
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
            "next_run": next_run(run), "folder": str(base),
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
