"""Quick commands (Greg, 1 Dec): "kitchen lights off" done at once, without the agent working it out.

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

Only lights (and, once the house service has them, switches and fans) on and off: never locks, alarms,
covers, garage doors or heating, which always go to the agent.
"""
from __future__ import annotations

import json
import os
import re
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
    return t


def skeleton(text: Any) -> str:
    """The phrase without filler, how the library keys it: "turn off the kitchen lights" ->
    "turn off kitchen light"."""
    words = [w for w in normalise(text).split() if w not in ("the", "a", "an", "my", "our", "please", "just")]
    return " ".join("light" if w == "lights" else "lamp" if w == "lamps" else w for w in words)


#: A reply to something the agent asked ("yes", "ok, do it"): it means nothing on its own, so it is never learnt or
#: replayed as a quick command (Greg, 1 Dec: "Yes" to a calendar question set a kitchen light to 80%, because an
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


# ── asking before learning (Greg, 1 Dec: learning must be explicit) ─────────────────────────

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


def offer_question(phrase: str, targets_text: str, lang: str = "en") -> str:
    """The one short question that ends the agent's reply when its words could become a quick command."""
    p = " ".join(str(phrase).split()).rstrip(".!?")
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


def _meaning(words: Iterable[str]) -> Tuple[str, ...]:
    return tuple(w for w in words if w not in GENERIC)


# ── the house, as the matcher sees it ────────────────────────────────────────────────────────

@dataclass
class Target:
    id: str
    name: str
    kind: str                       # "room" (a room or zone) or "light"
    lights: List[str]               # the single lights it switches


@dataclass
class Catalogue:
    """The house service's ``fast_index`` for one agent, plus the household's words for things."""
    lights: Dict[str, Dict[str, Any]]
    targets: List[Target]
    keys: Dict[Tuple[str, ...], List[int]] = field(default_factory=dict)

    @classmethod
    def build(cls, index: Mapping[str, Any], words: Sequence[Mapping[str, Any]] = ()) -> "Catalogue":
        lights = {}
        for l in index.get("lights") or []:
            eid = str(l.get("id") or "")
            if eid.split(".", 1)[0] in SAFE_DOMAINS:
                lights[eid] = dict(l)
        targets: List[Target] = []
        for r in index.get("rooms") or []:
            members = [m for m in r.get("lights") or [] if m in lights]
            if members:
                targets.append(Target(str(r["id"]), str(r.get("name") or r["id"]), "room", members))
        for eid, l in lights.items():
            targets.append(Target(eid, str(l.get("name") or eid), "light", [eid]))
        cat = cls(lights, targets)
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
        return ([pick], 0.85) if pick else ([], 0.0)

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
    ("set", rf"^(?:set|turn|put|make|change)? ?{_X} (?:to|at) (?P<n>[a-z0-9 ]+?) percent(?: brightness)?$"),
    ("set", rf"^(?:set|turn|put|make|change)? ?{_X} (?:to|at) (?P<n>half|full|max|maximum|minimum|min)(?: brightness)?$"),
    ("set", rf"^(?:set |put |turn )?{_X} (?:to |at )?(?P<n>half|full|max|maximum) brightness$"),
    ("set", rf"^(?:set |put )?{_X} (?:to |at )?(?P<n>[0-9]{{1,3}}) percent$"),
    ("set", rf"^(?:mets |met )?{_X} a (?P<n>[a-z0-9 ]+?) percent$"),
    ("step", rf"^(?:make|turn|set|get)? ?{_X} (?P<d>brighter|dimmer|darker|lighter|up|down)$"),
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


def match(text: Any, cat: Catalogue) -> Optional[Match]:
    """A confident, unambiguous quick command, or None (then the agent handles it, untouched)."""
    s = normalise(text)
    if not s or len(s.split()) > MAX_WORDS:
        return None
    for kind, pat in _GRAMMAR:
        m = pat.match(s)
        if not m:
            continue
        x = m.group("x")
        if "rest" in m.groupdict() and m.group("rest"):
            x = f"{x} {m.group('rest')}"
        targets, conf = targets_of(x, cat)
        if not targets or conf < CONFIDENT:
            continue
        found = Match("on", targets, conf, key=skeleton(s))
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


def step_to(match_: Match, cat: Catalogue) -> int:
    """Brighter/dimmer as a percentage, from how bright the lights are now (an off light counts as 0)."""
    levels = [int((cat.lights.get(l) or {}).get("brightness") or 0) if (cat.lights.get(l) or {}).get("state") == "on"
              else 0 for t in match_.targets for l in t.lights]
    now = round(sum(levels) / len(levels)) if levels else 0
    return max(LOWEST, min(100, now + match_.step))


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


class Library:
    """``<LOGOS_HOME>/fast-home/<household id>.json`` (0600): whether quick commands are on, the phrases
    learnt from the agent (phrase -> the exact light call), corrections, and built-in matches that were
    undone (blocked after ``BLOCK_AFTER``). Read and written whole; small."""

    def __init__(self, env: Mapping[str, str], household: str, clock=time.time):
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", household or ""):
            raise ValueError("bad household id")
        self.path = library_dir(env) / f"{household}.json"
        self.clock = clock
        self.data = self._read()

    def _read(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        data.setdefault("enabled", True)
        for k in ("phrases", "undone", "blocked", "declined"):
            if not isinstance(data.get(k), dict):
                data[k] = {}
        cutoff = self.clock() - KEEP_DAYS * 86400
        data["phrases"] = {k: v for k, v in data["phrases"].items()
                           if isinstance(v, dict) and float(v.get("used") or v.get("at") or 0) >= cutoff}
        no_cutoff = self.clock() - DECLINE_DAYS * 86400
        data["declined"] = {k: v for k, v in data["declined"].items()
                            if isinstance(v, (int, float)) and float(v) >= no_cutoff}
        return data

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"version": 1, **{k: v for k, v in self.data.items() if k != "version"}}, f, indent=1,
                      sort_keys=True, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    @property
    def enabled(self) -> bool:
        return bool(self.data.get("enabled", True))

    def set_enabled(self, on: bool) -> None:
        self.data["enabled"] = bool(on)
        self.save()

    def blocked(self, key: str) -> bool:
        return key in self.data["blocked"]

    def lookup(self, text: Any) -> Optional[Tuple[str, Dict[str, Any]]]:
        """A learnt phrase: the same words, or the same with a light typo in a long word."""
        key = skeleton(text)
        if not key or reply_like(text):
            return None                                     # never a reply, even one learnt before 1 Dec
        got = self.data["phrases"].get(key)
        if got:
            return key, got
        words = key.split()
        near = [(k, v) for k, v in self.data["phrases"].items() if _close(words, k.split())]
        return near[0] if len(near) == 1 else None

    def learn(self, text: Any, entry: Mapping[str, Any], source: str = "learned",
              allow_blocked: bool = False) -> Optional[str]:
        """Remember a phrase -> call. A correction (``allow_blocked``) replaces whatever the phrase did."""
        key = skeleton(text)
        if not key or len(key.split()) > MAX_WORDS or reply_like(text) or (self.blocked(key) and not allow_blocked):
            return None
        now = self.clock()
        self.data["phrases"][key] = {**{k: v for k, v in entry.items() if v is not None}, "source": source,
                                     "at": now, "used": now, "uses": 0, "phrase": " ".join(str(text).split())[:80]}
        if len(self.data["phrases"]) > MAX_PHRASES:            # forget the longest unused
            oldest = sorted(self.data["phrases"], key=lambda k: float(self.data["phrases"][k].get("used") or 0))
            for k in oldest[: len(self.data["phrases"]) - MAX_PHRASES]:
                del self.data["phrases"][k]
        self.save()
        return key

    def declined(self, text: Any) -> bool:
        """They said no to remembering these words, less than ``DECLINE_DAYS`` ago."""
        return skeleton(text) in self.data["declined"]

    def decline(self, text: Any) -> None:
        key = skeleton(text)
        if key:
            self.data["declined"][key] = self.clock()
            self.save()

    def used(self, key: str) -> None:
        e = self.data["phrases"].get(key)
        if e is not None:
            e["used"] = self.clock()
            e["uses"] = int(e.get("uses") or 0) + 1
            self.save()

    def forget(self, key: str) -> bool:
        gone = self.data["phrases"].pop(key, None) is not None
        if gone:
            self.save()
        return gone

    def unblock(self, key: str) -> bool:
        gone = self.data["blocked"].pop(key, None) is not None
        self.data["undone"].pop(key, None)
        if gone:
            self.save()
        return gone

    def undone(self, key: str, source: str) -> None:
        """A quick command was undone: a learnt phrase is forgotten; a built-in match undone
        ``BLOCK_AFTER`` times for this phrase goes to the agent from now on."""
        if not key:
            return
        if source in ("learned", "corrected"):
            self.data["phrases"].pop(key, None)
        else:
            n = int(self.data["undone"].get(key) or 0) + 1
            self.data["undone"][key] = n
            if n >= BLOCK_AFTER:
                self.data["blocked"][key] = self.clock()
        self.save()

    def valid(self, entry: Mapping[str, Any], cat: Catalogue) -> bool:
        """A learnt call still points at lights that exist under the names they had."""
        names = entry.get("names") or {}
        ids = entry.get("entities") or []
        by_id = {t.id: t for t in cat.targets}
        return bool(ids) and all(i in by_id and (i not in names or names[i] == by_id[i].name) for i in ids)

    def listing(self) -> List[Dict[str, Any]]:
        out = [{"key": k, "phrase": v.get("phrase") or k, "source": v.get("source"), "does": v.get("does") or "",
                "uses": int(v.get("uses") or 0), "at": v.get("at")} for k, v in self.data["phrases"].items()]
        out.sort(key=lambda e: -float(e.get("at") or 0))
        return out + [{"key": k, "phrase": k, "source": "blocked", "does": "goes to the agent", "uses": 0, "at": at}
                      for k, at in self.data["blocked"].items()]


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
