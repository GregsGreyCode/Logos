"""What handled each request, and what happened to it (6 Dec): fixed words and numbers only, never what was said.

A request is handled in one of two ways. **Logos does it itself**, with fixed code and no model: timers, the
time, the volume, quick commands for lights and scenes, list commands, routines that start with a phrase.
Or **the agent does it**, which needs the model on the AI computer. It was not obvious which of the two took a
request, or why one failed (6 Dec: a light scene asked of the speaker was not recognised as a quick command,
went to the agent, the model was off because a game was running, and nobody was told why). So every request
now leaves a record of the way it went, and each place that shows requests can show it
(docs/architecture/who-does-what.md).

One record per request that reaches Logos at the house speaker (gateway/voice_converse.py) and per chat
message the fast path looks at (the agents' logos-fast-home plugin's ``op: try``, gateway/fast_home_api.py),
kept :data:`KEEP_S` (14 days, at most :data:`MAX_ROWS`) in ``request-records.jsonl`` beside the speaker's
timings (gateway/voice_timing.py, whose keeping this shares), owner-only::

    {"id": "r1765000000123-4", "at": 1765000000.1, "where": "speaker", "device": "pe1", "agent": "household",
     "handled_by": "nobody", "outcome": "not_answered", "reason": "model_off_game", "seconds": 0.4,
     "path": [{"stage": "heard", "outcome": "ok", "seconds": 2.1, "listened": 9.2, "stopped": "pause",
               "trimmed": 6.1, "why": "quieter"},
              {"stage": "wake", "outcome": "name"},
              {"stage": "logos", "outcome": "no_match", "tried": ["timer", "basic", "routine", "list", "quick_command"],
               "reason": "sounded_like_one"},
              {"stage": "agent", "outcome": "not_handed", "model": "off", "reason": "model_off_game"},
              {"stage": "answer", "outcome": "said"}]}

- ``where``: ``speaker`` or ``chat``. ``device``: the speaker, cut short as the log has it. ``agent``: the
  agent's own name in ``agents/`` (never a person's).
- ``handled_by``: ``logos`` (the fixed layer did it), ``agent`` (it was handed to the agent), ``nobody``.
- ``path``: the stages, in order, each only when it happened (the same shape as a routine's run,
  gateway/routines.py: ``outcome`` and, when not done, a fixed ``reason``):
  ``heard`` (speech to text; when Logos's own speech to text heard it: ``seconds`` of speech in what was kept,
  ``listened``: seconds of audio Home Assistant sent, ``stopped``: ``pause``, or ``limit`` when the audio ran to
  Home Assistant's limit of about 15 s (worked out from the length: Home Assistant decides when to stop and does
  not say why), or when Logos ended the listening itself (gateway/stt.py ``Turn``, 7 Dec): ``complete`` (the
  words so far were a whole request Logos does itself), ``tv_quiet`` (16 Dec, speaker test ``tv_end``: the TV kept it
  listening and what followed the request stayed 15 dB under it for 2 s) or ``limit`` (its own, shorter limit), ``trimmed``: seconds dropped from the end before the words were made, 0 when none, and ``why``:
  ``quieter`` or ``other_voice`` than the request; gateway/stt.py ``find_trim``; ``filled``, 8 Dec: seconds of the
  command's start put in front from the wake word service's audio, 0 when nothing was missing, absent when there was
  none to use; gateway/stt.py ``Fills``),
  ``wake`` (by ``name``, a held ``button``, a ``follow_up`` without the name, the ``stop_word`` of a ringing timer;
  ``other`` where Home Assistant's own wake word wakes the speaker and Logos cannot tell which),
  ``logos`` (the handlers ``tried``, and the ``handler`` that took it, or ``no_match``),
  ``agent`` (handed over or not; ``model`` on, off or unknown; ``filler``: "One moment." was said; ``tools``: a
  count), ``answer`` (``said``, ``chat``, ``nothing``).
- ``outcome`` and ``reason``: how it ended for the person, from :data:`OUTCOMES` and :data:`REASONS`.

**Never in a record**: the words heard, the answer, a person's name, a list item, a scene's or a light's name.
:func:`clean` lets through only the keys and words listed in this file, numbers, and an agent's and a speaker's
identifier; a scene the quick commands did not recognise is ``no_match``, not its name. So whoever manages
Logos can see every agent's records, as they see every agent's runs (gateway/run_timeline.py), and learn only
which layer answered and how it ended.

Shown: in Activity (:func:`with_runs`, merged with the speaker runs it already had), to the agent itself
(:func:`for_agent`, its ``recent_requests`` tool: "why didn't that work?"), and as a small "Done by Logos" on
what Logos posted or answered in the chat (the plugins' ``org.logos.speaker`` ``by`` and ``org.logos.by``).
Counted by reason over a day or a week, against the period before: gateway/failure_digest.py (7 Dec).
"""
from __future__ import annotations

import itertools
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from gateway import voice_timing

logger = logging.getLogger(__name__)

FILE = "request-records.jsonl"
KEEP_S = 14 * 86400
MAX_ROWS = 4000
KEY = "request_records"

WHERE = ("speaker", "chat")
HANDLED_BY = ("logos", "agent", "nobody")
STAGES = ("heard", "wake", "logos", "agent", "answer")
#: The fixed handlers, in the words a record keeps. ``basic``: the time, the date, the volume, a stop.
HANDLERS = ("timer", "basic", "routine", "list", "quick_command", "scene")
STAGE_OUTCOMES = {
    "heard": ("ok", "no_words"),            # no_words: 7 Dec, speech or nothing, and no words made of it
    "wake": ("name", "button", "follow_up", "stop_word", "other", "none"),
    "logos": ("done", "asked", "no_match", "handed"),
    "agent": ("answered", "handed", "waiting", "not_handed", "not_reached", "not_for_me", "slow", "held", "not_said",
              "failed"),
    "answer": ("said", "chat", "nothing"),
}
OUTCOMES = ("done", "asked", "answered", "in_chat", "handed", "waiting", "not_answered", "not_for_me", "refused",
            "unclear")
REASONS = ("model_off_game", "model_off", "model_testing", "agent_down", "agent_failed", "took_too_long", "private", "not_backed",
           "no_match", "sounded_like_one", "permission_off", "voice_not_allowed", "no_wake_word", "claimed_no_tool",
           "denied_no_tool", "not_the_name", "unclear", "filler", "nothing_said", "denied_no_family_tool",
           "sounds_like", "meaning", "learned_retry", "not_done", "too_long", "agent_said_not_for_me")
#: 7 Dec, speaker tests names_by_sound, meaning_match and learn_from_retries: how Logos understood a quick command it
#: did, kept as the ``logos`` stage's ``reason`` (never the record's: nothing went wrong), so it can be reviewed.
UNDERSTOOD = ("sounds_like", "meaning", "learned_retry")
#: The agent said a timer was set, or what is left on one, and no timer tool ran in its turn (7 Dec): Logos set it or
#: read the real timers itself (``handled_by: logos``, ``done``), or said plainly it was not set (``not_answered``).
CLAIMED = "claimed_no_tool"
#: The agent said the house has no such light, device or room without calling a tool, and was asked once more (7 Dec,
#: gateway/claim_guard.py DENIED): kept on the agent's stage and the record whatever the second try ended as.
DENIED = "denied_no_tool"
DENIED_TOOLS = "denied_no_family_tool"       # 7 Dec: the same after other tools, none the house's (claim_guard)
#: 7 Dec, speaker test firm_second_try (gateway/misheard.py): a spoken command the agent did nothing for, even when asked
#: once more (or after claim_guard's retry): the speaker said "Sorry, I couldn't do that." instead (``not_answered``).
NOT_DONE = "not_done"
#: … and how that one firm second try went, on the agent's stage (``second_try``, with ``second_s`` its seconds):
#: ``done`` (a house or timer tool did it), ``asked`` (it asked one short question back), ``answered`` (it said
#: something else that was not a failure), ``failed`` (nothing again: the honest line), ``slow`` (its answer went to the
#: chat).
SECOND_TRY = ("done", "asked", "answered", "failed", "slow")
#: The wake word woke the speaker at once on a "maybe" and its second check then found no name in the words (7 Dec,
#: gateway/wake.py): nothing answered, the agent never got the words (``not_for_me``).
NOT_THE_NAME = "not_the_name"
#: 7 Dec, speaker tests (gateway/speaker_tests.py): woken for certain, speech heard and no words made of it (the
#: speaker said it did not catch that: ``unclear``); one filler word on its own ("Um.", not answered: ``not_for_me``);
#: woken for certain and nothing said at all (``not_for_me``). Before, none of these left a record.
UNCLEAR, FILLER, NOTHING_SAID = "unclear", "filler", "nothing_said"
#: Speech that was not for the agent (gateway/speaker_gate.py), nothing answered and nothing kept: too long to be a
#: request for the speaker (Logos's length gate, the agent never got it: ``handled_by: nobody``), or the agent itself
#: answered with the "not for me" token (``handled_by: agent``).
TOO_LONG, AGENT_SAID_NOT_FOR_ME = "too_long", "agent_said_not_for_me"
MODEL = ("on", "off", "unknown")
#: The heard stage's own words (gateway/stt.py ``listening``): why listening stopped, and why its end was dropped.
STOPPED = ("pause", "limit", "complete", "tv_quiet")
TRIM_WHY = ("quieter", "other_voice", "opening_voice")      # opening_voice: 16 Dec, the TV on (gateway/stt.py)
_AGENT = re.compile(r"[a-z0-9_-]{1,64}")
_DEVICE = re.compile(r"[^A-Za-z0-9_.:-]")
_NUM = (int, float)
_ids = itertools.count(1)


def _seconds(v: Any) -> Optional[float]:
    if isinstance(v, _NUM) and not isinstance(v, bool) and 0 <= v < 86400:
        return round(float(v), 2)
    return None


def _stage(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping) or raw.get("stage") not in STAGES:
        return None
    name = raw["stage"]
    out: Dict[str, Any] = {"stage": name,
                           "outcome": raw.get("outcome") if raw.get("outcome") in STAGE_OUTCOMES[name] else "ok"
                           if name == "heard" else STAGE_OUTCOMES[name][-1]}
    if raw.get("reason") in REASONS:
        out["reason"] = raw["reason"]
    sec = _seconds(raw.get("seconds"))
    if sec is not None:
        out["seconds"] = sec
    if name == "heard":
        for key in ("listened", "trimmed", "filled"):      # filled: 8 Dec, put in front from the wake
            sec = _seconds(raw.get(key))
            if sec is not None:
                out[key] = sec
        if raw.get("stopped") in STOPPED:
            out["stopped"] = raw["stopped"]
        if raw.get("why") in TRIM_WHY and out.get("trimmed"):
            out["why"] = raw["why"]
        for key in ("tv", "firm"):               # 16 Dec: the speaker's TV was on; the firm trim dropped the end
            if raw.get(key) is True:
                out[key] = True
    if name == "logos":
        if raw.get("handler") in HANDLERS:
            out["handler"] = raw["handler"]
        tried = [t for t in (raw.get("tried") or []) if t in HANDLERS] if isinstance(raw.get("tried"), (list, tuple)) else []
        if tried:
            out["tried"] = list(dict.fromkeys(tried))
        # 16 Dec, speaker test tv_front_command: a command at the front of the sentence was done and the rest taken for
        # the TV (``front: true``, ``dropped``: how many words), or it was looked at and refused (``front: false``).
        if isinstance(raw.get("front"), bool):
            out["front"] = raw["front"]
            dropped = raw.get("dropped")
            if raw["front"] and isinstance(dropped, int) and not isinstance(dropped, bool) and 0 < dropped < 1000:
                out["dropped"] = dropped
    if name == "agent":
        if raw.get("model") in MODEL:
            out["model"] = raw["model"]
        if raw.get("filler"):
            out["filler"] = True
        if raw.get("tv") is True:                # 16 Dec, speaker test tv_tell_agent: the agent was told the TV is on
            out["tv"] = True
        tools = raw.get("tools")
        if isinstance(tools, int) and not isinstance(tools, bool) and 0 < tools < 1000:
            out["tools"] = tools
        if raw.get("second_try") in SECOND_TRY:
            out["second_try"] = raw["second_try"]
            sec = _seconds(raw.get("second_s"))
            if sec is not None:
                out["second_s"] = sec
    return out


def clean(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Only the known keys and the known words, numbers rounded: nothing that was said can get in."""
    at = row.get("at")
    at = round(float(at), 1) if isinstance(at, _NUM) and not isinstance(at, bool) else round(time.time(), 1)
    rid = str(row.get("id") or "")
    agent = str(row.get("agent") or "")
    out: Dict[str, Any] = {
        "id": rid if re.fullmatch(r"r[0-9]{1,16}-[0-9]{1,9}", rid) else f"r{int(at * 1000)}-{next(_ids)}",
        "at": at,
        "where": row.get("where") if row.get("where") in WHERE else "speaker",
        "agent": agent if _AGENT.fullmatch(agent) else "",
        "handled_by": row.get("handled_by") if row.get("handled_by") in HANDLED_BY else "nobody",
        "outcome": row.get("outcome") if row.get("outcome") in OUTCOMES else "not_answered",
        "path": [s for s in (_stage(p) for p in (row.get("path") or [])[:12]) if s] if isinstance(row.get("path"), (list, tuple)) else [],
    }
    device = str(row.get("device") or "")
    device = "" if _DEVICE.search(device) or len(device) > 80 else device[:12]     # an identifier, or nothing
    if device and out["where"] == "speaker":
        out["device"] = device
    if row.get("reason") in REASONS:
        out["reason"] = row["reason"]
    sec = _seconds(row.get("seconds"))
    if sec is not None:
        out["seconds"] = sec
    # The speaker tests on when it was made (7 Dec, gateway/speaker_tests.py): their ids only, from the registry.
    if isinstance(row.get("tests"), (list, tuple)):
        from gateway import speaker_tests
        out["tests"] = sorted({t for t in row["tests"] if isinstance(t, str) and t in speaker_tests.IDS})
    return out


class Records(voice_timing.Timings):
    """The last fortnight's requests: in memory, and appended to a file so a restart keeps them."""

    keep_s = KEEP_S
    max_rows = MAX_ROWS
    clean = staticmethod(clean)
    what = "request records"

    def of(self, agent: str, days: float = 14) -> List[Dict[str, Any]]:
        """One agent's records, oldest first."""
        return [r for r in self.recent(days) if r["agent"] == agent]


def register(app: Any, path: Optional[Path] = None) -> None:
    app[KEY] = Records(path if path is not None else voice_timing.home() / FILE)
    from gateway import model_ready
    model_ready._state(app)                      # made now: a started app's keys are not added to


def keep(app: Any, row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Add one record; never raises (a record not kept is never the request's problem)."""
    try:
        store: Optional[Records] = app.get(KEY)
        return store.add(row) if store is not None else None
    except Exception as e:
        logger.info("request records: not kept (%s)", type(e).__name__)
        return None


# ── making one ────────────────────────────────────────────────────────────────────────────────

def handler_of(intent: str, default: str = "quick_command") -> str:
    """The fixed handler behind an answer's ``intent`` (the handlers' own short words, never a name)."""
    i = str(intent or "")
    if i.startswith("basic_"):
        return "basic"
    if i.startswith("timer") or i.startswith("alarm"):
        return "timer"
    if i == "routine":
        return "routine"
    if i.startswith("list"):
        return "list"
    if i.startswith("scene"):
        return "scene"
    return default if default in HANDLERS else "quick_command"


#: How a turn the agent took ended (voice_converse's outcome) -> (the agent stage, the record's outcome, why).
AGENT_ENDS = {
    "ok": ("answered", "answered", ""),
    "slow": ("slow", "in_chat", "took_too_long"),
    "private_held": ("held", "in_chat", "private"),            # gateway/speaker_privacy.py OUTCOME
    "unbacked": ("not_said", "not_answered", "not_backed"),     # gateway/claim_guard.py OUTCOME
    "timer_unbacked": ("not_said", "not_answered", CLAIMED),     # gateway/voice_converse.py TIMER_UNBACKED
    NOT_DONE: ("not_said", "not_answered", NOT_DONE),            # gateway/misheard.py OUTCOME (7 Dec)
    "failed": ("failed", "not_answered", "agent_failed"),
    "down": ("not_reached", "not_answered", "agent_down"),
    "not_for_me": ("not_for_me", "not_for_me", AGENT_SAID_NOT_FOR_ME),
}


def speaker_record(*, agent: str, device: str, at: float, seconds: float, wake: str = "name",
                   speech_s: Optional[float] = None, listening: Optional[Mapping[str, Any]] = None,
                   tried: Any = (), handler: str = "", asked: bool = False,
                   sounded: bool = False, end: str = "", reason: str = "", model: str = "", filler: bool = False,
                   tools: int = 0, said: bool = True, logos_first: bool = False, handed: bool = False,
                   tests: Optional[List[str]] = None, how: str = "", second_try: str = "",
                   second_s: Optional[float] = None, front: Optional[int] = None,
                   tv_told: bool = False) -> Dict[str, Any]:
    """One spoken request's record from what the turn knows as it ends.

    ``end``: ``logos`` (the fixed ``handler`` took it; ``asked``: it asked something back), ``refused`` (with the
    ``reason``), ``no_wake_word``, ``off`` or ``down`` (not ``handed``: the agent never got it), or how the agent's
    turn ended (``handed``; :data:`AGENT_ENDS`). ``tried``: the fixed handlers looked at, in order. ``sounded``: it sounded like a quick
    command and none matched. ``logos_first``: a routine's own steps were done before its last one went to the
    agent. ``listening``: Logos's speech to text row for these words (gateway/stt.py ``listening``: how long was
    listened to, why it stopped, what was dropped from the end); only its fixed keys are taken. ``tests``: the speaker
    tests on (gateway/speaker_tests.py); by default those on now. ``how`` (7 Dec): how Logos understood what it did
    (:data:`UNDERSTOOD`), on its ``logos`` stage. ``second_try`` and ``second_s`` (7 Dec): how the firm second try
    went (:data:`SECOND_TRY`) and how long it took, on its ``agent`` stage. ``front`` (16 Dec): a command at the front
    of the sentence was done and this many words were taken for the TV and dropped (>0), or it was looked at and refused
    (0); None: not looked at. On the ``logos`` stage. ``tv_told``: the agent was told the TV is on, on its stage."""
    row = _speaker_row(agent=agent, device=device, at=at, seconds=seconds, wake=wake, speech_s=speech_s,
                       listening=listening, tried=tried, handler=handler, asked=asked, sounded=sounded, end=end,
                       reason=reason, model=model, filler=filler, tools=tools, said=said, logos_first=logos_first,
                       handed=handed)
    if front is not None:
        for s in row["path"]:
            if s.get("stage") == "logos":
                s["front"] = front > 0
                if front > 0:
                    s["dropped"] = front
    if tv_told:
        for s in row["path"]:
            if s.get("stage") == "agent":
                s["tv"] = True
    if how in UNDERSTOOD:
        for s in row["path"]:
            if s.get("stage") == "logos" and s.get("outcome") == "done":
                s["reason"] = how
    if second_try in SECOND_TRY:
        for s in row["path"]:
            if s.get("stage") == "agent":
                s["second_try"] = second_try
                if second_s is not None:
                    s["second_s"] = second_s
    try:
        from gateway import speaker_tests
        row["tests"] = list(tests) if tests is not None else speaker_tests.active()
    except Exception:
        pass
    return row


def _speaker_row(*, agent: str, device: str, at: float, seconds: float, wake: str, speech_s: Optional[float],
                 listening: Optional[Mapping[str, Any]], tried: Any, handler: str, asked: bool, sounded: bool, end: str,
                 reason: str, model: str, filler: bool, tools: int, said: bool, logos_first: bool,
                 handed: bool) -> Dict[str, Any]:
    listened = {k: listening[k] for k in ("listened", "stopped", "trimmed", "why", "filled", "tv", "firm")
                if listening.get(k) is not None} if isinstance(listening, Mapping) else {}
    path: List[Dict[str, Any]] = [{"stage": "heard", "outcome": "ok", **({"seconds": speech_s} if speech_s else {}),
                                   **listened},
                                  {"stage": "wake", "outcome": "none" if end == "no_wake_word" else wake}]
    tried = [t for t in tried if t in HANDLERS]
    if end == "logos":
        path.append({"stage": "logos", "outcome": "asked" if asked else "done", "handler": handler, "tried": tried})
        path.append({"stage": "answer", "outcome": "said" if said else "nothing"})
        return {"where": "speaker", "agent": agent, "device": device, "at": at, "seconds": seconds, "path": path,
                "handled_by": "logos", "outcome": "asked" if asked else "done"}
    if tried:
        path.append({"stage": "logos", "outcome": "handed", "handler": "routine", "tried": tried} if logos_first else
                    {"stage": "logos", "outcome": "no_match", "tried": tried,
                     **({"reason": "sounded_like_one"} if sounded else {})})
    row: Dict[str, Any] = {"where": "speaker", "agent": agent, "device": device, "at": at, "seconds": seconds, "path": path}
    if end == "no_wake_word":
        row.update(handled_by="nobody", outcome="not_for_me", reason="no_wake_word")
    elif end == NOT_THE_NAME:
        path[1]["reason"] = NOT_THE_NAME
        row.update(handled_by="nobody", outcome="not_for_me", reason=NOT_THE_NAME)
    elif end == "refused":
        row.update(handled_by="nobody", outcome="refused", reason=reason or "voice_not_allowed")
    elif end == UNCLEAR:
        path[0]["outcome"] = "no_words"
        path.append({"stage": "answer", "outcome": "said" if said else "nothing"})
        row.update(handled_by="nobody", outcome=UNCLEAR, reason=UNCLEAR)
    elif end in (FILLER, NOTHING_SAID, TOO_LONG):
        if end == NOTHING_SAID:
            path[0]["outcome"] = "no_words"
        row.update(handled_by="nobody", outcome="not_for_me", reason=end)
    elif end == "timer_by_logos":
        # The agent claimed it and did not (7 Dec): its answer was not said; Logos did what it claimed.
        path.append({"stage": "agent", "outcome": "not_said", "model": model or "unknown", "filler": filler,
                     "tools": tools, "reason": CLAIMED})
        path.append({"stage": "logos", "outcome": "done", "handler": "timer", "tried": tried})
        row.update(handled_by="logos", outcome="done", reason=CLAIMED)
    elif end in ("off", "down") and not handed:
        why = reason or ("agent_down" if end == "down" else "model_off")
        path.append({"stage": "agent", "outcome": "not_reached" if end == "down" else "not_handed", "reason": why,
                     **({"model": "off"} if end == "off" else {})})
        row.update(handled_by="nobody", outcome="not_answered", reason=why)
    else:
        stage, outcome, why = AGENT_ENDS.get(end, AGENT_ENDS["failed"])
        why = why or (reason if reason in (DENIED, DENIED_TOOLS) else "")    # asked once more: kept beside how it ended
        path.append({"stage": "agent", "outcome": stage, "model": model or "unknown", "filler": filler, "tools": tools,
                     **({"reason": why} if why else {})})
        row.update(handled_by="agent", outcome=outcome, **({"reason": why} if why else {}))
    path.append({"stage": "answer", "outcome": "chat" if row["outcome"] == "in_chat" else "said" if said else "nothing"})
    return row


def chat_record(*, agent: str, at: float, seconds: float, tried: Any = (), handler: str = "", asked: bool = False,
                handed_by_routine: bool = False, model: Optional[Mapping[str, Any]] = None, how: str = "") -> Dict[str, Any]:
    """One chat message's record, as the fast path saw it: done by Logos, or handed to the agent (``waiting`` when
    the model is known to be off: the agent answers when it is back, docs/model-downtime.md)."""
    tried = [t for t in tried if t in HANDLERS]
    row: Dict[str, Any] = {"where": "chat", "agent": agent, "at": at, "seconds": seconds}
    if handler and not handed_by_routine:
        row.update(handled_by="logos", outcome="asked" if asked else "done",
                   path=[{"stage": "logos", "outcome": "asked" if asked else "done", "handler": handler, "tried": tried,
                          **({"reason": how} if how in UNDERSTOOD and not asked else {})},
                         {"stage": "answer", "outcome": "chat"}])
        return row
    off = bool(model) and model.get("on") is False
    reason = str((model or {}).get("reason") or "model_off") if off else ""
    row.update(handled_by="agent", outcome="waiting" if off else "handed", **({"reason": reason} if off else {}),
               path=[{"stage": "logos", "outcome": "handed", "handler": "routine", "tried": tried} if handed_by_routine else
                     {"stage": "logos", "outcome": "no_match", "tried": tried},
                     {"stage": "agent", "outcome": "waiting" if off else "handed",
                      "model": "off" if off else "on" if model and model.get("on") else "unknown",
                      **({"reason": reason} if off else {})}])
    return row


def chat_claim_record(*, agent: str, at: float, done: bool, tools: int = 0) -> Dict[str, Any]:
    """A chat reply that said a timer was set (or what is left on one) with no timer tool in its turn (7 Dec): not
    sent as written; Logos did it itself (``done``) or said it was not set."""
    path: List[Dict[str, Any]] = [{"stage": "agent", "outcome": "not_said", "tools": tools, "reason": CLAIMED}]
    if done:
        path.append({"stage": "logos", "outcome": "done", "handler": "timer", "tried": ["timer"]})
    path.append({"stage": "answer", "outcome": "chat"})
    return {"where": "chat", "agent": agent, "at": at, "seconds": 0, "path": path, "reason": CLAIMED,
            "handled_by": "logos" if done else "agent", "outcome": "done" if done else "not_answered"}


# ── in words ────────────────────────────────────────────────────────────────────────────────

HANDLER_WORDS = {"timer": "timer", "basic": "time, date or volume", "routine": "routine", "list": "list",
                 "quick_command": "quick command", "scene": "scene"}
REASON_WORDS = {
    "model_off_game": "the AI computer was busy with a game",
    "model_off": "the AI computer was off",
    "model_testing": "the model was being tested",
    "agent_down": "{name} could not be reached",
    "agent_failed": "something went wrong while {name} worked on it",
    "took_too_long": "it took too long to say aloud",
    "private": "it was private, so not said aloud",
    "not_backed": "{name} said something was done that it had not done, so it was not said",
    "no_match": "no fixed command matched",
    "sounded_like_one": "it sounded like a quick command, and none matched",
    "permission_off": "answering at the speaker is turned off for {name} in Permissions",
    "voice_not_allowed": "{name} answers only its own people at the speaker",
    "no_wake_word": "it was heard without the wake word",
    "claimed_no_tool": "{name} said a timer was set or read without using its timer tools",
    "denied_no_tool": "{name} said something in the house did not exist without checking, so it was asked again",
    "not_the_name": "the wake word's second check found no name in what was said (a false wake)",
    "denied_no_family_tool": "{name} said something in the house did not exist without checking the house, so it was "
                             "asked again",
    "unclear": "speech was heard, but no words were made of it",
    "filler": "it was only a filler word, like “um”",
    "nothing_said": "nothing was said after the wake word",
    "too_long": "it was too long to be a request for the speaker, so it was not answered or kept",
    "agent_said_not_for_me": "{name} judged it was not said to it, so nothing was answered or kept",
    "sounds_like": "a name understood by how it sounds",
    "meaning": "understood by what the whole request means",
    "learned_retry": "a wording learnt when a request was said again",
    "not_done": "{name} did nothing for a command, so the speaker said it could not do it",
}
#: How the firm second try went (:data:`SECOND_TRY`), on the agent's line.
SECOND_WORDS = {"done": "asked once more, it did it", "asked": "asked once more, it asked a question back",
                "answered": "asked once more, it answered", "failed": "asked once more, it still did nothing",
                "slow": "asked once more, its answer came too late and went to the chat"}
WHERE_WORDS = {"speaker": "House speaker", "chat": "Chat message"}
WAKE_WORDS = {"name": "Woken by its name", "button": "Woken by the button", "follow_up": "A follow-up, without its name",
              "stop_word": "Woken by “stop” while a timer rang", "none": "No wake word",
              "other": "Woken by Home Assistant's own wake word, or a follow-up"}
MODEL_WORDS = {"on": "the AI computer was on", "off": "the AI computer was off", "unknown": ""}
STOPPED_WORDS = {"pause": "stopped at a pause", "limit": "stopped at the limit",
                 "complete": "stopped by Logos: the request was whole",
                 "tv_quiet": "stopped by Logos: only the TV was left after the request"}
TRIM_WORDS = {"quieter": "quieter than the request", "other_voice": "a different voice from the request",
              "opening_voice": "a different voice from the one that said the name"}


def _why(reason: str, name: str) -> str:
    return REASON_WORDS.get(reason, "").format(name=name)


def _listened(s: Mapping[str, Any]) -> str:
    """The heard stage's second sentence: ". Listened 9.2 s, stopped at the limit; dropped the last 6.1 s (quieter
    than the request)"; empty when Logos's own speech to text did not hear it."""
    if not s.get("listened"):
        return ""
    stopped = STOPPED_WORDS.get(s.get("stopped"), "")
    why = TRIM_WORDS.get(s.get("why"), "")
    return (f". Listened {s['listened']:g} s" + (f", {stopped}" if stopped else "")
            + (f"; dropped the last {s['trimmed']:g} s" + (f" ({why})" if why else "") if s.get("trimmed") else "")
            + (f"; +{s['filled']:g} s from the wake" if s.get("filled") else "")
            + ("; the TV was on" + (", dropped more firmly" if s.get("firm") else "") if s.get("tv") else ""))


def _handler(rec: Mapping[str, Any]) -> str:
    for s in rec.get("path") or []:
        if s.get("stage") == "logos" and s.get("handler"):
            return HANDLER_WORDS.get(s["handler"], "")
    return ""


def detail(rec: Mapping[str, Any], name: str) -> str:
    """How it went, in one short line: "Done by Logos (quick command)", "Answered by Home", "Not answered: the AI
    computer was busy with a game". ``name``: the agent's display name."""
    outcome, why = rec.get("outcome"), _why(str(rec.get("reason") or ""), name)
    kind = _handler(rec)
    if rec.get("handled_by") == "logos":
        if not why:                                  # 7 Dec: how it was understood, when not by its plain words
            why = next((_why(str(s.get("reason")), name) for s in rec.get("path") or []
                        if s.get("stage") == "logos" and s.get("reason") in UNDERSTOOD), "")
        return f"Logos asked which one ({kind})" if outcome == "asked" else f"Done by Logos ({kind})" + (f": {why}" if why else "")
    if outcome == "answered":
        return f"Answered by {name}"
    if outcome == "in_chat":
        return f"Answered by {name} in the chat: {why}"
    if outcome == "handed":
        return f"Handed to {name}"
    if outcome == "waiting":
        return f"Waiting for {name}: {why}"
    if outcome == "not_for_me":
        return f"Not answered: {why or f'it was not meant for {name}'}"
    return f"Not answered: {why}" if why else "Not answered"


def steps(rec: Mapping[str, Any], name: str) -> List[str]:
    """The stages in order, a plain line each."""
    out: List[str] = []
    for s in rec.get("path") or []:
        stage, outcome, why = s.get("stage"), s.get("outcome"), _why(str(s.get("reason") or ""), name)
        if stage == "heard":
            out.append((f"Heard: {s['seconds']:g} s of speech" if s.get("seconds") else "Heard by the speaker")
                       + _listened(s))
        elif stage == "wake":
            out.append(WAKE_WORDS.get(outcome, "") + (f": {why}" if why and WAKE_WORDS.get(outcome) else ""))
        elif stage == "logos":
            tried = ", ".join(HANDLER_WORDS[t] for t in s.get("tried") or [] if t in HANDLER_WORDS)
            kind = HANDLER_WORDS.get(s.get("handler"), "")
            front = (f"; the start of the sentence was a command, the other {s['dropped']} words were taken for the TV"
                     if s.get("front") and s.get("dropped") else "")
            if outcome == "no_match":
                out.append(f"Logos tried: {tried or 'its fixed commands'}. None matched"
                           + (": it sounded like a quick command" if s.get("reason") == "sounded_like_one" else "")
                           + ("; a command at the start of the sentence was looked for, and not taken" if s.get("front") is False else ""))
            elif outcome == "handed":
                out.append(f"Logos started the {kind}; its last step is {name}'s")
            else:
                out.append(f"Logos {'asked which one' if outcome == 'asked' else 'did it'}: {kind}"
                           + (f" ({why})" if s.get("reason") in UNDERSTOOD and why else "") + front)
        elif stage == "agent":
            if outcome == "not_handed":
                out.append(f"Not handed to {name}: {why}")
            elif outcome == "not_reached":
                out.append(f"Not handed over: {why}")
            elif outcome == "waiting":
                out.append(f"Waiting for {name}: {why}; it answers when the AI computer is back")
            else:
                bits = [MODEL_WORDS.get(s.get("model"), ""), "“One moment.” said first" if s.get("filler") else "",
                        f"{s['tools']} tool{'' if s['tools'] == 1 else 's'} used" if s.get("tools") else "",
                        "told the TV is on" if s.get("tv") else "",
                        SECOND_WORDS.get(s.get("second_try"), "") + (f" (+{s['second_s']:g} s)" if s.get("second_s")
                                                                     and s.get("second_try") in SECOND_WORDS else "")]
                end = {"answered": "it answered" + (f" ({why})" if why else ""), "handed": "", "not_for_me": "it took it as not meant for it",
                       "slow": why, "held": why, "not_said": why, "failed": why}.get(outcome, "")
                out.append(f"Handed to {name}" + "".join(f"; {b}" for b in bits + [end] if b))
        elif stage == "answer":
            out.append({"said": "Answer: said aloud", "chat": "Answer: in the chat", "nothing": "Answer: nothing said"}.get(outcome, ""))
    return [line for line in out if line]


# ── Activity: beside the runs it already shows ─────────────────────────────────────────────────

SOURCE = "logos"               # a row that comes from a record, not from hermes's own sessions
MATCH_BEFORE_S, MATCH_AFTER_S = 10.0, 90.0
#: A record's outcome as the timeline's own word and why (gateway/run_timeline.py; ``skipped``: not answered,
#: and not a failure).
PILL = {"done": "done", "asked": "done", "answered": "done", "in_chat": "done", "handed": "done", "waiting": "queued",
        "not_for_me": "skipped", "refused": "skipped", "not_answered": "failed", "unclear": "failed"}


def _shown(rec: Mapping[str, Any], name: str) -> Dict[str, Any]:
    return {"handled": rec.get("handled_by"), "detail": detail(rec, name), "steps": steps(rec, name)}


def with_runs(runs: List[Dict[str, Any]], records: List[Mapping[str, Any]], name: str) -> List[Dict[str, Any]]:
    """The agent's runs with its request records put in, so nothing is counted twice:

    - a spoken request the agent took already has a run (its ``voice-…`` session, read from hermes): the record
      is joined to the nearest such run that started within :data:`MATCH_AFTER_S` of it, which then says who
      handled it and shows its stages. When the record knows the answer was not said (not meant for it, not
      backed by a call), the row says that;
    - a spoken request the agent never got (Logos did it; the AI computer was off; the agent was down; refused)
      has no run: it becomes a row of its own;
    - a chat message Logos answered becomes a row of its own; one handed to the agent is its "Chat reply" run
      already, and adds nothing.
    """
    out = [dict(r) for r in runs]
    voice = [r for r in out if r.get("kind") == "voice" and r.get("source") != SOURCE]
    used: set = set()
    for rec in sorted(records, key=lambda r: r["at"]):
        pill = PILL.get(rec.get("outcome"), "failed")
        if rec.get("where") == "chat":
            if rec.get("handled_by") != "logos":
                continue
        elif rec.get("handled_by") == "agent" or rec.get("reason") == CLAIMED:
            # The agent took it (or took it and Logos then did what it only said it did: its run is there too).
            near = [r for r in voice if id(r) not in used and -MATCH_BEFORE_S <= r["start"] - rec["at"] <= MATCH_AFTER_S]
            if near:
                run = min(near, key=lambda r: abs(r["start"] - rec["at"]))
                used.add(id(run))
                run["request"] = _shown(rec, name)
                if pill != "done":
                    run["outcome"], run["why"] = pill, str(rec.get("reason") or "")
                elif rec.get("reason") == CLAIMED:
                    run["why"] = CLAIMED                 # what failed and why opens these rows (&why=…)
                continue
        secs = float(rec.get("seconds") or 0)
        tools = sum(int(s.get("tools") or 0) for s in rec.get("path") or [] if s.get("stage") == "agent")
        out.append({"start": rec["at"], "end": rec["at"] + secs, "kind": "voice" if rec.get("where") == "speaker" else "chat",
                    "job": "", "sid": "", "source": SOURCE, "who": "", "outcome": pill,
                    "why": str(rec.get("reason") or "") if pill in ("failed", "queued", "skipped") else "",
                    "tools": tools, "used": [], "request": _shown(rec, name)})
    out.sort(key=lambda r: r["start"], reverse=True)
    return out


# ── for the agent: "why didn't that work?" ───────────────────────────────────────────────────

FOR_AGENT = 8
TELL = ("These are the last requests made to you at the house speaker and in your chats, newest first, and what "
        "handled each: Logos (fixed commands, no AI) or you. Answer from them, not from a guess. They hold no words: "
        "you can say which way a request went and why it was or was not answered, never what was said. If nothing "
        "here fits what they mean, say you have no record of it.")
NONE_TELL = "There is no record of a recent request to you. Say so; do not guess what happened."


def _ago(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 90:
        return "a moment ago" if s < 20 else f"{s} seconds ago"
    if s < 5400:
        return f"{round(s / 60)} minutes ago"
    if s < 36 * 3600:
        return f"{round(s / 3600)} hours ago"
    return f"{round(s / 86400)} days ago"


def for_agent(store: Optional[Records], agent: str, name: str, now: Optional[float] = None,
              limit: int = FOR_AGENT) -> Dict[str, Any]:
    """The agent's ``recent_requests`` tool: its own speaker's and chats' last records, in plain fixed words
    (``name``: its own display name, as the lines call it)."""
    now = time.time() if now is None else now
    rows = store.of(agent)[-max(1, min(20, int(limit))):][::-1] if store is not None else []
    if not rows:
        return {"done": True, "requests": [], "tell": NONE_TELL}
    return {"done": True, "tell": TELL,
            "requests": [{"when": time.strftime("%H:%M", time.localtime(r["at"])), "ago": _ago(now - r["at"]),
                          "where": "the house speaker" if r["where"] == "speaker" else "the chat",
                          "handled_by": {"logos": "Logos, without the AI", "agent": "you", "nobody": "nobody"}[r["handled_by"]],
                          "what_happened": detail(r, name), "steps": steps(r, name)} for r in rows]}
