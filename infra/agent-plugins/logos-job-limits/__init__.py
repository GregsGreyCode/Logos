"""logos-job-limits: Logos's own scheduled jobs never send messages (Greg, 22 Nov).

On 22 Nov Béré's agent, writing her weekly digest, sent it to the household agent as an FYI:
her own notes (a childhood memory, wanting to relearn knitting) reached the shared agent, and so
Greg's Notifications. The rules already say an agent sends only when its person asks, and a job
is not its person asking; a line in the digest's instructions was read the wrong way. Words can be
misread again, so this is enforced here: during one of Logos's own jobs (the digest, the briefings,
the brain tidy-up, the noticeboard check, the daily changes: their prompts carry LOGOS_JOB_MARK) a
call to ``send_message`` is refused, and the model is told why. None of them needs to send.

A job a person set up in chat ("every Friday remind Béré's agent the bins go out") has no mark and
may send: the person asked for it, ahead of time. The noticeboard's own rules still apply to it.

One exception (30 Nov): the household agent's noticeboard check answers its own people's questions back to their
agent (gateway/agent_runtime.py noticeboard_check_prompt). That prompt also carries ANSWERS_MARK, and in such a job
a ``send_message`` of kind ``answer`` is let through; anything else is still refused. Without it the household
agent was told to answer and then refused every time, so a member's question was never answered.

hermes's pre_tool_call says neither the platform nor the job; pre_llm_call gives both (platform and
the job's prompt as the user message), so those sessions are remembered from there.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time

logger = logging.getLogger("logos.job_limits")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
LOG = os.path.join(HOME, "logs", "job-limits.log")
JOB_PLATFORMS = {"cron"}
MARK = "[Logos job:"                       # gateway/agent_runtime.py LOGOS_JOB_MARK
ANSWERS_MARK = "[Logos job may answer:"    # gateway/agent_runtime.py LOGOS_ANSWERS_MARK: kind "answer" only
BLOCKED_TOOLS = ("send_message",)          # the noticeboard's (as an MCP tool it may carry a prefix)
KEEP = 500
REFUSAL = ("Not sent: this scheduled job does not send messages to other agents or anyone else. Its reply "
           "goes to your person only. If something should be shared, say so in your reply and let them ask.")

_lock = threading.Lock()
_jobs: dict = {}                           # session id -> when it was seen as a scheduled job
_answers: set = set()                      # those of them that may send an answer (the household's check)


def _log(event: str, **fields) -> None:
    fields.update(at=time.strftime("%Y-%m-%d %H:%M:%S"), event=event)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(fields) + "\n")
    except OSError:
        pass


def _remember(session_id="", platform="", user_message="", **_):
    if session_id and str(platform) in JOB_PLATFORMS and MARK in str(user_message or ""):
        with _lock:
            _jobs[session_id] = time.time()
            if ANSWERS_MARK in str(user_message or ""):
                _answers.add(session_id)
            if len(_jobs) > KEEP:
                for sid, _t in sorted(_jobs.items(), key=lambda kv: kv[1])[: len(_jobs) - KEEP]:
                    _jobs.pop(sid, None)
                    _answers.discard(sid)
    return None


def blocked(tool_name: str) -> bool:
    name = str(tool_name or "")
    return any(name == t or name.endswith("_" + t) or name.endswith("." + t) for t in BLOCKED_TOOLS)


# ── the same call again and again (Greg, 28 Nov) ─────────────────────────────────────────────
# A noticeboard check read the same empty note 150 times in 13 minutes (each time the whole
# conversation went back to the model), holding up a question at the house speaker. Any session:
# a call repeated with the very same arguments more than REPEAT_LIMIT times within one task (a gap
# of REPEAT_GAP_S starts a new one) is refused, and the model is told to use what it has.
# A refusal does not end the task, and hermes's own loop guard never counts a refused call: the step cap
# (agent.max_turns, gateway/agent_runtime.py MAX_TURNS) is what stops a model that keeps asking.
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


def _kind(args) -> str:
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return ""
    return str((args or {}).get("kind") or "").strip().lower() if isinstance(args, dict) else ""


def _check(tool_name="", args=None, session_id="", **_):
    if session_id:
        n = repeated(session_id, tool_name, args)
        if n > REPEAT_LIMIT:
            _log("repeat_refused", tool=tool_name, times=n, session=str(session_id)[:16])
            logger.warning("job-limits: %s refused, the same call %d times", tool_name, n)
            return {"action": "block", "message": REPEAT_REFUSAL.format(n=n - 1)}
    if not blocked(tool_name):
        return None
    with _lock:
        in_job = session_id in _jobs
        may_answer = session_id in _answers
    if not in_job:
        return None
    if may_answer and _kind(args) == "answer":
        _log("answer_let_through", tool=tool_name, session=str(session_id)[:16])
        return None
    _log("refused", tool=tool_name, session=str(session_id)[:16])
    logger.warning("job-limits: %s refused during a scheduled job", tool_name)
    return {"action": "block", "message": REFUSAL}


def register(ctx):
    ctx.register_hook("pre_llm_call", _remember)
    ctx.register_hook("pre_tool_call", _check)
