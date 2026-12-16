"""One list of the work that waits for the AI computer, as the Models page is sent it.

Since 9 Dec the list is **told by the agents themselves** and kept by Logos (gateway/parked_work.py): each agent
reports its whole parked set when it changes. This module turns those stored rows into what the page shows, and that
costs nothing when nothing changed: the rows are in memory, no container is started and no database is read.

The agents still do the retrying (docs/model-downtime.md): a chat message is kept by the agent's ``logos-waitlist``
plugin and sent again when the model is back; a scheduled job that failed is run once more by
``rerun_after_outage.py``; a noticeboard check tries again by itself. Nothing here changes that.

**An agent that has never reported** (one made before 9 Dec and not made again since) is still read the old way, by a
short-lived helper container with no network and its home read-only: from ``waitlist.json`` each waiting
conversation's platform and time only, from ``cron/jobs.json`` each job's id, name and whether its last failure was
the AI computer being off, from ``.rerun_after_outage`` which were run again. That read happens at most every
:data:`FALLBACK_SECONDS` and never for an agent that has reported; it goes away once every agent reports.

Not in the list:

- **web chat**: the message waits in the person's browser, not in Logos;
- **the house speaker**: a request there gets no spoken answer when the model cannot answer, and is never kept.

An item is ``{agent, kind: "message" | "job" | "noticeboard", what, since, next, gives_up, why}``, and ``heard`` (when
its agent last reported) with ``quiet: true`` when that is too long ago to take the row as current. ``why`` (11 Dec)
is what it waits for: "off" (the AI computer), "testing" (a model test has the model), "busy" (the model's line was
too long) or "timeout" (it gave up waiting, and is tried once more); ``next`` says it in words. ``what`` is the place
a message came from ("a message in Matrix"), the job's name, or "a noticeboard check": never a word of a message.
``next`` says in plain words when it is tried; ``gives_up`` is when it no longer will be. Messages first, then jobs,
then noticeboard checks; the oldest first within each.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
from typing import Any, Dict, List, Mapping, Optional

from gateway import outage_rules as _rules

logger = logging.getLogger(__name__)

MAX_AGE = 12 * 3600          # a waiting message older than this gets a note, not an answer (logos-waitlist MAX_AGE)
FALLBACK_SECONDS = 300       # between looks at who has never reported (and the old read of those agents)
SHOWN = 50                   # at most this many rows are sent
KINDS = ("message", "job", "noticeboard")
NEXT_NOTICEBOARD = "within 30 minutes, by itself"
PLACES = {"matrix": "Matrix", "telegram": "Telegram", "signal": "Signal", "whatsapp": "WhatsApp", "discord": "Discord",
          "slack": "Slack", "email": "email", "sms": "SMS"}
NEXT_BACK = "when the AI computer is back"
#: When a parked item is tried, by why it is parked (gateway/outage_rules.py WHYS).
NEXT = {"off": NEXT_BACK, "testing": "when the model test is done", "busy": "when the model is free",
        "timeout": "once more, when the model is free"}

# Runs in the helper container. It prints numbers, platform names, job ids and job names only.
READER = r'''
import json, os
H = "/opt/data"
MARKS, TIMEOUT, NOT_TIMEOUT = __MARKS__, __TIMEOUT__, __NOT_TIMEOUT__     # gateway/outage_rules.py
def reason(detail):
    text = str(detail or "")
    for why, marks in MARKS.items():
        if any(m in text for m in marks): return why
    low = text.lower()
    if any(m in low for m in NOT_TIMEOUT): return ""
    return "timeout" if any(m in low for m in TIMEOUT) else ""
out = {"waiting": [], "jobs": {}, "rerun": []}
try:
    w = json.load(open(os.path.join(H, "waitlist.json")))
    for v in (w.values() if isinstance(w, dict) else []):
        if isinstance(v, dict):
            out["waiting"].append([str(v.get("platform") or "")[:24], float(v.get("since") or 0), v.get("why") if v.get("why") in ("testing", "busy", "timeout") else "off"])
except Exception:
    pass
try:
    data = json.load(open(os.path.join(H, "cron", "jobs.json")))
    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    for j in (jobs.values() if isinstance(jobs, dict) else jobs):
        f = j.get("last_failure") or {}
        why = reason(f.get("detail"))
        if f.get("at") and why:
            out["jobs"][str(j.get("id"))] = {"name": str(j.get("name") or "")[:80], "no_agent": bool(j.get("no_agent")),
                "last_status": str(j.get("last_status") or ""), "failed_at": str(f.get("at")), "failed_off": why == "off",
                "failed_why": why}
except Exception:
    pass
try:
    out["rerun"] = [l.strip() for l in open(os.path.join(H, ".rerun_after_outage")) if l.strip()][-400:]
except Exception:
    pass
print(json.dumps(out))
'''.replace("__MARKS__", repr(dict(_rules.MARKS))).replace("__TIMEOUT__", repr(_rules.TIMEOUT)).replace("__NOT_TIMEOUT__", repr(_rules.NOT_TIMEOUT))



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
        why = row[2] if len(row) > 2 and row[2] in NEXT else "off"
        late = now - since > MAX_AGE
        out.append({"agent": agent, "kind": "message", "what": _place(platform), "since": since, "why": why,
                    "next": ("a note instead of an answer, " if late else "") + NEXT[why], "gives_up": since + MAX_AGE})
    jobs = {str(k): v for k, v in (raw.get("jobs") or {}).items() if isinstance(v, dict)}
    for jid in sorted(run_timeline._queued_jobs(jobs, [str(x) for x in raw.get("rerun") or []], now)):
        j = jobs.get(jid) or {}
        try:
            failed = dt.datetime.fromisoformat(str(j.get("failed_at"))).astimezone()
        except (TypeError, ValueError):
            continue
        name = str(j.get("name") or "a scheduled job")
        why = j.get("failed_why") if j.get("failed_why") in NEXT else "off"
        out.append({"agent": agent, "kind": "job", "what": name, "since": failed.timestamp(), "why": why,
                    "next": NEXT[why] + (", before 09:00" if name == "consolidate" else ", today"),
                    "gives_up": _job_until(name, failed)})
    return out


def ordered(rows: List[dict]) -> List[dict]:
    """Messages, then jobs (the order the model's queue serves them); the oldest first within each."""
    return sorted(rows, key=lambda r: (KINDS.index(r["kind"]) if r["kind"] in KINDS else len(KINDS), r["since"], r["agent"]))


def waiting(runtime: Any, now: float = 0.0, skip: Any = ()) -> List[dict]:
    """The old read: every agent not in ``skip`` (those that report), read now from its files. Blocks (a helper
    container per agent read): run it in a thread. Each row carries ``_name``, the agent's own name."""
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
            try:
                _names[name] = str((runtime.load(name) or {}).get("display_name") or name)
            except Exception:
                _names.setdefault(name, name)
            if name in skip:
                continue
            raw = parse(agent_stats._run(runtime, f"logos-home-{name}", "/opt/data", "/usr/local/bin/python3",
                                         agent_stats.AGENT_IMAGE, ["-c", READER]))
            if raw is None:
                continue
            rows.extend({**r, "_name": name} for r in items(_names[name], raw, now))
        except Exception as e:
            logger.info("waiting work: %s could not be read (%s)", name, type(e).__name__)
    return ordered(rows)


# ── the list as the agents told it ──────────────────────────────────────────────

_names: Dict[str, str] = {}                   # agent -> the name to show (learnt at each look, :func:`refresh`)


def _job_next(since: float, until: Optional[float], why: str = "off") -> str:
    """When a parked job is still run again, from its own ``until``: today, before an hour, or until a day."""
    back = NEXT.get(why, NEXT_BACK)
    if not until:
        return back
    a, b = dt.datetime.fromtimestamp(since).astimezone(), dt.datetime.fromtimestamp(until).astimezone()
    if b.date() == a.date():
        return f"{back}, before {b:%H:%M}"
    if b.date() == a.date() + dt.timedelta(days=1) and (b.hour, b.minute) == (0, 0):
        return f"{back}, today"
    return f"{back}, until {(b - dt.timedelta(seconds=1)):%A}"


def told(stored: List[dict], now: float) -> List[dict]:
    """The stored rows (gateway/parked_work.Store.rows) as the page shows them."""
    from gateway import parked_work
    out: List[dict] = []
    for r in stored:
        kind, since, until = r["kind"], float(r["since"]), r.get("until")
        why = r.get("why") if r.get("why") in NEXT else "off"
        if kind == "message":
            what, nxt = _place(r.get("label") or ""), ("a note instead of an answer, " if until and now > until else "") + NEXT[why]
        elif kind == "job":
            what, nxt = r.get("label") or "a scheduled job", _job_next(since, until, why)
        else:
            what, nxt = "a noticeboard check", NEXT_NOTICEBOARD
        heard = float(r.get("reported_at") or 0)
        out.append({"agent": _names.get(r["agent"], r["agent"]), "kind": kind, "what": what, "since": since, "next": nxt, "why": why,
                    "gives_up": until, "heard": heard, "quiet": now - heard > parked_work.QUIET_AFTER})
    return out


# ── agents that have never reported: the old read, rarely ───────────────────────────

_kept: Dict[str, Any] = {"at": 0.0, "rows": []}
_reading = threading.Lock()
reading: Dict[str, Any] = {"task": None}      # the look going on behind an answer (gateway/dashboard_api.model_queue)


def cached(store: Any = None, now: float = 0.0) -> List[dict]:
    """The whole list now: what the agents told (``store``: gateway/parked_work.Store; from memory), and for an agent
    that has never reported its rows as last read. No container, and no database unless a report came since."""
    now = now or time.time()
    reporters = store.reporters() if store is not None else {}
    rows = told(store.rows(now), now) if store is not None else []
    rows += [{k: v for k, v in r.items() if k != "_name"} for r in _kept["rows"] if r.get("_name") not in reporters]
    return ordered(rows)


def stale(now: float, off: bool = False) -> bool:
    """Is a look at who has never reported due? (``off`` is not used any more: the agents tell.)"""
    return now - _kept["at"] >= FALLBACK_SECONDS


def refresh(runtime: Any, now: float = 0.0, store: Any = None) -> List[dict]:
    """Learn the agents' names, and read the old way those that have never reported; one at a time. Blocks."""
    if not _reading.acquire(blocking=False):
        return cached(store, now)
    try:
        now = now or time.time()
        _kept["at"] = now                  # stamped first: a slow read is not started again under itself
        _kept["rows"] = waiting(runtime, now, skip=set(store.reporters()) if store is not None else ())
        return cached(store, now)
    finally:
        _reading.release()


def forget() -> None:
    """For tests: nothing kept."""
    _kept.update(at=0.0, rows=[])
    _names.clear()
    reading["task"] = None


def view(rows: List[dict], names: bool) -> dict:
    """What one person is sent: the rows (at most :data:`SHOWN`) with agents' names for whoever may see names;
    for anyone else only how many of each kind."""
    counts = {k: sum(1 for r in rows if r["kind"] == k) for k in KINDS}
    out: Dict[str, Any] = {"parked_n": len(rows), "parked_kinds": counts}
    if not names:
        return {**out, "parked": [], "parked_more": 0}
    return {**out, "parked": [dict(r) for r in rows[:SHOWN]], "parked_more": max(0, len(rows) - SHOWN)}
