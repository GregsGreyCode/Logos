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

**A conversation of its own, and Logos's jobs keep speaking (9 Dec).** A person asked, in the main chat, for
"these kind of notifications in a different chat thread". There was no other conversation to point the job at, so
the agent set the calendar-from-email job's ``deliver`` to ``local``: its questions ("Add it?") went to a file its
person never sees, and it said so as if that were the answer. Two things:

- ``job_conversation`` (a tool): makes a new conversation in the person's chat, with the title given, and makes
  the job speak there. The conversation is a message the agent posts (the title) and a first line under it, so it
  shows in Logos's Chats at once.
- ``pre_tool_call``: one of Logos's own jobs that speaks to the person (LOGOS_JOBS, or LOGOS_JOB_MARK in its
  prompt) cannot have its ``deliver`` changed to anything but ``origin`` or ``matrix``. The refusal says what to do.

Where a job was put is kept by name over a restart by carry_monitor_state.py (Logos makes its own jobs again).

**Asked for from the Routines page (10 Dec).** "Posts in" on a job there can make a new conversation too, with no
model in between. Only this process can post in the chat (it is end-to-end encrypted, the keys are here), so the
page's script (infra/agent-jobs/job_place.py, run inside the agent by the dashboard) leaves a request in
cron/.conversation_asks/ and a thread here answers it: the title and the first line are posted as for
``job_conversation``, and the answer is the new conversation's id. The script then moves the job. Only for the
agent's own chat with its one person; nothing but a title is taken from the request. Each conversation's title is
kept in cron/.conversation_titles.json, so the page can name it.

Fail-open: on any error the tool's own result goes through unchanged.
"""
from __future__ import annotations

import json
import logging
import asyncio
import os
import sqlite3
import threading
import time

logger = logging.getLogger("logos.job_where")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
TOOL = "cronjob_manage"
NOWHERE = "nowhere: nothing is sent, the result is only kept in the job's own log"
UNKNOWN = "not known: it has no chat to send to as it is set now; set deliver again from the conversation it should speak in"
MAIN = "the main chat"
HERE = "this conversation"
FIRST_WORDS = 60
#: The jobs Logos makes (gateway/agent_runtime.py MANAGED_JOBS; a test checks they agree) and the mark in their prompts.
LOGOS_JOBS = ("brain-commit", "brain-index", "vault-digest", "consolidate", "noticeboard-check", "noticeboard-urgent",
              "mail-calendar", "plan-kinds", "weekly-digest", "morning-briefing", "morning-briefing-weekend",
              "morning-briefing-check", "morning-briefing-weekend-check", "rerun-after-outage", "model-watch",
              "changes-daily", "changes-week", "changes-check", "lists-mirror", "thread-summaries",
              "changes-homelab", "changes-logos", "changes-homelab-week", "changes-logos-week")
LOGOS_JOB_MARK = "[Logos job:"
SPEAKS = ("origin", "matrix")
CONV_TOOL = "job_conversation"
TITLE_MAX = 60
ASKS = os.path.join(HOME, "cron", ".conversation_asks")
TITLES = os.path.join(HOME, "cron", ".conversation_titles.json")
ASK_OLD_S = 60          # a request nobody is waiting for any more
ASK_EVERY_S = 1.0
KEEPS_SPEAKING = ("Not changed. This is one of Logos's own jobs, and what it says is for your person: it cannot be "
                  "sent to a file or anywhere they do not see. To keep its messages out of the main chat, call "
                  "job_conversation with its job_id and a short title: that makes a conversation of its own in your "
                  "person's chat and the job speaks there. Tell your person plainly what you did, or that nothing changed.")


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


# ------------------------------------------------------------------ Logos's own jobs keep speaking

def is_logos_job(job) -> bool:
    return bool(job) and (job.get("name") in LOGOS_JOBS or LOGOS_JOB_MARK in str(job.get("prompt") or "")[:200])


def guard(tool_name=None, args=None, **_):
    """pre_tool_call: a Logos job that speaks to the person is not sent to a file or elsewhere."""
    try:
        args = args if isinstance(args, dict) else {}
        if not str(tool_name or "").endswith(TOOL) or str(args.get("action") or "").lower() != "update":
            return None
        if "deliver" not in args or not args.get("job_id"):
            return None
        job = stored_job(str(args["job_id"]))
        if not is_logos_job(job) or job.get("deliver") not in SPEAKS:
            return None
        deliver = args.get("deliver")
        parts = [str(p).strip().lower() for p in (deliver if isinstance(deliver, (list, tuple)) else str(deliver or "").split(","))]
        if parts and all(p in SPEAKS for p in parts):
            return None
        logger.info("job %s: its deliver was not changed to %s", job.get("name") or job.get("id"), deliver)
        return {"action": "block", "message": KEEPS_SPEAKING}
    except Exception as e:
        logger.debug("job where: guard: %s: %s", type(e).__name__, e)
        return None


# ------------------------------------------------------------------ a conversation of its own

CONV_SCHEMA = {
    "name": CONV_TOOL,
    "description": (
        "Make a new conversation in your person's chat (it shows in their Chats list under the title) and make one "
        "scheduled job speak there from now on, not in the main chat. Use it when your person asks for a job's "
        "messages (email notifications, a daily question, reminders) to be kept in a conversation or thread of "
        "their own. To move a job into a conversation that already exists, your person asks from inside it and you "
        "call cronjob_manage update with deliver \"origin\" there. Find the job_id with cronjob_manage list first."),
    "parameters": {
        "type": "object",
        "properties": {
            "job_id": {"type": "string", "description": "The job's id, from cronjob_manage list."},
            "title": {"type": "string", "description": "A short title for the conversation, e.g. Email. At most 60 characters."},
        },
        "required": ["job_id", "title"],
    },
}


def runner():
    try:
        import gateway.run as gr
        return gr._gateway_runner_ref()
    except Exception:
        return None


def matrix_adapter(r):
    for adapter in list((getattr(r, "adapters", None) or {}).values()):
        if type(adapter).__name__ == "MatrixAdapter" or str(getattr(getattr(adapter, "platform", None), "value", "")) == "matrix":
            return adapter
    return None


async def _post(adapter, room: str, content: dict) -> str:
    try:
        sent = await adapter._send_room_message(room, content)
    except Exception:
        crypto = getattr(getattr(adapter, "_client", None), "crypto", None)
        if crypto is None:
            raise
        await crypto.share_keys()
        sent = await adapter._send_room_message(room, content)
    return str(getattr(sent, "event_id", None) or getattr(sent, "message_id", None) or sent or "")


async def _begin(adapter, room: str, title: str, first: str) -> str:
    root = await _post(adapter, room, {"msgtype": "m.text", "body": title})
    if not root.startswith("$"):
        raise RuntimeError("no message id")
    await _post(adapter, room, {"msgtype": "m.notice", "body": first,
                                "m.relates_to": {"rel_type": "m.thread", "event_id": root, "is_falling_back": True,
                                                 "m.in_reply_to": {"event_id": root}}})
    return root


def begin_conversation(room: str, title: str, first: str) -> str:
    """Post the conversation's title and its first line through the agent's own connection; its id (the title's)."""
    r = runner()
    adapter = matrix_adapter(r) if r is not None else None
    loop = getattr(r, "_gateway_loop", None)
    if adapter is None or loop is None or not loop.is_running():
        raise RuntimeError("the chat is not connected")
    try:
        if asyncio.get_running_loop() is loop:
            raise RuntimeError("called on the chat's own loop")
    except RuntimeError as e:
        if "own loop" in str(e):
            raise
    return asyncio.run_coroutine_threadsafe(_begin(adapter, room, title, first), loop).result(timeout=30)


def first_line(job_name: str) -> str:
    return f"Messages from the job \"{job_name}\" arrive here from now on."


def note_title(room: str, thread: str, title: str) -> None:
    """A conversation's title, kept for the Routines page (job_place.py reads it). Never fails the caller."""
    try:
        try:
            with open(TITLES, encoding="utf-8") as f:
                kept = json.load(f)
            if not isinstance(kept, dict):
                kept = {}
        except (OSError, ValueError):
            kept = {}
        kept[thread] = {"chat_id": room, "title": title, "at": time.time()}
        os.makedirs(os.path.dirname(TITLES), exist_ok=True)
        with open(TITLES + ".tmp", "w", encoding="utf-8") as f:
            json.dump(kept, f)
        os.replace(TITLES + ".tmp", TITLES)
    except Exception as e:
        logger.debug("job where: title not kept: %s: %s", type(e).__name__, e)


def save_place(job_id, origin):
    from cron.jobs import update_job
    update_job(job_id, {"deliver": "origin", "origin": origin})


def make_conversation(args, **_kw) -> str:
    """The job_conversation tool."""
    say = lambda done, tell, **more: json.dumps({"done": done, "tell": tell, **more}, ensure_ascii=False)
    try:
        args = args if isinstance(args, dict) else {}
        title = " ".join(str(args.get("title") or "").split())[:TITLE_MAX]
        job = stored_job(str(args.get("job_id") or ""))
        if not job:
            return say(False, "No job has that id. Call cronjob_manage with action list and use a job_id from it.")
        if not title:
            return say(False, "Give a short title for the conversation, e.g. Email.")
        if job.get("deliver") in (None, "", "local") and is_logos_job(job):
            return say(False, "That job says nothing to your person, so it has no messages to keep in a conversation.")
        here = origin_here()
        room = home_room()
        if here is None or not room or here["chat_id"] != room or len(people()) != 1:
            return say(False, "This works only in your own person's chat with you. Nothing was changed.")
        name = job.get("name") or job["id"]
        root = begin_conversation(room, title, first_line(name))
        note_title(room, root, title)
        save_place(job["id"], {**here, "thread_id": root, "chat_type": "dm", "user_id": here.get("user_id") or people()[0]})
        logger.info("job %s: speaks in a new conversation of its own", name)
        return say(True, f"Done. A conversation called \"{title}\" is now in your person's Chats, and the job \"{name}\" "
                         "speaks there from its next message, not in the main chat. Tell them where to find it.",
                   delivers_to=f"the conversation \"{title}\" in your person's chat")
    except Exception as e:
        logger.warning("job conversation not made: %s: %s", type(e).__name__, e)
        return say(False, "The conversation could not be made just now, and nothing was changed. Say so plainly; do not "
                          "change the job's deliver any other way.")


# ------------------------------------------------------------------ a conversation asked for from the Routines page

def connected() -> bool:
    """Whether this process is the running agent with its chat connected (a `hermes cron` command is not)."""
    r = runner()
    loop = getattr(r, "_gateway_loop", None)
    return r is not None and matrix_adapter(r) is not None and loop is not None and loop.is_running()


def answer_asks(now=None) -> int:
    """One look at cron/.conversation_asks/: each request there gets its conversation made and its answer written.
    Returns how many were answered. A request is {room, title, job}; the answer {thread} or {error}."""
    try:
        names = [n for n in os.listdir(ASKS) if n.endswith(".ask")]
    except OSError:
        return 0
    now = time.time() if now is None else now
    done = 0
    for n in sorted(names):
        path = os.path.join(ASKS, n)
        try:
            if now - os.path.getmtime(path) > ASK_OLD_S:
                os.remove(path)                      # whoever asked has stopped waiting: post nothing
                continue
            if not connected():
                continue                             # left for the running agent
            taken = path + ".taken"
            os.replace(path, taken)                  # one answer a request, whoever else is looking
        except OSError:
            continue
        try:
            with open(taken, encoding="utf-8") as f:
                ask = json.load(f)
            if not isinstance(ask, dict):
                raise ValueError("not a request")
        except (OSError, ValueError):
            try:
                os.remove(taken)
            except OSError:
                pass
            continue
        answer = {"error": "refused"}
        try:
            title = " ".join(str(ask.get("title") or "").split())[:TITLE_MAX]
            room = home_room()
            if title and room and str(ask.get("room") or "") == room and len(people()) == 1:
                root = begin_conversation(room, title, first_line(" ".join(str(ask.get("job") or "").split())[:TITLE_MAX]))
                answer = {"thread": root}
                logger.info("a conversation was made for the Routines page")
        except Exception as e:
            logger.warning("job where: conversation asked for not made: %s: %s", type(e).__name__, e)
            answer = {"error": "not_made"}
        try:
            out = os.path.join(ASKS, n[:-len(".ask")] + ".answer")
            with open(out + ".tmp", "w", encoding="utf-8") as f:
                json.dump(answer, f)
            os.replace(out + ".tmp", out)
            os.remove(taken)
            done += 1
        except OSError:
            pass
    return done


def _answer_forever() -> None:
    while True:
        try:
            answer_asks()
        except Exception as e:
            logger.debug("job where: asks: %s: %s", type(e).__name__, e)
        time.sleep(ASK_EVERY_S)


_answering = {"started": False}


def register(ctx):
    patch_delivery()
    ctx.register_hook("transform_tool_result", transform)
    ctx.register_hook("pre_tool_call", guard)
    try:
        ctx.register_tool(name=CONV_TOOL, toolset="logos_jobs", schema=CONV_SCHEMA, handler=make_conversation, emoji="🧵")
    except Exception as e:
        logger.error("job where: %s not offered: %s: %s", CONV_TOOL, type(e).__name__, e)
    if not _answering["started"]:
        _answering["started"] = True
        threading.Thread(target=_answer_forever, daemon=True, name="logos-job-where-asks").start()
