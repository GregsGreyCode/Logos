"""Activity history: an agent's runs kept for 90 days, so the Activity dashboard can show a month quickly.

Greg, 30 Nov: "a dashboard of sorts that helps you understand actions and history". The timeline reader
(gateway/run_timeline.py) reads hermes's own records in a helper container; scanning a month of them on every
page load would be slow, and hermes may forget old sessions. So the gateway keeps what the reader already turned
into runs, a day at a time, once the day is over:

- **Per agent, per finished day**: each run's start and end, kind, job id, outcome, why it failed, how many tools
  and which tools in words, and the session facts :func:`gateway.run_timeline.view` needs to decide who may see it
  (session id, where it came from, the Matrix name of who it is with). Never a message, a prompt, a tool's
  arguments or results: the reader never lets them out of the agent's volume in the first place. Runs, not day
  totals, because who sees what is decided per run: on the shared household agent a person sees only their own
  chats, so a stored count of "chats" would tell them about everyone else's.
- **Quick checks** per day (jobs that needed no AI), and the jobs' names by id (a job removed later still has one).
- **The AI computer, per day** (one for the household, not per agent): minutes it was off, and how long model
  requests waited in the model guard's queue (from the same numbers ``/metrics`` shows, read in-process).

Files: ``<LOGOS_HOME>/activity-history/<agent>.json`` and ``…/model.json``, owner-only. Filled by
:func:`refresh` (every hour, and when someone opens Activity), which reads only the days not kept yet: the first
time, the last :data:`READ_DAYS`; then today and yesterday. Days older than :data:`KEEP_DAYS` are dropped.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

FOLDER = "activity-history"
KEEP_DAYS = 90               # how long a day is kept
READ_DAYS = 60               # the first read goes this far back (the reader's own limit)
REFRESH_SECONDS = 3600       # the runs, every hour
SAMPLE_SECONDS = 300         # the AI computer, every five minutes
RUN_KEYS = ("start", "end", "kind", "job", "sid", "source", "who", "outcome", "why", "tools", "used", "no_model")
_SAFE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def day_of(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def days_between(a: str, b: str) -> int:
    """Whole days from ``a`` to ``b`` (both YYYY-MM-DD)."""
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def day_minus(day: str, n: int) -> str:
    return (dt.date.fromisoformat(day) - dt.timedelta(days=n)).isoformat()


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def _read(path: Path) -> dict:
    try:
        d = json.loads(path.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _run_row(r: Mapping[str, Any]) -> dict:
    """A run as kept: the reader's facts and nothing else (a key it may add later is not kept unread)."""
    row = {k: r.get(k) for k in RUN_KEYS if k in r}
    row["used"] = [str(w) for w in (r.get("used") or [])]
    return row


class History:
    def __init__(self, folder: Path, clock=time.time):
        self.folder = Path(folder) / FOLDER
        self.clock = clock
        self.lock = threading.Lock()

    def _path(self, agent: str) -> Path:
        if not _SAFE.match(agent) or agent == "model":
            raise ValueError("bad agent name")
        return self.folder / f"{agent}.json"

    # ── runs ────────────────────────────────────────────────────────────────────

    def load(self, agent: str) -> dict:
        d = _read(self._path(agent))
        return {"through": str(d.get("through") or ""), "days": dict(d.get("days") or {}), "jobs": dict(d.get("jobs") or {})}

    def days_to_read(self, agent: str) -> int:
        """How many days (today included) a read must cover so every finished day is kept: today and yesterday
        when it is up to date; the days since the last one kept after a gap; :data:`READ_DAYS` the first time."""
        through = self.load(agent)["through"]
        if not through:
            return READ_DAYS
        gap = days_between(through, day_of(self.clock()))
        return max(2, min(READ_DAYS, gap))

    def store(self, agent: str, built: Mapping[str, Any], jobs: Mapping[str, Mapping[str, Any]], read_days: int) -> None:
        """Keep the finished days of a read that covered ``read_days`` days (today included). A day already kept
        is replaced only while it is yesterday (a queued run may since have run): never by a later, shorter read."""
        now = self.clock()
        today = day_of(now)
        first = day_minus(today, max(1, read_days) - 1)
        with self.lock:
            d = self.load(agent)
            fresh: Dict[str, dict] = {}
            day = first
            while day < today:                               # every finished day the read covered, empty ones too
                fresh[day] = {"runs": [], "checks": 0}
                day = day_minus(day, -1)
            for r in built.get("runs") or []:
                k = day_of(float(r.get("start") or 0))
                if k in fresh:
                    fresh[k]["runs"].append(_run_row(r))
            for k, n in (built.get("checks") or {}).items():
                if k in fresh:
                    fresh[k]["checks"] = int(n or 0)
            yesterday = day_minus(today, 1)
            for k, v in fresh.items():
                if k not in d["days"] or k >= yesterday or k > d["through"]:
                    v["runs"].sort(key=lambda r: r.get("start") or 0)
                    d["days"][k] = v
            if fresh:
                d["through"] = max(d["through"], max(fresh))
            for jid, j in (jobs or {}).items():
                name = str((j or {}).get("name") or "")
                if name:
                    d["jobs"][str(jid)] = name
            oldest = day_minus(today, KEEP_DAYS - 1)
            for k in [k for k in d["days"] if k < oldest]:
                del d["days"][k]
            _write(self._path(agent), d)

    def past(self, agent: str, since_day: str) -> Tuple[List[dict], Dict[str, int], Dict[str, dict]]:
        """Kept runs (oldest first) and quick checks from ``since_day`` up to yesterday, and the jobs' names."""
        d = self.load(agent)
        today = day_of(self.clock())
        runs: List[dict] = []
        checks: Dict[str, int] = {}
        for k in sorted(d["days"]):
            if since_day <= k < today:
                runs.extend(d["days"][k].get("runs") or [])
                if d["days"][k].get("checks"):
                    checks[k] = int(d["days"][k]["checks"])
        return runs, checks, {jid: {"name": n} for jid, n in d["jobs"].items()}

    # ── the AI computer (one for the household) ──────────────────────────────────

    def note_model(self, off: Optional[bool], queue: Optional[Mapping[str, Any]]) -> None:
        """One sample: whether the AI computer is off now (None: not known), and the guard's queue numbers
        (``served``, ``queued``, ``wait_avg_s``, ``wait_max_s``, all since the guard started)."""
        now = self.clock()
        path = self.folder / "model.json"
        with self.lock:
            m = _read(path)
            days = dict(m.get("days") or {})
            last = dict(m.get("last") or {})
            row = days.setdefault(day_of(now), {"off_min": 0.0, "served": 0, "waited": 0, "wait_s": 0.0, "wait_max": 0.0})
            if off is True and last.get("t"):
                row["off_min"] = round(row["off_min"] + min(now - float(last["t"]), 2 * SAMPLE_SECONDS) / 60, 1)
            if queue:
                served = int(queue.get("served") or 0)
                queued = int(queue.get("queued") or 0)
                total = float(queue.get("wait_avg_s") or 0) * served
                top = float(queue.get("wait_max_s") or 0)
                restarted = served < int(last.get("served") or 0) or "served" not in last
                if restarted:                           # a new guard counts from zero: all it has is new
                    ds, dq, dw = (served, queued, total) if "served" in last else (0, 0, 0.0)
                    grew = top if "served" in last else 0.0
                else:
                    ds, dq = served - int(last["served"]), queued - int(last.get("queued") or 0)
                    dw = total - float(last.get("total") or 0)
                    grew = top if top > float(last.get("max") or 0) else 0.0
                row["served"] += max(0, ds)
                row["waited"] += max(0, dq)
                row["wait_s"] = round(row["wait_s"] + max(0.0, dw), 1)
                row["wait_max"] = max(row["wait_max"], grew)
                last.update(served=served, queued=queued, total=total, max=top)
            last["t"] = now
            oldest = day_minus(day_of(now), KEEP_DAYS - 1)
            days = {k: v for k, v in days.items() if k >= oldest}
            _write(path, {"days": days, "last": last})

    def model_days(self, since_day: str) -> Dict[str, dict]:
        """``{day: {off_min, served, waited, wait_s, wait_max}}`` from ``since_day`` on."""
        return {k: v for k, v in (_read(self.folder / "model.json").get("days") or {}).items() if k >= since_day}


# ── filling it ──────────────────────────────────────────────────────────────────

async def refresh(app: Any, runtime: Any, agent: str) -> Tuple[Optional[dict], Optional[dict]]:
    """One read of the agent's records (the days not kept yet, at least today and yesterday), its runs built,
    and the finished days kept. Returns ``(raw, built)``, or ``(None, None)`` when it could not be read."""
    from gateway import run_timeline
    from gateway.dashboard_api import WEB_PREFIX
    history: Optional[History] = app.get("activity_history")
    read_days = history.days_to_read(agent) if history else 2
    raw = await asyncio.to_thread(run_timeline.read, runtime, agent, read_days)
    if raw is None:
        return None, None
    activity = app.get("activity")
    built = run_timeline.build(raw, time.time(), stops=activity.stops(agent) if activity else [], web_prefix=WEB_PREFIX)
    if history is not None:
        try:
            await asyncio.to_thread(history.store, agent, built, raw.get("jobs") or {}, read_days)
        except Exception as exc:
            logger.warning("activity history: could not keep %s's days: %s", agent, exc)
    return raw, built


def ai_off(app: Any) -> Optional[bool]:
    """Whether the AI computer is off, from the last minute's check (dashboard_api._watch_ai): None when unknown."""
    loop_now = asyncio.get_running_loop().time()
    ups = [up for t, up in (app.get("model_server_up") or {}).values() if loop_now - t < 3 * 60]
    if not ups:
        return None
    return not any(u is True for u in ups) and any(u is False for u in ups)


async def _loop(app: Any) -> None:
    from gateway import agent_chat, metrics
    await asyncio.sleep(90)                                  # let the gateway settle after a start
    last_runs = 0.0
    while True:
        try:
            history: History = app["activity_history"]
            runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
            if runtime is not None:
                guard = await metrics.guard_health(runtime)
                await asyncio.to_thread(history.note_model, ai_off(app), (guard or {}).get("queue"))
                if time.time() - last_runs >= REFRESH_SECONDS:
                    last_runs = time.time()
                    for name in await asyncio.to_thread(runtime.defined):
                        await refresh(app, runtime, name)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("activity history: %s", exc)
        await asyncio.sleep(SAMPLE_SECONDS)


def register(app: Any, home: Path) -> None:
    app["activity_history"] = History(home)

    async def start(_app: Any) -> None:
        _app["activity_history_task"] = asyncio.create_task(_loop(_app))

    async def stop(_app: Any) -> None:
        task = _app.get("activity_history_task")
        if task:
            task.cancel()
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
