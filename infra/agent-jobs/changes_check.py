"""Runs with no model at 16:20, after the daily-changes jobs (story DC2). For each of today's
changes posts that did not run, failed or was not delivered (the AI computer was off, say), it
sends the plain list of what changed, made from the same facts. A job that found nothing, or ran
and was delivered, adds nothing; when all of them did, this prints nothing (which sends
nothing). The weekly post counts only on Sundays.

Then it keeps the day for good (the changelog, ``changelog_book.py``): the daily post that went out
(the model's, or the plain list sent here instead, never both) goes into the household brain's
``changelog/YYYY-MM.md`` and, through the web reader (``POST /changelog``, with the changes token;
the Docmost login stays in the reader), onto the "Changelog" page in Docmost. A day of the last
week that is missing (the machine was off at 16:20) is filled in the same way. Weekly roll-ups
are never kept: they repeat the days. Standard library only."""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import changes_facts as cf  # noqa: E402
import changelog_book as book  # noqa: E402

HOME = "/opt/data"
BRAIN = os.path.join(HOME, "brain")
OUTPUT = os.path.join(HOME, "cron", "output")
SENT = os.path.join(HOME, "cron", "changelog-sent.json")      # the days the reader has put in Docmost
CATCH_UP = 6                                                   # days before today filled in when missing

DAILY = {"changes-daily": 1}
WEEKLY = {"changes-week": 7}


def done_today(jobs, name, today, marks=None):
    if (marks or {}).get(name) == today.isoformat():
        return False                     # it skipped because the reader was down, not because nothing changed
    for job in jobs:
        if job.get("name") != name or job.get("last_status") != "ok" or job.get("last_delivery_error"):
            continue
        try:
            ran = datetime.datetime.fromisoformat(job["last_run_at"]).astimezone().date()
        except (KeyError, TypeError, ValueError):
            continue
        if ran == today:
            return True
    return False


def due(today, jobs=()):
    """Today's posts. The weekly one only on Sundays, and only when it is installed
    (``changes: {weekly: false}`` leaves it out)."""
    weekly = today.weekday() == 6 and any(j.get("name") in WEEKLY for j in jobs)
    return {**DAILY, **(WEEKLY if weekly else {})}


def report(jobs, today, e, fetch=cf.fetch, marks=None):
    posts = []
    for name, days in due(today, jobs).items():
        if done_today(jobs, name, today, marks):
            continue
        parts = cf.gather(e, days, fetch)
        if parts:
            posts.append(cf.plain(parts, days))
    return "\n\n".join(posts)


# ── the changelog kept for good ──────────────────────────────────────────

def model_post(day, output=OUTPUT):
    """What the model wrote in the daily-changes run of ``day``, or "" (no run, silent, or failed).
    Read from hermes' run files (``cron/output/<job id>/<time>.md``), found by the job's name in the
    file, so a run from before ``up`` re-created the job still counts."""
    import glob
    for path in sorted(glob.glob(os.path.join(output, "*", day.isoformat() + "_*.md")), key=os.path.basename, reverse=True):
        try:
            doc = open(path, encoding="utf-8").read()
        except OSError:
            continue
        if not doc.startswith("# Cron Job: changes-daily\n"):
            continue
        text = book.clean_post(book.response_of(doc))
        if text:
            return text
    return ""


def days_to_keep(jobs, today, e, fetch=cf.fetch, marks=None, output=OUTPUT, have=()):
    """{date: text} to keep: today's post as it went out, and any day of the last week not kept yet
    (``have``), from its model run when there was one, else the plain list of that day."""
    out = {}
    if done_today(jobs, "changes-daily", today, marks):
        text = model_post(today, output)
    else:
        parts = cf.gather(e, 1, fetch)
        text = book.clean_post(cf.plain(parts, 1)) if parts else ""
    if text:
        out[today] = text
    missing = [today - datetime.timedelta(days=i) for i in range(1, CATCH_UP + 1)]
    missing = [d for d in missing if d not in have]
    if not missing:
        return out
    split = book.split_days(cf.gather(e, CATCH_UP + 1, fetch))
    for day in missing:
        text = model_post(day, output) or book.day_text(split.get(day, []))
        if text:
            out[day] = text
    return out


def sent(path=SENT):
    try:
        return json.load(open(path))
    except Exception:
        return {}


def send(e, days, path=SENT, post=None):
    """Hand the days the reader has not put in Docmost yet to ``POST /changelog``. Never fails."""
    import hashlib
    done = sent(path)
    todo = {d: t for d, t in days.items() if done.get(d.isoformat()) != hashlib.sha256(t.encode()).hexdigest()[:16]}
    if not todo or not e.get("LOGOS_CHANGES_URL"):
        return []
    body = {"days": [{"date": d.isoformat(), "text": t} for d, t in sorted(todo.items())]}
    try:
        (post or _post)(e, body)
    except Exception as err:                  # tried again tomorrow while the day is in the last week
        print(f"changelog: Docmost did not take {len(todo)} day(s) ({type(err).__name__}: {err}); "
              "will try again at the next run", file=sys.stderr)
        return []
    for d, t in todo.items():
        done[d.isoformat()] = hashlib.sha256(t.encode()).hexdigest()[:16]
    keep = sorted(done)[-60:]
    try:
        with open(path, "w") as f:
            json.dump({k: done[k] for k in keep}, f)
    except OSError:
        pass
    return sorted(todo)


def _post(e, body):
    import urllib.request
    url = e["LOGOS_CHANGES_URL"].rsplit("/changes", 1)[0] + "/changelog"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": "Bearer " + e["LOGOS_CHANGES_TOKEN"], "Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=120).read()


def keep(jobs, today, e, marks=None, brain=BRAIN, output=OUTPUT, sent_path=SENT, fetch=cf.fetch, post=None):
    """The brain first (always works in the sandbox), then Docmost through the reader."""
    try:
        existing = _read_brain(brain, today)
        days = days_to_keep(jobs, today, e, fetch, marks, output, set(existing))
        book.write_brain(brain, days)
        # Docmost: these days, and the kept days of the last week the reader has not confirmed yet.
        recent = {d: t for d, t in {**existing, **days}.items() if 0 <= (today - d).days <= CATCH_UP}
        send(e, recent, sent_path, post)
    except Exception as err:                  # never stops the plain list going out
        print(f"changelog: {type(err).__name__}: {err}", file=sys.stderr)


def _read_brain(brain, today):
    """{date: text} kept in the brain's changelog this month and last."""
    out = {}
    for day in (today, today.replace(day=1) - datetime.timedelta(days=1)):
        try:
            out.update(book.parse(open(os.path.join(brain, book.brain_path(day)), encoding="utf-8").read()))
        except OSError:
            pass
    return out


def main():
    today = datetime.date.today()
    try:
        data = json.load(open("/opt/data/cron/jobs.json"))
        jobs = data.get("jobs", data) if isinstance(data, dict) else data
        jobs = list(jobs.values()) if isinstance(jobs, dict) else list(jobs)
    except Exception:
        jobs = []
    e, marks = cf.env(), cf.unfetched()
    out = report(jobs, today, e, marks=marks)
    if out:
        print(out)
        sys.stdout.flush()
    keep(jobs, today, e, marks)


if __name__ == "__main__":
    main()
