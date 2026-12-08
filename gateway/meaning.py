"""Requests by meaning (7 Dec, speaker test ``meaning_match``): what the grammar and the names by sound miss.

"Make the kitchen as bright as it goes", "can I have the balcony light", "put Soho on in the living room": whole
sentences gateway/fast_home.py's grammar has no shape for. The heard sentence is compared with a bank of canonical
commands made from the household's catalogue (each room, light and ticked switch on and off, each light at a level,
each scene, and the household's learnt wordings), and the closest is done, only when every guard rail holds:

- **The action is in the words.** On, off, a level or a scene is read from the words themselves (:func:`cue`), never
  from the similarity: "kill" and "off" say off, "on", "can I have", "I want" say on, "as bright as it goes", "full",
  "40 percent" say a level. No cue, or two that disagree ("on" and "off"): nothing is done.
- **Never a question, a "not", or a story.** "Is the kitchen on?", "don't turn on the kitchen", "the kitchen was too
  bright yesterday", "what is Soho": nothing is done (:func:`refused`).
- **The thing is named.** Every word of the matched room's, light's, switch's or scene's name is in the sentence (or
  sounds like it, when ``names_by_sound`` is on). Only lights, scenes and ticked switches; never anything else.
- **Close, and clearly closer than the next.** The best candidate scores at least the scorer's threshold, and beats
  the next named one by its margin. Otherwise the agent answers, as before.
- **No word left over.** Every word that carries meaning is the command's name or what to do: "turn the music on in
  the kitchen", "put the kettle on in the kitchen", "the kitchen light is on" do nothing.

The scorer is pluggable. :class:`EmbedScorer` asks the Logos embedder (gateway/embed.py: bge-small-en-v1.5 on the
CPU, in the ``logos-embed`` container the vaults' search already runs) with a short timeout, the bank's vectors cached
until the catalogue or the wordings change and made in the background; :class:`TokenScorer` (synonyms and word
overlap, no model) answers whenever the embedder is not there, not warm, or slow. Pure apart from the embedder's HTTP
call; never raises to its callers. Nothing here logs or keeps what was said.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from gateway import fast_home as fh

logger = logging.getLogger(__name__)

# ── the words ────────────────────────────────────────────────────────────────────────────────

#: Phrases put into one word each before anything is compared, longest first. "full": a level of 100; "want": a
#: request that something be on, which an "off" overrules ("I want the lights off").
_PHRASES: List[Tuple["re.Pattern[str]", str]] = [(re.compile(p), r) for p, r in [
    (r"\bas (?:bright|light|high) as (?:it|they|that) (?:goes|go|gets|get|can go|can get|can be|will go)\b", " full "),
    (r"\bas (?:bright|light|high) as (?:possible|you can|can be)\b", " full "),
    (r"\b(?:all the way up|full brightness|fully bright|full blast|brightest|maximum brightness|max brightness|"
     r"maximum|max)\b", " full "),
    (r"\bhalf (?:brightness|way|bright)\b", " half "),
    (r"\b(?:light|lights) (?:up)\b", " on "),
    (r"\blights out\b", " off "),
    (r"\b(?:kill|shut off|shut down|shut|extinguish|cut)\b", " off "),
    (r"\b(?:can|could|may) (?:i|we) (?:have|get)\b|\bgive (?:me|us)\b|\bi (?:want|need|would like)\b|\bid like\b|"
     r"\b(?:i|we) (?:want|need)\b|\blets have\b", " want "),
]]
_NUMBER_WORDS = {"ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
                 "eighty": 80, "ninety": 90, "hundred": 100, "a hundred": 100, "one hundred": 100,
                 "twenty five": 25, "seventy five": 75}
_PERCENT = re.compile(r"\b(?P<n>\d{1,3}|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r") percent\b")
#: Words that carry no meaning for what or how: dropped before words are compared.
STOP = {"the", "a", "an", "my", "our", "your", "please", "pls", "thanks", "thank", "you", "i", "me", "us", "we", "it",
        "them", "can", "could", "would", "will", "to", "at", "in", "into", "of", "for", "make", "turn", "switch",
        "set", "put", "get", "have", "give", "let", "lets", "be", "just", "now", "some", "bit", "with", "up",
        "light", "lights", "lamp", "lamps", "bulb", "bulbs", "lighting", "go", "goes", "here", "there",
        "power", "flick", "flip", "scene", "mode", "all", "every", "both", "one", "ones"}
#: Anything that is not one plain request: more than one thing, a time, a story.
_MORE = re.compile(r"\b(?:and|then|also|but|remind|reminder|tomorrow|tonight|later|when|if|after|before|until|every|"
                   r"minutes?|hours?|seconds?|timer|alarm|schedule|yesterday|earlier|ago|last|was|were|been|had|used|"
                   r"because|why|think|thought|feel|felt|too|seems?|looks?|maybe|perhaps|wonder)\b")


#: The words of what to do, as :func:`tokens` gives them.
ACTION_WORDS = {"on", "off", "level"}


def canonical(text: Any) -> str:
    """The words as they are compared: normalised (gateway/fast_home.py), the phrases above made one word each."""
    s = f" {fh.normalise(text)} "
    for pat, rep in _PHRASES:
        s = pat.sub(rep, s)
    return " ".join(s.split())


def level_of(s: str) -> Optional[int]:
    """The level a canonical sentence asks for (1-100), or None."""
    m = _PERCENT.search(s)
    if m:
        raw = m.group("n")
        n = int(raw) if raw.isdigit() else _NUMBER_WORDS.get(raw)
        return n if n is not None and 1 <= n <= 100 else None
    words = set(s.split())
    if "full" in words:
        return 100
    if "half" in words:
        return 50
    return None


@dataclass
class Cue:
    action: str                       # on, off, brightness, or "" (none, or two that disagree)
    level: Optional[int] = None


def cue(text: Any) -> Cue:
    """The action the words themselves say. "On" with "off", or a level with "off": none (unclear)."""
    s = canonical(text)
    words = set(s.split())
    off = bool(words & {"off", "eteins", "eteint", "eteindre", "coupe"})
    on = bool(words & {"on", "allume", "allumer"})
    want = "want" in words
    level = level_of(s)
    if off and (on or level is not None):
        return Cue("")
    if off:
        return Cue("off")
    if level is not None:
        return Cue("brightness", level)
    if on or want:
        return Cue("on")
    return Cue("")


def refused(text: Any) -> str:
    """Why these words are never acted on by meaning ("" when they may be): a question, a "not", more than one thing
    or a story, too long."""
    s = fh.normalise(text)
    if not s or len(s.split()) > fh.MAX_WORDS:
        return "length"
    if fh.asks(text):
        return "question"
    if fh.negated(text):
        return "negation"
    if _MORE.search(s):
        return "more"
    if fh.reply_like(s) or fh.undo_kind(text)[0]:
        return "reply"
    return ""


def tokens(text: Any, canon: bool = False) -> Tuple[str, ...]:
    """The words that carry meaning: names, and on / off / want / a level (as "level")."""
    s = text if canon else canonical(text)
    out = []
    for w in _PERCENT.sub(" level ", s).split():
        w = {"full": "level", "half": "level", "allume": "on", "allumer": "on", "eteins": "off", "eteint": "off",
             "eteindre": "off"}.get(w, w)
        if w not in STOP and w not in fh.GENERIC and w != "want":
            out.append(w)
    return tuple(dict.fromkeys(out))


# ── the bank ─────────────────────────────────────────────────────────────────────────────────

@dataclass
class Entry:
    """One canonical command: what it does, the sentence an embedder compares, the words the token scorer does."""
    kind: str                          # target, scene, learned
    action: str                        # on, off, brightness, scene (a learnt one: its command's)
    text: str
    words: Tuple[str, ...]
    name: Tuple[str, ...] = ()         # the words that must be said (all of them)
    target: Any = None                 # fh.Target (target), [fh.Scene] (scene), the learnt entry (learned)
    ref: str = ""                      # what it does, for the margin: two entries of one ref are one candidate
    key: str = ""                      # a learnt one: its phrase's key


@dataclass
class Bank:
    entries: List[Entry]
    sig: str


def _switch_only(t: fh.Target) -> bool:
    return bool(t.lights) and all(l.startswith("switch.") for l in t.lights)


def _lights_only(t: fh.Target) -> bool:
    return bool(t.lights) and all(l.startswith("light.") for l in t.lights)


def build(cat: fh.Catalogue, learned: Sequence[Mapping[str, Any]] = ()) -> Bank:
    """The bank for one house: rooms, lights and switches on and off, lights at a level, scenes, and the learnt wordings
    (``learned``: fh.Library.commands(), lights, switches and scenes only)."""
    out: List[Entry] = []
    for t in cat.targets:
        if not (_lights_only(t) or _switch_only(t)):
            continue                                   # fans and anything else: never by meaning
        name = fh._meaning(fh.normalise(t.name).split())
        if not name:
            continue
        said = " ".join(name)
        noun = "" if _switch_only(t) else " lights"
        out.append(Entry("target", "on", f"turn on the {said}{noun}", name + ("on",), name, t, t.id))
        out.append(Entry("target", "off", f"turn off the {said}{noun}", name + ("off",), name, t, t.id))
        if _lights_only(t):
            out.append(Entry("target", "brightness", f"set the brightness of the {said} lights", name + ("level",),
                             name, t, t.id))
    by_name: Dict[Tuple[str, ...], List[fh.Scene]] = {}
    for sc in cat.scenes:
        by_name.setdefault(fh._bare(sc.name), []).append(sc)
    for sc in cat.scenes:
        name = fh._bare(sc.name)
        room = fh._meaning(fh._bare(sc.room))
        where = f" in the {sc.room.lower()}" if sc.room else ""
        out.append(Entry("scene", "scene", f"turn on the {sc.name.lower()} scene{where}", name + room + ("on",),
                         name, [sc], sc.id))
    for c in learned or ():
        action = str(c.get("action") or "")
        if action not in ("on", "off", "brightness", "scene"):
            continue                                   # a list command: never by meaning
        for p in c.get("phrases") or []:
            words = tokens(p.get("phrase") or "")
            if words:
                out.append(Entry("learned", action, str(p.get("phrase") or ""), words, (), dict(c), f"cmd:{c.get('id')}",
                                 str(p.get("key") or "")))
    sig = hashlib.sha1(json.dumps([[e.kind, e.action, e.text, e.ref] for e in out]).encode()).hexdigest()[:16]
    return Bank(out, sig)


# ── scorers ──────────────────────────────────────────────────────────────────────────────────

class TokenScorer:
    """No model: the share of meaningful words the sentence and the command have in common (synonyms made one word
    first, :func:`canonical`). Always there; what is used when the embedder is not."""
    name = "words"
    threshold = 0.6
    margin = 0.15

    def scores(self, heard: str, heard_words: Tuple[str, ...], bank: Bank, entries: Sequence[Entry]) -> Optional[List[float]]:
        h = set(heard_words)
        return [len(h & set(e.words)) / len(h | set(e.words)) if h or e.words else 0.0 for e in entries]


def _cos(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class EmbedScorer:
    """The Logos embedder (gateway/embed.py, ``POST <url>/embeddings``, OpenAI's shape): cosine similarity between
    the sentence and each command. ``url()``: the embedder's base address, or "" when there is none. The bank's
    vectors are made once per bank, in the background (a first request meanwhile is scored by words); a sentence's
    vector is asked for with :data:`QUERY_TIMEOUT_S`, and an embedder that failed is left alone for
    :data:`BACKOFF_S`. None from :meth:`scores`: use the words."""
    name = "embedder"
    threshold = 0.85
    margin = 0.03
    QUERY_TIMEOUT_S = 0.3
    BANK_TIMEOUT_S = 20.0
    BACKOFF_S = 60.0
    KEEP = 4

    def __init__(self, url: Callable[[], str], post: Optional[Callable[[str, List[str], float], List[List[float]]]] = None,
                 clock: Callable[[], float] = time.monotonic, background: bool = True):
        self.url = url
        self.post = post or _post
        self.clock = clock
        self.background = background
        self._vectors: Dict[str, Dict[str, List[float]]] = {}       # bank sig -> text -> vector
        self._making: set = set()
        self._down_until = 0.0
        self._lock = threading.Lock()
        self.last_ms: Optional[float] = None

    def _base(self) -> str:
        try:
            return str(self.url() or "").rstrip("/")
        except Exception:
            return ""

    def _failed(self, what: str, e: Exception) -> None:
        self._down_until = self.clock() + self.BACKOFF_S
        logger.info("meaning: the embedder did not answer for %s (%s); words are used meanwhile", what, type(e).__name__)

    def _make(self, base: str, bank: Bank) -> None:
        try:
            texts = list(dict.fromkeys(e.text for e in bank.entries))
            vecs: List[List[float]] = []
            for i in range(0, len(texts), 64):
                vecs += self.post(base, texts[i:i + 64], self.BANK_TIMEOUT_S)
            with self._lock:
                self._vectors[bank.sig] = dict(zip(texts, vecs))
                while len(self._vectors) > self.KEEP:
                    self._vectors.pop(next(iter(self._vectors)))
        except Exception as e:
            self._failed("the commands", e)
        finally:
            with self._lock:
                self._making.discard(bank.sig)

    def warm(self, bank: Bank) -> bool:
        """The bank's vectors made (now, or started in the background). True when they are there already."""
        with self._lock:
            if bank.sig in self._vectors:
                return True
            if bank.sig in self._making or self.clock() < self._down_until:
                return False
            base = self._base()
            if not base:
                return False
            self._making.add(bank.sig)
        if self.background:
            threading.Thread(target=self._make, args=(base, bank), daemon=True).start()
            return False
        self._make(base, bank)
        return bank.sig in self._vectors

    def scores(self, heard: str, heard_words: Tuple[str, ...], bank: Bank, entries: Sequence[Entry]) -> Optional[List[float]]:
        if not self.warm(bank):
            return None
        with self._lock:
            vecs = self._vectors.get(bank.sig) or {}
        base = self._base()
        if not base or self.clock() < self._down_until:
            return None
        started = time.monotonic()
        try:
            q = self.post(base, [heard], self.QUERY_TIMEOUT_S)[0]
        except Exception as e:
            self._failed("a sentence", e)
            return None
        self.last_ms = (time.monotonic() - started) * 1000
        return [_cos(q, vecs[e.text]) if e.text in vecs else 0.0 for e in entries]


def _post(base: str, texts: List[str], timeout: float) -> List[List[float]]:
    """The embedder's vectors for ``texts``, in order ("document": no instruction in front, the same for both sides)."""
    body = json.dumps({"input": list(texts), "input_type": "document"}).encode()
    req = urllib.request.Request(base + "/embeddings", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:       # noqa: S310 - the embedder on the Docker bridge
        out = json.load(r)
    rows = sorted(out["data"], key=lambda d: d.get("index", 0))
    if len(rows) != len(texts):
        raise ValueError("a different number of vectors")
    return [list(map(float, d["embedding"])) for d in rows]


# ── the match ────────────────────────────────────────────────────────────────────────────────

@dataclass
class Found:
    """What the words mean: a light command (``match``: an fh.Match with ``how`` "meaning") or scenes; ``score`` and
    ``scorer`` for the log (never the words)."""
    match: Optional[fh.Match] = None
    scenes: List[fh.Scene] = field(default_factory=list)
    learned: Optional[Dict[str, Any]] = None
    key: str = ""
    score: float = 0.0
    scorer: str = ""


def _heard_words(text: Any, cat: fh.Catalogue) -> Tuple[str, ...]:
    """The sentence's meaningful words, a word that sounds like one of the house's names put as that name (when the
    speaker test ``names_by_sound`` is on and exactly one name's word sounds so)."""
    words = tokens(text)
    if not fh._test_on("names_by_sound"):
        return words
    names = {w for t in cat.targets for w in fh._meaning(fh.normalise(t.name).split())} | \
            {w for sc in cat.scenes for w in fh._bare(sc.name) + fh._bare(sc.room)}
    out = []
    for w in words:
        if w in names or len(w) < fh.SOUND_MIN or w in fh._NOT_SOUNDED:
            out.append(w)
            continue
        same = {n for n in names if len(n) >= fh.SOUND_MIN and fh.sound_key(n) == fh.sound_key(w)}
        out.append(next(iter(same)) if len(same) == 1 else w)
    return tuple(dict.fromkeys(out))


def _fits(e: Entry, c: Cue, heard: Tuple[str, ...]) -> bool:
    """The command does what the words say, and is named in them (a learnt one: none of its words missing)."""
    words = set(heard)
    if e.kind == "learned":
        if c.action == "off":
            ok = e.action == "off"
        elif c.action == "on":
            ok = e.action in ("on", "scene") or (e.action == "brightness")
        else:
            ok = False                               # a level is never taken from a learnt one
        return ok and set(e.words) <= words
    if not set(e.name) <= words:
        return False
    if e.kind == "scene":
        return c.action == "on"
    return e.action == c.action


def match(text: Any, cat: fh.Catalogue, bank: Bank, scorer: Any = None, fallback: Any = None) -> Optional[Found]:
    """What the sentence means, when every guard rail holds (above); None otherwise (the agent answers)."""
    if refused(text):
        return None
    c = cue(text)
    if not c.action:
        return None
    # What to do is the cue's, said once: "can I have the balcony light" is "balcony" and "on".
    heard = tuple(w for w in _heard_words(text, cat) if w not in ACTION_WORDS) + (
        {"on": "on", "off": "off", "brightness": "level"}[c.action],)
    fits = [e for e in bank.entries if _fits(e, c, heard)]
    if not fits:
        return None
    # The most specific name said: "kitchen ceiling" over "kitchen" when both are in the words.
    fits = [e for e in fits if not any(set(e.name) < set(o.name) for o in fits if o.kind != "learned")]
    # A room beats its own light of the same name ("Balcony" and its "Balcony light"), as fh.Catalogue._pick does.
    fits = [e for e in fits if not (e.kind == "target" and e.target.kind == "light" and any(
        o.kind == "target" and o.target.kind == "room" and o.name == e.name and o.action == e.action
        and set(e.target.lights) <= set(o.target.lights) for o in fits))]
    said = fh.normalise(text)
    used = None
    for s in [x for x in (scorer, fallback or TokenScorer()) if x is not None]:
        got = s.scores(said, heard, bank, fits)
        if got is not None:
            used, scores = s, got
            break
    if used is None:
        return None
    ranked = sorted(zip(scores, range(len(fits))), key=lambda x: -x[0])
    best_score, best_i = ranked[0]
    best = fits[best_i]
    others = [sc for sc, i in ranked[1:] if fits[i].ref != best.ref]
    if best_score < used.threshold or (others and best_score - others[0] < used.margin):
        return None
    # Every word that carries meaning is the command's: its name (a scene's room too), or what to do. "Turn the music
    # on in the kitchen", "put the kettle on in the kitchen", "the kitchen light is on": a word left over, nothing done.
    if any(w not in set(best.words) | ACTION_WORDS for w in heard):
        return None
    key = fh.skeleton(text)
    out = Found(key=key, score=round(best_score, 3), scorer=used.name)
    if best.kind == "scene":
        out.scenes = list(best.target)
        return out
    if best.kind == "learned":
        out.learned = best.target
        return out
    m = fh.Match(c.action, [best.target], 0.85, key=key, how="meaning")
    if c.action == "brightness":
        m.brightness = c.level
    if not fh.quick_ok(m):
        return None
    out.match = m
    return out


# ── near misses, never acted on (7 Dec, speaker tests misheard_context and firm_second_try) ─────────────────
# "Turn off Balk." reached the agent, which tried a routine three times and then said it could not turn off devices
# by name. Logos had the answer half in hand: "Balk" is how "balcony" starts. What scored below the line for acting is
# still worth telling the agent ("Logos's closest guesses: balcony light off"), and the speaker can ask about the best
# of them when the agent does nothing. Nothing here does anything: it only ranks.

#: The least a near miss scores to be offered, and how many are.
NEAR_MIN = 0.45
NEAR_TOP = 3


@dataclass
class Guess:
    """One near miss: ``does`` what doing it would do ("balcony light off"), ``name`` what it is done to, said in a
    sentence ("the balcony light"), ``plain`` its own name as the house has it ("Balcony"), ``command`` words Logos
    does itself as a quick command ("turn off Balcony"; "" when the words say no on, off or level), ``score``."""
    does: str
    name: str
    plain: str
    command: str
    score: float


def _name_hit(word: str, name_word: str) -> float:
    """How near one word heard is to one word of a name: the same 1, the same sound 0.8, the start of it ("balk":
    balcony) or one letter off 0.7, else 0. Never a word of fewer than 4 letters, but the same word."""
    if word == name_word:
        return 1.0
    if len(word) < fh.SOUND_MIN or word in fh._NOT_SOUNDED or word in fh._NOT_CLIPPED:
        return 0.0
    if fh.sound_key(word) == fh.sound_key(name_word):
        return 0.8
    if len(name_word) > len(word) and fh._sounds(name_word).startswith(fh._sounds(word)):
        return 0.7
    if len(word) >= 5 and len(name_word) >= 5 and fh.lev1(word, name_word):
        return 0.7
    return 0.0


def _guess(e: Entry, c: Cue, cat: fh.Catalogue, score: float) -> Guess:
    if e.kind == "scene":
        sc = e.target[0]
        label = fh.scene_label(sc)
        command = f"activate {sc.name}" + (f" in the {sc.room}" if sc.room else "")
        return Guess(f"scene {label}", label, sc.name, command if c.action else "", round(score, 3))
    t = e.target
    label = fh.what([t], cat)
    if not c.action:
        return Guess(label, f"the {label}", t.name, "", round(score, 3))
    if c.action == "brightness":
        return Guess(f"{label} at {c.level}%", f"the {label}", t.name, f"set {t.name} to {c.level} percent", round(score, 3))
    return Guess(f"{label} {c.action}", f"the {label}", t.name, f"turn {c.action} {t.name}", round(score, 3))


def near(text: Any, cat: fh.Catalogue, bank: Optional[Bank] = None, top: int = NEAR_TOP,
         least: float = NEAR_MIN) -> List[Guess]:
    """The house's lights, rooms, switches and scenes the words come nearest to naming, best first, ``top`` at most:
    each name word near a word heard (the same, the same sound, its start, one letter off), with what the words say to
    do (on, off, a level; none said: the name alone). Never for a question, a "not", two things or a time, or words
    too long (:func:`refused`); never a learnt wording. Scored by this house's names only; nothing is done."""
    try:
        if refused(text):
            return []
        c = cue(text)
        heard = [w for w in _heard_words(text, cat) if w not in ACTION_WORDS and w != "level"]
        if not heard:
            return []
        bank = bank if bank is not None else build(cat)
    except Exception:                                # never the request's problem
        return []
    best: Dict[str, Tuple[float, Entry]] = {}
    for e in bank.entries:
        if e.kind == "learned" or not e.name:
            continue
        if c.action == "":
            if e.action not in ("on", "scene"):
                continue                             # the name alone: one entry each
        elif e.kind == "scene":
            if c.action != "on":
                continue
        elif e.action != c.action:
            continue
        room = fh._meaning(fh._bare(e.target[0].room)) if e.kind == "scene" else ()
        hits = [max(_name_hit(w, n) for w in heard) for n in e.name]
        if min(hits) <= 0:
            continue                                 # every word of the name must be near something said
        used = sum(1 for w in heard if any(_name_hit(w, n) for n in tuple(e.name) + tuple(room)))
        score = (sum(hits) / len(hits)) * (0.5 + 0.5 * used / len(heard))
        if score >= least and (e.ref not in best or score > best[e.ref][0]):
            best[e.ref] = (score, e)
    # A room beats its own light of the same name ("Balcony" and its "Balcony light"), as fh.Catalogue._pick does.
    rooms = [e for _, e in best.values() if e.kind == "target" and e.target.kind == "room"]
    ranked = sorted(((s, e) for s, e in best.values() if not (
        e.kind == "target" and e.target.kind == "light" and any(
            r.name == e.name and set(e.target.lights) <= set(r.target.lights) for r in rooms))),
        key=lambda x: (-x[0], x[1].text))
    return [_guess(e, c, cat, s) for s, e in ranked[:max(0, int(top))]]
