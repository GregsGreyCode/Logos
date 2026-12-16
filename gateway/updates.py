"""The Updates screen: what is new on the branch this machine follows (main or v2), and the "Update now" button.

The work is done by ``scripts/logos-deploy``. The button starts it as its own systemd user
unit, so it carries on while it restarts this dashboard. The screen then reads the
progress the script writes to ``~/.logos/deploy-status.json`` and its output in
``~/.logos/deploy-output.txt``.

Admins only: an update restarts agents and runs code from the repository. Any admin installs what is waiting
(4 Dec: whoever manages Logos, and a household admin of any household: the ``updates`` capability); going back a
version and the update's own log (paths, service names) are whoever manages Logos's alone (``updates_back``).
Who pressed the button is kept with the update (``by``: deploy-status.json and deploy-history.jsonl).

Going back (30 Nov): each recent update, and the version before a problem update, can be gone
back to with ``logos-deploy --to <commit>``, but never past a bigger change (a migration, a new
data format, a new major version: gateway/rollback_guard.py). The screen hides the button and
says why; the POST refuses it too, and so does logos-deploy itself.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from aiohttp import web

from gateway.auth import rbac

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "logos-deploy"
UNIT = "logos-deploy"
STATE_DIR = Path.home() / ".logos"
STATUS = STATE_DIR / "deploy-status.json"
OUTPUT = STATE_DIR / "deploy-output.txt"
HISTORY = STATE_DIR / "deploy-history.jsonl"     # written by logos-deploy since 30 Nov
DEPLOY_LOG = STATE_DIR / "deploy.log"            # older deploys: when and which commits, no result
HISTORY_SHOWN = 5
PLAN_CACHE_S = 60
OUTPUT_LINES = 200


def _run(argv: List[str], timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=REPO, text=True, capture_output=True, timeout=timeout)


def unit_active() -> bool:
    return _run(["systemctl", "--user", "is-active", "--quiet", UNIT], timeout=10).returncode == 0


def read_status() -> Optional[Dict[str, Any]]:
    try:
        return json.loads(STATUS.read_text())
    except (OSError, ValueError):
        return None


def read_output() -> List[str]:
    try:
        return OUTPUT.read_text(errors="replace").splitlines()[-OUTPUT_LINES:]
    except OSError:
        return []


def read_history(limit: int = HISTORY_SHOWN) -> List[Dict[str, Any]]:
    """The last few deploys, newest first: {finished, before, after, state}. ``state`` is None for
    deploys from before deploy-history.jsonl (only deploy.log has them, without the result)."""
    out: List[Dict[str, Any]] = []
    try:
        for line in HISTORY.read_text(errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                out.append({k: row.get(k) for k in ("state", "started", "finished", "before", "after", "by")})
    except OSError:
        pass
    if not out:
        try:
            for line in DEPLOY_LOG.read_text(errors="replace").splitlines():
                parts = line.split()
                if len(parts) >= 4 and parts[2] == "->":
                    out.append({"state": None, "started": None, "finished": parts[0], "before": parts[1], "after": parts[3]})
        except OSError:
            pass
    return out[::-1][:limit]


_COUNTS: Dict[Any, Optional[int]] = {}


def count_changes(before: Any, after: Any) -> Optional[int]:
    """How many changes an update brought (``before..after``): 0 for nothing new, a negative number for going back
    that many, None when git cannot say. Remembered: history does not change."""
    before, after = str(before or ""), str(after or "")
    if not (COMMIT.match(before) and COMMIT.match(after)):
        return None
    if before == after:
        return 0
    key = (before, after)
    if key not in _COUNTS:
        def n(a: str, b: str) -> Optional[int]:
            try:
                r = _run(["git", "rev-list", "--count", f"{a}..{b}"], timeout=10)
                return int(r.stdout.strip()) if r.returncode == 0 else None
            except (OSError, subprocess.SubprocessError, ValueError):
                return None
        fwd = n(before, after)
        if fwd is None:
            return None                               # not remembered: git may answer next time
        _COUNTS[key] = fwd if fwd else -(n(after, before) or 0)
    return _COUNTS[key]


def with_counts(rows: Any) -> Any:
    """Each update (a status, or history rows) with ``changes``: how many it brought."""
    for r in (rows if isinstance(rows, list) else [rows]):
        if isinstance(r, dict) and r.get("before") and r.get("after"):
            r["changes"] = count_changes(r["before"], r["after"])
    return rows


def _clean_title():
    """changes_facts.clean_title (the daily changelog's plain titles), or the subject as it is."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("changes_facts", REPO / "infra" / "agent-jobs" / "changes_facts.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.clean_title
    except Exception:                                    # pragma: no cover - the file is in the repo
        return lambda t: str(t or "")


clean_title = _clean_title()


def with_titles(plan: Dict[str, Any]) -> Dict[str, Any]:
    """Each commit also as a person would say it (``title``), for the Updates screen."""
    for c in plan.get("commits") or []:
        if isinstance(c, dict) and "title" not in c:
            subject = str(c.get("subject") or "")
            if subject.startswith("Undo: "):                # going back: the change being taken off
                c["undo"] = True
                subject = subject[len("Undo: "):]
            c["title"] = clean_title(subject)
    return plan


def check_plan(to: Optional[str] = None) -> Dict[str, Any]:
    """Run ``logos-deploy --plan-json [--to <commit>]`` (fetches origin, changes nothing)."""
    try:
        r = _run([sys.executable, str(SCRIPT), "--plan-json", *(["--to", to] if to else [])], timeout=90)
        return with_titles(json.loads(r.stdout.strip().splitlines()[-1]))
    except (subprocess.TimeoutExpired, ValueError, IndexError) as e:
        return {"refused": f"Could not check for updates: {e}"}


#: What "Go back" may name: a commit id, as the history lists them (7 to 40 hex characters).
COMMIT = re.compile(r"^[0-9a-f]{7,40}$")


def _git_ok(*args: str) -> bool:
    try:
        return _run(["git", *args], timeout=20).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def running_commit() -> str:
    try:
        return _run(["git", "rev-parse", "HEAD"], timeout=10).stdout.strip()
    except subprocess.TimeoutExpired:
        return ""


def back_option(target: str, running: str, cache: Optional[Dict[Any, Any]] = None) -> Optional[Dict[str, Any]]:
    """Can this machine go back to ``target``? None when it is not an earlier version of the running one
    (or not a commit here); else ``{"ok": True}`` or ``{"ok": False, "reason": "Can't go back past a
    bigger change: ...", "reasons": [...]}``. Remembered per (running, target): git history does not change."""
    if not target or not running or not COMMIT.match(target) or running.startswith(target):
        return None
    key = (running, target)
    if cache is not None and key in cache:
        return cache[key]
    from gateway import rollback_guard
    out: Optional[Dict[str, Any]] = None
    if _git_ok("merge-base", "--is-ancestor", target, running):
        try:
            found = rollback_guard.reasons(REPO, target, running)
        except RuntimeError as e:
            found = [f"could not compare the versions ({e})"]
        out = {"ok": not found, **({"reason": rollback_guard.summary(found), "reasons": found} if found else {})}
    if cache is not None:
        cache[key] = out
    return out


def back_options(history: List[Dict[str, Any]], status: Optional[Dict[str, Any]],
                 cache: Optional[Dict[Any, Any]] = None) -> Dict[str, Any]:
    """{commit: back_option} for each version the screen offers: what each recent update installed,
    and what the last update started from."""
    running = running_commit()
    out: Dict[str, Any] = {}
    targets = [r.get("after") for r in history] + [(status or {}).get("before")]
    for t in targets:
        if isinstance(t, str) and t not in out:
            opt = back_option(t, running, cache)
            if opt is not None:
                out[t] = opt
    return out


def by_name(user: Any) -> str:
    """Who pressed the button, as the screen names them: their display name (else username), one short line."""
    user = user if isinstance(user, dict) else {}
    name = str(user.get("display_name") or user.get("username") or "")
    return re.sub(r"[\x00-\x1f\x7f]+", " ", name).strip()[:60]


def start_argv(to: Optional[str] = None, by: str = "") -> List[str]:
    """The transient unit that runs the update, outliving a restart of this service. ``by``: who started it, which
    logos-deploy keeps with the update's status and history (LOGOS_DEPLOY_BY)."""
    return ["systemd-run", "--user", f"--unit={UNIT}", "--collect", "--quiet",
            f"--working-directory={REPO}",
            f"--setenv=PATH={os.environ.get('PATH', '/usr/local/bin:/usr/bin:/bin')}",
            "--setenv=PYTHONUNBUFFERED=1", *([f"--setenv=LOGOS_DEPLOY_BY={by}"] if by else []),
            f"--property=StandardOutput=truncate:{OUTPUT}", "--property=StandardError=inherit",
            sys.executable, str(SCRIPT), "--yes", *(["--to", to] if to else [])]


def back_plan(to: str) -> Dict[str, Any]:
    """The plan for going back to ``to``, or ``{"refused": why}``: not a commit, not earlier than the
    running version, or past a bigger change. The confirm sheet shows it; the POST checks it again."""
    if not COMMIT.match(to or ""):
        return {"refused": "That is not a version Logos knows."}
    plan = check_plan(to)
    if plan.get("refused"):
        return plan
    if not plan.get("backwards") or not plan.get("commits"):
        return {"refused": "That is not an earlier version of what is running."}
    if plan.get("guard"):
        from gateway import rollback_guard
        return {"refused": rollback_guard.summary(plan["guard"]), "guard": plan["guard"]}
    return plan


def start(to: Optional[str] = None, by: str = "") -> Optional[str]:
    """Start the update (or, with ``to``, go back to that commit), started by ``by``. Returns an error message,
    or None when it started."""
    if unit_active():
        return RUNNING
    if to:
        plan = back_plan(to)
        if plan.get("refused"):
            return plan["refused"]
        to = plan["after"]                               # the full commit id, as checked
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    r = _run(start_argv(to, by), timeout=20)
    if r.returncode != 0:
        return (r.stderr or r.stdout or "systemd-run failed").strip()
    return None


# Why an update cannot go, as a household admin is told it (4 Dec: they may install updates, but logos-deploy's
# reasons name files, branches and commits on the server, and only whoever manages Logos can act on them).
LOCAL_CHANGES = "Logos has local changes; whoever manages Logos needs to sort it."
CANNOT_UPDATE = "Logos can't update just now; whoever manages Logos needs to sort it."
NOT_CHECKED = "Could not check for updates just now. Try again later."
RUNNING = "An update is already running."


def plain_refusal(reason: str) -> str:
    """logos-deploy's reason, in words without a file name, path or command (for a household admin)."""
    text = str(reason or "")
    if text == RUNNING:
        return text
    if text.startswith("Could not check for updates"):
        return NOT_CHECKED
    if ("local changes" in text or "differs from the one in" in text or "does not; not updating" in text
            or "This checkout is on" in text):
        return LOCAL_CHANGES
    return CANNOT_UPDATE


@rbac.require_admin("updates")
async def handle_get(request: web.Request) -> web.Response:
    """GET /api/v2/updates[?check=1] — progress of the last update, and with ``check`` the
    plan for the next one (cached for a minute; checking runs ``git fetch``)."""
    running = await asyncio.to_thread(unit_active)
    # Going back and the log are whoever manages Logos's (updates_back); any other admin gets the rest.
    full = rbac.is_admin(rbac._signed_in(request), "updates_back")
    out: Dict[str, Any] = {"running": running, "status": await asyncio.to_thread(read_status),
                           "output": await asyncio.to_thread(read_output) if full else [],
                           "history": await asyncio.to_thread(read_history), "can_go_back": full}
    await asyncio.to_thread(with_counts, out["status"])
    await asyncio.to_thread(with_counts, out["history"])
    if not full and isinstance(out["status"], dict) and out["status"].get("error"):
        # what went wrong can quote a command or a path: they are told that it did, and who can read why
        out["status"] = {**out["status"], "error": "The update did not finish cleanly. Whoever manages Logos can read "
                                                    "why in the log."}
    if request.query.get("check") and not running:
        loop = asyncio.get_running_loop()
        cached = request.app.get("updates_plan")
        if request.query.get("fresh") or not cached or loop.time() - cached[0] > PLAN_CACHE_S:
            cached = (loop.time(), await asyncio.to_thread(check_plan))
            request.app["updates_plan"] = cached
        out["plan"] = cached[1]
        if not full and isinstance(out["plan"], dict) and out["plan"].get("refused"):
            out["plan"] = {**out["plan"], "refused": plain_refusal(out["plan"]["refused"])}
        if full:
            cache = request.app.setdefault("updates_back", {})
            out["back"] = await asyncio.to_thread(back_options, out["history"], out["status"], cache)
    return web.json_response(out)


@rbac.require_admin("updates_back")
async def handle_back(request: web.Request) -> web.Response:
    """GET /api/v2/updates/back?to=<commit> — what going back there would undo and restart (the confirm
    sheet), or why it cannot."""
    if await asyncio.to_thread(unit_active):
        return web.json_response({"refused": "An update is already running."})
    plan = await asyncio.to_thread(back_plan, request.query.get("to", ""))
    return web.json_response(with_titles(plan))


@rbac.require_admin("updates")
async def handle_start(request: web.Request) -> web.Response:
    """POST /api/v2/updates — start the update in the background; with ``{"to": "<commit>"}``, go back
    to that earlier version (refused past a bigger change)."""
    to = None
    if request.can_read_body:
        try:
            body = await request.json()
        except ValueError:
            body = None
        to = body.get("to") if isinstance(body, dict) else None
        if to is not None and not isinstance(to, str):
            return web.json_response({"error": "That is not a version Logos knows."}, status=400)
    user = rbac._signed_in(request)
    if to and not rbac.is_admin(user, "updates_back"):         # going back: whoever manages Logos only
        return web.json_response({"error": "Only someone who manages Logos can go back to an earlier version."},
                                 status=403)
    error = await asyncio.to_thread(start, to or None, by_name(user))
    if error:
        full = rbac.is_admin(user, "updates_back")
        return web.json_response({"error": error if full else plain_refusal(error)}, status=409)
    request.app.pop("updates_plan", None)
    logger.info("updates: %s by %s", f"going back to {to}" if to else "started", user.get("username"))
    return web.json_response({"started": True})


# The reminder (23 Nov): every admin with `updates` (whoever manages Logos, and household admins) sees
# "An update is ready" in Notifications, with a button to Settings › Updates. Checked in the background at most every few hours, so Notifications never
# waits on a git fetch; the Updates screen's own check (a minute's cache) also counts.
REMIND_EVERY_S = 6 * 3600


async def _refresh_plan(app: web.Application) -> None:
    try:
        plan = await asyncio.to_thread(check_plan)
        app["updates_plan"] = (asyncio.get_running_loop().time(), plan)
    except Exception:                                    # pragma: no cover - checked again later
        logger.warning("updates: background check failed", exc_info=True)
    finally:
        app.pop("updates_checking", None)


def reminder(app: web.Application) -> Optional[Dict[str, Any]]:
    """A ``needs`` notification when there is something to install, from what was last checked; starts
    a check in the background when that is old. None when up to date, unknown or refused."""
    loop = asyncio.get_running_loop()
    cached = app.get("updates_plan")
    if (not cached or loop.time() - cached[0] > REMIND_EVERY_S) and not app.get("updates_checking"):
        app["updates_checking"] = asyncio.ensure_future(_refresh_plan(app))
    plan = cached[1] if cached else None
    commits = (plan or {}).get("commits") or []
    if not commits or (plan or {}).get("refused"):
        return None
    newest = str(commits[0].get("sha") or "")
    first_seen = app.setdefault("updates_first_seen", {}).setdefault(newest, time.time())
    n = len(commits)
    return {"id": f"logos-update:{newest}", "kind": "logos-update", "type": "needs", "ts": first_seen,
            "title": "An update for Logos is ready",
            "text": f"{n} change{'' if n == 1 else 's'} to install, the newest: {commits[0].get('subject') or ''}".strip(),
            "link": "#/settings/updates"}


def register(app: web.Application) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/updates", handle_get)
    app.router.add_get("/api/v2/updates/back", handle_back)
    app.router.add_post("/api/v2/updates", require_csrf(handle_start))
