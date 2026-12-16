"""A command at the front of the sentence, with the TV on (16 Dec; speaker test ``tv_front_command``).

**The problem.** Home Assistant decides the person has finished by waiting for silence, and a TV's dialogue keeps it
listening for up to about 15 seconds. Logos then gets "balcony lights on and then he said he would never go back". Every
fixed command (a quick command, a timer, the time, a routine, a list, music) needs the whole sentence and nothing more,
so the request went to the agent, whose model does not know the tail is the TV, and the answer was late or wrong.

**What this does.** Only when the speaker's TV is on (gateway/speaker_tv.py: unknown is off) and nothing fixed took the
whole sentence: it looks for the longest leading stretch of words that a fixed handler takes exactly, and treats the rest
as the TV's. This file decides *which stretches may be tried*; gateway/voice_converse.py then offers each one, longest
first, to the same handlers in the same order as for any request (no grammar is repeated here, and a stretch no handler
takes changes nothing, so nothing is done twice). Only the first that is taken is done.

**Which stretches may be tried** (:func:`plan`). A longer real request that merely starts like a command must never
be cut ("turn the lights on when I get home", "set a timer for five minutes and tell me when the pasta is done", "what
time is it in Tokyo"). So a stretch is tried only when something other than the words shows it ends there:

1. *The sound shows a boundary* (gateway/stt.py ``find_bounds``: the level falls at least 6 dB for 0.4 s or more and
   stays down, which a pause or a quieter TV does) and the speech after it is clearly not the person going on:
   its loud level is at least :data:`DROP_DB` under the request's, and at least :data:`MIN_REST` words follow. The
   speech-to-text service counts the words before each boundary and says so (numbers only). A rest that begins
   with a word that continues a sentence (and, in, when, et, dans, quand, …: :data:`CONTINUES`) must be longer
   (:data:`MIN_REST_LONG`) and clearly quieter (:data:`STRONG_DROP_DB`), because "in the kitchen" is a real ending of
   "turn the lights on" and "and then he said he would never go back" is not.
2. *No sound evidence at all* (the speech-to-text service is not Logos's own, or did not hear the TV on): the stretch
   must be a sentence of its own, ending with a full stop, question mark or exclamation mark as the speech-to-text
   wrote it, at least two words long; the rest must be at least :data:`MIN_REST_TEXT` words and must not begin with a
   word that continues a sentence. Where Logos's own speech-to-text looked and found no boundary, nothing is tried.

In both: the stretch must not end on a word that a command cannot end on (an article, a preposition, a number, "and"),
and **never** contains a word that cancels, removes, clears or locks (:data:`DESTRUCTIVE`): those are done only when
they are the whole request. A handler that asks a question back still asks it. When in doubt, nothing is tried and the
request goes on as before.

Numbers only are recorded (gateway/request_record.py: the ``logos`` stage's ``front`` and ``dropped``). English and
French; other languages find no continuing word and so are held to the longer rules by the sound alone.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional

DROP_DB = 5.0                       # the speech after the boundary is this much under the request's (90th percentile)
STRONG_DROP_DB = 10.0               # … and this much when it begins with a word that continues a sentence
MIN_REST = 3                        # words after the stretch, with sound evidence
MIN_REST_LONG = 6                   # … when it begins with a word that continues a sentence
MIN_REST_TEXT = 6                   # … with no sound evidence
MIN_FRONT_TEXT = 2                  # words in a stretch chosen by its words alone
MAX_FRONT = 20                      # a command is not longer than this
MAX_TRIES = 3                       # stretches offered to the handlers at most

#: Words that begin the rest of a sentence the person was still saying ("turn the lights on | in the kitchen").
CONTINUES = frozenset("""
and or but so then when while if because until till unless since as than that which who whose where whether also too again
please now instead except plus every each in on at to for with from of by into onto over under around near through about
after before during between within without the a an my your our his her their this these those it its them him
et ou mais donc alors puis quand lorsque pendant si parce jusque jusqu apres avant dans sur a au aux en pour avec de du
des par vers chez sous sans entre comme que qui ou aussi encore stp maintenant ensuite le la les un une mon ma mes ton ta
tes notre votre ce cette ces l d qu
""".split())
#: A command cannot end on these.
DANGLING = frozenset("""
the a an to for in at of with from by and or but so then my your our his her their this that these those some any
le la les un une de du des a au aux en et ou mais pour dans avec par mon ma mes ton ta tes notre votre ce cette ces
l d qu
""".split())
_NUMBER_WORDS = frozenset("""
zero one two three four five six seven eight nine ten eleven twelve fifteen twenty thirty forty fifty sixty half quarter
un deux trois quatre cinq six sept huit neuf dix onze douze quinze vingt trente quarante cinquante soixante demi
""".split())
#: Never inside a stretch taken from the front: what cancels, removes, clears or locks is done only as a whole request.
DESTRUCTIVE = frozenset("""
cancel delete remove clear erase forget undo reset unlock lock disarm arm wipe discard
annule annuler supprime supprimer efface effacer retire retirer enleve enlever oublie oublier defais defaire
reinitialise deverrouille verrouille desarme
""".split())

_SENTENCE_END = re.compile(r"[.!?…]['\"”’»)]*$")


def plain(word: str) -> str:
    """A word lowercase, without accents, and without what follows an apostrophe ("l'heure" -> "l")."""
    w = unicodedata.normalize("NFKD", str(word).casefold())
    w = "".join(c for c in w if not unicodedata.combining(c))
    m = re.match(r"[^\W_]+", w)
    return m.group(0) if m else ""


def _keys(words: List[str]) -> List[str]:
    return [plain(w) for w in words]


@dataclass(frozen=True)
class Stretch:
    """The words ``[lead:end]`` of the request are offered as a command; the rest (``end:``) is taken for the TV."""
    end: int
    how: str                         # "sound" or "words"


def _ends_ok(keys: List[str]) -> bool:
    """A stretch a command could be: it ends on a word a command can end on and holds nothing that cancels or removes."""
    if not keys or not keys[-1]:
        return False
    last = keys[-1]
    if last in DANGLING or last in _NUMBER_WORDS or last.isdigit():
        return False
    return not any(k in DESTRUCTIVE for k in keys)


def continues(keys: List[str]) -> bool:
    return bool(keys) and keys[0] in CONTINUES


def plan(words: List[str], lead: int, row: Optional[Mapping[str, Any]]) -> List[Stretch]:
    """The stretches of ``words`` (the request as heard; the first ``lead`` are the wake name) that may be offered to the
    fixed handlers, longest first, at most :data:`MAX_TRIES`. ``row``: the speech-to-text service's row for these words
    (None when there is none). Empty when nothing is safe to try."""
    total = len(words)
    keys = _keys(words)
    if total - lead < 2:
        return []
    out: List[Stretch] = []
    analysed = bool(row) and row.get("tv") is True        # Logos's own speech to text heard it with the TV on
    if analysed:
        info = row.get("front") if isinstance(row.get("front"), Mapping) else None
        if not info or info.get("n") != total:               # no boundary in the sound, or not these words: nothing
            return []
        for b in sorted(info.get("bounds") or [], key=lambda b: -int(b.get("words") or 0)):
            try:
                end, drop = int(b["words"]), float(b["drop"])
            except (KeyError, TypeError, ValueError):
                continue
            rest = total - end
            if not lead < end < total or end - lead > MAX_FRONT or not _ends_ok(keys[lead:end]):
                continue
            if continues(keys[end:]):
                if rest < MIN_REST_LONG or drop < STRONG_DROP_DB:
                    continue
            elif rest < MIN_REST or drop < DROP_DB:
                continue
            out.append(Stretch(end, "sound"))
    else:
        for end in range(min(total - MIN_REST_TEXT, lead + MAX_FRONT), lead + MIN_FRONT_TEXT - 1, -1):
            if (not _ends_ok(keys[lead:end]) or continues(keys[end:]) or not keys[end]
                    or not _SENTENCE_END.search(words[end - 1])):
                continue
            out.append(Stretch(end, "words"))
    return out[:MAX_TRIES]
