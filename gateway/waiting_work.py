"""One list of the work that waits for the AI computer (8 Dec, step 1 of the one queue).

When the AI computer is off, each kind of work looks after its own second try (docs/model-downtime.md): a chat
message is kept by the agent's ``logos-waitlist`` plugin and sent again when the model is back; a scheduled job that
failed is run once more by ``rerun_after_outage.py``. This module changes none of that. It only *reads* what those two
keep, in every agent, and puts it in one list, so the Models page can show everything that is parked and when it will
be tried, as rows that stay still between tries.

What is read, per agent, by a short-lived helper container with no network and the agent's home read-only (the way
gateway/run_timeline.py and gateway/agent_stats.py read): from ``waitlist.json`` each waiting conversation's
*platform and time only* (its key, the session id, and any text never leave the volume); from ``cron/jobs.json`` each
job's id, name and whether its last failure was the AI computer being off; from ``.rerun_after_outage`` which of those
were run again already. Which jobs still wait is decided by ``rerun_after_outage.due`` itself (through
run_timeline), so the list and the thing that re-runs can not disagree.

Not in the list:

- **noticeboard checks**: they try again by themselves every half hour while a message is unread, but nothing in the
  agent's files says "unread because the AI computer was off" (the half-hour stamp is kept after the message is read:
  infra/agent-jobs/noticeboard_state.py), so a row for them would be a guess;
- **web chat**: the message waits in the person's browser, not in Logos;
- **the house speaker**: a request there is answered at once ("the AI computer is off"), never kept.

An item is ``{agent, kind: "message" | "job", what, since, next, gives_up}``: ``what`` is the place a message came
from ("a message in Matrix") or the job's name, never a word of a message; ``next`` says in plain words when it is
tried; ``gives_up`` is when it no longer will be (a message after 12 hours gets a note instead of an answer; a job runs
again only the same day, the nightly tidy only before 09:00). Messages first, then jobs, as the model's own queue
orders them; the oldest first within each.

The reads are slow (a container per agent), and the Models page asks every few seconds, so the list is kept:
:func:`cached` answers at once with the last list, :func:`stale` says when a new read is due (sooner while the AI
computer is off or something waits), and :func:`refresh` does it (blocking: run it in a thread, one at a time).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

MAX_AGE = 12 * 3600          # a waiting message older than this gets a note, not an answer (logos-waitlist MAX_AGE)
BUSY_SECONDS = 20            # between reads while the AI computer is off or something waits
QUIET_SECONDS = 120          # between reads otherwise
SHOWN = 50                   # at most this many rows are sent
KINDS = ("message", "job")
PLACES = {"matrix": "Matrix", "telegram": "Telegram", "signal": "Signal", "whatsapp": "WhatsApp", "discord": "Discord",
          "slack": "Slack", "email": "email", "sms": "SMS"}
NEXT_BACK = "when the AI computer is back"

# Runs in the helper container. It prints numbers, platform names, job ids and job names only.
READER = r'''
import json, os
H = "/opt/data"
OFF = ("model_server_off", "the AI computer is off", "LM Studio isn't running")
out = {"waiting": [], "jobs": {}, "rerun": []}
try:
    w = json.load(open(os.path.join(H, "waitlist.json")))
    for v in (w.values() if isinstance(w, dict) else []):
        if isinstance(v, dict):
            out["waiting"].append([str(v.get("platform") or "")[:24], float(v.get("since") or 0)])
except Exception:
    pass
try:
    data = json.load(open(os.path.join(H, "cron", "jobs.json")))
    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    for j in (jobs.values() if isinstance(jobs, dict) else jobs):
        f = j.get("last_failure") or {}
        if f.get("at") and any(o in str(f.get("detail")) for o in OFF):
            out["jobs"][str(j.get("id"))] = {"name": str(j.get("name") or "")[:80], "no_agent": bool(j.get("no_agent")),
                "last_status": str(j.get("last_status") or ""), "failed_at": str(f.get("at")), "failed_off": True}
except Exception:
    pass
try:
    out["rerun"] = [l.strip() for l in open(os.path.join(H, ".rerun_after_outage")) if l.strip()][-400:]
except Exception:
    pass
print(json.dumps(out))
'''


def parse(out: Optional[str]) -> Optional[dict]:
    """The reader's answer, or None when it is not what the reader prints."""
    try:
        got = json.loads(out or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(got, dict) or not isinstance(got.get("waiting"), list) or not isinstance(got.get("jobs"), dict):
        return None
    return got


def _place(platform: str) -> str:
    p = str(platform or "").strip().lower()
    return f"a message in {PLACES[p]}" if p in PLACES else "a message"


def _job_until(name: str, failed: dt.datetime) -> float:
    """When a failed job is no longer run again: the end of its day, the nightly tidy at 09:00 (rerun_after_outage)."""
    day = failed.replace(hour=0, minute=0, second=0, microsecond=0)
    return (day + (dt.timedelta(hours=9) if name == "consolidate" else dt.timedelta(days=1))).timestamp()


def items(agent: str, raw: Mapping[str, Any], now: float) -> List[dict]:
    """One agent's waiting work from its reader's answer. ``agent`` is the name to show."""
    from gateway import run_timeline
    out: List[dict] = []
    for row in raw.get("waiting") or []:
        try:
            platform, since = str(row[0]), float(row[1])
        except (TypeError, ValueError, IndexError):
            continue
        if since <= 0:
            continue
        late = now - since > MAX_AGE
        out.append({"agent": agent, "kind": "message", "what": _place(platform), "since": since,
                    "next": ("a note instead of an answer, " if late else "") + NEXT_BACK, "gives_up": since + MAX_AGE})
    jobs = {str(k): v for k, v in (raw.get("jobs") or {}).items() if isinstance(v, dict)}
    for jid in sorted(run_timeline._queued_jobs(jobs, [str(x) for x in raw.get("rerun") or []], now)):
        j = jobs.get(jid) or {}
        try:
            failed = dt.datetime.fromisoformat(str(j.get("failed_at"))).astimezone()
        except (TypeError, ValueError):
            continue
        name = str(j.get("name") or "a scheduled job")
        out.append({"agent": agent, "kind": "job", "what": name, "since": failed.timestamp(),
                    "next": NEXT_BACK + (", before 09:00" if name == "consolidate" else ", today"),
                    "gives_up": _job_until(name, failed)})
    return out


def ordered(rows: List[dict]) -> List[dict]:
    """Messages, then jobs (the order the model's queue serves them); the oldest first within each."""
    return sorted(rows, key=lambda r: (KINDS.index(r["kind"]) if r["kind"] in KINDS else len(KINDS), r["since"], r["agent"]))


def waiting(runtime: Any, now: float = 0.0) -> List[dict]:
    """The whole list, read now from every agent. Blocks (a helper container per agent): run it in a thread."""
    from gateway import agent_stats
    now = now or time.time()
    rows: List[dict] = []
    try:
        names = list(runtime.defined())
    except Exception as e:
        logger.info("waiting work: the agents could not be listed (%s)", type(e).__name__)
        return []
    for name in names:
        try:
            raw = parse(agent_stats._run(runtime, f"logos-home-{name}", "/opt/data", "/usr/local/bin/python3",
                                         agent_stats.AGENT_IMAGE, ["-c", READER]))
            if raw is None:
                continue
            try:
                shown = str((runtime.load(name) or {}).get("display_name") or name)
            except Exception:
                shown = name
            rows.extend(items(shown, raw, now))
        except Exception as e:
            logger.info("waiting work: %s could not be read (%s)", name, type(e).__name__)
    return ordered(rows)


# ── the list as it was last read ───────────────────────────────────────────────

_kept: Dict[str, Any] = {"at": 0.0, "rows": []}
_reading = threading.Lock()
reading: Dict[str, Any] = {"task": None}      # the read going on behind an answer (gateway/dashboard_api.model_queue)


def cached() -> List[dict]:
    return list(_kept["rows"])


def stale(now: float, off: bool = False) -> bool:
    """Is a new read due? Sooner while the AI computer is off or something waits."""
    return now - _kept["at"] >= (BUSY_SECONDS if off or _kept["rows"] else QUIET_SECONDS)


def refresh(runtime: Any, now: float = 0.0) -> List[dict]:
    """Read again and keep it; one read at a time (a second caller gets the kept list). Blocks."""
    if not _reading.acquire(blocking=False):
        return cached()
    try:
        now = now or time.time()
        _kept["at"] = now                  # stamped first: a slow read is not started again under itself
        _kept["rows"] = waiting(runtime, now)
        return cached()
    finally:
        _reading.release()


def forget() -> None:
    """For tests: nothing kept."""
    _kept.update(at=0.0, rows=[])
    reading["task"] = None


def view(rows: List[dict], names: bool) -> dict:
    """What one person is sent: the rows (at most :data:`SHOWN`) with agents' names for whoever may see names;
    for anyone else only how many of each kind."""
    counts = {k: sum(1 for r in rows if r["kind"] == k) for k in KINDS}
    out: Dict[str, Any] = {"parked_n": len(rows), "parked_kinds": counts}
    if not names:
        return {**out, "parked": [], "parked_more": 0}
    return {**out, "parked": [dict(r) for r in rows[:SHOWN]], "parked_more": max(0, len(rows) - SHOWN)}
