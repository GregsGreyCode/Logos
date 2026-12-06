"""Automations (6 Dec): "when someone says “it's tea time”: a 3 minute timer, then say “Your teas are ready”".

The household asked the speaker for exactly that and the agent could only say it had no way to make one. An
automation is the way: **one trigger and an ordered list of steps**, kept per agent on this machine, read, changed
and deleted in one place (the agent's Routines page, Automations), and made by a person there or by the agent when a
person asks (its ``create_automation`` tool).

This file is the model, pure and deterministic (standard library, no network): what an automation may be, how it is
checked, where it is kept, which one a request starts, and how it reads as a sentence. Running one is
gateway/automations_api.py.

    {"id": "a3f9c2d1e0", "name": "Tea time", "enabled": true,
     "by": {"kind": "agent", "name": "household"}, "at": 1765000000.0, "changed": 1765000000.0,
     "trigger": {"kind": "phrase", "phrases": ["it's tea time", "tea time"]},
     "steps": [{"kind": "timer", "seconds": 180, "label": "tea"},
               {"kind": "say", "text": "Your teas are ready"}]}

**The kinds today.** Every trigger and every step is a small dictionary with a ``kind``; a kind is known when it has
a checker in :data:`TRIGGERS` or :data:`STEPS`, and anything else is refused, never stored. So a new kind is a new
checker here (and its runner in automations_api.py), not a new file format:

- trigger ``phrase``: one or more phrases said to this agent at the speaker or written in its chat. Only the whole
  request, politeness and the agent's name aside, compared as the quick commands compare words
  (:func:`gateway.fast_home.skeleton`): "it's tea time" does not start inside "what time is tea time at grandma's".
- step ``timer``: a timer of ``seconds`` (:data:`MIN_TIMER_S` to :data:`MAX_TIMER_S`) with an optional ``label``,
  one of Logos's own timers (gateway/timers.py), so it shows on the speakers' LED ring and in the Timers card like
  any other. The steps after it wait for it; cancelled, they are not done.
- step ``say``: a line said on the speaker that heard the phrase (in the chat: posted as a message).

**Strict on the way in.** Bounded counts and lengths (the constants below), plain words only (no links, tags or
formatting: the line is read aloud), known kinds and known keys only. A phrase that already means something Logos
answers before any automation (a timer command, the time, "stop", a yes or a no) is refused, and so is one that
another automation of this agent starts.

**Where.** ``~/.config/logos/agents/<agent>/automations.json`` (0600, the folder 0700), beside the agent's other
settings (gateway/agent_settings.py), outside git. Read and written whole; small. A stored automation that no longer
passes the checks (a hand edit, a kind from a newer Logos) is left out when the file is read: it is not shown and
never runs.

Never logged: a phrase, a label or a line. Only that one ran, and how many steps.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

FILE = "automations.json"
MAX_AUTOMATIONS = 30                # per agent
MAX_NAME = 40
MAX_PHRASES = 8                     # ways of saying it, per automation
MAX_PHRASE = 80                     # characters
MAX_PHRASE_WORDS = 12               # as a quick command's (gateway/fast_home.py MAX_WORDS)
MAX_STEPS = 6
MIN_TIMER_S = 5
MAX_TIMER_S = 12 * 3600
MAX_LABEL = 40
MAX_SAY = 200                       # characters: a sentence or two read aloud (the speaker's own limit is 240)
_ID = re.compile(r"^a[0-9a-f]{10}$")
_AGENT = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
_PERSON = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
#: What plain words never have: tags, formatting marks, anything a template or a shell would read.
_MARKUP = re.compile(r"[<>{}\[\]*_#|`~\\^=$]")
_LINK = re.compile(r"(?:https?://|www\.)", re.I)
_lock = threading.RLock()


class Invalid(ValueError):
    """An automation (or a part of one) that cannot be used; the message is shown to the person as it is, and
    given to the agent as it is."""


# ── words ────────────────────────────────────────────────────────────────────────────────────

def plain_text(value: Any, limit: int, what: str) -> str:
    """``value`` as one line of plain words, or :class:`Invalid` saying what is wrong with ``what``."""
    if not isinstance(value, str):
        raise Invalid(f"{what} must be words.")
    if any(ord(c) < 32 and c not in "\t\n\r" for c in value):
        raise Invalid(f"{what}: plain words only.")
    text = " ".join(value.split())
    if not text:
        raise Invalid(f"{what} is empty.")
    if len(text) > limit:
        raise Invalid(f"{what} is too long: at most {limit} characters.")
    if _MARKUP.search(text) or _LINK.search(text):
        raise Invalid(f"{what}: plain words only, no links, tags or formatting.")
    if not any(c.isalnum() for c in text):
        raise Invalid(f"{what} has no words in it.")
    return text


def key_of(text: Any) -> str:
    """How a phrase is compared: the quick commands' own normal form ("It's tea time, please!" -> "its tea time")."""
    from gateway import fast_home as fh
    return fh.skeleton(text)


def phrase_problem(text: str) -> str:
    """Why these words cannot start an automation ("" when they can): they already mean something that is answered
    before any automation is looked at."""
    from gateway import fast_home as fh
    q = text.rstrip(".!?")
    key = key_of(text)
    if not key:
        return "Type what is said to start it."
    if len(key.split()) > MAX_PHRASE_WORDS:
        return f"“{q}” is too long: a phrase is at most {MAX_PHRASE_WORDS} words."
    if fh.reply_like(text) or fh.answer_to_offer(text):
        return f"“{q}” is how a question is answered, so it can't start an automation."
    if fh.undo_kind(text)[0]:
        return f"“{q}” is how a quick command is undone, so it can't start an automation."
    try:
        from gateway import timers as tm
        if tm.parse(text) is not None or tm.is_stop(text)[0] or tm.stops_ringing(text):
            return f"“{q}” is already a timer command, so it can't start an automation."
    except ImportError:              # loaded without the timers beside it: the other checks still hold
        pass
    try:
        from gateway import speaker_basics
        if speaker_basics.match(text, []) is not None:
            return f"“{q}” is already answered by the speaker itself (the time, the volume, stop)."
    except ImportError:
        pass
    return ""


def length_words(seconds: int) -> str:
    """"3 minute", "45 second", "2 hour" for a length in one unit; "1 hour and 30 minutes" otherwise."""
    s = int(seconds)
    if s % 3600 == 0:
        return f"{s // 3600} hour"
    if s % 60 == 0 and s < 7200:
        return f"{s // 60} minute"
    return f"{s} second" if s < 120 else ""


def _span(seconds: int) -> str:
    h, rest = divmod(int(seconds), 3600)
    m, s = divmod(rest, 60)
    parts = [f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in ((h, "hour"), (m, "minute"), (s, "second")) if n]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


# ── the kinds: each a checker that returns the part as it is stored, or raises Invalid ───────

def _only(part: Mapping[str, Any], allowed: Tuple[str, ...], what: str) -> None:
    extra = sorted(str(k) for k in part if k not in allowed)
    if extra:
        raise Invalid(f"{what} does not have “{extra[0][:30]}”.")


def _phrase_trigger(part: Mapping[str, Any]) -> Dict[str, Any]:
    _only(part, ("kind", "phrases"), "A phrase trigger")
    raw = part.get("phrases")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        raise Invalid("Add at least one phrase that starts it.")
    if len(raw) > MAX_PHRASES:
        raise Invalid(f"At most {MAX_PHRASES} phrases start one automation.")
    phrases: List[str] = []
    seen: set = set()
    for p in raw:
        text = plain_text(p, MAX_PHRASE, "A phrase")
        why = phrase_problem(text)
        if why:
            raise Invalid(why)
        if key_of(text) in seen:
            continue
        seen.add(key_of(text))
        phrases.append(text)
    return {"kind": "phrase", "phrases": phrases}


def _timer_step(part: Mapping[str, Any]) -> Dict[str, Any]:
    _only(part, ("kind", "seconds", "duration", "label"), "A timer step")
    secs = part.get("seconds")
    if secs is None and isinstance(part.get("duration"), str):          # "3 minutes", as a person or an agent says it
        from gateway import timers as tm
        secs = tm.parse_duration(part["duration"][:80])
    if isinstance(secs, bool) or not isinstance(secs, (int, float)) or secs != int(secs):
        raise Invalid("A timer needs its length: a number of seconds, or words like “3 minutes”.")
    secs = int(secs)
    if not MIN_TIMER_S <= secs <= MAX_TIMER_S:
        raise Invalid(f"A timer here is between {MIN_TIMER_S} seconds and {MAX_TIMER_S // 3600} hours.")
    out: Dict[str, Any] = {"kind": "timer", "seconds": secs}
    label = part.get("label")
    if label not in (None, ""):
        from gateway import timers as tm
        text = plain_text(label, MAX_LABEL, "A timer's label")
        clean = tm.clean_label(tm.normalise(text))
        if not clean:
            raise Invalid("A timer's label is one to three plain words, like “tea”.")
        out["label"] = tm.original_words(text, clean)
    return out


def _say_step(part: Mapping[str, Any]) -> Dict[str, Any]:
    _only(part, ("kind", "text"), "A say step")
    return {"kind": "say", "text": plain_text(part.get("text"), MAX_SAY, "The line to say")}


#: kind -> its checker. Adding a kind: a checker here, its words in :func:`trigger_words` / :func:`step_words`, and
#: how it runs in gateway/automations_api.py (docs/automations.md).
TRIGGERS: Dict[str, Callable[[Mapping[str, Any]], Dict[str, Any]]] = {"phrase": _phrase_trigger}
STEPS: Dict[str, Callable[[Mapping[str, Any]], Dict[str, Any]]] = {"timer": _timer_step, "say": _say_step}


def check_trigger(part: Any) -> Dict[str, Any]:
    if not isinstance(part, Mapping) or not isinstance(part.get("kind"), str) or part["kind"] not in TRIGGERS:
        raise Invalid("That is not a way an automation can start. Today: a phrase.")
    return TRIGGERS[part["kind"]](part)


def check_step(part: Any) -> Dict[str, Any]:
    if not isinstance(part, Mapping) or not isinstance(part.get("kind"), str) or part["kind"] not in STEPS:
        raise Invalid("That is not a step an automation can do. Today: a timer, and saying a line.")
    return STEPS[part["kind"]](part)


def check_steps(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise Invalid("An automation needs at least one step.")
    if len(raw) > MAX_STEPS:
        raise Invalid(f"An automation has at most {MAX_STEPS} steps.")
    return [check_step(s) for s in raw]


def check_by(by: Any) -> Dict[str, str]:
    """Who made it: ``{"kind": "agent" | "person", "name": ...}``."""
    kind, name = (str(by.get("kind") or ""), str(by.get("name") or "")) if isinstance(by, Mapping) else ("", "")
    if kind == "agent" and _AGENT.match(name):
        return {"kind": "agent", "name": name}
    if kind == "person" and _PERSON.match(name):
        return {"kind": "person", "name": name}
    raise Invalid("Who made it is not known.")


_KEYS = ("name", "enabled", "trigger", "steps")
#: Sent back by a page or a tool with what it read: never taken from them.
_READ_ONLY = ("id", "by", "at", "changed", "sentence", "warnings")


def check(body: Any, old: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The parts of an automation a person or an agent may set (name, enabled, trigger, steps), checked. With
    ``old``, a change: what ``body`` leaves out stays as it was."""
    if not isinstance(body, Mapping):
        raise Invalid("That is not an automation.")
    _only(body, _KEYS + _READ_ONLY, "An automation")
    merged = {k: (body[k] if k in body else (old or {}).get(k)) for k in _KEYS}
    trigger = check_trigger(merged["trigger"])
    steps = check_steps(merged["steps"])
    enabled = merged["enabled"]
    if enabled is None:
        enabled = True
    if not isinstance(enabled, bool):
        raise Invalid("On or off: true or false.")
    name = merged["name"]
    if name in (None, ""):
        name = default_name(trigger)
    return {"name": plain_text(name, MAX_NAME, "The name"), "enabled": enabled, "trigger": trigger, "steps": steps}


def default_name(trigger: Mapping[str, Any]) -> str:
    """A name from what starts it: "it's tea time" -> "It's tea time"."""
    words = str((trigger.get("phrases") or ["Automation"])[0]).rstrip(".!?")[:MAX_NAME].strip() or "Automation"
    return words[:1].upper() + words[1:]


# ── as a sentence ────────────────────────────────────────────────────────────────────────────

def _or(items: List[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " or " + items[-1]


def trigger_words(trigger: Mapping[str, Any]) -> str:
    if trigger.get("kind") == "phrase":
        return "When someone says " + _or([f"“{p}”" for p in trigger.get("phrases") or []])
    return "When it starts"


def step_words(step: Mapping[str, Any]) -> str:
    """"3 minute timer", "3 minute tea timer", "say “Your teas are ready”"."""
    if step.get("kind") == "timer":
        secs, label = int(step.get("seconds") or 0), str(step.get("label") or "")
        unit = length_words(secs)
        if unit:
            return f"{unit} {label + ' ' if label else ''}timer"
        return f"{label + ' ' if label else ''}timer of {_span(secs)}"
    if step.get("kind") == "say":
        return f"say “{step.get('text') or ''}”"
    return "a step"


def sentence(a: Mapping[str, Any]) -> str:
    """"When someone says “it's tea time”: 3 minute timer, then say “Your teas are ready”"."""
    return f"{trigger_words(a.get('trigger') or {})}: " + ", then ".join(step_words(s) for s in a.get("steps") or [])


def view(a: Mapping[str, Any]) -> Dict[str, Any]:
    """As the page and the agent's tools get it: the automation, and how it reads."""
    return {**a, "sentence": sentence(a)}


# ── kept per agent ───────────────────────────────────────────────────────────────────────────

class Store:
    """One agent's automations: ``<agent settings>/<agent>/automations.json``. Every method reads the file again
    (another process, or a hand edit, may have changed it) and the changing ones write it whole, under one lock."""

    def __init__(self, env: Mapping[str, str], agent: str, clock: Callable[[], float] = time.time):
        from gateway import agent_settings
        self.agent = agent
        self.path = agent_settings.agent_dir(env, agent) / FILE          # refuses a name that is not an agent's
        self.clock = clock

    def all(self) -> List[Dict[str, Any]]:
        """Every automation that passes the checks, oldest first."""
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return []
        out: List[Dict[str, Any]] = []
        for row in (data.get("automations") if isinstance(data, dict) else None) or []:
            got = _stored(row)
            if got is not None and all(got["id"] != o["id"] for o in out):
                out.append(got)
        return out[:MAX_AUTOMATIONS]

    def _save(self, rows: List[Dict[str, Any]]) -> None:
        from gateway import agent_settings
        agent_settings._write(self.path, json.dumps({"version": 1, "automations": rows}, indent=1, ensure_ascii=False))

    def get(self, aid: str) -> Optional[Dict[str, Any]]:
        return next((a for a in self.all() if a["id"] == aid), None)

    def _clash(self, rows: List[Dict[str, Any]], mine: Mapping[str, Any], aid: str = "") -> None:
        """A phrase starts one thing: refused when another automation of this agent has it."""
        taken = {key_of(p): a["name"] for a in rows if a["id"] != aid
                 for p in (a["trigger"].get("phrases") or []) if a["trigger"].get("kind") == "phrase"}
        for p in (mine["trigger"].get("phrases") or []) if mine["trigger"].get("kind") == "phrase" else []:
            if key_of(p) in taken:
                raise Invalid(f"“{p.rstrip('.!?')}” already starts another automation: {taken[key_of(p)]}.")

    def create(self, body: Any, by: Mapping[str, str]) -> Dict[str, Any]:
        mine = check(body)
        who = check_by(by)
        with _lock:
            rows = self.all()
            if len(rows) >= MAX_AUTOMATIONS:
                raise Invalid(f"That is too many: at most {MAX_AUTOMATIONS} automations for one agent.")
            self._clash(rows, mine)
            now = self.clock()
            new = {"id": "a" + secrets.token_hex(5), **mine, "by": who, "at": now, "changed": now}
            self._save(rows + [new])
        return new

    def change(self, aid: str, body: Any) -> Dict[str, Any]:
        """What ``body`` names is changed; the rest stays. KeyError when it is no longer there."""
        with _lock:
            rows = self.all()
            old = next((a for a in rows if a["id"] == aid), None)
            if old is None:
                raise KeyError(aid)
            mine = check(body, old)
            self._clash(rows, mine, aid)
            new = {**old, **mine, "changed": self.clock()}
            self._save([new if a["id"] == aid else a for a in rows])
        return new

    def delete(self, aid: str) -> bool:
        with _lock:
            rows = self.all()
            left = [a for a in rows if a["id"] != aid]
            if len(left) == len(rows):
                return False
            self._save(left)
        return True

    def match(self, text: Any) -> Optional[Dict[str, Any]]:
        """The automation these words start: one that is on, with a phrase that is the whole request."""
        key = key_of(text)
        if not key or len(key.split()) > MAX_PHRASE_WORDS:
            return None
        for a in self.all():
            if a["enabled"] and a["trigger"].get("kind") == "phrase" and any(
                    key_of(p) == key for p in a["trigger"].get("phrases") or []):
                return a
        return None


def _stored(row: Any) -> Optional[Dict[str, Any]]:
    """A row of the file as an automation, checked again; None when it is not one (then it is not shown or run)."""
    try:
        if not isinstance(row, dict) or not _ID.match(str(row.get("id") or "")):
            return None
        mine = check({k: row.get(k) for k in _KEYS})
        at = float(row.get("at") or 0)
        return {"id": row["id"], **mine, "by": check_by(row.get("by")), "at": at,
                "changed": float(row.get("changed") or at)}
    except (Invalid, TypeError, ValueError):
        return None
