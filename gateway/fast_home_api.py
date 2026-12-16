"""Quick commands, running (1 Dec): lights at once at the speaker and in the chat, with undo.

The matching is :mod:`gateway.fast_home` (pure). This runs it: it asks the house service what the agent
may control (``fast_index``), switches the lights through the house service with **the agent's own house
token** (so exactly the agent's permissions: its domains, its ``exclude`` list, its household's Home
Assistant add-on), keeps the undo window, the learnt phrases and the last actions, and answers.

Where it runs:

- **The house speaker** (gateway/voice_converse.py) calls :meth:`FastHome.attempt` before the agent. A
  match is done and answered in a few words ("Done: kitchen lights off."), the conversation closes, and
  the exchange is handed to the agent's ``logos-fast-home`` plugin to post in its chat (``op: wait``; its
  ``ack`` names the held turns it posted, which Logos keeps until then).
- **The chat** (Matrix: the Logos chat, or any other Matrix app) goes through the agent's ``logos-fast-home`` plugin,
  which posts each short message here first (``op: try``), before the model sees it.
- **Learning, asked first** (1 Dec: a "Yes." was learnt silently and later switched a light): when the
  agent itself did a home request with one ``set_lights`` call, the plugin sends the phrase and the call
  (``op: offer``). Nothing is saved: Logos keeps it as a suggestion for that chat (or speaker) for
  ``OFFER_S`` and answers one short question, which the plugin puts at the end of the agent's reply: "Want me
  to remember “make it cosy” for the lounge lights?". The next message there decides: a clear yes saves it
  (that agent's own), a clear no drops it and the words are not offered again for ``fh.DECLINE_DAYS``, both
  answered by Logos in a few words without the agent; anything else drops the suggestion and goes to the agent.
- **Undo**: "undo", "no", "put it back", "no, the lounge", "I meant the bedroom", within two minutes, at
  the speaker (with the wake word again) or as the next chat message; the agent's ``undo_quick_command``
  tool (``op: undo``); the agent's Activity page ("Just done", 7 Dec).
- **A private answer at the speaker** (3 Dec): the agent's ``logos-speaker-chat`` plugin asks, as it posts a
  speaker exchange, whether the turn's answer was held as private (``op: speaker_held``, {session_id} →
  {held}; gateway/speaker_privacy.py TURNS): then the post alerts. Same door, same token. Its answer also says where the
  exchange goes (4 Dec, ``room``): a private request of a recognised voice, the person's own chat with Home
  (gateway/speaker_private.py).

- **What happened to a request** (6 Dec, gateway/request_record.py): each chat message that comes here
  (``op: try``) leaves a record of what took it: one of Logos's fixed handlers, or the agent (waiting, when the
  model is known to be off). ``op: requests`` gives the agent its own last records in plain words, for "why
  didn't that work?" (its ``recent_requests`` tool). A speaker exchange Logos did itself is handed over marked
  ``by: logos``, and so is the reply to a chat message it answered, for the chat's small "Done by Logos".

    POST /api/v2/fast-home   {agent, op, ...}   Authorization: Bearer <the agent's fast-home token>
    GET  /api/v2/quick-commands                 the signed-in person's household: commands, phrases, last actions
    POST /api/v2/quick-commands/forget {key}    remove a phrase (or unblock a blocked one)
    POST /api/v2/quick-commands/undo {id}       undo one of the last actions, inside the window
    GET  /api/v2/quick-commands/house           the lights and rooms a command can switch
    POST /api/v2/quick-commands/check {text, id?}           can these words be a phrase (of that command)? why not
    POST /api/v2/quick-commands/commands {entities, on, brightness, phrases}   a new command, made by hand
    PUT  /api/v2/quick-commands/commands/{id} {entities, on, brightness}       what a command does, changed
    POST /api/v2/quick-commands/commands/{id}/phrases {text}                   a phrase added (409: why not)
    POST /api/v2/quick-commands/commands/{id}/delete                           the command and its phrases gone
    POST /api/v2/quick-commands/heard/forget {key?}         one thing heard and not understood, or all of them

  Each takes ``?household=<id>`` for someone who manages several (7 Dec, as /api/v2/understood: Routines ›
  Ready-made works on the household picked there). There is no household on/off switch any more (7 Dec: PUT
  /api/v2/quick-commands is gone, answered 405): an agent's quick commands are turned off in Settings › Permissions.

Settings (3 Dec): a quick command is one thing done (the desk lights on at 80%) with the phrases that do it,
the speaker's mishearings too ("the disk lights"), each added or removed by hand, and what it does editable. What was
said at the speaker that sounded like a light command and was not understood is kept with how often and when (the
words only in the household's own library file, never in a log; ``fh.HEARD_MAX``, ``fh.HEARD_DAYS``), to be made a
phrase in one tap. Anyone in the household sees and changes them, as the learnt phrases before.

Nothing here logs what was said: only the intent ("fast-home off"), the agent and the time taken.
"""
from __future__ import annotations

import asyncio
import collections
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Tuple

try:
    from gateway import fast_home as fh
except ImportError:              # loaded by path (scripts/logos-agent, agent_runtime._sibling): the matcher beside it
    import importlib.util as _ilu
    import sys as _sys
    _spec = _ilu.spec_from_file_location("logos_fast_home", os.path.join(os.path.dirname(__file__), "fast_home.py"))
    fh = _ilu.module_from_spec(_spec)
    _sys.modules["logos_fast_home"] = fh
    _spec.loader.exec_module(fh)

logger = logging.getLogger(__name__)

PATH = "/api/v2/fast-home"
SETTINGS_PATH = "/api/v2/quick-commands"
TOKEN_ENV = "LOGOS_FAST_HOME_TOKEN"
URL_ENV = "LOGOS_FAST_HOME_URL"
SCOPE_ENV = "LOGOS_FAST_HOME_SCOPE"     # "origin": the agent reaches the door for its turn tickets only (uses_door without uses_quick)
RECENT = 20                     # actions kept per household (Settings shows the last 10)
POST_KEEP_S = 120.0             # a speaker exchange not picked up by the agent's plugin by then is dropped
WAIT_S = 25.0                   # the plugin's long poll
HOLD_S = 24 * 3600.0            # a turn the agent could not take, held for its plugin: dropped after a day
HOLD_MAX = 20                   # ... and at most this many per agent (the oldest go first)
HELD_FILE = "speaker-held.json"  # in ~/.config/logos (0600): held turns outlive a restart of Logos
RESEND_S = 60.0                 # a held turn sent but not acknowledged by the plugin: sent again after this
DEFINITION_FOR = 30.0           # seconds a loaded definition is reused
TOKEN_FOR = 300.0
MAX_TEXT = 300                  # a chat message longer than this is not a quick command
OFFER_S = 600.0                 # a "Want me to remember …?" not answered by then is dropped
ASK_S = 40.0                    # "Which room: …?" waits this long for its answer (as a timer's "which one?")
SCENE_NAMES_FOR = 300.0         # seconds the house's scene names are reused to tell whether words could be a scene
CATALOGUE_FOR = 60.0            # 7 Dec: the house as last read, reused for the names told to the agent (never to switch)


#: Words that say a request was more than one light command (a time, a reminder, a second thing): never learnt.
MORE = re.compile(r"\b(and|then|also|remind|reminder|tomorrow|tonight|morning|evening|when|if|after|before|until|"
                  r"minutes?|hours?|seconds?|oclock|at \d|in \d|every|schedule|timer|why|what|how|who)\b")


@dataclass
class Offer:
    """A phrase the agent handled that could become a quick command, waiting for a yes or no."""
    agent: str
    household: str
    phrase: str
    entry: Dict[str, Any]
    lang: str
    at: float


@dataclass
class SceneAsk:
    """"Which room: living room or bedroom?", waiting for its answer where it was asked."""
    agent: str
    household: str
    scenes: List[Any]
    text: str
    key: str
    lang: str
    at: float


class HouseRefused(Exception):
    """The house service said no (its words are for the agent, not the person)."""


# ── who has it ───────────────────────────────────────────────────────────────────────────────

def uses_fast_home(agent: Mapping[str, Any]) -> bool:
    """An agent that works the lights itself (house enabled, the light domain) has quick commands."""
    a = agent or {}
    house = a.get("house") or {}
    if a.get("sandbox") is False or not house.get("enabled"):
        return False
    return "light" in [str(d) for d in (house.get("domains") or ["light", "scene"])]


def uses_quick(agent: Mapping[str, Any]) -> bool:
    """The agent's logos-fast-home plugin reaches Logos at all: for the lights, or for timers (2 Dec: every agent
    can set timers, gateway/timers_api.py, through the same door)."""
    a = agent or {}
    return uses_fast_home(a) or (a.get("sandbox") is not False and a.get("timers") is not False)


def uses_door(agent: Mapping[str, Any]) -> bool:
    """Every agent in a sandbox reaches the door for its turn tickets (``op: origin``, docs/turn-origin.md); the rest of
    the door is for :func:`uses_quick` agents only. An agent outside a sandbox (``sandbox: false``) has no door."""
    return (agent or {}).get("sandbox") is not False


def token_for(agent: str, env: Optional[Mapping[str, str]] = None, key: Optional[bytes] = None) -> str:
    if key is None:
        from gateway import alert_text
        key = alert_text.key(env)
    return hmac.new(key, f"fast-home:{agent}".encode(), hashlib.sha256).hexdigest()


def valid(agent: str, token: str, env: Optional[Mapping[str, str]] = None) -> bool:
    try:
        expected = token_for(agent, env)
    except RuntimeError:
        return False
    return bool(agent) and bool(token) and hmac.compare_digest(expected, token)


def household_of(env: Mapping[str, str], definition: Mapping[str, Any], first_owners=lambda: ()) -> Optional[str]:
    """The household whose quick commands these are: a household agent's own; a person's agent's person's;
    the first with no households file. None: a person in no household (no shared things, F50)."""
    from gateway import households as hh
    data = hh.read(env)
    if data is None:
        return hh.FIRST
    hid = hh.agent_home(definition)
    if hid:
        return hid
    owners = hh._owners(definition)
    if len(owners) == 1:
        return hh.person_home(data, owners[0], first_owners())
    return None


# ── the house service, as the agent ──────────────────────────────────────────────────────────

def mcp_call(url: str, token: str, tool: str, args: Mapping[str, Any], timeout: float = 5.0) -> Dict[str, Any]:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": tool, "arguments": dict(args)}}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:     # noqa: S310 - the house service, on the bridge
            out = json.loads(r.read() or b"{}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise HouseRefused(f"the house service did not answer ({type(e).__name__})")
    if out.get("error"):
        raise HouseRefused(str((out["error"] or {}).get("message") or "refused"))
    result = out.get("result") or {}
    text = "".join(c.get("text", "") for c in result.get("content") or [] if isinstance(c, dict))
    if result.get("isError"):
        raise HouseRefused(text or "refused")
    try:
        return json.loads(text or "{}")
    except ValueError:
        raise HouseRefused("the house service answered something unexpected")


class HouseCaller:
    """``call(agent, tool, args)`` through the house service with that agent's own token."""

    def __init__(self, runtime_of: Callable[[], Any]):
        self.runtime_of = runtime_of
        self._url: Optional[str] = None
        self._tokens: Dict[str, Tuple[str, float]] = {}

    def __call__(self, agent: str, tool: str, args: Mapping[str, Any]) -> Dict[str, Any]:
        from gateway import house_host
        rt = self.runtime_of()
        if rt is None:
            raise HouseRefused("no runtime")
        host = house_host.HouseHost(rt)
        if self._url is None:
            self._url = host.url()                 # `docker network inspect`: once, not on every command
        tok, at = self._tokens.get(agent, ("", 0.0))
        if not tok or time.monotonic() - at > TOKEN_FOR:
            tok = host.token_for(agent)
            self._tokens[agent] = (tok, time.monotonic())
        if not tok:
            raise HouseRefused("this agent has no house token")
        return mcp_call(self._url, tok, tool, args)

    def screen(self, agent: str, tool: str, args: Mapping[str, Any]) -> Dict[str, Any]:
        """The same call for one of Logos's own screens (a quick command's own page, where a person makes a command by
        hand): with the screens' token (house_host.HouseHost.screen_token), which what Settings › Permissions lowered
        for the agent does not bind. Not kept: it changes the moment a cell there does."""
        from gateway import house_host
        rt = self.runtime_of()
        if rt is None:
            raise HouseRefused("no runtime")
        host = house_host.HouseHost(rt)
        if self._url is None:
            self._url = host.url()
        tok = host.screen_token(agent)
        if not tok:
            raise HouseRefused("this agent has no house token")
        return mcp_call(self._url, tok, tool, args)


# ── what happened ────────────────────────────────────────────────────────────────────────────

@dataclass
class Action:
    id: str
    at: float
    household: str
    agent: str
    context: str
    who: str
    phrase: str
    key: str
    source: str
    action: str
    entities: List[str]
    does: str
    before: List[Dict[str, Any]]
    targets_text: str
    brightness: Optional[int] = None
    extra: Dict[str, Any] = field(default_factory=dict)
    undone: bool = False
    stale: bool = False             # something else was said since: a bare "no" no longer undoes it

    def view(self, now: float) -> Dict[str, Any]:
        return {"id": self.id, "at": int(self.at), "phrase": self.phrase[:40], "does": self.does, "who": self.who,
                "agent": self.agent, "undone": self.undone,
                "can_undo": not self.undone and now - self.at < fh.UNDO_WINDOW_S}


@dataclass
class Result:
    handled: bool = False
    reply: str = ""
    intent: str = ""
    note: str = ""                  # what the agent's session is told (chat)
    handover: str = ""              # undone, but the correction is for the agent: what it should know
    to_ha_s: Optional[float] = None  # seconds from the words to the Home Assistant call
    ask: bool = False               # the reply asks something back ("Which room: …?"): the speaker listens for it
    asked: str = ""                 # the answer to such a question: the request it answers (for the chat post)
    private: bool = False           # a personal list's: not posted in a chat others read
    how: str = ""                   # 7 Dec: understood "sounds_like", by "meaning", or from a "learned_retry" wording

    def as_dict(self) -> Dict[str, Any]:
        return {"handled": self.handled, "reply": self.reply, "intent": self.intent, "note": self.note,
                "handover": self.handover}


NOTE = ("[Logos: this was a quick command, done by Logos without you a moment ago. {who}asked “{heard}”; "
        "the answer was “{reply}”. If they say it was wrong, use undo_quick_command; do not guess.]")
VACUUM_NOTE = ("[Logos: this was a quick command about the robot vacuum, answered by Logos without you a moment ago. "
               "{who}asked “{heard}”; the answer was “{reply}”. Nothing is left for you to do. If they ask how it is "
               "going, use vacuum_status; to stop it, vacuum_control.]")
REMEMBERED = ("[Logos: they said yes, so “{phrase}” is now a quick command: Logos will do it at once next time. "
              "Their “{said}” was answered by Logos.]")
DECLINED = "[Logos: they said no to remembering “{phrase}” as a quick command; their “{said}” was answered by Logos.]"
#: How a quick command was understood, for its request record (gateway/request_record.py UNDERSTOOD), by the source
#: of what was done: a name by its sound and a sentence by its meaning are the match's own (fh.Match.how).
HOW_OF_SOURCE = {fh.RETRY: "learned_retry", "meaning": "meaning", "sounds_like": "sounds_like"}
#: Speaker test learn_from_retries (7 Dec): what was just done is kept this long per speaker or chat, for the request
#: that failed before it (voice_converse).
DONE_KEEP_S = 15.0


FULL_FROM = 95        # "on" said of lights already on and under this (percent): they go to full


@dataclass
class Done:
    """What a quick command just did where it was said: for learning the words that failed before it."""
    action: Action
    cat: Optional[fh.Catalogue]
    step: int = 0


HANDOVER = ("A quick command ran a moment ago: they asked “{asked}”, it did “{did}”, and that was put "
            "back because they then said what follows. Work out what they meant and do it.")   # marked as Logos's by logos-fast-home (logos_note.py)


class FastHome:
    """One per gateway (``app["fast_home"]``). Blocking methods: call them in a thread."""

    def __init__(self, env: Mapping[str, str], runtime_of: Callable[[], Any] = lambda: None,
                 caller: Optional[Callable[[str, str, Mapping[str, Any]], Dict[str, Any]]] = None,
                 words: Optional[Callable[[], List[Mapping[str, Any]]]] = None, clock: Callable[[], float] = time.time):
        self.env = env
        self.runtime_of = runtime_of
        self.call = caller or HouseCaller(runtime_of)
        self.words = words or self._household_words        # per agent: its household's (several households)
        self._words_per_agent = words is None
        self.clock = clock
        self.lock = threading.RLock()
        self.recent: Dict[str, Deque[Action]] = {}
        self.posts: Dict[str, List[Dict[str, Any]]] = {}
        self.waiters: Dict[str, asyncio.Event] = {}
        self.polled: Dict[str, float] = {}               # agent -> when its plugin last asked for posts
        self.offers: Dict[Tuple[str, str], Offer] = {}   # (agent, context) -> the one suggestion waiting there
        self._defs: Dict[str, Tuple[dict, float]] = {}
        self.posts.update(self._load_held())             # turns held before a restart of Logos (3 Dec)
        self.scene_asks: Dict[str, SceneAsk] = {}        # context -> "Which room: …?" waiting for its answer
        self._scene_words: Dict[str, Tuple[List[Tuple[str, ...]], float]] = {}   # agent -> its scenes' names, lately
        self._cats: Dict[str, Tuple[fh.Catalogue, float]] = {}   # agent -> the house as last read for it (7 Dec)
        self.counts: Dict[Tuple[str, str], int] = {}     # (kind, speaker or chat) -> how many, for /metrics
        self.last_done: Dict[str, Done] = {}             # context -> what a quick command did there last (7 Dec)
        # Speaker test meaning_match (7 Dec, gateway/meaning.py): scored by words; by the Logos embedder only where
        # LOGOS_MEANING_SCORER=embedder (measured 7 Dec: with the guard rails it added no safety and missed requests).
        from gateway import meaning
        self.meaning_scorer = meaning.EmbedScorer(self._embed_url) \
            if str(env.get("LOGOS_MEANING_SCORER") or "") == "embedder" else None
        self._embed_base: Optional[str] = None
        from gateway import quick_lists
        self.lists = quick_lists.Lists(self)             # "add milk to the shopping list" (3 Dec)

    # helpers

    def off(self, agent: str) -> bool:
        """Quick commands turned off for this agent in Settings › Permissions (the cell itself, or its lights lowered):
        asked before each one, so a change there holds from the next command on. Then everything goes to the agent."""
        from gateway import permission_table
        try:
            return permission_table.quick_off(self.env, agent)
        except Exception:                           # a table that cannot be read lowers nothing (as the services)
            return False

    def lists_off(self, agent: str) -> bool:
        """This agent may not change the household's shared lists (its Household lists lowered in Settings ›
        Permissions): then no list wording is learnt for it. Learning is split by what the wording is about
        (4 Dec): a list's follows the Lists cells, a light's or a scene's the Quick commands cell (:meth:`off`)."""
        from gateway import permission_table
        try:
            return permission_table.lists_off(self.env, agent)
        except Exception:
            return False

    def _household_words(self, agent: str = "") -> List[Mapping[str, Any]]:
        """The household words of this agent's household (with no households file: the one list)."""
        from gateway import household_words as hw
        hid = None
        if agent:
            try:
                rt = self.runtime_of()
                first = getattr(rt, "_first_household_owners", None) or (lambda: ())
                hid = household_of(self.env, self.definition(agent), first)
            except Exception:
                hid = None
        return hw.load(hw.path(self.env, hid))

    def definition(self, agent: str) -> dict:
        got = self._defs.get(agent)
        if got and time.monotonic() - got[1] < DEFINITION_FOR:
            return got[0]
        rt = self.runtime_of()
        d = rt.load(agent) if rt is not None else {}
        self._defs[agent] = (d, time.monotonic())
        return d

    def household(self, definition: Mapping[str, Any]) -> Optional[str]:
        rt = self.runtime_of()
        first = getattr(rt, "_first_household_owners", None) or (lambda: ())
        return household_of(self.env, definition, first)

    def library(self, hid: str) -> fh.Library:
        return fh.Library(self.env, hid, clock=self.clock)

    def catalogue(self, agent: str, speaker: str = "", screen: bool = False) -> fh.Catalogue:
        """The house as this agent may work it. ``screen``: for a person at one of Logos's own screens (the editor in
        Settings), asked with the screens' token, so it is what the agent's definition gives whatever Settings ›
        Permissions lowered for the agent itself."""
        call = getattr(self.call, "screen", self.call) if screen else self.call
        cat = fh.Catalogue.build(call(agent, "fast_index", {"speaker": speaker} if speaker else {}),
                                 self.words(agent) if self._words_per_agent else self.words())
        self._scene_words[agent] = ([fh._bare(sc.name) for sc in cat.scenes], time.monotonic())
        if not screen and not speaker:
            self._cats[agent] = (cat, time.monotonic())
        return cat

    def recent_catalogue(self, agent: str, fresh_for: float = CATALOGUE_FOR) -> fh.Catalogue:
        """Blocking. The house as :meth:`catalogue` read it for this agent within ``fresh_for`` seconds (a quick command
        that did not match has nearly always just read it), else read now. For words about the house, never for doing."""
        got = self._cats.get(agent)
        if got is not None and time.monotonic() - got[1] < fresh_for:
            return got[0]
        return self.catalogue(agent)

    def house_context(self, agent: str, words: str, definition: Optional[Mapping[str, Any]] = None) -> Tuple[
            Dict[str, List[str]], List[Any]]:
        """Blocking (7 Dec, speaker tests misheard_context and firm_second_try): what the agent is told with a spoken
        request Logos did not do: the house's names (fh.house_names) and Logos's closest guesses at what the words meant
        (gateway/meaning.py ``near``: ranked, never done). ``({}, [])`` for an agent without quick commands, or when the
        house cannot be read."""
        definition = definition if definition is not None else self.definition(agent)
        if not uses_fast_home(definition):
            return {}, []
        from gateway import meaning
        try:
            cat = self.recent_catalogue(agent)
        except Exception as e:
            logger.info("fast-home: %s: no names for the agent (%s)", agent, type(e).__name__)
            return {}, []
        return fh.house_names(cat), meaning.near(words, cat)

    def count(self, kind: str, context: str) -> None:
        """One more scene or list command (``kind``), at the speaker or in the chat: /metrics, and the log."""
        where = "speaker" if str(context).startswith("speaker:") else "chat"
        with self.lock:
            n = self.counts[(kind, where)] = self.counts.get((kind, where), 0) + 1
        logger.info("quick: %s (%s, %d since start)", kind, where, n)

    def render_counts(self) -> str:
        from gateway.metrics import esc
        with self.lock:
            rows = sorted(self.counts.items())
        if not rows:
            return ""
        out = ["# HELP logos_quick_commands_total Scenes and lists done at once by Logos, without the model, by kind.",
               "# TYPE logos_quick_commands_total counter"]
        out += [f'logos_quick_commands_total{{kind="{esc(k)}",where="{w}"}} {n}' for (k, w), n in rows]
        return "\n".join(out) + "\n"

    def _sceneish(self, agent: str, text: str) -> bool:
        """Worth asking the house for its scenes: "scene" said, or one of its scenes' names (as read lately), or,
        when not read lately, the shape of a scene request. Keeps ordinary speech away from the house service."""
        s = fh.normalise(text)
        if re.search(r"\b(?:scene|scenes|ambiance)\b", s):
            return True
        got = self._scene_words.get(agent)
        if got is not None and time.monotonic() - got[1] < SCENE_NAMES_FOR:
            words = s.split()
            return any(n and any(fh.same_name(words[i:i + len(n)], n) for i in range(len(words) - len(n) + 1))
                       for n in got[0])
        return any(p.match(s) for p in fh._SCENE_GRAMMAR)

    def _speaker_room(self, agent: str, context: str, cat: fh.Catalogue) -> str:
        """The room of the speaker that heard it (its assist_satellite's area in Home Assistant), or ""."""
        if cat.speaker_room or not context.startswith("speaker:"):
            return cat.speaker_room
        try:
            from gateway import timers_api
            conf = timers_api.speaker_conf(self.env)
            entity = conf["speakers"].get(context[len("speaker:"):]) or conf["entity"] or ""
            if not entity:
                return ""
            return str(self.call(agent, "fast_index", {"speaker": entity}).get("speaker_room") or "")
        except Exception as e:
            logger.info("fast-home: the speaker's room could not be read (%s)", type(e).__name__)
            return ""

    def _last(self, hid: str, context: Optional[str], agent: Optional[str] = None, fresh: bool = False) -> Optional[Action]:
        now = self.clock()
        for a in reversed(self.recent.get(hid) or ()):
            if now - a.at >= fh.UNDO_WINDOW_S:
                return None
            if (context is not None and a.context != context) or (agent is not None and a.agent != agent):
                continue
            if a.undone or (fresh and a.stale):
                return None
            return a
        return None

    def _mark_stale(self, hid: str, context: str) -> None:
        for a in self.recent.get(hid) or ():
            if a.context == context:
                a.stale = True

    # the switching

    def _switch(self, agent: str, ids: List[str], on: bool, brightness: Optional[int] = None,
                extra: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        # The ticked switches and plugs (4 Dec) go through their own tool, on and off only; the lights as ever.
        plugs = [i for i in ids if str(i).startswith("switch.")]
        lamps = [i for i in ids if not str(i).startswith("switch.")]
        out: Dict[str, Any] = {"done": "on" if on else "off", "ids": [], "before": []}
        if lamps:
            args: Dict[str, Any] = {"targets": lamps, "on": on, "quick": True}
            if on and brightness is not None:
                args["brightness"] = int(brightness)
            for k, v in (extra or {}).items():
                if on and k in ("kelvin", "color", "rgb") and v not in (None, ""):
                    args[k] = list(v) if k == "rgb" else v
            got = self.call(agent, "set_lights", args)
            if not plugs:
                return got
            out["ids"] += list(got.get("ids") or [])
            out["before"] += list(got.get("before") or [])
        if plugs:
            got = self.call(agent, "set_switches", {"targets": plugs, "on": on, "quick": True})
            out["ids"] += list(got.get("ids") or [])
            out["before"] += list(got.get("before") or [])
        return out

    def _run(self, agent: str, m: fh.Match, cat: fh.Catalogue, t0: float) -> Tuple[Dict[str, Any], float, Optional[int]]:
        """Switch what a match says. Returns (the house service's answer, seconds to the call, level)."""
        ids = m.entities
        level = None
        if m.action == "toggle":
            lit = any((cat.lights.get(l) or {}).get("state") == "on" for t in m.targets for l in t.lights)
            m.action = "off" if lit else "on"
        if m.action == "on" and not m.extra:
            # 10 Dec: "turn the living room on" with its lights already on, dimmed, did nothing (on is on). Said of
            # lights that are all on already it means "properly on": full brightness. Undo puts the level back.
            now = [cat.lights.get(l) or {} for t in m.targets for l in t.lights]
            dim = [int(l["brightness"]) for l in now if l.get("state") == "on" and l.get("brightness") is not None]
            if now and all(l.get("state") == "on" for l in now) and dim and min(dim) < FULL_FROM:
                m.action, m.brightness, m.step = "brightness", 100, 0
        if m.action == "brightness" and m.step:
            level = fh.step_to(m, cat)
        elif m.action == "brightness":
            level = m.brightness
        to_ha = time.monotonic() - t0
        out = self._switch(agent, ids, m.action != "off", level, m.extra)
        return out, to_ha, level

    def _record(self, hid: str, agent: str, context: str, who: str, phrase: str, m: fh.Match,
                cat: fh.Catalogue, before: List[Dict[str, Any]], level: Optional[int]) -> Action:
        a = Action(id=secrets.token_hex(6), at=self.clock(), household=hid, agent=agent, context=context, who=who,
                   phrase=" ".join(str(phrase).split())[:80], key=m.key, source=m.source, action=m.action,
                   entities=m.entities, before=before, targets_text=fh.what(m.targets, cat),
                   does=fh.describe({"action": m.action, "entities": m.entities, "brightness": level, **m.extra}, cat),
                   brightness=level, extra=dict(m.extra))
        self.recent.setdefault(hid, collections.deque(maxlen=RECENT)).append(a)
        self.last_done[context] = Done(a, cat, m.step)
        return a

    def _restore(self, a: Action) -> None:
        if a.action.startswith("list_"):                   # a list change: the items taken off again, or put back
            tool = "remove_items" if a.action == "list_add" else "add_items"   # added again, a ticked one is open again
            self.call(str(a.extra.get("via") or a.agent), tool,
                      {"list": a.extra.get("list"), "items": list(a.extra.get("items") or []),
                       "shared": bool(a.extra.get("shared", True))})
            a.undone = True
            return
        groups: Dict[Tuple[Any, ...], List[str]] = {}
        for b in a.before:
            state = str(b.get("state"))
            if state not in ("on", "off"):
                continue                                   # unavailable: nothing to put back
            on = state == "on"
            # A scene changed colours too (3 Dec): its lights go back to their white or colour as well.
            colour = (b.get("kelvin"), tuple(b.get("rgb") or ()) or None) if on else (None, None)
            groups.setdefault((state, b.get("brightness") if on else None, *colour), []).append(str(b["id"]))
        for (state, level, kelvin, rgb), ids in sorted(groups.items(), key=lambda g: (g[0][0], g[0][1] or 0, str(g[0][2:]))):
            extra = {"kelvin": kelvin} if kelvin else {"rgb": list(rgb)} if rgb else {}
            self._switch(a.agent, ids, state == "on", level, extra)
        a.undone = True

    # the entry points

    def attempt(self, agent: str, text: str, context: str, who: str = "", lang: str = "en",
                definition: Optional[Mapping[str, Any]] = None, offer_context: Optional[str] = None) -> Result:
        """Blocking. The quick command in ``text`` done, or ``Result(handled=False)`` for the agent. A yes or no
        to a "Want me to remember …?" asked in ``offer_context`` (default ``context``) is answered here too."""
        t0 = time.monotonic()
        text = str(text or "").strip()[:MAX_TEXT]
        pending = self._take_offer(agent, offer_context or context)     # whatever this is, the question is over
        if pending is not None and text:
            said = fh.answer_to_offer(text)
            if said:
                return self._settle(pending, said, text)
        definition = definition if definition is not None else self.definition(agent)
        if not text or not uses_fast_home(definition):
            return Result()
        # Quick commands turned off for it (Settings › Permissions): no light or scene is done here, nothing is undone
        # but a list change. A remembered list command ("we're out of milk") is a list's: it follows the Lists cells,
        # which the house service holds (it refuses a lowered agent, and then the agent answers).
        off = self.off(agent)
        hid = self.household(definition)
        if not hid:
            return Result()
        with self.lock:
            lib = self.library(hid)                     # inside the lock: a page may be changing it
            answered = None if off else self._scene_answer(agent, text, context, who, lang, t0, lib)
            if answered is not None:
                return answered
            kind, instead = fh.undo_kind(text)
            if kind:
                last = self._last(hid, context, fresh=kind != "undo")
                if last is not None and (not off or last.action.startswith("list_")):
                    return self._undo(last, lib, instead, text, lang, t0)
            hit = lib.lookup(text)
            if hit is not None and str(hit[1].get("agent") or "") not in ("", agent):
                hit = None              # a learnt phrase is that agent's own (1 Dec: Home's phrase fired in a person's agent's chat);
                #                         one made in Settings ("" agent) is the household's, for any of its agents
            if hit is not None and str(hit[1].get("action") or "").startswith("list_"):
                return self._list_command(agent, hid, context, who, text, hit[0], hit[1], lang, lib)
            if off:
                return Result()
            if hit is None:
                robot = self._vacuum(agent, hid, context, who, text, lang, definition, t0)
                if robot is not None:
                    return robot
            if hit is None and not fh.homeish(text) and not self._sceneish(agent, text):
                self._mark_stale(hid, context)
                return Result()
            try:
                cat = self.catalogue(agent)
            except Exception as e:                   # the house service said no, or is not there: the agent answers
                logger.info("fast-home: %s: no catalogue (%s)", agent, str(e)[:80] if isinstance(e, HouseRefused)
                            else type(e).__name__)
                return Result()
            m: Optional[fh.Match] = None
            if hit is not None:
                key, entry = hit
                if entry.get("action") == "scene":
                    if lib.valid(entry, cat):
                        scenes = [sc for sc in cat.scenes if sc.id in (entry.get("entities") or [])]
                        return self._do_scene(agent, hid, context, who, text, scenes, key,
                                              str(entry.get("source") or "learned"), lang, t0, lib, cat)
                elif lib.valid(entry, cat):
                    m = fh.from_entry(key, entry, cat)
                # else: a light renamed or gone (or not this agent's): the agent answers. The command stays, for
                # Settings to show and the household to put right (3 Dec: it may have many phrases, typed by hand).
            if m is None:
                m = fh.match(text, cat)
                if m is not None and lib.blocked(m.key):
                    m = None
            if m is None or m.confidence < fh.CONFIDENT or not m.targets or not fh.quick_ok(m):
                sm = fh.match_scene(text, cat) if hit is None else None
                if sm is not None and not lib.blocked(sm.key):
                    return self._scene_matched(agent, hid, context, who, text, sm, lang, t0, lib, cat)
                meant = self._by_meaning(agent, hid, context, who, text, lang, t0, lib, cat) if hit is None else None
                if isinstance(meant, Result):
                    return meant
                m = meant
                if m is None:
                    self._mark_stale(hid, context)
                    return Result()
            if m.action == "query":
                reply = fh.sentence(m, cat, lang)
                return Result(True, reply, "query", self._note(who, text, reply))
            try:
                out, to_ha, level = self._run(agent, m, cat, t0)
            except HouseRefused as e:
                logger.info("fast-home: %s: the house service refused (%s); the agent will answer", agent, str(e)[:80])
                return Result()
            self._mark_stale(hid, context)
            self._record(hid, agent, context, who, text, m, cat, list(out.get("before") or []), level)
            if m.source in fh.LIBRARY_SOURCES:
                lib.used(m.key)
            reply = unreachable_reply(out, m, cat, lang) or fh.sentence(m, cat, lang, level)
            return Result(True, reply, m.action, self._note(who, text, reply), to_ha_s=to_ha,
                          how=m.how or HOW_OF_SOURCE.get(m.source, ""))

    def _by_meaning(self, agent: str, hid: str, context: str, who: str, text: str, lang: str, t0: float,
                    lib: fh.Library, cat: fh.Catalogue) -> Any:
        """Speaker test ``meaning_match`` (7 Dec, gateway/meaning.py): what the grammar missed, by what the sentence
        means. A light or switch command to run (an fh.Match, ``how`` "meaning"), a scene already done (a Result), or
        None (the agent answers). Only the score and the scorer are logged."""
        if not fh._test_on("meaning_match"):
            return None
        from gateway import meaning
        try:
            bank = meaning.build(cat, [c for c in lib.commands() if str(c.get("agent") or "") in ("", agent)])
            found = meaning.match(text, cat, bank, self.meaning_scorer)
        except Exception as e:                      # never the request's problem: the agent answers
            logger.info("fast-home: meaning: not worked out (%s)", type(e).__name__)
            return None
        if found is None or lib.blocked(found.key):
            return None
        logger.info("fast-home: %s: understood by meaning (%s, %.2f)", agent, found.scorer, found.score)
        if found.scenes:
            return self._do_scene(agent, hid, context, who, text, found.scenes, found.key, "meaning", lang, t0, lib, cat)
        if found.learned is not None:
            entry = {**found.learned, "source": "meaning"}
            if not lib.valid(entry, cat):
                return None
            if entry.get("action") == "scene":
                scenes = [sc for sc in cat.scenes if sc.id in (entry.get("entities") or [])]
                return self._do_scene(agent, hid, context, who, text, scenes, found.key, "meaning", lang, t0, lib, cat)
            m = fh.from_entry(found.key, entry, cat)
            m.how = "meaning"
            return m if m.targets and fh.quick_ok(m) else None
        found.match.source = "meaning"
        return found.match

    def _embed_url(self) -> str:
        """The Logos embedder's base address on the Docker bridge (gateway/embed_host.py), worked out once; "" when there
        is no runtime to ask. ``LOGOS_EMBED_URL`` in Logos's own environment wins (and "off" turns it off)."""
        given = str(self.env.get("LOGOS_EMBED_URL") or "")
        if given:
            return "" if given == "off" else given
        if self._embed_base is None:
            rt = self.runtime_of()
            if rt is None:
                return ""
            try:
                from gateway import embed_host
                self._embed_base = embed_host.EmbedHost(rt).base_url()
            except Exception:
                self._embed_base = ""
        return self._embed_base

    def whole(self, agent: str, text: str, definition: Optional[Mapping[str, Any]] = None) -> bool:
        """Blocking. Would :meth:`attempt` do these words at once as a light or scene command? Asked while the
        request is still being heard (gateway/voice_complete.py), so it changes nothing: no question is taken, no
        last command made stale, nothing switched, counted or saved; the house is only read (``fast_index``, as
        :meth:`attempt` reads it). It says no where :meth:`attempt` would have to ask or look at what came before
        (an undo, an answer to a question, a scene in several rooms), and for lists, where people pause between
        the things they add. Its words come already through the household's wordings (voice_complete.whole rewrites
        them, as voice_converse does before :meth:`attempt`), so it sees what :meth:`attempt` would see."""
        text = str(text or "").strip()[:MAX_TEXT]
        definition = definition if definition is not None else self.definition(agent)
        if not text or not uses_fast_home(definition) or self.off(agent):
            return False
        hid = self.household(definition)
        if not hid:
            return False
        lib = self.library(hid)
        if fh.undo_kind(text)[0] or fh.answer_to_offer(text):
            return False
        hit = lib.lookup(text)
        if hit is not None and str(hit[1].get("agent") or "") not in ("", agent):
            hit = None
        if hit is not None and str(hit[1].get("action") or "").startswith("list_"):
            return False
        if hit is None and not fh.homeish(text) and not self._sceneish(agent, text):
            return False
        call = self.call
        cat = fh.Catalogue.build(call(agent, "fast_index", {}),
                                 self.words(agent) if self._words_per_agent else self.words())
        if hit is not None:
            return lib.valid(hit[1], cat)
        m = fh.match(text, cat)
        if m is not None and not lib.blocked(m.key) and m.confidence >= fh.CONFIDENT and m.targets and fh.quick_ok(m):
            return True
        sm = fh.match_scene(text, cat)
        return sm is not None and not lib.blocked(sm.key) and len(sm.scenes) == 1

    # the robot vacuum (4 Dec; gateway/quick_vacuum.py)

    def _vacuum(self, agent: str, hid: str, context: str, who: str, text: str, lang: str,
                definition: Mapping[str, Any], t0: float) -> Optional[Result]:
        """"Hoover the hallway", "stop the hoover", "is the hoover done?": done through the agent's own house
        service call (its token, its level in Settings › Permissions, the service's own checks and refusals), and
        answered with what the service said. None when it is not the robot's: no robot on this machine, the agent
        has none, a place that is not a room or preset of this home, or the service not there (the agent answers).
        No undo is kept for it: "stop the hoover" is the way back, and a clean is not put back like a light."""
        from gateway import quick_vacuum as qv
        words = fh.normalise(text)
        if not qv.ish(words):
            return None
        house = (definition or {}).get("house") or {}
        if "vacuum" not in [str(d) for d in (house.get("domains") or [])]:
            return None
        ask = qv.parse(words)
        if ask is None:
            return None
        said_lang = "fr" if ask.lang == "fr" or str(lang or "").lower().startswith("fr") else "en"

        def refusal(e: HouseRefused, sure: bool) -> Optional[Result]:
            """A refusal as the answer: the robot lowered in Settings › Permissions in plain words, the service's
            own reason otherwise (already cleaning, a problem, not reachable). None: for the agent."""
            from gateway import house_service as hs
            why = re.sub(r"^Not done:\s*", "", str(e))        # how the service's door words a refusal
            if hs.VACUUM_OFF in why or hs.VACUUM_LOOK_ONLY in why:
                if not sure:
                    return None
                reply = qv.not_allowed(hs.VACUUM_LOOK_ONLY in why, said_lang)
            elif hs.VACUUM_NOT_SET_UP in why or not why.startswith(("The robot vacuum", "Home Assistant")):
                return None                 # no robot here, not this agent's, or the service did not answer
            else:
                reply = why
            self._mark_stale(hid, context)
            return Result(True, reply, "vacuum-refused", self._vacuum_note(who, text, reply))

        try:
            now = self.call(agent, "vacuum_status", {})
        except HouseRefused as e:
            return refusal(e, ask.sure)
        if ask.kind == "status":
            reply = qv.status(now, said_lang)
            return Result(True, reply, "vacuum-status", self._vacuum_note(who, text, reply))
        try:
            if ask.kind == "control":
                out = self.call(agent, "vacuum_control", {"action": ask.action})
                reply = qv.controlled(out, said_lang)
            else:
                places = qv.resolve(ask, now.get("rooms") or [], now.get("presets") or [])
                if places is None:
                    return None             # not a room or a preset of this home: nothing is guessed
                out = self.call(agent, "clean_rooms", {"rooms": places, "mode": ask.mode})
                reply = qv.started(out, said_lang, everywhere=places == ["everywhere"])
        except HouseRefused as e:
            answered = refusal(e, True)
            if answered is None:
                logger.info("fast-home: %s: the robot vacuum was not reached (%s); the agent will answer", agent, str(e)[:80])
            return answered
        self._mark_stale(hid, context)
        return Result(True, reply, f"vacuum-{ask.kind}", self._vacuum_note(who, text, reply),
                      to_ha_s=time.monotonic() - t0)

    def _vacuum_note(self, who: str, heard: str, reply: str) -> str:
        return VACUUM_NOTE.format(who=f"{who} " if who else "They ", heard=" ".join(heard.split())[:200], reply=reply)

    # scenes (3 Dec)

    def _scene_matched(self, agent: str, hid: str, context: str, who: str, text: str, sm: fh.SceneMatch, lang: str,
                       t0: float, lib: fh.Library, cat: fh.Catalogue) -> Result:
        """One scene: done. The same name in several rooms and no room said: the speaker's own room, else "Which
        room: living room or bedroom?", and the answer is listened for."""
        scenes = sm.scenes
        if len(scenes) > 1:
            here = self._speaker_room(agent, context, cat)
            mine = [sc for sc in scenes if here and fh.room_is(here, sc.room)]
            if len(mine) == 1:
                scenes = mine
        if len(scenes) > 1:
            self.scene_asks[context] = SceneAsk(agent, hid, scenes, text, sm.key, lang, self.clock())
            self._mark_stale(hid, context)
            self.count("scene_which", context)
            return Result(True, fh.which_room(scenes, lang), "scene_which", ask=True)
        return self._do_scene(agent, hid, context, who, text, scenes, sm.key, "grammar", lang, t0, lib, cat, sm.how)

    def _scene_answer(self, agent: str, text: str, context: str, who: str, lang: str, t0: float,
                      lib: fh.Library) -> Optional[Result]:
        """The answer to "Which room: …?", asked here a moment ago; None when it is not one (the question is over)."""
        q = self.scene_asks.pop(context, None)
        if q is None or q.agent != agent or self.clock() - q.at > ASK_S or not text:
            return None
        chosen = fh.pick_room(text, q.scenes)
        if chosen is None:
            return None
        if not chosen:
            self.count("scene_none", context)
            return Result(True, "D'accord, je n'y touche pas." if q.lang == "fr" else "Okay, I left it.", "scene_none",
                          asked=q.text)
        out = self._do_scene(agent, q.household, context, who, q.text, chosen, q.key, "grammar", q.lang, t0, lib)
        out.asked = q.text
        return out

    def _do_scene(self, agent: str, hid: str, context: str, who: str, text: str, scenes: List[fh.Scene], key: str,
                  source: str, lang: str, t0: float, lib: fh.Library, cat: Optional[fh.Catalogue] = None,
                  how: str = "") -> Result:
        if not scenes:
            return Result()
        before: List[Dict[str, Any]] = []
        to_ha = time.monotonic() - t0
        try:
            for sc in scenes:
                out = self.call(agent, "activate_scene", {"scene": sc.id, "quick": True})
                before += [b for b in out.get("before") or [] if isinstance(b, dict)]
        except HouseRefused as e:
            logger.info("fast-home: %s: the house service refused a scene (%s); the agent will answer", agent, str(e)[:80])
            return Result()
        self._mark_stale(hid, context)
        rooms = [sc.room.lower() for sc in scenes if sc.room]
        a = Action(id=secrets.token_hex(6), at=self.clock(), household=hid, agent=agent, context=context, who=who,
                   phrase=" ".join(str(text).split())[:80], key=key, source=source, action="scene",
                   entities=[sc.id for sc in scenes], before=before,
                   targets_text=(" and ".join(rooms) + " lights") if rooms else "lights",
                   does=" and ".join(f"{fh.scene_label(sc)} (scene)" for sc in scenes),
                   extra={"scene": scenes[0].name})
        self.recent.setdefault(hid, collections.deque(maxlen=RECENT)).append(a)
        self.last_done[context] = Done(a, cat)
        if source in fh.LIBRARY_SOURCES:
            lib.used(key)
        reply = fh.scene_sentence(scenes, lang)
        self.count("scene", context)
        return Result(True, reply, "scene", self._note(who, text, reply), to_ha_s=to_ha,
                      how=how or HOW_OF_SOURCE.get(source, ""))

    def _scene_instead(self, last: Action, instead: str, back: str, text: str, lang: str, t0: float) -> Result:
        """"No, the bedroom" after a scene: put back, then the same scene in the room they meant."""
        try:
            cat = self.catalogue(last.agent)
        except HouseRefused:
            cat = None
        name = fh._bare(str(last.extra.get("scene") or ""))
        room = re.sub(r"^(?:in |dans )?(?:the |la |le |l )?", "", fh.normalise(instead))
        hits = [sc for sc in (cat.scenes if cat is not None else []) if fh.same_name(fh._bare(sc.name), name)
                and fh.room_is(room, sc.room)]
        if len(hits) != 1:
            return Result(False, back, "undo_handover", handover=HANDOVER.format(asked=last.phrase, did=last.does))
        done = self._do_scene(last.agent, last.household, last.context, last.who, last.phrase, hits, last.key,
                              "corrected", lang, t0, self.library(last.household))
        if not done.handled:
            return Result(True, back, "undo")
        reply = f"{back} {done.reply}"
        return Result(True, reply, "correct", self._note("", text, reply), to_ha_s=done.to_ha_s)

    # lists: the household's quick commands that add or remove a fixed item ("we're out of milk"), and undo

    def _list_command(self, agent: str, hid: str, context: str, who: str, text: str, key: str,
                      entry: Mapping[str, Any], lang: str, lib: fh.Library) -> Result:
        from gateway import quick_lists as ql
        opt = ql.Option(str(entry.get("list") or ""), "shared", agent)
        items = [str(i) for i in entry.get("items") or []]
        lang = lang if lang in ("en", "fr") else "en"
        try:
            if entry.get("action") == "list_add":
                out = self.call(agent, "add_items", {"list": opt.name, "items": items, "shared": True})
                done = list(out.get("added") or []) + list(out.get("back_on_the_list") or [])
                reply = ql.said_added(done, list(out.get("already_on_it") or []), opt.name, lang)
            else:
                out = self.call(agent, "remove_items", {"list": opt.name, "items": items, "shared": True})
                done = list(out.get("removed") or [])
                reply = ql.said_removed(done, [], opt.name, lang)
        except HouseRefused as e:
            logger.info("fast-home: %s: the house service refused a list command (%s)", agent, str(e)[:80])
            return Result()
        intent = str(entry.get("action"))
        if done:
            self.record_list(agent, context, who, text, intent, opt, done, key=key,
                             source=str(entry.get("source") or "learned"), hid=hid)
        lib.used(key)
        self.count(intent, context)
        return Result(True, reply, intent, self._note(who, text, reply))

    def record_list(self, agent: str, context: str, who: str, text: str, action: str, opt: Any, items: List[str],
                    key: str = "", source: str = "grammar", hid: Optional[str] = None) -> None:
        """A list change, kept for "undo" like a light command: an add taken off again, a removal put back."""
        if hid is None:
            try:
                hid = self.household(self.definition(agent))
            except Exception:
                hid = None
        if not hid:
            return
        with self.lock:
            a = Action(id=secrets.token_hex(6), at=self.clock(), household=hid, agent=agent, context=context, who=who,
                       phrase=" ".join(str(text).split())[:80], key=key, source=source, action=action, entities=[],
                       before=[], targets_text=str(opt.name),
                       does=f"{', '.join(items)} {'on' if action == 'list_add' else 'off'} {opt.name}",
                       extra={"list": opt.name, "items": list(items), "via": opt.agent,
                              "shared": getattr(opt, "kind", "shared") == "shared"})
            self._mark_stale(hid, context)
            self.recent.setdefault(hid, collections.deque(maxlen=RECENT)).append(a)

    def _note(self, who: str, heard: str, reply: str) -> str:
        return NOTE.format(who=f"{who} " if who else "They ", heard=" ".join(heard.split())[:200], reply=reply)

    def _undo(self, last: Action, lib: fh.Library, instead: str, text: str, lang: str, t0: float) -> Result:
        try:
            self._restore(last)
        except HouseRefused as e:
            logger.info("fast-home: undo failed (%s)", str(e)[:80])
            return Result(True, "I couldn't put it back just now." if lang != "fr" else "Je n'ai pas pu remettre comme avant.",
                          "undo_failed")
        lib.undone(last.key, last.source)
        if last.action.startswith("list_"):
            from gateway import quick_lists as ql
            items = ql.joined(list(last.extra.get("items") or []), lang)
            where = ql.label(str(last.extra.get("list") or ""), lang)
            back = (f"Remis comme avant : {items}, {where}." if lang == "fr" else
                    f"Put back: {items} {'off' if last.action == 'list_add' else 'back on'} {where}.")
            self.count("list_undo", last.context)
            if instead:
                return Result(False, back, "undo_handover", handover=HANDOVER.format(asked=last.phrase, did=last.does))
            return Result(True, back, "undo", self._note("", text, back))
        if last.action == "scene":
            back = (f"Remis comme avant : {last.targets_text}." if lang == "fr"
                    else f"Put back: {last.targets_text} as they were.")
            self.count("scene_undo", last.context)
            if instead:
                return self._scene_instead(last, instead, back, text, lang, t0)
            return Result(True, back, "undo", self._note("", text, back))
        back = fh.put_back(last.before, last.targets_text, lang)
        if not instead:
            return Result(True, back, "undo", self._note("", text, back))
        try:
            cat = self.catalogue(last.agent)
        except HouseRefused:
            cat = None
        targets, conf = fh.targets_of(fh.normalise(instead), cat) if cat is not None else ([], 0.0)
        m = fh.Match(last.action, targets, conf, brightness=last.brightness, source="corrected", key=last.key)
        m.extra = dict(last.extra)
        if cat is None or not targets or conf < fh.CONFIDENT or not fh.quick_ok(m):
            return Result(False, back, "undo_handover",
                          handover=HANDOVER.format(asked=last.phrase, did=last.does))
        try:
            out = self._switch(last.agent, m.entities, m.action != "off", last.brightness, m.extra)
        except HouseRefused:
            return Result(True, back, "undo")
        self._record(last.household, last.agent, last.context, last.who, last.phrase, m, cat,
                     list(out.get("before") or []), last.brightness)
        entry = {"action": m.action, "entities": m.entities, "names": {t.id: t.name for t in targets},
                 "brightness": last.brightness if m.action == "brightness" else None, **m.extra}
        entry["does"] = fh.describe(entry, cat)
        lib.learn(last.phrase, {**entry, "agent": last.agent}, source="corrected", allow_blocked=True)
        done = fh.sentence(m, cat, lang, last.brightness)
        reply = f"{back} {done}"
        return Result(True, reply, "correct", self._note("", text, reply), to_ha_s=time.monotonic() - t0)

    def undo_by_agent(self, agent: str, instead: str = "", definition: Optional[Mapping[str, Any]] = None) -> Result:
        """The agent's ``undo_quick_command``: the last quick command it did, inside the window."""
        definition = definition if definition is not None else self.definition(agent)
        hid = self.household(definition)
        if not hid or not uses_fast_home(definition):
            return Result(False, "There is no quick command to undo.")
        with self.lock:
            last = self._last(hid, None, agent=agent)
            if last is None:
                return Result(False, "There is no quick command from the last two minutes to undo.")
            return self._undo(last, self.library(hid), instead, "undo", "en", time.monotonic())

    def undo_by_id(self, hid: str, action_id: str) -> Result:
        with self.lock:
            for a in self.recent.get(hid) or ():
                if a.id == action_id:
                    if a.undone or self.clock() - a.at >= fh.UNDO_WINDOW_S:
                        return Result(False, "That can no longer be undone.")
                    return self._undo(a, self.library(hid), "", "undo", "en", time.monotonic())
        return Result(False, "That can no longer be undone.")

    def _candidate(self, agent: str, phrase: str, call: Mapping[str, Any],
                   definition: Optional[Mapping[str, Any]] = None
                   ) -> Optional[Tuple[str, fh.Library, Dict[str, Any], fh.Catalogue]]:
        """(household, library, entry, catalogue) when the agent's one house call for ``phrase`` could be a quick
        command: short, says what to do by itself, not built in already, not declined lately. The call is a
        ``set_lights`` (lights only), an ``activate_scene`` or (3 Dec) one ``add_items``/``remove_items`` on a household
        list, its ``tool`` named in it (a call without one is a ``set_lights``, as older plugins send)."""
        definition = definition if definition is not None else self.definition(agent)
        # 7 Dec: never with the wake word in front ("Hey Juno, turn on the kitchen" was learnt so).
        phrase = fh.strip_wake(" ".join(str(phrase or "").split()), wake_names(agent, definition))
        if not phrase or len(phrase) > 120 or not uses_fast_home(definition) or not isinstance(call, Mapping):
            return None
        # What may be learnt goes by what the words are about (4 Dec): a list's wording while the agent may change
        # the shared lists, whatever its Quick commands cell says; a light's or a scene's while quick commands are on.
        tool = str(call.get("tool") or "set_lights")
        listish = tool in ("add_items", "remove_items")
        if self.lists_off(agent) if listish else self.off(agent):
            return None
        if len(fh.skeleton(phrase).split()) > 8 or fh.undo_kind(phrase)[0] or MORE.search(fh.normalise(phrase)):
            return None
        if fh.reply_like(phrase) or fh.answer_to_offer(phrase):
            return None                                   # "Yes.", "no thanks": never offered (1 Dec)
        hid = self.household(definition)
        if not hid:
            return None
        lib = self.library(hid)
        if lib.lookup(phrase) is not None or lib.declined(phrase):
            return None
        try:
            cat = self.catalogue(agent)
        except HouseRefused:
            if not listish:
                return None
            cat = fh.Catalogue(lights={}, targets=[])     # its lights are lowered: a list's wording needs none of them
        if fh.match(phrase, cat) is not None and not lib.blocked(fh.skeleton(phrase)):
            return None                                   # the built-in words have it already
        if fh.match_scene(phrase, cat) is not None and not lib.blocked(fh.skeleton(phrase)):
            return None                                   # a scene's own words, already
        if tool == "activate_scene":
            entry = scene_from_call(call, cat)
            if entry is None or not fh.learnable(phrase, [entry["names"][entry["entities"][0]], entry.get("room") or ""]):
                return None
            return hid, lib, {**entry, "agent": agent}, cat
        if tool in ("add_items", "remove_items"):
            from gateway import quick_lists
            if quick_lists.parse(phrase) is not None:
                return None                               # "add milk to the list": built in, for any item already
            entry = self._list_from_call(agent, tool, call)
            if entry is None or not fh.learnable(phrase, entry["items"]):
                return None
            return hid, lib, {**entry, "agent": agent}, cat
        if tool != "set_lights" or fh.relative(phrase):
            return None                                   # 7 Dec: "turn up kitchen" is a step, never a fixed level
        entry = fh.entry_from_call(call, cat)
        if entry is not None:
            lit = {l for t in cat.targets if t.id in entry["entities"] for l in t.lights}
            rooms = [t.name for t in cat.targets if t.kind == "room" and lit & set(t.lights)]
            if not fh.learnable(phrase, [*(entry.get("names") or {}).values(), *rooms]):
                return None                               # "yes", "increase the brightness": only meant something then
        if entry is None or any(not l.startswith("light.") for e in entry["entities"]
                                for t in cat.targets if t.id == e for l in t.lights):
            return None
        return hid, lib, {**entry, "agent": agent}, cat

    def learn_from_retry(self, agent: str, failed: str, context: str,
                         definition: Optional[Mapping[str, Any]] = None) -> Optional[str]:
        """Speaker test ``learn_from_retries`` (7 Dec). A request that went wrong (``failed``: its words, as heard) was
        followed, at the same speaker, by one a quick command did at once (what :attr:`last_done` holds for
        ``context``): the failed words become another wording of it, in the household's library, marked as learnt
        from a retry (fh.RETRY: Routines shows it, with Remove; undone, it is forgotten). Only lights, switches and
        scenes; only when fh.retry_learnable says so; never over a wording that means something already, nor words
        the quick commands understand now. The phrase's key when learnt, else None. Blocking; never raises."""
        try:
            if not fh._test_on("learn_from_retries") or not failed:
                return None
            got = self.last_done.get(context)
            if got is None or self.clock() - got.action.at > DONE_KEEP_S:
                return None
            a = got.action
            if a.agent != agent or a.undone or got.step or a.action not in ("on", "off", "brightness", "scene"):
                return None
            definition = definition if definition is not None else self.definition(agent)
            if self.off(agent):
                return None
            words = fh.strip_wake(" ".join(str(failed).split()), wake_names(agent, definition))
            cat = got.cat if got.cat is not None else self.catalogue(agent)
            if a.action == "scene":
                scenes = [sc for sc in cat.scenes if sc.id in a.entities]
                if len(scenes) != 1:
                    return None
                names = [scenes[0].name, scenes[0].room]
                entry = fh.scene_entry(scenes[0].id, cat, agent)
            else:
                by_id = {t.id: t for t in cat.targets}
                picked = [by_id[i] for i in a.entities if i in by_id]
                if len(picked) != len(a.entities) or not picked:
                    return None
                names = [t.name for t in picked] + [cat.room_of(l) for t in picked for l in t.lights]
                entry = {"action": a.action, "entities": list(a.entities), "names": {t.id: t.name for t in picked},
                         "what": fh.what(picked, cat), "agent": agent,
                         **({"brightness": a.brightness} if a.action == "brightness" else {}),
                         **{k: v for k, v in a.extra.items() if k in ("kelvin", "color") and a.action != "off"}}
                entry["does"] = fh.describe(entry, cat)
            if not fh.retry_learnable(words, a.phrase, a.action, names):
                return None
            if fh.match(words, cat) is not None or fh.match_scene(words, cat) is not None:
                return None                               # understood now (or as something else): nothing to learn
            with self.lock:
                lib = self.library(a.household)
                key = fh.skeleton(words)
                if lib.lookup(words) is not None or lib.blocked(key) or lib.declined(words):
                    return None                           # it means something already: never overwritten
                got_key = lib.learn(words, entry, source=fh.RETRY)
            if got_key:
                logger.info("fast-home: %s learnt a wording from a retry", agent)
            return got_key
        except Exception as e:
            logger.info("fast-home: learning from a retry failed (%s)", type(e).__name__)
            return None

    def learn(self, agent: str, phrase: str, call: Mapping[str, Any],
              definition: Optional[Mapping[str, Any]] = None) -> bool:
        """Remember ``phrase`` -> the agent's light call now, without asking. Not reachable from the agents' door
        (which only offers, :meth:`offer`); kept for the gateway's own use and tests."""
        got = self._candidate(agent, phrase, call, definition)
        return got is not None and got[1].learn(" ".join(str(phrase).split()), got[2]) is not None

    def offer(self, agent: str, phrase: str, call: Mapping[str, Any], context: str, lang: str = "",
              definition: Optional[Mapping[str, Any]] = None) -> str:
        """The agent did a home request the slow way, with one light call that worked. Nothing is saved: the
        phrase waits in ``context`` for a yes, and the question to end the agent's reply with is returned
        ("" when these words are not worth offering)."""
        if not context:
            return ""
        got = self._candidate(agent, phrase, call, definition)
        if got is None:
            return ""
        hid, _, entry, cat = got
        phrase = fh.strip_wake(" ".join(str(phrase).split()),
                               wake_names(agent, definition if definition is not None else self.definition(agent)))
        lang = lang if lang in ("en", "fr") else _lang_of(phrase)
        by_id = {t.id: t for t in cat.targets}
        doing = doing_text(entry, lang)
        targets_text = "" if doing else fh.what([by_id[i] for i in entry["entities"] if i in by_id], cat)
        with self.lock:
            now = self.clock()
            for k in [k for k, o in self.offers.items() if now - o.at >= OFFER_S]:
                del self.offers[k]
            self.offers[(agent, context)] = Offer(agent, hid, phrase, entry, lang, now)   # only the latest
        return fh.offer_question(phrase, targets_text, lang, doing=doing)

    def _list_from_call(self, agent: str, tool: str, call: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """One add or remove of 1 to 3 plain items on one household list, as a command's entry; None otherwise (a
        personal list: its person's own business, never a phrase the household's speaker does)."""
        if call.get("shared") in (False, "false", "False"):
            return None
        items = call.get("items")
        items = [items] if isinstance(items, str) else items
        if not isinstance(items, list) or not 1 <= len(items) <= 3 or not all(isinstance(i, str) and 0 < len(i.strip()) <= 60
                                                                               for i in items):
            return None                                   # details or due dates: not a fixed phrase's business
        from gateway import quick_lists as ql
        want = ql.bare(str(call.get("list") or ""))
        try:
            lists = [str(l.get("list") or "") for l in (self.call(agent, "list_items", {"shared": True}).get("lists") or [])
                     if l.get("kind", "shared") == "shared"]
        except HouseRefused:
            return None
        hits = [n for n in lists if ql.bare(n) == want] if want else (lists if len(lists) == 1 else [])
        if len(hits) != 1:
            return None
        items = [" ".join(i.split()) for i in items]
        action = "list_add" if tool == "add_items" else "list_remove"
        where = ql.label(hits[0])
        what_ = f"{ql.joined(items)} {'on' if action == 'list_add' else 'off'} {where}"
        return {"action": action, "list": hits[0], "items": items, "entities": [], "names": {}, "what": what_,
                "does": what_}

    def _take_offer(self, agent: str, context: str) -> Optional[Offer]:
        with self.lock:
            o = self.offers.pop((agent, context), None)
        return o if o is not None and self.clock() - o.at < OFFER_S else None

    def _settle(self, o: Offer, said: str, text: str) -> Result:
        """Their yes or no to "Want me to remember …?", answered without the agent."""
        heard = " ".join(text.split())[:40]
        with self.lock:
            lib = self.library(o.household)
            got = lib.learn(o.phrase, o.entry) if said == "yes" else lib.decline(o.phrase)
        if said == "yes":
            if got is None:
                reply = "Je n'ai pas pu le retenir." if o.lang == "fr" else "Sorry, I couldn't remember that one."
                return Result(True, reply, "remember_failed", self._note("", text, reply))
            logger.info("fast-home: %s learnt a quick command (asked first)", o.agent)
            return Result(True, fh.offer_answer("yes", o.phrase, o.lang), "remembered",
                          REMEMBERED.format(phrase=o.phrase[:80], said=heard))
        return Result(True, fh.offer_answer("no", o.phrase, o.lang), "declined",
                      DECLINED.format(phrase=o.phrase[:80], said=heard))

    def listing(self, hid: str) -> Dict[str, Any]:
        lib = self.library(hid)
        now = self.clock()
        with self.lock:
            recent = [a.view(now) for a in reversed(self.recent.get(hid) or ())][:10]
        return {"household": hid, "commands": lib.commands(), "phrases": lib.listing(),
                "heard": lib.heard_list(), "recent": recent, "window_s": int(fh.UNDO_WINDOW_S)}

    # heard at the speaker and not understood (3 Dec)

    def not_understood(self, agent: str, words: str, definition: Optional[Mapping[str, Any]] = None) -> bool:
        """Blocking. Words said at the speaker that sounded like a light command and were not one (voice_converse),
        kept in the household's library to be made a phrase (Routines › Ready-made, 7 Dec). Not for an agent without
        the lights, nor one with quick commands off in Settings › Permissions. The words are never logged."""
        definition = definition if definition is not None else self.definition(agent)
        words = " ".join(str(words or "").split())
        if not words or not uses_fast_home(definition) or self.off(agent) or MORE.search(fh.normalise(words)):
            return False                                # "and remind me…": a request for the agent, not a command
        hid = self.household(definition)
        if not hid:
            return False
        with self.lock:
            lib = self.library(hid)
            return lib.heard(words)

    # Settings' editing: the house as one of the household's agents sees it

    def house_agent(self, hid: str, rt: Any) -> Optional[str]:
        """The agent whose view of the house Settings uses for this household: its household agent if it has the
        lights, else the first of its agents that has them."""
        from gateway.households_api import agents_of
        first = getattr(rt, "_first_household_owners", None) or (lambda: ())
        mine = [(n, d) for n, d in sorted(agents_of(rt).items())
                if uses_fast_home(d) and household_of(self.env, d, first) == hid]
        mine.sort(key=lambda nd: nd[1].get("role") != "household")
        return mine[0][0] if mine else None

    def house_catalogue(self, hid: str, rt: Any) -> Optional[fh.Catalogue]:
        agent = self.house_agent(hid, rt)
        if agent is None:
            return None
        try:                                        # the person's own screen: not bound by the agent's lowered lights
            return self.catalogue(agent, screen=True)
        except HouseRefused as e:
            logger.info("fast-home: settings: no catalogue from %s (%s)", agent, str(e)[:80])
            return None

    # the speaker's exchanges, for the agent's chat

    def queue_post(self, agent: str, heard: str, answer: str, who: str = "", hold: bool = False,
                   plain: bool = False, room: str = "", by: str = "", outcome: str = "", why: str = "") -> None:
        """A speaker exchange for the agent's plugin to post in its chat (its own client: encrypted).

        ``by`` (6 Dec): ``logos`` when Logos itself did what was asked (a quick command, a timer, a routine): the
        chat marks the exchange "Done by Logos". Not for a turn that was not done, nor a note about the agent's.

        ``plain`` (6 Dec): not an exchange but a line of its own, a routine's ``say`` step in the chat
        (gateway/routines_api.py): ``answer`` is posted as an ordinary message, in ``room`` (the chat the
        routine was started in) or the agent's home room.

        ``hold``: a turn the agent could not take (gateway/voice_converse.py). Nothing else posts it (3 Dec:
        "hold the speaker posts encrypted": Logos holds no keys for the agent's room), so it waits until the plugin
        next asks, for up to ``HOLD_S`` (``HOLD_MAX`` per agent, the oldest dropped first), also over a restart of
        Logos, and then goes out in order, saying when it was heard ("At 14:02.").

        ``outcome`` (``not_done``) and ``why`` (off, game, testing, down) (12 Dec):
        the held turn's result as data, for the chat to show without reading the text."""
        now = self.clock()
        with self.lock:
            posts = _fresh(self.posts.get(agent, []), now)
            post = {"heard": heard, "answer": answer, "who": who, "at": now}
            if hold:
                post.update(hold=True, id=secrets.token_hex(6))
            if plain:
                post.update(plain=True, room=str(room or ""))
            if by == "logos":
                post["by"] = "logos"
            for k, v in (("outcome", outcome), ("why", why)):
                if v:
                    post[k] = str(v)
            posts.append(post)
            quick = [p for p in posts if not p.get("hold")][-10:]
            held = [p for p in posts if p.get("hold")][-HOLD_MAX:]
            self.posts[agent] = [p for p in posts if any(p is q for q in quick + held)]
            if hold:
                self._save_held()
        ev = self.waiters.get(agent)
        if ev is not None:
            ev.set()

    def held(self, agent: str) -> int:
        """How many turns the agent could not take wait for its plugin."""
        return sum(1 for p in _fresh(self.posts.get(agent, []), self.clock()) if p.get("hold"))

    def listening(self, agent: str) -> bool:
        """The agent's plugin is asking for posts (a long poll now, or one that ended moments ago)."""
        return self.clock() - self.polled.get(agent, -1e9) < WAIT_S + 15

    def _take(self, agent: str, acks: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Everything waiting for the agent, oldest first, as its plugin gets it.

        ``acks`` (7 Dec review): the held turns the plugin has posted, by id. A plugin that sends them gets each held
        turn until it says it has it (again after RESEND_S): a poll left open by an agent that just went down takes
        nothing for good. ``None``: an older plugin, everything goes as it is taken."""
        now = self.clock()
        with self.lock:
            stored = self.posts.pop(agent, [])
            got = _fresh(stored, now)
            if acks is not None:
                done = set(acks)
                kept = [p for p in got if p.get("hold") and p.get("id") not in done]
                waiting = {id(p) for p in kept}
                got = [p for p in got if not p.get("hold") or (id(p) in waiting and now - p.get("sent", -1e9) >= RESEND_S)]
                for p in got:
                    if p.get("hold"):
                        p["sent"] = now
                if kept:
                    self.posts[agent] = kept
                if len(kept) != sum(1 for p in stored if p.get("hold")):
                    self._save_held()
            elif any(p.get("hold") for p in stored):
                self._save_held()
        return [{"heard": p["heard"], "answer": f"{when_heard(p['at'], now)} {p['answer']}", "who": p.get("who", ""),
                 "at": p["at"], "id": p.get("id", ""), "asked_at": p["at"],
                 **{k: p[k] for k in ("by", "outcome", "why") if p.get(k)}}
                if p.get("hold") else p for p in got]

    async def wait_posts(self, agent: str, wait: float = WAIT_S, acks: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        self.polled[agent] = self.clock()
        got = self._take(agent, acks)
        if acks is not None:
            acks = []                       # taken: what comes while waiting is new
        if got:
            return got
        ev = self.waiters.setdefault(agent, asyncio.Event())
        ev.clear()
        try:
            await asyncio.wait_for(ev.wait(), timeout=wait)
        except asyncio.TimeoutError:
            return []
        finally:
            self.polled[agent] = self.clock()
        return self._take(agent, acks)

    # The held turns on disk, ~/.config/logos/speaker-held.json, readable by Logos only: they hold the words heard,
    # so they go as soon as the agent's plugin has them, or after HOLD_S. Nothing else keeps the words.

    def _held_path(self) -> str:
        base = self.env.get("XDG_CONFIG_HOME") or os.path.join(self.env.get("HOME") or os.path.expanduser("~"), ".config")
        return os.path.join(base, "logos", HELD_FILE)

    def _load_held(self) -> Dict[str, List[Dict[str, Any]]]:
        try:
            with open(self._held_path()) as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        now, out = self.clock(), {}
        for agent, rows in (data.items() if isinstance(data, dict) else ()):
            keep = []
            for r in rows if isinstance(rows, list) else ():
                try:
                    keep.append({"heard": str(r["heard"]), "answer": str(r["answer"]), "who": str(r.get("who") or ""),
                                 "at": float(r["at"]), "hold": True, "id": str(r.get("id") or secrets.token_hex(6)),
                                 **{k: str(r[k]) for k in ("outcome", "why") if r.get(k)}})
                except (KeyError, TypeError, ValueError, AttributeError):
                    continue
            keep = _fresh(keep, now)[-HOLD_MAX:]
            if keep:
                out[str(agent)] = keep
        return out

    def _save_held(self) -> None:
        """Write the held turns, or remove the file when none are left. Never raises (they stay in memory)."""
        now = self.clock()
        data = {a: [{k: p[k] for k in ("heard", "answer", "who", "at", "id", "outcome", "why") if k in p} for p in _fresh(ps, now) if p.get("hold")]
                for a, ps in self.posts.items()}
        data = {a: rows for a, rows in data.items() if rows}
        path = self._held_path()
        try:
            if not data:
                if os.path.exists(path):
                    os.remove(path)
                return
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = f"{path}.{os.getpid()}.tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except OSError as e:
            logger.warning("fast-home: the held speaker turns could not be kept on disk (%s)", type(e).__name__)


def _fresh(posts: List[Dict[str, Any]], now: float) -> List[Dict[str, Any]]:
    """The posts still worth posting: a quick command's for POST_KEEP_S, a held turn for HOLD_S."""
    return [p for p in posts if now - p["at"] < (HOLD_S if p.get("hold") else POST_KEEP_S)]


def when_heard(at: float, now: float) -> str:
    """When a held turn was heard, in the house's time: "At 14:02.", or "Yesterday at 22:10."."""
    then = time.localtime(at)
    clock = time.strftime("%H:%M", then)
    return f"At {clock}." if then[:3] == time.localtime(now)[:3] else f"Yesterday at {clock}."


def wake_names(agent: str, definition: Optional[Mapping[str, Any]]) -> List[str]:
    """What may be said in front of a request to wake this agent: its wake phrases (gateway/wake_host.py), its names."""
    d = definition or {}
    out = [str(d.get(k) or "") for k in ("speaker_name", "display_name")]
    try:
        from gateway import wake_host
        out += [str(p["phrase"]) for p in wake_host.phrases_of(agent, d)]
    except Exception:
        pass
    return [n for n in dict.fromkeys(out) if n.strip()]


def scene_from_call(call: Mapping[str, Any], cat: fh.Catalogue) -> Optional[Dict[str, Any]]:
    """An agent's ``activate_scene`` call (``scene``, ``room``) as a command's entry: the one scene it named."""
    said, room = str(call.get("scene") or ""), str(call.get("room") or "")
    hits = [sc for sc in cat.scenes if sc.id == said] or \
        [sc for sc in cat.scenes if fh.same_name(fh._bare(said), fh._bare(sc.name)) and (not room or fh.room_is(room, sc.room))]
    if len(hits) != 1:
        return None
    return fh.scene_entry(hits[0].id, cat)


def doing_text(entry: Mapping[str, Any], lang: str = "en") -> str:
    """What a scene or list command does, as a verb for "Want me to remember “…” to …?"; "" for lights."""
    action = entry.get("action")
    if action == "scene":
        name = (list((entry.get("names") or {}).values()) or ["the scene"])[0]
        room = str(entry.get("room") or "").lower()
        if lang == "fr":
            return f"mettre la scène {name}" + (f", {room}" if room else "")
        return f"set {name}" + (f" in the {room}" if room else "")
    if action in ("list_add", "list_remove"):
        from gateway import quick_lists as ql
        items, where = ql.joined(list(entry.get("items") or []), lang), ql.label(str(entry.get("list") or ""), lang)
        if lang == "fr":
            return f"{'ajouter' if action == 'list_add' else 'retirer'} {items} {'à' if action == 'list_add' else 'de'} {where}"
        return f"{'add' if action == 'list_add' else 'take'} {items} {'to' if action == 'list_add' else 'off'} {where}"
    return ""


def _lang_of(text: str) -> str:
    try:
        from gateway import speech_lang
        return "fr" if speech_lang.detect(text) == "fr" else "en"
    except Exception:              # loaded by path in an agent's helper: English
        return "en"


def offer_context(agent: str, chat_id: str = "", session_id: str = "") -> str:
    """Where a "Want me to remember …?" waits for its answer: the Matrix chat (as ``op: try`` names it), else the
    hermes session (the house speaker's session for that speaker and day, gateway/voice_converse.py)."""
    if chat_id:
        return f"chat:{agent}:{str(chat_id)[:120]}"
    return f"session:{str(session_id)[:120]}" if session_id else ""


# ── the speaker ──────────────────────────────────────────────────────────────────────────────

async def at_speaker(app: Any, agent: str, definition: Mapping[str, Any], words: str, device: str,
                     who: str = "", lang: str = "en", session: str = "") -> Result:
    """voice_converse: the quick command, or the yes/no to "Want me to remember …?" asked in the speaker's
    ``session``, if it is one. Never raises."""
    fast: Optional[FastHome] = app.get("fast_home")
    if fast is None:
        return Result()
    try:
        # The household's lists first (3 Dec, gateway/quick_lists.py): no house call unless the words are a list's.
        out = await asyncio.to_thread(fast.lists.attempt, agent, words, f"speaker:{device}", who, lang, definition)
        if not out.handled:
            out = await asyncio.to_thread(fast.attempt, agent, words, f"speaker:{device}", who, lang, definition,
                                          offer_context(agent, session_id=session) or None)
    except Exception as e:                       # never the speaker's problem: the agent answers instead
        logger.warning("fast-home: failed at the speaker (%s)", type(e).__name__)
        return Result()
    # Posted in the agent's chat like a timer's answer; not a question back (its answer is, with the request), nor
    # a personal list's in a chat that is not its person's own.
    if out.handled and not out.ask and not out.private:
        fast.queue_post(agent, out.asked or words, out.reply, who, by="logos")
    return out


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────

def _runtime(app: Any) -> Any:
    from gateway import agent_chat
    return agent_chat.runtime_of(app.get("sandbox_backend"))


def _who_of(env: Mapping[str, str], user_id: str) -> str:
    """A Matrix id as the person's username (for "by whom"); "" when not known."""
    uid = str(user_id or "")
    try:
        from gateway import households as hh
        for username, mxid in hh.person_matrix_ids(env).items():
            if mxid == uid:
                return username
    except Exception:
        pass
    m = re.match(r"^@([a-z0-9._=-]{1,40}):", uid)
    return m.group(1) if m and not m.group(1).endswith("-agent") else ""


def _without_ticket(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The body of a gated call (timers) without the origin ticket the plugin sent with it (gateway/origin_ticket.py):
    taken off at this one entry, so the service below never sees it. Nothing checks it yet. Routines keep it: the
    routines door reads it to record whether a person asked (gateway/routines_api.py ``asked_by_person``)."""
    return {k: v for k, v in body.items() if k != "origin"}


async def handle_agent(request: Any) -> Any:
    """POST /api/v2/fast-home {agent, op, ...}: from an agent's logos-fast-home plugin."""
    from aiohttp import web
    from gateway.alert_text import request_token
    try:
        body = await request.json()
        agent, op = str(body["agent"]), str(body.get("op") or "")
        token = request_token(request, body)
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not re.fullmatch(r"[a-z0-9_-]{1,64}", agent) or not valid(agent, token):
        return web.json_response({"error": "forbidden"}, status=403)
    fast: FastHome = request.app["fast_home"]
    if op != "origin" and not uses_quick(await asyncio.to_thread(fast.definition, agent) if hasattr(fast, "definition") else {}):
        return web.json_response({"error": "forbidden"}, status=403)         # a ticket is all the door gives an agent with no lights or timers
    if op == "wait":                      # "ack": the held turns the plugin posted (7 Dec review); absent: an older plugin
        acks = body.get("ack")
        acks = [str(a)[:40] for a in acks[:100]] if isinstance(acks, list) else None
        return web.json_response({"posts": await fast.wait_posts(agent, acks=acks)})
    if op == "timer":                     # the agent's set_timer / list_timers / cancel_timer (gateway/timers_api.py)
        from gateway import timers_api
        return web.json_response(await timers_api.agent_op(request.app, agent, _without_ticket(body)))
    if op == "timer_claim":               # a chat reply that says a timer was set, with no timer tool (7 Dec)
        from gateway import timers_api
        return web.json_response(await timers_api.claim_in_chat(request.app, agent, body))
    if op == "music":                     # the agent's music tool (10 Dec, gateway/agent_music.py)
        from gateway import agent_music
        return web.json_response(await agent_music.agent_op(request.app, agent, body))
    if op == "routine":                # the agent's list / create / change / delete (gateway/routines_api.py)
        from gateway import routines_api
        return web.json_response(await routines_api.agent_op(request.app, agent, body))      # reads the ticket itself (who asked)
    if op == "origin":                    # the plugin's ticket for one turn: why it runs (gateway/turn_origin.py); nothing checks it yet
        from gateway import turn_origin
        return web.json_response(await turn_origin.door(request.app, agent, body))
    if op == "try":
        text = str(body.get("text") or "")
        context = offer_context(agent, chat_id=str(body.get("chat_id") or "")) or f"chat:{agent}:"
        who = await asyncio.to_thread(_who_of, fast.env, str(body.get("user_id") or ""))
        # What took it, for its record (6 Dec, gateway/request_record.py): the handlers looked at, never the words.
        from gateway import request_record
        began, tried = time.time(), ["timer"]

        async def answered(result: Any, handler: str = "", by_routine: bool = False) -> Any:
            """The plugin's answer, with ``by: logos`` when Logos did it itself; the record is kept on the way."""
            done = bool(result.handled) and bool(handler)
            model = None if done else await _model_now(request.app, fast, agent)
            request_record.keep(request.app, request_record.chat_record(
                agent=agent, at=began, seconds=time.time() - began, tried=tried, handler=handler if done or by_routine else "",
                asked=bool(getattr(result, "ask", False)), handed_by_routine=by_routine, model=model,
                how=str(getattr(result, "how", "") or "") if done else ""))
            return web.json_response({**result.as_dict(), **({"by": "logos"} if done else {})})

        # 7 Dec: the household's own wordings ("countdown {time}" means "set a timer for {time}", Routines › Built
        # in; gateway/understood_api.py): the words become their meaning once, here, before any matcher sees them.
        from gateway import understood_api
        text = await understood_api.at_entry(request.app, agent, None, text,
                                             f"chat:{agent}:{str(body.get('chat_id') or '')[:120]}", context)
        # Timers first ("set a timer for 10 minutes"), answered by Logos without the model, like the lights.
        from gateway import timers_api
        timed = await timers_api.in_chat(request.app, agent, text, str(body.get("chat_id") or ""), who)
        if timed.handled:
            return await answered(timed, "timer")
        # The time and the date, from the clock (7 Dec, speaker test "time_and_date"), as at the speaker.
        from gateway import speaker_basics
        tried.append("basic")
        clock = speaker_basics.clock_ask(text)
        if clock is not None:
            from gateway import timers as tm
            definition = await asyncio.to_thread(fast.definition, agent)
            ok, reply, intent = await asyncio.to_thread(speaker_basics.answer, clock, definition, "",
                                                        tm.lang_of(tm.normalise(text)))
            if ok and reply:
                return await answered(timers_api.Result(True, reply, intent), "basic")
        # Routines (6 Dec, gateway/routines_api.py): a phrase that starts one, before the lists and the lights
        # (a phrase that is both starts the routine).
        from gateway import routines_api
        tried.append("routine")
        auto = await routines_api.in_chat(request.app, agent, text, str(body.get("chat_id") or ""), who)
        if auto.handled or auto.ask_agent:     # its last step is the agent's: the message goes on, with what to do
            return await answered(auto, "routine", by_routine=not auto.handled)
        # In a person's own agent's chat, whoever writes is that person (the chat lets in no one else).
        from gateway import house_host
        mine = who or house_host.list_owner(await asyncio.to_thread(fast.definition, agent))
        tried.append("list")
        listed = await asyncio.to_thread(fast.lists.attempt, agent, text, context, mine)
        if listed.handled:
            listed.note = listed.note or fast._note(who, text, listed.reply)
            return await answered(listed, "list")
        tried += ["quick_command", "scene"]
        out = await asyncio.to_thread(fast.attempt, agent, text, context, who)
        if out.handled:
            logger.info("chat: fast-home %s by %s%s", out.intent, agent,
                        f" ({out.to_ha_s * 1000:.0f} ms to Home Assistant)" if out.to_ha_s is not None else "")
        return await answered(out, request_record.handler_of(out.intent) if out.handled else "")
    if op == "requests":                  # the agent's recent_requests: what handled its last requests, and why
        from gateway import request_record
        try:
            definition = await asyncio.to_thread(fast.definition, agent)
        except Exception:
            definition = {}
        name = str(definition.get("display_name") or agent)
        if body.get("period"):            # "what went wrong this week?": counted by reason (gateway/failure_digest.py)
            from gateway import failure_digest
            return web.json_response(await failure_digest.agent_digest(request.app, agent, name, str(body["period"])))
        return web.json_response(request_record.for_agent(request.app.get(request_record.KEY), agent, name))
    if op in ("offer", "learn"):          # "learn": an older plugin; it is asked first all the same, never saved
        context = offer_context(agent, str(body.get("chat_id") or ""), str(body.get("session_id") or ""))
        question = await asyncio.to_thread(fast.offer, agent, str(body.get("phrase") or ""), body.get("call") or {},
                                           context, str(body.get("lang") or ""))
        if question:
            logger.info("fast-home: %s offers to learn a quick command", agent)
        return web.json_response({"learned": False, "question": question})
    if op == "speaker_held":              # logos-speaker-chat: was this speaker turn's answer held as private?
        from gateway import speaker_privacy, speaker_private
        sid = str(body.get("session_id") or "")
        # And where it goes (4 Dec): the asking person's own chat with Home for a private request, else "" (gateway/speaker_private.py).
        return web.json_response({"held": speaker_privacy.TURNS.held(agent, sid),
                                  "room": await speaker_private.route(request.app, agent, sid)})
    if op == "undo":
        out = await asyncio.to_thread(fast.undo_by_agent, agent, str(body.get("instead") or ""))
        return web.json_response({"done": out.handled or out.intent == "undo_handover", "reply": out.reply,
                                  "handover": out.handover})
    return web.json_response({"error": "bad_request"}, status=400)


async def _model_now(app: Any, fast: "FastHome", agent: str) -> Optional[Dict[str, Any]]:
    """Whether the model can answer this agent now, for a chat message's record (gateway/model_ready.py: cheap, a
    tenth of a second at most, never raises): a message handed over while it is off waits for it."""
    try:
        from gateway import agent_chat, model_ready
        definition = await asyncio.to_thread(fast.definition, agent)
        backup = await asyncio.to_thread(agent_chat.has_backup, definition)
        return await model_ready.check(app, _runtime(app), definition, backup)
    except Exception:
        return None


def _signed_in(request: Any) -> Dict[str, str]:
    from aiohttp import web
    from gateway.dashboard_api import _user
    user = _user(request)
    if not user["id"]:
        raise web.HTTPUnauthorized()
    return user


def person_household(rt: Any, env: Mapping[str, str], username: str) -> Tuple[Optional[str], bool]:
    """Blocking: (the person's household, whether it has Home Assistant)."""
    from gateway import households as hh
    from gateway.households_api import agents_of
    agents = agents_of(rt)
    data = hh.current(env, agents)
    homes = hh.homes_of(data, agents)
    hid = hh.FIRST if homes is None else homes.get(username.lower())
    if not hid:
        return None, False
    return hid, hh.addon_on(env, agents, hid, "house")


async def _mine(request: Any) -> Tuple[FastHome, str, Dict[str, str], bool]:
    from aiohttp import web
    user = _signed_in(request)
    fast: FastHome = request.app["fast_home"]
    if request.query.get("household"):
        # Someone who manages several households, on the one picked in Routines › Ready-made (7 Dec): the same rule as
        # /api/v2/understood (household_words_api.household_for), refused when it is not theirs.
        from gateway import understood_api
        _, hid, _, house, _ = await understood_api._mine(request)
        return fast, hid, user, house
    hid, house = await asyncio.to_thread(person_household, _runtime(request.app), fast.env, user["username"])
    if not hid:
        raise web.HTTPForbidden(text='{"error":"no_household","message":"You are not in a household."}',
                                content_type="application/json")
    return fast, hid, user, house


async def handle_list(request: Any) -> Any:
    from aiohttp import web
    fast, hid, _, house = await _mine(request)
    out = await asyncio.to_thread(fast.listing, hid)
    return web.json_response({**out, "house": house})


async def handle_forget(request: Any) -> Any:
    from aiohttp import web
    fast, hid, user, _ = await _mine(request)
    try:
        key = str((await request.json())["key"])
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request"}, status=400)

    def forget() -> bool:
        with fast.lock:
            lib = fast.library(hid)
            return lib.forget(key) or lib.unblock(key)
    await asyncio.to_thread(forget)
    _audit(user, "quick_command_removed", hid)
    return web.json_response(await asyncio.to_thread(fast.listing, hid))


async def handle_undo(request: Any) -> Any:
    from aiohttp import web
    fast, hid, user, _ = await _mine(request)
    try:
        aid = str((await request.json())["id"])
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request"}, status=400)
    out = await asyncio.to_thread(fast.undo_by_id, hid, aid)
    if out.handled:
        _audit(user, "quick_command_undone", hid)
    return web.json_response({**(await asyncio.to_thread(fast.listing, hid)), "message": out.reply,
                              "done": out.handled}, status=200 if out.handled else 409)


def _targets(cat: Optional[fh.Catalogue]) -> List[Dict[str, Any]]:
    """The rooms, then the lights, a command may switch (lights only, as a quick command does)."""
    if cat is None:
        return []
    out = []
    for t in cat.targets:
        if not t.lights or any(not l.startswith("light.") for l in t.lights):
            continue
        out.append({"id": t.id, "name": t.name, "kind": t.kind,
                    "room": cat.room_of(t.id) if t.kind == "light" else "", "lights": len(t.lights)})
    out.sort(key=lambda t: (t["kind"] != "room", t["name"].lower()))
    return out


async def handle_house(request: Any) -> Any:
    from aiohttp import web
    fast, hid, _, house = await _mine(request)
    cat = await asyncio.to_thread(fast.house_catalogue, hid, _runtime(request.app)) if house else None
    scenes = sorted(({"id": sc.id, "name": sc.name, "room": sc.room} for sc in (cat.scenes if cat is not None else [])),
                    key=lambda x: (x["room"].lower(), x["name"].lower()))
    return web.json_response({"targets": _targets(cat), "scenes": scenes, "reachable": cat is not None})


async def _body(request: Any) -> Dict[str, Any]:
    from aiohttp import web
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text='{"error":"bad_request"}', content_type="application/json")
    return body


def _refused(message: str, status: int = 409, understood: str = "") -> Any:
    from aiohttp import web
    return web.json_response({"error": "refused", "message": message, **({"understood": understood} if understood else {})},
                             status=status)


def _entry_of(body: Mapping[str, Any], cat: Optional[fh.Catalogue]) -> Dict[str, Any]:
    """The command's entry from the page's choices; ValueError with the reason."""
    if cat is None:
        raise ValueError("The house could not be asked just now: try again in a moment.")
    if body.get("scene") not in (None, ""):                # "What it does" › a scene (3 Dec)
        if not isinstance(body["scene"], str):
            raise ValueError("That is not something a quick command can do.")
        return fh.scene_entry(body["scene"], cat)
    on, bri = body.get("on"), body.get("brightness")
    if not isinstance(on, bool) or not isinstance(body.get("entities"), list) or (
            bri is not None and (isinstance(bri, bool) or not isinstance(bri, int))):
        raise ValueError("That is not something a quick command can do.")
    return fh.entry_for(body["entities"], on, bri, cat)


async def handle_check(request: Any) -> Any:
    from aiohttp import web
    fast, hid, _, house = await _mine(request)
    body = await _body(request)
    cid = str(body.get("id") or "") or None

    def check() -> Tuple[str, str, str]:
        cat = fast.house_catalogue(hid, _runtime(request.app)) if house else None
        lib, text = fast.library(hid), str(body.get("text") or "")
        key, why = lib.problem(text, cat, cid)
        return key, why, lib.understood_as(text, cat) if why else ""
    key, why, kind = await asyncio.to_thread(check)
    # "understood": the kind Logos already understands these words as (8 Dec: the page lists what that kind takes).
    return web.json_response({"key": key, "problem": why, **({"understood": kind} if kind else {})})


async def handle_create(request: Any) -> Any:
    from aiohttp import web
    fast, hid, user, house = await _mine(request)
    body = await _body(request)
    phrases = body.get("phrases")
    if not isinstance(phrases, list) or not all(isinstance(p, str) for p in phrases) or len(phrases) > 30:
        return web.json_response({"error": "bad_request"}, status=400)

    def create() -> str:
        cat = fast.house_catalogue(hid, _runtime(request.app)) if house else None
        entry = _entry_of(body, cat)
        with fast.lock:
            return fast.library(hid).create(entry, phrases, cat)
    try:
        cid = await asyncio.to_thread(create)
    except ValueError as e:                              # PhraseProblem too: the words say which and why
        return _refused(str(e))
    _audit(user, "quick_command_made", hid)
    return web.json_response({**(await asyncio.to_thread(fast.listing, hid)), "id": cid})


async def handle_change(request: Any) -> Any:
    from aiohttp import web
    fast, hid, user, house = await _mine(request)
    cid = request.match_info["id"]
    body = await _body(request)

    def change() -> str:
        cat = fast.house_catalogue(hid, _runtime(request.app)) if house else None
        with fast.lock:
            lib = fast.library(hid)
            c = lib.command(cid)
            if c is None:
                raise KeyError(cid)
            if str(c.get("action") or "").startswith("list_"):
                raise ValueError("A list command does what it was taught: delete it to change it.")
            entry = _entry_of(body, cat)
            for k in ("kelvin", "color"):                # a learnt colour stays while it is on
                if c.get(k) and entry["action"] not in ("off", "scene"):
                    entry[k] = c[k]
            entry["does"] = fh.describe(entry, cat)
            return lib.change(cid, entry)
    try:
        cid = await asyncio.to_thread(change)
    except KeyError:
        return _refused("That command is no longer there.", 404)
    except ValueError as e:
        return _refused(str(e))
    _audit(user, "quick_command_changed", hid)
    return web.json_response({**(await asyncio.to_thread(fast.listing, hid)), "id": cid})


async def handle_add_phrase(request: Any) -> Any:
    from aiohttp import web
    fast, hid, user, house = await _mine(request)
    cid = request.match_info["id"]
    body = await _body(request)

    kind: List[str] = []

    def add() -> str:
        cat = fast.house_catalogue(hid, _runtime(request.app)) if house else None
        with fast.lock:
            lib, text = fast.library(hid), str(body.get("text") or "")
            try:
                return lib.add_phrase(cid, text, cat)
            except fh.PhraseProblem:
                kind.append(lib.understood_as(text, cat))
                raise
    try:
        key = await asyncio.to_thread(add)
    except KeyError:
        return _refused("That command is no longer there.", 404)
    except fh.PhraseProblem as e:
        return _refused(str(e), understood=kind[0] if kind else "")
    _audit(user, "quick_command_phrase_added", hid)
    return web.json_response({**(await asyncio.to_thread(fast.listing, hid)), "id": cid, "key": key})


async def handle_delete(request: Any) -> Any:
    from aiohttp import web
    fast, hid, user, _ = await _mine(request)
    cid = request.match_info["id"]

    def delete() -> bool:
        with fast.lock:
            return fast.library(hid).delete(cid)
    if not await asyncio.to_thread(delete):
        return _refused("That command is no longer there.", 404)
    _audit(user, "quick_command_removed", hid)
    return web.json_response(await asyncio.to_thread(fast.listing, hid))


async def handle_forget_heard(request: Any) -> Any:
    from aiohttp import web
    fast, hid, user, _ = await _mine(request)
    body = await _body(request)
    key = body.get("key")
    if key is not None and not isinstance(key, str):
        return web.json_response({"error": "bad_request"}, status=400)

    def forget() -> int:
        with fast.lock:
            return fast.library(hid).forget_heard(key)
    await asyncio.to_thread(forget)
    _audit(user, "quick_commands_heard_cleared", hid)
    return web.json_response(await asyncio.to_thread(fast.listing, hid))


def _audit(user: Mapping[str, str], action: str, hid: str) -> None:
    try:
        import gateway.auth.db as auth_db
        auth_db.write_audit_log(user.get("id") or None, action, target_type="household", target_id=hid)
    except Exception:
        pass


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    if "fast_home" not in app:
        rt_of = lambda: _runtime(app)                    # noqa: E731
        rt = None
        try:
            rt = rt_of()
        except Exception:
            pass
        app["fast_home"] = FastHome(rt.env if rt is not None else os.environ, rt_of)
    app.router.add_post(PATH, handle_agent)
    app.router.add_get(SETTINGS_PATH, handle_list)
    app.router.add_post(SETTINGS_PATH + "/forget", require_csrf(handle_forget))
    app.router.add_post(SETTINGS_PATH + "/undo", require_csrf(handle_undo))
    app.router.add_get(SETTINGS_PATH + "/house", handle_house)
    app.router.add_post(SETTINGS_PATH + "/check", require_csrf(handle_check))
    app.router.add_post(SETTINGS_PATH + "/commands", require_csrf(handle_create))
    app.router.add_put(SETTINGS_PATH + "/commands/{id}", require_csrf(handle_change))
    app.router.add_post(SETTINGS_PATH + "/commands/{id}/phrases", require_csrf(handle_add_phrase))
    app.router.add_post(SETTINGS_PATH + "/commands/{id}/delete", require_csrf(handle_delete))
    app.router.add_post(SETTINGS_PATH + "/heard/forget", require_csrf(handle_forget_heard))
    from gateway import understood_api               # Routines › Ready-made: what Logos understands, and your wordings (7 Dec)
    understood_api.register(app)


# 8 Dec: "Turn off the balcony" answered "Done: balcony light off." while Home Assistant could not reach the light
# (unavailable since a power cut): nothing happened, and nothing said so. Every light it was asked to switch
# unreachable: said plainly instead; some of them: said after the answer.
UNREACHABLE = {"en": "{what} isn't responding: Home Assistant can't reach it. Check it has power.",
               "fr": "{what} ne répond pas : Home Assistant ne le joint pas. Vérifie qu'il est sous tension."}
SOME_UNREACHABLE = {"en": " {n} of them didn't respond.", "fr": " {n} ne répondent pas."}


def unreachable_reply(out: Mapping[str, Any], m: Any, cat: Any, lang: str = "en") -> str:
    """The answer when the lights the house service found were unreachable before the call, or ""."""
    try:
        before = [b for b in (out or {}).get("before") or [] if isinstance(b, Mapping)]
        gone = [b for b in before if str(b.get("state") or "") == "unavailable"]
        if not before or not gone:
            return ""
        fr = lang == "fr"
        if len(gone) == len(before):
            what = fh.what(m.targets, cat) or ("La lumière" if fr else "The light")
            return UNREACHABLE["fr" if fr else "en"].format(what=what[:1].upper() + what[1:])
        return fh.sentence(m, cat, lang) + SOME_UNREACHABLE["fr" if fr else "en"].format(n=len(gone))
    except Exception:
        return ""
