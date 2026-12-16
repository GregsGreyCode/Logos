"""Has the request ended, with a TV on? (16 Dec, speaker test ``tv_end``, off by default)

A TV that talks keeps Home Assistant listening for up to about 15 seconds, and Logos's own speech to text (gateway/
stt.py, gateway/stt_tail.py) sees the audio as it arrives. It reports a pause after the request after which everything
stayed at least 15 dB under the request for 2 s (``logos-tail``). The Home Assistant integration then asks here::

    POST /api/v2/voice/complete     {"text": the words so far, "tail": 2.0, "device": "<speaker device id>"}
    -> {"complete": true}

Yes means: end the listening now. It never does the request, answers it or keeps it, and **never touches the TV**: the
TV is only read (gateway/speaker_tv.py, a ``GET``). This answers yes only when all of these hold, and no otherwise,
and for anything that goes wrong:

1. the speaker test ``tv_end`` is on (default off);
2. the container's own measure was at least :data:`MIN_QUIET_S` (the route does not take its word alone);
3. the speaker's TV is on (not known counts as off);
4. the words so far are something: more than the name alone, no more than :data:`gateway.speaker_gate.WORDS_TV`
   (longer is the TV, and ignored later anyway), and not ending as if more is coming ("… and", "… pour", a comma).
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Mapping, Optional

logger = logging.getLogger(__name__)

MAX_TEXT = 600
SWITCH = "tv_end"


def _device(device: str, env: Mapping[str, str]) -> str:
    """The speaker's device id; when the integration could not tell, the only speaker the house has (else none)."""
    device = str(device or "").strip()[:80]
    if device:
        return device
    try:
        from gateway import timers_api
        speakers = list((timers_api.speaker_conf(env).get("speakers") or {}).keys())
        return speakers[0] if len(speakers) == 1 else ""
    except Exception:
        return ""


async def _more_than_the_name(app: Any, text: str, env: Mapping[str, str]) -> bool:
    """There is something after the wake word (said straight after it, or not named at all: a follow-up). The name
    alone ("Hey Juno.") is not a request however long the quiet after it: the person may be about to speak. Found by
    putting a word after the text and seeing whether the name takes everything before it with it
    (``voice_converse.without_wake`` gives back a name on its own unchanged)."""
    from gateway import voice_converse, wake_host
    if not any(ch.isalnum() for ch in text):
        return False
    agent = wake_host.peek_agent() or env.get("LOGOS_VOICE_AGENT") or voice_converse.DEFAULT_AGENT
    links = app.get("agent_links")
    definition = await asyncio.to_thread(links.runtime.load, agent) if links is not None else {}
    rest = voice_converse.without_wake(text + " x", agent, definition or {})
    return rest.strip(" \t\n.,;:!?…-–—'\"«»") != "x"


async def decide(app: Any, text: Any, quiet: Any, device: Any = "", env: Optional[Mapping[str, str]] = None) -> bool:
    """Yes or no, as above. Changes nothing; never raises."""
    from gateway import speaker_gate, speaker_tests, speaker_tv, stt, stt_tail, voice_complete
    env = os.environ if env is None else env
    try:
        if not speaker_tests.on(SWITCH, env):
            return False
        text = str(text or "").strip()
        if not text or len(text) > MAX_TEXT or text in (stt.NOTHING_HEARD, stt.UNCLEAR):
            return False
        if float(quiet) < stt_tail.TV_END_QUIET_MIN_S:
            return False
        if speaker_gate.count(text) > speaker_gate.WORDS_TV or voice_complete.more_coming(text):
            return False
        if not await speaker_tv.is_on_async(_device(device, env), env):
            return False
        return await _more_than_the_name(app, text, env)
    except Exception as e:                           # Home Assistant decides, as before
        logger.info("voice: could not tell whether the TV's request had ended (%s)", type(e).__name__)
        return False
