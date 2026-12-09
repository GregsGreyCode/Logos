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


def text() -> str:
    """The file as it is written into an agent's home."""
    return json.dumps(RULES, indent=1, sort_keys=True) + "\n"
