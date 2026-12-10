"""Where each scheduled job speaks, read and set for the Routines page, without the model (10 Dec).

A person could move a job into a conversation of its own only by asking their agent (the logos-job-where plugin's
``job_conversation``). The Routines page now has "Posts in" on each job; the dashboard runs this inside the agent,
with hermes' own Python (it uses hermes' update_job, never edits jobs.json by hand), the script on standard input and
what to do as one argument (JSON, base64):

    {"do": "read"}                                            every job's place, and the chat's conversations
    {"do": "set", "id": ..., "where": "main"}                 the main chat
    {"do": "set", "id": ..., "where": "conversation", "thread": ...}   a conversation that exists
    {"do": "set", "id": ..., "where": "new", "title": ...}    a new conversation, made first

It prints one line of JSON. Only for an agent with exactly one person (their own chat is its home room), as the
plugin's tool. A conversation must be one of that chat: one the agent has a record of (state.db), one made for a job
(its title is kept in cron/.conversation_titles.json), or one a job already speaks in. A job that says nothing
(``deliver: local``) is not given a place, and there is no way to silence one here.

A new conversation is a message the agent posts (the title), which only the running agent can send: the chat is
end-to-end encrypted and its keys are in that process. So this leaves a request in cron/.conversation_asks/ and waits;
the logos-job-where plugin, inside the agent, posts the title and the first line and answers with the message's id.

What was chosen is written to cron/.job_places.json at once (carry_monitor_state.py reads it: `logos-agent up` makes
Logos's jobs again and puts each back in its conversation).
"""
import base64
import json
import os
import sqlite3
import sys
import time
import uuid

HOME = os.environ.get("HERMES_HOME", "/opt/data")
PLACES = os.path.join(HOME, "cron", ".job_places.json")
TITLES = os.path.join(HOME, "cron", ".conversation_titles.json")
ASKS = os.path.join(HOME, "cron", ".conversation_asks")
TITLE_MAX = 60               # as the plugin's
FIRST_WORDS = 60
LISTED = 40                  # conversations offered, the newest first
WAIT_S = 20.0                # for the agent to post a new conversation's title
UNTITLED = "Conversation"


def settings():
    """The agent's own settings file (KEY=value lines), under what the process was given."""
    found = {}
    try:
        with open(os.path.join(HOME, ".env"), encoding="utf-8") as f:
            for line in f:
                key, eq, value = line.strip().partition("=")
                if eq and key.startswith("MATRIX_"):
                    found[key] = value.strip().strip("\"'")
    except OSError:
        pass
    return {**found, **{k: v for k, v in os.environ.items() if k.startswith("MATRIX_")}}


def chat():
    """(the home room, its one person) or ("", "") when the agent has no chat with exactly one person."""
    env = settings()
    room = (env.get("MATRIX_HOME_ROOM") or "").strip()
    people = [u.strip() for u in (env.get("MATRIX_ALLOWED_USERS") or "").split(",") if u.strip()]
    return (room, people[0]) if room and len(people) == 1 else ("", "")


def jobs():
    with open(os.path.join(HOME, "cron", "jobs.json"), encoding="utf-8") as f:
        data = json.load(f)
    found = data.get("jobs", data) if isinstance(data, dict) else data
    return list(found.values()) if isinstance(found, dict) else list(found)


def update_job(job_id, updates):
    sys.path.insert(0, "/opt/hermes")
    from cron.jobs import update_job as hermes_update
    return hermes_update(job_id, updates)


def kept(path) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            found = json.load(f)
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def keep(path, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(path + ".tmp", path)


def shorten(text: str) -> str:
    if text.startswith("[Cron delivery:"):           # a conversation a scheduled message began: the message itself
        text = text.partition("]")[2]
    text = " ".join(text.split())
    return text[:FIRST_WORDS] + ("…" if len(text) > FIRST_WORDS else "")


def recorded(room: str) -> list:
    """The chat's conversations the agent has a record of, the newest first: [(thread id, how it began)]."""
    try:
        db = sqlite3.connect(f"file:{os.path.join(HOME, 'state.db')}?mode=ro", uri=True, timeout=1)
        try:
            rows = db.execute(
                "select s.thread_id, max(s.started_at) from sessions s where s.chat_id = ? and s.thread_id is not null "
                "and s.thread_id != '' group by s.thread_id order by 2 desc limit ?", (room, LISTED)).fetchall()
            out = []
            for thread, _at in rows:
                row = db.execute(
                    "select m.content from messages m join sessions s on s.id = m.session_id "
                    "where s.chat_id = ? and s.thread_id = ? and m.role = 'user' and m.content is not null "
                    "order by m.timestamp limit 1", (room, thread)).fetchone()
                out.append((str(thread), shorten(row[0]) if row and isinstance(row[0], str) else ""))
            return out
        finally:
            db.close()
    except Exception:
        return []


def job_thread(job, room: str):
    """The conversation of this chat a job speaks in, or None."""
    o = job.get("origin")
    if (job.get("deliver") == "origin" and isinstance(o, dict) and str(o.get("platform") or "").lower() == "matrix"
            and str(o.get("chat_id") or "") == room and o.get("thread_id")):
        return str(o["thread_id"])
    return None


def conversations(room: str, all_jobs) -> list:
    """Every conversation of the chat a job may be put in: [{thread, title}]. Titled ones first (made for a job), then
    those the agent has a record of, then one a job speaks in that neither knows."""
    titles = {t: v for t, v in kept(TITLES).items() if isinstance(v, dict) and v.get("chat_id") == room}
    out, seen = [], set()

    def add(thread, title):
        if thread and thread not in seen:
            seen.add(thread)
            out.append({"thread": thread, "title": title or UNTITLED})

    began = dict(recorded(room))
    for thread, v in sorted(titles.items(), key=lambda kv: -float(kv[1].get("at") or 0)):
        add(thread, str(v.get("title") or "") or began.get(thread))
    for thread, words in began.items():
        add(thread, words)
    for job in all_jobs:
        add(job_thread(job, room), "")
    return out


def place_of(job, room: str) -> dict:
    """{place: main | conversation | silent | elsewhere, thread}."""
    deliver = job.get("deliver")
    if deliver in (None, "", "local") or deliver == ["local"]:
        return {"place": "silent", "thread": None}
    o = job.get("origin") if isinstance(job.get("origin"), dict) else None
    if deliver == "matrix" or (deliver == "origin" and o is None):
        return {"place": "main", "thread": None}         # hermes sends "origin" with none to the home room too
    if deliver == "origin" and str(o.get("platform") or "").lower() == "matrix" and str(o.get("chat_id") or "") == room:
        thread = o.get("thread_id") or None
        return {"place": "conversation" if thread else "main", "thread": str(thread) if thread else None}
    return {"place": "elsewhere", "thread": None}


def read() -> dict:
    room, _person = chat()
    all_jobs = jobs()
    found = conversations(room, all_jobs) if room else []
    title = {c["thread"]: c["title"] for c in found}
    out = []
    for job in all_jobs:
        p = place_of(job, room) if room else {"place": "silent" if job.get("deliver") in (None, "", "local") else "main", "thread": None}
        out.append({"id": job.get("id"), "name": job.get("name") or "", **p, "title": title.get(p["thread"], "") if p["thread"] else ""})
    return {"ok": True, "can": bool(room), "jobs": out, "conversations": found}


def remember(name: str, room: str, thread) -> None:
    """The job's conversation by name, where carry_monitor_state.py keeps them; the main chat: forgotten."""
    if not name:
        return
    places = kept(PLACES)
    if thread:
        places[name] = {"chat_id": room, "thread_id": thread}
    elif name not in places:
        return
    else:
        places.pop(name)
    keep(PLACES, places)


def ask_conversation(room: str, title: str, job_name: str, wait: float = WAIT_S) -> str:
    """Have the running agent post a new conversation's title; its id, or '' when it did not answer in time."""
    os.makedirs(ASKS, exist_ok=True)
    rid = uuid.uuid4().hex
    asked, answer = os.path.join(ASKS, f"{rid}.ask"), os.path.join(ASKS, f"{rid}.answer")
    with open(asked + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"room": room, "title": title, "job": job_name, "at": time.time()}, f)
    os.replace(asked + ".tmp", asked)
    until = time.time() + wait
    try:
        while time.time() < until:
            got = kept(answer)
            if got:
                thread = str(got.get("thread") or "")
                return thread if thread.startswith("$") else ""
            time.sleep(0.2)
        return ""
    finally:
        for path in (asked, asked + ".taken", answer):
            try:
                os.remove(path)
            except OSError:
                pass


def set_place(args) -> dict:
    room, person = chat()
    if not room:
        return {"ok": False, "error": "no_chat"}
    all_jobs = jobs()
    job = next((j for j in all_jobs if j.get("id") == args.get("id")), None)
    if job is None:
        return {"ok": False, "error": "not_found"}
    now = place_of(job, room)["place"]
    if now in ("silent", "elsewhere"):
        return {"ok": False, "error": now}
    where = args.get("where")
    name = job.get("name") or ""
    theirs = {"platform": "matrix", "chat_id": room, "chat_name": room, "chat_type": "dm", "thread_id": None,
              "user_id": person, "scope_id": None}
    title = ""
    if where == "main":
        thread = None
    elif where == "conversation":
        thread = str(args.get("thread") or "")
        known = {c["thread"]: c["title"] for c in conversations(room, all_jobs)}
        if thread not in known:
            return {"ok": False, "error": "unknown_conversation"}
        title = known[thread]
    elif where == "new":
        title = " ".join(str(args.get("title") or "").split())[:TITLE_MAX]
        if not title:
            return {"ok": False, "error": "no_title"}
        thread = ask_conversation(room, title, name or str(job.get("id")))
        if not thread:
            return {"ok": False, "error": "not_made"}
        titles = kept(TITLES)
        titles[thread] = {"chat_id": room, "title": title, "at": time.time()}
        keep(TITLES, titles)
    else:
        return {"ok": False, "error": "invalid"}
    if update_job(job["id"], {"deliver": "origin", "origin": {**theirs, "thread_id": thread}}) is None:
        return {"ok": False, "error": "not_found"}
    try:
        remember(name, room, thread)
    except Exception as e:               # `up` keeps it from the job itself as well (carry_monitor_state.py save)
        print(f"place not kept by name: {type(e).__name__}: {e}")
    return {"ok": True, "name": name, "place": "conversation" if thread else "main", "thread": thread, "title": title}


def main(argv) -> dict:
    try:
        args = json.loads(base64.b64decode(argv[1]).decode("utf-8"))
        if not isinstance(args, dict):
            raise ValueError("not a request")
        return read() if args.get("do") == "read" else set_place(args) if args.get("do") == "set" else {"ok": False, "error": "invalid"}
    except Exception as e:
        return {"ok": False, "error": "failed", "why": f"{type(e).__name__}: {e}"}


if __name__ == "__main__":
    print(json.dumps(main(sys.argv)))
