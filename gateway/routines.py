"""Routines with steps (6 Dec): "when you say “it's tea time”: a 3 minute timer, then say “Your teas are ready”".

One idea, on one page: a **routine is a trigger and an ordered list of steps**, each step done by Logos or by the
agent. The routines an agent already had (the morning briefing, the digest, its own scheduled jobs) are "at a time,
then ask the agent"; they are kept and run as before (hermes cron jobs, docs/agent-jobs.md) and this file does not
touch them. What is kept here are the routines that start **when you say** something, with steps Logos does itself,
at once, without the model. Read, changed and deleted on the agent's Routines page (the "When you say" group), and
made by a person there or by the agent when a person asks (its ``create_routine`` tool).

This file is the model, pure and deterministic (standard library, no network): what such a routine may be, how it
is checked, where it is kept, which one a request starts, how it reads as a sentence, and the record of its last
runs. Running one, and checking a step against the house as it is now, is gateway/routines_api.py.

    {"id": "a3f9c2d1e0", "name": "Tea time", "enabled": true,
     "by": {"kind": "agent", "name": "household"}, "at": 1765000000.0, "changed": 1765000000.0,
     "trigger": {"kind": "phrase", "phrases": ["it's tea time", "tea time"]},
     "steps": [{"kind": "timer", "seconds": 180, "label": "tea"},
               {"kind": "say", "text": "Your teas are ready"}]}

**The kinds today.** Every trigger and every step is a small dictionary with a ``kind``; a kind is known when it has
a checker in :data:`TRIGGERS` or :data:`STEPS`, and anything else is refused, never stored. So a new kind is a new
checker here (and its runner in routines_api.py), not a new file format:

- trigger ``phrase``: one or more phrases said to this agent at the speaker or written in its chat. Only the whole
  request, politeness and the agent's name aside, compared as the quick commands compare words
  (:func:`gateway.fast_home.skeleton`): "it's tea time" does not start inside "what time is tea time at grandma's".
- step ``timer``: a timer of ``seconds`` with an optional ``label``, one of Logos's own timers (gateway/timers.py),
  so it shows on the speakers' LED ring and in the Timers card. The steps after it wait for it; cancelled, they are
  not done.
- step ``say``: a line said on the speaker that heard the phrase (in the chat: posted as a message).
- step ``scene``: one of the house's scenes, by its id, with its name and room as shown when the step was made.
- step ``lights``: rooms or lights (and the switches and plugs an admin ticked) on, off, or to a brightness. Kept as
  the quick commands keep a target: the ids, and the name each had (a renamed light is noticed, never guessed).
- step ``list_add``: one fixed item onto one of the household's shared lists (never a personal list: who starts a
  routine is not known).
- step ``wait``: so many seconds with nothing to see, for "then, a bit later".
- step ``ask_agent``: a fixed request handed to the agent, as if the person had said it there. The one step that uses
  the model, so it takes longer; at most one, the last step, and (today) not after a timer or a wait.

Who does a step (:func:`step_by`): Logos, or the agent. The page says so on every row.

**Strict on the way in.** Bounded counts and lengths (the constants below), plain words only in what is typed (no
links, tags or formatting; a name from the house: no tags), known kinds and known keys only. A phrase that already
means something Logos answers before any routine (a timer command, the time, "stop", a yes or a no) is refused,
and so is one that another routine of this agent starts. That a scene, a light or a list exists, and that the agent may use it, cannot be known here: routines_api.py
asks the house when a step is made and again each time it runs.

**Where.** ``~/.config/logos/agents/<agent>/routines.json`` (0600, the folder 0700), beside the agent's other
settings (gateway/agent_settings.py), outside git. A stored routine that no longer passes the checks (a hand edit,
a kind from a newer Logos) is left out when the file is read: it is not shown and never runs, and is kept in the
file as it is (a fix or a rollback brings it back). Beside it,
``routine-runs.json``: the last :data:`RUNS_KEEP` runs of each (:meth:`Store.runs`), numbers and outcomes only.

Never logged: a phrase, a label, a line or a request. Only that one ran, and how many steps.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

FILE = "routines.json"
RUNS_FILE = "routine-runs.json"
RUNS_KEEP = 20                      # runs kept per routine
MAX_ROUTINES = 30                   # per agent
MAX_NAME = 40
MAX_PHRASES = 8                     # ways of saying it, per routine
MAX_PHRASE = 80                     # characters
MAX_PHRASE_WORDS = 12               # as a quick command's (gateway/fast_home.py MAX_WORDS)
MAX_STEPS = 8
MIN_TIMER_S = 5
MAX_TIMER_S = 12 * 3600
MIN_WAIT_S = 5
MAX_WAIT_S = 3600
MAX_LABEL = 40
MAX_SAY = 200                       # characters: a sentence or two read aloud (the speaker's own limit is 240)
MAX_ASK = 300                       # a request for the agent
MAX_ITEM = 60                       # a list item, as a remembered list command's
MAX_THING = 100                     # the name of a scene, a room, a light or a list (as long as an id, _THING)
MAX_TARGETS = 10                    # rooms and lights in one step, as a quick command's
MAX_REASON = 160
#: Never part of a step, whatever the house offers (gateway/fast_home.py NEVER_DOMAINS: locks, covers, heating…).
NEVER = ("lock", "alarm_control_panel", "cover", "climate", "camera", "siren", "valve", "water_heater")
#: What a step's outcome may be, in a run's record.
OUTCOMES = ("done", "skipped", "failed", "started", "waiting", "handed", "parked", "not reached")
_ID = re.compile(r"^a[0-9a-f]{10}$")
_RUN = re.compile(r"^r[0-9a-f]{8}$")
_AGENT = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
_PERSON = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
_SCENE = re.compile(r"^scene\.[a-z0-9_]{1,80}$")
_THING = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
#: What plain words never have: tags, formatting marks, anything a template or a shell would read.
_MARKUP = re.compile(r"[<>{}\[\]*_#|`~\\^=$]")
_LINK = re.compile(r"(?:https?://|www\.)", re.I)
_lock = threading.RLock()


class Invalid(ValueError):
    """A routine (or a part of one) that cannot be used; the message is shown to the person as it is, and given
    to the agent as it is."""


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


def house_name(value: Any, limit: int, what: str) -> str:
    """A name as the house has it (a scene, a room, a light, a list): one line, no tags. 7 Dec review: not
    :func:`plain_text`, which refused "kitchen_ceiling" or "Lamp #2", names nobody typed here."""
    if not isinstance(value, str):
        raise Invalid(f"{what} must be words.")
    if any(ord(c) < 32 and c not in "\t\n\r" for c in value) or re.search(r"[<>]", value):
        raise Invalid(f"{what}: plain words only, no tags.")
    text = " ".join(value.split())
    if not text:
        raise Invalid(f"{what} is empty.")
    if len(text) > limit:
        raise Invalid(f"{what} is too long: at most {limit} characters.")
    return text


def key_of(text: Any) -> str:
    """How a phrase is compared: the quick commands' own normal form ("It's tea time, please!" -> "its tea time")."""
    from gateway import fast_home as fh
    return fh.skeleton(text)


def phrase_problem(text: str) -> str:
    """Why these words cannot start a routine ("" when they can): they already mean something that is answered
    before any routine is looked at."""
    from gateway import fast_home as fh
    q = text.rstrip(".!?")
    key = key_of(text)
    if not key:
        return "Type what is said to start it."
    if len(key.split()) > MAX_PHRASE_WORDS:
        return f"“{q}” is too long: a phrase is at most {MAX_PHRASE_WORDS} words."
    if fh.reply_like(text) or fh.answer_to_offer(text):
        return f"“{q}” is how a question is answered, so it can't start a routine."
    if fh.undo_kind(text)[0]:
        return f"“{q}” is how a quick command is undone, so it can't start a routine."
    try:
        from gateway import timers as tm
        if tm.parse(text) is not None or tm.is_stop(text)[0] or tm.stops_ringing(text):
            return f"“{q}” is already a timer command, so it can't start a routine."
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
    """"3 minute", "45 second", "2 hour" for a length in one unit; "" otherwise."""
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
        raise Invalid(f"At most {MAX_PHRASES} phrases start one routine.")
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


def _seconds(part: Mapping[str, Any], low: int, high: int, need: str, span: str) -> int:
    secs = part.get("seconds")
    if secs is None and isinstance(part.get("duration"), str):          # "3 minutes", as a person or an agent says it
        from gateway import timers as tm
        secs = tm.parse_duration(part["duration"][:80])
    if isinstance(secs, bool) or not isinstance(secs, (int, float)) or secs != int(secs):
        raise Invalid(need)
    if not low <= int(secs) <= high:
        raise Invalid(span)
    return int(secs)


def _timer_step(part: Mapping[str, Any]) -> Dict[str, Any]:
    _only(part, ("kind", "seconds", "duration", "label"), "A timer step")
    secs = _seconds(part, MIN_TIMER_S, MAX_TIMER_S, "A timer needs its length: a number of seconds, or words like “3 minutes”.",
                    f"A timer here is between {MIN_TIMER_S} seconds and {MAX_TIMER_S // 3600} hours.")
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


def _wait_step(part: Mapping[str, Any]) -> Dict[str, Any]:
    _only(part, ("kind", "seconds", "duration"), "A wait step")
    return {"kind": "wait", "seconds": _seconds(
        part, MIN_WAIT_S, MAX_WAIT_S, "A wait needs its length: a number of seconds, or words like “30 seconds”.",
        f"A wait is between {MIN_WAIT_S} seconds and {MAX_WAIT_S // 3600} hour. For longer, or to see it count down, use a timer.")}


def _say_step(part: Mapping[str, Any]) -> Dict[str, Any]:
    _only(part, ("kind", "text"), "A say step")
    return {"kind": "say", "text": plain_text(part.get("text"), MAX_SAY, "The line to say")}


def _scene_step(part: Mapping[str, Any]) -> Dict[str, Any]:
    _only(part, ("kind", "scene", "name", "room"), "A scene step")
    if not isinstance(part.get("scene"), str) or not _SCENE.match(part["scene"]):
        raise Invalid("A scene step needs one of the house's scenes.")
    out = {"kind": "scene", "scene": part["scene"], "name": house_name(part.get("name"), MAX_THING, "The scene's name")}
    if part.get("room") not in (None, ""):
        out["room"] = house_name(part["room"], MAX_THING, "The scene's room")
    return out


def _lights_step(part: Mapping[str, Any]) -> Dict[str, Any]:
    _only(part, ("kind", "entities", "names", "what", "on", "brightness"), "A lights step")
    ids = part.get("entities")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and _THING.match(i) for i in ids):
        raise Invalid("A lights step needs at least one room or light of the house.")
    ids = list(dict.fromkeys(ids))
    if len(ids) > MAX_TARGETS:
        raise Invalid(f"At most {MAX_TARGETS} rooms and lights in one step.")
    if any(i.split(".", 1)[0] in NEVER for i in ids):
        raise Invalid("A routine only switches lights, and the switches and plugs an admin ticked: never locks, "
                      "covers, heating or the like.")
    names = part.get("names")
    if not isinstance(names, Mapping) or set(names) != set(ids):
        raise Invalid("A lights step keeps the name of each room or light it switches.")
    on = part.get("on")
    if not isinstance(on, bool):
        raise Invalid("A lights step is on or off: true or false.")
    out: Dict[str, Any] = {"kind": "lights", "entities": ids,
                           "names": {i: house_name(names[i], MAX_THING, "A light's name") for i in ids},
                           "what": house_name(part.get("what"), 200, "What it switches"), "on": on}
    b = part.get("brightness")
    if b is not None:
        if isinstance(b, bool) or not isinstance(b, int) or not 1 <= b <= 100:
            raise Invalid("Brightness is 1 to 100%.")
        if not on:
            raise Invalid("A brightness goes with on, not off.")
        out["brightness"] = b
    return out


def _list_step(part: Mapping[str, Any]) -> Dict[str, Any]:
    _only(part, ("kind", "list", "item"), "A list step")
    return {"kind": "list_add", "list": house_name(part.get("list"), MAX_THING, "The list's name"),
            "item": plain_text(part.get("item"), MAX_ITEM, "The item to add")}


def _ask_step(part: Mapping[str, Any]) -> Dict[str, Any]:
    _only(part, ("kind", "text"), "An ask step")
    return {"kind": "ask_agent", "text": plain_text(part.get("text"), MAX_ASK, "The request for the agent")}


#: kind -> its checker. Adding a kind: a checker here, its words in :func:`trigger_words` / :func:`step_words`, and
#: how it runs in gateway/routines_api.py (docs/routines.md).
TRIGGERS: Dict[str, Callable[[Mapping[str, Any]], Dict[str, Any]]] = {"phrase": _phrase_trigger}
STEPS: Dict[str, Callable[[Mapping[str, Any]], Dict[str, Any]]] = {
    "timer": _timer_step, "say": _say_step, "scene": _scene_step, "lights": _lights_step, "list_add": _list_step,
    "wait": _wait_step, "ask_agent": _ask_step}
#: The steps the agent does (they use the model, and take longer); every other step is done by Logos, at once.
BY_AGENT = ("ask_agent",)
#: The steps the ones after them wait for.
WAITS = ("timer", "wait")
KINDS_TODAY = ("a timer, a wait, a line to say, a scene, lights on or off, an item on a household list, and a "
               "request for the agent")


def step_by(step: Mapping[str, Any]) -> str:
    """Who does it: "logos" or "agent"."""
    return "agent" if step.get("kind") in BY_AGENT else "logos"


def check_trigger(part: Any) -> Dict[str, Any]:
    if not isinstance(part, Mapping) or not isinstance(part.get("kind"), str) or part["kind"] not in TRIGGERS:
        raise Invalid("That is not a way a routine like this can start. Today: a phrase.")
    return TRIGGERS[part["kind"]](part)


def check_step(part: Any) -> Dict[str, Any]:
    if not isinstance(part, Mapping) or not isinstance(part.get("kind"), str) or part["kind"] not in STEPS:
        raise Invalid(f"That is not a step a routine can do. Today: {KINDS_TODAY}.")
    return STEPS[part["kind"]](part)


def check_steps(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise Invalid("A routine needs at least one step.")
    if len(raw) > MAX_STEPS:
        raise Invalid(f"A routine has at most {MAX_STEPS} steps.")
    steps = [check_step(s) for s in raw]
    asks = [i for i, s in enumerate(steps) if s["kind"] in BY_AGENT]
    if len(asks) > 1:
        raise Invalid("A routine asks the agent at most once.")
    if asks and asks[0] != len(steps) - 1:
        raise Invalid("Asking the agent is the last step: what it answers ends the routine.")
    if asks and any(s["kind"] in WAITS for s in steps):
        raise Invalid("The agent can only be asked at once, not after a timer or a wait.")
    return steps


def check_by(by: Any) -> Dict[str, Any]:
    """Who made it: ``{"kind": "agent" | "person", "name": ...}``. An agent's also says whether a person's own turn
    was behind it (``"asked": true | false``, from the turn's origin ticket, gateway/routines_api.py); a routine
    from before has no ``asked``, which reads as false."""
    kind, name = (str(by.get("kind") or ""), str(by.get("name") or "")) if isinstance(by, Mapping) else ("", "")
    if kind == "agent" and _AGENT.match(name):
        asked = by.get("asked")
        return {"kind": "agent", "name": name, **({"asked": asked} if isinstance(asked, bool) else {})}
    if kind == "person" and _PERSON.match(name):
        return {"kind": "person", "name": name}
    raise Invalid("Who made it is not known.")


_KEYS = ("name", "enabled", "trigger", "steps")
#: Sent back by a page or a tool with what it read: never taken from them.
_READ_ONLY = ("id", "by", "at", "changed", "sentence", "warnings", "runs")


def check(body: Any, old: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The parts of a routine a person or an agent may set (name, enabled, trigger, steps), checked. With
    ``old``, a change: what ``body`` leaves out stays as it was."""
    if not isinstance(body, Mapping):
        raise Invalid("That is not a routine.")
    _only(body, _KEYS + _READ_ONLY, "A routine")
    merged = {k: (body[k] if k in body else (old or {}).get(k)) for k in _KEYS}
    trigger = check_trigger(merged["trigger"])
    steps = check_steps([{k: v for k, v in s.items() if k != "by"} if isinstance(s, Mapping) else s
                         for s in merged["steps"]] if isinstance(merged["steps"], list) else merged["steps"])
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
    words = str((trigger.get("phrases") or ["Routine"])[0]).rstrip(".!?")[:MAX_NAME].strip() or "Routine"
    return words[:1].upper() + words[1:]


# ── as a sentence ────────────────────────────────────────────────────────────────────────────

def _or(items: List[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " or " + items[-1]


def trigger_words(trigger: Mapping[str, Any]) -> str:
    if trigger.get("kind") == "phrase":
        return "When you say " + _or([f"“{p}”" for p in trigger.get("phrases") or []])
    return "When it starts"


def list_label(name: str) -> str:
    """"the shopping list", "the Games list" (as gateway/quick_lists.label)."""
    low = str(name).strip()
    return f"the {low[:1].lower() + low[1:]}" if re.search(r"\blists?$", low.lower()) else f"the {low} list"


def scene_words(step: Mapping[str, Any]) -> str:
    """"Cinema in the lounge" (as gateway/fast_home.scene_label)."""
    room = str(step.get("room") or "")
    return f"{step.get('name') or 'a scene'} in the {room.lower()}" if room else str(step.get("name") or "a scene")


def step_words(step: Mapping[str, Any], agent: str = "the agent") -> str:
    """"3 minute tea timer", "say “Your teas are ready”", "set Cinema in the lounge", "turn off the office lights",
    "ask Home: “what's on today?” (Home does this part, so it takes longer)"."""
    kind = step.get("kind")
    if kind == "timer":
        secs, label = int(step.get("seconds") or 0), str(step.get("label") or "")
        unit = length_words(secs)
        if unit:
            return f"{unit} {label + ' ' if label else ''}timer"
        return f"{label + ' ' if label else ''}timer of {_span(secs)}"
    if kind == "wait":
        return f"wait {_span(int(step.get('seconds') or 0))}"
    if kind == "say":
        return f"say “{step.get('text') or ''}”"
    if kind == "scene":
        return f"set {scene_words(step)}"
    if kind == "lights":
        what = str(step.get("what") or "the lights")
        what = what if what.startswith(("all ", "the ")) else f"the {what}"
        if step.get("brightness") is not None:
            return f"set {what} to {step['brightness']}%"
        return f"turn {'on' if step.get('on') else 'off'} {what}"
    if kind == "list_add":
        return f"add “{step.get('item') or ''}” to {list_label(str(step.get('list') or ''))}"
    if kind == "ask_agent":
        return f"ask {agent}: “{step.get('text') or ''}” ({agent} does this part, so it takes longer)"
    return "a step"


def sentence(a: Mapping[str, Any], agent: str = "the agent") -> str:
    """"When you say “it's tea time”: 3 minute timer, then say “Your teas are ready”"."""
    return f"{trigger_words(a.get('trigger') or {})}: " + ", then ".join(step_words(s, agent) for s in a.get("steps") or [])


def view(a: Mapping[str, Any], agent: str = "the agent") -> Dict[str, Any]:
    """As the page and the agent's tools get it: the routine, how it reads, and who does each step."""
    return {**a, "steps": [{**s, "by": step_by(s)} for s in a.get("steps") or []], "sentence": sentence(a, agent)}


# ── kept per agent ───────────────────────────────────────────────────────────────────────────

class Store:
    """One agent's routines of this kind: ``<agent settings>/<agent>/routines.json``. Every method reads the file
    again (another process, or a hand edit, may have changed it) and the changing ones write it whole, under one
    lock."""

    def __init__(self, env: Mapping[str, str], agent: str, clock: Callable[[], float] = time.time):
        from gateway import agent_settings
        self.agent = agent
        self.path = agent_settings.agent_dir(env, agent) / FILE          # refuses a name that is not an agent's
        self.runs_path = self.path.with_name(RUNS_FILE)
        self.clock = clock

    def _raw(self) -> List[Any]:
        """The file's rows as they are, checked or not."""
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return []
        rows = data.get("routines") if isinstance(data, dict) else None
        return rows if isinstance(rows, list) else []

    def all(self) -> List[Dict[str, Any]]:
        """Every routine that passes the checks, oldest first."""
        out: List[Dict[str, Any]] = []
        for row in self._raw():
            got = _stored(row)
            if got is not None and all(got["id"] != o["id"] for o in out):
                out.append(got)
        return out[:MAX_ROUTINES]

    def _save(self, rows: List[Dict[str, Any]]) -> None:
        """``rows`` (what :meth:`all` gave, changed) in their places. 7 Dec review: a row that is not shown (it no
        longer passes the checks, or is past the limit) stays in the file as it was, so a fix or a rollback brings
        it back; it was erased by the next change."""
        from gateway import agent_settings
        shown = {a["id"] for a in self.all()}
        new = {a["id"]: a for a in rows}
        out: List[Any] = []
        for row in self._raw():
            rid = row.get("id") if isinstance(row, dict) else None
            if isinstance(rid, str) and rid in shown:
                if rid in new:
                    out.append(new.pop(rid))
            else:
                out.append(row)
        out += list(new.values())
        agent_settings._write(self.path, json.dumps({"version": 1, "routines": out}, indent=1, ensure_ascii=False))

    def get(self, aid: str) -> Optional[Dict[str, Any]]:
        return next((a for a in self.all() if a["id"] == aid), None)

    def _clash(self, rows: List[Dict[str, Any]], mine: Mapping[str, Any], aid: str = "") -> None:
        """A phrase starts one thing: refused when another routine of this agent has it."""
        taken = {key_of(p): a["name"] for a in rows if a["id"] != aid
                 for p in (a["trigger"].get("phrases") or []) if a["trigger"].get("kind") == "phrase"}
        for p in (mine["trigger"].get("phrases") or []) if mine["trigger"].get("kind") == "phrase" else []:
            if key_of(p) in taken:
                raise Invalid(f"“{p.rstrip('.!?')}” already starts another routine: {taken[key_of(p)]}.")

    def create(self, body: Any, by: Mapping[str, str]) -> Dict[str, Any]:
        mine = check(body)
        who = check_by(by)
        with _lock:
            rows = self.all()
            if len(rows) >= MAX_ROUTINES:
                raise Invalid(f"That is too many: at most {MAX_ROUTINES} of these routines for one agent.")
            self._clash(rows, mine)
            now = self.clock()
            new = {"id": "a" + secrets.token_hex(5), **mine, "by": who, "at": now, "changed": now}
            self._save(rows + [new])
        return new

    def change(self, aid: str, body: Any, by: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        """What ``body`` names is changed; the rest stays, who made it too. ``by`` (an agent's change) is kept as
        ``touched``: the last agent's hand on it and whether a person's own turn was behind that; a person's change
        (no ``by``) takes it off. KeyError when it is no longer there."""
        with _lock:
            rows = self.all()
            old = next((a for a in rows if a["id"] == aid), None)
            if old is None:
                raise KeyError(aid)
            mine = check(body, old)
            self._clash(rows, mine, aid)
            new = {**{k: v for k, v in old.items() if k != "touched"}, **mine,
                   **({"touched": check_by(by)} if by is not None else {}), "changed": self.clock()}
            self._save([new if a["id"] == aid else a for a in rows])
        return new

    def rename_list(self, old: str, new: str) -> int:
        """A household list has another name (9 Dec, renamed on the Lists screen): every step here that adds to
        ``old`` adds to ``new`` from now on. Names are compared as a step's list is found ("The Shopping List" is
        "shopping"). How many routines changed; nothing else about them does."""
        from gateway import quick_lists as ql
        want, new = ql.bare(old), house_name(new, MAX_THING, "The list's name")
        if not want:
            return 0
        with _lock:
            rows, hit = self.all(), 0
            for a in rows:
                mine = [s for s in a["steps"] if s.get("kind") == "list_add" and ql.bare(s.get("list")) == want
                        and s.get("list") != new]
                for s in mine:
                    s["list"] = new
                hit += bool(mine)
            if hit:
                self._save(rows)
        return hit

    def delete(self, aid: str) -> bool:
        with _lock:
            rows = self.all()
            left = [a for a in rows if a["id"] != aid]
            if len(left) == len(rows):
                return False
            self._save(left)
            runs = self._runs()
            if runs.pop(aid, None) is not None:
                self._save_runs(runs)
        return True

    def match(self, text: Any) -> Optional[Dict[str, Any]]:
        """The routine these words start: one that is on, with a phrase that is the whole request."""
        key = key_of(text)
        if not key or len(key.split()) > MAX_PHRASE_WORDS:
            return None
        for a in self.all():
            if a["enabled"] and a["trigger"].get("kind") == "phrase" and any(
                    key_of(p) == key for p in a["trigger"].get("phrases") or []):
                return a
        return None

    # the last runs: what handled the request and what happened (numbers and outcomes only)

    def _runs(self) -> Dict[str, List[Dict[str, Any]]]:
        try:
            data = json.loads(self.runs_path.read_text())
        except (OSError, ValueError):
            return {}
        raw = data.get("runs") if isinstance(data, dict) else None
        out: Dict[str, List[Dict[str, Any]]] = {}
        for aid, rows in (raw.items() if isinstance(raw, dict) else ()):
            if _ID.match(str(aid)) and isinstance(rows, list):
                kept = [r for r in (_run(row) for row in rows) if r is not None][-RUNS_KEEP:]
                if kept:
                    out[aid] = kept
        return out

    def _save_runs(self, runs: Mapping[str, Any]) -> None:
        from gateway import agent_settings
        agent_settings._write(self.runs_path, json.dumps({"version": 1, "runs": runs}, ensure_ascii=False))

    def runs(self, aid: str) -> List[Dict[str, Any]]:
        """The last runs of one routine, newest first."""
        return list(reversed(self._runs().get(aid, [])))

    def every_run(self) -> List[Dict[str, Any]]:
        """The kept runs of every routine of this agent (what failed and why: gateway/failure_digest.py)."""
        return [run for rows in self._runs().values() for run in rows]

    def run_start(self, aid: str, where: str, trigger: str, steps: List[Mapping[str, Any]]) -> str:
        """A run begins: every step "not reached" until it is. Returns the run's id ("" when it could not be kept)."""
        rid = "r" + secrets.token_hex(4)
        run = {"id": rid, "at": self.clock(), "where": where if where in ("speaker", "chat", "test") else "",
               "trigger": trigger if trigger in TRIGGERS else "",
               "steps": [{"kind": str(s.get("kind")), "by": step_by(s), "outcome": "not reached", "reason": ""} for s in steps]}
        try:
            with _lock:
                runs = self._runs()
                runs[aid] = (runs.get(aid, []) + [run])[-RUNS_KEEP:]
                self._save_runs(runs)
        except OSError:
            return ""
        return rid

    def run_step(self, aid: str, rid: str, index: int, outcome: str, reason: str = "") -> None:
        """What became of step ``index`` of run ``rid``. Never raises: a record that cannot be kept stops nothing."""
        if not rid or outcome not in OUTCOMES:
            return
        try:
            with _lock:
                runs = self._runs()
                for run in runs.get(aid, []):
                    if run["id"] == rid and 0 <= index < len(run["steps"]):
                        run["steps"][index].update(outcome=outcome, reason=" ".join(str(reason).split())[:MAX_REASON])
                        self._save_runs(runs)
                        return
        except OSError:
            pass


def _run(row: Any) -> Optional[Dict[str, Any]]:
    """A stored run, as it may be shown; None when it is not one."""
    try:
        if not isinstance(row, dict) or not _RUN.match(str(row.get("id") or "")) or not isinstance(row.get("steps"), list):
            return None
        steps = [{"kind": str(s["kind"]) if s.get("kind") in STEPS else "", "by": "agent" if s.get("by") == "agent" else "logos",
                  "outcome": s["outcome"] if s.get("outcome") in OUTCOMES else "not reached",
                  "reason": str(s.get("reason") or "")[:MAX_REASON]} for s in row["steps"][:MAX_STEPS] if isinstance(s, dict)]
        return {"id": row["id"], "at": float(row.get("at") or 0), "where": str(row.get("where") or "")[:10],
                "trigger": str(row.get("trigger") or "")[:20], "steps": steps}
    except (TypeError, ValueError, KeyError):
        return None


def _stored(row: Any) -> Optional[Dict[str, Any]]:
    """A row of the file as a routine, checked again; None when it is not one (then it is not shown or run)."""
    try:
        if not isinstance(row, dict) or not _ID.match(str(row.get("id") or "")):
            return None
        mine = check({k: row.get(k) for k in _KEYS})
        at = float(row.get("at") or 0)
        return {"id": row["id"], **mine, "by": check_by(row.get("by")), "at": at,
                "changed": float(row.get("changed") or at),
                **({"touched": check_by(row["touched"])} if row.get("touched") else {})}
    except (Invalid, TypeError, ValueError):
        return None
