"""logos-voice-tag: the agent is told a message was spoken (23 Nov).

The Logos app turns a recording into words and sends them at once as a voice message: an ordinary text
message that also carries ``org.logos.voice`` ({seconds, wave}). Agents ignore that field. This makes the
agent see such a message the way it sees a voice note from Element X: a plain quoted line,

    "Can you remind me about the dentist tomorrow?"

so that its rules for voice notes apply (speech to text mistakes names and unusual words; carry on when
the meaning is clear, ask when it is not). In a group the message starts with the agents it is for
("Household agent: ..."); only the words after that are quoted. Nothing else about the message changes.

7 Dec (speaker test ``voice_note_context``, gateway/speaker_tests.py): a voice note, from the phone or from the Logos app,
also gets a note from Logos at the end of the turn (:func:`note`): it was speech turned into words, which may be
misheard or cut off, so read it for what was most likely meant and ask one short question when it could be two things.
The same warning a spoken request at the house speaker carries (gateway/misheard.py), without the speaker's parts.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _HERE not in sys.path:                      # logos_note.py sits beside the plugins (infra/agent-plugins)
    sys.path.insert(0, _HERE)
from logos_note import from_logos  # noqa: E402

logger = logging.getLogger("logos.voice_tag")
ADAPTER_MODULE_SUFFIX = "platforms__matrix.adapter"
HOME = os.environ.get("HERMES_HOME", "/opt/data")
TESTS = "logos-tests.json"     # the speaker tests, from Logos (gateway/speaker_tests.py for_agents)
NOTE = ("This message is a voice note turned into words by speech-to-text: words may be misheard or cut off, names "
        "most of all. Read it for what they most likely meant, using the names you know; if it could mean two things, "
        "ask one short question. Do not mention this note.")
#: A voice note as it reaches the agent: one quoted line (hermes's transcript, or :func:`tagged`'s), maybe after a
#: group's "Agent name: ", maybe followed by a caption after a blank line.
_QUOTED = re.compile(r'^(?:[^:\n"]{1,40}:\s+)?"[^"\n]+"(?:\s*$|\n\n)')


def tagged(source_content):
    """``source_content`` with the words quoted when it is a voice message from the Logos app, else as it was."""
    if not isinstance(source_content, dict):
        return source_content
    v = source_content.get("org.logos.voice")
    if not isinstance(v, dict) or not v.get("seconds"):
        return source_content
    body = str(source_content.get("body") or "")
    if not body.strip():
        return source_content
    prefix, words = "", body
    mentioned = (source_content.get("m.mentions") or {}).get("user_ids")
    if mentioned and ": " in body:                   # a group: "Agent name: words"
        prefix, _, words = body.partition(": ")
        prefix += ": "
    words = words.strip()
    if words.startswith('"') and words.endswith('"') and len(words) > 1:
        return source_content
    return {**source_content, "body": f'{prefix}"{words}"'}


def is_voice_note(text) -> bool:
    """The message is a voice note's words: one quoted line (how hermes and :func:`tagged` give them)."""
    return isinstance(text, str) and bool(_QUOTED.match(text.strip()))


def marked(home: str = HOME) -> bool:
    """Speaker test ``voice_note_context`` (7 Dec): on unless Logos says off."""
    try:
        with open(os.path.join(home, TESTS), encoding="utf-8") as f:
            return json.load(f).get("voice_note_context") is not False
    except (OSError, ValueError, AttributeError):
        return True


def note(user_message=None, home: str = HOME, **_):
    """``pre_llm_call``: a voice note is marked as speech turned into words, which may be misheard."""
    if not is_voice_note(user_message) or not marked(home):
        return None
    return {"context": from_logos(NOTE)}


def patch(cls) -> None:
    if getattr(cls, "_logos_voice_tag", False) or not hasattr(cls, "_handle_text_message"):
        return
    original = cls._handle_text_message

    async def _handle_text_message(self, room_id, sender, event_id, event_ts, source_content, relates_to):
        return await original(self, room_id, sender, event_id, event_ts, tagged(source_content), relates_to)

    cls._handle_text_message = _handle_text_message
    cls._logos_voice_tag = True
    logger.info("Matrix: voice messages from the Logos app arrive as quoted voice notes")


def _find_adapter_class():
    for name, mod in list(sys.modules.items()):
        if name.endswith(ADAPTER_MODULE_SUFFIX) and hasattr(mod, "MatrixAdapter"):
            return mod.MatrixAdapter
    return None


def _patch_when_loaded(timeout: float = 600.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        cls = _find_adapter_class()
        if cls is not None:
            patch(cls)
            return
        time.sleep(0.2)
    logger.error("Matrix: the adapter never loaded; voice messages stay plain text")


def register(ctx):
    ctx.register_hook("pre_llm_call", note)
    cls = _find_adapter_class()
    if cls is not None:
        patch(cls)
    else:
        threading.Thread(target=_patch_when_loaded, daemon=True, name="logos-voice-tag").start()
