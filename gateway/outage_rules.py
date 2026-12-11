"""The rules for work the AI computer's absence stopped, in one place (9 Dec).

Until now they were constants in two files inside every agent (the ``logos-waitlist`` plugin and
``infra/agent-jobs/rerun_after_outage.py``, held together by a test). They are here, and Logos writes them into each
agent's home as ``outage_rules.json`` when the agent is made (gateway/agent_runtime.py); both files read that, and
keep their own constants only for an agent made before this (no file: exactly as before).

- ``message_max_age_s``: a chat message that waited longer gets a note instead of an answer.
- ``jobs``: when a scheduled job that failed because the AI computer was off is still run again. ``days`` is how many
  days after the day it failed (0: the same day only) and ``before_hour`` the hour of the day it must still be
  before (24: any hour). ``default`` is for every job not named.
- ``not_queued``: jobs never run again (the morning briefing: its plain version went out; the noticeboard checks:
  they retry by themselves every half hour).

11 Dec: work is parked for more than the AI computer being off: the model held for a model test, a line too long,
a job that gave up waiting (docs/model-downtime.md). :data:`MARKS` are what tells those apart in a failure's text,
each named for what it is; the agent's own files carry the same tuples (infra/agent-plugins/logos_parked.py), a test
holds them together. A job that timed out is run again once a day at most.

No value is changed by moving it here. A weekly job catching up on a later day would be one line:
``"weekly-digest": {"days": 6, "before_hour": 24}``.

Standard library only: scripts/logos-agent loads this file by path (agent_runtime._sibling).
"""
from __future__ import annotations

import json

FILE = "outage_rules.json"            # in the agent's home (/opt/data)
RULES = {
    "message_max_age_s": 12 * 3600,
    "jobs": {"default": {"days": 0, "before_hour": 24}, "consolidate": {"days": 0, "before_hour": 9}},
    "not_queued": ["morning-briefing", "morning-briefing-weekend", "noticeboard-check", "noticeboard-urgent"],
}


# Why a failure happened, by the marks in its text: the model guard's codes and its plain words.
MARKS = {
    "off": ("model_server_off", "the AI computer is off", "LM Studio isn't running"),        # the last: older outputs
    "testing": ("model_busy_testing", "can't answer right now: the model is being tested"),
    "busy": ("model_busy_line", "model_busy", "can't answer right now: the model is busy"),
}
TIMEOUT = ("timed out", "timeout", "idle for ")          # lower case; a job that gave up waiting on the model
NOT_TIMEOUT = ("script timed out", "context size", "context length", "repetition", "runaway",
               "went round in circles", "ran out of steps")
WHYS = ("off", "testing", "busy", "timeout")
#: What each is called where a person reads it (the Models page's list, the Activity page, the failure digest).
WORDS = {"off": "the AI computer was off", "testing": "the model was being tested", "busy": "the model was busy",
         "timeout": "the model took too long"}


def failure_reason(detail) -> str:
    """Why a failure's text says it happened: "off", "testing", "busy", "timeout", or "" for anything else."""
    text = str(detail or "")
    for why, marks in MARKS.items():
        if any(m in text for m in marks):
            return why
    low = text.lower()
    if any(m in low for m in NOT_TIMEOUT):
        return ""
    return "timeout" if any(m in low for m in TIMEOUT) else ""


def text() -> str:
    """The file as it is written into an agent's home."""
    return json.dumps(RULES, indent=1, sort_keys=True) + "\n"
