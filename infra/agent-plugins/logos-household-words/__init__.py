"""logos-household-words: the household's names, on every turn (Settings › Household words, 28 Nov).

Speech-to-text writes a name it does not know as one it does. Logos puts the words right in the
transcripts it makes, but an older message, or a spelling nobody has added yet, still reaches the
agent. Logos leaves one line in the agent's home (``/opt/data/logos-words.json``, kept up to date
within a minute of a change, gateway/household_words_api.py); this adds it to each turn:
"Names here: Zoé (speech-to-text may write Zoey), Wren."

The line is added to the end of the person's message, so it is marked as Logos's, not theirs (7 Dec: an agent
read it as the person listing names and kept thanking them for "the name corrections").
"""
from __future__ import annotations

import json
import os
from typing import Optional

import sys as _sys
_HERE = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))
if _HERE not in _sys.path:                     # logos_note.py sits beside the plugins (infra/agent-plugins)
    _sys.path.insert(0, _HERE)
from logos_note import from_logos  # noqa: E402

HOME = os.environ.get("HERMES_HOME", "/opt/data")
NOTE = "logos-words.json"
MAX_CHARS = 800
WRAP = "Background for reading names in their messages. Do not mention it or reply to it. {text}"


def note(home: str = HOME, **_) -> Optional[dict]:
    try:
        with open(os.path.join(home, NOTE), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    text = data.get("text") if isinstance(data, dict) else None
    if not isinstance(text, str) or not text.strip():
        return None
    return {"context": from_logos(WRAP.format(text=text.strip()[:MAX_CHARS]))}


def register(ctx):
    ctx.register_hook("pre_llm_call", note)
