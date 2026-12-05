"""logos-job-where: a scheduled job says where it speaks, and "origin" means here (5 Dec).

A person asked their agent, from inside a conversation, to send their daily question to that
conversation. The agent changed the job's ``deliver`` from ``matrix`` to ``origin``, the tool said
success, and the question kept arriving in the main chat. Two things were wrong:

- hermes records a job's origin (the chat it was made in) only when the job is **created**. A job
  changed to ``origin`` later, or one made outside a chat, has none, and hermes then quietly sends
  to the home room instead. So here: when a job is updated with ``deliver: origin`` from a chat,
  that conversation becomes its origin (a direct chat's origin also says so, which hermes needs to
  keep a copy of each message in the right conversation).
- The job list shows only the word ``origin``: the agent could not tell which chat that meant, and
  told its person the change had worked. So every job in a ``cronjob_manage`` result gets
  ``delivers_to``: plain words for where its message arrives, worked out the way hermes itself does
  it at send time (``cron.scheduler._resolve_delivery_targets``).

- Even with the right origin, the message still went to the main chat: Logos asks hermes to post
  scheduled messages flat, not in a new thread each (``cron_continuable_surface: in_channel``,
  logos-matrix-flat), and hermes then drops the thread of every origin, also one that names a
  conversation on purpose. So ``_prepare_target_delivery`` is wrapped: a target that names a
  conversation keeps it. The message is posted there and its copy goes to that conversation's own
  record. A job with no conversation (every job Logos makes) is untouched: flat, as before.

Fail-open: on any error the tool's own result goes through unchanged.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3

logger = logging.getLogger("logos.job_where")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
TOOL = "cronjob_manage"
NOWHERE = "nowhere: nothing is sent, the result is only kept in the job's own log"
UNKNOWN = "not known: it has no chat to send to as it is set now; set deliver again from the conversation it should speak in"
MAIN = "the main chat"
HERE = "this conversation"
FIRST_WORDS = 60


# ------------------------------------------------------------------ what hermes knows (replaced in tests)

def session():
    """Where this tool call was made: (platform, chat id, thread id or None, user id); blanks outside a chat."""
    from gateway.session_context import get_session_env
    g = lambda k: (get_session_env(k, "") or "").strip()
    if g("HERMES_CRON_SESSION").lower() in ("1", "true", "yes", "on"):
        return "", "", None, ""                      # a job's own run is not a conversation to speak in
    return (g("HERMES_SESSION_PLATFORM").lower(), g("HERMES_SESSION_CHAT_ID"),
            g("HERMES_SESSION_THREAD_ID") or None, g("HERMES_SESSION_USER_ID"))


def stored_job(job_id):
    from cron.jobs import get_job
    return get_job(job_id)


def save_origin(job_id, origin):
    from cron.jobs import update_job
    update_job(job_id, {"origin": origin})


def targets(job):
    from cron.scheduler import _resolve_delivery_targets
    return _resolve_delivery_targets(job) or []


def settings():
    """The agent's Matrix settings: its own settings file, under what the process was given."""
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


def home_room():
    return (settings().get("MATRIX_HOME_ROOM") or "").strip()


def people():
    return [u.strip() for u in (settings().get("MATRIX_ALLOWED_USERS") or "").split(",") if u.strip()]


def first_words(chat_id, thread_id):
    """How a conversation began (its title in Logos), from the agent's own record of it; '' if not found."""
    try:
        db = sqlite3.connect(f"file:{os.path.join(HOME, 'state.db')}?mode=ro", uri=True, timeout=1)
        try:
            row = db.execute(
                "select m.content from messages m join sessions s on s.id = m.session_id "
                "where s.chat_id = ? and s.thread_id = ? and m.role = 'user' and m.content is not null "
                "order by m.timestamp limit 1", (str(chat_id), str(thread_id))).fetchone()
        finally:
            db.close()
    except Exception:
        return ""
    return shorten(row[0]) if row and isinstance(row[0], str) else ""


def shorten(text: str) -> str:
    if text.startswith("[Cron delivery:"):           # a conversation a scheduled message began: the message itself
        text = text.partition("]")[2]
    text = " ".join(text.split())
    return text[:FIRST_WORDS] + ("…" if len(text) > FIRST_WORDS else "")


# ------------------------------------------------------------------ "origin" means here

def wants_origin(args) -> bool:
    deliver = args.get("deliver")
    parts = deliver if isinstance(deliver, (list, tuple)) else str(deliver or "").split(",")
    return any(str(p).strip().lower() == "origin" for p in parts)


def origin_here():
    """This conversation as a job origin, or None when the call was not made in a Logos chat."""
    platform, chat, thread, user = session()
    if platform != "matrix" or not chat:             # Logos's chats are Matrix; a terminal session is no place to speak
        return None
    origin = {"platform": platform, "chat_id": chat, "chat_name": chat, "thread_id": thread,
              "user_id": user or None, "scope_id": None}
    if platform == "matrix" and chat == home_room() and len(people()) == 1:
        origin["chat_type"] = "dm"                   # as carry_monitor_state.py origin: the copy finds its conversation
        origin["user_id"] = origin["user_id"] or people()[0]
    return origin


def stamp(args) -> None:
    """An update that sets deliver to origin: the job's origin becomes the conversation it was said in."""
    if str(args.get("action") or "").lower() != "update" or not wants_origin(args) or not args.get("job_id"):
        return
    origin = origin_here()
    if origin is None:
        return
    job = stored_job(str(args["job_id"]))
    if not job:
        return
    had = job.get("origin") if isinstance(job.get("origin"), dict) else {}
    same = (str(had.get("platform") or "").lower() == origin["platform"] and str(had.get("chat_id") or "") == origin["chat_id"]
            and (had.get("thread_id") or None) == origin["thread_id"] and had.get("chat_type") == origin.get("chat_type"))
    if not same:
        save_origin(job["id"], origin)
        logger.info("job %s: origin set to the conversation its deliver was changed in", job.get("name") or job["id"])


# ------------------------------------------------------------------ plain words for where it speaks

def describe(target) -> str:
    platform = str(target.get("platform") or "").lower()
    chat, thread = str(target.get("chat_id") or ""), target.get("thread_id") or None
    at_platform, at_chat, at_thread, _ = session()
    here = bool(at_chat) and platform == at_platform and chat == at_chat and thread == at_thread
    if platform != "matrix":
        return f"{platform}: {chat}" + (f" (thread {thread})" if thread else "")
    home = home_room()
    place = "your person's chat" if len(people()) == 1 else "the group chat"
    if chat == home or not home:
        if not thread:
            return f"{MAIN} with your person" + (f" ({HERE})" if here else "") if len(people()) == 1 \
                else "the group chat" + (f" ({HERE})" if here else "")
        if here:
            return f"{HERE} (not the main chat)"
        began = first_words(chat, thread)
        return f"another conversation in {place}, not this one and not the main chat" + (f"; it began: \"{began}\"" if began else "")
    return f"another chat room ({chat})" + (f" ({HERE})" if here else "")


def where(job) -> str:
    deliver = job.get("deliver")
    if deliver in (None, "", "local") or deliver == ["local"]:
        return NOWHERE
    found = targets(job)
    if not found:
        return UNKNOWN
    said = []
    for t in found:
        words = describe(t)
        if words not in said:
            said.append(words)
    return " and ".join(said)


LISTED = ('nothing: this only listed the jobs. To make one speak in the conversation you are in now, call again '
          'with action "update", its job_id and deliver "origin". Never tell your person a job was moved or '
          'changed before an update has answered.')


def annotate(shown) -> bool:
    """Add delivers_to to one job as the tool showed it. True if added."""
    if not isinstance(shown, dict):
        return False
    job_id = shown.get("job_id") or shown.get("id")
    job = stored_job(str(job_id)) if job_id else None
    if not job:
        return False
    shown["delivers_to"] = where(job)
    return True


def transform(tool_name=None, args=None, result=None, **_):
    """transform_tool_result: the cron tool's reply with where each job speaks; None leaves it as it is."""
    try:
        if not str(tool_name or "").endswith(TOOL) or not isinstance(result, str):
            return None
        args = args if isinstance(args, dict) else {}
        data = json.loads(result)
        if not isinstance(data, dict) or data.get("success") is False:
            return None
        try:
            stamp(args)
        except Exception as e:
            logger.warning("job origin not set: %s: %s", type(e).__name__, e)
        added = False
        if isinstance(data.get("job"), dict):
            added = annotate(data["job"]) or added
        for shown in data.get("jobs") if isinstance(data.get("jobs"), list) else []:
            added = annotate(shown) or added
        if added and str(args.get("action") or "").lower() == "list":
            # A model read the list, saw where a job spoke, and told its person it had moved it (5 Dec).
            data = {"changed": LISTED, **data}
        return json.dumps(data, indent=2, ensure_ascii=False) if added else None
    except Exception as e:
        logger.debug("job where: %s: %s", type(e).__name__, e)
        return None


# ------------------------------------------------------------------ a conversation is kept at send time

def keep_conversation(t, target):
    """hermes's prepared delivery, with the conversation its target named put back if it was flattened away."""
    want = (target or {}).get("thread_id")
    if t is not None and want and not getattr(t, "thread_id", None) and getattr(t, "in_channel_surface", False):
        t.thread_id = want
        t.in_channel_surface = False             # no flat copy into the main chat: the copy goes to the conversation
        logger.info("job %s: speaks in its conversation, not the main chat", (getattr(t, "job", None) or {}).get("id", "?"))
    return t


def patch_delivery() -> bool:
    try:
        import cron.scheduler_delivery as delivery
    except Exception:
        return False
    original = getattr(delivery, "_prepare_target_delivery", None)
    if original is None:
        logger.error("job where: hermes has no _prepare_target_delivery; jobs set to a conversation go to the main chat")
        return False
    if getattr(original, "_logos_job_where", False):
        return True

    def _prepare_target_delivery(job, target, *args, **kwargs):
        t = original(job, target, *args, **kwargs)
        try:
            return keep_conversation(t, target)
        except Exception as e:
            logger.warning("job where: conversation not kept: %s: %s", type(e).__name__, e)
            return t

    _prepare_target_delivery._logos_job_where = True
    delivery._prepare_target_delivery = _prepare_target_delivery
    return True


def register(ctx):
    patch_delivery()
    ctx.register_hook("transform_tool_result", transform)
