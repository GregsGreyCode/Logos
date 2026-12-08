"""What a Logos plugin adds to a turn, marked as Logos's (7 Dec).

hermes appends a ``pre_llm_call`` hook's ``{"context": ...}`` to the end of the person's message, unlabelled.
Text that does not say where it came from reads as theirs: an agent took the household-words line ("Names
here: …") for the person listing names and thanked them for it on every turn. Every plugin that adds to a
turn wraps its text with :func:`from_logos` (tests/unit/test_logos_note.py checks).

Not a plugin (no plugin.yaml): ``up`` puts it beside them, ``/opt/data/plugins/logos_note.py``, and each
plugin imports it from its parent folder (:func:`from_logos`'s callers add that folder to ``sys.path``).
"""
from __future__ import annotations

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
