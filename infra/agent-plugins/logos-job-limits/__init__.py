"""logos-job-limits: Logos's own scheduled jobs never send messages (22 Nov).

On 22 Nov a person's agent, writing their weekly digest, sent it to the household agent as an FYI:
her own notes (a childhood memory, wanting to relearn knitting) reached the shared agent, and so
another person's Notifications. The rules already say an agent sends only when its person asks, and a job
is not its person asking; a line in the digest's instructions was read the wrong way. Words can be
misread again, so this is enforced here: during one of Logos's own jobs (the digest, the briefings,
the brain tidy-up, the noticeboard check, the daily changes: their prompts carry LOGOS_JOB_MARK) a
call to ``send_message`` is refused, and the model is told why. None of them needs to send.

A job a person set up in chat ("every Friday remind Sam's agent the bins go out") has no mark and
may send: the person asked for it, ahead of time. The noticeboard's own rules still apply to it.

One exception (30 Nov): the household agent's noticeboard check answers its own people's questions back to their
agent (gateway/agent_runtime.py noticeboard_check_prompt). That prompt also carries ANSWERS_MARK, followed by the
agents of its own people. Without it the household agent was told to answer and then refused every time, so a
member's question was never answered. Tightened 1 Dec: the job may not answer just anything. A ``send_message`` of
kind ``answer`` is let through only when its ``reply_to`` is a **question** that one of those agents asked this agent
and that is still open, as the noticeboard itself said in this same job's ``read_messages`` (post_tool_call sees the
real result, which the model cannot make up), and only back to the agent that asked. An answer to a reminder or a
shared change (those wait on the people), a second answer, or a made-up id is refused; anything else still is.

The noticeboard cannot do this check itself: every call from one agent comes with the same token over the same
connection, so it cannot tell the agent's scheduled job from a chat where a person told it what to answer.

hermes's pre_tool_call says neither the platform nor the job; pre_llm_call gives both (platform and
the job's prompt as the user message), so those sessions are remembered from there.

**A task that goes round in circles is ended, and a job that ends that way says nothing (7 Dec).** A person's
noticeboard check never called read_messages; it asked for the same missing brain page 34 times, every one after the
third refused (below), until hermes's step cap, and its muddled last words reached its person's chat. Now:

- after STOP_AFTER refusals of the same call in one task, the task is stopped: every further tool call is refused,
  and the next request to the model goes without tools (``llm_request`` middleware), so the model has to answer in
  words and the turn ends there. hermes gives a plugin no way to end a turn itself (a ``pre_tool_call`` block only
  refuses one call, and a refused call is never counted by hermes's own loop guard), so this is the way.
- In a scheduled job such an answer, one written after hermes's step cap (seen from ``post_api_request``: the call at
  ``agent.max_turns`` still asked for tools) and hermes's own loop guard's "I stopped retrying" are replaced
  (``transform_llm_output``) by ``[CRON_FAILURE]`` and a fixed reason. hermes then records the run as failed with
  that reason (the Activity page: "went round in circles", "ran out of steps"; the failure digest counts it) and
  sends only its failure notice, to the job's failure lane: ``local`` for every Logos job, so nothing reaches the
  chat. A chat's answer is left as it is.

**The noticeboard check is given its messages (7 Dec).** Its pre-run script (infra/agent-jobs/noticeboard_peek.py)
puts what read_messages would return into the prompt, after FETCHED_MARK, marking nothing read. Once the check has
answered (``post_llm_call``: an answer that is not a failure), exactly those messages are marked read (the
noticeboard's ``/seen``). A check that failed or was stopped leaves them unread, and the next check shows them again.
In the household's check the open questions among them may be answered, as if read_messages had shown them.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time

logger = logging.getLogger("logos.job_limits")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
LOG = os.path.join(HOME, "logs", "job-limits.log")
JOB_PLATFORMS = {"cron"}
MARK = "[Logos job:"                       # gateway/agent_runtime.py LOGOS_JOB_MARK
ANSWERS_MARK = "[Logos job may answer:"    # gateway/agent_runtime.py LOGOS_ANSWERS_MARK: kind "answer" only
ANSWERS_FROM = re.compile(r"\[Logos job may answer:[^\]\n]*?, from: ([a-z0-9_, -]*)\.\]")   # ...its people's agents
BLOCKED_TOOLS = ("send_message",)          # the noticeboard's (as an MCP tool it may carry a prefix)
READ_TOOLS = ("read_messages",)
KEEP = 500
REFUSAL = ("Not sent: this scheduled job does not send messages to other agents or anyone else. Its reply "
           "goes to your person only. If something should be shared, say so in your reply and let them ask.")
ANSWER_REFUSAL = ("Not sent: during this check you may answer only a question that one of your own people's agents "
                  "asked you and that this check's messages showed as still open, and only back to the agent that "
                  "asked. A reminder or a shared change is not answered here: it goes to the group in your report, "
                  "and the people decide.")

_lock = threading.Lock()
_jobs: dict = {}                           # session id -> when it was seen as a scheduled job
_answers: dict = {}                        # those of them that may answer: session -> the agents they may answer
_questions: dict = {}                      # session -> {question id: asking agent}, as read_messages showed them
_stops: dict = {}                          # session -> (why its task was stopped: "loop" | "cap", when)
_fetched: dict = {}                        # noticeboard check -> {"ids": [...], "expired": [...]} its prompt carried

# The calendar-events-from-email job (infra/agent-jobs/mail_calendar.md) writes to its person only about an event it
# added, changed or is unsure of. 9 Dec: with nothing to add it still wrote "Nothing with a date, just a job alert
# digest. Marking as processed." into the chat, though told to answer [SILENT]. So this is enforced here: unless
# propose_event answered one of these in this run, the job's answer is replaced by [SILENT].
MAIL_JOB = "Mail check for the calendar."
PROPOSE_TOOLS = ("propose_event",)
WORTH_SAYING = ("ADDED to the calendar", "NOT added", "it was changed to match", "could not be changed")
SILENT = "[SILENT]"
_mail: dict = {}                           # mail check session -> whether propose_event gave something worth saying

FETCHED_MARK = "[Logos fetched the noticeboard for this check:]"   # infra/agent-jobs/noticeboard_peek.py MARK


def _log(event: str, **fields) -> None:
    fields.update(at=time.strftime("%Y-%m-%d %H:%M:%S"), event=event)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(fields) + "\n")
    except OSError:
        pass


def fetched(user_message) -> dict:
    """What noticeboard_peek.py put into a check's prompt: the JSON line after FETCHED_MARK ({} when none)."""
    text = str(user_message or "")
    at = text.find(FETCHED_MARK)
    if at < 0:
        return {}
    line = text[at + len(FETCHED_MARK):].lstrip("\r\n").split("\n", 1)[0]
    try:
        got = json.loads(line)
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def _remember(session_id="", platform="", user_message="", **_):
    if not session_id:
        return None
    with _lock:
        _stops.pop(session_id, None)       # a new turn: what stopped the last one is over
        _fetched.pop(session_id, None)
    if str(platform) in JOB_PLATFORMS and MARK in str(user_message or ""):
        got = fetched(user_message)
        with _lock:
            _jobs[session_id] = time.time()
            if MAIL_JOB in str(user_message):
                _mail[session_id] = False
            if ANSWERS_MARK in str(user_message or ""):
                found = ANSWERS_FROM.search(str(user_message))
                _answers[session_id] = {n.strip() for n in (found.group(1) if found else "").split(",") if n.strip()}
            if got:
                _fetched[session_id] = {"ids": _ids(got.get("messages")), "expired": _ids(got.get("expired_requests"))}
            if len(_jobs) > KEEP:
                for sid, _t in sorted(_jobs.items(), key=lambda kv: kv[1])[: len(_jobs) - KEEP]:
                    for d in (_jobs, _answers, _questions, _fetched, _stops, _mail):
                        d.pop(sid, None)
        if got:
            _note_questions(session_id, got)
    with _lock:
        if len(_stops) > KEEP:
            for sid, _v in sorted(_stops.items(), key=lambda kv: kv[1][1])[: len(_stops) - KEEP]:
                _stops.pop(sid, None)
    return None


def _ids(items) -> list:
    out = []
    for m in items if isinstance(items, list) else []:
        if isinstance(m, dict) and isinstance(m.get("id"), int) and not isinstance(m.get("id"), bool):
            out.append(m["id"])
    return out


def _named(tool_name, names) -> bool:
    name = str(tool_name or "")
    return any(name == t or name.endswith("_" + t) or name.endswith("." + t) for t in names)


def _payload(result):
    """What the noticeboard returned to read_messages: hermes wraps an MCP tool's text as {"result": "<json>"}."""
    for _ in range(4):
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except ValueError:
                return {}
        elif isinstance(result, dict) and "result" in result and "messages" not in result:
            result = result["result"]
        else:
            break
    return result if isinstance(result, dict) else {}


def _seen(tool_name="", args=None, result=None, session_id="", **_):
    """post_tool_call: in the household's check, remember the open questions from its own people's agents that
    read_messages returned. Only these may be answered in that job."""
    if session_id and _named(tool_name, PROPOSE_TOOLS):
        text = result if isinstance(result, str) else json.dumps(result, default=str)
        if any(w in text for w in WORTH_SAYING):
            with _lock:
                if session_id in _mail:
                    _mail[session_id] = True
        return None
    if not session_id or not _named(tool_name, READ_TOOLS):
        return None
    _note_questions(session_id, _payload(result))
    return None


def _note_questions(session_id, got) -> None:
    """The open questions from the household's own people's agents in what the noticeboard showed this check (its
    read_messages, or what Logos fetched into its prompt)."""
    with _lock:
        members = _answers.get(session_id)
    if members is None or not isinstance(got, dict):
        return None
    open_qs = {}
    for m in list(got.get("messages") or []) + list(got.get("waiting_for_your_answer") or []):
        if not isinstance(m, dict) or m.get("kind") != "question" or m.get("already_answered") or m.get("expired"):
            continue
        if str(m.get("from") or "") in members:
            try:
                open_qs[int(m["id"])] = str(m["from"])
            except (KeyError, TypeError, ValueError):
                continue
    with _lock:
        _questions.setdefault(session_id, {}).update(open_qs)
    return None


def blocked(tool_name: str) -> bool:
    return _named(tool_name, BLOCKED_TOOLS)


# ── the same call again and again (28 Nov) ─────────────────────────────────────────────
# A noticeboard check read the same empty note 150 times in 13 minutes (each time the whole
# conversation went back to the model), holding up a question at the house speaker. Any session:
# a call repeated with the very same arguments more than REPEAT_LIMIT times within one task (a gap
# of REPEAT_GAP_S starts a new one) is refused, and the model is told to use what it has.
# hermes's own loop guard never counts a refused call, so on 7 Dec a model asked 34 times until the step cap
# (agent.max_turns, gateway/agent_runtime.py MAX_TURNS). Now STOP_AFTER refusals of the same call stop the task:
# see "the task is stopped" below.
REPEAT_LIMIT = 3
REPEAT_GAP_S = 600
REPEAT_REFUSAL = ("Not run: you have already made this exact call {n} times in this task, and it gave the same "
                  "answer each time (an empty or missing file stays empty). Do not call it again. Use what you "
                  "have, and finish your answer now.")
_calls: dict = {}                          # (session, tool, args) -> [count, last seen]


def repeated(session_id: str, tool_name: str, args, now: float = None) -> int:
    """How many times this exact call has now been asked for in this session's task (this one included)."""
    now = time.time() if now is None else now
    try:
        key_args = json.dumps(args, sort_keys=True, default=str)
    except (TypeError, ValueError):
        key_args = str(args)
    key = (str(session_id), str(tool_name), key_args)
    with _lock:
        seen = _calls.get(key)
        n = 1 if seen is None or now - seen[1] > REPEAT_GAP_S else seen[0] + 1
        _calls[key] = [n, now]
        if len(_calls) > KEEP * 4:
            for k, _v in sorted(_calls.items(), key=lambda kv: kv[1][1])[: len(_calls) - KEEP * 2]:
                _calls.pop(k, None)
    return n


def _args(args) -> dict:
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return {}
    return args if isinstance(args, dict) else {}


def _kind(args) -> str:
    return str(_args(args).get("kind") or "").strip().lower()


def answerable(session_id: str, args) -> bool:
    """Whether this answer, in the household's check, replies to an open question its own people's agent asked,
    and goes back to that agent. Once let through, that question is not answerable again in this job."""
    a = _args(args)
    try:
        rid = int(a.get("reply_to"))
    except (TypeError, ValueError):
        return False
    to = str(a.get("to") or "").strip().lower()
    with _lock:
        asked = _questions.get(session_id) or {}
        if not to or asked.get(rid) != to:
            return False
        asked.pop(rid, None)
    return True


def _check(tool_name="", args=None, session_id="", **_):
    if session_id:
        with _lock:
            stopped = session_id in _stops
        if stopped:
            _log("stopped_refused", tool=tool_name, session=str(session_id)[:16])
            return {"action": "block", "message": STOPPED_REFUSAL}
        n = repeated(session_id, tool_name, args)
        if n > REPEAT_LIMIT:
            _log("repeat_refused", tool=tool_name, times=n, session=str(session_id)[:16])
            logger.warning("job-limits: %s refused, the same call %d times", tool_name, n)
            if n - REPEAT_LIMIT >= STOP_AFTER:
                stop(session_id, "loop", tool=tool_name)
                return {"action": "block", "message": STOPPED_REFUSAL}
            return {"action": "block", "message": REPEAT_REFUSAL.format(n=n - 1)}
    if not blocked(tool_name):
        return None
    with _lock:
        in_job = session_id in _jobs
        may_answer = session_id in _answers
    if not in_job:
        return None
    if may_answer and _kind(args) == "answer":
        if answerable(session_id, args):
            _log("answer_let_through", tool=tool_name, session=str(session_id)[:16],
                 reply_to=_args(args).get("reply_to"))
            return None
        _log("answer_refused", tool=tool_name, session=str(session_id)[:16], reply_to=_args(args).get("reply_to"))
        logger.warning("job-limits: an answer refused during the household's check: not an open member question")
        return {"action": "block", "message": ANSWER_REFUSAL}
    _log("refused", tool=tool_name, session=str(session_id)[:16])
    logger.warning("job-limits: %s refused during a scheduled job", tool_name)
    return {"action": "block", "message": REFUSAL}


# ── the task is stopped (7 Dec) ───────────────────────────────────────────────────────────
STOP_AFTER = 3                             # refusals of the same call in one task, then the task is stopped
STOPPED_REFUSAL = ("Not run, and this task is now stopped: you asked for the same thing again and again. No more "
                   "tools in this task. Answer now, in plain words, with what you have: say which parts of what was asked "
                   "you did not do, and never say something was searched, saved or changed unless a tool's answer "
                   "above says so.")
STOPPED_NOTE = ("[Logos: this task was stopped because the same tool call was asked for again and again. You have "
                "no tools now. Answer in plain words with what you have, or say briefly that you could not do it. Say "
                "which parts you did not do; never say something was searched, saved or changed unless a tool's "
                "answer above says so, and give no name, shop or link you did not get from a tool.]")
FAILURE_MARKER = "[CRON_FAILURE]"          # hermes: a job whose answer starts with this line is recorded as failed
# The reasons a stopped job is recorded with. gateway/run_timeline.py finds these words in the run's error.
EVIDENCE = {"loop": "Stopped: it went round in circles, asking for the same step again and again.",
            "cap": "Stopped: it ran out of steps before it finished."}
HERMES_HALT = "I stopped retrying because I kept running"    # hermes's own loop guard's answer (run_agent.py)
_max_turns: list = []


def stop(session_id: str, why: str, **fields) -> None:
    with _lock:
        if session_id in _stops:
            return
        _stops[session_id] = (why, time.time())
    _log("task_stopped", why=why, session=str(session_id)[:16], **fields)
    logger.warning("job-limits: task stopped (%s)", why)


def stopped(session_id: str) -> str:
    with _lock:
        return (_stops.get(session_id) or ("",))[0]


def max_turns() -> int:
    """agent.max_turns in this agent's config (gateway/agent_runtime.py MAX_TURNS); 0 when not known."""
    if not _max_turns:
        n = 0
        try:
            text = open(os.path.join(HOME, "config.yaml"), encoding="utf-8").read()
            try:
                import yaml
                n = int(((yaml.safe_load(text) or {}).get("agent") or {}).get("max_turns") or 0)
            except ImportError:
                found = re.search(r"(?m)^\s+max_turns:\s*(\d+)", text)
                n = int(found.group(1)) if found else 0
        except (OSError, ValueError, TypeError, AttributeError):
            n = 0
        _max_turns.append(n)
    return _max_turns[0]


def strip_tools(request=None, session_id="", **_):
    """``llm_request`` middleware: a stopped task's next request goes without tools, and says why, so the model
    answers in words and hermes ends the turn."""
    if not session_id or not isinstance(request, dict) or not stopped(session_id):
        return None
    req = dict(request)
    for k in ("tools", "tool_choice", "parallel_tool_calls"):
        req.pop(k, None)
    if isinstance(req.get("messages"), list):
        req["messages"] = list(req["messages"]) + [{"role": "user", "content": STOPPED_NOTE}]
    return {"request": req, "source": "plugin", "name": "logos-job-limits", "reason": "task stopped"}


def _counted(session_id="", platform="", api_call_count=0, assistant_tool_call_count=0, **_):
    """``post_api_request``: a scheduled job whose last allowed model call still asked for tools ran out of steps
    (hermes then asks for a summary, without hooks, and hands that over as the answer)."""
    if not session_id or str(platform) not in JOB_PLATFORMS:
        return None
    cap = max_turns()
    try:
        if cap and int(api_call_count or 0) >= cap and int(assistant_tool_call_count or 0) > 0:
            stop(session_id, "cap", calls=int(api_call_count))
    except (TypeError, ValueError):
        pass
    return None


def _finish(response_text="", session_id="", platform="", **_):
    """``transform_llm_output``: a scheduled job that was stopped, ran out of steps, or was halted by hermes's own
    loop guard ends as a failure with a fixed reason, never with what the model said then."""
    if not session_id or str(platform) not in JOB_PLATFORMS:
        return None
    text = str(response_text or "")
    if text.lstrip().startswith(FAILURE_MARKER):
        return None
    why = stopped(session_id)
    if not why and text.lstrip().startswith(HERMES_HALT):
        why = "loop"
        stop(session_id, why, by="hermes")
    if not why:
        with _lock:
            quiet = _mail.get(session_id) is False
        if quiet and text.strip() != SILENT:
            _log("mail_job_silenced", session=str(session_id)[:16], chars=len(text))
            return SILENT
        return None
    _log("job_failed", why=why, session=str(session_id)[:16])
    return f"{FAILURE_MARKER}\n{EVIDENCE[why]}"


def post_seen(ids, expired) -> bool:
    """The noticeboard's ``/seen``, with this agent's own token (replaced in tests)."""
    import urllib.request
    env = {}
    try:
        with open(os.path.join(HOME, ".env"), encoding="utf-8") as f:
            for line in f:
                key, eq, value = line.strip().partition("=")
                if eq and not key.startswith("#"):
                    env[key] = value.strip().strip("\"'")
    except OSError:
        pass
    env.update({k: v for k, v in os.environ.items() if k.startswith("LOGOS_NOTICEBOARD_")})
    url, token = env.get("LOGOS_NOTICEBOARD_POLL_URL"), env.get("LOGOS_NOTICEBOARD_TOKEN")
    if not url or not token:
        return False
    req = urllib.request.Request(url.rstrip("/") + "/seen", data=json.dumps({"ids": ids, "expired": expired}).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return 200 <= r.status < 300


def _after(session_id="", platform="", assistant_response="", **_):
    """``post_llm_call``: a noticeboard check that answered (not a failure) marks read what its prompt carried."""
    if not session_id:
        return None
    with _lock:
        got = _fetched.pop(session_id, None)
    if not got or str(platform) not in JOB_PLATFORMS or (not got["ids"] and not got["expired"]):
        return None
    text = str(assistant_response or "").strip()
    if not text or text.startswith(FAILURE_MARKER) or stopped(session_id):
        _log("left_unread", session=str(session_id)[:16], ids=got["ids"])
        return None
    try:
        ok = post_seen(got["ids"], got["expired"])
    except Exception as e:                     # the next check shows them again: told twice, never lost
        ok = False
        logger.warning("job-limits: noticeboard messages not marked read: %s: %s", type(e).__name__, e)
    _log("marked_read" if ok else "mark_read_failed", session=str(session_id)[:16], ids=got["ids"])
    return None


def register(ctx):
    ctx.register_hook("pre_llm_call", _remember)
    ctx.register_hook("pre_tool_call", _check)
    ctx.register_hook("post_tool_call", _seen)
    ctx.register_hook("post_api_request", _counted)
    ctx.register_hook("transform_llm_output", _finish)
    ctx.register_hook("post_llm_call", _after)
    if hasattr(ctx, "register_middleware"):
        ctx.register_middleware("llm_request", strip_tools)
    else:
        logger.error("job-limits: hermes has no llm_request middleware; a stopped task keeps its tools until the step cap")
