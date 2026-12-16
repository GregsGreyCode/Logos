"""What Logos holds of each agent's timed jobs (docs/turn-origin.md, docs/agent-jobs.md): the authoritative record.

The schedule stays with the agents (hermes cron, inside the agent). Logos keeps, beside the other origin files
(``job-records.json``), for each agent and job: the job's **name**, a **fingerprint** (sha256) of its instructions (the
prompt text, and the names of its scripts), its **schedule as written** and its time zone, and ``made_by``:

- ``logos``: one of Logos's own jobs. Written by :meth:`agent_runtime.AgentRuntime.sbx` at the one place Logos creates a
  job (every ``hermes cron create``), so a record always matches what was installed; ``up`` writes all of them again and
  drops the records of jobs the agent does not have (the records of its paused jobs stay).
- ``agent``: any other job the gateway has seen (a timed routine an agent or a person made), kept by job id with its
  fingerprint, so a changed job shows as a new fingerprint on the same id. The Routines page's read of one job
  (``jobs.json``) is the only place the gateway sees one; nothing here lists them all.

The agent's ``logos-origin`` plugin sends the same fingerprint of the job it is running (it computes it from the job
definition hermes holds, :func:`fingerprint` is copied there), and :meth:`turn_origin.Origins.claim` compares. Standard
library only. Nothing here refuses anything.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shlex
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

FILE = "job-records.json"
MADE_BY = ("logos", "agent")
#: A scheduled run is plausible when the occurrence it names is no more than this long ago (a job waits behind people's
#: chats for the one model, and hermes catches a missed run up within its grace) and not more than a short way ahead.
WINDOW_S = 3 * 3600
AHEAD_S = 120
MAX_AGENT_JOBS = 200
_CRON_FIELDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
_HEX = re.compile(r"[0-9a-f]{64}")
_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_FLAGS_WITH_NO_VALUE = {"--no-agent", "--continuity", "--paused"}


def fingerprint(prompt: Any = "", script: Any = "", monitor_script: Any = "") -> str:
    """sha256 of a job's instructions: its prompt text (stripped, as hermes keeps it) and the names of its pre-run and
    monitor scripts. The plugin computes the same thing from the job hermes holds (infra/agent-plugins/logos-origin)."""
    parts = [str(prompt or "").strip(), str(script or "").strip(), str(monitor_script or "").strip()]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


# ── the job Logos creates, read from its own command ───────────────────────────────────────────────────────────────

def parse_create(command: str, prompt_input: Optional[str] = None) -> Optional[Dict[str, str]]:
    """The job one ``hermes cron create`` command makes, as ``{name, schedule, timezone, script, monitor_script, prompt}``,
    or None when ``command`` is not one or cannot be read with certainty. The prompt is the command's last word, or
    ``"$(cat)"`` for ``prompt_input`` (how Logos passes a long one)."""
    m = re.search(r"\bhermes cron create\s+(.*)", command or "", re.S)
    if not m:
        return None
    try:
        words = shlex.split(m.group(1))
    except ValueError:
        return None
    opts: Dict[str, str] = {}
    free: List[str] = []
    i = 0
    while i < len(words):
        w = words[i]
        if w.startswith("--"):
            if w in _FLAGS_WITH_NO_VALUE:
                i += 1
                continue
            if i + 1 >= len(words):
                return None
            opts[w[2:]], i = words[i + 1], i + 2
        else:
            free.append(w)
            i += 1
    if not 1 <= len(free) <= 2 or not _NAME.fullmatch(opts.get("name", "")):
        return None
    prompt = free[1] if len(free) == 2 else ""
    if prompt == "$(cat)":
        prompt = prompt_input or ""
    return {"name": opts["name"], "schedule": free[0], "timezone": opts.get("timezone", ""),
            "script": opts.get("script", ""), "monitor_script": opts.get("monitor-script", ""), "prompt": prompt}


# ── the schedule: what the standard library can evaluate ──────────────────────────────────────────────────────────

def _field(text: str, lo: int, hi: int) -> Optional[set]:
    out: set = set()
    for part in text.split(","):
        rng, _, step = part.partition("/")
        if step and not step.isdigit():
            return None
        n = int(step) if step else 1
        if n < 1:
            return None
        if rng == "*":
            a, b = lo, hi
        elif re.fullmatch(r"\d{1,2}", rng):
            a = int(rng)
            b = hi if step else a
        elif re.fullmatch(r"\d{1,2}-\d{1,2}", rng):
            a, b = (int(x) for x in rng.split("-"))
        else:
            return None
        if not (lo <= a <= b <= hi):
            return None
        out.update(range(a, b + 1, n))
    return out


def cron_matches(expr: str, when: datetime) -> Optional[bool]:
    """Whether ``when`` (to the minute, in the zone the expression is written in) is an occurrence of the five-field cron
    line ``expr``; None when this cannot say (names, ``L``/``#``, a line of another shape: only numbers, ``*``, lists,
    ranges and steps are read). Day of month and day of week, both given, match on either, as cron does."""
    fields = str(expr or "").split()
    if len(fields) != 5:
        return None
    sets = [_field(f, lo, hi) for f, (lo, hi) in zip(fields, _CRON_FIELDS)]
    if any(s is None for s in sets):
        return None
    minute, hour, dom, mon, dow = sets
    dow = {d % 7 for d in dow}
    day_ok, wd_ok = when.day in dom, (when.isoweekday() % 7) in dow
    both = fields[2] != "*" and fields[4] != "*"
    day = (day_ok or wd_ok) if both else (day_ok and wd_ok)
    return when.minute in minute and when.hour in hour and when.month in mon and day


def _instant(text: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def plausible(record: Mapping[str, Any], source: str, scheduled: Any, now: float) -> Tuple[bool, bool]:
    """``(plausible, checked)``: whether the time a run claims fits the job's schedule. A manual run (``source`` ``direct``)
    has no scheduled time and passes with ``checked`` False. Otherwise the occurrence the run names must be one of the
    schedule's and no more than :data:`WINDOW_S` ago. When the schedule cannot be evaluated with the standard library (a
    line that is not five numeric fields, no time zone, a zone the machine does not know) the time is **not checked**:
    ``(True, False)``."""
    if str(source or "") == "direct":
        return True, False
    when = _instant(scheduled)
    if when is None:
        return False, True
    zone = None
    if record.get("timezone"):
        try:
            from zoneinfo import ZoneInfo
            zone = ZoneInfo(str(record["timezone"]))
        except Exception:
            zone = None
    expr = str(record.get("schedule") or "")
    if zone is None or len(expr.split()) != 5:
        return True, False
    if when.tzinfo is None:
        when = when.replace(tzinfo=zone)
    local = when.astimezone(zone)
    match = cron_matches(expr, local)
    if match is None:
        return True, False
    age = now - when.astimezone(timezone.utc).timestamp()
    return bool(match and -AHEAD_S <= age <= WINDOW_S), True


def for_env(env: Mapping[str, str]) -> "JobRecords":
    """The records beside the other origin files (``LOGOS_HOME``, else ``~/.logos``)."""
    return JobRecords(Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos"))


# ── the file ─────────────────────────────────────────────────────────────────────────────────────────────────────────

class JobRecords:
    """``{agent: {key: record}}`` in ``folder/job-records.json``. A Logos job's key is its name; another job's is
    ``id:<job id>``. Written by the runtime (maybe another process than the gateway), so every change reads the file
    again under a lock, and a reader notices a change by the file's time and identity (each write is a new file)."""

    def __init__(self, folder: Any, clock=time.time) -> None:
        self.path = Path(folder) / FILE
        self.clock = clock
        self._lock = threading.Lock()
        self._seen: Tuple[int, int, int] = (-1, -1, -1)
        self._data: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def _read(self) -> Dict[str, Dict[str, Dict[str, Any]]]:
        try:
            st = self.path.stat()
        except OSError:
            self._seen, self._data = (-1, -1, -1), {}
            return self._data
        if (st.st_mtime_ns, st.st_size, st.st_ino) != self._seen:
            try:
                raw = json.loads(self.path.read_text())
            except (OSError, ValueError):
                raw = {}
            self._data = {a: {k: v for k, v in rows.items() if isinstance(v, dict)} for a, rows in raw.items()
                          if isinstance(rows, dict)} if isinstance(raw, dict) else {}
            self._seen = (st.st_mtime_ns, st.st_size, st.st_ino)
        return self._data

    def _write(self, data: Dict[str, Any]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, sort_keys=True))
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except OSError as e:
            logger.info("job records: not kept (%s)", type(e).__name__)

    def _change(self, edit) -> None:
        """Read the file again, apply ``edit(data)``, write it back; the lock is the file's own, so two processes agree."""
        with self._lock:
            lock = None
            try:
                import fcntl
                self.path.parent.mkdir(parents=True, exist_ok=True)
                lock = open(self.path.with_suffix(".lock"), "w")
                fcntl.flock(lock, fcntl.LOCK_EX)
            except (ImportError, OSError):
                lock = None
            try:
                self._seen = (-1, -1, -1)
                data = {a: dict(rows) for a, rows in self._read().items()}
                edit(data)
                self._write(data)
                self._seen = (-1, -1, -1)
            finally:
                if lock is not None:
                    lock.close()

    # Logos's own jobs
    def set_own(self, agent: str, name: str, prompt: str = "", schedule: str = "", timezone_: str = "", script: str = "",
                monitor_script: str = "") -> None:
        """What Logos has just installed: written again on every create, so the record is always what is running."""
        rec = {"name": name, "fingerprint": fingerprint(prompt, script, monitor_script), "schedule": schedule,
               "timezone": timezone_, "script": script, "monitor_script": monitor_script, "made_by": "logos",
               "at": round(self.clock(), 1)}
        self._change(lambda d: d.setdefault(str(agent), {}).__setitem__(name, rec))

    def keep_own(self, agent: str, names: Any) -> None:
        """After ``up``: the records of Logos's jobs the agent does not have are dropped (the others are untouched)."""
        keep = set(names)

        def edit(d: Dict[str, Any]) -> None:
            rows = d.get(str(agent), {})
            for k in [k for k, v in rows.items() if v.get("made_by") == "logos" and k not in keep]:
                rows.pop(k)
        self._change(edit)

    def own(self, agent: str, name: str) -> Optional[Dict[str, Any]]:
        """Logos's record of its own job ``name`` for ``agent``, or None."""
        with self._lock:
            rec = self._read().get(str(agent), {}).get(str(name))
        return dict(rec) if rec and rec.get("made_by") == "logos" else None

    # Any other job the gateway has seen
    def note_agent_job(self, agent: str, job_id: str, name: str, prompt: str = "", schedule: str = "", timezone_: str = "",
                       script: str = "", monitor_script: str = "") -> None:
        """A job an agent or a person made, as read from the agent's ``jobs.json``: kept as last read (a changed one is a new
        fingerprint on the same id). Never overwrites one of Logos's own."""
        key = f"id:{job_id}"
        rec = {"id": job_id, "name": str(name)[:80], "fingerprint": fingerprint(prompt, script, monitor_script), "schedule": str(schedule or ""),
               "timezone": str(timezone_ or ""), "script": str(script or ""), "monitor_script": str(monitor_script or ""), "made_by": "agent",
               "at": round(self.clock(), 1)}

        def edit(d: Dict[str, Any]) -> None:
            rows = d.setdefault(str(agent), {})
            rows[key] = rec
            extra = sorted((k for k, v in rows.items() if v.get("made_by") == "agent"), key=lambda k: rows[k].get("at", 0))
            for k in extra[:max(0, len(extra) - MAX_AGENT_JOBS)]:
                rows.pop(k)
        self._change(edit)

    def agent_job(self, agent: str, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rec = self._read().get(str(agent), {}).get(f"id:{job_id}")
        return dict(rec) if rec else None

    def rows(self, agent: str) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._read().get(str(agent), {}).values()]
