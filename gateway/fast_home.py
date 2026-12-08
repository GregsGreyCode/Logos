"""Quick commands (1 Dec): "kitchen lights off" done at once, without the agent working it out.

Lights must answer fast. A request like "turn off the kitchen lights" is matched here, without a model,
against what Home Assistant calls things (the lights' own names, the rooms) and the household's own
words for them (Settings › Household words: a word whose note names a light or room, "Big lamp" with the
note "Lounge floor lamp"). A confident, unambiguous match goes straight to the house service; anything
else (two rooms it could be, a word it does not know, "and remind me…") goes to the agent untouched.

Pure and deterministic: standard library only, no model, no network. The parts:

- :func:`normalise`, :func:`skeleton`: the words as they are compared.
- :func:`match`: words + the house's lights and rooms (the house service's ``fast_index``) -> a
  :class:`Match` (on, off, toggle, brightness, or a question "is it on?") or None.
- :class:`Library`: per household, what was learnt (a phrase the agent handled with one light call,
  replayed next time, once the person said yes to remembering it), corrected, blocked, declined, and
  whether quick commands are on at all.
- :func:`answer_to_offer`, :func:`offer_question`: "Want me to remember “make it cosy” for the lounge
  lights?" and the yes or no to it.
- :func:`undo_kind`: "undo", "no", "put it back", "no, the lounge", "I meant the bedroom".
- :func:`sentence`: the short fixed answer ("Done: kitchen lights off."). Never an offer of more help.

Lights, and (4 Dec) the switches and plugs the household's admin ticked in Settings, which the house service
gives in ``fast_index`` as ``switches``: those on and off only, by their own name, never as part of a room or of
"everything". Scenes too (:func:`match_scene`); quick commands may also be remembered list commands
(gateway/fast_home_api.py), and (4 Dec) plain requests of the robot vacuum where this machine has one
(gateway/quick_vacuum.py). Never locks, alarms, covers, garage doors or heating, which always go to the agent.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

#: Domains a quick command may switch. Everything else is the agent's (and the house service's) business.
SAFE_DOMAINS = ("light", "switch", "fan")
NEVER_DOMAINS = ("lock", "alarm_control_panel", "cover", "climate", "camera", "siren", "valve", "water_heater")
CONFIDENT = 0.8
UNDO_WINDOW_S = 120.0
MAX_PHRASES = 200
KEEP_DAYS = 180                  # a learnt phrase unused this long is forgotten
BLOCK_AFTER = 2                  # a built-in match undone this often for one phrase goes to the agent instead
DECLINE_DAYS = 30                # "no" to "Want me to remember …?": not asked again about those words for this long
MAX_WORDS = 12                   # longer than this is not a quick command
DIM_TO, STEP, LOWEST = 30, 25, 5

# ── words ────────────────────────────────────────────────────────────────────────────────────

_NUMBERS = {"ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
            "eighty": 80, "ninety": 90, "hundred": 100, "a hundred": 100, "one hundred": 100,
            "twenty five": 25, "seventy five": 75, "dix": 10, "vingt": 20, "trente": 30, "quarante": 40,
            "cinquante": 50, "soixante": 60, "cent": 100}
_POLITE_HEAD = re.compile(r"^(?:(?:please|pls|hey|hi|ok|okay|so|just|kindly|now|"
                          r"(?:can|could|would|will) (?:you|u)(?: please)?|go ahead and|"
                          r"i (?:want|need) you to|id like you to|est ce que tu peux|tu peux|peux tu|"
                          r"s il te plait|stp)\s+)+")
_POLITE_TAIL = re.compile(r"(?:\s+(?:please|pls|thanks|thank you|for me|now|right now|cheers|"
                          r"s il te plait|stp|merci))+$")
# 7 Dec, speaker test "polite_commands" (gateway/speaker_tests.py): longer polite wrappings, and "turning" for "turn"
# after one of them ("Would you mind turning off the balcony for me?" -> "turn off the balcony").
_POLITE_MORE_HEAD = re.compile(r"^(?:(?:(?:would|do) (?:you|u) )?mind(?= (?:turning|switching|putting|setting|dimming|"
                               r"toggling)\b)|be able to|be so kind as to|(?:could|can|would|will) (?:you|u) (?:please |just |kindly )?"
                               r"(?:be able to |be so kind as to )?|please (?:could|can|would|will) (?:you|u)|"
                               r"i would like you to|id love (?:it )?if you (?:could|would)|"
                               r"would it be possible to|is it possible to|est ce que vous pouvez|vous pouvez|pouvez vous|"
                               r"s il vous plait)\s+")
_POLITE_MORE_TAIL = re.compile(r"(?:\s+(?:for me|for us|please|pls|if you (?:can|could|would|dont mind|do not mind)|"
                               r"when you (?:can|get a (?:chance|moment|sec|second))|thank you|thanks|"
                               r"s il vous plait|merci beaucoup))+$")
_ING = {"turning": "turn", "switching": "switch", "putting": "put", "setting": "set", "dimming": "dim",
        "toggling": "toggle", "allumant": "allume", "eteignant": "eteins"}


def _polite_more(t: str) -> str:
    """The longer polite wrappings off (speaker test ``polite_commands``); ``t`` when it is off."""
    try:
        from gateway import speaker_tests
        if not speaker_tests.on("polite_commands"):
            return t
    except Exception:
        return t
    head = _POLITE_MORE_HEAD.match(t)
    if head:
        t = t[head.end():]
        first, _, rest = t.partition(" ")
        if first in _ING:
            t = f"{_ING[first]} {rest}".strip()
    t = _POLITE_MORE_TAIL.sub("", t).strip()
    return _POLITE_TAIL.sub("", _POLITE_HEAD.sub("", t)).strip()


#: Words that carry no meaning for which light: dropped when names are compared.
GENERIC = {"the", "a", "an", "my", "our", "light", "lights", "lamp", "lamps", "le", "la", "les", "l", "des", "du",
           "de", "lumiere", "lumieres", "lampe", "lampes"}
ALL_WORDS = {"everything", "everywhere", "all", "all lights", "all the lights", "every light", "every lamp",
             "the whole house", "whole house", "the house", "lights everywhere", "all lamps", "tout",
             "toutes les lumieres", "tout le monde"}
#: A home word in the text, else it is not worth looking at the house for (keeps ordinary chat away from HA).
_HOMEISH = re.compile(r"\b(on|off|turn|switch|toggle|flip|dim|dimmer|darker|brighter|brighten|bright|brightness|"
                      r"percent|half|full|light|lights|lamp|lamps|allume|allumer|allumez|eteins|eteint|eteindre|"
                      r"eteignez|lumiere|lumieres|lampe)\b")


def plain(text: Any) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c))


def normalise(text: Any) -> str:
    """Lowercase, no accents or punctuation, % as "percent", politeness off: how phrases are compared.
    "Could you turn OFF the kitchen lights, please?" -> "turn off the kitchen lights"."""
    t = plain(text).lower()
    t = t.replace("%", " percent ").replace("&", " and ")
    t = re.sub(r"['’`]", "", t)                       # don't -> dont, l'entrée -> lentree
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = " ".join(t.split())
    for _ in range(2):
        t = _POLITE_TAIL.sub("", _POLITE_HEAD.sub("", t)).strip()
    return _polite_more(t) if t else t


def skeleton(text: Any) -> str:
    """The phrase without filler, how the library keys it: "turn off the kitchen lights" ->
    "turn off kitchen light"."""
    words = [w for w in normalise(text).split() if w not in ("the", "a", "an", "my", "our", "please", "just")]
    return " ".join("light" if w == "lights" else "lamp" if w == "lamps" else w for w in words)


#: A reply to something the agent asked ("yes", "ok, do it"): it means nothing on its own, so it is never learnt or
#: replayed as a quick command (1 Dec: "Yes" to a calendar question set a kitchen light to 80%, because an
#: earlier "Yes." to the agent's offer about that light had been learnt).
_REPLY = re.compile(r"^(?:yes|yeah|yep|yup|ya|aye|ok|okay|sure|please|go ahead|do it|do that|go on|right|correct|"
                    r"absolutely|definitely|of course|fine|alright|all right|oui|ouais|d accord|vas y|bien sur)\b")
#: Words that lean on what was said before ("increase the brightness", "turn it up"): learnt only when the phrase
#: also names one of the lights or their room.
_CONTEXT = re.compile(r"\b(it|them|that|those|this|these|again|same|too|more|less|brightness|brighter|dimmer|"
                      r"darker|lighter|up|down)\b")


def reply_like(text: Any) -> bool:
    return bool(_REPLY.match(normalise(text)))


def learnable(text: Any, names: Iterable[str] = ()) -> bool:
    """A phrase that says what to do by itself: not a reply, and not leaning on the conversation unless it names
    one of the lights (or their room) it was used for."""
    s = normalise(text)
    if not s or reply_like(s):
        return False
    if not _CONTEXT.search(s):
        return True
    words = set(s.split())
    named = {w for n in names for w in normalise(n).split() if len(w) >= 3 and not w.isdigit()}
    return bool(words & named)


def homeish(text: Any) -> bool:
    return bool(_HOMEISH.search(normalise(text)))


# ── asking before learning (1 Dec: learning must be explicit) ─────────────────────────

#: A clear yes or no to "Want me to remember …?". Anything else is not an answer to it.
_YES = re.compile(r"^(?:yes|yeah|yep|yup|ya|aye|ok|okay|sure|sure thing|go on|go ahead|do it|do that|please|"
                  r"yes please|yes do|yes go on|yes sure|ok sure|okay sure|of course|absolutely|definitely|"
                  r"remember it|remember that|oui|ouais|d accord|vas y|bien sur|oui vas y|oui bien sur)"
                  r"(?: please| thanks| thank you| merci| s il te plait| stp)?$")
_NO = re.compile(r"^(?:no|nope|nah|no thanks|no thank you|no dont|dont|do not|dont bother|no need|not now|"
                 r"no its fine|no its ok|no its okay|non|non merci|pas besoin|pas la peine|laisse tomber)$")


def answer_to_offer(text: Any) -> str:
    """``"yes"``, ``"no"`` or ``""`` (not a clear answer: the suggestion is dropped and the agent answers)."""
    t = plain(text).lower().replace("’", "'")
    t = re.sub(r"(\w)'(\w)", r"\1\2", t)                  # don't -> dont, but s'il -> sil
    t = t.replace("sil te plait", "s il te plait")
    t = " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())
    if _YES.match(t):
        return "yes"
    if _NO.match(t):
        return "no"
    return ""


def offer_question(phrase: str, targets_text: str, lang: str = "en", doing: str = "") -> str:
    """The one short question that ends the agent's reply when its words could become a quick command.
    ``doing``: what it does, said as a verb ("add milk to the shopping list"), instead of the lights' names."""
    p = " ".join(str(phrase).split()).rstrip(".!?")
    if doing:
        return f"Je retiens « {p} » pour {doing} ?" if lang == "fr" else f"Want me to remember “{p}” to {doing}?"
    if lang == "fr":
        return f"Je retiens « {p} » pour {targets_text} ?"
    return f"Want me to remember “{p}” for the {targets_text}?"


def offer_answer(said: str, phrase: str, lang: str = "en") -> str:
    p = " ".join(str(phrase).split()).rstrip(".!?")
    if said == "yes":
        return f"C'est noté : « {p} » le fera désormais." if lang == "fr" else \
            f"Got it — “{p}” will do that from now on."
    return "D'accord, je ne le retiens pas." if lang == "fr" else "Okay, I won't."


def lev1(a: str, b: str) -> bool:
    """At most one letter different (changed, added or dropped)."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    if len(a) > len(b):
        a, b = b, a
    for i in range(len(b)):
        if b[:i] + b[i + 1:] == a:
            return True
    return False


def _close(words: Sequence[str], key: Sequence[str]) -> bool:
    """Same words, a light typo allowed in each long word ("kitchn", "bedrom")."""
    return len(words) == len(key) and all(w == k or (len(w) >= 5 and len(k) >= 5 and lev1(w, k))
                                          for w, k in zip(words, key))


#: Short words never taken as the start of a name (Catalogue._clipped).
_NOT_CLIPPED = {"the", "and", "all", "off", "out", "for", "its", "his", "her", "our", "you", "too", "now", "set", "one",
                "two", "bit", "way", "too", "yes", "not", "any", "can", "get", "got", "put", "lit", "low", "max", "min",
                "dim", "half", "full", "please", "thanks", "back", "again", "also", "tout", "les", "des", "une", "pas"}


def _sounds(word: str) -> str:
    """A word as it sounds, roughly: a hard "c" as "k" ("balk" is how "balc…" is heard), "ph" as "f"."""
    w = word.replace("ph", "f").replace("ck", "k")
    return re.sub(r"c(?![eiy])", "k", w)


def _meaning(words: Iterable[str]) -> Tuple[str, ...]:
    return tuple(w for w in words if w not in GENERIC)


def _test_on(sid: str) -> bool:
    """A speaker test's switch (gateway/speaker_tests.py); off when the registry cannot be read (loaded by path)."""
    try:
        from gateway import speaker_tests
        return speaker_tests.on(sid)
    except Exception:
        return False


# ── names by sound (7 Dec, speaker test names_by_sound) ─────────────────────────────────────────────

#: Fewer letters than this (all the heard name's words together) are never matched by sound ("hal" stays the agent's).
SOUND_MIN = 4
#: Words that are never a name heard by sound: what is done, not to what.
_NOT_SOUNDED = {"on", "off", "of", "turn", "switch", "toggle", "flip", "put", "set", "make", "dim", "brighten", "kill",
                "everything", "everywhere", "all", "half", "full", "max", "percent", "brightness", "brighter", "dimmer",
                "scene", "mode", "please", "thanks", "and", "then", "not", "dont", "never", "what", "is", "are", "the",
                "this", "that", "there", "here", "it", "them"}
_SOUND_STEPS = ((r"^kn", "n"), (r"^wr", "r"), (r"^ps", "s"), (r"^x", "s"), (r"x", "ks"), (r"tch", "x"), (r"sch", "sk"),
                (r"ph", "f"), (r"ck", "k"), (r"sh", "x"), (r"ch", "x"), (r"th", "0"), (r"wh", "w"), (r"qu", "kw"),
                (r"dg", "j"), (r"c(?=[eiy])", "s"), (r"c", "k"), (r"q", "k"), (r"g(?=[eiy])", "j"), (r"z", "s"))
_VOICED = str.maketrans({"d": "t", "b": "p", "g": "k", "v": "f"})


def sound_key(text: Any) -> str:
    """A word (or words, run together: "so ho" is "soho") as it sounds, roughly: the same key for "Sovo" and "Soho",
    "balkony" and "Balcony", "kitchin" and "Kitchen", "reads" and "Read"; another for "server", and for "hall" and
    "wall" (the first letter is kept). Every vowel is one mark, ``a``; a run of them is one; ``h``, ``w`` and a ``v``
    between vowels are not heard; a silent ``e`` at the end and a plural ``s`` go; ``d``/``t``, ``b``/``p``,
    ``g``/``k`` and ``v``/``f`` are one sound after the first letter. Pure, no dictionary."""
    w = re.sub(r"[^a-z]", "", plain(text).lower())
    if len(w) >= 4 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]                                      # "reads": Read
    for pat, rep in _SOUND_STEPS:
        w = re.sub(pat, rep, w)
    if len(w) >= 4 and w.endswith("e") and w[-2] not in "aeiouy":
        w = w[:-1]                                      # "lounge" as "lounj", after its soft g
    if not w:
        return ""
    w = re.sub(r"(?<=[aeiouy])v(?=[aeiouy])", "", w)     # "Sovo": the v between two vowels is how "h" was heard
    first, rest = w[0], w[1:]
    rest = re.sub(r"[hw]", "", rest).translate(_VOICED)
    out = ("a" if first in "aeiouy" else first) + re.sub(r"[aeiouy]", "a", rest)
    return re.sub(r"(.)\1+", r"\1", out)


def sounds_like_name(heard: Sequence[str], name: Sequence[str]) -> bool:
    """``heard`` (the name part's words) sounds like ``name``'s words: their keys, run together, are the same."""
    said = "".join(heard)
    if len(said) < SOUND_MIN or any(w in _NOT_SOUNDED for w in heard) or not name:
        return False
    return sound_key(said) == sound_key("".join(name))


# ── the wake word in front of words to learn (7 Dec: "Hey Finn, turn on the kitchen" was learnt with the name) ─────

#: The speaker's own wake words, whatever the agents are called.
WAKE_WORDS = ("alexa", "hey jarvis", "ok nabu", "okay nabu", "hey nabu", "hey mycroft")
_WAKE_GREETING = r"(?:hey|hay|hi|hiya|hello|ok|okay|oi)"


def strip_wake(text: Any, names: Iterable[str] = ()) -> str:
    """``text`` without a wake word or an agent's name at its very start ("Alexa, …", "Hey Finn, turn on the kitchen"
    -> "turn on the kitchen"), nor a greeting and one word set off by a comma ("Hey Finn, …"). Unchanged otherwise."""
    t = " ".join(str(text or "").split())
    cands = sorted({" ".join(str(n).split()) for n in (*names, *WAKE_WORDS) if str(n or "").strip()}, key=len, reverse=True)
    for n in cands:
        words = r"\W+".join(re.escape(w) for w in n.split())
        cut = re.sub(rf"^\W*(?:{_WAKE_GREETING}\W+)?{words}\b[\s,.!?:;-]*", "", t, count=1, flags=re.I)
        if cut != t:
            return cut.strip() or t
    m = re.match(rf"^\W*{_WAKE_GREETING}\W+[^\W\d_]+\s*[,!.:;]+\s*", t, flags=re.I)
    if m and t[m.end():].strip():
        return t[m.end():].strip()
    return t


#: Words that change a light by a step from where it is ("turn up the kitchen"): never learnt as a fixed level (7 Dec:
#: "turn up kitchen" was learnt as 50%).
_RELATIVE = re.compile(r"\b(up|down|brighter|dimmer|darker|lighter|increase|decrease|raise|lower|more|less|bit|"
                       r"little|plus|moins)\b")


def relative(text: Any) -> bool:
    return bool(_RELATIVE.search(normalise(text)))


#: A question, by its first words (after the polite ones are gone): "is the kitchen on", "what is Soho". "Can I have
#: …" and "could you …" are requests.
_ASKS = re.compile(r"^(?:what|whats|which|who|whos|whose|why|how|hows|when|where|wheres|is|isnt|are|arent|was|wasnt|"
                   r"were|do|does|did|didnt|doesnt|has|hasnt|have you|have i|had|am i|est ce|quest ce|quel|quelle|"
                   r"(?:can|could|will|would|should|shall|may|might) (?!i\b|you\b|u\b|we\b))\b")
#: Words that turn a request around ("don't", "not", "never"), or say to leave it as it is.
_NEGATED = re.compile(r"\b(?:dont|do not|doesnt|not|never|no|nothing|none|without|cant|cannot|wont|shouldnt|neither|nor|"
                      r"isnt|arent|wasnt|leave|keep|pas|jamais|rien|ne)\b")
_FILLER_WORDS = {"so", "um", "umm", "uh", "uhh", "uhm", "erm", "er", "hmm", "hm", "mm", "okay", "ok", "right", "yeah",
                 "well", "oh", "ah", "huh", "alright", "like", "just", "the", "a", "and", "please", "now"}


def asks(text: Any) -> bool:
    """A question: by its first words, or a "?" at the end of words that do not start as a request ("Can I have the
    balcony light?" is one; "the kitchen on?" is a question)."""
    s = normalise(text)
    if _ASKS.match(s):
        return True
    return str(text or "").rstrip().endswith("?") and not re.match(
        r"^(?:turn|switch|put|set|make|dim|brighten|kill|toggle|start|activate|can|could|would|will|may|please|i|id|"
        r"give|let|lets|allume|eteins|mets)\b", s)


def negated(text: Any) -> bool:
    return bool(_NEGATED.search(normalise(text)))


def _name_words(names: Iterable[str]) -> List[str]:
    return [w for n in names for w in normalise(n).split() if len(w) >= 3 and w not in GENERIC and w not in _NOT_SOUNDED]


def shares_a_name(words: Sequence[str], names: Iterable[str]) -> bool:
    """One of ``words`` is one of the names' words, sounds like one (:func:`sound_key`), or is the start of how one
    sounds ("balk": Balcony)."""
    known = _name_words(names)
    for w in words:
        if len(w) < 3 or w in _NOT_SOUNDED or w in GENERIC:
            continue
        wk = sound_key(w)
        for n in known:
            nk = sound_key(n)
            if w == n or (len(w) >= SOUND_MIN and wk == nk) or (len(wk) >= 3 and nk.startswith(wk)):
                return True
    return False


def retry_learnable(failed: Any, done: Any, action: str, names: Iterable[str]) -> bool:
    """Speaker test ``learn_from_retries`` (7 Dec): may the words that failed (``failed``, the wake word already off)
    become another wording of what was then done at once (``done``, ``action``: on, off, brightness, scene; ``names``:
    what it switched, and their rooms)? Never a single word, a filler, a wake word alone, a question, a reply, an undo,
    words with "not" or "don't", more than one request, a step ("turn up"), nor words that say the other way ("off"
    for something turned on). Only when they share a name with what was done, or sound like the words that did it."""
    raw = " ".join(str(failed or "").split())
    if strip_wake(raw) != raw:
        return False                                  # the wake word is the caller's to take off: never kept in one
    s = normalise(raw)
    words = s.split()
    if len(words) < 2 or len(words) > MAX_WORDS or all(w in _FILLER_WORDS for w in words):
        return False
    if reply_like(s) or answer_to_offer(raw) or undo_kind(raw)[0] or asks(raw) or negated(raw) or relative(raw):
        return False
    if re.search(r"\b(and|then|also|remind|reminder|tomorrow|tonight|when|if|after|before|until|minutes?|hours?|"
                 r"seconds?|timer|alarm|every|schedule)\b", s):
        return False
    said = set(words)
    if action == "off" and said & {"on", "allume", "allumer"}:
        return False
    if action in ("on", "brightness", "scene") and said & {"off", "of", "eteins", "eteindre", "kill", "out"}:
        return False
    if shares_a_name(words, names):
        return True
    d = normalise(done).split()
    return len("".join(words)) >= SOUND_MIN and sound_key("".join(words)) == sound_key("".join(d))


# ── the house, as the matcher sees it ────────────────────────────────────────────────────────

@dataclass
class Target:
    id: str
    name: str
    kind: str                       # "room" (a room or zone) or "light"
    lights: List[str]               # the single lights it switches


@dataclass
class Scene:
    id: str
    name: str                       # its own name ("Relax"), as the house names it
    room: str                       # the room it is for ("Living Room"), or ""


@dataclass
class Catalogue:
    """The house service's ``fast_index`` for one agent, plus the household's words for things."""
    lights: Dict[str, Dict[str, Any]]
    targets: List[Target]
    keys: Dict[Tuple[str, ...], List[int]] = field(default_factory=dict)
    scenes: List[Scene] = field(default_factory=list)
    speaker_room: str = ""          # the room of the speaker that heard it, when the house knows it
    by_sound: int = 0               # names found by how they sound so far (7 Dec): match() tells its own apart

    @classmethod
    def build(cls, index: Mapping[str, Any], words: Sequence[Mapping[str, Any]] = ()) -> "Catalogue":
        lights = {}
        for l in index.get("lights") or []:
            eid = str(l.get("id") or "")
            if eid.split(".", 1)[0] in SAFE_DOMAINS:
                lights[eid] = dict(l)
        # The ticked switches and plugs (4 Dec): single things with a name, in no room's lights.
        for sw in index.get("switches") or []:
            eid = str(sw.get("id") or "") if isinstance(sw, Mapping) else ""
            if eid.startswith("switch."):
                lights[eid] = dict(sw)
        targets: List[Target] = []
        for r in index.get("rooms") or []:
            members = [m for m in r.get("lights") or [] if m in lights]
            if members:
                targets.append(Target(str(r["id"]), str(r.get("name") or r["id"]), "room", members))
        for eid, l in lights.items():
            targets.append(Target(eid, str(l.get("name") or eid), "light", [eid]))
        scenes = [Scene(str(x["id"]), str(x.get("name") or x["id"]), str(x.get("room") or ""))
                  for x in index.get("scenes") or [] if isinstance(x, Mapping) and str(x.get("id") or "").startswith("scene.")]
        cat = cls(lights, targets, scenes=scenes, speaker_room=str(index.get("speaker_room") or ""))
        for i, t in enumerate(targets):
            for form in cat._forms(t):
                cat.keys.setdefault(form, [])
                if i not in cat.keys[form]:
                    cat.keys[form].append(i)
        # The household's own words: a word whose note names one light or room exactly ("Big lamp": "Lounge floor").
        for w in words or ():
            note = _meaning(normalise(w.get("note") or "").split())
            word = _meaning(normalise(w.get("word") or "").split())
            if not note or not word:
                continue
            hits = [i for i in cat.keys.get(note, [])]
            if len({targets[i].id for i in hits}) == 1:
                cat.keys.setdefault(word, [])
                if hits[0] not in cat.keys[word]:
                    cat.keys[word].append(hits[0])
        return cat

    @staticmethod
    def _forms(t: Target) -> List[Tuple[str, ...]]:
        out = [_meaning(normalise(t.name).split())]
        if t.kind == "light":
            out.append(_meaning(normalise(t.id.split(".", 1)[1].replace("_", " ")).split()))
        return [f for f in out if f]

    def room_of(self, eid: str) -> str:
        return str((self.lights.get(eid) or {}).get("room") or "")

    def find(self, phrase: str) -> Tuple[List[Target], float]:
        """The light(s) or room a phrase names: ``([target], confidence)``; ``([], 0)`` when unknown or
        when it could be more than one thing."""
        words = _meaning(phrase.split())
        if not words:
            return [], 0.0
        if " ".join(words) in ALL_WORDS or phrase in ALL_WORDS:
            return self.everything(), 1.0
        exact = self._pick(self.keys.get(words, []))
        if exact is not None:
            return ([exact], 1.0) if exact else ([], 0.0)
        fuzzy = [i for k, idx in self.keys.items() if _close(words, k) for i in idx]
        pick = self._pick(fuzzy)
        if pick:
            return [pick], 0.9
        if fuzzy:
            return [], 0.0
        subset = [i for k, idx in self.keys.items() if set(words) <= set(k) and len(words) < len(k) for i in idx]
        pick = self._pick(subset)
        if pick:
            return [pick], 0.85
        if subset:
            return [], 0.0
        clipped = self._clipped(words)
        if clipped:
            return [clipped], 0.85
        sounded = self._sounded(words)
        if sounded:
            self.by_sound += 1                       # match() says so: its record's "sounds_like" (7 Dec)
            return [sounded], 0.85
        return [], 0.0

    def _sounded(self, words: Tuple[str, ...]) -> Optional[Any]:
        """A name heard by how it sounds (speaker test ``names_by_sound``, 7 Dec): the words' :func:`sound_key` is
        that of exactly one room's, light's or switch's name ("balkony": Balcony, "so ho": Soho). Never when two
        names share the key, never for fewer than :data:`SOUND_MIN` letters, never for the action words."""
        if not _test_on("names_by_sound"):
            return None
        hits = [i for k, idx in self.keys.items() if k != words and sounds_like_name(words, k) for i in idx]
        pick = self._pick(hits)
        return pick or None

    def _clipped(self, words: Tuple[str, ...]) -> Optional[Any]:
        """A name with its end cut off, or said as a plural (speaker test ``clipped_names``, 7 Dec: "Turn off Balk."
        for the balcony went to the agent, which failed). The last word is the start (3 letters or more) of the
        last word of exactly one name (4 letters or more), the others the same ("balk": Balcony, "kitch": Kitchen); or a name with an
        "s" on the end ("reads": Read). Two names starting the same way: nothing."""
        try:
            from gateway import speaker_tests
            if not speaker_tests.on("clipped_names"):
                return None
        except Exception:
            return None
        last = words[-1]
        if last in _NOT_CLIPPED:
            return None
        if len(last) >= 4 and last.endswith("s"):
            plural = self._pick(self.keys.get(words[:-1] + (last[:-1],), []))
            if plural:
                return plural
        if len(last) < 4:                # "hal" is never guessed (tests/unit/test_fast_home.py)
            return None
        heard = _sounds(last)
        hits = [i for k, idx in self.keys.items() if len(k) == len(words) and k[:-1] == words[:-1]
                and k[-1] != last and _sounds(k[-1]).startswith(heard) for i in idx]
        pick = self._pick(hits)
        return pick or None

    def _pick(self, idx: List[int]) -> Optional[Any]:
        """One target from candidates: None when there are none, False when ambiguous. A room beats its own
        single light of the same name ("Bathroom")."""
        found = {self.targets[i].id: self.targets[i] for i in idx}
        if not found:
            return None
        if len(found) == 1:
            return next(iter(found.values()))
        rooms = [t for t in found.values() if t.kind == "room"]
        if len(rooms) == 1 and all(t.kind == "room" or set(t.lights) <= set(rooms[0].lights) for t in found.values()):
            return rooms[0]
        return False

    def everything(self) -> List[Target]:
        """Every light (never a switch or a fan): the rooms, then the lights in none."""
        rooms = [t for t in self.targets if t.kind == "room" and all(l.startswith("light.") for l in t.lights)]
        covered = {l for r in rooms for l in r.lights}
        return rooms + [t for t in self.targets if t.kind == "light" and t.id.startswith("light.") and t.id not in covered]

    def in_room(self, what: str, room: Target) -> Optional[Target]:
        """'the lamp in the lounge': the one light in that room whose name has these words."""
        said = what.split()
        words = set(_meaning(said))
        if not words:
            if "lamp" in said and len(room.lights) > 1:       # "the lamp in the lounge": its one lamp
                lamps = [t for t in self.targets if t.kind == "light" and t.id in room.lights
                         and re.search(r"\blamp\b", normalise(t.name))]
                return lamps[0] if len(lamps) == 1 else None
            if ("light" in said or "lamp" in said) and len(room.lights) > 1:
                return None                                   # one light, of several: which?
            return room
        hits = [self.targets[i] for i, t in enumerate(self.targets) if t.kind == "light" and t.id in room.lights
                and (words <= set(_meaning(normalise(t.name).split())) or
                     words <= set(_meaning(normalise(t.id.split(".", 1)[1].replace("_", " ")).split())))]
        return hits[0] if len(hits) == 1 else None


#: 7 Dec, speaker test misheard_context: at most this many of the house's names go with a spoken request to the agent.
NAMES_CAP = 60


def house_names(cat: Catalogue, cap: int = NAMES_CAP) -> Dict[str, List[str]]:
    """The house's names as Logos matches against them, for the agent (speaker test ``misheard_context``, 7 Dec):
    ``{"rooms", "scenes", "switches", "lights"}``, each name once (any case), rooms first and the lights last (there are
    the most of them), ``cap`` names at most in all. A kind with none is left out."""
    rooms = [t.name for t in cat.targets if t.kind == "room"]
    lights = [t.name for t in cat.targets if t.kind == "light" and not t.id.startswith("switch.")]
    switches = [t.name for t in cat.targets if t.kind == "light" and t.id.startswith("switch.")]
    scenes = [sc.name for sc in cat.scenes]
    seen: set = set()
    out: Dict[str, List[str]] = {}
    left = max(0, int(cap))
    for kind, names in (("rooms", rooms), ("scenes", scenes), ("switches", switches), ("lights", lights)):
        keep = []
        for n in names:
            n = " ".join(str(n or "").split())
            if not n or n.lower() in seen or left <= 0:
                continue
            seen.add(n.lower())
            keep.append(n)
            left -= 1
        if keep:
            out[kind] = keep
    return out


# ── the matcher ──────────────────────────────────────────────────────────────────────────────

@dataclass
class Match:
    action: str                      # on, off, toggle, brightness, query
    targets: List[Target]
    confidence: float
    brightness: Optional[int] = None  # 1-100 for "brightness"
    step: int = 0                     # +25 brighter, -25 dimmer (worked out from the lights' state)
    source: str = "grammar"          # grammar, learned, corrected
    key: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)   # a learnt call's kelvin/colour, replayed as it was
    how: str = ""                    # 7 Dec: "sounds_like" (a name by sound), "meaning" (gateway/meaning.py), else ""

    @property
    def entities(self) -> List[str]:
        return [t.id for t in self.targets]

    def as_dict(self) -> Dict[str, Any]:
        return {"action": self.action, "entities": self.entities, "confidence": self.confidence,
                **({"brightness": self.brightness} if self.brightness is not None else {}),
                **({"step": self.step} if self.step else {})}


_ONOFF = r"(?P<v>on|off)"
_X = r"(?P<x>.+?)"
_GRAMMAR: List[Tuple[str, "re.Pattern[str]"]] = [(k, re.compile(p)) for k, p in [
    ("query", rf"^(?:is|are) (?:there )?(?:any )?{_X} (?P<v>on|off|still on|still off)$"),
    ("query", r"^(?:are|is) (?:there )?(?:any )?(?:the )?(?:lights?|lamps?) (?P<v>on) (?P<x>(?:in|upstairs|downstairs) .+)$"),
    ("onoff", rf"^(?:turn|switch|put|flip|shut|power) {_ONOFF} {_X}$"),
    ("onoff", rf"^(?:turn|switch|put|flip|shut|power) {_X} {_ONOFF}$"),
    ("onoff", rf"^(?:turn |switch |put )?{_X} {_ONOFF} (?P<rest>in .+|everywhere)$"),
    ("onoff", rf"^{_X} {_ONOFF}$"),
    ("on", rf"^(?:allume|allumer|allumez|rallume) {_X}$"),
    ("off", rf"^(?:eteins|eteint|eteindre|eteignez|coupe|coupez) {_X}$"),
    ("off", rf"^(?:kill) {_X}$"),
    ("toggle", rf"^(?:toggle|flip) {_X}$"),
    ("dim", rf"^(?:dim|lower) {_X} (?:to|at) (?P<n>[a-z0-9 ]+?)(?: percent)?$"),
    ("dim", rf"^(?:dim|lower) {_X}$"),
    ("bright", rf"^(?:brighten|raise) {_X}$"),
    # "Turn on kitchen to a hundred percent." (7 Dec): went to the agent, which did not do it.
    ("set", rf"^(?:(?:set|turn|put|make|change|switch)(?: on)? )?{_X} (?:to|at) (?P<n>[a-z0-9 ]+?) percent(?: brightness)?$"),
    ("set", rf"^(?:(?:set|turn|put|make|change|switch)(?: on)? )?{_X} (?:to|at) (?P<n>half|full|max|maximum|minimum|min)(?: brightness)?$"),
    ("set", rf"^(?:set |put |turn )?{_X} (?:to |at )?(?P<n>half|full|max|maximum) brightness$"),
    ("set", rf"^(?:set |put )?{_X} (?:to |at )?(?P<n>[0-9]{{1,3}}) percent$"),
    ("set", rf"^(?:mets |met )?{_X} a (?P<n>[a-z0-9 ]+?) percent$"),
    ("step", rf"^(?:make|turn|set|get)? ?{_X} (?P<d>brighter|dimmer|darker|lighter|up|down)$"),
    # "Turn up kitchen." (7 Dec): had been learnt as a fixed 50%, which dimmed a brighter kitchen.
    ("step", rf"^(?:turn|bring|put) (?P<d>up|down) {_X}$"),
]]


def _number(raw: str) -> Optional[int]:
    raw = raw.strip()
    named = {"half": 50, "full": 100, "max": 100, "maximum": 100, "min": LOWEST, "minimum": LOWEST}
    if raw in named:
        return named[raw]
    if raw.isdigit():
        n = int(raw)
        return n if 0 <= n <= 100 else None
    return _NUMBERS.get(raw)


def targets_of(phrase: str, cat: Catalogue) -> Tuple[List[Target], float]:
    """All the targets a phrase names ("kitchen and hall", "lights in the kitchen", "the big lamp"), or
    ``([], 0)`` when any part is unknown or could be more than one thing."""
    phrase = phrase.strip()
    if phrase in ALL_WORDS:
        return cat.everything(), 1.0
    phrase = re.sub(r"^(?:all (?:of )?the|all|both|every|the|my|our)\s+", "", phrase)
    phrase = re.sub(r"\s+(?:dans|in) (?:la |le |les |l )?", " in ", " " + phrase).strip()
    if not phrase:
        return [], 0.0
    if phrase in ALL_WORDS:
        return cat.everything(), 1.0
    parts = [p.strip() for p in re.split(r"\s+(?:and|et|plus)\s+|\s*,\s*", phrase) if p.strip()]
    out: List[Target] = []
    conf = 1.0
    for part in parts:
        part = re.sub(r"^(?:the|my|our|a|an|le|la|les|l)\s+", "", part)
        got, c = [], 0.0
        inside = re.match(r"^(?P<what>.*?)\s*\bin\s+(?P<where>.+)$", part)
        if inside:
            what, where = inside.group("what"), re.sub(r"^(?:the|my|our)\s+", "", inside.group("where").strip())
            rooms, c = cat.find(where)
            if len(rooms) == 1 and rooms[0].kind == "room":
                one = cat.in_room(what.strip(), rooms[0])
                got = [one] if one is not None else []
        elif part in ("everywhere", "everything", "all"):
            got, c = cat.everything(), 1.0
        else:
            got, c = cat.find(part)
        if not got:
            return [], 0.0
        out += [t for t in got if t.id not in {o.id for o in out}]
        conf = min(conf, c)
    return out, conf


# 7 Dec: right after the wake word the start of "turn" is often clipped and the speech-to-text writes something else
# ("Time on balcony", "Sun on balcony", "Sound on the balcony", "Tunnel balcony", "Turn of kitchen"). One unclear
# word before on/off is read as "turn", unless it is a word that changes the meaning; the rest must still name a
# light or room exactly (match() checks), so anything else goes to the agent as before.
_KEEPS_MEANING = {"what", "whats", "which", "who", "why", "how", "when", "where", "is", "are", "was", "were", "do",
                  "does", "did", "dont", "don't", "not", "no", "never", "leave", "keep", "left", "stay", "stays",
                  "still", "if", "can", "could", "should", "would", "will", "wont", "put", "come", "go", "get", "got",
                  "anything", "something", "nothing", "everything", "music", "play", "tv", "telly", "radio"}
_ONE_WORD_ON_OFF = re.compile(r"^(?P<w>[a-z']+) (?P<v>on|off|of) (?P<rest>.+)$")
_MERGED_TURN_ON = re.compile(r"^(?:tunnel|turnon|turn-on|tune in|tunin) (?P<rest>.+)$")


def heard_as_turn(s: str) -> str:
    """``s`` with a clipped or misheard "turn" put right ("of" for "off" only after a real "turn"), or unchanged.
    Speaker test ``turn_guess`` off (7 Dec): unchanged."""
    try:
        from gateway import speaker_tests
        if not speaker_tests.on("turn_guess"):
            return s
    except Exception:
        pass
    m = _MERGED_TURN_ON.match(s)
    if m:
        return "turn on " + m.group("rest")
    m = _ONE_WORD_ON_OFF.match(s)
    if not m or m.group("w") in _KEEPS_MEANING:
        return s
    if m.group("v") == "of":
        return f"turn off {m.group('rest')}" if m.group("w") == "turn" else s       # one guess, never two
    return f"turn {m.group('v')} {m.group('rest')}"


def match(text: Any, cat: Catalogue) -> Optional[Match]:
    """A confident, unambiguous quick command, or None (then the agent handles it, untouched)."""
    s = heard_as_turn(normalise(text))
    if not s or len(s.split()) > MAX_WORDS:
        return None
    for kind, pat in _GRAMMAR:
        m = pat.match(s)
        if not m:
            continue
        x = m.group("x")
        if "rest" in m.groupdict() and m.group("rest"):
            x = f"{x} {m.group('rest')}"
        sounded = cat.by_sound
        targets, conf = targets_of(x, cat)
        if not targets or conf < CONFIDENT:
            continue
        found = Match("on", targets, conf, key=skeleton(s), how="sounds_like" if cat.by_sound > sounded else "")
        if kind == "query":
            found.action = "query"
            found.extra["asked"] = "off" if m.group("v").endswith("off") else "on"
        elif kind == "onoff":
            found.action = m.group("v")
        elif kind in ("on", "off", "toggle"):
            found.action = kind
        elif kind == "dim":
            n = _number(m.groupdict().get("n") or "") if m.groupdict().get("n") else DIM_TO
            if n is None:
                continue
            found.action, found.brightness = ("off", None) if n == 0 else ("brightness", n)
        elif kind == "bright":
            found.action, found.step = "brightness", STEP
        elif kind == "set":
            n = _number(m.group("n"))
            if n is None:
                continue
            found.action, found.brightness = ("off", None) if n == 0 else ("brightness", n)
        elif kind == "step":
            found.action, found.step = "brightness", STEP if m.group("d") in ("brighter", "lighter", "up") else -STEP
        return found
    return None


def quick_ok(m: Match) -> bool:
    """Whether a match is something a quick command does: lights (anything a light takes), and the ticked switches
    and plugs on, off or toggled. A question about a plug is not (its ``asked`` is in ``extra``: the agent answers it),
    nor a brightness or a colour for a switch, nor any other device."""
    ids = [l for t in m.targets for l in t.lights]
    if not ids or all(i.startswith("light.") for i in ids):
        return bool(ids)
    return (all(i.startswith(("light.", "switch.")) for i in ids)
            and m.action in ("on", "off", "toggle", "query") and not m.extra)


def step_to(match_: Match, cat: Catalogue) -> int:
    """Brighter/dimmer as a percentage, from how bright the lights are now (an off light counts as 0)."""
    levels = [int((cat.lights.get(l) or {}).get("brightness") or 0) if (cat.lights.get(l) or {}).get("state") == "on"
              else 0 for t in match_.targets for l in t.lights]
    now = round(sum(levels) / len(levels)) if levels else 0
    return max(LOWEST, min(100, now + match_.step))


# ── scenes (3 Dec): "turn on Relax", "set the living room to Relax", "mets la scène Détente" ─────────────

#: Little words dropped when a scene's or a room's name is compared.
_ARTICLES = {"the", "a", "an", "my", "our", "le", "la", "les", "l", "du", "de", "des", "au", "aux", "d"}
_S_X = r"(?:the |la |le |l )?(?P<x>.+?)"
_S_R = r"(?:the |la |le |les |l )?(?P<r>.+?)"
#: The shapes a scene request takes: ``x`` the scene (maybe with its room, "living room relax"), ``r`` a room said
#: apart from it. Only the whole sentence; a scene name that is not one of the house's matches nothing.
_SCENE_GRAMMAR = [re.compile(p) for p in [
    rf"^(?:set|put|switch|turn|change|make) {_S_R}(?: lights?)? (?:to|into) {_S_X}(?: scene| mode)?$",
    rf"^(?:turn on|switch on|put on|activate|start|apply|recall|enable|switch to|change to|go to|set) (?:the )?"
    rf"(?:scene )?{_S_X}(?: scene)?(?: (?:in|for) {_S_R})?$",
    rf"^{_S_X}(?: scene)? (?:in|for) {_S_R}$",
    rf"^{_S_X} scene(?: on)?$",
    rf"^(?:mets|met|mettre|passe|passer) {_S_R} (?:en|sur) (?:mode |scene |ambiance )?(?P<x>.+?)$",
    rf"^(?:mets|met|mettre|active|activer|lance|lancer|allume|allumer|demarre|applique) (?:la |l )?"
    rf"(?:scene |ambiance |lambiance )(?P<x>.+?)(?: (?:dans|au|a|pour) {_S_R})?$",
    rf"^(?:active|activer|lance|lancer|applique) {_S_X}(?: (?:dans|au|a|pour) {_S_R})?$",
    rf"^(?:la )?(?:scene|ambiance) (?P<x>.+?)(?: (?:dans|au|a|pour) {_S_R})?$",
]]


def _bare(phrase: str) -> Tuple[str, ...]:
    return tuple(w for w in normalise(phrase).split() if w not in _ARTICLES)


def same_name(said: Sequence[str], name: Sequence[str]) -> bool:
    """The same words, a light typo allowed in each long word; "living" is not "living room"."""
    return bool(said) and _close(list(said), list(name))


def room_is(said: str, room: str) -> bool:
    """A room said ("the living room", "salon") is this room."""
    a, b = _bare(said), _bare(room)
    return same_name(a, b) or (len(a) + 1 == len(b) and b[-1] in ("room", "piece") and same_name(a, b[:-1]))


@dataclass
class SceneMatch:
    """A scene asked for: every scene of that name (several rooms may have it), the room said if one was."""
    scenes: List[Scene]
    room: str = ""
    key: str = ""
    how: str = ""                   # 7 Dec: "sounds_like" when its name was heard by how it sounds


def _scenes_by_sound(words: Tuple[str, ...], cat: Catalogue, room: str = "") -> List[Scene]:
    """Speaker test ``names_by_sound`` (7 Dec): the scenes whose name sounds like ``words`` ("Sovo": Soho); none when
    two different names share the sound (the same name in two rooms is one name)."""
    if not _test_on("names_by_sound"):
        return []
    hits = [sc for sc in cat.scenes if sounds_like_name(words, _bare(sc.name)) and (not room or room_is(room, sc.room))]
    return hits if len({_bare(sc.name) for sc in hits}) == 1 else []


def _scenes_named(words: Tuple[str, ...], cat: Catalogue, room: str = "", raw: Tuple[str, ...] = ()) -> List[Scene]:
    """Scenes called ``words``, or (no room said) called the end or the start of them with the rest their room
    ("living room relax", the name Hue gives it). ``raw``: the words as heard, for their sound ("so ho": normalised,
    its "so" would go as a polite word)."""
    hits = [sc for sc in cat.scenes if same_name(words, _bare(sc.name)) and (not room or room_is(room, sc.room))]
    if not hits and (raw or words):
        hits = _scenes_by_sound(raw or words, cat, room)
        if hits:
            cat.by_sound += 1
    if hits or room:
        return hits
    for sc in cat.scenes:
        name, where = _bare(sc.name), _bare(sc.room)
        if not where or not name or len(words) <= len(name):
            continue
        if (same_name(words[-len(name):], name) and room_is(" ".join(words[:-len(name)]), sc.room)) or \
                (same_name(words[:len(name)], name) and room_is(" ".join(words[len(name):]), sc.room)):
            hits.append(sc)
    return hits


def match_scene(text: Any, cat: Catalogue) -> Optional[SceneMatch]:
    """A scene of the house, asked for in a whole sentence; None when it is not one (or names a room without it)."""
    s = normalise(text)
    if not s or not cat.scenes or len(s.split()) > MAX_WORDS:
        return None
    for pat in _SCENE_GRAMMAR:
        m = pat.match(s)
        if not m:
            continue
        x = _bare(m.group("x"))
        room = (m.groupdict().get("r") or "").strip()
        if room and not any(room_is(room, sc.room) for sc in cat.scenes):
            continue                                       # "relax in the garden": no such room's scene
        sounded = cat.by_sound
        raw = tuple(w for w in m.group("x").split() if w not in _ARTICLES)
        hits = _scenes_named(x, cat, room, raw) if x else []
        if hits:
            return SceneMatch(hits, room, skeleton(s), "sounds_like" if cat.by_sound > sounded else "")
    return None


def scene_rooms(scenes: Sequence[Scene], lang: str = "en") -> str:
    """"living room or bedroom", "salon ou chambre": the rooms to choose from, as the house names them."""
    rooms = [sc.room.lower() or ("ailleurs" if lang == "fr" else "elsewhere") for sc in scenes]
    joiner = " ou " if lang == "fr" else " or "
    return rooms[0] if len(rooms) == 1 else ", ".join(rooms[:-1]) + joiner + rooms[-1]


def which_room(scenes: Sequence[Scene], lang: str = "en") -> str:
    return (f"Quelle pièce : {scene_rooms(scenes, lang)} ?" if lang == "fr"
            else f"Which room: {scene_rooms(scenes, lang)}?")


_BOTH = re.compile(r"^(?:both|both of them|all|all of them|everywhere|les deux|tous|toutes|partout)$")
_NEITHER = re.compile(r"^(?:no|nope|none|neither|never mind|nevermind|forget it|cancel|leave it|non|aucun|aucune|"
                      r"laisse tomber|rien|annule|pas la peine)$")


def pick_room(text: Any, scenes: Sequence[Scene]) -> Optional[List[Scene]]:
    """The answer to "Which room: living room or bedroom?": the scenes picked, ``[]`` for none of them, None when
    it is not an answer (then the question is dropped and the agent answers)."""
    s = normalise(text)
    s = re.sub(r"^(?:in |dans |au |a )?(?:the |la |le |les |l )?", "", s)
    s = re.sub(r"(?:\s+(?:one|please|lights?|stp|merci))+$", "", s).strip()
    if _BOTH.match(s):
        return list(scenes)
    if _NEITHER.match(s):
        return []
    hits = [sc for sc in scenes if room_is(s, sc.room)]
    return hits if len(hits) == 1 else None


def scene_label(sc: Scene, lang: str = "en") -> str:
    """"Relax in the living room", "Relax, salon"."""
    if not sc.room:
        return sc.name
    return f"{sc.name}, {sc.room.lower()}" if lang == "fr" else f"{sc.name} in the {sc.room.lower()}"


def scene_sentence(scenes: Sequence[Scene], lang: str = "en") -> str:
    said = (" et " if lang == "fr" else " and ").join(scene_label(s, lang) for s in scenes)
    return f"C'est fait : scène {said}." if lang == "fr" else f"Done: {said}."


def scene_entry(scene_id: str, cat: Catalogue, agent: str = "") -> Dict[str, Any]:
    """A command's entry for a scene (Settings: "What it does" › a scene). ValueError when the house has none such."""
    sc = next((x for x in cat.scenes if x.id == scene_id), None)
    if sc is None:
        raise ValueError("That is not a scene this house has.")
    return {"action": "scene", "entities": [sc.id], "names": {sc.id: sc.name}, "room": sc.room,
            "what": scene_label(sc), "does": f"{scene_label(sc)} (scene)", "agent": agent}


# ── undo and corrections ─────────────────────────────────────────────────────────────────────

#: Always an undo of the last quick command (within the window), even after other messages.
_UNDO_EXPLICIT = re.compile(r"^(?:undo(?: that| it| this)?|put (?:it|them|that) back|change (?:it|them|that) back|"
                            r"go back|revert(?: that| it)?|cancel that|annule|annuler|annule ca|"
                            r"remets?(?: (?:ca|les|la|le))?(?: comme (?:avant|c etait))?)$")
#: An undo only straight after the quick command (nothing else said since).
_UNDO_SOFT = re.compile(r"^(?:no|nope|non|wrong|wrong one|wrong light|wrong lights|wrong room|thats wrong|"
                        r"not that|not that one|not that light|not those|not those lights|not that room|"
                        r"pas celle la|pas celui la|pas ca|mauvaise lumiere|mauvaise piece)$")
_CORRECT = re.compile(r"^(?:(?:no|nope|non|wrong)\s+)?(?:not that(?: one| light| room)?\s+|i meant\s+|i mean\s+|i said\s+|"
                      r"je voulais dire\s+|pas (?:celle|celui) la\s+)?(?P<x>.+)$")
_CORRECT_LEAD = re.compile(r"^(?:no|nope|non|wrong|not that|i meant|i mean|i said|je voulais dire|pas celle la|pas celui la)\b")


def undo_kind(text: Any) -> Tuple[str, str]:
    """``("undo", "")`` (explicit), ``("soft", "")`` (no / wrong one), ``("correct", "the lounge")``, or
    ``("", "")`` when it is none of these."""
    s = normalise(text)
    if re.search(r"\b(thanks|thank you|merci|cheers|thats all|c est tout)\b", plain(text).lower().replace("'", " ")):
        return "", ""                                        # "no thanks" closes a conversation, it does not undo
    if _UNDO_EXPLICIT.match(s):
        return "undo", ""
    if _UNDO_SOFT.match(s):
        return "soft", ""
    if _CORRECT_LEAD.match(s) and len(s.split()) <= 8:
        m = _CORRECT.match(s)
        x = (m.group("x") if m else "").strip()
        x = re.sub(r"^(?:no|nope|non)\s+", "", x)
        if x and not _UNDO_SOFT.match(x):
            return "correct", x
    return "", ""


# ── what is said back ────────────────────────────────────────────────────────────────────────

def _label(t: Target) -> str:
    low = t.name.strip().lower()
    if re.search(r"\b(lights?|lamps?|spots?|strip|bulb|fan|switch|plug)\b", low) or not t.id.startswith(("light.", "area.")) \
            and t.kind == "light":
        return low
    if t.kind == "room":
        return f"{low} light" if len(t.lights) == 1 else f"{low} lights"
    return f"{low} light"


def what(targets: Sequence[Target], cat: Optional[Catalogue] = None) -> str:
    if cat is not None and len(targets) > 1 and {t.id for t in targets} == {t.id for t in cat.everything()}:
        return "all the lights"
    labels = [_label(t) for t in targets]
    return labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]


def sentence(m: Match, cat: Catalogue, lang: str = "en", level: Optional[int] = None) -> str:
    """The whole answer: a few words, a full stop, nothing offered after it."""
    t = what(m.targets, cat)
    fr = lang == "fr"
    if m.action == "query":
        lights = [cat.lights.get(l) or {} for x in m.targets for l in x.lights]
        on = [l for l in lights if l.get("state") == "on"]
        if not lights:
            return "Je ne sais pas." if fr else "I can't tell."
        if len(lights) == 1 or (len(m.targets) == 1 and len(m.targets[0].lights) == 1):
            if fr:
                return f"{t.capitalize()} : {'allumé' if on else 'éteint'}."
            b = on[0].get("brightness") if on else None
            return f"The {t} is {'on' + (f' at {b}%' if b else '') if on else 'off'}."
        if fr:
            return f"{t.capitalize()} : {len(on)} sur {len(lights)} allumées."
        if not on:
            return f"The {t} are off."
        if len(on) == len(lights):
            return f"The {t} are on."
        return f"{len(on)} of {len(lights)} {t} are on."
    if m.action == "brightness":
        n = level if level is not None else m.brightness
        return f"C'est fait : {t} à {n} %." if fr else f"Done: {t} at {n}%."
    state = m.action
    if fr:
        return f"C'est fait : {t}, {'allumé' if state == 'on' else 'éteint'}."
    return f"Done: {t} {state}."


def put_back(before: Sequence[Mapping[str, Any]], targets_text: str, lang: str = "en") -> str:
    states = {str(b.get("state")) for b in before}
    how = next(iter(states)) if len(states) == 1 and states <= {"on", "off"} else "as they were"
    if lang == "fr":
        fr = {"on": "allumé", "off": "éteint"}.get(how, "comme avant")
        return f"Remis : {targets_text}, {fr}."
    return f"Put back: {targets_text} {how}."


# ── the library: per household, on this server ──────────────────────────────────────────────

def library_dir(env: Mapping[str, str]) -> Path:
    return Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos") / "fast-home"


#: What makes two learnt phrases the same command: exactly what it does.
_SAME = ("action", "brightness", "kelvin", "color")
#: A wording learnt from a retry (7 Dec, speaker test learn_from_retries): what failed, said again a moment later in
#: words Logos did at once (gateway/fast_home_api.py FastHome.learn_from_retry). At most RETRY_MAX are kept.
RETRY = "retry"
RETRY_MAX = 30
#: The sources of a phrase in the library: replayed from it, forgotten when undone (but "you", typed by hand).
LIBRARY_SOURCES = ("learned", "corrected", "you", RETRY)
HEARD_MAX = 50                   # "Heard but not understood": at most this many different things kept
HEARD_DAYS = 30                  # and each for this long after it was last heard


def _signature(entry: Mapping[str, Any]) -> str:
    """Exactly what an entry does (not who it is for): the same call, the same command."""
    extra = [str(entry.get("list") or ""), [str(i) for i in entry.get("items") or []]] \
        if str(entry.get("action") or "").startswith("list_") else []      # a list command: which list, what items
    return json.dumps([sorted(str(e) for e in entry.get("entities") or [])] +
                      [entry.get(k) if entry.get(k) not in ("", None) else None for k in _SAME] + extra, sort_keys=True)


def command_label(cmd: Mapping[str, Any]) -> Tuple[str, str]:
    """("desk lights", "on, 80%"): what a command switches, and how, for Settings."""
    what_ = str(cmd.get("what") or "")
    if not what_:                                   # an entry from before 3 Dec: its "does" ("desk lights at 80%")
        m = re.match(r"^(.*?) (?:at \d+%|on|off)(?: \(.*\))?$", str(cmd.get("does") or ""))
        what_ = m.group(1) if m else ", ".join((cmd.get("names") or {}).values()) or ", ".join(cmd.get("entities") or [])
    action = cmd.get("action")
    if action == "scene":
        return what_, "scene"
    if action in ("list_add", "list_remove"):
        return what_, "list"
    how = "off" if action == "off" else f"on, {cmd.get('brightness')}%" if action == "brightness" else "on"
    extra = [f"{k} {cmd[k]}" for k in ("kelvin", "color") if cmd.get(k) and action != "off"]
    return what_, ", ".join([how, *extra])


class PhraseProblem(ValueError):
    """A phrase that cannot be added (empty, a reply, already something else): the words say why."""


class Library:
    """``<LOGOS_HOME>/fast-home/<household id>.json`` (0600): whether quick commands are on, the household's
    quick commands, corrections, built-in matches that were undone (blocked after ``BLOCK_AFTER``), and what was
    heard at the speaker that sounded like a light command but was not one. Read and written whole; small.

    A quick command (3 Dec: "commands understand multiple wordings") is one thing done, with the phrases
    that do it: ``commands: {id: {entities, names, action, brightness?, kelvin?, color?, agent, what, does,
    source, at, phrases: {key: {phrase, source, at, used, uses}}}}``. ``agent`` is the agent that learnt it
    (only it replays it, 1 Dec), or "" for one made in Settings (any of the household's agents). The
    phrases are keyed by :func:`skeleton`, as they are looked up. A file from before (version 1: ``phrases: {key:
    entry}``, one phrase each) is read as commands, the phrases that do exactly the same thing for the same agent
    together, under an id that is the same on every read until it is saved."""

    def __init__(self, env: Mapping[str, str], household: str, clock=time.time):
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", household or ""):
            raise ValueError("bad household id")
        self.path = library_dir(env) / f"{household}.json"
        self.clock = clock
        self.data = self._read()
        self._reindex()

    # reading and writing

    def _read(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        # The household's own on/off switch went on 7 Dec (it covered the lights, scenes and undo but not timers, lists
        # or routines, so "off" misled): an old file's "enabled", even false, is dropped and read as on. Settings ›
        # Permissions' Quick commands cell, per agent, is the one off switch.
        data.pop("enabled", None)
        for k in ("commands", "undone", "blocked", "declined", "heard"):
            if not isinstance(data.get(k), dict):
                data[k] = {}
        old = data.pop("phrases", None)
        if isinstance(old, dict):
            self._migrate(data["commands"], old)
        now = self.clock()
        cutoff = now - KEEP_DAYS * 86400
        for cid, c in list(data["commands"].items()):
            ph = c.get("phrases") if isinstance(c, dict) else None
            if not isinstance(ph, dict):
                del data["commands"][cid]
                continue
            # A phrase the agent taught, unused for KEEP_DAYS, is forgotten; one the household typed is kept.
            c["phrases"] = {k: v for k, v in ph.items() if isinstance(v, dict) and (
                v.get("source") == "you" or float(v.get("used") or v.get("at") or 0) >= cutoff)}
            if not c["phrases"]:
                del data["commands"][cid]
        no_cutoff = now - DECLINE_DAYS * 86400
        data["declined"] = {k: v for k, v in data["declined"].items()
                            if isinstance(v, (int, float)) and float(v) >= no_cutoff}
        heard_cutoff = now - HEARD_DAYS * 86400
        data["heard"] = {k: v for k, v in data["heard"].items()
                         if isinstance(v, dict) and float(v.get("last") or 0) >= heard_cutoff}
        return data

    @staticmethod
    def _migrate(commands: Dict[str, Any], old: Mapping[str, Any]) -> None:
        """Version 1's phrases as commands: every phrase kept, those doing the same for the same agent together."""
        taken = {k for c in commands.values() if isinstance(c, dict) for k in (c.get("phrases") or {})}
        for key in sorted(old, key=lambda k: float((old[k] or {}).get("at") or 0) if isinstance(old[k], dict) else 0):
            e = old[key]
            if not isinstance(e, dict) or not key or key in taken:
                continue                                    # a file half-moved already: the command has it
            agent = str(e.get("agent") or "")
            cid = "c" + hashlib.sha1(f"{agent}|{_signature(e)}".encode()).hexdigest()[:10]
            c = commands.get(cid)
            if c is None:
                c = commands[cid] = {k: v for k, v in e.items() if k not in ("phrase", "used", "uses", "phrases")}
                c["agent"] = agent
                c["phrases"] = {}
            c["phrases"][key] = {"phrase": str(e.get("phrase") or key), "source": str(e.get("source") or "learned"),
                                 "at": e.get("at"), "used": e.get("used") or e.get("at"), "uses": int(e.get("uses") or 0)}
            c["at"] = min(float(c.get("at") or e.get("at") or 0), float(e.get("at") or c.get("at") or 0))

    def _reindex(self) -> None:
        self._keys: Dict[str, str] = {}
        for cid, c in self.data["commands"].items():
            for k in c["phrases"]:
                self._keys[k] = cid

    def save(self) -> None:
        self._reindex()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"version": 2, **{k: v for k, v in self.data.items() if k != "version"}}, f, indent=1,
                      sort_keys=True, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def blocked(self, key: str) -> bool:
        return key in self.data["blocked"]

    # the phrases, as they are looked up

    def _entry(self, key: str) -> Optional[Dict[str, Any]]:
        """A phrase's command as one flat entry: what it does, its agent, and the phrase's own counts."""
        cid = self._keys.get(key)
        if cid is None:
            return None
        c = self.data["commands"][cid]
        return {**{k: v for k, v in c.items() if k != "phrases"}, **c["phrases"][key], "id": cid}

    def lookup(self, text: Any) -> Optional[Tuple[str, Dict[str, Any]]]:
        """A phrase of a quick command: the same words, or the same with a light typo in a long word."""
        key = skeleton(text)
        if not key or reply_like(text):
            return None                                     # never a reply, even one learnt before 1 Dec
        if key in self._keys:
            return key, self._entry(key)
        words = key.split()
        near = [k for k in self._keys if _close(words, k.split())]
        return (near[0], self._entry(near[0])) if len(near) == 1 else None

    def command_of(self, key: str) -> Optional[str]:
        return self._keys.get(key)

    def phrase(self, key: str) -> Optional[Dict[str, Any]]:
        """Exactly this phrase (its key, as :meth:`listing` gives it), as one flat entry; None when it has gone."""
        return self._entry(key)

    def _same(self, entry: Mapping[str, Any]) -> Optional[str]:
        """A command doing exactly this, for this agent (or one made in Settings, for any agent)."""
        sig, agent = _signature(entry), str(entry.get("agent") or "")
        hits = [cid for cid, c in self.data["commands"].items()
                if _signature(c) == sig and str(c.get("agent") or "") in ("", agent)]
        hits.sort(key=lambda cid: str(self.data["commands"][cid].get("agent") or "") != agent)   # its own first
        return hits[0] if hits else None

    def _put_phrase(self, cid: str, key: str, text: Any, source: str) -> None:
        old = self._keys.get(key)
        if old is not None and old != cid:                # a phrase does one thing: taken from where it was
            self.data["commands"][old]["phrases"].pop(key, None)
            if not self.data["commands"][old]["phrases"]:
                del self.data["commands"][old]
        now = self.clock()
        self.data["commands"][cid]["phrases"][key] = {"phrase": " ".join(str(text).split())[:80], "source": source,
                                                      "at": now, "used": now, "uses": 0}
        self._keys[key] = cid
        self.data["heard"].pop(key, None)                 # heard and not understood: understood now
        self.data["declined"].pop(key, None)

    def _trim(self) -> None:
        """At most ``MAX_PHRASES`` phrases: the agent's longest unused go first (the household's typed ones last)."""
        allp = [(cid, k, v) for cid, c in self.data["commands"].items() for k, v in c["phrases"].items()]
        if len(allp) <= MAX_PHRASES:
            return
        allp.sort(key=lambda x: (x[2].get("source") == "you", float(x[2].get("used") or 0)))
        for cid, k, _ in allp[: len(allp) - MAX_PHRASES]:
            self.data["commands"][cid]["phrases"].pop(k, None)
            if not self.data["commands"][cid]["phrases"]:
                del self.data["commands"][cid]

    def _new_command(self, entry: Mapping[str, Any], source: str) -> str:
        cid = "c" + secrets.token_hex(5)
        keep = ("entities", "names", "action", "brightness", "kelvin", "color", "what", "does", "room", "list", "items")
        self.data["commands"][cid] = {**{k: entry[k] for k in keep if entry.get(k) not in (None, "")},
                                      "agent": str(entry.get("agent") or ""), "source": source, "at": self.clock(),
                                      "phrases": {}}
        return cid

    def learn(self, text: Any, entry: Mapping[str, Any], source: str = "learned",
              allow_blocked: bool = False) -> Optional[str]:
        """Remember a phrase -> call: added to the command that does exactly that already, else a new command.
        A correction (``allow_blocked``) replaces whatever the phrase did. A wake word in front ("Alexa, …", "Hey
        Finn, …") is never part of it (7 Dec)."""
        text = strip_wake(text)
        key = skeleton(text)
        if not key or len(key.split()) > MAX_WORDS or reply_like(text) or (self.blocked(key) and not allow_blocked):
            return None
        cid = self._same(entry) or self._new_command(entry, source)
        self._put_phrase(cid, key, text, source)
        if source == RETRY:
            self._trim_retries()
        self._trim()
        self.save()
        return key

    def _trim_retries(self) -> None:
        """At most :data:`RETRY_MAX` wordings learnt from retries: the longest unused go first."""
        mine = [(cid, k, v) for cid, c in self.data["commands"].items() for k, v in c["phrases"].items()
                if v.get("source") == RETRY]
        mine.sort(key=lambda x: float(x[2].get("used") or 0))
        for cid, k, _ in mine[: max(0, len(mine) - RETRY_MAX)]:
            self.data["commands"][cid]["phrases"].pop(k, None)
            if not self.data["commands"][cid]["phrases"]:
                del self.data["commands"][cid]
        self._reindex()

    def retries(self) -> int:
        return sum(1 for c in self.data["commands"].values() for v in c["phrases"].values() if v.get("source") == RETRY)

    def declined(self, text: Any) -> bool:
        """They said no to remembering these words, less than ``DECLINE_DAYS`` ago."""
        return skeleton(text) in self.data["declined"]

    def decline(self, text: Any) -> None:
        key = skeleton(text)
        if key:
            self.data["declined"][key] = self.clock()
            self.save()

    def used(self, key: str) -> None:
        cid = self._keys.get(key)
        if cid is not None:
            e = self.data["commands"][cid]["phrases"][key]
            e["used"] = self.clock()
            e["uses"] = int(e.get("uses") or 0) + 1
            self.save()

    def forget(self, key: str) -> bool:
        """A phrase removed; a command left with none goes too."""
        cid = self._keys.get(key)
        if cid is None:
            return False
        c = self.data["commands"][cid]
        c["phrases"].pop(key, None)
        if not c["phrases"]:
            del self.data["commands"][cid]
        self.save()
        return True

    def unblock(self, key: str) -> bool:
        gone = self.data["blocked"].pop(key, None) is not None
        self.data["undone"].pop(key, None)
        if gone:
            self.save()
        return gone

    def undone(self, key: str, source: str) -> None:
        """A quick command was undone: a learnt phrase is forgotten (one the household typed in Settings stays:
        they meant it); a built-in match undone ``BLOCK_AFTER`` times for this phrase goes to the agent from now on."""
        if not key:
            return
        if source in LIBRARY_SOURCES:
            cid = self._keys.get(key)
            if cid is not None and self.data["commands"][cid]["phrases"][key].get("source") != "you":
                self.forget(key)
            return
        n = int(self.data["undone"].get(key) or 0) + 1
        self.data["undone"][key] = n
        if n >= BLOCK_AFTER:
            self.data["blocked"][key] = self.clock()
        self.save()

    def valid(self, entry: Mapping[str, Any], cat: Catalogue) -> bool:
        """A learnt call still points at lights (or the scene) that exist under the names they had."""
        names = entry.get("names") or {}
        ids = entry.get("entities") or []
        if str(entry.get("action") or "").startswith("list_"):
            return bool(entry.get("list")) and bool(entry.get("items"))   # the house service says if the list has gone
        if entry.get("action") == "scene":
            scenes = {sc.id: sc for sc in cat.scenes}
            return len(ids) == 1 and ids[0] in scenes and names.get(ids[0], scenes[ids[0]].name) == scenes[ids[0]].name
        by_id = {t.id: t for t in cat.targets}
        return bool(ids) and all(i in by_id and (i not in names or names[i] == by_id[i].name) for i in ids)

    # the commands, as Settings edits them (3 Dec)

    def command(self, cid: str) -> Optional[Dict[str, Any]]:
        return self.data["commands"].get(cid)

    def problem(self, text: Any, cat: Optional[Catalogue] = None, cid: Optional[str] = None) -> Tuple[str, str]:
        """``(key, "")`` when ``text`` can be a phrase of command ``cid`` (or of a new one), else ``(key, why not)``.
        The same normalisation as :meth:`lookup`; refused when it already means something: another command's
        phrase, or a built-in match (``cat``: the house, when it could be asked)."""
        said = " ".join(str(text or "").split())
        key = skeleton(said)
        q = said.rstrip(".!?")
        if not key:
            return key, "Type what is said to the speaker."
        if len(key.split()) > MAX_WORDS:
            return key, f"That is too long: a quick command is at most {MAX_WORDS} words."
        if reply_like(said) or answer_to_offer(said):
            return key, f"“{q}” is how a question is answered, so it can't be a command."
        if undo_kind(said)[0]:
            return key, f"“{q}” is how a quick command is undone, so it can't be one."
        other = self._keys.get(key)
        if other is not None:
            if other == cid:
                return key, f"“{q}” is already one of this command's phrases."
            what_, how = command_label(self.data["commands"][other])
            return key, f"“{q}” already does something else: {what_} · {how}."
        if cat is not None and not self.blocked(key):
            m = match(said, cat)
            if m is not None:
                return key, f"“{q}” already means {built_in(m, cat)}, without a command."
            sm = match_scene(said, cat)
            if sm is not None:
                return key, f"“{q}” already means the {sm.scenes[0].name} scene, without a command."
        return key, ""

    def understood_as(self, text: Any, cat: Optional[Catalogue] = None) -> str:
        """Which kind of thing Logos understands by itself these words are ("lights", "scenes"; gateway/understood.py
        KINDS), "" when they are not: the same test as :meth:`problem`'s "already means ..., without a command". For
        the page, which then lists what that kind understands (8 Dec: it said so, without showing what)."""
        said = " ".join(str(text or "").split())
        key = skeleton(said)
        if cat is None or not key or key in self._keys or self.blocked(key):
            return ""
        if match(said, cat) is not None:
            return "lights"
        return "scenes" if match_scene(said, cat) is not None else ""

    def add_phrase(self, cid: str, text: Any, cat: Optional[Catalogue] = None) -> str:
        """Add a typed phrase to a command (raises :class:`PhraseProblem` with the reason)."""
        if cid not in self.data["commands"]:
            raise KeyError(cid)
        key, why = self.problem(text, cat, cid)
        if why:
            raise PhraseProblem(why)
        self.data["blocked"].pop(key, None)              # they asked for it: no longer left to the agent
        self.data["undone"].pop(key, None)
        self._put_phrase(cid, key, text, "you")
        self._trim()
        self.save()
        return key

    def remove_phrase(self, cid: str, key: str) -> bool:
        c = self.data["commands"].get(cid)
        if c is None or key not in c["phrases"]:
            return False
        return self.forget(key)

    def create(self, entry: Mapping[str, Any], phrases: Sequence[str], cat: Optional[Catalogue] = None) -> str:
        """A command made in Settings, with its phrases (all checked first; none saved if one is refused). One
        doing exactly the same already gets the phrases instead. Returns the command's id."""
        keys: List[str] = []
        for p in phrases:
            key, why = self.problem(p, cat)
            if why:
                raise PhraseProblem(why)
            if key not in keys:
                keys.append(key)
        if not keys:
            raise PhraseProblem("Add at least one phrase that says it.")
        mine = {**entry, "agent": ""}
        cid = self._same(mine) or self._new_command(mine, "you")
        seen: set = set()
        for p in phrases:
            k = skeleton(p)
            if k not in seen:
                seen.add(k)
                self.data["blocked"].pop(k, None)
                self.data["undone"].pop(k, None)
                self._put_phrase(cid, k, p, "you")
        self._trim()
        self.save()
        return cid

    def change(self, cid: str, entry: Mapping[str, Any]) -> str:
        """What a command does, changed in Settings (targets, on or off, brightness). Made the same as another
        command of the same agent: the two become one (its phrases move there). Returns the command's id now."""
        c = self.data["commands"].get(cid)
        if c is None:
            raise KeyError(cid)
        for k in ("entities", "names", "action", "brightness", "what", "does", "room"):
            if entry.get(k) in (None, ""):
                c.pop(k, None)
            else:
                c[k] = entry[k]
        if c.get("action") in ("off", "scene"):
            for k in ("kelvin", "color"):
                c.pop(k, None)
        other = next((o for o, oc in self.data["commands"].items() if o != cid and _signature(oc) == _signature(c)
                      and str(oc.get("agent") or "") == str(c.get("agent") or "")), None)
        if other is not None:
            self.data["commands"][other]["phrases"].update(c["phrases"])
            del self.data["commands"][cid]
            cid = other
        self.save()
        return cid

    def delete(self, cid: str) -> bool:
        gone = self.data["commands"].pop(cid, None) is not None
        if gone:
            self.save()
        return gone

    def commands(self) -> List[Dict[str, Any]]:
        """Each command once: what it does, its phrases (most used first), the latest first."""
        out = []
        for cid, c in self.data["commands"].items():
            what_, how = command_label(c)
            phrases = sorted(({"key": k, "phrase": v.get("phrase") or k, "source": v.get("source") or "learned",
                               "uses": int(v.get("uses") or 0), "at": v.get("at")} for k, v in c["phrases"].items()),
                             key=lambda p: (-p["uses"], -float(p["at"] or 0)))
            out.append({"id": cid, "what": what_, "how": how, "does": f"{what_} · {how}",
                        "action": c.get("action") or "on", "brightness": c.get("brightness"),
                        **({"scene": (list(c.get("entities") or []) or [""])[0]} if c.get("action") == "scene" else {}),
                        **({"list": c.get("list"), "items": list(c.get("items") or [])}
                           if str(c.get("action") or "").startswith("list_") else {}),
                        "entities": list(c.get("entities") or []), "names": dict(c.get("names") or {}),
                        "agent": str(c.get("agent") or ""), "source": c.get("source") or "learned",
                        "uses": sum(p["uses"] for p in phrases), "at": c.get("at"), "phrases": phrases})
        out.sort(key=lambda c: -max([float(c["at"] or 0)] + [float(p["at"] or 0) for p in c["phrases"]]))
        return out

    def listing(self) -> List[Dict[str, Any]]:
        """Every phrase on its own line (as before 3 Dec), then the built-in matches left to the agent."""
        out = [{"key": p["key"], "phrase": p["phrase"], "source": p["source"], "does": c["does"], "uses": p["uses"],
                "at": p["at"], "command": c["id"]} for c in self.commands() for p in c["phrases"]]
        out.sort(key=lambda e: -float(e.get("at") or 0))
        return out + [{"key": k, "phrase": k, "source": "blocked", "does": "goes to the agent", "uses": 0, "at": at}
                      for k, at in self.data["blocked"].items()]

    # heard at the speaker, not understood (3 Dec): the words, here only, never in a log

    def heard(self, text: Any) -> bool:
        """Something said at the speaker that sounded like a light command and was not one: counted, with when it
        was last heard. Kept ``HEARD_DAYS``, at most ``HEARD_MAX`` (the longest unheard go)."""
        said = " ".join(str(text or "").split())[:80].rstrip(".!?")
        key = skeleton(said)
        if not key or len(key.split()) > MAX_WORDS or key in self._keys or reply_like(said) or undo_kind(said)[0] \
                or answer_to_offer(said):
            return False
        now = self.clock()
        got = self.data["heard"].get(key)
        if got is None:
            got = self.data["heard"][key] = {"text": said, "count": 0, "first": now}
        got["count"] = int(got.get("count") or 0) + 1
        got["last"] = now
        got["text"] = said                                  # the latest wording of it
        if len(self.data["heard"]) > HEARD_MAX:
            for k in sorted(self.data["heard"], key=lambda k: float(self.data["heard"][k].get("last") or 0))[
                    : len(self.data["heard"]) - HEARD_MAX]:
                del self.data["heard"][k]
        self.save()
        return True

    def heard_list(self) -> List[Dict[str, Any]]:
        out = [{"key": k, "text": v.get("text") or k, "count": int(v.get("count") or 0), "last": v.get("last")}
               for k, v in self.data["heard"].items()]
        out.sort(key=lambda e: -float(e["last"] or 0))
        return out

    def forget_heard(self, key: Optional[str] = None) -> int:
        """One (``key``) or all of them. Returns how many went."""
        if key is None:
            n = len(self.data["heard"])
            self.data["heard"] = {}
        else:
            n = 1 if self.data["heard"].pop(key, None) is not None else 0
        if n:
            self.save()
        return n


def built_in(m: "Match", cat: Catalogue) -> str:
    """What a built-in match does, in a few words ("the kitchen lights off")."""
    t = what(m.targets, cat)
    if m.action == "query":
        many = sum(len(x.lights) for x in m.targets) > 1
        return f"asking whether the {t} {'are' if many else 'is'} on"
    if m.action == "toggle":
        return f"the {t} on or off"
    if m.action == "brightness" and m.step:
        return f"the {t} {'brighter' if m.step > 0 else 'dimmer'}"
    if m.action == "brightness":
        return f"the {t} at {m.brightness}%"
    return f"the {t} {m.action}"


def entry_for(entities: Sequence[str], on: bool, brightness: Optional[int], cat: Catalogue,
              agent: str = "") -> Dict[str, Any]:
    """A command's entry from Settings: the lights and rooms (as the house names them now), on or off, a brightness.
    Raises ValueError for a target the house does not have, or one that is not a light."""
    by_id = {t.id: t for t in cat.targets}
    ids = list(dict.fromkeys(str(e) for e in entities or []))
    if not ids or len(ids) > 10:
        raise ValueError("Pick at least one light or room.")
    picked = []
    for i in ids:
        t = by_id.get(i)
        if t is None or any(not l.startswith("light.") for l in t.lights):
            raise ValueError("One of those is not a light or room this house has.")
        picked.append(t)
    out: Dict[str, Any] = {"action": "on" if on else "off", "entities": ids, "names": {t.id: t.name for t in picked},
                           "what": what(picked, cat), "agent": agent}
    if on and brightness is not None:
        b = int(brightness)
        if not 1 <= b <= 100:
            raise ValueError("Brightness is 1 to 100%.")
        out["action"], out["brightness"] = "brightness", b
    out["does"] = describe(out, cat)
    return out


def entry_from_call(call: Mapping[str, Any], cat: Catalogue) -> Optional[Dict[str, Any]]:
    """An agent's ``set_lights`` call as a library entry: the targets as the ids they name now. None when
    a target does not name exactly one light or room, or the call is something a quick command does not
    replay (a fade)."""
    if not isinstance(call.get("on"), bool) or call.get("transition") not in (None, "", 0):
        return None
    targets = call.get("targets")
    if isinstance(targets, str):
        targets = [targets]
    if not isinstance(targets, list) or not targets or len(targets) > 10:
        return None
    by_id = {t.id: t for t in cat.targets}
    picked: List[Target] = []
    for raw in targets:
        raw = str(raw or "")
        if raw in by_id:
            picked.append(by_id[raw])
            continue
        if normalise(raw) in ("everything", "all"):
            picked += cat.everything()
            continue
        got, conf = cat.find(normalise(raw))
        if len(got) != 1 or conf < 1.0:
            return None
        picked += got
    out: Dict[str, Any] = {"action": "on" if call["on"] else "off", "entities": [t.id for t in picked],
                           "names": {t.id: t.name for t in picked}}
    if call["on"]:
        for k in ("brightness", "kelvin", "color"):
            if call.get(k) not in (None, ""):
                out[k] = call[k]
        if "brightness" in out:
            try:
                out["brightness"] = max(1, min(100, int(out["brightness"])))
            except (TypeError, ValueError):
                return None
            out["action"] = "brightness"
    out["does"] = describe(out, cat)
    return out


def describe(entry: Mapping[str, Any], cat: Catalogue) -> str:
    if entry.get("action") == "scene":
        sc = next((x for x in cat.scenes if x.id in (entry.get("entities") or [])), None)
        return f"{scene_label(sc)} (scene)" if sc else str(entry.get("does") or "a scene")
    by_id = {t.id: t for t in cat.targets}
    ts = [by_id[i] for i in entry.get("entities") or [] if i in by_id]
    t = what(ts, cat) if ts else ", ".join(entry.get("entities") or [])
    if entry.get("action") == "brightness":
        return f"{t} at {entry.get('brightness')}%"
    extra = " (" + ", ".join(f"{k} {entry[k]}" for k in ("kelvin", "color") if entry.get(k)) + ")" \
        if any(entry.get(k) for k in ("kelvin", "color")) else ""
    return f"{t} {entry.get('action')}{extra}"


def from_entry(key: str, entry: Mapping[str, Any], cat: Catalogue) -> Match:
    by_id = {t.id: t for t in cat.targets}
    m = Match(str(entry.get("action") or "on"), [by_id[i] for i in entry.get("entities") or [] if i in by_id], 1.0,
              brightness=entry.get("brightness"), source=str(entry.get("source") or "learned"), key=key)
    m.extra = {k: entry[k] for k in ("kelvin", "color") if entry.get(k)}
    return m
