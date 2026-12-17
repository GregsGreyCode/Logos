"""Timers and alarms, without a model (2 Dec: "the agents, including the house agent, don't have the ability to
set timers like an Alexa can … especially for cooking").

"Set a pasta timer for 8 minutes" at the house speaker is matched here, word for word, and answered in a few fixed
words ("Pasta timer, 8 minutes, starting now."); the agent never sees it. Anything that is not confidently a timer
command (what time is it, a reminder for tomorrow, "the timer on the oven is broken") goes to the agent untouched.

Pure and deterministic: standard library only, no model, no network. The parts:

- :func:`parse_duration`: "10 minutes", "an hour and 20 minutes", "one and a half hours", "half an hour",
  "1 h 30", "deux heures et demie", "quatre-vingt-dix secondes" -> seconds.
- :func:`parse_clock`: "7", "6:30 am", "half past six", "sept heures et demie" -> (hour, minute, whether am/pm was said).
- :func:`parse`: words -> a :class:`Command` (set, alarm, left, list, cancel, pause, resume, add, less, stop) or None.
- :func:`pick`: the answer to "The pasta one or the eggs one?" ("the pasta", "the ten minute one", "both").
- :class:`Store`: the timers themselves, kept in ``<LOGOS_HOME>/timers.json`` (0600) so a restart of the dashboard
  loses none; a timer whose end passed while it was down rings at once when it starts again.
- The fixed answers (:func:`said_set`, :func:`said_left`, …), in English or French.

The ringing, the speaker, the phone alert and the HTTP side are gateway/timers_api.py.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

MIN_S, MAX_S = 1, 24 * 3600          # a timer is at least a second and at most a day
MAX_TIMERS = 20                       # per household, running or ringing
RING_EVERY_S = 20.0                   # the speaker says it again this often…
RING_FOR_S = 300.0                    # …for up to five minutes, then it gives up (the phone alert stays)
KEEP_DONE_S = 600.0                   # a finished timer is kept this long (Notifications, "what timers"), then dropped
MAX_LABEL_WORDS = 3
MAX_WORDS = 16                        # longer than this is not a timer command
FILE = "timers.json"

RUNNING, PAUSED, RINGING, DONE = "running", "paused", "ringing", "done"
LIVE = (RUNNING, PAUSED, RINGING)

# ── words ────────────────────────────────────────────────────────────────────────────────────


def plain(text: Any) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c))


_POLITE_HEAD = re.compile(r"^(?:(?:please|pls|hey|hi|ok|okay|so|just|now|um|uh|er|right|alright|"
                          r"(?:can|could|would|will) (?:you|u)(?: please)?|go ahead and|"
                          r"i (?:want|need) you to|id like you to|est ce que tu peux|est ce que tu pourrais|tu peux|"
                          r"tu pourrais|peux tu|pourrais tu|s il te plait|stp|dis|dites)\s+)+")
_POLITE_TAIL = re.compile(r"(?:\s+(?:please|pls|thanks|thank you|for me|right now|cheers|"
                          r"s il te plait|stp|merci|s il vous plait))+$")


def normalise(text: Any) -> str:
    """Lowercase, no accents or punctuation, politeness off; "1.5" as "1 point 5", "6:30" as "6 h 30", "10min"
    as "10 min". "Could you set a 10-minute timer, please?" -> "set a 10 minute timer"."""
    t = plain(text).lower()
    t = re.sub(r"(\d)[.,](\d)", r"\1 point \2", t)
    t = re.sub(r"(\d{1,2}):(\d{2})", r"\1 h \2", t)
    t = re.sub(r"['’`]", " ", t)                       # l'alarme -> l alarme, what's -> what s
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = re.sub(r"(\d)([a-z])", r"\1 \2", t)
    t = re.sub(r"([a-z])(\d)", r"\1 \2", t)
    t = " ".join(t.split())
    t = re.sub(r"\b(what|that|it|there|how|who|where) s\b", r"\1s", t)    # what s -> whats
    t = re.sub(r"\b(i) m\b", r"\1m", t)
    t = re.sub(r"\b(don|can|isn|aren|didn|won) t\b", r"\1t", t)
    for _ in range(2):
        t = _POLITE_TAIL.sub("", _POLITE_HEAD.sub("", t)).strip()
    return t


# Numbers, in words. English and French; "vingt et un", "quatre vingt dix", "twenty five".
_ONES_EN = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
            "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
            "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS_EN = {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
            "eighty": 80, "ninety": 90}
_ONES_FR = {"zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
            "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15,
            "seize": 16}
_TENS_FR = {"vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60}
_A = {"a", "an", "one"}
_ONES = {**_ONES_EN, **_ONES_FR}


def _number(toks: Sequence[str], i: int) -> Optional[Tuple[float, int]]:
    """A number starting at ``toks[i]``: (value, the index after it), or None. "a"/"an" are not numbers here
    (the caller decides: "a minute" yes, "a pasta timer" no)."""
    if i >= len(toks):
        return None
    t = toks[i]
    if t.isdigit():
        n: float = int(t)
        j = i + 1
        if j + 1 < len(toks) and toks[j] in ("point", "virgule") and toks[j + 1].isdigit():
            n = float(f"{t}.{toks[j + 1]}")
            j += 2
        return n, j
    # French 70-99: soixante dix, soixante et onze, quatre vingt(s), quatre vingt dix
    if t == "quatre" and i + 1 < len(toks) and toks[i + 1] in ("vingt", "vingts"):
        n, j = 80, i + 2
        if j < len(toks) and toks[j] in _ONES_FR and _ONES_FR[toks[j]] and toks[j] not in ("une",):
            n, j = 80 + _ONES_FR[toks[j]], j + 1
            if n == 90 and j < len(toks) and toks[j] in ("sept", "huit", "neuf"):
                n, j = 90 + _ONES_FR[toks[j]], j + 1
        return n, j
    if t in _TENS_EN:
        n, j = _TENS_EN[t], i + 1
        if j < len(toks) and toks[j] in _ONES_EN and 0 < _ONES_EN[toks[j]] < 10:
            n, j = n + _ONES_EN[toks[j]], j + 1
        return n, j
    if t in _TENS_FR:
        n, j = _TENS_FR[t], i + 1
        if j + 1 < len(toks) and toks[j] == "et" and toks[j + 1] in ("un", "une", "onze"):
            n, j = n + _ONES_FR[toks[j + 1]], j + 2
        elif j < len(toks) and toks[j] in _ONES_FR and 0 < _ONES_FR[toks[j]] < 17 and toks[j] not in ("un", "une"):
            add = _ONES_FR[toks[j]]
            j += 1
            if add == 10 and j < len(toks) and toks[j] in ("sept", "huit", "neuf"):
                add, j = 10 + _ONES_FR[toks[j]], j + 1
            if n != 60 and add >= 10:
                return n, j - (2 if add > 10 else 1)            # "trente dix" is not a number: stop at trente
            n += add
        return n, j
    if t in ("dix",) and i + 1 < len(toks) and toks[i + 1] in ("sept", "huit", "neuf"):
        return 10 + _ONES_FR[toks[i + 1]], i + 2
    if t in _ONES and t not in ("un", "une", "one"):
        return _ONES[t], i + 1
    if t in ("one", "un", "une"):
        return 1, i + 1
    if t in ("hundred", "cent"):
        return 100, i + 1
    if t in ("couple",):
        return 2, i + 1
    return None


_UNIT = {}
for _w in ("s", "sec", "secs", "second", "seconds", "seconde", "secondes"):
    _UNIT[_w] = 1
for _w in ("m", "min", "mins", "minute", "minutes", "mn", "minut", "minuts"):
    _UNIT[_w] = 60
for _w in ("h", "hr", "hrs", "hour", "hours", "heure", "heures"):
    _UNIT[_w] = 3600

#: Fixed phrases that are a duration by themselves (or a part of one after a unit: "an hour and a half").
_SPECIAL = [
    (("half", "an", "hour"), 1800), (("half", "a", "hour"), 1800), (("a", "half", "hour"), 1800),
    (("half", "hour"), 1800), (("half", "an", "hr"), 1800),
    (("a", "quarter", "of", "an", "hour"), 900), (("quarter", "of", "an", "hour"), 900), (("a", "quarter", "hour"), 900),
    (("quarter", "hour"), 900), (("quarter", "of", "a", "hour"), 900),
    (("three", "quarters", "of", "an", "hour"), 2700), (("three", "quarter", "of", "an", "hour"), 2700),
    (("three", "quarters", "hour"), 2700),
    (("half", "a", "minute"), 30), (("half", "minute"), 30),
    (("une", "demi", "heure"), 1800), (("demi", "heure"), 1800), (("une", "demie", "heure"), 1800),
    (("un", "quart", "d", "heure"), 900), (("quart", "d", "heure"), 900), (("un", "quart", "heure"), 900),
    (("trois", "quarts", "d", "heure"), 2700), (("trois", "quart", "d", "heure"), 2700),
    (("une", "demi", "minute"), 30), (("une", "minute", "et", "demie"), 90),
]
#: After a unit: "and a half" (half of that unit), "and a quarter", "et demie", "et quart".
_FRACTIONS = [(("a", "half"), 0.5), (("half",), 0.5), (("demie",), 0.5), (("demi",), 0.5), (("a", "quarter"), 0.25),
              (("quarter",), 0.25), (("quart",), 0.25)]


def parse_duration(text: Any) -> Optional[int]:
    """Seconds, when the words are a duration and nothing else; None otherwise.

    "10 minutes", "ten minutes", "an hour and 20 minutes", "one and a half hours", "an hour and a half", "half an
    hour", "90 seconds", "1 h 30", "2 minutes 30", "1.5 hours", "dix minutes", "une heure et demie",
    "deux heures trente", "un quart d'heure"."""
    toks = normalise(text).split() if not isinstance(text, (list, tuple)) else list(text)
    toks = [t for t in toks if t not in ("more", "extra", "another", "encore", "supplementaires", "supplementaire",
                                         "de plus", "about", "around", "environ", "just", "only")]
    if not toks or len(toks) > 14:
        return None
    total, i, last, parts = 0.0, 0, 0, 0
    while i < len(toks):
        t = toks[i]
        if t in ("and", "et", "plus", "then") and parts:
            i += 1
            continue
        hit = next(((p, s) for p, s in _SPECIAL if tuple(toks[i:i + len(p)]) == p), None)
        if hit:
            total += hit[1]
            i += len(hit[0])
            parts += 1
            last = 60 if hit[1] < 60 else 0
            continue
        if last:
            frac = next(((p, f) for p, f in _FRACTIONS if tuple(toks[i:i + len(p)]) == p), None)
            if frac:
                total += last * frac[1]
                i += len(frac[0])
                last = 0
                continue
        got = _number(toks, i)
        if got is None and t in ("a", "an") and i + 1 < len(toks) and (toks[i + 1] in _UNIT or toks[i + 1] == "couple"):
            got = (1, i + 1) if toks[i + 1] != "couple" else None
            if got is None:                                     # "a couple of minutes"
                j = i + 2 + (1 if i + 2 < len(toks) and toks[i + 2] == "of" else 0)
                got = (2, j)
        if got is None:
            return None
        n, j = got
        if j < len(toks) and toks[j] == "of" and toks[i] == "couple":
            j += 1
        frac = 0.0
        if toks[j:j + 3] == ["and", "a", "half"]:
            frac, j = 0.5, j + 3
        elif toks[j:j + 3] == ["and", "a", "quarter"]:
            frac, j = 0.25, j + 3
        if j < len(toks) and toks[j] in _UNIT:
            unit = _UNIT[toks[j]]
            total += (n + frac) * unit
            last = unit
            i = j + 1
            parts += 1
            continue
        if not frac and last in (3600, 60) and j == len(toks) or (not frac and last in (3600, 60) and j < len(toks)
                                                                 and toks[j] in ("and", "et")):
            total += n * (60 if last == 3600 else 1)    # "1 h 30", "an hour 20", "2 minutes 30"
            last = 0
            i = j
            parts += 1
            continue
        return None
    if not parts:
        return None
    secs = int(round(total))
    return secs if MIN_S <= secs <= MAX_S else None


# ── clock times, for alarms ───────────────────────────────────────────────────────────────────

def parse_clock(text: Any) -> Optional[Tuple[int, int, Optional[str]]]:
    """(hour 0-23, minute, "am"/"pm"/None when not said) for "7", "7 am", "6 30", "6:30 pm", "half past six",
    "quarter to seven", "seven thirty", "7 o'clock", "noon", "midnight", "7 heures", "6 h 30", "sept heures et
    demie", "midi", "minuit"; None when it is not a time."""
    toks = normalise(text).split()
    toks = [t for t in toks if t not in ("tomorrow", "demain", "today", "aujourd", "hui", "the", "le", "matin",
                                         "morning", "in")]
    if not toks:
        return None
    s = " ".join(toks)
    named = {"noon": (12, 0, "pm"), "midday": (12, 0, "pm"), "midnight": (0, 0, "am"), "midi": (12, 0, "pm"),
             "minuit": (0, 0, "am")}
    if s in named:
        return named[s]
    ampm = None
    if toks[-1] in ("am", "pm"):
        ampm, toks = toks[-1], toks[:-1]
    elif toks[-2:] in (["a", "m"], ["p", "m"]):
        ampm, toks = toks[-2] + "m", toks[:-2]
    elif toks[-1] in ("soir",):
        ampm, toks = "pm", toks[:-1]
    elif toks[-2:] in (["in", "evening"], ["at", "night"], ["du", "soir"], ["de", "l", "apres", "midi"][:2]):
        ampm, toks = "pm", toks[:-2]
    if toks and toks[-1] in ("oclock", "o clock"):
        toks = toks[:-1]
    elif toks[-2:] == ["o", "clock"]:
        toks = toks[:-2]
    if not toks:
        return None

    def num(ws: Sequence[str]) -> Optional[int]:
        got = _number(ws, 0)
        return int(got[0]) if got and got[1] == len(ws) and float(got[0]).is_integer() else None

    m = None
    # half past six, quarter past 7, quarter to 7, 20 past 6, ten to seven
    for lead, add in ((("half", "past"), 30), (("quarter", "past"), 15), (("a", "quarter", "past"), 15),
                      (("quarter", "to"), -15), (("a", "quarter", "to"), -15)):
        if tuple(toks[:len(lead)]) == lead:
            h = num(toks[len(lead):])
            m = (h, add) if h is not None else None
            break
    if m is None and ("past" in toks or "to" in toks) and toks[0] not in ("half", "quarter"):
        k = toks.index("past") if "past" in toks else toks.index("to")
        mins, h = num(toks[:k]), num(toks[k + 1:])
        if mins is not None and h is not None and 0 < mins < 60:
            m = (h, mins if toks[k] == "past" else -mins)
    if m is None:
        # French: 7 heures, 6 h 30, sept heures et demie, sept heures et quart, huit heures moins le quart
        if "h" in toks or "heure" in toks or "heures" in toks:
            k = next(i for i, t in enumerate(toks) if t in ("h", "heure", "heures"))
            h = num(toks[:k])
            rest = toks[k + 1:]
            if h is None:
                return None
            if not rest:
                m = (h, 0)
            elif rest in (["et", "demie"], ["et", "demi"]):
                m = (h, 30)
            elif rest == ["et", "quart"]:
                m = (h, 15)
            elif rest in (["moins", "le", "quart"], ["moins", "quart"]):
                m = (h, -15)
            else:
                mm = num(rest)
                m = (h, mm) if mm is not None and 0 <= mm < 60 else None
        else:
            # 7, 6 30, seven thirty, 6 h 30 (normalise made "6:30" into "6 h 30"), 0630
            if len(toks) == 1 and toks[0].isdigit() and len(toks[0]) in (3, 4):
                v = int(toks[0])
                m = (v // 100, v % 100)
            else:
                h = num(toks[:1]) if toks[0] not in _TENS_EN else None
                if h is None:
                    return None
                rest = toks[1:]
                if not rest:
                    m = (h, 0)
                else:
                    if rest[0] in ("oh", "o") and len(rest) == 2:
                        rest = rest[1:]
                    mm = num(rest)
                    m = (h, mm) if mm is not None and 0 <= mm < 60 else None
    if m is None or m[0] is None:
        return None
    h, mins = m
    if mins < 0:
        h, mins = h - 1, 60 + mins
    if not (0 <= h <= 23 and 0 <= mins < 60):
        return None
    if ampm and h > 12:
        return None
    if ampm == "pm" and h < 12:
        h += 12
    elif ampm == "am" and h == 12:
        h = 0
    return h, mins, ampm


def next_at(hour: int, minute: int, ampm: Optional[str], now: datetime, morning: bool = False) -> datetime:
    """When the alarm goes off: the next time the clock shows it. "7" with no am or pm is 7 in the morning when
    it is about waking up, else whichever 7 comes first."""
    options = [(hour, minute)]
    if ampm is None and 1 <= hour <= 12 and not morning:
        options.append(((hour + 12) % 24, minute))
    best = None
    for h, m in options:
        at = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if at <= now:
            at += timedelta(days=1)
        best = at if best is None or at < best else best
    return best


# ── the commands ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Command:
    action: str                       # set, alarm, left, list, cancel, pause, resume, add, less, stop
    seconds: Optional[int] = None     # set, add, less
    label: str = ""                   # "pasta" ("" when none was said)
    every: bool = False               # cancel all, "both"
    clock: Optional[Tuple[int, int, Optional[str]]] = None   # alarm
    morning: bool = False             # "wake me at 7": the morning
    alarm: bool = False               # about an alarm ("cancel my alarm"), not a timer
    lang: str = "en"


_TIMER = r"(?:timer|timers|minuteur|minuteurs|minuterie|minuteries|compte a rebours)"
_ALARM = r"(?:alarm|alarms|alarme|alarmes|reveil|reveils)"
_TIMERISH = rf"(?:{_TIMER}|{_ALARM})"
_ART = r"(?:the|my|our|a|an|that|this|le|la|les|l|mon|ma|mes|un|une|ce|cette)"
#: Words that start a request to set one.
_SET = (r"(?:set|start|make|create|put on|put|give me|get|run|begin|i need|i want|id like|need|new|"
        r"mets|met|mettre|metes|lance|lancer|demarre|demarrer|regle|regler|programme|programmer|fais|faire|"
        r"je veux|il me faut|j ai besoin d|cree|creer)")
#: Words before a label that say "for": "a timer for the pasta", "un minuteur pour les pâtes".
_FOR = r"(?:for|called|named|labelled|labeled|on|pour|appele|nomme)"
_LABEL_DROP = {"called", "named", "the", "my", "our", "a", "an", "le", "la", "les", "l", "des", "du", "de", "d", "mon", "ma", "mes",
               "pour", "one", "un", "une", "quick", "new", "little", "short", "petit", "nouveau", "simple", "this", "that",
               "ce", "cette"}
_NOT_LABEL = {"timer", "timers", "minuteur", "minuteurs", "alarm", "alarms", "alarme", "reveil", "me", "it", "them",
              "and", "et", "or", "ou", "for", "to", "in", "at", "with", "dans", "a", "is", "set", "how", "long",
              "what", "left", "time", "all", "every", "tous", "toutes", "both", "deux", "everything", "kitchen timer"}
_ENGLISHY = re.compile(r"\b(the|timer|timers|set|for|how|what|cancel|stop|alarm|wake|hours?|seconds?|left|add|"
                       r"pause|resume|my|me|and|half|quarter)\b")
_FRENCHY = re.compile(r"\b(minuteur|minuteurs|minuterie|reveil|reveille|alarme|annule|arrete|mets|lance|ajoute|reste|"
                      r"combien|heures?|secondes?|demie?|quart|pour|des|les|du|le|la|mon|reprends|encore|quels?|tous)\b")


def lang_of(s: str) -> str:
    fr, en = len(_FRENCHY.findall(s)), len(_ENGLISHY.findall(s))
    return "fr" if fr > en else "en"


def clean_label(words: Any) -> Optional[str]:
    """A timer's name as said ("the pasta", "des pâtes", "eggs"): 1-3 words, no numbers. "" for none; None when
    these words are not a name at all."""
    toks = str(words or "").split()
    while toks and toks[0] in _LABEL_DROP:
        toks = toks[1:]
    while toks and toks[-1] in ("one", "un", "une", "timer", "minuteur"):
        toks = toks[:-1]
    if not toks:
        return ""
    if len(toks) > MAX_LABEL_WORDS or any(t.isdigit() or t in _UNIT or t in _NOT_LABEL for t in toks):
        return None
    if any(t in _ONES_EN or t in _TENS_EN for t in toks) and parse_duration(toks + ["minutes"]) is not None:
        return None
    return " ".join(toks)


def _set_from(before: List[str], after: List[str]) -> Optional[Command]:
    """"set a pasta timer for 8 minutes": the words before "timer" (``before``: no verb) and after it."""
    while before and before[0] in ("me", "a", "an", "the", "another", "one", "un", "une", "le", "mon", "nouveau"):
        if before[0] in ("one", "un", "une") and len(before) > 1 and parse_duration(before[:2]) is not None:
            break                         # 7 Dec: "a one minute timer" is a minute ("one" was dropped, then no length)
        before = before[1:]
    # Before "timer": nothing, a duration, a label, or a duration then a label ("10 minute pasta timer").
    cands_before: List[Tuple[Optional[int], str]] = []
    if not before:
        cands_before.append((None, ""))
    for k in range(len(before), 0, -1):
        dur = parse_duration(before[:k])
        lab = clean_label(" ".join(before[k:]))
        if dur is not None and lab is not None:
            cands_before.append((dur, lab))
    lab = clean_label(" ".join(before))
    if before and lab:
        cands_before.append((None, lab))
    if not cands_before:
        return None
    # After "timer": nothing, [for/of] duration, [for] duration for label, for label for duration.
    cands_after: List[Tuple[Optional[int], str]] = []
    a = list(after)
    if not a:
        cands_after.append((None, ""))
    lead = a[0] if a else ""
    body = a[1:] if lead in ("for", "of", "on", "de", "d", "sur", "pour", "at", "a", "dans", "in", "called", "named",
                             "appele", "nomme", "labelled", "labeled") else a
    dur = parse_duration(body) if body else None
    if dur is not None:
        cands_after.append((dur, ""))
    for k in range(1, len(body)):
        if body[k] in ("for", "pour", "called", "named", "on", "appele", "nomme", "labelled", "labeled"):
            d1, l1 = parse_duration(body[:k]), clean_label(" ".join(body[k + 1:]))
            if d1 is not None and l1:
                cands_after.append((d1, l1))
            l2, rest = clean_label(" ".join(body[:k])), body[k + 1:]
            if rest and rest[0] in ("of", "de", "d"):
                rest = rest[1:]
            d2 = parse_duration(rest) if rest else None
            if l2 and d2 is not None:
                cands_after.append((d2, l2))
        if body[k] in ("de", "d", "of") and lead in ("for", "pour", "called", "named", "appele", "nomme"):
            l3, d3 = clean_label(" ".join(body[:k])), parse_duration(body[k + 1:])
            if l3 and d3 is not None:
                cands_after.append((d3, l3))
    if lead in ("for", "pour", "called", "named", "appele", "nomme") and not dur:
        # "a 10 minute timer for the pasta", "un minuteur de 10 minutes pour les pâtes" after the duration
        lab_only = clean_label(" ".join(body))
        if lab_only:
            cands_after.append((None, lab_only))
    # French: "minuteur de 10 minutes pour les pâtes" (lead "de"), "minuteur pâtes 8 minutes" and "minuteur pâtes de
    # 8 minutes" (3 Dec: that one was named "pâtes de")
    for k in range(1, len(a)):
        l4, d4 = clean_label(" ".join(a[:k])), parse_duration(a[k:])
        if l4 and d4 is None and a[k] in ("de", "d", "of") and k + 1 < len(a):
            d4 = parse_duration(a[k + 1:])
        if l4 and d4 is not None:
            cands_after.append((d4, l4))
    for db, lb in cands_before:
        for da, la in cands_after:
            if (db is None) == (da is None):
                continue                                  # exactly one duration
            if lb and la:
                continue                                  # one name
            return Command("set", seconds=db if db is not None else da, label=lb or la)
    return None


_LEFT = [
    re.compile(rf"^(?:how (?:much )?(?:long|time|longer)|whats the time)(?: is| s| do i have| have i got| do we have)?"
               rf"(?: (?:there|it))?(?: (?:left|remaining|to go|still))?(?: (?:on|for|in) {_ART}? ?(?P<l>.+?)? ?{_TIMERISH}| (?:on|for) "
               rf"{_ART}? ?(?P<l2>[a-z ]+?))?$"),
    re.compile(rf"^how (?:long|much longer) (?:until|till|before) {_ART}? ?(?P<l>[a-z ]+?)(?: {_TIMER})?"
               rf"(?: (?:is|are|s))?(?: (?:done|ready|finished|up|over|cooked)| goes off)?$"),
    re.compile(rf"^(?:time (?:left|remaining)|(?:whats|what is) left)(?: on {_ART}? ?(?P<l>.+?)? ?{_TIMERISH})?$"),
    re.compile(rf"^(?:hows|how is|check|check on) {_ART}? ?(?P<l>[a-z ]+?)? ?{_TIMER}(?: doing| going)?$"),
    re.compile(rf"^(?:combien de temps|il reste combien de temps|il reste combien|combien reste t il|combien il reste|"
               rf"combien de temps reste t il|combien de temps il reste|combien de temps reste)(?: (?:il )?(?:reste|restant))?"
               rf"(?: t il)?(?: (?:sur|au|pour|dans) (?:le |mon |la |les )?(?:{_TIMER}|cuisson)"
               rf"(?: (?:des|du|de la|de l|de|pour les|pour le|pour la|pour l|pour) ?(?P<l>.+))?| pour (?:les |le |la |l )?(?P<l2>.+))?$"),
    re.compile(rf"^(?:ou en est|ou en sont) {_ART}? ?{_TIMER}(?: (?:des|du|de la|de|pour les|pour le|pour la) ?(?P<l>.+))?$"),
    # Home Assistant's "timer status" wordings (3 Dec): "what's the status of my timer", "état du minuteur"
    re.compile(rf"^(?:(?:whats|what is) )?(?:the )?(?:status|state) (?:of|on) (?:{_ART} )?(?:(?P<l>[a-z ]+?) )?{_TIMER}$"),
    re.compile(rf"^(?:(?:quel est|c est quoi) )?(?:l )?(?:etat|statut) (?:du|de mon|de ma|de la|de l|des|de mes) "
               rf"(?:(?P<l>[a-z ]+?) )?{_TIMER}(?: (?:des|du|de la|de|pour les|pour le|pour la|pour) ?(?P<l2>[a-z ]+))?$"),
]
_LIST = re.compile(rf"^(?:(?:what|which) {_TIMERISH}(?: (?:do i have|do we have|have i got|have we got|have i set|"
                   rf"are (?:there|running|set|on|going|left)|have i|are going))?|"
                   rf"(?:list|show|tell me|read|check|give me)(?: me)? (?:all )?(?:{_ART} )?{_TIMERISH}|"
                   rf"(?:do i have|have i got|are there|is there|do we have|any) (?:any )?{_TIMERISH}(?: (?:set|running|on|going))?|"
                   rf"(?:my|our) {_TIMERISH}|{_TIMERISH} (?:running|status)|"
                   rf"quels? (?:sont )?(?:mes |les )?{_TIMERISH}(?: (?:sont |ai je|j ai|est ce que j ai)?(?: en cours| actifs?| lances?)?)?|"
                   rf"(?:est ce que )?j ai des {_TIMERISH}(?: en cours)?|(?:liste|montre)(?: moi)? (?:mes |les )?{_TIMERISH}|"
                   rf"(?:mes|les) {_TIMERISH}(?: en cours)?)$")
_CANCEL_VERB = (r"(?:cancel|stop|delete|remove|clear|kill|end|turn off|switch off|shut off|get rid of|dismiss|reset|"
                r"annule|annuler|arrete|arreter|supprime|supprimer|stoppe|stopper|enleve|efface|coupe|eteins|retire)")
_CANCEL = [
    (True, re.compile(rf"^{_CANCEL_VERB} (?:all|every|both|everything)(?: (?:of )?(?:{_ART} )?(?P<w>{_TIMERISH}))?$")),
    (True, re.compile(rf"^{_CANCEL_VERB} (?:all |both )?(?:the |my |our )(?P<w>timers|minuteurs|alarms|alarmes|reveils)$")),
    (True, re.compile(rf"^{_CANCEL_VERB} (?:tous les|toutes les|les deux|tous mes|toutes mes|les|mes) (?P<w>{_TIMERISH})$")),
    (True, re.compile(rf"^{_CANCEL_VERB} (?:tout|tous)$")),
    (False, re.compile(rf"^{_CANCEL_VERB} (?:{_ART} )?(?:(?P<l>[a-z0-9 ]+?) )?(?P<w>{_TIMERISH})"
                       rf"(?: (?:for|of|on|des|du|de la|de l|de|pour les|pour le|pour la|pour l|pour) (?:{_ART} )?(?P<l2>[a-z0-9 ]+))?$")),
]
_PAUSE = [
    re.compile(rf"^(?:pause|hold|freeze|stop counting|mets en pause|met en pause|pause) (?:{_ART} )?(?:(?P<l>[a-z0-9 ]+?) )?{_TIMER}"
               rf"(?: (?:des|du|de la|de|pour les|pour le|pour la|pour) ?(?P<l2>[a-z ]+))?$"),
    re.compile(rf"^(?:put )?(?:{_ART} )?(?:(?P<l>[a-z0-9 ]+?) )?{_TIMER} on (?:pause|hold)$"),
    re.compile(rf"^(?:mets|met|mettre) (?:{_ART} )?{_TIMER}(?: (?:des|du|de la|de|pour les|pour le|pour la|pour) "
               rf"?(?P<l>[a-z ]+?))? en pause$"),
    re.compile(rf"^(?:pause|stop) (?:it|that)$"),
]
_RESUME = [
    re.compile(rf"^(?:resume|continue|unpause|un pause|restart|carry on|start again|keep going with|reprends|reprendre|"
               rf"relance|relancer|redemarre|redemarrer|remets en route|continue) (?:{_ART} )?(?:(?P<l>[a-z0-9 ]+?) )?{_TIMER}"
               rf"(?: (?:des|du|de la|de|pour les|pour le|pour la|pour) ?(?P<l2>[a-z ]+))?(?: again)?$"),
    re.compile(rf"^(?:start|restart) (?:{_ART} )?(?:(?P<l>[a-z0-9 ]+?) )?{_TIMER} again$"),
    re.compile(rf"^(?:resume|unpause|continue) (?:it|that)$"),
]
_ADD = [
    re.compile(rf"^(?:add|put|give it|give|stick|throw on|ajoute|ajouter|rajoute|rajouter|remets|remet)"
               rf"(?: (?:on|another|an extra|extra|encore))? (?P<d>.+?)(?: (?:more|extra|de plus|supplementaires?))?"
               rf"(?: (?:to|on|onto|au|a|sur|sur le|dans le) (?:{_ART} )?(?:(?P<l>[a-z ]+?) )?{_TIMER}"
               rf"(?: (?:des|du|de la|de|pour les|pour le|pour la|pour) ?(?P<l2>[a-z ]+))?)?$"),
    re.compile(rf"^(?:extend|increase|lengthen|prolonge|rallonge) (?:{_ART} )?(?:(?P<l>[a-z ]+?) )?{_TIMER} (?:by|of|de) (?P<d>.+)$"),
    re.compile(rf"^(?:another|encore) (?P<d>.+?)(?: (?:on|to|sur|au) (?:{_ART} )?(?:(?P<l>[a-z ]+?) )?{_TIMER})?$"),
    re.compile(rf"^(?:add |give it |give me )?(?:an? )?(?P<d>[a-z0-9 ]+?) more(?: (?P<u>minutes?|seconds?|hours?))?"
               rf"(?: (?:on|to) (?:{_ART} )?(?:(?P<l>[a-z ]+?) )?{_TIMER})?$"),
]
#: Less time (Home Assistant's "decrease timer", 3 Dec): "remove 2 minutes from the timer", "take 5 minutes off the
#: pasta timer", "decrease the timer by 1 minute", "enlève 2 minutes au minuteur". Looked at before cancelling ("remove
#: the timer" is a cancel: no length in it).
_LESS = [
    re.compile(rf"^(?:remove|take|take off|subtract|knock off|knock|minus|enleve|enlever|retire|retirer|retranche|ote|"
               rf"oter|enleves|retires)(?: off)? (?P<d>.+?)(?: off)?(?: (?:from|off|of|au|du|a|sur|de) (?:{_ART} )?"
               rf"(?:(?P<l>[a-z ]+?) )?{_TIMER}(?: (?:des|du|de la|de|pour les|pour le|pour la|pour) ?(?P<l2>[a-z ]+))?)?$"),
    re.compile(rf"^(?:decrease|reduce|shorten|cut|lower|diminue|diminuer|reduis|reduire|raccourcis|raccourcir) "
               rf"(?:{_ART} )?(?:(?P<l>[a-z ]+?) )?{_TIMER} (?:by|of|de) (?P<d>.+)$"),
]
_ALARM_SET = [
    (True, re.compile(r"^(?:wake|get) (?:me|us)(?: up)? (?:at|for|a) (?P<t>.+)$")),
    (True, re.compile(r"^(?:reveille|reveiller|reveillez|reveillez) (?:moi|nous)(?: demain)? (?:a|pour) (?P<t>.+)$")),
    (False, re.compile(rf"^(?:{_SET} )?(?:an |my |the |a |une |un |mon |le |l )?(?:alarm|alarme|reveil)"
                       rf"(?: clock)?(?: for| at| to| a| pour| sur)? (?:tomorrow (?:at |morning at )?|demain (?:a |matin a )?)?(?P<t>.+)$")),
]
#: What stops a ringing timer (only while one rings: otherwise these words mean something else).
_STOP = re.compile(r"^(?:stop|stop it|stop that|stop now|ok|okay|ok stop|okay stop|thanks|thank you|thank you very much|"
                   r"cheers|got it|enough|dismiss|silence|quiet|be quiet|shut up|turn it off|switch it off|shut it off|"
                   r"done|im coming|coming|all right|alright|yes|yeah|i heard you|i know|stop (?:the )?(?:timer|alarm|"
                   r"ringing|beeping|noise)|stop (?:the |my )?(?P<l>[a-z ]+?) (?:timer|alarm)|"
                   r"arrete|arrete ca|arrete toi|arrete le minuteur|arrete l alarme|arrete le reveil|stop merci|c est bon|"
                   r"merci|ok merci|d accord|ca suffit|silence|tais toi|coupe|coupe le|chut|oui|c est fait|je sais|j arrive)$")
#: "set a timer" with no length: a question back would need the model's kind of turn; it goes to the agent.
_TIMER_WORD = re.compile(rf"\b{_TIMERISH}\b")


def _label_of(m: "re.Match[str]") -> str:
    d = m.groupdict()
    for k in ("l", "l2"):
        got = d.get(k)
        if got:
            lab = clean_label(got)
            if lab:
                return lab
            if lab is None and parse_duration(got) is None:
                return "\0"                           # something said that is not a name: not ours
            if lab is None:
                return f"#{parse_duration(got)}"      # "the 10 minute timer": by its length
    return ""


def parse(text: Any) -> Optional[Command]:
    """A timer command, confidently, or None (then it is not ours: the agent answers)."""
    s = normalise(text)
    if not s or len(s.split()) > MAX_WORDS:
        return None
    lang = lang_of(s)
    toks = s.split()

    def out(c: Optional[Command]) -> Optional[Command]:
        if c is not None:
            c.lang = lang
        return c

    for pat in _LESS:
        m = pat.match(s)
        if m:
            d = m.group("d").strip()
            secs = parse_duration(f"1 {d}" if d in _UNIT else d)
            lab = _label_of(m)
            if secs is not None and lab != "\0":
                return out(Command("less", seconds=secs, label=lab))
    for every, pat in _CANCEL:
        m = pat.match(s)
        if m:
            what = m.groupdict().get("w") or ""
            alarm = bool(re.fullmatch(_ALARM, what))
            if every:
                return out(Command("cancel", every=True, alarm=alarm))
            lab = _label_of(m)
            if lab == "\0":
                continue
            return out(Command("cancel", label=lab, alarm=alarm))
    for pat in _PAUSE:
        m = pat.match(s)
        if m:
            lab = _label_of(m)
            if lab != "\0":
                return out(Command("pause", label=lab))
    for pat in _RESUME:
        m = pat.match(s)
        if m:
            lab = _label_of(m)
            if lab != "\0":
                return out(Command("resume", label=lab))
    if _LIST.match(s):
        return out(Command("list", alarm=bool(re.search(rf"\b{_ALARM}\b", s))))
    for pat in _LEFT:
        m = pat.match(s)
        if m:
            lab = _label_of(m)
            if lab == "\0":
                continue
            return out(Command("left", label=lab))
    for pat in _ADD:
        m = pat.match(s)
        if m:
            d = m.group("d").strip()
            d = f"1 {d}" if d in _UNIT else f"{d} {m.groupdict().get('u') or ''}".strip()
            secs = parse_duration(d)
            lab = _label_of(m)
            if secs is not None and lab != "\0":
                return out(Command("add", seconds=secs, label=lab))
    for morning, pat in _ALARM_SET:
        m = pat.match(s)
        if m:
            clock = parse_clock(m.group("t"))
            if clock is not None:
                return out(Command("alarm", clock=clock, morning=morning or "morning" in toks or "matin" in toks,
                                   alarm=True))
    # Setting one: "<verb> … timer …".
    got = _set_said(toks)
    if got is None:
        # What speech to text made of "timer" ("a three minute time off for the eggs"), or no timer word at all
        # ("start three minutes for the eggs"): only in a timer word's place, after a set verb (7 Dec).
        mended = mend(toks)
        got = _set_said(mended) if mended is not None else None
    return out(got)


def _set_said(toks: List[str]) -> Optional[Command]:
    hits = [i for i, t in enumerate(toks) if re.fullmatch(_TIMER, t) or (t == "compte" and toks[i + 1:i + 3] == ["a", "rebours"])]
    if len(hits) == 1:
        i = hits[0]
        before, after = toks[:i], toks[i + (3 if toks[i] == "compte" else 1):]
        verb = re.match(rf"^{_SET}\b ?", " ".join(before))
        rest_before = " ".join(before)[verb.end():].split() if verb else before
        if not verb and before and before[0] in ("cancel", "stop", "what", "why", "how", "is", "does", "did", "the",
                                                 "my", "when", "where", "who", "can", "fix", "buy", "find"):
            return None
        if not verb:
            rest_before = _garbled_start(before)
        got = _set_from(rest_before, after)
        if got is not None and got.seconds is not None:
            return got
    return None


# 7 Dec, speaker test "timer_garbled_start" (gateway/speaker_tests.py): "Start a one minute timer" was heard as "It's
# not a one minute timer", and the agent was asked. One or two unclear words before "a/an <length> ... timer" are
# taken as a clipped "start"; never words that ask, say no or cancel ("don't", "what", "is there", "how long").
_GARBLE_NEVER = {"dont", "do", "does", "did", "didnt", "doesnt", "cancel", "stop", "end", "delete", "remove", "kill",
                 "what", "whats", "which", "why", "how", "when", "where", "who", "is", "are", "was", "were", "isnt",
                 "there", "theres", "any", "no", "never", "nothing", "can", "could", "would", "will", "should", "if",
                 "had", "have", "has", "long", "left", "much", "still", "pas", "ne", "annule", "arrete", "quel",
                 "quelle", "combien", "est", "y", "got", "get", "need", "want", "like", "use", "used", "set"}


def _garbled_start(before: List[str]) -> List[str]:
    """``before`` (no set verb) without one or two unclear words in front of "a/an <length>", when the speaker test
    is on and none of them asks, says no or cancels; else ``before`` as it is."""
    try:
        from gateway import speaker_tests
        if not speaker_tests.on("timer_garbled_start"):
            return before
    except Exception:
        return before
    for k in (1, 2):
        if len(before) > k + 1 and before[k] in ("a", "an", "un", "une") and parse_duration(before[k + 1:k + 3]) is not None \
                and not any(w in _GARBLE_NEVER for w in before[:k]) and before[0] not in ("not", "no", "never"):
            return before[k:]
    return before


# ── "timer", misheard (7 Dec) ───────────────────────────────────────────────────────────────────
# Speech to text heard "timer" as "time off" in a request for a three and a half minute timer for the noodles. The
# agent then said it had set the timer and had not. What Whisper-style recognisers make of "timer", taken as a
# timer word only in the place a timer word takes: right after a set verb and a length ("set a 5 minute time
# her"), or right after a set verb, before "for <length>" ("set a time off for 5 minutes"). "What time is it",
# "time off work for 3 days", "take some time off" stay what they are.
MISHEARD = (("time", "off"), ("time", "of"), ("time", "her"), ("time", "a"), ("time", "er"), ("time", "mer"),
            ("tie", "mer"), ("timer", "s"), ("timor",), ("tymer",), ("timmer",))
#: The verbs a mended request must start with (narrower than _SET: "i need 5 minutes time off" is not a timer).
_MEND_VERB = ("set", "start", "put on", "put", "make", "create", "begin", "mets", "met", "lance", "demarre", "regle")
#: … and those that may set one with no timer word at all ("start three minutes for the eggs"); not "run" or
#: "make" ("run 5 minutes for the warm up").
_BARE_VERB = ("set", "start", "put on", "put", "mets", "met", "lance", "demarre")
_FOR_LABEL = ("for", "pour")


def _verb(toks: Sequence[str], verbs: Sequence[str]) -> int:
    """How many words the set verb at the start takes (0: none of ``verbs``)."""
    for v in sorted(verbs, key=len, reverse=True):
        w = v.split()
        if list(toks[:len(w)]) == w:
            return len(w)
    return 0


def mend(toks: Sequence[str]) -> Optional[List[str]]:
    """The words with a misheard "timer" put right (or "timer" put in, where a set verb, a length and "for the
    <name>" say it is one), or None when nothing here is a misheard timer request."""
    toks = list(toks)
    v = _verb(toks, _MEND_VERB)
    if not v:
        return None
    for i in range(v, len(toks)):
        for m in MISHEARD:
            if tuple(toks[i:i + len(m)]) != m:
                continue
            if m == ("timer", "s"):
                return toks[:i + 1] + toks[i + 2:]
            before = toks[v:i]
            while before and before[0] in ("a", "an", "the", "me", "us", "un", "une", "le"):
                before = before[1:]
            after = toks[i + len(m):]
            fixed = toks[:i] + ["timer"] + after
            if before and parse_duration(before) is not None:
                return fixed                       # "start a three minute time off for the eggs"
            if not before:
                # "set a time off for 5 minutes (for the eggs)"; "set a time of 10 minutes" ("timer of")
                rest = after[1:] if after[:1] in (["for"], ["of"], ["de"], ["pour"]) else \
                    after if m[-1] in ("of", "off") else []
                if any(parse_duration(rest[:k]) is not None for k in range(len(rest), 0, -1)):
                    return fixed
            return None
    # No timer word: "<verb> [a] <length> for [the] <name>".
    v = _verb(toks, _BARE_VERB)
    if not v or any(re.fullmatch(_TIMERISH, t) for t in toks):
        return None
    for k in range(v + 1, len(toks) - 1):
        if toks[k] not in _FOR_LABEL:
            continue
        length = toks[v:k]
        while length and length[0] in ("a", "an", "un", "une") and parse_duration(length) is None:
            length = length[1:]
        label = clean_label(" ".join(toks[k + 1:]))
        if length and label and parse_duration(length) is not None and any(t in _UNIT for t in length):
            return toks[:k] + ["timer"] + toks[k:]
    return None


_LABEL_END = {"because", "as", "since", "so", "they", "theyre", "it", "its", "which", "that", "while", "when", "please",
              "now", "then", "and", "but", "car", "parce", "qui", "quand", "et", "ils", "elles"}


def parse_loose(text: Any) -> Optional[Command]:
    """A new timer or alarm somewhere in longer words, for when an agent said it set one and did not (7 Dec): the
    request as a whole (:func:`parse`), else each part of it between commas and full stops, else each run of words
    from a set verb to the end. Only ``set`` and ``alarm``; None otherwise. Looser than :func:`parse` on purpose:
    it is used only where the agent's own answer already says a timer was wanted."""
    def new(c: Optional[Command]) -> Optional[Command]:
        return c if c is not None and c.action in ("set", "alarm") else None
    got = new(parse(text))
    if got is not None:
        return got
    for part in re.split(r"[,.;!?\n]+|\s+(?:and|then|et|puis)\s+(?=(?:set|start|put|mets|lance)\b)", plain(text).lower()):
        got = new(parse(part))
        if got is not None:
            return got
    toks = normalise(text).split()
    starts = {"set", "start", "put", "make", "create", "begin", "mets", "met", "lance", "demarre", "regle", "wake"}
    for i, t in enumerate(toks):
        if t in starts:
            got = new(parse(" ".join(toks[i:i + MAX_WORDS])))
            if got is not None:
                return got
    # Last: a timer word (or a misheard one) and exactly one length anywhere, the name after "for" ("start the timer
    # thing, three minutes, it's for the eggs").
    if len(toks) > 60 or not (any(re.fullmatch(_TIMER, t) for t in toks) or
                              any(tuple(toks[i:i + len(m)]) == m for m in MISHEARD for i in range(len(toks)))):
        return None
    spans = []
    i = 0
    while i < len(toks):
        hit = next((j for j in range(min(len(toks), i + 8), i, -1)
                    if toks[j - 1] in _UNIT and parse_duration(toks[i:j]) is not None), None)
        if hit is not None and toks[i] not in ("for", "pour"):
            spans.append((i, hit))
            i = hit
        else:
            i += 1
    lengths = {parse_duration(toks[a:b]) for a, b in spans}
    if len(lengths) != 1:
        return None                                   # none, or two different lengths: not for Logos to choose
    label = ""
    for k, t in enumerate(toks):
        if t in ("for", "pour") and not any(a <= k < b for a, b in spans):
            words = toks[k + 1:k + 1 + MAX_LABEL_WORDS + 1]
            cut = next((n for n, w in enumerate(words) if w in _LABEL_END), len(words))
            words = words[:cut]
            label = next((lab for n in range(len(words), 0, -1) for lab in [clean_label(" ".join(words[:n]))] if lab), "")
            if label:
                break
    return Command("set", seconds=lengths.pop(), label=label, lang=lang_of(" ".join(toks)))


def is_stop(text: Any) -> Tuple[bool, str]:
    """Words that stop a ringing timer: (yes or no, the timer's name if one was said)."""
    s = normalise(text) or plain(text).lower().strip(" .!?")
    if s in ("", "ok", "okay"):
        s = plain(text).lower().strip(" .!?,") or s
    m = _STOP.match(s)
    if not m:
        return False, ""
    lab = clean_label(m.groupdict().get("l") or "") or ""
    return True, lab


#: While one rings, words made only of these stop it (3 Dec: "Hey Home, stop" went to the model): "stop stop",
#: "cancel it", "turn the timer off", "that's enough", "silence the alarm". At least one of _STOP_VERBS must be there.
_STOP_VERBS = {"stop", "cancel", "enough", "silence", "dismiss", "quiet", "off", "end", "kill", "shush", "mute",
               "arrete", "arreter", "annule", "annuler", "coupe", "couper", "eteins", "suffit", "chut", "stopper"}
_STOP_FILL = {"the", "my", "it", "that", "this", "now", "please", "ok", "okay", "all", "timer", "timers", "alarm",
              "alarms", "ringing", "noise", "sound", "beeping", "turn", "switch", "shut", "thats", "thanks", "thank",
              "you", "right", "alright", "yes", "yeah", "le", "la", "les", "l", "ce", "ca", "minuteur", "minuteurs",
              "alarme", "reveil", "merci", "c", "est", "bon", "tout", "toi", "oui", "and", "so", "just", "go",
              "hey", "hi"}


def stops_ringing(text: Any, names: Sequence[str] = ()) -> bool:
    """While a timer rings: are these words a stop? :func:`is_stop`, or only stop words and fillers ("stop stop",
    "cancel it", "okay Home, stop"). ``names``: the agent's spoken names, also allowed ("home")."""
    if is_stop(text)[0]:
        return True
    words = normalise(text).split() or plain(text).lower().split()
    allowed = _STOP_FILL | {w for n in names for w in normalise(n).split()}
    return bool(words) and len(words) <= 8 and all(w in _STOP_VERBS or w in allowed for w in words) \
        and any(w in _STOP_VERBS for w in words)


def timerish(text: Any) -> bool:
    """The words mention a timer or an alarm at all."""
    return bool(_TIMER_WORD.search(normalise(text)))


# ── which one ("The pasta one or the eggs one?") ─────────────────────────────────────────────

_BOTH = re.compile(r"^(?:both|all|all of them|both of them|the two|every one|everything|all three|les deux|tous|toutes|"
                   r"tous les deux|toutes les deux|tout)(?: of them| les deux| timers| minuteurs)?$")
_NEITHER = re.compile(r"^(?:neither|none|none of them|neither of them|never mind|nevermind|no|nope|forget it|cancel|"
                      r"aucun|aucune|ni l un ni l autre|non|laisse tomber|rien|oublie)$")
_ORDINAL = {"first": 0, "1st": 0, "premier": 0, "premiere": 0, "second": 1, "2nd": 1, "deuxieme": 1, "seconde": 1,
            "third": 2, "3rd": 2, "troisieme": 2, "last": -1, "dernier": -1, "derniere": -1}


def same_label(a: str, b: str) -> bool:
    """"pasta" and "the pasta", "egg" and "eggs", "pates" and "pâtes"."""
    def key(x: str) -> str:
        words = [w for w in normalise(x).split() if w not in _LABEL_DROP]
        return " ".join(w[:-1] if len(w) > 3 and w.endswith(("s", "x")) else w for w in words)
    ka, kb = key(a), key(b)
    return bool(ka) and ka == kb


def pick(text: Any, timers: Sequence["Timer"]) -> Optional[List["Timer"]]:
    """The answer to "Which one?": the timers it names ([] for "neither"), or None when it is not an answer."""
    s = normalise(text)
    s = re.sub(r"^(?:the|le|la|celui|celle|ce|cette)\s+", "", s)
    s = re.sub(r"\s+(?:one|timer|minuteur|alarm)$", "", s)
    s = re.sub(r"^(?:des|du|de la|de l|de|pour les|pour le|pour la)\s+", "", s)
    if not s:
        return None
    if _BOTH.match(s):
        return list(timers)
    if _NEITHER.match(s):
        return []
    words = s.split()
    if len(words) <= 2 and words[0] in _ORDINAL:
        i = _ORDINAL[words[0]]
        return [timers[i]] if -len(timers) <= i < len(timers) else None
    named = [t for t in timers if t.label and same_label(t.label, s)]
    if named:
        return named
    secs = parse_duration(s) or parse_duration(s + " minutes") if s.split()[0] not in ("a", "an") else parse_duration(s)
    if secs:
        sized = [t for t in timers if t.duration == secs]
        if sized:
            return sized
    return None


# ── the timers ───────────────────────────────────────────────────────────────────────────────

@dataclass
class Timer:
    id: str
    label: str                        # "pasta"; "" for none
    duration: int                     # seconds, as set (an alarm: from when it was set)
    end: float                        # when it rings (wall clock); while paused, when it would have
    who: str = ""                     # the login of who set it; "" for someone at the speaker not recognised
    where: str = ""                   # the speaker's device id, if it was set at one
    agent: str = ""                   # the agent whose speaker or chat it was set through
    household: str = ""
    lang: str = "en"
    kind: str = "timer"               # timer or alarm
    state: str = RUNNING
    left: Optional[float] = None      # seconds left, while paused
    created: float = 0.0
    rang_at: Optional[float] = None
    last_ring: Optional[float] = None
    rings: int = 0
    finished: Optional[float] = None  # stopped, or rang out
    how: str = ""                     # "stopped", "rang_out", "cancelled"
    said: str = ""                    # the label with its accents, for saying it ("pâtes")
    # A routine's timer step (6 Dec, gateway/routines.py): what comes after it. Such a timer does not ring:
    # when it ends it is done, and the steps kept here are run (gateway/routines_api.py). Cancelled, they are not.
    then: Optional[Dict[str, Any]] = None

    def remaining(self, now: float) -> float:
        if self.state == PAUSED:
            return max(0.0, float(self.left or 0))
        if self.state in (RINGING, DONE):
            return 0.0
        return max(0.0, self.end - now)

    def view(self, now: float) -> Dict[str, Any]:
        return {"id": self.id, "label": self.said or self.label, "kind": self.kind, "duration": self.duration,
                "end": round(self.end, 1), "left": round(self.remaining(now), 1), "state": self.state, "who": self.who,
                "where": "speaker" if self.where else "", "agent": self.agent, "rang_at": self.rang_at,
                "created": self.created}


@dataclass
class Event:
    """What :meth:`Store.tick` found: a timer started ringing (``first``), rings again, or rang out; or (6 Dec) an
    routine's timer ended, and its next steps are due (``then``)."""
    timer: Timer
    kind: str                         # "ring", "rang_out" or "then"
    first: bool = False


def store_path(env: Mapping[str, str]) -> Path:
    return Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos") / FILE


class Store:
    """The timers, in memory and in ``<LOGOS_HOME>/timers.json`` (0600), written whole on every change."""

    def __init__(self, path: Optional[Path], clock: Callable[[], float] = time.time):
        self.path = path
        self.clock = clock
        self.lock = threading.RLock()
        self.timers: Dict[str, Timer] = {}
        self._read()

    def _read(self) -> None:
        if self.path is None:
            return
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return
        known = set(Timer.__dataclass_fields__)
        for row in (data.get("timers") if isinstance(data, dict) else None) or []:
            try:
                t = Timer(**{k: v for k, v in row.items() if k in known})
            except TypeError:
                continue
            if t.state in LIVE or t.state == DONE:
                self.timers[t.id] = t

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"version": 1, "timers": [asdict(t) for t in self.timers.values()]}, f, indent=1,
                      ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    # reading

    def live(self, household: Optional[str] = None, who: Optional[str] = None,
             agent: Optional[str] = None) -> List[Timer]:
        """Running, paused and ringing timers of a household (and those ``who`` set elsewhere), soonest first.
        "" is no household (7 Dec review: not one shared by everyone outside one): only ``who``'s then.
        ``agent`` (17 Dec): also the timers that agent set for no household and no person (an agent with neither,
        such as the model tests' bench agent: before, its timers were kept and no list ever showed them)."""
        with self.lock:
            out = [t for t in self.timers.values() if t.state in LIVE
                   and (household is None or (household and t.household == household) or (who and t.who == who)
                        or (agent and t.agent == agent and not t.household and not t.who))]
        return sorted(out, key=lambda t: (t.state != RINGING, t.end if t.state != PAUSED else self.clock() + (t.left or 0)))

    def ringing(self, household: Optional[str] = None) -> List[Timer]:
        return [t for t in self.live(household) if t.state == RINGING]

    def get(self, tid: str) -> Optional[Timer]:
        with self.lock:
            return self.timers.get(tid)

    def find(self, household: Optional[str], label: str = "", who: Optional[str] = None,
             kind: Optional[str] = None, agent: Optional[str] = None) -> List[Timer]:
        """The live timers a name points at: by name ("pasta"), by length ("#600"), or all when no name."""
        got = [t for t in self.live(household, who, agent) if kind is None or t.kind == kind]
        if label.startswith("#"):
            secs = int(label[1:])
            return [t for t in got if t.duration == secs]
        if label:
            return [t for t in got if t.label and same_label(t.label, label)]
        return got

    # changing

    def add(self, seconds: int, label: str = "", who: str = "", where: str = "", agent: str = "",
            household: str = "", lang: str = "en", kind: str = "timer", end: Optional[float] = None,
            said: str = "", then: Optional[Mapping[str, Any]] = None) -> Timer:
        now = self.clock()
        with self.lock:
            if len(self.live(household, None if household else who,
                             agent if not household and not who else None)) >= MAX_TIMERS:
                raise ValueError("too many timers")
            t = Timer(id=secrets.token_hex(5), label=str(label or "")[:40], duration=int(seconds),
                      end=end if end is not None else now + int(seconds), who=who, where=where, agent=agent,
                      household=household, lang=lang, kind=kind, created=now, said=str(said or label or "")[:40],
                      then=dict(then) if then else None)
            self.timers[t.id] = t
            self.save()
            return t

    def cancel(self, tid: str) -> Optional[Timer]:
        with self.lock:
            t = self.timers.get(tid)
            if t is None or t.state not in LIVE:
                return None
            t.state, t.finished, t.how = DONE, self.clock(), "cancelled" if t.state != RINGING else "stopped"
            self.save()
            return t

    def stop(self, tid: str) -> Optional[Timer]:
        """A ringing one, stopped (anything else: cancelled)."""
        return self.cancel(tid)

    def pause(self, tid: str) -> Optional[Timer]:
        with self.lock:
            t = self.timers.get(tid)
            if t is None or t.state != RUNNING:
                return None
            t.left, t.state = max(0.0, t.end - self.clock()), PAUSED
            self.save()
            return t

    def resume(self, tid: str) -> Optional[Timer]:
        with self.lock:
            t = self.timers.get(tid)
            if t is None or t.state != PAUSED:
                return None
            t.end, t.state, t.left = self.clock() + float(t.left or 0), RUNNING, None
            self.save()
            return t

    def shorten(self, tid: str, seconds: int) -> Optional[Timer]:
        """Less time (running or paused); at least a second is left, so taking off more than is left rings it now."""
        with self.lock:
            t = self.timers.get(tid)
            if t is None or t.state not in (RUNNING, PAUSED):
                return None
            now = self.clock()
            if t.state == PAUSED:
                t.left = max(1.0, float(t.left or 0) - seconds)
            else:
                t.end = max(now + 1, t.end - seconds)
            t.duration = max(1, int(t.duration - seconds))
            self.save()
            return t

    def extend(self, tid: str, seconds: int) -> Optional[Timer]:
        """More time: a ringing one starts again with just that."""
        with self.lock:
            t = self.timers.get(tid)
            if t is None or t.state not in LIVE:
                return None
            now = self.clock()
            if t.state == PAUSED:
                t.left = min(MAX_S, float(t.left or 0) + seconds)
            elif t.state == RINGING:
                t.end, t.state, t.rang_at, t.last_ring, t.rings = now + seconds, RUNNING, None, None, 0
            else:
                t.end = min(now + MAX_S, t.end + seconds)
            t.duration = int(t.duration + seconds)
            self.save()
            return t

    def tick(self) -> List[Event]:
        """What is due now: timers that end (ringing from now), ringing ones to say again, ringing ones that have
        rung for ``RING_FOR_S`` (then done), a routine's timer whose next steps are due. Old finished ones are
        dropped."""
        now = self.clock()
        out: List[Event] = []
        changed = False
        with self.lock:
            for t in list(self.timers.values()):
                if t.state == RUNNING and t.end <= now and t.then:
                    t.state, t.finished, t.how = DONE, now, "continued"      # a routine's: no ring, its steps go on
                    out.append(Event(t, "then"))
                    changed = True
                elif t.state == RUNNING and t.end <= now:
                    t.state, t.rang_at, t.last_ring, t.rings = RINGING, now, now, 1
                    out.append(Event(t, "ring", first=True))
                    changed = True
                elif t.state == RINGING:
                    if now - float(t.rang_at or now) >= RING_FOR_S:
                        t.state, t.finished, t.how = DONE, now, "rang_out"
                        out.append(Event(t, "rang_out"))
                        changed = True
                    elif now - float(t.last_ring or 0) >= RING_EVERY_S:
                        t.last_ring, t.rings = now, t.rings + 1
                        out.append(Event(t, "ring"))
                        changed = True
                elif t.state == DONE and now - float(t.finished or 0) >= KEEP_DONE_S:
                    del self.timers[t.id]
                    changed = True
            if changed:
                self.save()
        return out

    def next_due(self) -> float:
        """Seconds until something needs :meth:`tick` (at most 30)."""
        now = self.clock()
        waits = [30.0]
        with self.lock:
            for t in self.timers.values():
                if t.state == RUNNING:
                    waits.append(t.end - now)
                elif t.state == RINGING:
                    waits.append(float(t.last_ring or now) + RING_EVERY_S - now)
                    waits.append(float(t.rang_at or now) + RING_FOR_S - now)
        return max(0.05, min(waits))


# ── what is said ─────────────────────────────────────────────────────────────────────────────

def length_words(seconds: float, lang: str = "en", exact: bool = False) -> str:
    """"8 minutes", "1 hour and 20 minutes", "45 seconds", "3 minutes and 10 seconds" (under ten minutes, or
    ``exact``), "2 heures et 15 minutes"."""
    s = int(round(seconds))
    fr = lang == "fr"
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    if s < 60:
        return f"{s} seconde{'s' if s != 1 else ''}" if fr else f"{s} second{'s' if s != 1 else ''}"
    if h == 0 and (exact or m < 10) and sec:
        if fr:
            return f"{m} minute{'s' if m != 1 else ''} et {sec} seconde{'s' if sec != 1 else ''}"
        return f"{m} minute{'s' if m != 1 else ''} and {sec} second{'s' if sec != 1 else ''}"
    if not exact and sec >= 30 and h == 0 and m >= 10:
        m += 1
    parts = []
    if h:
        parts.append(f"{h} heure{'s' if h != 1 else ''}" if fr else f"{h} hour{'s' if h != 1 else ''}")
    if m:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    if h and not m and sec and exact:
        parts.append(f"{sec} seconde{'s' if sec != 1 else ''}" if fr else f"{sec} second{'s' if sec != 1 else ''}")
    return (" et " if fr else " and ").join(parts) if parts else ("0 seconde" if fr else "0 seconds")


def name_of(t: Timer, lang: str = "en") -> str:
    """How a timer is called aloud: "the pasta timer", "the 10-minute timer", "your alarm"."""
    lab = t.said or t.label
    if lang == "fr":
        if t.kind == "alarm":
            return "le réveil"
        return f"le minuteur « {lab} »" if lab else f"le minuteur de {length_words(t.duration, 'fr')}"
    if t.kind == "alarm":
        return "your alarm"
    if lab:
        return f"the {lab} timer"
    adj = adjective(t.duration)
    return f"the {adj} timer" if adj else f"the timer of {length_words(t.duration)}"


def adjective(seconds: int) -> str:
    """"10-minute", "90-second", "2-hour" for a length in one unit; "" otherwise (1 hour 20)."""
    s = int(seconds)
    if s < 60 or (s < 120 and s % 60):
        return f"{s}-second"
    if s % 60:
        return ""
    if s % 3600 == 0:
        return f"{s // 3600}-hour"
    if s < 3600 and s % 60 == 0:
        return f"{s // 60}-minute"
    return ""


def one_of(t: Timer, lang: str = "en") -> str:
    """In a question: "the pasta one", "the 10-minute one", "celui des pâtes"."""
    lab = t.said or t.label
    if lang == "fr":
        return f"« {lab} »" if lab else f"celui de {length_words(t.duration, 'fr')}"
    return f"the {lab} one" if lab else name_of(t, "en").replace(" timer", " one")


def said_set(t: Timer, lang: str = "en") -> str:
    lab = t.said or t.label
    if lang == "fr":
        return (f"Minuteur « {lab} », {length_words(t.duration, 'fr')}, c'est parti." if lab
                else f"{length_words(t.duration, 'fr').capitalize()}, c'est parti.")
    return (f"{lab.capitalize()} timer, {length_words(t.duration)}, starting now." if lab
            else f"{length_words(t.duration).capitalize()}, starting now.")


def clock_words(at: datetime, now: datetime, lang: str = "en") -> str:
    day = "" if at.date() == now.date() else (" demain" if lang == "fr" else " tomorrow")
    if lang == "fr":
        return f"{at.hour} h {at.minute:02d}{day}" if at.minute else f"{at.hour} h{day}"
    h12 = at.hour % 12 or 12
    ampm = "AM" if at.hour < 12 else "PM"
    return (f"{h12}:{at.minute:02d} {ampm}" if at.minute else f"{h12} {ampm}") + day


def said_alarm(at: datetime, now: datetime, lang: str = "en") -> str:
    return f"Réveil à {clock_words(at, now, 'fr')}." if lang == "fr" else f"Alarm set for {clock_words(at, now)}."


def said_left(timers: Sequence[Timer], now: float, lang: str = "en", asked: str = "") -> str:
    fr = lang == "fr"
    if not timers:
        if asked and not asked.startswith("#"):
            return f"Il n'y a pas de minuteur « {asked} »." if fr else f"There's no {asked} timer."
        return "Aucun minuteur en cours." if fr else "You have no timers running."
    parts = []
    for t in timers:
        if t.state == RINGING:
            parts.append(f"{name_of(t, lang).capitalize()} sonne." if fr else f"{name_of(t, lang).capitalize()} is going off now.")
        elif t.kind == "alarm":
            at = datetime.fromtimestamp(t.end)
            parts.append(f"Réveil à {clock_words(at, datetime.fromtimestamp(now), 'fr')}." if fr
                         else f"Your alarm is set for {clock_words(at, datetime.fromtimestamp(now))}.")
        else:
            left = length_words(t.remaining(now), lang, exact=t.remaining(now) < 600)
            paused = (", en pause" if fr else ", paused") if t.state == PAUSED else ""
            if len(timers) == 1:
                parts.append(f"Il reste {left} sur {name_of(t, 'fr')}{paused}." if fr
                             else f"{left[0].upper()}{left[1:]} left on {name_of(t)}{paused}.")
            else:
                who = (t.said or t.label or length_words(t.duration, lang))
                parts.append(f"{who.capitalize()} : il reste {left}{paused}." if fr
                             else f"{who[0].upper()}{who[1:]}: {left} left{paused}.")
    return " ".join(parts)


def said_list(timers: Sequence[Timer], now: float, lang: str = "en") -> str:
    fr = lang == "fr"
    if not timers:
        return "Aucun minuteur en cours." if fr else "You have no timers."
    n = len(timers)
    head = (f"{n} minuteur{'s' if n > 1 else ''}. " if fr else f"{n} timer{'s' if n > 1 else ''}. ") \
        if any(t.kind == "timer" for t in timers) else ""
    return head + said_left(timers, now, lang)


def said_question(timers: Sequence[Timer], lang: str = "en") -> str:
    names = [one_of(t, lang) for t in timers]
    if lang == "fr":
        joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " ou " + names[-1]
        return f"Lequel : {joined} ?"
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
    return joined[0].upper() + joined[1:] + "?"


def said_done(t: Timer, lang: str = "en") -> str:
    """What the speaker says while it rings."""
    if t.kind == "alarm":
        return "C'est l'heure : réveil !" if lang == "fr" else "It's time: your alarm is going off."
    lab = t.said or t.label
    if lang == "fr":
        return f"Le minuteur « {lab} » est terminé." if lab else "Le minuteur est terminé."
    if lab:
        return f"Your {lab} timer is done."
    adj = adjective(t.duration)
    return f"Your {adj} timer is done." if adj else f"Your timer of {length_words(t.duration)} is done."


def said_change(action: str, timers: Sequence[Timer], now: float, lang: str = "en", added: int = 0) -> str:
    fr = lang == "fr"
    if not timers:
        return "Aucun minuteur à changer." if fr else "There's no timer to change."
    if action in ("cancel", "stop"):
        if len(timers) > 1:
            return f"{len(timers)} minuteurs annulés." if fr else f"All {len(timers)} timers cancelled." \
                if not all(t.kind == "alarm" for t in timers) else f"All {len(timers)} alarms cancelled."
        t = timers[0]
        if action == "stop":            # 3 Dec: say what stopped ("Timer stopped.")
            if t.kind == "alarm":
                return "Réveil arrêté." if fr else "Alarm stopped."
            return "Minuteur arrêté." if fr else "Timer stopped."
        if t.kind == "alarm":
            return "Réveil annulé." if fr else "Alarm cancelled."
        lab = t.said or t.label
        if fr:
            return f"Minuteur « {lab} » annulé." if lab else "Minuteur annulé."
        return f"{lab.capitalize()} timer cancelled." if lab else "Timer cancelled."
    t = timers[0]
    left = length_words(t.remaining(now), lang, exact=t.remaining(now) < 600)
    lab = t.said or t.label
    if action == "pause":
        return (f"En pause, il reste {left}." if fr else
                f"{(lab.capitalize() + ' timer') if lab else 'Timer'} paused, {left} left.")
    if action == "resume":
        return (f"C'est reparti, il reste {left}." if fr else
                f"{(lab.capitalize() + ' timer') if lab else 'Timer'} resumed, {left} left.")
    if action == "add":
        if fr:
            return f"J'ai ajouté {length_words(added, 'fr')} : il reste {left}."
        return f"Added {length_words(added)}: {left} left{(' on the ' + lab + ' timer') if lab else ''}."
    if action == "less":
        if fr:
            return f"J'ai enlevé {length_words(added, 'fr')} : il reste {left}."
        return f"Took off {length_words(added)}: {left} left{(' on the ' + lab + ' timer') if lab else ''}."
    return ""


def original_words(text: str, label: str) -> str:
    """The label as it was written, accents and all ("pâtes" for "pates"), when it can be found; else ``label``."""
    words = re.findall(r"[^\W\d_]+", str(text or "").lower())
    want = label.split()
    for i in range(len(words) - len(want) + 1):
        if [plain(w) for w in words[i:i + len(want)]] == want:
            return " ".join(words[i:i + len(want)])
    return label
