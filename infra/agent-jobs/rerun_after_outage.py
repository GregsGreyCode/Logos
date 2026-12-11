"""Runs every five minutes with no model (story D2). A scheduled job whose last run failed because
it could not get the model is queued: it runs once more when the model is free again, while that still
makes sense. "Could not get the model" (11 Dec: until then only the first counted, and a job that gave up
waiting behind a model test was not run again until its next scheduled time):

- the AI computer was off (the model guard's 503 ``model_server_off``);
- the model was held for a model test, or its line was too long (the guard's 503 ``model_busy``);
- the job gave up waiting on the model (a timeout): run again once a day at most, so a job that times out
  every time is not run for ever.

The rules, the same for each:

- any job (a routine like daily-question, weekly-digest, ...): the same day (30 Nov: a job
  the outage stopped should wait for the AI computer, and the chat says it is queued);
- consolidate (the nightly brain tidy): before 09:00.

Not the morning briefing (its plain version has already gone out), nor the noticeboard checks
(they retry by themselves every half hour until the message is read, story D1). The chat notice
for a failed job (logos-waitlist, NOT_QUEUED) follows the same rules. Prints nothing, so nothing is
ever sent. Standard library only."""
import datetime
import json
import os
import subprocess
import urllib.request

HOME = "/opt/data"
DONE = os.path.join(HOME, ".rerun_after_outage")
# Why a failure happened, by the marks in its text; the same tuples as plugins/logos_parked.py and
# gateway/outage_rules.py (a test holds them together). Each named for what it is:
OFF = ("model_server_off", "the AI computer is off", "LM Studio isn't running")   # the last: older outputs
TESTING = ("model_busy_testing", "can't answer right now: the model is being tested")
BUSY = ("model_busy_line", "model_busy", "can't answer right now: the model is busy")
TIMEOUT = ("timed out", "timeout", "idle for ")       # lower case
NOT_TIMEOUT = ("script timed out", "context size", "context length", "repetition", "runaway",
               "went round in circles", "ran out of steps")     # its own script, or what would only fail again
UNTIL = {"consolidate": 9}                            # rerun only before this hour, the same day (others: 24)
NOT_QUEUED = ("morning-briefing", "morning-briefing-weekend", "noticeboard-check", "noticeboard-urgent")
DAYS = {}                                             # days after the day it failed a job may still be rerun (others: 0)


def _rules():
    """9 Dec: the rules are Logos's (gateway/outage_rules.py), written into this home as outage_rules.json. Without the
    file (an agent made before that, or this file read on the Logos machine) the constants above stay."""
    global UNTIL, NOT_QUEUED, DAYS
    try:
        r = json.load(open(os.path.join(HOME, "outage_rules.json")))
        jobs = {k: v for k, v in r["jobs"].items() if k != "default"}
        until = {k: int(v.get("before_hour", 24)) for k, v in jobs.items() if int(v.get("before_hour", 24)) < 24}
        days = {k: int(v.get("days", 0)) for k, v in jobs.items() if int(v.get("days", 0)) > 0}
        UNTIL, NOT_QUEUED, DAYS = until, tuple(r["not_queued"]), days
    except Exception:
        pass


_rules()


def env():
    try:
        return dict(l.strip().split("=", 1) for l in open(os.path.join(HOME, ".env"))
                    if "=" in l and not l.startswith("#"))
    except OSError:
        return {}


def failure_reason(detail):
    """Why a failure's text says it happened: "off", "testing", "busy", "timeout", or "" for anything else."""
    text = str(detail or "")
    for why, marks in (("off", OFF), ("testing", TESTING), ("busy", BUSY)):
        if any(m in text for m in marks):
            return why
    low = text.lower()
    if any(m in low for m in NOT_TIMEOUT):
        return ""
    return "timeout" if any(m in low for m in TIMEOUT) else ""


def once_key(job_id, failed_at):
    """The stamp that says a job that timed out was already run again that day."""
    return f"{job_id} timeout {str(failed_at)[:10]}"


def model_back(url):
    """Is the model free for parked work: its server answering, not held for a model test, its line not long."""
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            health = json.load(r)
        return not health.get("model_server_off", True) and not health.get("busy")
    except Exception:
        return False


def due(jobs, now, done):
    """Ids of jobs to run again: failed today for want of the model, still in time, not yet rerun."""
    out = []
    for job in jobs:
        until = UNTIL.get(job.get("name"), 24)
        failure = job.get("last_failure") or {}
        why = failure_reason(failure.get("detail"))
        if job.get("name") in NOT_QUEUED or job.get("no_agent") or job.get("last_status") == "ok" or not why:
            continue
        try:
            failed = datetime.datetime.fromisoformat(failure["at"]).astimezone()
        except (KeyError, TypeError, ValueError):
            continue
        key = f"{job.get('id')} {failure['at']}"
        if why == "timeout" and once_key(job.get("id"), failed.date().isoformat()) in done:
            continue                                   # it timed out again after its one rerun that day
        if 0 <= (now.date() - failed.date()).days <= DAYS.get(job.get("name"), 0) and now.hour < until and key not in done:
            out.append((job["id"], key))
    return out


def tell_logos():
    """9 Dec: what this agent has parked, told to Logos when it changed (plugins/logos_parked.py; at most 3 seconds,
    and nothing is sent when nothing changed). Never stops this script."""
    try:
        import sys
        sys.path.insert(0, os.path.join(HOME, "plugins"))
        import logos_parked
        logos_parked.report(HOME)
    except Exception:
        pass


def main():
    try:
        rerun()
    finally:
        tell_logos()


def rerun():
    try:
        data = json.load(open(os.path.join(HOME, "cron", "jobs.json")))
        jobs = data.get("jobs", data) if isinstance(data, dict) else data
        jobs = list(jobs.values()) if isinstance(jobs, dict) else list(jobs)
    except Exception:
        return
    done = set(open(DONE).read().splitlines()) if os.path.exists(DONE) else set()
    todo = due(jobs, datetime.datetime.now().astimezone(), done)
    if not todo or not model_back(env().get("LOGOS_MODEL_HEALTH_URL", "")):
        return
    by_id = {j.get("id"): j for j in jobs if isinstance(j, dict)}
    for job_id, key in todo:
        subprocess.run(["hermes", "cron", "run", job_id], env={**os.environ, "HERMES_HOME": HOME},
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        failure = (by_id.get(job_id) or {}).get("last_failure") or {}
        with open(DONE, "a") as f:
            f.write(key + "\n")
            if failure_reason(failure.get("detail")) == "timeout":     # once a day for a job that timed out
                try:
                    day = datetime.datetime.fromisoformat(failure["at"]).astimezone().date().isoformat()
                    f.write(once_key(job_id, day) + "\n")
                except (KeyError, TypeError, ValueError):
                    pass


if __name__ == "__main__":
    main()
