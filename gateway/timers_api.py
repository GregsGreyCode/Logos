"""Timers, running (2 Dec): set at the speaker, in the chat, by an agent or on Home; they ring on the speaker.

The words and the timers themselves are :mod:`gateway.timers` (pure). This runs them:

- **At the house speaker** (gateway/voice_converse.py) :func:`at_speaker` comes before the agent, like the lights'
  quick commands: "set a pasta timer for 8 minutes" is done and answered in a few fixed words, without the model
  (the agent need not even be running). Two timers and "cancel the timer": "The pasta one or the eggs one?", and
  the speaker listens for the answer (no wake word needed), which Logos takes too. Anything else goes on.
- **In the chat**: the agent's logos-fast-home plugin sends each short message to Logos first (``op: try``); a timer
  command is answered there, before the model. Its tools ``set_timer``, ``list_timers`` and ``cancel_timer`` (``op:
  timer``) are for the agent itself ("remind me when the bread is done in 40 minutes" in other words).
- **On the speakers' LED ring** (3 Dec, gateway/speaker_timers.py): the soonest running timer is shown on every house
  speaker with the Logos firmware, as Home Assistant's own timers were, and a finished one rings on the speakers
  themselves (their own timer sound, "Stop" word and button), after Logos has said which timer it is once
  (``TIMER_RING``: both, tone or words). Stopped on one speaker, it stops on all of them.
- **Ringing.** When a timer ends Logos says so on the house speaker it was set at (``TIMER_SPEAKERS``), else the
  announcement speaker (``ANNOUNCE_ENTITY``), with Home Assistant's chime first (or ``TIMER_SOUND``, an alarm tone
  of your own); without the speakers ringing by themselves (no Logos firmware or integration, or ``TIMER_RING=words``)
  it says it again every ``RING_EVERY_S`` for up to ``RING_FOR_S``, until someone says "stop" (or "Hey Home, stop",
  "OK", "thanks") at the speaker, taps Stop on Home or in Notifications, or it rings out. A timer set away from the
  speaker (the chat, an agent, Home) rings there only while its person's phone is home, or when Logos cannot tell;
  one an agent sets while it answers at the speaker counts as set at that speaker (7 Dec, :func:`speaking`).
  While one rings, "Stop" is a wake word of its own (gateway/wake_host.py), so the name is not needed; heard, the
  ringing loop stops it at once. During the ring itself the speaker does not stream (an announcement stops its
  microphone stream), so there its own "Stop" word and its button work, through gateway/speaker_button.py (3 Dec).
  Anything made only of stop words ("stop stop", "cancel it", "Okay Home, stop") stops it without the model.
- **The phone**: the person who set it gets a phone alert (Settings › Notifications › Timers, Alert by default), and a
  ringing timer is in Notifications, with Stop, until it is stopped.
- **Home**: the Timers widget (gateway/widgets.py kind ``timers``, drawn in gateway/ui/widgets.js) lists them, counts
  down in the browser, and has pause, +1 min, cancel, Stop and quick-start buttons.

    GET  /api/v2/timers                       the signed-in person's household's timers
    POST /api/v2/timers {seconds, label}      a new one
    POST /api/v2/timers/{id}/{op} {seconds}   op: pause, resume, cancel, stop, add

Never logged: what was said, or a timer's name. Only the action, how long it took and where.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

try:
    from gateway import timers as tm
except ImportError:              # loaded by path (agent_runtime._sibling): the words beside it
    import importlib.util as _ilu
    import sys as _sys
    _spec = _ilu.spec_from_file_location("logos_timers", os.path.join(os.path.dirname(__file__), "timers.py"))
    tm = _ilu.module_from_spec(_spec)
    _sys.modules["logos_timers"] = tm
    _spec.loader.exec_module(tm)

logger = logging.getLogger(__name__)

PATH = "/api/v2/timers"
FOLLOW_S = 40.0                 # "The pasta one or the eggs one?" waits this long for its answer
NOTIFY_KIND = "timer"           # Notifications item kind (notify_prefs.FEED_KIND -> "timers")
GROUP = "timers"                # Settings › Notifications line
ANNOUNCE_TIMEOUT_S = 30.0       # Home Assistant answers once the announcement has been played
_DEVICE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
_ENTITY = re.compile(r"^assist_satellite\.[a-z0-9_]+$")


def uses_timers(agent: Mapping[str, Any]) -> bool:
    """Every agent in a sandbox may set timers (``timers: false`` in its definition turns it off)."""
    a = agent or {}
    return a.get("sandbox") is not False and a.get("timers") is not False


@dataclass
class Result:
    handled: bool = False
    reply: str = ""
    intent: str = ""
    ask: bool = False               # the reply is a question: listen for the answer (the speaker's follow-up)
    note: str = ""                  # what the agent's chat session is told

    def as_dict(self) -> Dict[str, Any]:
        return {"handled": self.handled, "reply": self.reply, "intent": self.intent, "note": self.note}


@dataclass
class Pending:
    """A question asked ("The pasta one or the eggs one?"), waiting for its answer where it was asked."""
    action: str
    ids: List[str]
    seconds: int
    lang: str
    at: float


NOTE = ("[Logos: this was a timer command, done by Logos without you a moment ago. {who}asked “{heard}”; the answer "
        "was “{reply}”. Use set_timer, list_timers or cancel_timer if they ask about timers again.]")


class Timers:
    """One per gateway (``app["timers"]``). Blocking methods are quick (memory and one small file)."""

    def __init__(self, env: Mapping[str, str], clock: Callable[[], float] = time.time,
                 path: Any = "default", now: Callable[[], datetime] = datetime.now):
        self.env = env
        self.clock = clock
        self.now = now
        self.store = tm.Store(tm.store_path(env) if path == "default" else path, clock=clock)
        self.pending: Dict[str, Pending] = {}
        self.on_speaker: Dict[str, bool] = {}       # timer id -> rings on the speaker (decided when it starts ringing)
        self.changed: Optional[Callable[[], None]] = None       # called after a change (the ringing loop wakes)
        self.listeners: List[Callable[[], None]] = []           # also called (the speakers' LED ring, 3 Dec)
        # A ringing timer that rings on the speakers by themselves (gateway/speaker_timers.py): "target" (on the one it
        # is announced on too), "others" (only on other speakers), "none" (tried: none could). Absent: not tried yet.
        self.ring_device: Dict[str, str] = {}
        # How each ringing timer was stopped (STOPPED_BY), for the log's counts; and the last stop by the stop word
        # (when, what to say), so the speaker can still say "Timer stopped." once its run ends (3 Dec).
        self.ended_by: Dict[str, str] = {}
        self.stop_counts: Dict[str, int] = {}
        self.word_stop: Optional[Tuple[float, str]] = None
        self.word_stop_how = ""              # what stopped it then (one of STOPPED_BY), 7 Dec

    def alert_word(self, tid: str) -> str:
        """The word a ringing timer's phone alert carries, so a tap on it can stop that ring (handle_alert_stop)."""
        import secrets
        words = self.__dict__.setdefault("alert_words", {})
        if len(words) > 200:
            for k in list(words)[:100]:
                words.pop(k, None)
        words[tid] = secrets.token_urlsafe(18)
        return words[tid]

    def _changed(self) -> None:
        for fn in [self.changed, *self.listeners]:
            if fn is None:
                continue
            try:
                fn()
            except Exception:
                pass

    def stop_ringing(self, how: str, household: Optional[str] = None, label: str = "") -> List[tm.Timer]:
        """Stop what rings (in ``household``; None: everywhere), noting ``how`` (one of STOPPED_BY)."""
        with self.store.lock:
            ringing = self.store.ringing(household)
            hit = [t for t in ringing if not label or tm.same_label(t.label, label)] or ringing
            done = [t for t in (self.store.stop(t.id) for t in hit) if t is not None]
            for t in done:
                self.ended_by[t.id] = how
        if done:
            self._changed()
        return done

    def stop_all(self, household: str, how: str = "button") -> List[tm.Timer]:
        """Every timer of the household: the ringing ones stopped, the others cancelled (the button's "Stop all timers")."""
        with self.store.lock:
            live = self.store.live(household)
            for t in live:
                if t.state == tm.RINGING:
                    self.ended_by[t.id] = how
            done = [t for t in (self.store.cancel(t.id) for t in live) if t is not None]
        if done:
            self._changed()
        return done

    # ── the words ────────────────────────────────────────────────────────────────────────────

    def worth_a_look(self, text: str, context: str) -> bool:
        """Cheap, before anything is looked up: a question waits here, a timer rings, or the words are a timer
        command. Most of what is said is none of these."""
        p = self.pending.get(context)
        if p is not None and self.clock() - p.at <= FOLLOW_S:
            return True
        return bool(self.store.ringing(None)) or tm.parse(text) is not None

    def handle(self, text: str, *, context: str, household: str, who: str = "", where: str = "", agent: str = "",
               lang: str = "") -> Result:
        """A timer command in ``text`` done and answered, or ``Result()`` (not one: the agent answers)."""
        text = str(text or "").strip()[:300]
        if not text:
            return Result()
        now = self.clock()
        with self.store.lock:
            got = self._answer(text, context, household, who, lang, now)
            if got is not None:
                return got
            ringing = [t for t in self.store.ringing(household)] + [t for t in self.store.ringing(None)
                                                                     if who and t.who == who and t.household != household]
            if ringing:
                stop, lab = tm.is_stop(text)
                if stop or tm.stops_ringing(text):
                    hit = [t for t in ringing if not lab or tm.same_label(t.label, lab)] or ringing
                    for t in hit:
                        if self.store.stop(t.id) is not None:
                            self.ended_by[t.id] = "words"
                    self._changed()
                    lg = lang or tm.lang_of(tm.normalise(text))
                    return Result(True, tm.said_change("stop", hit, now, lg), "timer_stop")
            cmd = tm.parse(text)
            if cmd is None:
                return Result()
            lg = lang or cmd.lang
            if cmd.action == "cancel" and ringing and not cmd.label and not cmd.every:
                for t in ringing:
                    if self.store.stop(t.id) is not None:
                        self.ended_by[t.id] = "words"
                self._changed()
                return Result(True, tm.said_change("stop", ringing, now, lg), "timer_stop")
            if cmd.action == "set":
                return self._set(cmd, text, household, who, where, agent, lg)
            if cmd.action == "alarm":
                return self._alarm(cmd, household, who, where, agent, lg)
            kind = "alarm" if cmd.alarm else None
            found = self.store.find(household, cmd.label, who, kind)
            everything = self.store.find(household, "", who)
            if not everything and not tm.timerish(text):
                return Result()                  # "how long left?", "add 2 minutes" with no timer: about something else
            if cmd.action == "left":
                return Result(True, tm.said_left(found, now, lg, cmd.label), "timer_left")
            if cmd.action == "list":
                return Result(True, tm.said_list(found, now, lg), "timer_list")
            want = {"pause": (tm.RUNNING,), "resume": (tm.PAUSED,), "add": (tm.RUNNING, tm.PAUSED, tm.RINGING),
                    "less": (tm.RUNNING, tm.PAUSED), "cancel": tm.LIVE}[cmd.action]
            found = [t for t in found if t.state in want]
            if not found:
                if cmd.label and not cmd.label.startswith("#"):
                    return Result(True, (f"Il n'y a pas de minuteur « {cmd.label} »." if lg == "fr"
                                         else f"There's no {cmd.label} timer."), f"timer_{cmd.action}")
                return Result(True, self._nothing(cmd.action, lg, cmd.alarm), f"timer_{cmd.action}")
            if len(found) > 1 and not cmd.every:
                self.pending[context] = Pending(cmd.action, [t.id for t in found], int(cmd.seconds or 0), lg, now)
                return Result(True, tm.said_question(found, lg), f"timer_{cmd.action}_which", ask=True)
            return self._apply(cmd.action, found, int(cmd.seconds or 0), lg, now)

    def _nothing(self, action: str, lang: str, alarm: bool = False) -> str:
        if lang == "fr":
            return {"pause": "Aucun minuteur à mettre en pause.", "resume": "Aucun minuteur en pause.",
                    "add": "Aucun minuteur en cours.", "less": "Aucun minuteur en cours."}.get(action, "Aucun réveil à annuler." if alarm else
                                                           "Aucun minuteur à annuler.")
        return {"pause": "There's no timer running to pause.", "resume": "There's no paused timer.",
                "add": "There's no timer running.", "less": "There's no timer running."}.get(action, "There's no alarm to cancel." if alarm else
                                                        "There's no timer to cancel.")

    def _answer(self, text: str, context: str, household: str, who: str, lang: str, now: float) -> Optional[Result]:
        """The answer to "The pasta one or the eggs one?", asked here a moment ago; None when it is not one."""
        p = self.pending.pop(context, None)
        if p is None or now - p.at > FOLLOW_S:
            return None
        cands = [t for t in (self.store.get(i) for i in p.ids) if t is not None and t.state in tm.LIVE]
        chosen = tm.pick(text, cands)
        if chosen is None:
            return None                                  # something else: the question is dropped
        if not chosen:
            return Result(True, "D'accord, je n'y touche pas." if p.lang == "fr" else "Okay, I left them.", "timer_none")
        return self._apply(p.action, chosen, p.seconds, p.lang, now)

    def _apply(self, action: str, found: Sequence[tm.Timer], seconds: int, lang: str, now: float,
               how: str = "words") -> Result:
        done: List[tm.Timer] = []
        for t in found:
            if action == "cancel" and t.state == tm.RINGING:
                self.ended_by[t.id] = how
            got = {"cancel": lambda: self.store.cancel(t.id), "pause": lambda: self.store.pause(t.id),
                   "resume": lambda: self.store.resume(t.id), "add": lambda: self.store.extend(t.id, seconds),
                   "less": lambda: self.store.shorten(t.id, seconds)}[action]()
            if got is not None:
                done.append(got)
        self._changed()
        return Result(True, tm.said_change(action, done, self.clock(), lang, seconds), f"timer_{action}")

    def _set(self, cmd: tm.Command, text: str, household: str, who: str, where: str, agent: str, lang: str) -> Result:
        said = tm.original_words(text, cmd.label) if cmd.label else ""
        try:
            t = self.store.add(int(cmd.seconds or 0), cmd.label, who=who, where=where, agent=agent,
                               household=household, lang=lang, said=said)
        except ValueError:
            return Result(True, "Il y a déjà trop de minuteurs." if lang == "fr" else "That's too many timers at once.",
                          "timer_full")
        self._changed()
        return Result(True, tm.said_set(t, lang), "timer_set")

    def set_command(self, cmd: tm.Command, text: str, household: str, who: str = "", where: str = "", agent: str = "",
                    lang: str = "") -> Result:
        """A new timer or alarm from a parsed ``cmd`` (``set`` or ``alarm``), as the words would have set it."""
        with self.store.lock:
            if cmd.action == "alarm":
                return self._alarm(cmd, household, who, where, agent, lang or cmd.lang)
            if cmd.action == "set" and cmd.seconds:
                return self._set(cmd, text, household, who, where, agent, lang or cmd.lang)
        return Result()

    def _alarm(self, cmd: tm.Command, household: str, who: str, where: str, agent: str, lang: str) -> Result:
        h, m, ampm = cmd.clock or (0, 0, None)
        now_dt = self.now()
        at = tm.next_at(h, m, ampm, now_dt, morning=cmd.morning)
        secs = max(1, int((at - now_dt).total_seconds()))
        try:
            self.store.add(secs, "", who=who, where=where, agent=agent, household=household, lang=lang, kind="alarm",
                           end=self.clock() + secs)
        except ValueError:
            return Result(True, "Il y a déjà trop de minuteurs." if lang == "fr" else "That's too many timers at once.",
                          "timer_full")
        self._changed()
        return Result(True, tm.said_alarm(at, now_dt, lang), "alarm_set")

    # ── for people (Home, Notifications) and agents (tools) ───────────────────────────────────

    def listing(self, household: str, who: str = "") -> Dict[str, Any]:
        now = self.clock()
        return {"timers": [t.view(now) for t in self.store.live(household, who or None)], "now": now}

    def mine(self, tid: str, household: str, who: str) -> Optional[tm.Timer]:
        t = self.store.get(tid)
        return t if t is not None and ((household and t.household == household) or (who and t.who == who)) else None

    def change(self, tid: str, op: str, seconds: int = 0) -> Optional[tm.Timer]:
        t = self.store.get(tid)
        if t is not None and t.state == tm.RINGING and op in ("stop", "cancel"):
            self.ended_by[tid] = "app"
        got = {"pause": lambda: self.store.pause(tid), "resume": lambda: self.store.resume(tid),
               "cancel": lambda: self.store.cancel(tid), "stop": lambda: self.store.stop(tid),
               "add": lambda: self.store.extend(tid, seconds)}[op]()
        self._changed()
        return got

    def start(self, seconds: int, label: str, household: str, who: str = "", agent: str = "",
              lang: str = "en", where: str = "", then: Optional[Mapping[str, Any]] = None) -> tm.Timer:
        """A timer started by Logos itself (Home, an agent's tool, a routine's timer step). ``where``: the
        speaker it was asked at; ``then``: a routine's steps that follow it (gateway/routines_api.py)."""
        lab = tm.clean_label(tm.normalise(label)) if label else ""
        if lab is None:
            lab = tm.normalise(label)[:40]
        t = self.store.add(int(seconds), lab, who=who, where=where, agent=agent, household=household, lang=lang,
                           said=tm.original_words(label, lab) if lab else "", then=then)
        self._changed()
        return t

    def agent_op(self, body: Mapping[str, Any], agent: str, household: str, who: str, where: str = "") -> Dict[str, Any]:
        """The agent's set_timer / list_timers / cancel_timer (and pause, resume, add). ``where``: the speaker the
        agent is answering just now (:func:`speaking`), so its timer is one set at that speaker, as a quick one is."""
        action = str(body.get("action") or "")
        now = self.clock()
        # 17 Dec: an agent with no household and no person (the model tests' bench agent; an agent shared by two
        # people outside a household) keeps its timers as its own; before, they were kept where no list looked.
        own = agent if not household and not who else None

        def kept(t: tm.Timer) -> Optional[Dict[str, Any]]:
            """None when ``t`` is in this agent's own list now; else it is cancelled and the tool says no timer
            was set (never a success for a timer the agent could not then see, cancel or be told about)."""
            if any(x.id == t.id for x in self.store.live(household, who or None, own)):
                return None
            self.store.cancel(t.id)
            self._changed()
            logger.warning("timers: %s by agent %s was not kept where its list looks: cancelled", t.kind, agent)
            return {"done": False, "tell": "Not done: the timer could not be kept, so none is set. Say so plainly."}
        if action == "set":
            secs = body.get("seconds")
            if not isinstance(secs, (int, float)) or isinstance(secs, bool):
                secs = tm.parse_duration(str(body.get("duration") or ""))
            at = str(body.get("at") or "").strip()
            if at and not secs:
                clock = tm.parse_clock(at)
                if clock is None:
                    return {"done": False, "tell": "That is not a time of day. Use 24-hour HH:MM, like 07:30."}
                now_dt = self.now()
                when = tm.next_at(clock[0], clock[1], clock[2] or "24h", now_dt)      # HH:MM: as written
                secs = max(1, int((when - now_dt).total_seconds()))
                try:
                    t = self.store.add(secs, "", who=who, where=where, agent=agent, household=household, kind="alarm",
                                   end=now + secs)
                except ValueError:
                    return {"done": False, "tell": "There are too many timers already."}
                self._changed()
                not_kept = kept(t)
                if not_kept:
                    return not_kept
                return {"done": True, "id": t.id, "said": tm.said_alarm(when, now_dt),
                        "tell": "Say this to them in a few words."}
            if not secs or not tm.MIN_S <= int(secs) <= tm.MAX_S:
                return {"done": False, "tell": "Give the length as seconds (1 to 86400) or words like '10 minutes'."}
            try:
                t = self.start(int(secs), str(body.get("label") or ""), household, who, agent, where=where)
            except ValueError:
                return {"done": False, "tell": "There are too many timers already."}
            not_kept = kept(t)
            if not_kept:
                return not_kept
            return {"done": True, "id": t.id, "said": tm.said_set(t),
                    "tell": "It will ring on the house speaker and alert their phone. Say this in a few words."}
        live = self.store.live(household, who or None, own)
        if action == "list":
            return {"done": True, "timers": [t.view(now) for t in live], "said": tm.said_list(live, now)}
        if action in ("cancel", "pause", "resume", "add", "less"):
            tid, label = str(body.get("id") or ""), str(body.get("label") or "")
            if body.get("all") and action == "cancel":
                found = live
            elif tid:
                found = [t for t in live if t.id == tid]
            else:
                lab = tm.clean_label(tm.normalise(label)) or ""
                found = self.store.find(household, lab, who or None, agent=own) if lab else live
            if not found:
                return {"done": False, "tell": "There is no such timer. list_timers shows them."}
            if len(found) > 1 and not body.get("all"):
                return {"done": False, "timers": [t.view(now) for t in found],
                        "tell": "More than one timer: ask which, then call again with its id (or all: true to cancel all)."}
            secs = body.get("seconds")
            if action in ("add", "less") and (not isinstance(secs, (int, float)) or isinstance(secs, bool)):
                secs = tm.parse_duration(str(body.get("duration") or ""))
                if not secs:
                    return {"done": False, "tell": "Say how much to add: seconds, or words like '2 minutes'."}
            out = self._apply(action, found, int(secs or 0), "en", now, how="agent")
            return {"done": True, "said": out.reply, "tell": "Say this in a few words."}
        return {"done": False, "tell": "Unknown action."}

    def notifications_for(self, household: Optional[str], username: str) -> List[Dict[str, Any]]:
        """Notifications items: each ringing timer of this person's household (or that they set)."""
        out = []
        for t in self.store.ringing(None):
            if not ((household and t.household == household) or (username and t.who == username)):
                continue
            lab = t.said or t.label
            title = ("Alarm" if t.kind == "alarm" else f"{lab[:1].upper()}{lab[1:]} timer" if lab else
                     f"{tm.length_words(t.duration)} timer".capitalize())
            out.append({"id": f"timer:{t.id}", "kind": NOTIFY_KIND, "type": "needs", "ts": float(t.rang_at or self.clock()),
                        "timer": t.id, "title": f"{title} is ringing",
                        "text": ("Set at the house speaker" if t.where else "Set in Logos") +
                                (f" for {tm.length_words(t.duration)}." if t.kind == "timer" else "."),
                        "link": "#/home"})
        return out


# ── Home Assistant: saying it on the speaker ─────────────────────────────────────────────────

def speaker_conf(env: Mapping[str, str]) -> Dict[str, Any]:
    """From ~/.config/logos/speaker: the default speaker (ANNOUNCE_ENTITY), each speaker device's own
    (``TIMER_SPEAKERS=<device id>:assist_satellite.x, …``), an alarm tone (``TIMER_SOUND``, a media id Home
    Assistant can play, like ``media-source://media_source/local/timer.mp3``), and how a timer rings (``TIMER_RING``:
    both, tone or words; gateway/speaker_timers.py)."""
    from gateway import speaker_say, speaker_timers, tts_host
    try:
        values = tts_host.parse_env((tts_host.config_dir(env) / tts_host.SETTINGS_FILE).read_text())
    except OSError:
        values = {}
    speakers = {}
    for part in str(values.get("TIMER_SPEAKERS") or "").split(","):
        dev, _, ent = part.strip().partition(":")
        if dev and _ENTITY.match(ent.strip()):
            speakers[dev.strip()] = ent.strip()
    sound = str(values.get("TIMER_SOUND") or "").strip()
    return {"entity": speaker_say.settings(env)["entity"], "speakers": speakers,
            "sound": sound if re.match(r"^(media-source://|https?://)\S{1,300}$", sound) else "",
            "ring": speaker_timers.ring_mode(values)}


def announce(entity: str, message: str, sound: str = "", env: Optional[Mapping[str, str]] = None) -> None:
    """Home Assistant's ``assist_satellite.announce``: its chime (or ``sound``), then the words. Raises on failure."""
    from gateway import house_host, speaker_say
    try:
        ha = house_host.ha_settings(env if env is not None else os.environ)
    except house_host.HouseError as e:
        raise speaker_say.SayError(str(e))
    data: Dict[str, Any] = {"entity_id": entity, "message": message, "preannounce": True}
    if sound:
        data["preannounce_media_id"] = sound
    req = urllib.request.Request(f"{ha['url']}/api/services/assist_satellite/announce", data=json.dumps(data).encode(),
                                 method="POST", headers={"Authorization": f"Bearer {ha['token']}",
                                                         "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=ANNOUNCE_TIMEOUT_S) as r:      # noqa: S310 - fixed LAN address
            if r.status >= 300:
                raise speaker_say.SayError(f"answer {r.status}")
    except urllib.error.HTTPError as e:
        raise speaker_say.SayError(f"answer {e.code}")
    except OSError as e:
        raise speaker_say.SayError(type(e).__name__)


_HIDDEN: Dict[str, bool] = {}


def silent(app: Any, t: Any) -> bool:
    """A timer set by an agent that is not one of the household's (``dashboard: false``: the model tests' own agent)
    is never heard or shown on a speaker and alerts no phone. 11 Dec: the night's model test set a timer, as its
    checks do, and the house speaker rang at half past two."""
    agent = str(getattr(t, "agent", "") or "")
    if not agent:
        return False
    if agent not in _HIDDEN:
        from gateway import speaker_voice
        d = speaker_voice._definition(app, agent)
        if not d:
            return False                      # not known just now: ask again next time
        _HIDDEN[agent] = d.get("dashboard") is False
    return _HIDDEN[agent]


async def _rings_on_speaker(app: Any, t: tm.Timer) -> bool:
    """Set at the speaker: yes. Set elsewhere: while its person's phone is home, or when that cannot be told."""
    if t.where:
        return True
    if not t.who:
        return True
    from gateway import presence
    env = app["timers"].env
    try:
        if t.who not in presence.trackers(env):
            return True
        return await presence.at_home(t.who, env)
    except Exception:
        return True


async def ring(app: Any, t: tm.Timer, first: bool) -> None:
    """Say it on the speaker (and, the first time, a phone alert to whoever set it). Never raises.

    With the speakers ringing by themselves (gateway/speaker_timers.py; ``TIMER_RING`` both or tone): the first time,
    the words once (both), then the speakers ring; the times after, nothing (they still ring), unless the speaker it is
    announced on could not ring by itself: there it is said again, as before."""
    if silent(app, t):
        return
    svc: Timers = app["timers"]
    if first:
        svc.on_speaker[t.id] = await _rings_on_speaker(app, t)
        if t.who:
            try:
                from gateway import push
                lab = t.said or t.label
                await push.send_to(app, t.who, GROUP, {
                    "title": "Alarm" if t.kind == "alarm" else (f"{lab[:1].upper()}{lab[1:]} timer" if lab else "Timer"),
                    "body": "Time's up. Tap to stop it.", "link": "#/noticeboard", "room": f"timer-{t.id}",
                    # A tap on the alert stops it from the phone, without waiting for Logos to open (sw.js): the
                    # word below is this ring's own, and goes with the person's sign-in on that phone.
                    "stop": {"path": f"{PATH}/{t.id}/stop-from-alert", "word": svc.alert_word(t.id)}})
            except Exception as e:
                logger.warning("timers: phone alert failed (%s)", type(e).__name__)
    if not svc.on_speaker.get(t.id, True):
        return
    try:
        conf = await asyncio.to_thread(speaker_conf, svc.env)
        entity = conf["speakers"].get(t.where) or conf["entity"]
        pusher = app.get("speaker_timers")
        mode = conf.get("ring", "both")
        device = pusher is not None and mode != "words"
        if device and t.id not in svc.ring_device:
            # The first ring (or the first since the gateway started): the words once, then the speakers ring.
            if mode == "both" and entity:
                await _say_done(app, svc, t, entity, conf)
                now = svc.store.get(t.id)
                if now is None or now.state != tm.RINGING:
                    return                                   # stopped while it was being said
            await _ring_on_speakers(svc, pusher, t, entity)
            if svc.ring_device.get(t.id) == "target" or (mode == "both" and entity):
                return                                       # it rings there by itself, or the words were just said
        elif device and svc.ring_device.get(t.id) == "target":
            return                                           # the speaker still rings by itself
        if not entity:
            if first:
                logger.info("timers: no speaker set for announcements (ANNOUNCE_ENTITY): phone only")
            return
        await _say_done(app, svc, t, entity, conf)
    except Exception as e:
        logger.warning("timers: could not ring on the speaker (%s)", str(e)[:80])


async def _say_done(app: Any, svc: "Timers", t: tm.Timer, entity: str, conf: Mapping[str, Any]) -> None:
    """"Your pasta timer is done." on the speaker (Home Assistant's announcement, its chime first). Raises."""
    from gateway import speaker_voice
    agent = t.agent or os.environ.get("LOGOS_VOICE_AGENT") or "household"
    words = speaker_voice.said(app, agent, tm.said_done(t, t.lang))
    await asyncio.to_thread(app.get("timers_announce") or announce, entity, words, conf["sound"], svc.env)
    logger.info("timers: rang on the speaker (%s, ring %d)", "alarm" if t.kind == "alarm" else "timer", t.rings)


async def _ring_on_speakers(svc: "Timers", pusher: Any, t: tm.Timer, entity: str) -> None:
    """The speakers ring by themselves (the Logos firmware's timer ring): noted in ``svc.ring_device``."""
    svc.ring_device[t.id] = "others"                         # so the push asks for ringing
    status = await pusher.push(force=True)
    ok = [e for e, v in status.items() if v == "ok"]
    if (entity and entity in ok) or (not entity and ok):
        svc.ring_device[t.id] = "target"
    elif ok:
        svc.ring_device[t.id] = "others"
    else:
        svc.ring_device[t.id] = "none"
    logger.info("timers: ringing on %d speaker%s by themselves", len(ok), "" if len(ok) == 1 else "s")


async def _stopped(app: Any, t: tm.Timer) -> None:
    """A ringing timer stopped: its phone alert taken away, and the alert's word with it."""
    app["timers"].__dict__.get("alert_words", {}).pop(t.id, None)
    if t.who:
        try:
            from gateway import push
            await push.take_back(app, t.who, [f"timer-{t.id}"])
        except Exception:
            pass


# ── "Stop" as a wake word while one rings ────────────────────────────────────────────────────

STOP_PHRASES = ("Stop", "Stop it", "Okay stop", "Stop the timer", "Stop the alarm", "Cancel the timer")
#: How a ringing timer was stopped, for the log's counts (never the words): the stop word (heard by Logos's wake word
#: service between rings, or by the speaker itself during a ring), "stop" and the like after the name, the speaker's
#: button, the speaker's own ring ended there another way ("Okay Nabu", its 15-minute cap; gateway/speaker_timers.py),
#: Home or Notifications, an agent (the model), or nobody (it rang out).
STOPPED_BY = ("stop word", "speaker stop word", "words", "button", "speaker", "app", "agent", "rang out", "wake word")
STOP_WORD_HITS = ("stop word", "speaker stop word", "wake word")     # wake word: an agent's name (7 Dec, speaker tests)
WORD_STOP_SAY_S = 30.0          # the speaker's run after "Stop" ends within this: it still says "Timer stopped."
STOP_POLL_S = 0.5               # while one rings, how often heard.json is looked at for "Stop"


def note_ended(svc: "Timers", t: tm.Timer) -> str:
    """A timer stopped ringing: count how (one log line, numbers only). Returns how."""
    how = svc.ended_by.pop(t.id, "") or ("rang out" if t.how == "rang_out" else "other")
    svc.stop_counts[how] = svc.stop_counts.get(how, 0) + 1
    hits = sum(svc.stop_counts.get(k, 0) for k in STOP_WORD_HITS)
    misses = sum(n for k, n in svc.stop_counts.items() if k not in STOP_WORD_HITS and k != "rang out")
    logger.info("timers: ringing ended by %s after %d ring%s (stop word: %d hit%s, %d stopped another way)",
                how, t.rings, "" if t.rings == 1 else "s", hits, "" if hits == 1 else "s", misses)
    return how


def stop_by_word(app: Any, how: str) -> List[tm.Timer]:
    """The stop word was heard (``how``: "stop word" or "speaker stop word"): every ringing timer stops at once,
    without waiting for the speaker's run to end. What to say is kept for that run's end (:func:`stop_at_speaker`)."""
    svc: Optional[Timers] = app.get("timers")
    if svc is None:
        return []
    hit = svc.stop_ringing(how)
    if hit:
        svc.word_stop = (svc.clock(), tm.said_change("stop", hit, svc.clock(), hit[0].lang))
        svc.word_stop_how = how
    return hit


async def wake_words(app: Any, ringing: bool) -> None:
    """While a timer rings, "Stop" wakes the speaker by itself (gateway/wake_host.py). Never raises."""
    if app.get("timers_stop_words") == ringing:
        return
    app["timers_stop_words"] = ringing
    try:
        from gateway import wake_host
        runtime = getattr(app.get("sandbox_backend"), "runtime", None)
        agent = os.environ.get("LOGOS_VOICE_AGENT") or "household"
        wake_host.set_extra([{"phrase": p, "agent": agent, "threshold": wake_host.STOP_THRESHOLD, "stop": True}
                             for p in STOP_PHRASES] if ringing else [])
        if runtime is not None:
            await asyncio.to_thread(wake_host.write_names, runtime)
    except Exception as e:
        logger.info("timers: stop wake word not changed (%s)", type(e).__name__)


# ── the loop ─────────────────────────────────────────────────────────────────────────────────

async def _loop(app: Any) -> None:
    svc: Timers = app["timers"]
    wake = asyncio.Event()
    loop = asyncio.get_running_loop()
    svc.changed = lambda: loop.call_soon_threadsafe(wake.set)
    was_ringing: set = set()
    since = 0.0                                     # "Stop" heard after this counts (the ringing started)
    while True:
        try:
            for ev in svc.store.tick():
                if ev.kind == "ring":
                    asyncio.ensure_future(ring(app, ev.timer, ev.first))
                elif ev.kind == "then":             # a routine's timer ended: its next steps (6 Dec)
                    from gateway import routines_api
                    asyncio.ensure_future(routines_api.after_timer(app, ev.timer))
                else:
                    logger.info("timers: rang out unanswered")
            if was_ringing:
                # 7 Dec, speaker test name_stops_ring: an agent's name stops it too ("Alexa" over the ringing).
                if await asyncio.to_thread(_stop_heard, since):
                    stop_by_word(app, "stop word")      # 3 Dec: at once, not when the speaker's run ends
                elif _test_on("name_stops_ring") and await asyncio.to_thread(_stop_heard, since, True):
                    stop_by_word(app, "wake word")
            now_ringing = {t.id for t in svc.store.ringing(None)}
            if now_ringing and not was_ringing:
                since = time.time()
            for gone in was_ringing - now_ringing:
                t = svc.store.get(gone)
                if t is not None:
                    note_ended(svc, t)
                    asyncio.ensure_future(_stopped(app, t))
                svc.on_speaker.pop(gone, None)
                svc.ring_device.pop(gone, None)
            if now_ringing != was_ringing and app.get("speaker_timers") is not None:
                app["speaker_timers"].poke()                # rang out, or one more ringing: the LED ring changes
            was_ringing = now_ringing
            await wake_words(app, bool(now_ringing))
        except Exception as e:                      # never take the dashboard down
            logger.warning("timers: tick failed: %s", e)
        wake.clear()
        try:
            due = svc.store.next_due()
            await asyncio.wait_for(wake.wait(), timeout=min(due, STOP_POLL_S) if was_ringing else due)
        except asyncio.TimeoutError:
            pass


def _stop_heard(since: float, any_name: bool = False) -> bool:
    """Logos's wake word service heard a stop phrase since ``since`` (each detection counted once); ``any_name``: or an
    agent's name. Never raises."""
    try:
        from gateway import wake_host
        return wake_host.stop_heard(since, any_name=any_name)
    except Exception:
        return False


def _test_on(sid: str) -> bool:
    try:
        from gateway import speaker_tests
        return speaker_tests.on(sid)
    except Exception:
        return False


async def _start(app: Any) -> None:
    app["timers_task"] = asyncio.ensure_future(_loop(app))


async def _stop(app: Any) -> None:
    task = app.get("timers_task")
    if task:
        task.cancel()


# ── who and which household ──────────────────────────────────────────────────────────────────

def household_for_agent(app: Any, definition: Mapping[str, Any]) -> str:
    """The household an agent's timers belong to ("" when it is not in one: then they are its person's)."""
    fast = app.get("fast_home")
    try:
        if fast is not None:
            return fast.household(definition) or ""
        from gateway import fast_home_api
        return fast_home_api.household_of(app["timers"].env, definition) or ""
    except Exception:
        return ""


def owner_of(definition: Mapping[str, Any]) -> str:
    try:
        from gateway import speaker_say
        return speaker_say.owner_of(definition) or ""
    except Exception:
        return ""


async def at_speaker(app: Any, agent: str, definition: Mapping[str, Any], words: str, device: str,
                     who: str = "", lang: str = "en") -> Result:
    """voice_converse: a timer command (or "stop" while one rings), done and answered; else ``Result()``."""
    svc: Optional[Timers] = app.get("timers")
    if svc is None or not uses_timers(definition) or not svc.worth_a_look(words, f"speaker:{device}"):
        return Result()
    try:
        hid = await asyncio.to_thread(household_for_agent, app, definition)
        whose = who or ("" if hid else owner_of(definition))        # 7 Dec review: no household: its person's
        out = svc.handle(words, context=f"speaker:{device}", household=hid, who=whose,
                         where=device if _DEVICE.match(device or "") else "", agent=agent, lang=lang)
    except Exception as e:
        logger.warning("timers: failed at the speaker (%s)", type(e).__name__)
        return Result()
    if out.handled:
        fast = app.get("fast_home")
        if fast is not None and not out.ask:
            fast.queue_post(agent, words, out.reply, who, by="logos")      # posted in the agent's chat, like a quick command
    return out


def stop_at_speaker(app: Any, device: str, how: str = "stop word") -> Result:
    """Woken by "Stop" (the wake word while one rings), or "Hey Home, stop" (``how``: words): the ringing stops.
    Stopped already by the stop word a moment ago (the ringing loop does it at once): "Timer stopped." all the same."""
    svc: Optional[Timers] = app.get("timers")
    if svc is None:
        return Result()
    hit = svc.stop_ringing(how)
    if not hit:
        done, svc.word_stop = svc.word_stop, None
        if done and svc.clock() - done[0] <= WORD_STOP_SAY_S:
            return Result(True, done[1], "timer_stop")
        return Result(True, "", "timer_stop_none")
    return Result(True, tm.said_change("stop", hit, svc.clock(), hit[0].lang), "timer_stop")


async def in_chat(app: Any, agent: str, text: str, chat_id: str, who: str) -> Result:
    """The chat's ``op: try``: a timer command answered before the model."""
    svc: Optional[Timers] = app.get("timers")
    fast = app.get("fast_home")
    if svc is None or not svc.worth_a_look(text, f"chat:{agent}:{str(chat_id)[:120]}"):
        return Result()
    try:
        definition = await asyncio.to_thread(fast.definition, agent) if fast is not None else {}
        if not uses_timers(definition):
            return Result()
        hid = await asyncio.to_thread(household_for_agent, app, definition)
        out = svc.handle(text, context=f"chat:{agent}:{str(chat_id)[:120]}", household=hid,
                         who=who or owner_of(definition), agent=agent)
    except Exception as e:
        logger.warning("timers: failed in the chat (%s)", type(e).__name__)
        return Result()
    if out.handled:
        out.note = NOTE.format(who=f"{who} " if who else "They ", heard=" ".join(text.split())[:200], reply=out.reply)
        logger.info("chat: %s by %s", out.intent, agent)
    return out


# Settings › Permissions (4 Dec): "Timers and alarms" at No access. Asked at each call; nothing is set, listed or changed.
TURNED_OFF_TELL = ("Not done: timers and alarms are turned off for you in Settings › Permissions (Timers). Whoever manages "
                   "Logos can turn them back on there. Your person can still set one themselves: by saying it to the "
                   "speaker, typing it in the chat (\"timer 10 minutes\") or on the Timers card. Say so, and do not try again.")


async def agent_op(app: Any, agent: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    svc: Optional[Timers] = app.get("timers")
    fast = app.get("fast_home")
    if svc is None:
        return {"done": False, "tell": "Timers are not running in Logos just now."}
    definition = await asyncio.to_thread(fast.definition, agent) if fast is not None else {}
    if not uses_timers(definition):
        return {"done": False, "tell": "Timers are switched off for you."}
    from gateway import permission_table
    if permission_table.timers_off(getattr(svc, "env", None) or os.environ, agent):
        logger.info("timers: %s by agent %s refused: turned off in Permissions", str(body.get("action") or "")[:10], agent)
        return {"done": False, "tell": TURNED_OFF_TELL}
    refused = spoken_timer_refusal(agent, str(body.get("action") or ""))
    if refused:
        return refused
    hid = await asyncio.to_thread(household_for_agent, app, definition)
    where = speaking_at(agent)
    out = svc.agent_op(body, agent, hid, owner_of(definition), where=where)
    logger.info("timers: %s by agent %s%s", str(body.get("action") or "")[:10], agent, " (at the speaker)" if where else "")
    return out


# 7 Dec, speaker test "timers_asked_only": "Turn on kitchen to a hundred percent." at the speaker, and the household
# agent set a 5-second "kitchen lights" timer (it rang) instead of the lights. At the speaker an agent sets a timer only
# when the request speaks of one.
_ASKS_TIMER = re.compile(
    r"\b(?:timers?|alarms?|remind(?:er|ers)?|countdown|minutes?|mins?|seconds?|secs?|hours?|hrs?|minuteurs?|rappelle|"
    r"rappels?|r[ée]veils?|alarmes?|secondes?|heures?)\b", re.I)
SPOKEN_TIMER_NO = ("Not done: no timer was asked for in this spoken request, so none was set. Do what was asked with "
                   "the right tool: set_lights for lights, activate_scene for a scene, set_switches for a plug.")


def spoken_timer_refusal(agent: str, action: str) -> Optional[Dict[str, Any]]:
    """``{"done": False, "tell"}`` when ``agent`` sets a timer while answering a spoken request that spoke of none,
    and the speaker test is on; else None."""
    if action != "set":
        return None
    try:
        from gateway import speaker_tests
        words = speaking_words(agent)
        if words is None or not speaker_tests.on("timers_asked_only") or _ASKS_TIMER.search(words):
            return None
    except Exception:
        return None
    logger.info("timers: %s tried to set a timer on a spoken request that asked for none: refused", agent)
    return {"done": False, "tell": SPOKEN_TIMER_NO}


# ── an agent at the speaker (7 Dec) ──────────────────────────────────────────────────────────
# A timer the agent sets with set_timer while it answers someone at the house speaker is one set at that speaker,
# exactly as a quick one is: it is announced on that speaker (TIMER_SPEAKERS), and it rings there whoever set it
# (gateway/timers_api.py _rings_on_speaker: a timer with no speaker rings only while its person's phone is home).
# voice_converse marks the agent as answering at a speaker for the length of its turn.
SPEAKING_S = 120.0
_speaking: Dict[str, Tuple[str, float]] = {}


_speaking_words: Dict[str, str] = {}     # agent -> the spoken request it is answering (7 Dec, speaking_words)


def speaking(agent: str, device: str, on: bool = True, clock: Callable[[], float] = time.monotonic,
             words: str = "") -> None:
    """``agent`` is answering at speaker ``device`` now (``on``), or no longer. ``words``: the request it was asked."""
    if on and _DEVICE.match(device or ""):
        _speaking[agent] = (device, clock() + SPEAKING_S)
        _speaking_words[agent] = str(words or "")[:300]
    elif _speaking.get(agent, ("",))[0] == device or not on:
        _speaking.pop(agent, None)
        _speaking_words.pop(agent, None)


def speaking_at(agent: str, clock: Callable[[], float] = time.monotonic) -> str:
    got = _speaking.get(agent)
    return got[0] if got is not None and clock() < got[1] else ""


def speaking_words(agent: str, clock: Callable[[], float] = time.monotonic) -> Optional[str]:
    """The spoken request ``agent`` is answering at a speaker now, or None when it is not answering one."""
    return _speaking_words.get(agent, "") if speaking_at(agent, clock) else None


# ── an agent that said it set a timer and did not (7 Dec) ─────────────────────────────────────
# gateway/claim_guard.py tells which: ``timer`` (it said one was set, and no set_timer call went through) or
# ``timer_left`` (it told what is on the timers, and no timer tool ran). Logos then does what the agent said it did:
# it sets the timer from the person's own words (tm.parse_loose: the length, and the name after "for"), or reads
# the real timers. When the words hold no length to set, it says so plainly (claim_guard.did_not_set).

async def instead(app: Any, agent: str, definition: Mapping[str, Any], words: str, family: str, said: str, *,
                  device: str = "", who: str = "", lang: str = "en", context: str = "") -> Tuple[str, str]:
    """What Logos says in place of an answer about timers no tool backed, and what it did: (words, how), ``how``
    one of ``set``, ``read``, ``honest``. Never raises."""
    from gateway import claim_guard
    svc: Optional[Timers] = app.get("timers")
    honest = claim_guard.did_not_set(said, lang) if family != "timer_stop" else \
        ("Je n'ai pas annulé de minuteur." if lang == "fr" else "No timer was cancelled.")
    try:
        if svc is None or not uses_timers(definition):
            return honest, "honest"
        hid = await asyncio.to_thread(household_for_agent, app, definition)
        where = device if _DEVICE.match(device or "") else ""
        if family == "timer":
            cmd = tm.parse_loose(words)
            if cmd is None:
                return honest, "honest"
            out = svc.set_command(cmd, words, hid, who, where, agent, lang)
            if out.handled and out.intent in ("timer_set", "alarm_set"):
                return out.reply, "set"
            return (out.reply, "honest") if out.handled else (honest, "honest")
        if family == "timer_stop":                 # 7 Dec: a cancel that found nothing, said done (speaker tests)
            found = svc.store.find(hid, "", who or None)
            lead = "Je n'ai pas annulé de minuteur." if lang == "fr" else "No timer was cancelled."
            return f"{lead} {tm.said_left(found, svc.clock(), lang)}", "read"
        cmd = tm.parse(words)
        label = cmd.label if cmd is not None and cmd.action == "left" else ""
        now = svc.clock()
        found = svc.store.find(hid, label, who or None)
        return tm.said_left(found, now, lang, label), "read"
    except Exception as e:                          # never the speaker's problem
        logger.warning("timers: what an agent claimed was not put right (%s)", type(e).__name__)
        return honest, "honest"


#: Tool names a chat turn's report may hold (the plugin sends the bare names its turn called; nothing else counts).
_CHAT_TOOLS = re.compile(r"^[a-z0-9_]{1,64}$")


async def claim_in_chat(app: Any, agent: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """The agents' logos-fast-home plugin, as a chat reply is finished (``op: timer_claim``, 7 Dec): ``text`` (the
    person's words), ``reply`` (the agent's), ``tools`` (the bare names of the tools its turn called). When the reply
    says a timer was set, or what is left on one, and no timer tool of the turn backs it: ``{"reply": what to send
    instead, "how": set|read|honest}``, and a request record. Otherwise ``{}`` (the reply goes as written)."""
    from gateway import claim_guard, request_record
    words, reply = str(body.get("text") or "")[:300], str(body.get("reply") or "")[:2000]
    tools = [t for t in (body.get("tools") or [])[:50] if isinstance(t, str) and _CHAT_TOOLS.match(t)] \
        if isinstance(body.get("tools"), list) else []
    if not words.strip() or not reply.strip() or not claim_guard.enabled():
        return {}
    seen = claim_guard.Seen()
    seen.asked, seen.complete = words, True
    for t in tools:
        seen.see(t)
    family = claim_guard.first_unbacked(claim_guard.timer_claims(reply, words), seen)
    if not family:
        return {}
    fast = app.get("fast_home")
    definition = await asyncio.to_thread(fast.definition, agent) if fast is not None else {}
    lang = tm.lang_of(tm.normalise(words))
    instead_words, how = await instead(app, agent, definition, words, family, reply, who=owner_of(definition), lang=lang)
    request_record.keep(app, request_record.chat_claim_record(agent=agent, at=time.time(), done=how in ("set", "read"),
                                                              tools=len(tools)))
    logger.info("chat: %s said %s with no timer tool in the turn (%d tool calls): Logos %s", agent,
                {"timer": "a timer was set", "timer_stop": "a timer was cancelled"}.get(family, "what is left on the timers"),
                len(tools),
                {"set": "set it itself", "read": "read the real timers"}.get(how, "said it was not set"))
    return {"reply": instead_words, "how": how, "family": family}


# ── HTTP, for people ─────────────────────────────────────────────────────────────────────────

async def _person(request: Any) -> Tuple[Timers, str, Dict[str, str]]:
    from aiohttp import web
    from gateway.dashboard_api import _user
    user = _user(request)
    if not user["id"]:
        raise web.HTTPUnauthorized()
    svc: Timers = request.app["timers"]
    hid = ""
    try:
        from gateway import agent_chat, fast_home_api
        rt = agent_chat.runtime_of(request.app.get("sandbox_backend"))
        hid = (await asyncio.to_thread(fast_home_api.person_household, rt, svc.env, user["username"]))[0] or ""
    except Exception:
        hid = ""
    return svc, hid, user


async def listing_for(request: Any) -> Dict[str, Any]:
    """The Timers widget's numbers (gateway/widgets.py) and GET /api/v2/timers."""
    svc, hid, user = await _person(request)
    out = svc.listing(hid, user["username"])
    n = len(out["timers"])
    ringing = sum(1 for t in out["timers"] if t["state"] == tm.RINGING)
    return {"state": "needs" if ringing else "ok", **out, "at": out["now"],
            "summary": f"{ringing} ringing" if ringing else (f"{n} running" if n else "")}


async def handle_list(request: Any) -> Any:
    from aiohttp import web
    return web.json_response(await listing_for(request))


async def handle_new(request: Any) -> Any:
    from aiohttp import web
    svc, hid, user = await _person(request)
    try:
        body = await request.json()
        secs = body.get("seconds")
        if not isinstance(secs, (int, float)) or isinstance(secs, bool):
            secs = tm.parse_duration(str(body.get("duration") or ""))
        label = str(body.get("label") or "")[:40]
    except (ValueError, AttributeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not secs or not tm.MIN_S <= int(secs) <= tm.MAX_S:
        return web.json_response({"error": "bad_length", "message": "A timer is between a second and a day."}, status=400)
    try:
        svc.start(int(secs), label, hid, user["username"])
    except ValueError:
        return web.json_response({"error": "too_many", "message": "That's too many timers at once."}, status=409)
    logger.info("timers: one set on Home")
    return web.json_response(await listing_for(request))


async def handle_op(request: Any) -> Any:
    from aiohttp import web
    svc, hid, user = await _person(request)
    tid, op = request.match_info["id"], request.match_info["op"]
    if op not in ("pause", "resume", "cancel", "stop", "add"):
        raise web.HTTPNotFound()
    if svc.mine(tid, hid, user["username"]) is None:
        raise web.HTTPNotFound()
    secs = 0
    if op == "add":
        try:
            secs = int((await request.json()).get("seconds") or 0)
        except (ValueError, AttributeError, TypeError):
            secs = 0
        if not 1 <= secs <= 3600:
            return web.json_response({"error": "bad_request"}, status=400)
    got = svc.change(tid, op, secs)
    if got is None:
        return web.json_response({**(await listing_for(request)), "message": "That timer has changed already."}, status=409)
    return web.json_response(await listing_for(request))


async def handle_alert_stop(request: Any) -> Any:
    """POST /api/v2/timers/{id}/stop-from-alert {"word"}: the tap on a ringing timer's phone alert (sw.js). The
    service worker cannot send the page's CSRF token, so the alert's own word stands in for it: this ring's, sent
    only inside the encrypted push to that person's phones. Still a timer the signed-in person may stop on Home
    (their own or their household's), only while it rings, and only Stop."""
    import hmac
    from aiohttp import web
    svc, hid, user = await _person(request)
    tid = request.match_info["id"]
    try:
        word = str((await request.json()).get("word") or "")
    except (ValueError, AttributeError, TypeError):
        word = ""
    want = svc.__dict__.get("alert_words", {}).get(tid) or ""
    if not word or not want or not hmac.compare_digest(word.encode(), want.encode()):
        return web.json_response({"error": "forbidden"}, status=403)
    t = svc.mine(tid, hid, user["username"])
    if t is None:
        raise web.HTTPNotFound()
    svc.__dict__["alert_words"].pop(tid, None)
    # Only what the alert was about: a timer that rings. One given more time since (the alert may still be on a
    # phone the take-back did not reach) is left running.
    if t.state != tm.RINGING or svc.change(tid, "stop", 0) is None:
        return web.json_response({"stopped": False}, status=409)
    return web.json_response({"stopped": True})


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    if "timers" not in app:
        app["timers"] = Timers(os.environ)
    app.router.add_get(PATH, handle_list)
    app.router.add_post(PATH, require_csrf(handle_new))
    app.router.add_post(PATH + "/{id}/stop-from-alert", handle_alert_stop)       # before {op}: its own check, no CSRF
    app.router.add_post(PATH + "/{id}/{op}", require_csrf(handle_op))
    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
