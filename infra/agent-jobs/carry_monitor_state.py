"""Keep what monitor jobs last saw when `logos-agent up` re-creates them.

`up` removes the managed cron jobs and creates them again. A new job has no monitor state, and
hermes treats its first run as a change, so every agent's noticeboard check woke the model once
after each deploy, for nothing (and on 19 Nov one such run wandered for 50 minutes). So:

    carry_monitor_state.py save      before the jobs are removed: name -> state + last output
    carry_monitor_state.py restore   after they are created: give each new job its old state

A real change since the last run still differs from the carried state, so it is still noticed.
Runs as the hermes user with hermes' own Python (it uses hermes' update_job, never edits
jobs.json by hand). Never fails `up`: on any error the new job just starts fresh.

    carry_monitor_state.py remember  (and in save) each named job's last run, kept by name in
                                     cron/.last_runs.json: a re-created job starts with none, and
                                     the Routines page said "Not run yet" after every deploy (7 Dec).
                                     Only Logos reads it; hermes schedules from its own last_run_at,
                                     which is never touched.

    carry_monitor_state.py origin    after they are created: jobs that speak in the person's own
                                     chat are given that chat as their origin

Why the origin (4 Dec): a job Logos creates is delivered to "matrix" (the home room) and has no
origin, so hermes did not know whose conversation the message joined. It tried to find the room's
session without a user, found sessions of two users there (the person's, and the "system" ones
hermes opens for each scheduled message's thread) and gave up: the message reached the chat, but
the agent had no record of having sent it, and a reply to it found an agent that did not know what
it was about. With the chat as the job's origin (the room, the one person in it, and that it is a
direct chat) hermes writes each delivered message into that chat's own conversation. Only for an
agent with exactly one person (a household room has several: left as it is). A job the agent made
itself in that chat has an origin already, but without "direct chat", which sent its copy to an
old, unused conversation: that is filled in too. So is a job set to "origin" that has none (one
changed to it after it was made, 5 Dec): hermes sends it to the home room, as it does "matrix".
"""
import json
import os
import sys

HOME = os.environ.get("HERMES_HOME", "/opt/data")
CARRY = os.path.join(HOME, "cron", ".monitor_carry.json")
OUTPUT = os.path.join(HOME, "cron", "output")
SNAPSHOT = "monitor_last_output.txt"
LAST_RUNS = os.path.join(HOME, "cron", ".last_runs.json")


def jobs():
    with open(os.path.join(HOME, "cron", "jobs.json"), encoding="utf-8") as f:
        data = json.load(f)
    found = data.get("jobs", data) if isinstance(data, dict) else data
    return list(found.values()) if isinstance(found, dict) else list(found)


def remember():
    """Each named job's last run, by name, the newest kept (cron/.last_runs.json)."""
    try:
        with open(LAST_RUNS, encoding="utf-8") as f:
            kept = json.load(f)
        if not isinstance(kept, dict):
            kept = {}
    except (OSError, ValueError):
        kept = {}
    for job in jobs():
        name, at = job.get("name"), job.get("last_run_at")
        if name and at and str(at) > str((kept.get(name) or {}).get("last_run_at") or ""):
            kept[name] = {"last_run_at": at, "last_status": job.get("last_status")}
    with open(LAST_RUNS + ".tmp", "w", encoding="utf-8") as f:
        json.dump(kept, f)
    os.replace(LAST_RUNS + ".tmp", LAST_RUNS)


def save():
    try:
        remember()
    except Exception as e:          # the last runs are for the page only: the monitor state still goes on
        print(f"last runs not kept: {type(e).__name__}: {e}")
    carry = {}
    for job in jobs():
        state = job.get("monitor_state")
        if not (job.get("name") and isinstance(state, dict) and state.get("last_output_hash")):
            continue
        try:
            with open(os.path.join(OUTPUT, job["id"], SNAPSHOT), encoding="utf-8") as f:
                snapshot = f.read()
        except OSError:
            snapshot = ""
        carry[job["name"]] = {"state": state, "snapshot": snapshot}
    with open(CARRY, "w", encoding="utf-8") as f:
        json.dump(carry, f)
    print(f"carried monitor state: {', '.join(sorted(carry)) or 'none'}")


def restore():
    if not os.path.exists(CARRY):
        return
    with open(CARRY, encoding="utf-8") as f:
        carry = json.load(f)
    sys.path.insert(0, "/opt/hermes")
    from cron.jobs import update_job
    done = []
    for job in jobs():
        old = carry.get(job.get("name") or "")
        if not old or job.get("monitor_state"):
            continue
        folder = os.path.join(OUTPUT, job["id"])
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, SNAPSHOT), "w", encoding="utf-8") as f:
            f.write(old["snapshot"])
        update_job(job["id"], {"monitor_state": old["state"]})
        done.append(job["name"])
    os.remove(CARRY)
    print(f"restored monitor state: {', '.join(sorted(done)) or 'none'}")


def settings():
    """The agent's own settings file (KEY=value lines), under what the process was given."""
    found = {}
    try:
        with open(os.path.join(HOME, ".env"), encoding="utf-8") as f:
            for line in f:
                key, eq, value = line.strip().partition("=")
                if eq and key and not key.startswith("#"):
                    found[key] = value.strip().strip("\"'")
    except OSError:
        pass
    return {**found, **{k: v for k, v in os.environ.items() if k.startswith("MATRIX_")}}


def origin():
    env = settings()
    room = (env.get("MATRIX_HOME_ROOM") or "").strip()
    people = [u.strip() for u in (env.get("MATRIX_ALLOWED_USERS") or "").split(",") if u.strip()]
    if not room or len(people) != 1:
        print("job origins: left as they are (no home room, or not exactly one person)")
        return
    sys.path.insert(0, "/opt/hermes")
    from cron.jobs import update_job
    theirs = {"platform": "matrix", "chat_id": room, "chat_name": room, "chat_type": "dm", "thread_id": None,
              "user_id": people[0], "scope_id": None}
    done = []
    for job in jobs():
        had = job.get("origin")
        if isinstance(had, dict) and had.get("platform") and had.get("chat_id"):
            # Made in a chat: only say that it is a direct chat, when it is this one and does not say
            if (str(had.get("platform")).lower() == "matrix" and str(had.get("chat_id")) == room
                    and not had.get("thread_id") and not had.get("chat_type")):
                update_job(job["id"], {"origin": {**had, "chat_type": "dm"}})
                done.append(job.get("name") or job["id"])
        elif job.get("deliver") in ("matrix", "origin"):     # "origin" with none: hermes sends to the home room too
            update_job(job["id"], {"origin": dict(theirs)})
            done.append(job.get("name") or job["id"])
    print(f"job origins set: {', '.join(sorted(done)) or 'none'}")


if __name__ == "__main__":
    try:
        {"save": save, "restore": restore, "origin": origin, "remember": remember}[sys.argv[1]]()
    except Exception as e:          # never fail `up`; the job then simply starts fresh
        what = {"origin": "job origins not set", "remember": "last runs not kept"}.get(sys.argv[1] if sys.argv[1:] else "", "monitor state not carried")
        print(f"{what}: {type(e).__name__}: {e}")
