"""Settings › Health (4 Dec): ``logos doctor``'s checks in the app, in plain words, for whoever manages Logos.

``logos doctor`` (logos_cli/doctor.py, logos_cli/doctor_checks.py, docs/doctor.md) checks the host and the running
Logos, read-only. Until now it ran only by hand on the server. Here the dashboard runs the very same checks
(``python -m logos_cli.main doctor --json``, a child process of the dashboard's own, as the same user, with a time
limit) and turns them into a few rows anyone can read::

    Backups        Last one 3 h ago            ok
    Model server   Answering                   ok
    Disk           62% used                    ok

Each row is ok, warn or fail (or ``skip``: not used on this machine). Nothing of the doctor's own text reaches the
page: every row's words are made here from its status and the numbers read out of it (hours, a percentage, how
many agents), so no path, address, port, key or name of a secret is ever shown. Agents are named by their short
name (``household``), which whoever manages Logos sees everywhere anyway. For the details: ``logos doctor`` on the
server (the page says so).

When it runs:

- **Every six hours** (``EVERY_S``), and once soon after the dashboard starts (``FIRST_S``); a scheduled run waits
  while an update is going on (``deploy_running``).
- **When web search stops working:** the web reader's count of searches that went wrong in a row is looked at every
  ten minutes (``WEB_LOOK_S``, one local request); at three (``WEB_BROKEN_RUN``) a run is made at that look, and another
  when searching works again.
- **Check now** on the page: at most once a minute (``MIN_GAP_S``), never two at once.

The dashboard runs as the Logos user, as the doctor does by hand, so every check runs here; none needs root. A check
that cannot run here (the doctor finds no Docker, say) says so in its row, as on the server.

The last result is kept in ``~/.logos/health.json`` (``LOGOS_HOME``): the rows and when, never the doctor's text.

**A phone alert when a row turns red** (off by default): Settings › Health › "Tell me when something fails", which is
the Notifications kind ``health`` (gateway/notify_prefs.py: Quiet, so no alert, until switched to Alert). Only a row that was not failing
the time before alerts, once; the alert names the row ("Disk: failing"), nothing more. Backups is left out (``OWN_ALERT``):
its alert is the Backups widget's, which opens Settings › Backups.
"""
from __future__ import annotations

import asyncio
import calendar
import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from gateway.auth import rbac

logger = logging.getLogger(__name__)

FILE = "health.json"
EVERY_S = 6 * 3600          # a background run
WEB_LOOK_S = 600            # how often the web reader is asked how its searches went (one local request, no search)
WEB_BROKEN_RUN = 3          # searches in a row that went wrong: a run is made now, and its red row alerts
FIRST_S = 300               # the first, after the dashboard starts
MIN_GAP_S = 60              # Check now: at most once a minute
RUN_TIMEOUT_S = 240         # the whole doctor (each of its commands has its own 15 s limit)
DEPLOY_WAIT_S = 1800        # a scheduled run waits for an update in progress, at most this long after it started
DEPLOY_LOOK_S = 60
GROUP = "health"            # the Notifications kind (notify_prefs.GROUPS)
REPO = Path(__file__).resolve().parents[1]

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
_STATUS = {"PASS": OK, "WARN": WARN, "FAIL": FAIL, "SKIP": SKIP}
_RANK = {SKIP: 0, OK: 1, WARN: 2, FAIL: 3}
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")

#: The rows, in the page's order: (id, title, the doctor's labels that belong to it).
ROWS: Tuple[Tuple[str, str], ...] = (
    ("backups", "Backups"),
    ("model", "Model server"),
    ("disk", "Disk"),
    ("agents", "Agents"),
    ("fresh", "Daily fresh start"),
    ("secrets", "Keys and passwords"),
    ("deploy", "Last update"),
    ("search", "File search"),
    ("web", "Web search"),
    ("voicenotes", "Voice notes"),
    ("speaker", "Speaker services"),
    ("host", "The server"),
)
TITLES = dict(ROWS)
# Rows with an alert of their own, left out of Health's: Backups is the Backups widget's (Settings › Backups), one alert.
OWN_ALERT = ("backups",)
HINT = "For the details, run logos doctor on the server."


def home(env: Optional[Mapping[str, str]] = None) -> Path:
    from gateway.local_config import get_logos_home
    return Path(get_logos_home())


def _row_of(label: str) -> Optional[str]:
    """Which row a doctor line belongs to, by its label (logos_cli/doctor*.py); None: a line not known here."""
    if label == "Backup export":
        return "backups"
    if label == "Model guard":
        return "model"
    if label.startswith("Disk"):
        return "disk"
    if label.startswith("Sandbox") or label in ("OpenShell sandboxes", "openshell-prover", "sandboxes"):
        return "agents"
    if label.startswith("Fresh start") or label == "fresh start":
        return "fresh"
    if label.startswith("Secrets") or label in ("Agent secrets", "Host secret files", "Network approvals",
                                                "agent secrets", "secret files", "network approvals"):
        return "secrets"
    if label == "Last deploy":
        return "deploy"
    if label.startswith("Embedder"):
        return "search"
    if label == "Web search":
        return "web"
    if label.startswith("Calendar service"):
        return "secrets"
    if label.startswith("Voice notes"):
        return "voicenotes"
    if label.startswith(("Speaker voices", "Speech to text", "Wake words")):
        return "speaker"
    if label in ("Python", "Docker", "OpenShell CLI", "LOGOS_HOME", "Auth DB"):
        return "host"
    return None


def _agent_of(label: str) -> str:
    """The agent a per-agent line is about ("Sandbox household" → "household"); "" when none, or not a plain name."""
    for prefix in ("Sandbox ", "Secrets ", "Fresh start "):
        if label.startswith(prefix):
            name = label[len(prefix):]
            return name if _NAME.match(name) else ""
    return ""


def _hours(detail: str) -> Optional[int]:
    m = re.search(r"\((\d+) h ago\)", detail or "")
    return int(m.group(1)) if m else None


def _free_share(detail: str) -> Optional[int]:
    """The doctor's disk line ends "(38% free)" (before 12 Dec "(38%)"): the share free."""
    m = re.search(r"\((\d{1,3})%(?: free)?\)\s*$", detail or "")
    return int(m.group(1)) if m else None


def _ago(h: int) -> str:
    if h < 1:
        return "less than an hour ago"
    if h < 48:
        return f"{h} h ago"
    return f"{h // 24} days ago"


def _worst(statuses: Iterable[str]) -> str:
    got = list(statuses)
    return max(got, key=lambda s: _RANK.get(s, 0)) if got else SKIP


def _names(lines: Sequence[Mapping[str, str]], status: str) -> List[str]:
    return sorted({_agent_of(c["label"]) for c in lines if c["status"] == status} - {""})


def _list(names: List[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _words(row: str, lines: Sequence[Mapping[str, str]]) -> str:
    """The row's words, from its lines' statuses and numbers only (never their text)."""
    status = _worst(c["status"] for c in lines)
    if status == SKIP:
        return "Not used on this machine"
    if row == "backups":
        c = lines[0]
        h = _hours(c["detail"])
        if h is not None:
            return f"Last one {_ago(h)}" + ("" if c["status"] == OK else ": later than it should be")
        if c["status"] == FAIL:
            return "The backup folder did not answer"
        return "No backup has finished on this machine yet"
    if row == "model":
        c = lines[0]
        if c["status"] == OK:
            return "Answering"
        if c["status"] == WARN:
            return "The AI computer is off"
        return "Logos cannot reach it"
    if row == "disk":
        used = [100 - f for f in (_free_share(c["detail"]) for c in lines if c["status"] != SKIP) if f is not None]
        text = f"{max(used)}% used" if used else ("Fine" if status == OK else "Could not be measured")
        if status == FAIL:
            return f"{text}: almost full"
        if status == WARN:
            return f"{text}: getting full"
        return text if len(used) < 2 else f"{text} (the fullest of {len(used)})"
    if row in ("agents", "fresh", "secrets"):
        per = [c for c in lines if _agent_of(c["label"]) and c["status"] != SKIP]
        failing, warning = _names(lines, FAIL), _names(lines, WARN)
        if status == OK:
            if row == "agents":
                return f"{len(per)} running, each within its limits" if per else "Fine"
            if row == "fresh":
                return "Each chat starts fresh every morning" if per else "Fine"
            return "Kept where they should be"
        def what(names: List[str]) -> str:
            if row == "agents":
                return f"{_list(names)}: not running or not within {'its' if len(names) == 1 else 'their'} limits"
            if row == "fresh":
                return f"{_list(names)}: not starting fresh"
            return f"Something to {'fix' if names is failing else 'tidy'} for {_list(names)}"
        if failing:
            return what(failing)
        if warning:
            return what(warning)
        return "Something to fix" if status == FAIL else "Something to look at"
    if row == "deploy":
        c = lines[0]
        if c["status"] == OK and c["detail"].startswith("none yet"):
            return "None yet"                    # a new install (12 Dec): nothing to warn about
        return {OK: "Finished", WARN: "Not finished, or finished with problems", FAIL: "Failed"}.get(c["status"], "Unknown")
    if row in ("search", "voicenotes"):
        return {OK: "Answering", FAIL: "Not answering"}.get(status, "Something to look at")
    if row == "web":
        down = lines[0]["detail"].startswith("the web reader")
        return {OK: "Answering", WARN: "The last search found nothing useful",
                FAIL: "Not answering" if down else "Not working: searches find nothing useful"}.get(status, "Something to look at")
    if row == "speaker":
        on = [c for c in lines if c["status"] != SKIP]
        bad = [c for c in on if c["status"] == FAIL]
        return "Answering" if not bad else f"{len(bad)} of {len(on)} not answering"
    if row == "host":
        return {OK: "Docker, OpenShell and Logos's files are fine", WARN: "Something to look at",
                FAIL: "Something to fix"}.get(status, "Fine")
    return {OK: "Fine", WARN: "Something to look at", FAIL: "Something to fix"}.get(status, "")


def rows_of(checks: Iterable[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """The doctor's ``--json`` lines as the page's rows: ``{id, title, status, text}`` (``hint`` when not ok)."""
    by: Dict[str, List[Dict[str, str]]] = {}
    other: List[Dict[str, str]] = []
    for c in checks:
        line = {"status": _STATUS.get(str(c.get("status") or "").upper(), FAIL), "label": str(c.get("label") or ""),
                "detail": str(c.get("detail") or "")}
        row = _row_of(line["label"])
        (by.setdefault(row, []) if row else other).append(line)
    out = []
    for rid, title in ROWS:
        lines = by.get(rid)
        if not lines:
            continue
        status = _worst(c["status"] for c in lines)
        r = {"id": rid, "title": title, "status": status, "text": _words(rid, lines)}
        if status in (WARN, FAIL):
            r["hint"] = HINT
        out.append(r)
    if other:
        status = _worst(c["status"] for c in other)
        out.append({"id": "other", "title": "Other checks", "status": status,
                    "text": {OK: "Fine", WARN: "Something to look at", FAIL: "Something to fix"}.get(status, "Not used here"),
                    **({"hint": HINT} if status in (WARN, FAIL) else {})})
    return out


def broken(error: str) -> List[Dict[str, str]]:
    """The doctor itself could not run: one row that says so (why, in a word: never its output)."""
    return [{"id": "doctor", "title": "The checks", "status": FAIL, "text": f"Could not run ({error})", "hint": HINT}]


def run_doctor(timeout: float = RUN_TIMEOUT_S, env: Optional[Mapping[str, str]] = None) -> List[Dict[str, str]]:
    """Run ``logos doctor --json`` as a child process (blocking) and return the page's rows."""
    try:
        p = subprocess.run([sys.executable, "-m", "logos_cli.main", "doctor", "--json"], cwd=str(REPO),
                           capture_output=True, text=True, timeout=timeout, env=dict(env if env is not None else os.environ))
    except subprocess.TimeoutExpired:
        return broken("it took too long")
    except OSError:
        return broken("it could not start")
    try:
        data = json.loads(p.stdout or "")
        checks = data["checks"]
    except (ValueError, KeyError, TypeError):
        return broken("it gave no answer")
    return rows_of(checks if isinstance(checks, list) else [])


def is_broken(rows: Iterable[Mapping[str, str]]) -> bool:
    rows = list(rows)
    return bool(rows) and all(r.get("id") == "doctor" for r in rows)


def counts(rows: Iterable[Mapping[str, str]]) -> Dict[str, int]:
    out = {OK: 0, WARN: 0, FAIL: 0, SKIP: 0}
    for r in rows:
        out[r.get("status", SKIP)] = out.get(r.get("status", SKIP), 0) + 1
    return out


def newly_failing(before: Iterable[Mapping[str, str]], after: Iterable[Mapping[str, str]]) -> List[Dict[str, str]]:
    """Rows failing now that were not failing the time before (a first run counts every failure as new)."""
    was = {r.get("id"): r.get("status") for r in before}
    return [dict(r) for r in after if r.get("status") == FAIL and was.get(r.get("id")) != FAIL]


class Health:
    """The last result (kept in ``path``), and the runs: one at a time, Check now at most once a minute."""

    def __init__(self, path: Path, runner=run_doctor, clock=time.time) -> None:
        self.path = Path(path)
        self.runner = runner
        self.clock = clock
        self.running = False
        self._lock = asyncio.Lock()
        self._last_asked = 0.0

    def read(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, data: Mapping[str, Any]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, indent=1))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def view(self) -> Dict[str, Any]:
        """What the page gets: the rows, when they were checked and by what, whether a run is going on, and how long
        until Check now may be pressed again."""
        d = self.read()
        wait = max(0, int(MIN_GAP_S - (self.clock() - max(self._last_asked, float(d.get("ran_at") or 0)))))
        return {"ran_at": d.get("ran_at"), "by": d.get("by"), "rows": d.get("rows") or [],
                "counts": counts(d.get("rows") or []), "running": self.running, "wait_s": 0 if self.running else wait,
                "every_h": EVERY_S // 3600}

    def may_ask(self) -> Tuple[bool, int]:
        """(whether Check now may run now, seconds to wait otherwise)."""
        if self.running:
            return False, 0
        since = self.clock() - max(self._last_asked, float(self.read().get("ran_at") or 0))
        return (since >= MIN_GAP_S, max(0, int(MIN_GAP_S - since)))

    async def run(self, by: str, app: Any = None) -> Optional[Dict[str, Any]]:
        """One run (None when one is already going on). Keeps the result; alerts on rows newly failing."""
        if self._lock.locked():
            return None
        async with self._lock:
            self.running = True
            if by == "app":
                self._last_asked = self.clock()
            try:
                saved = self.read()
                before = saved.get("rows") or []
                # 7 Dec review: while the doctor cannot run, the last real rows are kept to compare with, so a
                # row still failing after it runs again does not alert a second time.
                kept = (saved.get("kept") or []) if is_broken(before) else []
                rows = await asyncio.to_thread(self.runner)
                data = {"ran_at": self.clock(), "by": by, "rows": rows}
                if is_broken(rows):
                    data["kept"] = kept if is_broken(before) else before
                try:
                    await asyncio.to_thread(self._write, data)
                except OSError as e:
                    logger.warning("health: the result could not be kept (%s)", type(e).__name__)
                c = counts(rows)
                logger.info("health: checked (%s): %d ok, %d warn, %d fail", by, c[OK], c[WARN], c[FAIL])
                new = [r for r in newly_failing(list(before) + list(kept), rows) if r.get("id") not in OWN_ALERT]
                if new and app is not None:
                    await alert_admins(app, new)
                return data
            finally:
                self.running = False


def admin_usernames() -> List[str]:
    """Everyone who manages Logos (rbac.is_logos_admin: the admin role), by login name."""
    try:
        from gateway.auth import db as auth_db
        rows, _ = auth_db.list_users(limit=50, role="admin", status="active")
    except Exception:
        return []
    return [str(r.get("username")) for r in rows if r and r.get("username") and rbac.is_admin(r, "health")]


def alert_text(rows: Sequence[Mapping[str, str]]) -> Dict[str, str]:
    names = [str(r.get("title") or "") for r in rows][:3]
    body = (f"{names[0]}: failing" if len(names) == 1 else f"Failing: {', '.join(names)}") + ". Open Settings › Health."
    return {"title": "Logos health", "body": body, "link": "#/settings/health", "tag": "logos-health"}


async def alert_admins(app: Any, rows: Sequence[Mapping[str, str]]) -> int:
    """A phone alert to each Logos admin who switched it on (the ``health`` kind is Quiet until then). Never raises."""
    from gateway import push
    sent = 0
    for username in await asyncio.to_thread(admin_usernames):
        try:
            sent += await push.send_to(app, username, GROUP, alert_text(rows))
        except Exception as e:
            logger.info("health: an alert was not sent (%s)", type(e).__name__)
    return sent


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────

@rbac.require_admin("health")
async def handle_get(request: Any) -> Any:
    """GET /api/v2/health — the last checks, in plain words."""
    from aiohttp import web
    h: Health = request.app["health"]
    return web.json_response(await asyncio.to_thread(h.view))


@rbac.require_admin("health")
async def handle_run(request: Any) -> Any:
    """POST /api/v2/health/run — Check now: starts a run (202) and returns at once; the page asks GET until it ends.
    429 within a minute of the last, 409 while one runs."""
    from aiohttp import web
    h: Health = request.app["health"]
    ok, wait = await asyncio.to_thread(h.may_ask)
    if not ok:
        if h.running:
            return web.json_response({"error": "running", "message": "The checks are running already."}, status=409)
        return web.json_response({"error": "too_soon", "wait_s": wait,
                                  "message": f"Checked a moment ago: again in {wait} s."}, status=429)
    task = asyncio.ensure_future(h.run("app", request.app))
    request.app.setdefault("health_tasks", set()).add(task)
    task.add_done_callback(request.app["health_tasks"].discard)
    await asyncio.sleep(0)                       # running is set before the answer
    return web.json_response({"started": True, "running": True}, status=202)


def deploy_running(path: Optional[Path] = None, now: Optional[float] = None) -> bool:
    """An update (scripts/logos-deploy) going on now: its agents are being recreated, so not Ready yet. One that
    started more than DEPLOY_WAIT_S ago is not waited for (a deploy that was killed stays "running")."""
    path = path if path is not None else Path.home() / ".logos" / "deploy-status.json"
    try:
        st = json.loads(path.read_text())
        if st.get("state") != "running":
            return False
        started = calendar.timegm(time.strptime(str(st.get("started") or ""), "%Y-%m-%dT%H:%M:%SZ"))
    except (OSError, ValueError, AttributeError):
        return False
    return (time.time() if now is None else now) - started < DEPLOY_WAIT_S


async def after_deploy(running=deploy_running, sleep=asyncio.sleep) -> None:
    """Wait while an update is going on (7 Dec review: the first run after a deploy's restart found agents not
    yet recreated, and alerted)."""
    while await asyncio.to_thread(running):
        await sleep(DEPLOY_LOOK_S)


async def _loop(app: Any) -> None:
    await asyncio.sleep(FIRST_S)
    while True:
        try:
            await after_deploy()
            await app["health"].run("schedule", app)
        except Exception as e:                   # never take the dashboard down
            logger.warning("health: the scheduled check failed (%s)", type(e).__name__)
        await asyncio.sleep(EVERY_S)


def searches_failing(get: Any = None) -> Optional[int]:
    """How many of the agents' web searches in a row went wrong, as the web reader counts them (0: fine; None: no
    web reader here, or it did not answer). No search is made and nothing is read but the count."""
    try:
        if get is None:
            from gateway import agent_runtime, web_host
            import urllib.request
            url = f"http://{web_host.WebHost(agent_runtime.AgentRuntime()).bind_address()}:{web_host.PORT}/health"
            with urllib.request.urlopen(url, timeout=5) as r:      # (the address: one docker call, as the doctor makes)
                body = json.loads(r.read(20000))
        else:
            body = get()
        return int(((body or {}).get("search") or {}).get("run") or 0)
    except Exception:
        return None


def web_needs_a_run(run: Optional[int], rows: Iterable[Mapping[str, str]]) -> bool:
    """Web search has just stopped working (or works again) and the row does not say so yet. Never when the reader
    did not answer, or when the last run has no Web search row (the doctor could not run): the next scheduled run
    is soon enough for those."""
    web = [r.get("status") for r in rows if r.get("id") == "web"]
    if run is None or not web:
        return False
    red = web[0] == FAIL
    return (run >= WEB_BROKEN_RUN and not red) or (run == 0 and red)


async def _web_loop(app: Any, look=searches_failing, sleep=asyncio.sleep) -> None:
    """Six hours is long to learn that the agents cannot search: the count is looked at every ten minutes, and a
    run is made when it turns (the run's red row is what alerts, once)."""
    while True:
        await sleep(WEB_LOOK_S)
        try:
            run = await asyncio.to_thread(look)
            if web_needs_a_run(run, app["health"].read().get("rows") or []) and not deploy_running():
                await app["health"].run("schedule", app)
        except Exception as e:                   # never take the dashboard down
            logger.warning("health: the web search look failed (%s)", type(e).__name__)


async def _start(app: Any) -> None:
    if os.environ.get("LOGOS_HEALTH_SCHEDULE", "1") != "0":
        app["health_task"] = asyncio.ensure_future(_loop(app))
        app["health_web_task"] = asyncio.ensure_future(_web_loop(app))


async def _stop(app: Any) -> None:
    for task in (app.get("health_task"), app.get("health_web_task")):
        if task:
            task.cancel()


def register(app: Any, path: Optional[Path] = None) -> None:
    from gateway.auth.middleware import require_csrf
    app["health"] = Health(path if path is not None else home() / FILE)
    app.router.add_get("/api/v2/health", handle_get)
    app.router.add_post("/api/v2/health/run", require_csrf(handle_run))
    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
