"""An agent tells Logos what it has parked until the AI computer is back (9 Dec).

The agent still retries its own work (the ``logos-waitlist`` plugin re-sends chat messages, ``rerun_after_outage.py``
runs scheduled jobs again, the noticeboard checks retry by themselves). This only says so to Logos, which keeps one
list for every agent (gateway/parked_work.py) and shows it on the Models page.

A report is the agent's **whole** parked set, read from its own files, never a single event: a lost report is put
right by the next one, and Logos has nothing to reconcile. It is sent only when the set changed, and every ten
minutes while it is not empty; an agent with nothing parked and nothing changed sends nothing at all. The first report
ever is sent even when empty, so Logos knows this agent reports.

What leaves the volume, per item: its kind, an opaque key (a salted hash; never the session id), the platform's name
for a message or the job's name for a job, two times, and since 11 Dec why it is parked when that is not the AI
computer being off (``why``: "testing", "busy" or "timeout"). Never message text, a session id or a room id.

11 Dec: work is parked for more than the AI computer being off (docs/model-downtime.md, "Busy, tested, or too
slow"). The marks that tell why a failure happened, and what the model guard's health says of the model being free
again, are here, for the plugin and the rerun script both.

Sending never holds up a turn or a job: three seconds at most, failures swallowed. Standard library only: imported by
the plugin (plugins/) and by the job script (scripts/), and by the tests.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.request

HOME = os.environ.get("HERMES_HOME", "/opt/data")
STATE = ".parked_report"              # {digest, sent_at, seq, salt}: what was last told to Logos
RULES_FILE = "outage_rules.json"      # written by Logos (gateway/outage_rules.py)
TOKEN_ENV, URL_ENV, AGENT_ENV = "LOGOS_PARKED_TOKEN", "LOGOS_PARKED_URL", "LOGOS_AGENT_NAME"
HEARTBEAT = 600.0                     # seconds between reports while something is parked and nothing changed
DEBOUNCE = 2.0                        # changes this close together are one report
TIMEOUT = 3.0
MAX_ITEMS = 200
# Why a failure happened, found by these marks in its text (the guard's codes and its plain words; the same tuples
# as gateway/outage_rules.py MARKS, held together by a test). Each is named for what it is:
OFF = ("model_server_off", "the AI computer is off", "LM Studio isn't running")        # the AI computer is off
TESTING = ("model_busy_testing", "can't answer right now: the model is being tested")     # held for a model test
BUSY = ("model_busy_line", "model_busy", "can't answer right now: the model is busy")     # the line was too long
# A scheduled job that gave up waiting on the model (lower case; hermes's own words for a request that timed out
# and for a job that went quiet). Never a job's own script, and never a failure that would only happen again:
TIMEOUT = ("timed out", "timeout", "idle for ")
NOT_TIMEOUT = ("script timed out", "context size", "context length", "repetition", "runaway",
               "went round in circles", "ran out of steps")
WHYS = ("off", "testing", "busy", "timeout")


def failure_reason(detail) -> str:
    """Why a failure's text says it happened: "off", "testing", "busy", "timeout", or "" for anything else."""
    text = str(detail or "")
    for why, marks in (("off", OFF), ("testing", TESTING), ("busy", BUSY)):
        if any(m in text for m in marks):
            return why
    low = text.lower()
    if any(m in low for m in NOT_TIMEOUT):
        return ""
    return "timeout" if any(m in low for m in TIMEOUT) else ""


def once_key(job_id, failed_at) -> str:
    """The stamp that says a job that timed out was already run again that day (one such rerun a day, so a job
    that times out every time is not run for ever)."""
    return f"{job_id} timeout {str(failed_at)[:10]}"


def free(health) -> bool:
    """From the model guard's ``/guard/health``: can parked work be sent now? Not while the model server is off,
    held for a model test, or its line is long (``busy``; a guard from before 11 Dec says nothing of that)."""
    if not isinstance(health, dict):
        return False
    return not health.get("model_server_off", True) and not health.get("busy")


NOTICEBOARD_JOBS = ("noticeboard-check", "noticeboard-urgent")
# The same values as gateway/outage_rules.py RULES (a test holds them together): used when Logos wrote no file.
DEFAULT_RULES = {
    "message_max_age_s": 12 * 3600,
    "jobs": {"default": {"days": 0, "before_hour": 24}, "consolidate": {"days": 0, "before_hour": 9}},
    "not_queued": ["morning-briefing", "morning-briefing-weekend", "noticeboard-check", "noticeboard-urgent"],
}


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def rules(home: str = "") -> dict:
    """The outage rules Logos wrote into this home, or the ones every agent had before."""
    got = _read_json(os.path.join(home or HOME, RULES_FILE), None)
    if not isinstance(got, dict) or not isinstance(got.get("jobs"), dict) or not isinstance(got.get("not_queued"), list):
        return DEFAULT_RULES
    return got


def job_window(rule_set: dict, name) -> tuple:
    """(days after the day it failed, hour it must still be before) for a job of this name."""
    jobs = rule_set.get("jobs") or {}
    w = jobs.get(name) or jobs.get("default") or {}
    try:
        return int(w.get("days", 0)), int(w.get("before_hour", 24))
    except (TypeError, ValueError):
        return 0, 24


def settings(home: str = "") -> dict:
    got = {k: os.environ.get(k, "") for k in (TOKEN_ENV, URL_ENV, AGENT_ENV)}
    if all(got.values()):
        return got
    try:
        with open(os.path.join(home or HOME, ".env"), encoding="utf-8") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k in got and not got[k]:
                    got[k] = v
    except OSError:
        pass
    return got


def _state(home: str) -> dict:
    got = _read_json(os.path.join(home, STATE), {})
    return got if isinstance(got, dict) else {}


def _keep(home: str, state: dict) -> None:
    path = os.path.join(home, STATE)
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def _key(salt: str, kind: str, raw: str) -> str:
    return hashlib.sha256(f"{salt}:{kind}:{raw}".encode()).hexdigest()[:20]


def snapshot(home: str = "", now: float = 0.0, salt: str = "") -> list:
    """Everything this agent has parked now, from its own files: [{kind, key, place | name, since, until}]."""
    home, now = home or HOME, now or time.time()
    rule_set = rules(home)
    out = []
    waiting = _read_json(os.path.join(home, "waitlist.json"), {})
    max_age = float(rule_set.get("message_max_age_s") or DEFAULT_RULES["message_max_age_s"])
    for sid, item in (waiting.items() if isinstance(waiting, dict) else []):
        if not isinstance(item, dict):
            continue
        try:
            since = float(item.get("since") or 0)
        except (TypeError, ValueError):
            continue
        if since > 0:
            why = item.get("why") if item.get("why") in WHYS else "off"
            out.append({"kind": "message", "key": _key(salt, "m", str(sid)), "place": str(item.get("platform") or "")[:24],
                        "since": since, "until": since + max_age, **({"why": why} if why != "off" else {})})
    data = _read_json(os.path.join(home, "cron", "jobs.json"), [])
    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    jobs = list(jobs.values()) if isinstance(jobs, dict) else list(jobs if isinstance(jobs, list) else [])
    try:
        with open(os.path.join(home, ".rerun_after_outage"), encoding="utf-8") as f:
            done = set(f.read().splitlines())
    except OSError:
        done = set()
    today = datetime.datetime.fromtimestamp(now).astimezone()
    not_queued = set(rule_set.get("not_queued") or [])
    for job in jobs:
        if not isinstance(job, dict):
            continue
        failure = job.get("last_failure") or {}
        why = failure_reason(failure.get("detail")) if isinstance(failure, dict) else ""
        if job.get("last_status") == "ok" or not why:
            continue
        said = {"why": why} if why != "off" else {}      # not sent for "off": a report of that alone is as before
        try:
            failed = datetime.datetime.fromisoformat(str(failure["at"])).astimezone()
        except (KeyError, TypeError, ValueError):
            continue
        name = str(job.get("name") or "")
        if name in NOTICEBOARD_JOBS:
            # Its last check could not run for want of the model; it tries again by itself (half-hourly).
            out.append({"kind": "noticeboard", "key": _key(salt, "n", str(job.get("id"))), "name": name[:80],
                        "since": failed.timestamp(), "until": None, **said})
            continue
        if name in not_queued or job.get("no_agent") or f"{job.get('id')} {failure['at']}" in done:
            continue
        if why == "timeout" and once_key(job.get("id"), failed.date().isoformat()) in done:
            continue
        days, before = job_window(rule_set, name)
        age = (today.date() - failed.date()).days
        if not (0 <= age <= days and today.hour < before):
            continue
        last = failed.replace(hour=0, minute=0, second=0, microsecond=0) + datetime.timedelta(days=days)
        until = last + (datetime.timedelta(hours=before) if before < 24 else datetime.timedelta(days=1))
        out.append({"kind": "job", "key": _key(salt, "j", f"{job.get('id')} {failure['at']}"), "name": name[:80],
                    "since": failed.timestamp(), "until": until.timestamp(), **said})
    out.sort(key=lambda i: (i["kind"], i["since"], i["key"]))
    return out[:MAX_ITEMS]


def digest(items: list) -> str:
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()[:24]


def _post(url: str, body: dict) -> bool:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return 200 <= r.status < 300


def report(home: str = "", now: float = 0.0, post=_post) -> str:
    """Tell Logos, if there is something to tell. Returns what happened: "off" (not set up here), "same" (nothing
    changed and no heartbeat is due: nothing sent), "sent" or "failed" (the next change or heartbeat carries it)."""
    home, now = home or HOME, now or time.time()
    conf = settings(home)
    if not all(conf.values()):
        return "off"
    state = _state(home)
    salt = str(state.get("salt") or "") or secrets.token_hex(8)
    items = snapshot(home, now, salt)
    d = digest(items)
    told = state.get("digest") == d
    if told and (not items or now - float(state.get("sent_at") or 0) < HEARTBEAT):
        if state.get("salt") != salt:
            _keep(home, {**state, "salt": salt})
        return "same"
    seq = max(int(now * 1000), int(state.get("seq") or 0) + 1)
    try:
        ok = post(conf[URL_ENV], {"agent": conf[AGENT_ENV], "token": conf[TOKEN_ENV], "seq": seq, "items": items})
    except Exception:                                   # by design: Logos not reachable is not this agent's problem
        ok = False
    if ok:
        _keep(home, {"salt": salt, "digest": d, "sent_at": now, "seq": seq})
        return "sent"
    _keep(home, {**state, "salt": salt, "seq": seq})      # the digest is not kept: the next call sends again
    return "failed"


_timer = {"t": None}
_lock = threading.Lock()


def poke(home: str = "", delay: float = DEBOUNCE, report_fn=report) -> None:
    """Something may have changed: one report shortly, however many pokes arrive before it (a burst is one report).
    Returns at once; the report runs on its own thread."""
    def run():
        with _lock:
            _timer["t"] = None
        try:
            report_fn(home)
        except Exception:
            pass
    with _lock:
        if _timer["t"] is not None:
            return
        t = threading.Timer(delay, run)
        t.daemon = True
        _timer["t"] = t
        t.start()
