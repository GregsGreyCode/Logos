#!/usr/bin/env python3
"""Every quarter of an hour, no agent: a summary of each thread that has been quiet for an hour (8 Dec).

A thread is one topic the person keeps coming back to (a course they are studying, a trip being planned). Once one
has had no message for an hour and something new was said since its last summary, the model is asked once, straight
(not as the agent, no tools), for a short summary of it for the agent itself: what it is about, how the person wants
it done, what was decided and where it stands. It is kept in ``thread-summaries.json`` in the agent's home, by the
thread's conversation key, and the logos-thread-memory plugin gives it to the agent whenever that thread's
conversation started afresh. Threads from before this job are summarised too, the newest first, a few each run.

Prints nothing (nothing is sent anywhere). Standard library only.
"""
import json
import os
import sqlite3
import sys
import time
import urllib.request

HOME = os.environ.get("HERMES_HOME", "/opt/data")
OUT = os.path.join(HOME, "thread-summaries.json")
QUIET_S = 3600              # a thread is summarised once it has been quiet this long
PER_RUN = 3                 # threads summarised in one run (the model is shared)
MIN_MESSAGES = 4            # shorter threads need no summary: the plugin gives their last messages anyway
MAX_CHARS = 60000           # of the conversation sent; past it, the last summary and the newest messages
EACH = 4000                 # characters of one message
WORDS = 250
PROMPT = (
    "Below is a conversation thread between a person and you, their assistant, possibly over several days. "
    "Write a summary of it for yourself, so you can carry on in this thread later with none of it in front of you. "
    f"At most {WORDS} words, plain text, these parts:\n"
    "Topic: what the thread is about (names, course or unit codes, documents, links).\n"
    "Their instructions: how they want you to work in this thread (every standing instruction, exactly).\n"
    "Facts and decisions: what was established, agreed or corrected (keep their corrections of you).\n"
    "Where it stands: the last thing worked on and what comes next.\n"
    "Write it to yourself (\"they\", \"you\"). Nothing else.")


def env():
    try:
        return dict(l.strip().split("=", 1) for l in open(os.path.join(HOME, ".env"))
                    if "=" in l and not l.startswith("#"))
    except OSError:
        return {}


def model_settings():
    """(base_url, model, key_env) from the agent's config.yaml model block (written by Logos, one value a line)."""
    found, block = {}, False
    for line in open(os.path.join(HOME, "config.yaml"), encoding="utf-8"):
        if line.startswith("model:"):
            block = True
            continue
        if block:
            if not line.startswith(" "):
                break
            k, _, v = line.strip().partition(":")
            found[k] = v.strip().strip("'\"")
    return found.get("base_url", ""), found.get("default", ""), found.get("key_env", "")


def text(content):
    if isinstance(content, str):
        try:
            parts = json.loads(content)
        except ValueError:
            return content
        if isinstance(parts, list):
            return " ".join(p.get("text", "") for p in parts if isinstance(p, dict))
        return content
    return str(content or "")


def threads(db):
    """{key: {"thread": id, "last": ts, "count": n}} for every thread conversation."""
    out = {}
    for r in db.execute("SELECT s.session_key AS k, s.thread_id AS t, MAX(m.timestamp) AS last, COUNT(m.id) AS n "
                        "FROM sessions s JOIN messages m ON m.session_id = s.id "
                        "WHERE s.thread_id IS NOT NULL AND s.thread_id != '' AND s.session_key IS NOT NULL "
                        "AND m.role IN ('user', 'assistant') AND m.content IS NOT NULL AND m.content != '' "
                        "GROUP BY s.session_key"):
        out[r["k"]] = {"thread": r["t"], "last": r["last"] or 0, "count": r["n"]}
    return out


def due(found, done, now):
    """The thread keys to summarise now, the most recently active first."""
    keys = [k for k, v in found.items()
            if v["count"] >= MIN_MESSAGES and now - v["last"] >= QUIET_S
            and v["last"] > float((done.get(k) or {}).get("upto") or 0)]
    return sorted(keys, key=lambda k: -found[k]["last"])[:PER_RUN]


def conversation(db, key, before=None):
    rows = db.execute("SELECT m.role, m.content, m.timestamp FROM messages m JOIN sessions s ON m.session_id = s.id "
                      "WHERE s.session_key = ? AND m.role IN ('user', 'assistant') AND m.content IS NOT NULL "
                      "AND m.content != '' ORDER BY m.timestamp", (key,)).fetchall()
    return [(r["role"], " ".join(text(r["content"]).split())[:EACH], r["timestamp"]) for r in rows]


def transcript(msgs, last_summary=""):
    """The conversation as text; when too long, the last summary and as many of the newest messages as fit."""
    lines = [f"{'Person' if role == 'user' else 'You'} ({time.strftime('%a %d %b %H:%M', time.localtime(ts))}): {t}"
             for role, t, ts in msgs]
    body = "\n\n".join(lines)
    if len(body) <= MAX_CHARS:
        return body
    keep, size = [], len(last_summary) + 200
    for line in reversed(lines):
        if size + len(line) > MAX_CHARS:
            break
        keep.append(line)
        size += len(line) + 2
    head = f"(Earlier part, summarised before: {last_summary})\n\n" if last_summary else "(Earlier messages left out.)\n\n"
    return head + "\n\n".join(reversed(keep))


def ask(base_url, model, key, body, timeout=600):
    data = json.dumps({"model": model, "max_tokens": 900, "temperature": 0.2,
                       "reasoning_effort": "none",      # as Logos's other plain asks: no thinking first
                       "messages": [{"role": "system", "content": PROMPT},
                                    {"role": "user", "content": body}]}).encode()
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=data,
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.load(r)
    said = (out.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    if "</think>" in said:
        said = said.split("</think>", 1)[1]
    return said.strip()


def main(now=None):
    now = now or time.time()
    path = os.path.join(HOME, "state.db")
    if not os.path.exists(path):
        return
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        done = json.load(open(OUT, encoding="utf-8"))
    except (OSError, ValueError):
        done = {}
    try:
        found = threads(db)
        todo = due(found, done, now)
        if not todo:
            return
        base_url, model, key_env = model_settings()
        key = env().get(key_env, "") or os.environ.get(key_env, "")
        for k in todo:
            msgs = conversation(db, k)
            if not msgs:
                continue
            try:
                said = ask(base_url, model, key, transcript(msgs, (done.get(k) or {}).get("summary", "")))
            except Exception as exc:          # the model server is off or busy: next run tries again
                print(f"thread summary not made ({type(exc).__name__})", file=sys.stderr)
                return
            if said:
                done[k] = {"thread": found[k]["thread"], "summary": said, "upto": msgs[-1][2], "made": now,
                           "messages": len(msgs)}
                tmp = OUT + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(done, f, ensure_ascii=False, indent=1)
                os.replace(tmp, OUT)
    finally:
        db.close()


if __name__ == "__main__":
    main()
