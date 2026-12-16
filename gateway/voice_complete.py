"""Is what the house speaker has heard so far a whole request Logos does itself? (7 Dec)

Home Assistant decides when the person at the speaker has finished, and a TV keeps it listening for up to about 15
seconds (docs/speaker.md, "When a TV keeps the speaker listening"). With ``STT_END=1`` in ``~/.config/logos/speaker``
Logos's speech to text sends the words so far at each pause (gateway/stt.py), and the Logos integration in Home
Assistant asks here whether to stop listening::

    POST /api/v2/voice/complete     Authorization: Bearer <the speaker's token, as for voice/converse>
    {"text": "turn off the kitchen lights"}
    -> {"complete": true}

**Yes or no, and nothing else.** It never does the request, answers it or keeps it: the words then arrive at
``voice/converse`` as they always have, and everything is decided there. So nothing here may change anything: the
wake word detection is looked at and not used up (``wake_host.peek_agent``), no question waiting for its answer is
taken, no light is switched, nothing is posted, counted, learnt or logged but the yes or no.

**Yes only for** what the fixed handlers of ``voice/converse`` do at once from the words alone, asked in the same
order with the same matchers: stopping a ringing timer, a timer or alarm command with its length or time, the
time, the date, the volume and the music, "stop", one of the agent's routine phrases, and a light or scene command
the house has (``FastHome.whole``); a household's own wording of one of these (Routines › Ready-made) counts as
what it means, rewritten here as ``voice/converse`` rewrites it. **No** for everything else, which then waits for Home Assistant exactly as
before: anything for the agent, a follow-up without the wake word (it may answer a question, which only
``voice/converse`` knows), lists (people pause between the things they add), words that end as if more is coming
("… for", "… and", a comma), and whenever anything here fails or takes too long. English and French, as the
matchers are.

A person who pauses in the middle of a longer request whose first part is a request of its own ("set a timer for
five minutes … and thirty seconds") is cut off: that risk is what the switch is for, and why it is off unless
asked for.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any, Mapping, Optional

logger = logging.getLogger(__name__)

PATH = "/api/v2/voice/complete"
MAX_TEXT = 300                 # a fixed command is short; anything longer is for the agent
HOUSE_WAIT_S = 1.5             # the house is read for a light command (one call): slower than this is a no
#: Last words that say more is coming, in English and French: never whole, whatever the rest matched.
DANGLING = frozenset(
    "a an the and or but for to of in at with by from than then that this my our your his her their some any "
    "until till about into please also plus minus "
    "et ou mais pour de du des d le la les l un une au aux en dans sur avec par chez que qu puis ce cette mon ma mes "
    "jusqu".split())
_LAST_WORD = re.compile(r"([^\W\d_]+)\W*$")


def enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    """``STT_END=1`` in the speaker file (gateway/stt_host.py): off unless asked for, or when it cannot be read."""
    from gateway import stt_host
    try:
        conf = stt_host.settings(env)
    except Exception:
        return False
    return bool(conf and conf.get("end"))


def more_coming(text: str) -> bool:
    """The words end as if the sentence goes on: a comma or a dash, or a joining word ("… and", "… pour")."""
    s = str(text or "").rstrip()
    if s.endswith((",", ";", ":", "-", "–", "—", "…", "...")):
        return True
    m = _LAST_WORD.search(s.lower().replace("’", "'"))
    return bool(m) and m.group(1) in DANGLING


def timer_whole(cmd: Any, words: str) -> bool:
    """A timer command (gateway/timers.py ``Command``) that needs nothing more said: a new one has its length or
    time, and the others name a timer or an alarm (without that they are only a timer command while one runs)."""
    from gateway import timers as tm
    if cmd is None:
        return False
    if cmd.action == "set":
        return cmd.seconds is not None
    if cmd.action == "alarm":
        return cmd.clock is not None
    if cmd.action in ("add", "less") and cmd.seconds is None:
        return False
    return tm.timerish(words)


async def whole(app: Any, text: str, env: Optional[Mapping[str, str]] = None) -> bool:
    """These words, all of them, are a request the fixed handlers of ``voice/converse`` would do now. Changes
    nothing; never raises (anything that goes wrong is a no)."""
    from gateway import permission_table, routines_api, speaker_basics, stt, timers_api, voice_converse, wake_host
    env = os.environ if env is None else env
    text = str(text or "").strip()
    if not text or len(text) > MAX_TEXT or text in (stt.NOTHING_HEARD, stt.UNCLEAR):
        return False
    try:
        agent = wake_host.peek_agent()
        if agent is None:
            if wake_host.in_use():
                return False                        # a follow-up: only voice/converse knows what it answers
            agent = env.get("LOGOS_VOICE_AGENT") or voice_converse.DEFAULT_AGENT
        links = app.get("agent_links")
        if links is None:
            return False
        definition = await asyncio.to_thread(links.runtime.load, agent)
        words = voice_converse.without_wake(text, agent, definition)
        if more_coming(words):
            return False
        # 7 Dec: the household's own wordings, as voice/converse uses them (gateway/understood_api.py): the same
        # words for every check below, and for FastHome.whole. A follow-up never gets here (above), so no question
        # can be waiting for these words.
        from gateway import understood_api
        words = await understood_api.at_entry(app, agent, definition, words)
        try:
            names = [p["phrase"] for p in wake_host.phrases_of(agent, definition or {})]
        except Exception:
            names = []
        tm = timers_api.tm
        timers_svc = app.get("timers")
        if timers_svc is not None and timers_svc.store.ringing(None) and (
                tm.stops_ringing(words, names) or tm.stops_ringing(text, names)):
            return True
        if timers_svc is not None and timers_api.uses_timers(definition) and timer_whole(tm.parse(words), words):
            return True
        if speaker_basics.match(words, names) is not None:
            return True
        if permission_table.speaker_off(env, agent, "answers"):
            return False
        if routines_api.uses(definition) and len(words) <= MAX_TEXT:
            if await asyncio.to_thread(lambda: routines_api.store(app, agent).match(words)) is not None:
                return True
        fast = app.get("fast_home")
        if fast is None:
            return False
        return bool(await asyncio.wait_for(asyncio.to_thread(fast.whole, agent, words, definition), HOUSE_WAIT_S))
    except Exception as e:                           # never the speaker's problem: Home Assistant decides, as before
        logger.info("voice: could not tell whether a request was whole (%s)", type(e).__name__)
        return False


async def handle_complete(request: "Any") -> "Any":
    from aiohttp import web
    from gateway import voice_converse
    if not voice_converse.authorised(request.headers.get("Authorization", "")):
        raise web.HTTPUnauthorized(text='{"error":"unauthorised"}', content_type="application/json")
    try:
        body = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text='{"error":"json"}', content_type="application/json")
    text = str(body.get("text") or "") if isinstance(body, dict) else ""
    if not text.strip():
        raise web.HTTPBadRequest(text='{"error":"text is required"}', content_type="application/json")
    if isinstance(body, dict) and body.get("tail") is not None:
        # 16 Dec, speaker test tv_end (gateway/voice_tv_end.py): the audio since a pause stayed clearly quiet, with a TV on
        from gateway import voice_tv_end
        done = await voice_tv_end.decide(request.app, text, body.get("tail"), body.get("device"))
        if done:
            logger.info("voice: the TV kept the speaker listening after the request: the listening can end")
        return web.json_response({"complete": bool(done)})
    done = enabled() and await whole(request.app, text)
    if done:
        logger.info("voice: the words so far are a whole request: the listening can end")
    return web.json_response({"complete": bool(done)})


def register(app: "Any") -> None:
    app.router.add_post(PATH, handle_complete)
