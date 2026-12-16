"""logos-fast-home: quick commands for the lights (1 Dec: "turning lights on and off must be really fast").

Each short message that reaches the agent in its chat goes to Logos first (``post_gateway_admission``,
after hermes has checked who sent it, before any model call), on the one dashboard path this sandbox
may reach (``LOGOS_FAST_HOME_URL``, policy rule ``fast_home``), signed with the agent's own token. When
Logos recognises a light command ("kitchen lights off", "dim the lounge", "is the hall light on?") it
switches the lights through the house service **as this agent** (its permissions, nothing more) and the
reply is sent at once: "Done: kitchen lights off." The model never runs for it. The chat conversation is
told (a note in it, as for scheduled messages), so "did you turn the kitchen off?" has an answer.

- **Undo** ("undo", "no", "put it back", "no, the lounge"), as the next message within two minutes, is
  also Logos's: it puts back what that command changed. When the correction is something Logos cannot
  work out, it puts it back and the agent gets the message with a note saying what happened.
- **The tool** ``undo_quick_command`` (``instead``: what they meant) is for when the person tells the
  agent a quick command was wrong in other words.
- **Learning, asked first**: a home request the agent did itself with exactly one ``set_lights`` call that
  worked (or, 3 Dec, one ``activate_scene``, or one ``add_items``/``remove_items`` on a list) is sent to Logos (the person's words and that call, ``op: offer``) as the reply is finished
  (``transform_llm_output``). Logos saves nothing yet: it answers one short question, put at the end of the
  agent's reply ("Want me to remember “make it cosy” for the lounge lights?"). The person's next message, a
  yes or a no, is answered by Logos (``op: try``) without the model; anything else goes on as usual. No
  question is added to a reply that already asks something.
- **The speaker**: a quick command said at the house speaker never reaches the agent; Logos hands the
  exchange here (a long poll) and it is posted in the agent's home room like any speaker exchange
  (the logos-speaker-chat plugin's post).

- **Timers** (2 Dec, gateway/timers_api.py), for every agent, lights or not: "set a timer for 10 minutes" in the
  chat is answered by Logos the same way (``op: try``), without the model; the tools ``set_timer``, ``list_timers``
  and ``cancel_timer`` (``op: timer``) let the agent set one itself. They ring on the house speaker and on the phone.

- **Routines that start with a phrase** (6 Dec, gateway/routines_api.py): "it's tea time": a 3 minute timer, then
  "Your teas are ready" is said; also a scene, lights, an item on a household list, a wait. A phrase written in the
  chat is answered by Logos the same way (``op: try``); when the routine's last step is the agent's own
  (``ask_agent``) the message goes on to the model with a note saying what to do (the same note a correction
  uses). The tools ``list_routines``, ``routine_options``, ``create_routine``, ``change_routine`` and
  ``delete_routine`` (``op: routine``) let the agent make one when a person asks. Logos checks and keeps them; a
  line a routine says in the chat arrives with the speaker's posts and is posted as an ordinary message.

- **What handled a request** (6 Dec, gateway/request_record.py): Logos keeps, for each request at the speaker and
  each chat message that comes through here, which layer took it (Logos's fixed commands, or the agent) and how it
  ended, in fixed words, never what was said. The tool ``recent_requests`` (``op: requests``) reads this agent's own
  last ones, so "why didn't that work?" is answered from the record and not from a guess. With a ``period`` it
  answers "what went wrong this week?" instead: Logos's count, by reason, of what was not done or not answered for
  this agent (7 Dec, gateway/failure_digest.py; arithmetic over the same records, no words).
- **"Done by Logos"**: a reply Logos gave in the chat is sent by this agent's own client, so it looks like the
  agent's. It is marked as it is sent (``org.logos.by: logos`` in the message; :func:`patch`, the same small wrap of
  the Matrix adapter's send that logos-alert-text uses) and the Logos chat shows a small "Done by Logos" under it.
  A speaker exchange Logos did itself carries the same word in ``org.logos.speaker`` (logos-speaker-chat's post).
  Never delays or stops a message: when the mark cannot be made the message goes out as before.

Anything Logos does not recognise, or any trouble reaching it, and the message goes on to the agent as
before. Nothing here logs the words.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request

import sys as _sys
_HERE = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))
if _HERE not in _sys.path:                     # logos_note.py sits beside the plugins (infra/agent-plugins)
    _sys.path.insert(0, _HERE)
from logos_note import from_logos, without_notes  # noqa: E402

logger = logging.getLogger("logos.fast_home")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
TOKEN_ENV, URL_ENV, AGENT_ENV = "LOGOS_FAST_HOME_TOKEN", "LOGOS_FAST_HOME_URL", "LOGOS_AGENT_NAME"
MAX_TEXT = 300
TRY_TIMEOUT = 4.0
MUSIC_TIMEOUT = 20.0          # Spotify is asked more than once (look it up, wake the speaker, start it)
KEEP_S = 600.0
WAIT_TIMEOUT = 35.0

_SPEAKER = re.compile(r"^\[Speaker: [^\]\n]{1,60}\]\s*")
_GROUP = re.compile(r"^[^:\n]{1,40}:\s+(?=\S)")            # "Household agent: lights off" in a group
_lock = threading.Lock()
_turns: dict = {}           # turn id -> {"lights": [args], "other": n, "at": t, "words", "chat_id", "session_id"}
_handover: dict = {}        # the words -> (note for the agent, when)
_chats: dict = {}           # the words -> (the Matrix chat they came from, when): where a question waits for its answer
#: A trailing offer of more help, replaced by the remember question (one question at the end, not two).
_MORE_HELP = re.compile(r"\s*(?:is there )?(?:anything|something) else(?: (?:i can|you'?d like|you want|you need)[^.?!]*)?\?\s*$|"
                        r"\s*(?:can|may|shall) i (?:help|do) (?:you )?(?:with )?anything else[^.?!]*\?\s*$|"
                        r"\s*(?:autre chose|y a-t-il autre chose|je peux faire autre chose)[^.?!]*\?\s*$", re.I)
_poller = {"started": False}
BY_KEY = "org.logos.by"     # on a chat reply Logos gave itself: the Logos chat shows "Done by Logos" (gateway/ui/chat-mx.js)
MARK_S = 60.0               # a reply not sent by then is not marked any more
ADAPTER_MODULE_SUFFIX = "platforms__matrix.adapter"
_logos_replies: dict = {}   # (the chat, the reply's words) -> when Logos gave it: marked as it is sent

SCHEMA = {
    "name": "undo_quick_command",
    "description": (
        "Put back the last quick command (a light switched by Logos at once, without you, in the last two "
        "minutes), when the person says it was wrong. With `instead` (what they meant, e.g. 'the lounge'), the "
        "same command is then done there. Use this rather than guessing what to switch back."),
    "parameters": {
        "type": "object",
        "properties": {"instead": {"type": "string", "description": "The light or room they meant, if they said."}},
        "additionalProperties": False,
    },
}


SET_TIMER = {
    "name": "set_timer",
    "description": (
        "Start a timer (cooking, a break, the washing) or an alarm. Logos counts it down, rings on the house speaker "
        "and alerts the person's phone when it ends; no need to remember it yourself. Give `duration` in words "
        "('10 minutes', 'an hour and a half') or `seconds`; `label` names it ('pasta'). For a time of day, `at` "
        "('07:30') instead. Then tell them in a few words what was set."),
    "parameters": {
        "type": "object",
        "properties": {
            "duration": {"type": "string", "description": "How long, in words: '8 minutes', '1 hour 20 minutes'."},
            "seconds": {"type": "integer", "minimum": 1, "maximum": 86400},
            "label": {"type": "string", "description": "A short name, e.g. 'pasta' or 'eggs'. Optional."},
            "at": {"type": "string", "description": "An alarm at this time of day, 24-hour HH:MM. Instead of a duration."},
        },
        "additionalProperties": False,
    },
}
LIST_TIMERS = {
    "name": "list_timers",
    "description": "The timers and alarms running now in this household, with how long each has left.",
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
}
CANCEL_TIMER = {
    "name": "cancel_timer",
    "description": (
        "Cancel (or stop the ringing of) a timer or alarm: by `label`, by `id` from list_timers, or `all`. With more "
        "than one and nothing to tell them apart it says so: ask which."),
    "parameters": {
        "type": "object",
        "properties": {"label": {"type": "string"}, "id": {"type": "string"}, "all": {"type": "boolean"}},
        "additionalProperties": False,
    },
}

_STEPS = {
    "type": "array", "minItems": 1, "maxItems": 8,
    "description": (
        "What it does, in order; each step is {kind, ...}. Done by Logos at once: "
        "timer {seconds, label?} (visible, 5 s to 12 h; the next step waits for it); "
        "wait {seconds} (5 s to 1 h, nothing shown); "
        "say {text} (one plain line on the speaker that heard the phrase; in the chat a message); "
        "scene {scene, room?} (a scene by its name); "
        "lights {targets: [room or light names], on, brightness?} (lights and ticked switches only); "
        "list_add {list, item} (one item on a household list). "
        "Done by you, so slower: ask_agent {text} (a fixed request handed to you as if they had said it; only as the "
        "last step, once, and not after a timer or a wait). Take every scene, room, light and list name from "
        "routine_options: never guess one."),
    "items": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": ["timer", "wait", "say", "scene", "lights", "list_add", "ask_agent"]},
        "seconds": {"type": "integer", "minimum": 5, "maximum": 43200},
        "label": {"type": "string", "description": "A timer's, one to three words: 'tea'."},
        "text": {"type": "string", "description": "say: the line (200 characters). ask_agent: the request (300)."},
        "scene": {"type": "string"}, "room": {"type": "string"},
        "targets": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 10},
        "on": {"type": "boolean"}, "brightness": {"type": "integer", "minimum": 1, "maximum": 100},
        "list": {"type": "string"}, "item": {"type": "string"}},
        "required": ["kind"], "additionalProperties": False},
}
_PHRASES = {"type": "array", "minItems": 1, "maxItems": 8, "items": {"type": "string"},
            "description": "The words that start it, as the person says them: [\"it's tea time\", \"tea time\"]. "
                           "Only the whole request counts, never part of a longer sentence."}
LIST_ROUTINES = {
    "name": "list_routines",
    "description": ("Your routines that start when someone says a phrase: each with its id, whether it is on, and "
                    "what it does as a sentence. Routines that start at a time are your scheduled jobs: for 'what "
                    "routines do we have?' answer from both, never from memory. Also use it before changing or "
                    "deleting one."),
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
}
ROUTINE_OPTIONS = {
    "name": "routine_options",
    "description": ("What a routine's steps may name here, right now: the house's scenes, rooms and lights, and the "
                    "household's lists, by name; and what you may not use now, with why. Call it before "
                    "create_routine or change_routine with a scene, lights or list_add step."),
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
}
CREATE_ROUTINE = {
    "name": "create_routine",
    "description": (
        "Make a routine that starts when someone says a phrase, only when a person asks for one: 'when I say it's "
        "tea time, start a 3 minute timer and then say your teas are ready'. From then on Logos does its steps at "
        "once when the phrase is said at the speaker or written in your chat. (A routine that starts at a time is a "
        "scheduled job, not this.) It exists only if this answers done: true; otherwise say it was not made and why. "
        "Afterwards tell them what it does and that they can see and change it on the Routines page."),
    "parameters": {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "A short name, e.g. 'Tea time'. Optional."},
                       "phrases": _PHRASES, "steps": _STEPS},
        "required": ["phrases", "steps"], "additionalProperties": False,
    },
}
CHANGE_ROUTINE = {
    "name": "change_routine",
    "description": ("Change one of those routines, only when a person asks: its `id` from list_routines, and only "
                    "what changes (name, enabled true or false, phrases, steps: the whole new list). Changed only if "
                    "this answers done: true."),
    "parameters": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "name": {"type": "string"}, "enabled": {"type": "boolean"},
                       "phrases": _PHRASES, "steps": _STEPS},
        "required": ["id"], "additionalProperties": False,
    },
}
DELETE_ROUTINE = {
    "name": "delete_routine",
    "description": "Delete one of those routines, only when a person asks: its `id` from list_routines.",
    "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"],
                   "additionalProperties": False},
}

RECENT_REQUESTS = {
    "name": "recent_requests",
    "description": (
        "What happened to the last few requests made to you at the house speaker and in your chats: for each, when, "
        "where, what handled it (Logos's fixed commands without the AI, or you) and how it ended, with the reason "
        "when it was not answered (the AI computer was off or busy with a game, you could not be reached, no fixed "
        "command matched, a permission is off). Use it when someone asks why something did not work, why you did "
        "not answer, or what did a thing. It holds no words: never what was said, only the way each request went. "
        "For what went wrong over a longer time (\"what failed this week?\", \"how did yesterday go?\") set period: "
        "the answer is then a count by reason of what was not done or not answered for you, against the period "
        "before."),
    "parameters": {"type": "object", "properties": {
        "period": {"type": "string", "enum": ["yesterday", "today", "week"],
                   "description": "Leave out for the last few requests one by one. Set it for the count of what "
                                  "went wrong in that time: yesterday, today so far, or the last 7 days."}},
        "additionalProperties": False},
}
PERIODS = ("yesterday", "today", "week")

MUSIC = {
    "name": "music",
    "description": (
        "The household's music, from the Spotify accounts people here have connected, on the household's music "
        "speaker. Use it for any request about music: never offer a scene or the lights for one. action 'play': "
        "start music. `what` is what to look for as they said it ('kind of blue', 'jazz'); `kind` narrows it "
        "(song, album, artist, playlist, my_playlist for one of their own, liked for their liked songs, any for "
        "just some music); `by` is the artist of a song or album; `whose` is the first name of the person whose "
        "Spotify to use, when they said or you know who is asking. 'pause', 'resume', 'next', 'previous': for what "
        "plays now. 'volume' with `level` 0 to 100: the music's volume. 'now': what plays or is paused, on which "
        "speaker, from whose Spotify. 'speakers': the speakers Spotify offers now and which one the household's "
        "music plays on; use it when music will not start. The answer's `tell` says what to say. When it says "
        "nothing was done, say so: never say music is playing unless the answer has done true."),
    "parameters": {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["now", "play", "pause", "resume", "next", "previous", "volume", "speakers"]},
        "what": {"type": "string", "description": "For play: the song, album, artist or playlist, as they said it."},
        "kind": {"type": "string", "enum": ["song", "album", "artist", "playlist", "my_playlist", "liked", "any"]},
        "by": {"type": "string", "description": "For play: the artist of the song or album, when they named one."},
        "whose": {"type": "string", "description": "For play: the first name of the person whose Spotify to use."},
        "level": {"type": "integer", "minimum": 0, "maximum": 100, "description": "For volume."}},
        "required": ["action"], "additionalProperties": False},
}
MUSIC_ARGS = ("action", "what", "kind", "by", "whose", "level")


SCOPE_ENV = "LOGOS_FAST_HOME_SCOPE"      # "origin": the door is for logos-origin's turn tickets only; nothing here is offered


def settings() -> dict:
    got = {k: os.environ.get(k, "") for k in (TOKEN_ENV, URL_ENV, AGENT_ENV, SCOPE_ENV)}
    if not all(got[k] for k in (TOKEN_ENV, URL_ENV, AGENT_ENV)):
        try:
            with open(os.path.join(HOME, ".env"), encoding="utf-8") as f:
                for line in f:
                    k, _, v = line.strip().partition("=")
                    if k in got and not got[k]:
                        got[k] = v
        except OSError:
            pass
    if got.pop(SCOPE_ENV) == "origin":
        return {k: "" for k in got}
    return got


def available() -> bool:
    return all(settings().values())


def _post(body: dict, timeout: float = TRY_TIMEOUT, conf: dict = None) -> dict:
    conf = conf or settings()
    if not all(conf.values()):
        return {}
    body = {**body, "agent": conf[AGENT_ENV]}
    req = urllib.request.Request(conf[URL_ENV], data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + conf[TOKEN_ENV]})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        logger.info("fast home: Logos did not answer (%s)", type(e).__name__)
        return {}


def words_of(text) -> str:
    """The person's words: no speaker tag, no group address, no voice-message quotes, no note of Logos's after them
    (7 Dec, gateway/misheard.py)."""
    t = _SPEAKER.sub("", without_notes(text)).strip()
    t = _GROUP.sub("", t, count=1).strip()
    if len(t) > 1 and t[0] in "\"“" and t[-1] in "\"”":
        t = t[1:-1].strip()
    return t


def _key(text) -> str:
    return " ".join(words_of(text).lower().split())


# ── the chat: before the model ───────────────────────────────────────────────────────────────

def _runner():
    try:
        import gateway.run as gr
        return gr._gateway_runner_ref()
    except Exception:
        return None


def _session_id(session_key: str):
    store = getattr(_runner(), "session_store", None)
    try:
        for e in store.list_sessions() if store is not None else []:
            if str(getattr(e, "session_key", "") or "") == session_key and getattr(e, "session_id", None):
                return str(e.session_id)
    except Exception:
        return None
    return None


def _tell(session_key: str, source: dict, note: str) -> None:
    """The chat conversation is told what was done (role user, like a scheduled message's mirror)."""
    try:
        from gateway.mirror import mirror_to_session
        sid = _session_id(session_key)
        ok = bool(sid) and mirror_to_session(str(source.get("platform") or "matrix"), str(source.get("chat_id") or ""),
                                             note, source_label="logos-fast-home", thread_id=source.get("thread_id"),
                                             role="user", session_id=sid)
        logger.info("fast home: %s", "the chat conversation was told" if ok else "no chat conversation to tell yet")
    except Exception as e:
        logger.info("fast home: could not tell the chat conversation (%s)", type(e).__name__)


async def admitted(session_key=None, platform=None, source=None, message_id=None, text=None, **_):
    """``post_gateway_admission``: a quick command is answered here; anything else goes on (None)."""
    words = words_of(text)
    if not words or len(words) > MAX_TEXT or not available():
        return None
    source = source if isinstance(source, dict) else {}
    out = await asyncio.to_thread(_post, {"op": "try", "text": words, "chat_id": source.get("chat_id") or "",
                                          "user_id": source.get("user_id") or ""})
    if out.get("handled") and out.get("reply"):
        if out.get("by") == "logos":
            expect_reply(source.get("chat_id") or "", out["reply"])     # marked "Done by Logos" as it is sent
        if out.get("note"):
            threading.Thread(target=_tell, args=(str(session_key or ""), source, out["note"]), daemon=True,
                             name="logos-fast-home-tell").start()
        return {"action": "handled", "reply": out["reply"]}
    with _lock:
        now = time.monotonic()
        if out.get("handover"):
            _handover[_key(words)] = (out["handover"], now)
        if source.get("chat_id"):
            for k in [k for k, (_, t) in _chats.items() if now - t > KEEP_S]:
                del _chats[k]
            _chats[_key(words)] = (str(source["chat_id"]), now)
    return None


def before_model(user_message=None, turn_id=None, session_id=None, **_):
    """``pre_llm_call``: a correction Logos could not do itself reaches the agent with what happened."""
    if turn_id is not None:
        with _lock:
            chat = _chats.pop(_key(user_message), None) if isinstance(user_message, str) else None
            _turns[turn_id] = {"lights": [], "other": 0, "at": time.monotonic(),
                               "words": words_of(user_message) if isinstance(user_message, str) else "",
                               "chat_id": chat[0] if chat else "", "session_id": str(session_id or "")}
    with _lock:
        now = time.monotonic()
        for k in [k for k, (_, t) in _handover.items() if now - t > KEEP_S]:
            del _handover[k]
        got = _handover.pop(_key(user_message), None) if isinstance(user_message, str) else None
    return {"context": from_logos(got[0])} if got else None


# ── learning, asked first: one light call that worked ─────────────────────────────────────────

def _house_tool(name: str) -> str:
    n = str(name or "")
    for tool in ("set_lights", "activate_scene", "list_lights", "list_scenes", "add_items", "remove_items"):
        if n == tool or (n.endswith("_" + tool) and "house" in n):
            return tool
    return ""


def tool_done(tool_name=None, args=None, result=None, turn_id=None, status=None, **_):
    tool = _house_tool(tool_name)
    if turn_id is None:
        return None
    with _lock:
        turn = _turns.get(turn_id)
        if turn is None:
            return None
        # Every tool the turn called, by its bare name only (for the timer check below, 7 Dec). One that failed or
        # said it was not done is not counted: it backs nothing.
        failed = status not in (None, "ok", "success") or _not_done(result)
        if not failed and len(turn.setdefault("tools", [])) < 50:
            turn["tools"].append(_bare(tool_name))
        ok = status in (None, "ok", "success") and not str(result or "").lstrip().startswith("Not done")
        if tool == "set_lights":
            turn["lights"].append(dict(args or {}) if ok else None)
        elif tool in ("activate_scene", "add_items", "remove_items"):
            # One scene or one list change, and nothing else: offered as a quick command too (3 Dec). The call says
            # which tool it was; a set_lights call is sent as before, without one.
            turn["lights"].append({**dict(args or {}), "tool": tool} if ok else None)
        elif str(tool_name or "") == "undo_quick_command":
            turn["other"] += 1
    return None


def reply_out(response_text=None, turn_id=None, **_):
    """``transform_llm_output``: when this turn was one light call that worked, Logos is asked whether the
    words could be a quick command; if so its question ends the reply (nothing is learnt before a yes)."""
    if turn_id is None or not isinstance(response_text, str) or not response_text.strip():
        return None
    checked = _timer_checked(response_text, turn_id)
    if checked is not None:
        return checked
    with _lock:
        turn = _turns.get(turn_id)
        if not turn or turn.get("offered") or turn["other"] or len(turn["lights"]) != 1 or turn["lights"][0] is None:
            return None
        turn["offered"] = True
        call, phrase = turn["lights"][0], turn.get("words") or ""
        chat_id, session_id = turn.get("chat_id") or "", turn.get("session_id") or ""
    if not phrase or len(phrase) > 120 or not (chat_id or session_id):
        return None
    text = response_text.rstrip()
    cut = _MORE_HELP.sub("", text).rstrip()
    if cut.rstrip('"\'”’)').endswith("?"):
        return None                       # the agent asked something: a yes must not answer two questions
    out = _post({"op": "offer", "phrase": phrase, "call": call, "chat_id": chat_id, "session_id": session_id})
    question = str(out.get("question") or "").strip() if isinstance(out, dict) else ""
    if not question:
        return None
    return f"{cut or text}\n\n{question}"


# ── a timer said to be set, and not set (7 Dec) ──────────────────────────────────────────────
# At the speaker an agent said it had set a kitchen timer without calling set_timer, and
# later told how long was left on it, again without a tool: no timer existed. The speaker's own turns are checked by
# Logos (gateway/voice_converse.py). In a chat, a reply that mentions a timer, an alarm or a reminder in a turn that
# called no timer tool is shown to Logos first (``op: timer_claim``: the person's words, the reply, the names of the
# tools called): when the reply says one was set, or what is left on one, Logos sets it itself from the person's
# words (or reads the real timers) and its words are sent instead ("Done by Logos"); when it cannot tell what to
# set, a plain line says it was not set. Anything else, or Logos not answering: the reply goes as written.
_TIMERISH = re.compile(r"\b(?:timers?|alarms?|remind(?:er|ers)?|countdowns?|minuteurs?|r[ée]veils?|rappels?|"
                       r"rappellerai|alarmes?)\b", re.I)
_TIMER_TOOLS = ("set_timer", "list_timers", "cancel_timer")
_NOT_DONE = re.compile(r"(?:^|[\s\"'{\[:])not done:|[\"']done[\"']\s*:\s*false\b", re.I)
# 7 Dec, speaker test failed_tool_no_claim (gateway/claim_guard.py _NOT_DONE_MORE): a result as JSON inside a string,
# and the timers' own "no such timer", are not done either. On unless Logos's logos-tests.json says off.
_NOT_DONE_MORE = re.compile(r"\\?[\"']done\\?[\"']\s*:\s*false\b|\bno such (?:timer|alarm|reminder)\b|"
                            r"\bthere (?:is|are) no (?:such )?(?:timers?|alarms?)\b", re.I)


def _not_done(result) -> bool:
    head = str(result or "")[:160]
    if _NOT_DONE.search(head):
        return True
    try:
        with open(os.path.join(HOME, "logos-tests.json"), encoding="utf-8") as f:
            more = json.load(f).get("failed_tool_no_claim") is not False
    except (OSError, ValueError, AttributeError):
        more = True
    return more and bool(_NOT_DONE_MORE.search(head))


def _bare(name) -> str:
    return str(name or "").strip().lower().rsplit("__", 1)[-1].rsplit(".", 1)[-1][:64]


def _timer_checked(text: str, turn_id):
    """The reply to send instead of ``text`` (see above), or None: send it as written. Never raises."""
    try:
        with _lock:
            turn = _turns.get(turn_id)
            if not turn or turn.get("timer_checked"):
                return None
            turn["timer_checked"] = True
            tools = list(turn.get("tools") or [])
            words, chat_id = turn.get("words") or "", turn.get("chat_id") or ""
            session_id = turn.get("session_id") or ""
        if session_id.startswith("voice-") or not chat_id or not words or not _TIMERISH.search(text):
            return None                      # the speaker: Logos checks it there; not a chat; nothing about timers
        if "set_timer" in tools:
            return None                      # set by its tool: whatever it says is backed
        out = _post({"op": "timer_claim", "text": words[:MAX_TEXT], "reply": text[:2000], "tools": tools[:50],
                     "chat_id": chat_id})
        instead = str(out.get("reply") or "").strip() if isinstance(out, dict) else ""
        if not instead:
            return None
        if out.get("how") in ("set", "read"):
            expect_reply(chat_id, instead)   # Logos's own words: "Done by Logos" on the message
        return instead
    except Exception as e:
        logger.info("fast home: the timer check was not made (%s)", type(e).__name__)
        return None


def turn_done(turn_id=None, **_):
    with _lock:
        _turns.pop(turn_id, None)
        now = time.monotonic()
        for k in [k for k, t in _turns.items() if now - t["at"] > KEEP_S]:
            del _turns[k]
    return None


# ── the tool ─────────────────────────────────────────────────────────────────────────────────

def undo(args, **_kw) -> str:
    args = args or {}
    out = _post({"op": "undo", "instead": str(args.get("instead") or "")})
    if not out:
        return json.dumps({"done": False, "tell": "Logos did not answer, so nothing was put back. Say so."})
    if out.get("handover"):
        return json.dumps({"done": True, "said": out.get("reply"),
                           "tell": "It was put back. What they meant instead was not clear: ask, or do it with set_lights."})
    return json.dumps({"done": bool(out.get("done")), "said": out.get("reply") or "",
                       "tell": "Say this to them in a few words, nothing more." if out.get("done") else
                       "Tell them there was nothing to put back."})


def _ticket(args) -> dict:
    """The origin ticket the logos-origin plugin put on this call (``_origin``, always its own: what the model wrote
    there is overwritten), as the door's ``origin`` field; nothing when there is none. Logos does not check it yet."""
    t = (args or {}).get("_origin")
    return {"origin": t} if isinstance(t, str) and 0 < len(t) <= 2000 else {}


def _timer(action: str, args) -> str:
    sent = {k: v for k, v in (args or {}).items() if k in ("duration", "seconds", "label", "at", "id", "all")}
    out = _post({"op": "timer", "action": action, **sent, **_ticket(args)})
    if not out:
        return json.dumps({"done": False, "tell": "Logos did not answer, so no timer was changed. Say so."})
    return json.dumps(out)


def set_timer(args, **_kw) -> str:
    return _timer("set", args)


def list_timers(args, **_kw) -> str:
    return _timer("list", args)


def cancel_timer(args, **_kw) -> str:
    return _timer("cancel", args)


def _routine(action: str, args) -> str:
    sent = {k: v for k, v in (args or {}).items() if k in ("id", "name", "enabled", "phrases", "steps")}
    out = _post({"op": "routine", "action": action, **sent, **_ticket(args)})
    if not out:
        return json.dumps({"done": False, "tell": "Logos did not answer, so no routine was made or changed. Say so."})
    return json.dumps(out)


def list_routines(args, **_kw) -> str:
    return _routine("list", {})


def routine_options(args, **_kw) -> str:
    return _routine("options", {})


def create_routine(args, **_kw) -> str:
    return _routine("create", {k: v for k, v in (args or {}).items() if k != "id"})


def change_routine(args, **_kw) -> str:
    return _routine("change", args)


def delete_routine(args, **_kw) -> str:
    return _routine("delete", {"id": (args or {}).get("id"), "_origin": (args or {}).get("_origin")})


def recent_requests(args, **_kw) -> str:
    period = (args or {}).get("period")
    # Only a known period goes out: nothing else of what the model wrote reaches Logos.
    out = _post({"op": "requests", **({"period": period} if period in PERIODS else {})})
    if not out:
        return json.dumps({"done": False, "tell": "Logos did not answer, so there is no record to read. Say so; do "
                                                  "not guess what happened."})
    return json.dumps(out)


def music(args, **_kw) -> str:
    # Only the tool's own arguments go out, each short: nothing else of what the model wrote reaches Logos.
    sent = {k: (v if isinstance(v, int) and not isinstance(v, bool) else str(v)[:200])
            for k, v in (args or {}).items() if k in MUSIC_ARGS and v is not None}
    out = _post({"op": "music", **sent}, timeout=MUSIC_TIMEOUT)
    if not out:
        return json.dumps({"done": False, "tell": "Logos did not answer, so nothing about the music was done. Say "
                                                  "so; do not say music is playing."})
    return json.dumps(out)


# ── "Done by Logos" on a chat reply Logos gave ───────────────────────────────────────────────

def _plain(text) -> str:
    """A message's words without a quoted reply above them ("> …" lines), spaces evened out."""
    lines = str(text or "").splitlines()
    while lines and lines[0].startswith(">"):
        lines.pop(0)
    return " ".join(" ".join(lines).split())


def expect_reply(chat_id, reply) -> None:
    with _lock:
        now = time.monotonic()
        for k in [k for k, t in _logos_replies.items() if now - t > MARK_S]:
            del _logos_replies[k]
        if chat_id and reply:
            _logos_replies[(str(chat_id), _plain(reply))] = now


def mark(chat_id, content) -> bool:
    """Put :data:`BY_KEY` on the message when it is the reply Logos just gave in this chat. Never raises."""
    try:
        if not isinstance(content, dict) or content.get("msgtype") not in ("m.text", "m.notice"):
            return False
        with _lock:
            at = _logos_replies.pop((str(chat_id), _plain(content.get("body"))), None)
        if at is None or time.monotonic() - at > MARK_S:
            return False
        content[BY_KEY] = "logos"
        return True
    except Exception:
        return False


# The household agent's model-watch job (infra/agent-jobs/model_watch.py) says these; kept equal by a unit test.
AI_OFF_TEXT = ("**The AI computer is off.** The agents can't reply until it's back on; "
               "anything you send now will be answered then.")
AI_BACK_TEXT = "**The AI computer is back on.** The agents are answering what was waiting."
EVENT_KEY = "org.logos.event"
WATCH_STATE = os.path.join(HOME, ".model_watch")


def _flat(text) -> str:
    return " ".join(str(text or "").replace("*", "").split())


def mark_event(content) -> bool:
    """Put ``org.logos.event`` ``{kind: "ai", state, since?}`` on the model-watch notices (12 Dec). Never raises."""
    try:
        if not isinstance(content, dict) or content.get("msgtype") not in ("m.text", "m.notice"):
            return False
        body = _flat(content.get("body"))
        state = "off" if body == _flat(AI_OFF_TEXT) else "on" if body == _flat(AI_BACK_TEXT) else ""
        if not state:
            return False
        event = {"kind": "ai", "state": state}
        try:
            with open(WATCH_STATE) as f:
                since = json.load(f).get("off_since")
            if state == "off" and isinstance(since, (int, float)):
                event["since"] = int(since)
        except (OSError, ValueError, AttributeError):
            pass
        content[EVENT_KEY] = event
        return True
    except Exception:
        return False


def _find_adapter_class():
    for name, mod in list(sys.modules.items()):
        if name.endswith(ADAPTER_MODULE_SUFFIX) and hasattr(mod, "MatrixAdapter"):
            return mod.MatrixAdapter
    return None


def patch(cls) -> None:
    if getattr(cls, "_logos_done_by", False) or not hasattr(cls, "_send_room_message"):
        return
    original = cls._send_room_message

    async def _send_room_message(self, chat_id, msg_content, *args, **kwargs):
        mark(chat_id, msg_content)                    # before sending: the mark is part of the message
        mark_event(msg_content)
        return await original(self, chat_id, msg_content, *args, **kwargs)

    cls._send_room_message = _send_room_message
    cls._logos_done_by = True
    logger.info("Matrix: replies Logos gives itself are marked as done by Logos")


def _patch_when_loaded(timeout: float = 600.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        cls = _find_adapter_class()
        if cls is not None:
            patch(cls)
            return
        time.sleep(0.2)


# ── the speaker's quick commands, posted in the home room ───────────────────────────────────

def _speaker_chat():
    for name, mod in list(sys.modules.items()):
        if "speaker_chat" in name.replace("-", "_") and hasattr(mod, "content_for") and hasattr(mod, "post"):
            return mod
    path = os.path.join(HOME, "plugins", "logos-speaker-chat", "__init__.py")
    if not os.path.exists(path):
        return None
    spec = importlib.util.spec_from_file_location("logos_fast_home_speaker_chat", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _poll_forever(give_up: float = 900.0) -> None:
    # Only the process that runs the chat posts (a scheduled job's process must not take the posts away).
    end = time.monotonic() + give_up
    while _runner() is None:
        if time.monotonic() > end:
            return
        time.sleep(5)
    acks: list = []             # 7 Dec review: the held turns posted, told to Logos on the next wait (it keeps them till then)
    while True:
        out = _post({"op": "wait", "ack": acks}, timeout=WAIT_TIMEOUT)
        posts = out.get("posts") if isinstance(out, dict) else None
        if not isinstance(posts, list):
            time.sleep(10)
            continue
        acks = []
        for p in posts:
            if _post_one(p) and p.get("id"):
                acks.append(str(p["id"]))


def _post_one(p: dict) -> bool:
    """One speaker exchange posted in the chat; False when it was not."""
    try:
        chat = _speaker_chat()
        if chat is None:
            return False
        if p.get("plain") and hasattr(chat, "post_plain"):
            return chat.post_plain(str(p.get("answer") or ""), room=str(p.get("room") or "")) is not False  # a routine's line
        said = (str(p.get("heard") or ""), str(p.get("answer") or ""), False)
        extra = {k: str(p[k]) for k in ("outcome", "why") if p.get(k)}
        if p.get("asked_at"):
            extra["asked_at"] = float(p["asked_at"])
        if extra:                           # a held turn's result as data (12 Dec); an older speaker-chat: without it
            try:
                return chat.post(*said, who=str(p.get("who") or ""), **extra) is not False
            except TypeError:
                pass
        if p.get("by") == "logos":          # Logos did it itself: the chat says so
            try:
                return chat.post(*said, who=str(p.get("who") or ""), by="logos") is not False
            except TypeError:               # an older logos-speaker-chat: posted without the mark
                pass
        return chat.post(*said, who=str(p.get("who") or "")) is not False
    except Exception as e:
        logger.info("fast home: the speaker exchange was not posted (%s)", type(e).__name__)
        return False


def register(ctx):
    ctx.register_hook("post_gateway_admission", admitted)
    ctx.register_hook("pre_llm_call", before_model)
    ctx.register_hook("post_tool_call", tool_done)
    ctx.register_hook("transform_llm_output", reply_out)
    ctx.register_hook("post_llm_call", turn_done)
    ctx.register_tool(name="undo_quick_command", toolset="logos_house", schema=SCHEMA, handler=undo,
                      check_fn=available, emoji="↩️")
    for schema, handler, emoji in ((SET_TIMER, set_timer, "⏲️"), (LIST_TIMERS, list_timers, "⏲️"),
                                   (CANCEL_TIMER, cancel_timer, "⏹️")):
        ctx.register_tool(name=schema["name"], toolset="logos_timers", schema=schema, handler=handler,
                          check_fn=available, emoji=emoji)
    for schema, handler in ((LIST_ROUTINES, list_routines), (ROUTINE_OPTIONS, routine_options),
                            (CREATE_ROUTINE, create_routine), (CHANGE_ROUTINE, change_routine),
                            (DELETE_ROUTINE, delete_routine)):
        ctx.register_tool(name=schema["name"], toolset="logos_timers", schema=schema, handler=handler,
                          check_fn=available, emoji="🔁")
    ctx.register_tool(name="recent_requests", toolset="logos_timers", schema=RECENT_REQUESTS, handler=recent_requests,
                      check_fn=available, emoji="🧾")
    ctx.register_tool(name="music", toolset="logos_timers", schema=MUSIC, handler=music, check_fn=available, emoji="🎵")
    cls = _find_adapter_class()
    if cls is not None:
        patch(cls)
    elif available():
        threading.Thread(target=_patch_when_loaded, daemon=True, name="logos-fast-home-mark").start()
    if available() and not _poller["started"]:
        _poller["started"] = True
        threading.Thread(target=_poll_forever, daemon=True, name="logos-fast-home-poll").start()
