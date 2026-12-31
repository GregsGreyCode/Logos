"""Speaker tests (7 Dec): each change to how the house speaker wakes, hears, understands and answers, behind a switch,
and whether it helps, measured.

Many behaviour changes went in on one day and nobody could tell which of them made the speaker better. Each one now
has a switch here (Settings › Speaker › Tests, for whoever manages Logos and the speaker's household admins), and
every speaker request's record (gateway/request_record.py) keeps the ids of the switches that were on when it was
made. :func:`results` then counts, for the last 7 days and per switch, the requests made with it on and with it off,
and the share that worked first time: done or answered, and not asked again from the same speaker within
:data:`RETRY_S` seconds (a "did not catch that", a failure or a request not answered counts as not first time).

- **One file**, ``~/.config/logos/speaker-tests.json`` (owner-only), ``{"switches": {id: true|false}, "until": {id:
  epoch}}``: only what was changed is in it; a switch not in it is at its default (the behaviour before the switches
  existed). Read again when it changes (its size and time are looked at on every read, a few microseconds), so a flip
  applies at once in the dashboard, without a restart.
- **The other places** get the switches that apply to them: the wake word service (gateway/wake.py) a copy in its
  state folder (``tests.json``, :func:`write_wake_copy`), read again within a few seconds; the speech-to-text
  container (gateway/stt.py) its own with the household words, every minute and at once on a flip
  (:func:`for_stt`, gateway/stt_host.py ``send_words``); each agent a small file in its home
  (:data:`AGENT_FILE`, gateway/household_words_api.py ``sync``) that its plugins read on every turn.
- **Never** a word that was said: switch ids, true or false, times.

Nothing here raises to its callers: a file that cannot be read is every switch at its default.
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

FILE = "speaker-tests.json"              # in ~/.config/logos
WAKE_FILE = "tests.json"                 # its copy in the wake word service's state folder (gateway/wake.py)
CLIPS_FILE = "clips.json"                # gateway/wake.py: {"until"}: while ahead, the wake service keeps its clips
AGENT_FILE = "logos-tests.json"          # in each agent's home: what its plugins need (logos-turn-time)
CAPTURE_S = 2 * 3600                     # a timed switch stays on this long
RETRY_S = 30.0                           # asked again this soon from the same speaker: it did not work first time
DAYS = 7
#: A record's outcomes that mean it worked (gateway/request_record.py OUTCOMES).
WORKED = ("done", "asked", "answered", "in_chat")

GROUPS = (("waking", "Waking"), ("hearing", "Hearing"), ("understanding", "Understanding"), ("answering", "Answering"))


@dataclass(frozen=True)
class Switch:
    id: str
    label: str
    group: str
    default: bool
    where: Tuple[str, ...]               # logos, wake, stt, home_assistant
    tip: str
    kind: str = "switch"                 # switch; timed (on for CAPTURE_S); info (no switch); ha (Home Assistant's own)


SWITCHES: Tuple[Switch, ...] = (
    # Waking
    Switch("wake_at_once", "Wake at once on a maybe", "waking", True, ("wake",),
           "When only the second check heard the name, the speaker wakes straight away and the check runs alongside. "
           "Off: it waits for the check first, and the start of a command said in one breath can be lost."),
    Switch("name_near_miss", "A cut-off name still wakes it", "waking", True, ("wake",),
           "The second check also takes a name cut short at its end (\"Alex\" for \"Alexa\"), or one sound off "
           "(\"Elexa\", \"Lexa\"). Off: speech-to-text must have written the name exactly."),
    Switch("wake_sound", "Wake sound", "waking", True, ("home_assistant",),
           "The speaker's own sound when it wakes. Off: a command can follow the name at once, but its start is "
           "more often clipped.", kind="ha"),
    Switch("name_stops_ring", "Its name stops a ringing timer", "waking", True, ("logos",),
           "Saying an agent's name while a timer rings stops the ringing first; anything said after the name is "
           "then answered as usual."),
    Switch("listen_again", "Listens again 0.1 s after an answer", "waking", True, (),
           "Set in the speaker's firmware, so it cannot be switched here.", kind="info"),
    # Hearing
    Switch("stt_trim", "Drop what follows the request", "hearing", True, ("stt",),
           "After a pause, what is clearly quieter or another voice (a TV) is dropped before the words are made. "
           "A setting in the speaker file, when there is one, wins over this."),
    # 16 Dec: with the speaker's TV on (read only: gateway/speaker_tv.py), Home Assistant keeps listening to the TV's speech.
    Switch("tv_firm_trim", "Drop the TV more firmly while it is on", "hearing", True, ("stt",),
           "Only while the speaker's TV is on: after a pause, a tail a little less quiet than usually is dropped (12 dB "
           "under the request, not 15; a pause 14 dB down, not 20). Off: the usual care, always."),
    Switch("tv_opening_voice", "Keep the voice that said the name", "hearing", True, ("stt",),
           "Only while the speaker's TV is on: later stretches that are clearly another voice than the request are "
           "dropped, even with no pause. Needs 2 s of the request and of each stretch; with less, nothing is dropped."),
    Switch("stt_end", "End listening at a whole request", "hearing", False, ("stt",),
           "At a pause, a whole request Logos does itself ends the listening. Needs the Logos integration's "
           "speech-to-text in Home Assistant. A setting in the speaker file, when there is one, wins over this."),
    # 16 Dec: the riskiest of the TV changes, so it is off until someone turns it on and compares (gateway/voice_tv_end.py).
    Switch("tv_end", "End listening early when a TV keeps it open", "hearing", False, ("stt", "logos"),
           "With the TV on, once the request has ended and only something clearly quieter has followed for 2 s, the "
           "listening stops there instead of when Home Assistant gives up (up to 15 s). A long question with a long "
           "pause in it can be cut short. Needs the Logos integration's speech-to-text in Home Assistant, set to let "
           "Logos end the listening."),
    # 8 Dec: "Alexa, turn on the balcony" in one breath reached speech-to-text as "Balcony.": Home Assistant gives it
    # only what comes after the wake (gateway/stt.py Fills, gateway/wake.py Ring).
    Switch("gap_free_start", "Hear a command said straight after the name", "hearing", True, ("wake", "stt"),
           "The wake word service holds the last seconds in memory; speech-to-text finds where the name ends and puts "
           "what followed it in front of the request. Off: only what Home Assistant sends after the wake, as before."),
    Switch("unclear_sorry", "Say when speech had no words", "hearing", True, ("logos",),
           "Woken for certain, and speech heard with no words made of it: the speaker says \"Sorry, I didn't catch "
           "that.\" and the request is recorded. Off: silence, as before."),
    Switch("unclear_capture", "Keep unclear speech for 2 hours", "hearing", False, ("stt", "wake"),
           "While on, speech with no words made of it, and each wake whose second check turned the name down, is "
           "kept as a recording with what was heard in it, 20 at most. Deleted when the 2 hours are up or this is "
           "turned off.", kind="timed"),
    # 31 Dec: real commands with a TV on or someone talking, to compare ways of telling the voices apart
    # (gateway/speaker_recordings.py).
    Switch("record_commands", "Record every command for 2 hours", "hearing", False, ("stt",),
           "While on, the whole sound of each command (with the name, when it was caught) is recorded with the words heard, "
           "whoever is speaking: tell the people in the room. Kept on the Logos machine only, for 7 days or until you "
           "delete them here (the newest 20 are listed). Turning this off stops the recording and keeps what was recorded.", kind="timed"),
    # Understanding
    Switch("turn_guess", "One unclear word before on or off is “turn”", "understanding", True, ("logos",),
           "\"Sun on the balcony\", \"Tunnel balcony\": read as \"turn on\" when the rest names a light or a room. "
           "Off: the words as heard."),
    Switch("clipped_names", "A cut-off room or light name", "understanding", True, ("logos",),
           "\"Turn off Balk\" turns off the balcony: the start of exactly one room's, light's or switch's name, or the "
           "name with an \"s\" on the end. Never when two names start the same way."),
    Switch("polite_commands", "Polite wordings are quick commands", "understanding", True, ("logos",),
           "\"Would you mind turning off the balcony for me?\", \"Can you please …\" are done at once like the "
           "short command."),
    Switch("timer_garbled_start", "A garbled start before a timer", "understanding", True, ("logos",),
           "\"It's not a one minute timer\" for \"Start a one minute timer\": one or two unclear words before \"a "
           "one minute timer\" are passed over. Never when they ask or say no."),
    Switch("time_and_date", "Logos answers the time and date", "understanding", True, ("logos",),
           "\"Time?\", \"What's the date?\" are answered at once from the clock, at the speaker and in the chat, "
           "and every agent turn is told the day and time."),
    Switch("tv_front_command", "A command at the front of the sentence", "understanding", True, ("logos", "stt"),
           "Only while the speaker's TV is on, and nothing else matched: a command at the start that the sound also "
           "shows ending there (a pause or a drop in loudness) is done, and the rest is taken for the TV. Never one "
           "that cancels or removes, and a longer request is never cut."),
    Switch("ignore_overheard", "Overheard speech is not answered", "understanding", True, ("logos",),
           "Speech that is not for the agent (too long for a request, more so with the TV on, or the agent's own word "
           "that it was not said to it) says nothing, is not posted or kept, and shows only as a number in Activity. "
           "Never a command Logos does itself. Off: everything goes to the agent."),
    Switch("fillers_silent", "A filler on its own is not answered", "understanding", True, ("logos",),
           "\"Um.\", \"So.\", \"Okay.\" alone after the name: no answer. Never when the last answer asked something."),
    # 7 Dec: three ways Logos understands more wordings by itself. Each is said back, and undone from Activity.
    Switch("learn_from_retries", "Learn from a request said again", "understanding", True, ("logos",),
           "A request that went wrong, then said again within 25 s in words Logos did at once: the first words become "
           "another way to say it. Only when both name the same room, light or scene, or sound alike; never a "
           "question or a \"not\". Remove it in Routines."),
    Switch("names_by_sound", "Names by how they sound", "understanding", True, ("logos",),
           "\"Balkony\", \"Sovo\" for Soho: a room's, light's, switch's or scene's name heard by its sound. Never when "
           "two names sound the same, nor a word under 4 letters."),
    Switch("meaning_match", "Whole requests by meaning", "understanding", True, ("logos",),
           "\"Make the kitchen as bright as it goes\", \"Can I have the balcony light\": done when the sentence is close "
           "to one command, names it and says on, off or a level. Never a question or a \"not\"; lights, scenes and "
           "switches only."),
    # 7 Dec: a voice note in the chat (the phone's, or one recorded in the Logos app) reaches the agent with the same
    # warning as a spoken request (infra/agent-plugins/logos-voice-tag).
    Switch("voice_note_context", "Voice notes may be misheard", "understanding", True, ("logos",),
           "A voice note in the chat reaches the agent marked as speech turned into words, which may be misheard or "
           "cut off: read for what was most likely meant, ask when it could be two things."),
    # Answering
    Switch("routines_asked_only", "Routines change only when asked", "answering", True, ("logos",),
           "At the speaker, an agent makes, changes or deletes a routine only when the request names one (\"routine\", "
           "\"when I say\", \"every morning\")."),
    Switch("timers_asked_only", "Timers start only when asked", "answering", True, ("logos",),
           "At the speaker, an agent sets a timer only when the request speaks of one (a timer, minutes, an alarm, "
           "a reminder)."),
    Switch("details_in_chat", "An answer of only details says it is in the chat", "answering", True, ("logos",),
           "Off: the speaker says something went wrong."),
    Switch("denied_ask_again", "Ask again after “no such device”", "answering", True, ("logos",),
           "An answer that a light, device or room does not exist, given without looking, is asked once more."),
    Switch("denied_after_other_tools", "… also after other tools", "answering", True,
           ("logos",),
           "The same, when the agent only used other tools (a routine's, say) that changed nothing, and none of the "
           "house's. Also catches \"I don't have the ability to turn off …\"."),
    Switch("no_access_full", "Every tool after “I don't have access”", "answering", True, ("logos",),
           "A quick answer that says the agent does not know or has no access, given without using a tool, is not "
           "said: the request goes again with the brain and every tool."),
    Switch("brain_topics_full", "A request that names a brain page gets every tool", "understanding", True, ("logos",),
           "Off: only the fixed words (notes, mail, remember …) do."),
    Switch("question_read_backed", "A question answered from a reading is believed", "answering", True, ("logos",),
           "\"Is the balcony light on?\" answered after the agent read the lights is said, not held back."),
    Switch("failed_tool_no_claim", "A failed timer tool backs no claim", "answering", True, ("logos",),
           "\"I've cancelled the timer\" after a cancel that found no timer is not said: Logos reads the real "
           "timers instead."),
    # 7 Dec (gateway/misheard.py): "Turn off Balk." went to the agent, which tried a routine three times and then
    # said it could not; "It's not a one minute timer" was answered with the list of timers.
    Switch("tv_tell_agent", "The agent is told the TV is on", "answering", True, ("logos",),
           "Only while the speaker's TV is on: a request that goes to the agent says what follows it may be the TV, "
           "so the agent acts on the start and ignores the rest."),
    Switch("misheard_context", "The agent knows it may have misheard", "answering", True, ("logos",),
           "Each spoken request handed to the agent says it came from speech-to-text, names the house's rooms, "
           "lights, scenes and switches, and gives Logos's closest guesses."),
    Switch("firm_second_try", "A command that did nothing is tried once more", "answering", True, ("logos",),
           "When the agent changed nothing for a command and asked nothing back, it is asked once more, firmly, with "
           "Logos's guesses. Still nothing: the speaker says so plainly, and asks about the best guess."),
)
BY_ID: Dict[str, Switch] = {s.id: s for s in SWITCHES}
#: The ids a request record may keep: the switches Logos can tell the state of.
IDS = frozenset(s.id for s in SWITCHES if s.kind in ("switch", "timed"))


# ── the file ─────────────────────────────────────────────────────────────────────────────────

def _env(env: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if env is None else env


def path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = _env(env)
    if env.get("LOGOS_SPEAKER_TESTS"):                # the unit tests' own (tests/conftest.py)
        return Path(env["LOGOS_SPEAKER_TESTS"])
    home = Path(env.get("HOME") or os.path.expanduser("~"))
    return Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "logos" / FILE


_lock = threading.Lock()
_cache: Dict[str, Tuple[Any, Dict[str, Any]]] = {}


def _clean(raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, Mapping) else {}
    sw = raw.get("switches") if isinstance(raw.get("switches"), Mapping) else {}
    until = raw.get("until") if isinstance(raw.get("until"), Mapping) else {}
    return {"switches": {k: v for k, v in sw.items() if k in BY_ID and BY_ID[k].kind == "switch" and isinstance(v, bool)},
            "until": {k: float(v) for k, v in until.items() if k in BY_ID and BY_ID[k].kind == "timed"
                      and isinstance(v, (int, float)) and not isinstance(v, bool)}}


def load(env: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """What was changed (``{"switches", "until"}``); empty when nothing was, or the file cannot be read."""
    p = path(env)
    try:
        st = p.stat()
        key = (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return {"switches": {}, "until": {}}
    with _lock:
        got = _cache.get(str(p))
        if got is not None and got[0] == key:
            return got[1]
    try:
        data = _clean(json.loads(p.read_text()))
    except (OSError, ValueError):
        data = {"switches": {}, "until": {}}
    with _lock:
        _cache[str(p)] = (key, data)
    return data


def on(sid: str, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> bool:
    """Whether switch ``sid`` is on now. Never raises: an unknown id is off, an unreadable file the default."""
    s = BY_ID.get(sid)
    if s is None:
        return False
    try:
        data = load(env)
        if s.kind == "timed":
            return (time.time() if now is None else now) < data["until"].get(sid, 0.0)
        got = data["switches"].get(sid)
        return s.default if got is None else got
    except Exception:
        return s.default and s.kind != "timed"


def until(sid: str, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> float:
    """When a timed switch goes off (0: off)."""
    now = time.time() if now is None else now
    t = load(env)["until"].get(sid, 0.0)
    return t if t > now else 0.0


def active(env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> List[str]:
    """The ids of the switches on now, for a request's record."""
    return sorted(i for i in IDS if on(i, env, now))


def save(sid: str, value: bool, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """Turn ``sid`` on or off (a timed one: on for :data:`CAPTURE_S`). Writes the file (owner-only, atomic) and the
    wake service's copy. Raises KeyError for an id that is not a switch here, OSError when it cannot be written."""
    s = BY_ID.get(sid)
    if s is None or s.kind not in ("switch", "timed"):
        raise KeyError(sid)
    now = time.time() if now is None else now
    data = json.loads(json.dumps(load(env)))
    if s.kind == "timed":
        if value:
            data["until"][sid] = now + CAPTURE_S
        else:
            data["until"].pop(sid, None)
    elif value == s.default:
        data["switches"].pop(sid, None)          # at its default: nothing to keep
    else:
        data["switches"][sid] = bool(value)
    p = path(env)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, p)
    write_wake_copy(env, now)
    return data


# ── the other places ─────────────────────────────────────────────────────────────────────────

def for_place(place: str, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> Dict[str, bool]:
    """The switches that apply to ``place`` (wake, stt, logos), on or off now."""
    return {s.id: on(s.id, env, now) for s in SWITCHES if place in s.where and s.kind in ("switch", "timed")}


def write_wake_copy(env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> bool:
    """The wake word service's switches into its state folder (``tests.json``: ``{"on": {id: bool}}``), and its clip
    test (``clips.json``: ``{"until"}``) while unclear speech is kept. Only where the folder exists (the wake words
    are set up). True when written. Never raises."""
    try:
        from gateway import wake_host
        folder = wake_host.state_dir(env)
        if not folder.is_dir():
            return False
        now = time.time() if now is None else now
        body = json.dumps({"on": for_place("wake", env, now)})
        target = folder / WAKE_FILE
        if not target.exists() or target.read_text() != body:
            tmp = folder / (WAKE_FILE + ".tmp")
            tmp.write_text(body)
            tmp.chmod(0o644)
            os.replace(tmp, target)
        clips = folder / CLIPS_FILE
        till = until("unclear_capture", env, now)
        if till:
            tmp = folder / (CLIPS_FILE + ".tmp")
            # Only the wakes the second check turned down: every wake's clip would push them out of the 20.
            tmp.write_text(json.dumps({"until": till, "by": "speaker_tests", "only": "turned_down"}))
            tmp.chmod(0o644)
            os.replace(tmp, clips)
        else:
            stop_wake_clips(env)
        return True
    except Exception:
        return False


def wake_clips_dir(env: Optional[Mapping[str, str]] = None) -> Path:
    from gateway import wake_host
    return wake_host.state_dir(env) / "clips"


def wake_clip_count(env: Optional[Mapping[str, str]] = None) -> int:
    try:
        return sum(1 for n in os.listdir(wake_clips_dir(env)) if n.endswith(".wav"))
    except OSError:
        return 0


def stop_wake_clips(env: Optional[Mapping[str, str]] = None, force: bool = False) -> int:
    """This page's clip test in the wake service off (its ``clips.json`` gone) and its clips deleted; a clip test
    started by hand is left alone. ``force`` (the page's delete button): the clips deleted whatever started them.
    How many were deleted."""
    from gateway import wake_host
    folder = wake_host.state_dir(env)
    try:
        ours = json.loads((folder / CLIPS_FILE).read_text()).get("by") == "speaker_tests"
    except (OSError, ValueError, AttributeError):
        ours = False
    if ours:
        try:
            (folder / CLIPS_FILE).unlink()
        except OSError:
            pass
    if not (ours or force):
        return 0
    gone = 0
    d = folder / "clips"
    try:
        names = os.listdir(d)
    except OSError:
        names = []
    for n in names:
        try:
            os.remove(d / n)
            gone += n.endswith(".wav")
        except OSError:
            pass
    return gone


def for_stt(env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """What the speech-to-text container is sent with the household words: its switches, and until when unclear
    speech is kept (0: not kept, and what is kept is deleted)."""
    now = time.time() if now is None else now
    out: Dict[str, Any] = {k: v for k, v in for_place("stt", env, now).items() if k not in ("unclear_capture", "record_commands")}
    out["capture_until"] = until("unclear_capture", env, now)
    out["record_until"] = until("record_commands", env, now)
    return out


def for_agents(env: Optional[Mapping[str, str]] = None) -> Dict[str, bool]:
    """What every agent's plugins read (:data:`AGENT_FILE`): the day and time on each turn (logos-turn-time),
    whether a timer tool's "no such timer" is a failure (logos-fast-home), and whether a voice note is marked as
    possibly misheard (logos-voice-tag, 7 Dec)."""
    return {"turn_time_now": on("time_and_date", env), "failed_tool_no_claim": on("failed_tool_no_claim", env),
            "voice_note_context": on("voice_note_context", env)}


# ── results ─────────────────────────────────────────────────────────────────────────────────

def _wake_of(rec: Mapping[str, Any]) -> str:
    return next((str(s.get("outcome") or "") for s in rec.get("path") or [] if s.get("stage") == "wake"), "")


def counted(rec: Mapping[str, Any]) -> bool:
    """A speaker request someone made: not one taken as not meant for the speaker (a false wake, words without the
    wake word, a filler on its own)."""
    return rec.get("where") == "speaker" and rec.get("outcome") != "not_for_me"


def first_time(records: Iterable[Mapping[str, Any]]) -> List[Tuple[Mapping[str, Any], bool]]:
    """Each speaker request someone made, and whether it worked first time: it was done or answered, and no other
    request from the same speaker came within :data:`RETRY_S` after it (a follow-up the answer asked for is not one)."""
    rows = sorted((r for r in records if r.get("where") == "speaker"), key=lambda r: float(r.get("at") or 0))
    out = []
    for i, r in enumerate(rows):
        if not counted(r):
            continue
        at, device = float(r.get("at") or 0), r.get("device") or ""
        again = False
        for later in rows[i + 1:]:
            t = float(later.get("at") or 0)
            if t - at > RETRY_S:
                break
            if (later.get("device") or "") == device and counted(later) and _wake_of(later) != "follow_up":
                again = True
                break
        out.append((r, r.get("outcome") in WORKED and not again))
    return out


def results(records: Iterable[Mapping[str, Any]], now: Optional[float] = None, days: float = DAYS) -> Dict[str, Any]:
    """Per switch, for the last ``days``: ``{"on": {"n", "first"}, "off": {"n", "first"}}`` (``first``: how many
    worked first time). Only records that say which switches were on (made since the switches exist) count."""
    now = time.time() if now is None else now
    recent = [r for r in records if now - float(r.get("at") or 0) <= days * 86400]
    judged = [(r, ok) for r, ok in first_time(recent) if isinstance(r.get("tests"), list)]
    out: Dict[str, Any] = {}
    for sid in sorted(IDS):
        side = {"on": {"n": 0, "first": 0}, "off": {"n": 0, "first": 0}}
        for r, ok in judged:
            k = "on" if sid in r["tests"] else "off"
            side[k]["n"] += 1
            side[k]["first"] += int(ok)
        out[sid] = side
    # 8 Dec, gap_free_start: of the requests made with it on, how many had their start filled in from the wake, and by
    # how much on average (the heard stage's ``filled``): whether it does anything at all.
    if "gap_free_start" in out:
        got = [float(s["filled"]) for r, _ in judged if "gap_free_start" in r["tests"] for s in r.get("path") or []
               if s.get("stage") == "heard" and isinstance(s.get("filled"), (int, float)) and s["filled"] > 0]
        out["gap_free_start"]["filled"] = {"n": len(got), "s": round(sum(got) / len(got), 2) if got else 0.0}
    # 16 Dec, the TV switches: of the requests made with it on, how many it acted on (fixed markers in the record: the
    # heard stage's ``firm`` and ``why``, the logos stage's ``front``, the agent stage's ``tv``).
    def used(sid: str, test: Any) -> None:
        if sid in out:
            out[sid]["used"] = {"n": sum(1 for r, _ in judged if sid in r["tests"]
                                         and any(test(s) for s in r.get("path") or [] if isinstance(s, Mapping)))}
    used("tv_firm_trim", lambda s: s.get("stage") == "heard" and s.get("firm") is True)
    used("tv_opening_voice", lambda s: s.get("stage") == "heard" and s.get("why") == "opening_voice")
    used("tv_front_command", lambda s: s.get("stage") == "logos" and s.get("front") is True)
    used("tv_tell_agent", lambda s: s.get("stage") == "agent" and s.get("tv") is True)
    return {"switches": out, "requests": len(judged), "first": sum(int(ok) for _, ok in judged), "days": days}


# ── Home Assistant's own: the speaker's wake sound ──────────────────────────────────────────────────

def wake_sound_entity(env: Optional[Mapping[str, str]] = None) -> str:
    """The speaker's "wake sound" switch in Home Assistant (``switch.<its object id>_wake_sound``, made by the Voice
    PE's own integration), from the speaker in ~/.config/logos/speaker (ANNOUNCE_ENTITY); "" when none is set."""
    import re
    from gateway import speaker_basics, timers_api
    try:
        sat = timers_api.speaker_conf(_env(env))["entity"] or ""
    except Exception:
        return ""
    m = speaker_basics._SATELLITE.fullmatch(sat)
    entity = f"switch.{m[1]}_wake_sound" if m else ""
    return entity if re.fullmatch(r"switch\.[a-z0-9_]{1,200}", entity) else ""


def wake_sound(env: Optional[Mapping[str, str]] = None) -> Optional[bool]:
    """Blocking. Whether the wake sound is on in Home Assistant; None when it cannot be read."""
    from gateway import speaker_basics
    entity = wake_sound_entity(env)
    if not entity:
        return None
    try:
        state = speaker_basics._call(speaker_basics._ha(_env(env)), "GET", f"/api/states/{entity}")
    except Exception:
        return None
    got = str((state or {}).get("state") or "")
    return True if got == "on" else False if got == "off" else None


def set_wake_sound(value: bool, env: Optional[Mapping[str, str]] = None) -> Optional[bool]:
    """Blocking. Turn the wake sound on or off in Home Assistant; what it is then (None: not known)."""
    from gateway import speaker_basics
    entity = wake_sound_entity(env)
    if not entity:
        raise KeyError("wake_sound")
    speaker_basics._call(speaker_basics._ha(_env(env)), "POST", f"/api/services/switch/turn_{'on' if value else 'off'}",
                         {"entity_id": entity})
    return wake_sound(env)


# ── the page (Settings › Speaker › Tests) ───────────────────────────────────────────────────────────

def _clips(env: Optional[Mapping[str, str]] = None) -> int:
    """Blocking. How many clips of unclear speech are kept: the speech-to-text container's and the wake word
    service's."""
    n = wake_clip_count(env)
    try:
        from gateway import stt_host
        if stt_host.settings(_env(env)) is not None:
            n += stt_host.clips(_env(env))
    except Exception:
        pass
    return n


def _recordings(env: Optional[Mapping[str, str]] = None) -> int:
    """Blocking. How many recorded commands are kept (speaker test ``record_commands``, 31 Dec), the newest fetched first."""
    from gateway import speaker_recordings
    speaker_recordings.collect(env)
    return speaker_recordings.count(env)


def page(records: Iterable[Mapping[str, Any]], env: Optional[Mapping[str, str]] = None,
         now: Optional[float] = None) -> Dict[str, Any]:
    """Blocking. What Settings › Speaker › Tests shows: each switch, the results, the clips kept."""
    now = time.time() if now is None else now
    sound = wake_sound(env) if wake_sound_entity(env) else None
    clips = _clips(env)
    rows = []
    for s in SWITCHES:
        row: Dict[str, Any] = {"id": s.id, "label": s.label, "group": s.group, "tip": s.tip, "kind": s.kind,
                               "default": s.default}
        if s.kind in ("switch", "timed"):
            row["on"] = on(s.id, env, now)
        if s.kind == "timed":
            row["until"] = until(s.id, env, now)
            row["kept"] = _recordings(env) if s.id == "record_commands" else clips
        if s.kind == "ha":
            row["on"], row["known"] = sound, bool(wake_sound_entity(env))
        rows.append(row)
    return {"groups": [{"id": g, "name": n} for g, n in GROUPS], "switches": rows,
            "results": results(records, now), "clips": clips}


async def _household(request: Any) -> Optional[str]:
    from gateway import voice_learn
    return await voice_learn._speaker_household(request.app)


def _records(app: Any) -> List[Dict[str, Any]]:
    from gateway import request_record
    store = app.get(request_record.KEY)
    return store.recent(DAYS) if store is not None else []


def _me(request: Any) -> Dict[str, Any]:
    from gateway import voice_learn
    return voice_learn._me(request)


def _rbac():
    from gateway.auth import rbac
    return rbac


_ADMIN_ONLY = {"error": "admin_only", "message": "Only your household's admin can do this."}


def _guarded(handler):
    return _rbac().require_admin("voice_tuning", body=_ADMIN_ONLY, who=lambda r: _me(r), household=_household)(handler)


def _audit(request: Any, action: str, **meta: Any) -> None:
    from gateway import voice_learn
    try:
        voice_learn._audit(_me(request), action, **meta)
    except Exception:
        pass


async def _get(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    return web.json_response(await asyncio.to_thread(page, _records(request.app)))


async def _put(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    try:
        body = await request.json()
        sid, value = str(body["id"]), body["on"]
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request"}, status=400)
    s = BY_ID.get(sid)
    if s is None or s.kind == "info" or not isinstance(value, bool):
        return web.json_response({"error": "bad_request"}, status=400)
    try:
        if s.kind == "ha":
            await asyncio.to_thread(set_wake_sound, value)
        else:
            await asyncio.to_thread(save, sid, value)
            if s.id == "unclear_capture" and not value:
                await asyncio.to_thread(_delete_clips)
    except KeyError:
        return web.json_response({"error": "not_set_up", "message": "No speaker is set up in Home Assistant."}, status=409)
    except Exception as e:
        return web.json_response({"error": "failed", "message": "That did not change just now.",
                                   "detail": type(e).__name__}, status=502)
    _audit(request, "speaker_test_switched", test=sid, on=value)
    _send_soon(request.app)
    return web.json_response(await asyncio.to_thread(page, _records(request.app)))


def _delete_clips(env: Optional[Mapping[str, str]] = None) -> int:
    """Blocking. Every kept clip of unclear speech deleted, in both places; how many were."""
    n = stop_wake_clips(env, force=True)
    if until("unclear_capture", env):
        write_wake_copy(env)                     # still on: the wake service keeps on keeping them
    try:
        from gateway import stt_host
        if stt_host.settings(_env(env)) is not None:
            n += stt_host.clips(_env(env), delete=True)
    except Exception:
        pass
    return n


async def _delete(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    from gateway import speaker_recordings
    gone = await asyncio.to_thread(_delete_clips)
    more, reached = await asyncio.to_thread(speaker_recordings.delete_all)
    gone += more
    _audit(request, "speaker_test_clips_deleted", clips=gone)
    if not reached:
        return web.json_response({"error": "unreachable", "message": "Speech-to-text did not answer, so a recording "
                                  "from the last minutes may be left. Delete all again shortly."}, status=502)
    return web.json_response(await asyncio.to_thread(page, _records(request.app)))


def _send_soon(app: Any) -> None:
    """The switches to the speech-to-text container and the agents now, not in a minute."""
    try:
        from gateway import household_words_api
        household_words_api._sync_soon(app)
    except Exception:
        pass


handle_get = _guarded(_get)
handle_put = _guarded(_put)
handle_delete_clips = _guarded(_delete)


def register(app: Any) -> None:
    app.router.add_get("/api/v2/speaker/tests", handle_get)
    app.router.add_put("/api/v2/speaker/tests", handle_put)
    app.router.add_post("/api/v2/speaker/tests/clips/delete", handle_delete_clips)
    # 13 Dec: wake word test mode (gateway/wake_test_mode.py) and the kept recordings to listen to (gateway/speaker_clips.py).
    from gateway import speaker_clips, wake_test_mode
    from gateway.auth.middleware import require_csrf
    app.router.add_get(wake_test_mode.PATH, _guarded(wake_test_mode.get))
    app.router.add_post(wake_test_mode.PATH, require_csrf(_guarded(wake_test_mode.post)))
    app.router.add_get("/api/v2/speaker/tests/clips", _guarded(speaker_clips.get_list))
    app.router.add_get("/api/v2/speaker/tests/clips/{id}/audio", _guarded(speaker_clips.get_audio))
    app.router.add_delete("/api/v2/speaker/tests/clips/{id}", require_csrf(_guarded(speaker_clips.delete_one)))
