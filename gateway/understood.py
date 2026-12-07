"""What Logos understands by itself, and the household's own ways of saying it (7 Dec).

"We need an easy way for users to see what the automatically understood commands that Logos can achieve are and
where they can find them ... the user needs to be able to also modify them or make them capture a wider variety of
the same sentence." So, on the Routines page (section "Built in", gateway/ui/routines-home.js):

- **The catalogue** (:data:`KINDS`): every kind of request Logos answers without the model (timers and alarms, the
  time and the volume, lists, lights, scenes, undo, the robot vacuum), where it works (the speaker, the chat, both),
  a few examples, and the *sentences with blanks* it understands ("set a timer for {time}"). Each sentence is one
  its matcher really takes: tests/unit/test_understood.py fills every blank with its sample and asks the matcher, so
  a grammar change that drops one fails there.
- **Your wordings** (:class:`Wordings`): a household's own sentence for one of those, with the same blanks:
  "countdown {time}" means "set a timer for {time}". Before the matchers see the words, a wording that matches the
  whole request is replaced by its meaning with the values said filled in (:func:`rewrite`), and the normal code
  does the rest: permissions, the house's checks and the answers stay exactly as they are.

**The blank rule.** A wording has every blank of its meaning, each once, and no other; and at least one word of
its own. A wording without a blank of the meaning ("chuck {item} on", no list) is refused; for that the catalogue
has the sentence without the blank where the matcher has one ("add {item} to the list": the shopping list), and a
fixed light or scene is a quick command (Settings, fast_home.Library), not a wording. Two blanks need a word between
them ("{item} {list}" could be cut anywhere).

**Checks on save** (:func:`problem`): the wording, its blanks filled with sample values, must not already mean
something (a reply to a question, an undo, a timer command, the speaker's basics, a list or robot command, a quick
command or a light or scene the house has, a spoken routine of one of the household's agents, another wording);
and its meaning, filled the same way, must be understood by its own matcher. A refusal says why in a few words.

**Never a reply.** A wording is not used while a question waits for its answer there (gateway/understood_api.py
asks), and a reply-like wording is refused on save.

Pure and deterministic: standard library only, besides the matchers it asks. Stored beside the quick commands:
``<LOGOS_HOME>/fast-home/<household>.wordings.json`` (0600, written whole and atomically, under one lock). Never
logged: the words. Only that a wording (its id) was used.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

MAX_WORDINGS = 100                # per household
MAX_WORDS = 12                    # as a quick command's (fast_home.MAX_WORDS), a blank counting as one
MAX_SAY = 80                      # characters
MAX_VALUE_WORDS = 6               # what one blank takes at most, when it is said
FILE_SUFFIX = ".wordings.json"

#: The blanks: what each stands for (shown on the page) and the value it is checked with. The house's own names
#: replace the samples of light, room, scene and list when the house can be asked (:func:`context`).
BLANKS: Dict[str, Dict[str, str]] = {
    "time": {"label": "a length", "sample": "10 minutes"},
    "clock": {"label": "a time", "sample": "7 am"},
    "name": {"label": "a timer's name", "sample": "pasta"},
    "item": {"label": "a thing", "sample": "milk"},
    "list": {"label": "a list", "sample": "shopping"},
    "light": {"label": "a light or room", "sample": "kitchen"},
    "room": {"label": "a room", "sample": "kitchen"},
    "scene": {"label": "a scene", "sample": "relax"},
    "percent": {"label": "a number", "sample": "50"},
}

_BLANK = re.compile(r"\{([a-z]+)\}")


@dataclass(frozen=True)
class Sentence:
    id: str
    say: str                          # with its blanks: "set a timer for {time}"

    @property
    def blanks(self) -> List[str]:
        return _BLANK.findall(self.say)


@dataclass(frozen=True)
class Kind:
    id: str
    title: str
    where: str                        # "both" (speaker and chat) or "speaker"
    examples: Tuple[str, ...]
    sentences: Tuple[Sentence, ...]


def _s(*pairs: Tuple[str, str]) -> Tuple[Sentence, ...]:
    return tuple(Sentence(i, s) for i, s in pairs)


#: Everything Logos answers without the model, in the order the Routines page shows it. English; the French that the
#: matchers take keeps working as it is (it is not listed here).
KINDS: Tuple[Kind, ...] = (
    Kind("timers", "Timers and alarms", "both",
         ("set a timer for 10 minutes", "how long is left", "wake me up at 7 am"),
         _s(("timer.set", "set a timer for {time}"), ("timer.named", "set a {name} timer for {time}"),
            ("timer.alarm", "set an alarm for {clock}"), ("timer.add", "add {time} to the timer"),
            ("timer.left", "how long is left"), ("timer.list", "what timers do i have"),
            ("timer.pause", "pause the timer"), ("timer.resume", "resume the timer"),
            ("timer.cancel", "cancel the timer"), ("timer.cancel_alarm", "cancel the alarm"))),
    Kind("basics", "Time, date and volume", "speaker",
         ("what time is it", "volume up", "next song"),
         _s(("basic.time", "what time is it"), ("basic.date", "what is the date"),
            ("basic.tomorrow", "what day is it tomorrow"), ("basic.up", "volume up"), ("basic.down", "volume down"),
            ("basic.volume", "set the volume to {percent}"), ("basic.mute", "mute"), ("basic.unmute", "unmute"),
            ("basic.pause", "pause the music"), ("basic.resume", "resume the music"), ("basic.next", "next song"),
            ("basic.previous", "previous song"), ("basic.stop_music", "stop the music"), ("basic.never", "never mind"))),
    Kind("lists", "Lists", "both",
         ("add milk to the shopping list", "what is on the shopping list"),
         _s(("list.add", "add {item} to the {list} list"), ("list.add_any", "add {item} to the list"),
            ("list.remove", "take {item} off the {list} list"), ("list.tick", "tick {item} off the {list} list"),
            ("list.read", "what is on the {list} list"), ("list.read_any", "what is on the list"))),
    Kind("lights", "Lights", "both",
         ("turn off the kitchen lights", "dim the lounge"),
         _s(("light.on", "turn on {light}"), ("light.off", "turn off {light}"), ("light.dim", "dim {light}"),
            ("light.set", "set {light} to {percent} percent"), ("light.brighter", "make {light} brighter"),
            ("light.query", "is {light} on"))),
    Kind("scenes", "Scenes", "both",
         ("turn on relax", "set the lounge to relax"),
         _s(("scene.on", "turn on {scene}"), ("scene.room", "set the {room} to {scene}"))),
    Kind("undo", "Undo", "both",
         ("undo", "no, the lounge"),
         _s(("undo.undo", "undo"), ("undo.back", "put it back"))),
    Kind("vacuum", "Robot vacuum", "both",
         ("hoover the kitchen", "send the hoover home"),
         _s(("vacuum.clean", "hoover the {room}"), ("vacuum.mop", "mop the {room}"), ("vacuum.stop", "stop the hoover"),
            ("vacuum.pause", "pause the hoover"), ("vacuum.resume", "resume the hoover"),
            ("vacuum.dock", "send the hoover home"), ("vacuum.status", "is the hoover done"))),
)
WHERE = {"both": "Speaker and chat", "speaker": "Speaker"}
SENTENCES: Dict[str, Tuple[Kind, Sentence]] = {s.id: (k, s) for k in KINDS for s in k.sentences}


class Refused(ValueError):
    """A wording that cannot be saved: the words say why."""


# ── the house, as the checks see it ──────────────────────────────────────────────────────────

#: Made-up names, for the checks when the house cannot be asked, and always for "its meaning is understood".
STAND_IN_HOUSE = {
    "lights": [{"id": "light.kitchen_ceiling", "name": "Kitchen ceiling", "room": "Kitchen", "state": "off"}],
    "rooms": [{"id": "area.kitchen", "name": "Kitchen", "lights": ["light.kitchen_ceiling"]}],
    "scenes": [{"id": "scene.kitchen_relax", "name": "Relax", "room": "Kitchen"}],
}


@dataclass
class Context:
    """What a check needs: the house (a ``fast_home.Catalogue``), the sample values, and what else already means
    something in this household (its quick commands' library, its agents' spoken routines, its wordings)."""
    cat: Any = None
    samples: Dict[str, str] = field(default_factory=dict)
    library: Any = None                                   # fast_home.Library, or None
    routines: Dict[str, str] = field(default_factory=dict)   # phrase key -> routine name
    wordings: List[Dict[str, Any]] = field(default_factory=list)


def stand_in() -> Context:
    from gateway import fast_home as fh
    return Context(fh.Catalogue.build(STAND_IN_HOUSE), {b: v["sample"] for b, v in BLANKS.items()})


def context(cat: Any = None, lists: Sequence[str] = (), library: Any = None, routines: Optional[Mapping[str, str]] = None,
            wordings: Sequence[Mapping[str, Any]] = ()) -> Context:
    """The household's: the house's own names as samples when it could be asked (``cat``), else the stand-in's; its
    shopping list's name (else its first list's)."""
    from gateway import quick_lists as ql
    base = stand_in()
    ctx = Context(cat if cat is not None else base.cat, dict(base.samples), library, dict(routines or {}),
                  [dict(w) for w in wordings])
    if cat is not None:
        rooms = [t.name for t in cat.targets if t.kind == "room"]
        lights = [t.name for t in cat.targets if t.kind == "light" and t.id.startswith("light.")]
        if rooms or lights:
            ctx.samples["light"] = (rooms or lights)[0].lower()
        if rooms:
            ctx.samples["room"] = rooms[0].lower()
        if cat.scenes:                             # a scene, and a room it is in ("set the {room} to {scene}")
            ctx.samples["scene"] = cat.scenes[0].name.lower()
            if cat.scenes[0].room:
                ctx.samples["room"] = cat.scenes[0].room.lower()
    names = [ql.bare(n) for n in lists if ql.bare(n)]
    shop = [n for n in names if ql.SHOPPING.search(n)]
    if shop or names:
        ctx.samples["list"] = (shop or names)[0]
    return ctx


# ── a wording's shape ────────────────────────────────────────────────────────────────────────

def tidy(text: Any) -> str:
    """As it is kept: one space between words, no punctuation at the ends ("Countdown {time}!" -> "Countdown {time}")."""
    return " ".join(str(text or "").split()).strip(" .,;:!?¡¿\"“”«»")


_INNER = re.compile(r"[,;!?\"“”«»]+")


def _pieces(say: str) -> List[Tuple[str, str, bool]]:
    """``(kind, value, space_before)``: "text" pieces (lower case, as :func:`prepared` leaves words) and "blank"
    pieces, in order."""
    out: List[Tuple[str, str, bool]] = []
    pos = 0
    for m in list(_BLANK.finditer(say)) + [None]:
        chunk = say[pos:m.start() if m else len(say)]
        words = " ".join(_INNER.sub(" ", chunk.lower().replace("’", "'")).split())
        if words:
            out.append(("text", words, chunk[:1].isspace()))
        if m is not None:
            out.append(("blank", m.group(1), chunk[-1:].isspace()))
            pos = m.end()
    return out


def shape_problem(say: str, sentence: Sentence) -> str:
    """Why ``say`` cannot be a wording of ``sentence`` on its own terms ("" when it can): its blanks, its length."""
    from gateway import routines as ro
    if not say:
        return "Type how you would say it."
    if len(say) > MAX_SAY:
        return f"That is too long: at most {MAX_SAY} characters."
    if ro._LINK.search(say) or re.search(r"[<>\[\]*_#|`~\\^=$]", say):
        return "Use plain words only."
    if re.sub(r"\{[a-z]+\}", "", say).count("{") or re.sub(r"\{[a-z]+\}", "", say).count("}"):
        return "Use the blanks as they are shown, such as {time}."
    blanks = _BLANK.findall(say)
    unknown = [b for b in blanks if b not in sentence.blanks]
    if unknown:
        return f"{{{unknown[0]}}} is not in “{sentence.say}”."
    twice = [b for b in blanks if blanks.count(b) > 1]
    if twice:
        return f"Use {{{twice[0]}}} once."
    missing = [b for b in sentence.blanks if b not in blanks]
    if missing:
        return f"Add {{{missing[0]}}}: “{sentence.say}” needs it."
    pieces = _pieces(say)
    words = sum(len(v.split()) if k == "text" else 1 for k, v, _ in pieces)
    if words > MAX_WORDS:
        return f"That is too long: at most {MAX_WORDS} words."
    if not any(k == "text" and re.search(r"[^\W\d_]", v) for k, v, _ in pieces):
        return "Add at least one word of your own."
    for a, b in zip(pieces, pieces[1:]):
        if a[0] == "blank" and b[0] == "blank":
            return f"Put a word between {{{a[1]}}} and {{{b[1]}}}."
    return ""


def pattern(say: str) -> "re.Pattern[str]":
    """The wording as a whole-sentence pattern over :func:`prepared` words: its words as they are (case aside), a
    blank any few words."""
    parts: List[str] = []
    for kind, value, space in _pieces(say):
        if parts:
            parts.append(r"\s+" if space else r"\s*")
        if kind == "blank":
            parts.append(rf"(?P<{value}>\S+(?:\s+\S+){{0,{MAX_VALUE_WORDS - 1}}}?)")
        else:
            parts.append(r"\s+".join(re.escape(w) for w in value.split()))
    return re.compile("".join(parts), re.I)


def prepared(text: Any) -> str:
    """Words as they are compared with a wording: lower case, no punctuation at the ends or between words (a "." in
    "7.30" stays), one space between words. Accents are kept: they are what is put in the meaning."""
    s = str(text or "").lower().replace("’", "'")
    s = _INNER.sub(" ", s)
    return " ".join(s.split()).strip(" .:'-")


def _polite_off(s: str) -> str:
    from gateway import fast_home as fh
    for _ in range(2):
        s = fh._POLITE_TAIL.sub("", fh._POLITE_HEAD.sub("", s)).strip()
    return s


def fill(sentence: Sentence, values: Mapping[str, str]) -> str:
    out = sentence.say
    for b in sentence.blanks:
        out = out.replace("{" + b + "}", " ".join(str(values.get(b) or "").split()))
    return out


def matches(say: str, text: Any) -> Optional[Dict[str, str]]:
    """The values said, when ``text`` is this wording as a whole (politeness at either end aside); else None."""
    pat = pattern(say)
    s = prepared(text)
    for cand in (s, _polite_off(s)):
        m = pat.fullmatch(cand) if cand else None
        if m:
            return {k: v for k, v in m.groupdict().items()}
    return None


# ── what already means something ─────────────────────────────────────────────────────────────

def _reply_like(text: str) -> bool:
    """A yes, a no, an undo, or how a "which one?" is answered: never a wording's words."""
    from gateway import fast_home as fh
    from gateway import timers as tm
    if fh.reply_like(text) or fh.answer_to_offer(text) or fh.undo_kind(text)[0]:
        return True
    s = fh.normalise(text)
    s2 = re.sub(r"^(?:the|le|la)\s+", "", s)
    s2 = re.sub(r"\s+(?:one|timer|list|room)$", "", s2)
    return bool(tm._BOTH.match(s2) or tm._NEITHER.match(s2) or fh._BOTH.match(s2) or fh._NEITHER.match(s2)
                or (len(s2.split()) <= 2 and s2.split()[:1] and s2.split()[0] in tm._ORDINAL))


def already(text: str, ctx: Context, skip: str = "") -> str:
    """Why ``text`` (a wording with its samples in) already means something to Logos; "" when it does not. ``skip``:
    a wording's id not to compare with (itself)."""
    from gateway import fast_home as fh
    from gateway import quick_lists as ql
    from gateway import quick_vacuum as qv
    from gateway import routines as ro
    from gateway import speaker_basics as sb
    from gateway import timers as tm
    q = text.rstrip(".!?")
    if _reply_like(text):
        return f"“{q}” is how a question is answered, so it can't be a wording."
    if tm.parse(text) is not None or tm.is_stop(text)[0] or tm.stops_ringing(text):
        return f"“{q}” is already a timer command."
    if sb.match(text, []) is not None:
        return f"“{q}” is already answered by the speaker (the time, the volume, stop)."
    if ql.parse(text) is not None:
        return f"“{q}” is already a list command."
    if qv.parse(fh.normalise(text)) is not None:
        return f"“{q}” is already a robot vacuum command."
    key = ro.key_of(text)
    if key in ctx.routines:
        return f"“{q}” already starts a routine: {ctx.routines[key]}."
    if ctx.library is not None:
        _, why = ctx.library.problem(text, ctx.cat)
        if why:
            return why.replace("so it can't be one", "so it can't be a wording")
    elif ctx.cat is not None:
        m = fh.match(text, ctx.cat)
        if m is not None:
            return f"“{q}” already means {fh.built_in(m, ctx.cat)}."
        if fh.match_scene(text, ctx.cat) is not None:
            return f"“{q}” already means a scene."
    why = ro.phrase_problem(text) if len(key.split()) <= ro.MAX_PHRASE_WORDS else ""
    if why:                                    # the routines' own list, should it ever know more than the above
        return f"“{q}” already means something to Logos."
    for w in ctx.wordings:
        if w.get("id") != skip and matches(str(w.get("say") or ""), text) is not None:
            return f"“{q}” is already one of your wordings: “{w.get('say')}”."
    return ""


def understood(kind: str, text: str, ctx: Context) -> bool:
    """``text`` is understood by the matcher of ``kind`` (the house: ``ctx.cat``)."""
    from gateway import fast_home as fh
    from gateway import quick_lists as ql
    from gateway import quick_vacuum as qv
    from gateway import speaker_basics as sb
    from gateway import timers as tm
    if kind == "timers":
        return tm.parse(text) is not None
    if kind == "basics":
        return sb.match(text, []) is not None
    if kind == "lists":
        return ql.parse(text) is not None
    if kind == "lights":
        m = fh.match(text, ctx.cat) if ctx.cat is not None else None
        return m is not None and bool(m.targets) and m.confidence >= fh.CONFIDENT and fh.quick_ok(m)
    if kind == "scenes":
        return ctx.cat is not None and fh.match(text, ctx.cat) is None and fh.match_scene(text, ctx.cat) is not None
    if kind == "undo":
        return bool(fh.undo_kind(text)[0])
    if kind == "vacuum":
        return qv.parse(fh.normalise(text)) is not None
    return False


def problem(say: Any, means: Any, ctx: Context, skip: str = "") -> str:
    """Why ``say`` cannot be a wording meaning sentence ``means`` ("" when it can)."""
    got = SENTENCES.get(str(means or ""))
    if got is None:
        return "Pick what it means."
    kind, sentence = got
    say = tidy(say)
    why = shape_problem(say, sentence)
    if why:
        return why
    sample = tidy(fill(Sentence("", say), ctx.samples))
    why = already(sample, ctx, skip)
    if why:
        return why
    for w in ctx.wordings:                       # the other way round: one of yours already takes these words
        other = SENTENCES.get(str(w.get("means") or ""))
        if w.get("id") != skip and other is not None and matches(say, tidy(fill(Sentence("", str(w.get("say") or "")),
                                                                                 ctx.samples))) is not None:
            return f"It would take the words of another wording: “{w.get('say')}”."
    base = stand_in()
    if not understood(kind.id, fill(sentence, base.samples), base):
        return f"“{sentence.say}” is not understood just now, so nothing can mean it."
    return ""


def rewrite(text: Any, wordings: Iterable[Mapping[str, Any]]) -> Optional[Tuple[str, str]]:
    """``(the meaning with the values said, the wording's id)`` when ``text`` is one of ``wordings`` as a whole;
    else None. The first that matches, in the order they were made."""
    if not str(text or "").strip() or len(str(text)) > 300:
        return None
    for w in wordings:
        got = SENTENCES.get(str(w.get("means") or ""))
        say = str(w.get("say") or "")
        if got is None or not say:
            continue
        values = matches(say, text)
        if values is not None and all(values.get(b) for b in got[1].blanks):
            return fill(got[1], values), str(w.get("id") or "")
    return None


# ── the household's wordings ─────────────────────────────────────────────────────────────────

_lock = threading.Lock()
_cache: Dict[str, Tuple[Tuple[int, int], List[Dict[str, Any]]]] = {}
_ID = re.compile(r"^w[0-9a-f]{8}$")


def _stored(row: Any) -> Optional[Dict[str, Any]]:
    """A row as kept, if it still holds together (a hand edit, a sentence a newer Logos dropped: left out)."""
    if not isinstance(row, dict) or not _ID.match(str(row.get("id") or "")):
        return None
    got = SENTENCES.get(str(row.get("means") or ""))
    say = tidy(row.get("say"))
    if got is None or shape_problem(say, got[1]):
        return None
    return {"id": row["id"], "say": say, "means": got[1].id, "by": str(row.get("by") or "")[:40],
            "at": float(row.get("at") or 0) if isinstance(row.get("at"), (int, float)) else 0.0}


class Wordings:
    """One household's wordings: ``<LOGOS_HOME>/fast-home/<household>.wordings.json`` (0600). Read again when the
    file changed; written whole, atomically, under one lock."""

    def __init__(self, env: Mapping[str, str], household: str, clock: Callable[[], float] = time.time):
        from gateway import fast_home as fh
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", household or ""):
            raise ValueError("bad household id")
        self.path: Path = fh.library_dir(env) / f"{household}{FILE_SUFFIX}"
        self.clock = clock

    def _raw(self) -> List[Any]:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return []
        rows = data.get("wordings") if isinstance(data, dict) else None
        return rows if isinstance(rows, list) else []

    def all(self) -> List[Dict[str, Any]]:
        """Every wording that holds together, oldest first (at most :data:`MAX_WORDINGS`)."""
        try:
            st = self.path.stat()
            stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            return []
        hit = _cache.get(str(self.path))
        if hit is not None and hit[0] == stamp:
            return [dict(r) for r in hit[1]]
        out: List[Dict[str, Any]] = []
        for row in self._raw():
            got = _stored(row)
            if got is not None and all(got["id"] != o["id"] for o in out):
                out.append(got)
        out = out[:MAX_WORDINGS]
        _cache[str(self.path)] = (stamp, out)
        return [dict(r) for r in out]

    def _save(self, rows: List[Dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"version": 1, "wordings": rows}, f, indent=1, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)
        _cache.pop(str(self.path), None)

    def add(self, say: Any, means: Any, by: str, ctx: Context) -> Dict[str, Any]:
        """A new wording, checked against ``ctx`` (its ``wordings`` are read again here, under the lock). Raises
        :class:`Refused` with the reason."""
        with _lock:
            rows = self.all()
            if len(rows) >= MAX_WORDINGS:
                raise Refused(f"That is too many: at most {MAX_WORDINGS} wordings for a household.")
            ctx.wordings = rows
            why = problem(say, means, ctx)
            if why:
                raise Refused(why)
            new = {"id": "w" + secrets.token_hex(4), "say": tidy(say), "means": str(means),
                   "by": str(by or "")[:40], "at": self.clock()}
            self._save(rows + [new])
        return new

    def remove(self, wid: str) -> bool:
        with _lock:
            rows = self.all()
            left = [r for r in rows if r["id"] != wid]
            if len(left) == len(rows):
                return False
            self._save(left)
        return True


# ── what the page shows ──────────────────────────────────────────────────────────────────────

def catalogue_view() -> List[Dict[str, Any]]:
    return [{"id": k.id, "title": k.title, "where": k.where, "where_words": WHERE[k.where],
             "examples": list(k.examples),
             "sentences": [{"id": s.id, "say": s.say, "blanks": s.blanks} for s in k.sentences]} for k in KINDS]


def wording_view(w: Mapping[str, Any]) -> Dict[str, Any]:
    kind, sentence = SENTENCES[w["means"]]
    return {**dict(w), "kind": kind.id, "means_say": sentence.say}


def blanks_view() -> Dict[str, Dict[str, str]]:
    return {b: {"label": v["label"], "sample": v["sample"]} for b, v in BLANKS.items()}
