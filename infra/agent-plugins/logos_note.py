"""What a Logos plugin adds to a turn, marked as Logos's (7 Dec).

hermes appends a ``pre_llm_call`` hook's ``{"context": ...}`` to the end of the person's message, unlabelled.
Text that does not say where it came from reads as theirs: an agent took the household-words line ("Names
here: …") for the person listing names and thanked them for it on every turn. Every plugin that adds to a
turn wraps its text with :func:`from_logos` (tests/unit/test_logos_note.py checks).

Not a plugin (no plugin.yaml): ``up`` puts it beside them, ``/opt/data/plugins/logos_note.py``, and each
plugin imports it from its parent folder (:func:`from_logos`'s callers add that folder to ``sys.path``). It also holds the
one thing two plugins pass each other (:func:`note_reaction`, :func:`take_reaction`).
"""
from __future__ import annotations

import threading
import time

PREFIX = "[Note from Logos, not from your person: "


def from_logos(text: str) -> str:
    """``text`` as a note from Logos: "[Note from Logos, not from your person: …]"."""
    return PREFIX + str(text).strip() + "]"


def without_notes(text) -> str:
    """The person's own words, without a note of Logos's after them (7 Dec: a spoken request reaches the agent with
    one at its end, gateway/misheard.py): everything from the first note on is dropped."""
    t = str(text or "")
    at = t.find(PREFIX)
    return t[:at].rstrip() if at >= 0 else t


# ── the one thing the plugins pass each other: which reaction started a turn ──────────────────────────────────────
# logos-reactions starts a turn from a person's reaction (❓ or 🔁) and notes the reaction's own event id here just before;
# logos-origin takes it when hermes admits that turn, so Logos checks the reaction (whose sender is the person) and not the
# message it was on (the agent's own, or the person's older one). Nothing is kept for long and nothing has words in it.

_REACTIONS: dict = {}
_REACTIONS_LOCK = threading.Lock()
REACTION_KEEP_S = 120


def note_reaction(room: str, message_id: str, reaction_event: str) -> None:
    """The turn about to start in ``room`` as ``message_id`` was started by the reaction ``reaction_event``."""
    if not (room and message_id and str(reaction_event or "").startswith("$")):
        return
    now = time.time()
    with _REACTIONS_LOCK:
        for k in [k for k, v in _REACTIONS.items() if now - v[1] > REACTION_KEEP_S]:
            _REACTIONS.pop(k, None)
        if len(_REACTIONS) < 200:
            _REACTIONS[(str(room), str(message_id))] = (str(reaction_event), now)


def take_reaction(room: str, message_id: str) -> str:
    """The reaction that started the turn admitted as ``message_id`` in ``room`` ("" when none did); taken once."""
    with _REACTIONS_LOCK:
        got = _REACTIONS.pop((str(room), str(message_id)), None)
    return got[0] if got and time.time() - got[1] <= REACTION_KEEP_S else ""
