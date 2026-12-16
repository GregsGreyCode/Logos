"""Speech that is not for the agent says nothing (16 Dec).

The house speaker's agent mostly gets short commands and short questions. After a false wake, or with a TV on, the
microphone also catches long speech that is not a request. Answering it is worse than missing a real question
(a stranger's chatter read out, a post in the chat, a phone alert), so it is dropped, and nothing is kept.

**Two ways, one result** (no words, the ring going dark, no chat post, no "not understood" entry, no alert, nothing
kept but a record with a fixed reason):

1. **The length gate** (this file), for a request Logos did not handle itself, before the agent is asked. The words
   left after the wake word and the trim are counted. With the TV on: more than :data:`WORDS_TV` is not for the agent.
   With it off or unknown: more than :data:`WORDS_QUIET`. A voice recognised as someone who lives here: the
   bounds times :data:`KNOWN_FACTOR`. Reason ``too_long``. Speaker test ``ignore_overheard``.
2. **The agent's own word** (voice_converse ``NOT_FOR_ME_RULE``): what passes the gate may still not be said to it.
   It then answers with exactly :data:`TOKEN` alone, which becomes silence. Reason ``agent_said_not_for_me``.

Why these numbers (a judgement, not a measurement): a spoken command or question is typically under 20 words, and a
person telling the agent something to remember perhaps 40 to 60. TV talk and people talking to each other run on for
100 words and more, but they also make short stretches that look like requests, which only the agent can judge. Wrongly
ignoring a real question is worse than passing overheard talk to the agent, so the quiet bound is high. With the TV on a
request is less likely to run on, so the bound is lower, but still above what a person says to a speaker in one go. A
recognised voice is a person who lives here, not the TV, so it gets half as much again.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Optional

TOKEN = "[not for me]"
WORDS_TV = 35                       # the TV is on: more words than this are not for the agent
WORDS_QUIET = 80                    # the TV is off, or not known
KNOWN_FACTOR = 1.5                  # a recognised voice: the bounds are this much higher

_SPACES = re.compile(r"\s+")


def is_token(words: Any) -> bool:
    """The answer is the token alone: ignoring case, spaces and a trailing full stop."""
    t = _SPACES.sub(" ", str(words or "").strip()).lower().rstrip(". ").strip()
    return t == TOKEN


def count(words: str) -> int:
    return len(str(words or "").split())


def limits(known: bool) -> tuple:
    """(with the TV on, with it off or unknown)."""
    f = KNOWN_FACTOR if known else 1.0
    return int(WORDS_TV * f), int(WORDS_QUIET * f)


async def too_long(n: int, known: bool, device: str, env: Optional[Mapping[str, str]] = None) -> bool:
    """Whether ``n`` words are too many for a request. The TV is read only when ``n`` lies between the two bounds."""
    on_limit, off_limit = limits(known)
    if n <= on_limit:
        return False
    if n > off_limit:
        return True
    from gateway import speaker_tv
    return await speaker_tv.is_on_async(device, env)
