"""logos-thread-memory: a thread keeps its history across days (8 Dec).

A person kept a study topic in one thread for a week. Each night at 03:00 the agent's conversation starts afresh
(``session_reset``, the hermes-session-reset-policy plugin), threads included, so a week later the agent had none of
it: it asked again for things it had been told, and treated "my new version for Q1" as a new piece of work.

Two parts:

* ``pre_gateway_dispatch``: the daily fresh start, except in a thread. This plugin calls the reset plugin's own hook
  for every message that is not in a thread (the agent definition's ``session_reset`` still decides when), so the
  main chat still starts afresh each day, where new rules and the refreshed brain index take effect.
* ``pre_llm_call``: in a thread whose conversation started afresh while earlier ones exist (before this, or after a
  ``/new``), the agent is given, for this turn, the thread's summary (thread_summaries.py writes them once a thread
  has been quiet for an hour, into ``thread-summaries.json``) and its last few messages. Not saved into the
  conversation: given again each turn, so it is never lost to compression.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import sqlite3
import sys

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from logos_note import from_logos  # noqa: E402

logger = logging.getLogger("logos.thread_memory")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
SUMMARIES = "thread-summaries.json"
RESET_PLUGIN = "hermes-session-reset-policy"
LAST = 6                 # earlier messages given word for word
EACH = 700               # characters of each
_reset = None


def _load_reset():
    """The reset plugin's hook (third party, pinned in the image), or None when it is not there."""
    for base in (os.path.join(HOME, "plugins"), "/opt/logos/plugins"):
        path = os.path.join(base, RESET_PLUGIN, "__init__.py")
        if os.path.exists(path):
            try:
                spec = importlib.util.spec_from_file_location("logos_wrapped_session_reset", path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod._maybe_reset
            except Exception:
                logger.warning("thread memory: the reset plugin could not be loaded", exc_info=True)
                return None
    return None


def in_thread(event) -> bool:
    return bool(getattr(getattr(event, "source", None), "thread_id", None))


async def reset_unless_thread(event, gateway, session_store, session_key=None, **extra):
    """``pre_gateway_dispatch``: the daily fresh start, never in a thread."""
    if _reset is None or in_thread(event):
        return None
    return await _reset(event, gateway, session_store, session_key=session_key, **extra)


def _db(home: str):
    path = os.path.join(home, "state.db")
    if not os.path.exists(path):
        return None
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    return db


def _text(content) -> str:
    if isinstance(content, str):
        return content
    try:
        parts = json.loads(content) if isinstance(content, str) else content
        return " ".join(p.get("text", "") for p in parts if isinstance(p, dict))
    except Exception:
        return str(content or "")


def earlier(session_id: str, home: str = HOME):
    """(thread key, the earlier messages of this thread [(role, text, ts)], oldest first), or (None, []) when this
    conversation is not in a thread or is the thread's first."""
    db = _db(home)
    if db is None or not session_id:
        return None, []
    try:
        me = db.execute("SELECT session_key, thread_id, started_at FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not me or not me["thread_id"] or not me["session_key"]:
            return None, []
        ids = [r["id"] for r in db.execute("SELECT id FROM sessions WHERE session_key = ? AND id != ? AND started_at < ?",
                                           (me["session_key"], session_id, me["started_at"] or 0))]
        if not ids:
            return me["session_key"], []
        marks = ",".join("?" * len(ids))
        rows = db.execute(f"SELECT role, content, timestamp FROM messages WHERE session_id IN ({marks}) AND "
                          f"role IN ('user', 'assistant') AND content IS NOT NULL AND content != '' "
                          f"ORDER BY timestamp", ids).fetchall()
        return me["session_key"], [(r["role"], _text(r["content"]), r["timestamp"]) for r in rows]
    except sqlite3.Error:
        logger.debug("thread memory: state.db could not be read", exc_info=True)
        return None, []
    finally:
        db.close()


def summary_for(key: str, home: str = HOME) -> dict:
    try:
        with open(os.path.join(home, SUMMARIES), encoding="utf-8") as f:
            return json.load(f).get(key) or {}
    except (OSError, ValueError, AttributeError):
        return {}


def context(key: str, msgs, summary: dict) -> str:
    """What the agent is told: the summary of the thread so far, then its last messages word for word."""
    lines = ["This message is in a thread you have talked in before; your conversation here started afresh, so "
             "here is what came before. Carry on from it: their instructions there still stand. Do not mention "
             "this note."]
    if summary.get("summary"):
        lines += ["", "Summary of this thread so far:", summary["summary"].strip()]
    if msgs:
        lines += ["", "Its last messages before this conversation:"]
        for role, text, _ in msgs[-LAST:]:
            t = " ".join(text.split())
            lines.append(f"- {'They' if role == 'user' else 'You'}: {t[:EACH]}{'…' if len(t) > EACH else ''}")
    return "\n".join(lines)


def remind(session_id=None, home: str = HOME, **_):
    """``pre_llm_call``: in a thread that started afresh, what came before."""
    try:
        key, msgs = earlier(session_id, home)
        if not key or not msgs:
            return None
        return {"context": from_logos(context(key, msgs, summary_for(key, home)))}
    except Exception:
        logger.warning("thread memory: no reminder this turn", exc_info=True)
        return None


def register(ctx):
    global _reset
    _reset = _load_reset()
    ctx.register_hook("pre_gateway_dispatch", reset_unless_thread)
    ctx.register_hook("pre_llm_call", remind)
    logger.info("thread memory armed (daily reset %s)", "outside threads" if _reset else "not found")
