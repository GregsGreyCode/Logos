"""The everyday things Home Assistant's own local intents answered at once, answered by Logos (3 Dec).

With "Prefer handling commands locally" off in Home Assistant, every speaker request comes to Logos
(gateway/voice_converse.py). Timers (gateway/timers_api.py) and lights (gateway/fast_home_api.py) were already
answered without the model; this is the rest, so they do not start taking the model's seven seconds:

- **the time and the date**: "what time is it", "what's the date today", "what day is it tomorrow", "quelle heure
  est-il", "on est quel jour". From the agent's time zone (its definition's ``timezone``, as its scheduled jobs and the
  speaker's quiet hours use), in the language it answers in: "It's 7:42.", "It's Wednesday the 3rd of December.",
  "Il est 19 h 42.", "On est le mercredi 3 décembre.";
- **the speaker's volume**: "volume up", "louder", "quieter", "set the volume to 40", "mute", "unmute", "monte le son",
  "volume à 40". On the speaker that heard it: its ``media_player`` in Home Assistant (below);
- **what the speaker is playing** (4 Dec): "pause", "pause the music", "resume", "next", "skip this song", "previous
  track", "stop the music", "mets en pause", "chanson suivante", "arrête la musique". On the speaker that heard it,
  and only what its media player says it can do: a speaker that cannot skip says so. Done without a word (the music
  is the answer); said only when there is nothing to do it to ("Nothing is playing.");
- **"stop", "never mind", "cancel"** with nothing ringing (a ringing timer is stopped before this): with something
  playing on that speaker it stops that; with nothing playing the turn ends without a word, the microphone closed.

Only the whole request: the words must be one of these and nothing more (politeness and the agent's name aside).
"What time is my dentist appointment", "what day is the bin collection", "turn the TV volume up", "stop the music in
the kitchen", "play some jazz", "next week" go to the agent as before.

Which media player: ``SPEAKER_PLAYERS=<device id>:media_player.x, …`` in ~/.config/logos/speaker when set, else the
speaker's ``assist_satellite`` entity (``TIMER_SPEAKERS``, else ``ANNOUNCE_ENTITY``, as a timer rings) with its
Voice PE twin's name: ``assist_satellite.<name>_assist_satellite`` -> ``media_player.<name>_media_player``. Home
Assistant is reached with Logos's own non-admin account (~/.config/logos/home-assistant), for fixed calls on that one
entity only: reading its state, ``media_player.volume_set``, ``media_player.volume_mute`` and, for what it plays,
``media_pause``, ``media_play``, ``media_stop``, ``media_next_track`` and ``media_previous_track``. No agent is
involved, and none names a service or an entity.

Never logged: the words. Only the kind ("time", "date", "volume_up", "music_next", "stop", ...).
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

STEP = 10                      # percent, for "louder" / "quieter"
TIMEOUT_S = 3.0
_PLAYER = re.compile(r"media_player\.[a-z0-9_]+")
_SATELLITE = re.compile(r"assist_satellite\.([a-z0-9_]+?)(?:_assist_satellite)?")


@dataclass
class Ask:
    kind: str                  # time, date, tomorrow, volume_up, volume_down, volume_set, mute, unmute, stop,
                               # music_pause, music_resume, music_next, music_previous, music_stop
    level: Optional[int] = None    # volume_set: 0-100


# ── the words ────────────────────────────────────────────────────────────────────────────────

def _norm(text: Any) -> str:
    from gateway import timers as tm
    s = tm.normalise(text)
    s = re.sub(r"^(?:(?:hey|ok|okay|so|um|uh|er|and|dis|dites|alors|euh|bon)\s+)+", "", s)
    s = re.sub(r"(?:\s+(?:now|right now|today please|maintenant|s il te plait|s il vous plait))+$", "", s)
    return s


_TODAY = r"(?: today| aujourd hui| please)?"
_TIME = re.compile(
    r"^(?:what time is it|what s the time|whats the time|what is the time|what time it is|whats the time please|"
    r"what time is it please|have you got the time|do you have the time|tell me the time|the time|time please|"
    r"quelle heure est il|quelle heure il est|il est quelle heure|quelle heure est ce|quelle heure|l heure|"
    r"tu as l heure|t as l heure|vous avez l heure|c est quelle heure)(?: now| maintenant| exactement)?$")
_DATE = re.compile(
    r"^(?:what day is it|what day is today|whats the day|what is the day|what day of the week is it|"
    r"whats the date|what is the date|what date is it|what is today|whats today|"
    r"whats today s date|what is today s date|whats todays date|what is todays date|tell me the date|the date|"
    r"on est quel jour|quel jour on est|quel jour sommes nous|quel jour est on|quel jour est il|quel jour c est|"
    r"c est quel jour|nous sommes quel jour|quel jour|quelle est la date|quelle date sommes nous|"
    r"on est le combien|quelle est la date d aujourd hui|c est quoi la date|on est quelle date|quelle date on est)"
    + _TODAY + r"$")
_TOMORROW = re.compile(
    r"^(?:what day is (?:it )?tomorrow|what day will it be tomorrow|whats the date tomorrow|"
    r"what is the date tomorrow|whats tomorrow s date|what is tomorrow s date|whats tomorrows date|"
    r"what is tomorrows date|what is tomorrow|whats tomorrow|tomorrow is what day|"
    r"demain c est quel jour|demain on est quel jour|quel jour (?:sommes nous|on est|serons nous|on sera|est on|"
    r"c est|est il) demain|on sera quel jour demain|quel jour demain|quel jour est demain|"
    r"c est quel jour demain|quelle est la date de demain|demain on sera quel jour)$")

# 7 Dec, speaker test "time_and_date" (gateway/speaker_tests.py): "Time?" on its own went to the agent (only "the time"
# and "time please" were here). Short ways to ask, taken while the switch is on.
_TIME_SHORT = re.compile(
    r"^(?:time|time now|the time now|what time|whats the time now|what is the time now|current time|"
    r"the current time|whats the current time|what is the current time|tell me the time please|heure|"
    r"l heure qu il est|quelle heure maintenant|il est quelle heure maintenant)$")
_DATE_SHORT = re.compile(
    r"^(?:date|day|the day|what date|what day|todays date|today s date|date today|the date today|"
    r"what day today|which day is it|which day is today|what s today|la date|quel jour aujourd hui|"
    r"la date d aujourd hui|quelle date)$")

_VOL = r"(?:the |your )?(?:volume|sound)"
_UP = re.compile(
    r"^(?:(?:turn |put )?" + _VOL + r" up|(?:increase|raise|boost) " + _VOL + r"|" + _VOL + r" (?:higher|louder)|"
    r"(?:a bit |a little |a little bit )?louder|speak (?:a bit |a little )?louder|be louder|"
    r"monte (?:le son|le volume)|augmente (?:le son|le volume)|(?:un peu )?plus fort|parle plus fort|"
    r"volume plus fort|plus de volume)(?: a bit| a little| un peu)?$")
_DOWN = re.compile(
    r"^(?:(?:turn |put )?" + _VOL + r" down|(?:decrease|lower|reduce) " + _VOL + r"|" + _VOL + r" (?:lower|quieter)|"
    r"(?:a bit |a little |a little bit )?(?:quieter|softer)|speak (?:a bit |a little )?(?:quieter|softer|more quietly)|"
    r"be quieter|baisse (?:le son|le volume)|diminue (?:le son|le volume)|(?:un peu )?moins fort|parle moins fort|"
    r"volume moins fort|moins de volume)(?: a bit| a little| un peu)?$")
_SET = re.compile(
    r"^(?:(?:set|put|turn|change) " + _VOL + r" (?:to|at)|" + _VOL + r" (?:to|at)?|"
    r"(?:mets|met|regle|passe) (?:le son|le volume) (?:a|au)|(?:le )?volume (?:a|au)?)\s*(?P<n>.+?)"
    r"(?: percent| per cent| pour cent| pourcent| pc)?$")
_MUTE = re.compile(r"^(?:mute|mute (?:yourself|the speaker|the sound|the volume)|silence|"
                   r"coupe le son|mets toi en sourdine|sourdine|mode silencieux)$")
_UNMUTE = re.compile(r"^(?:unmute|unmute (?:yourself|the speaker|the sound|the volume)|sound (?:back )?on|"
                     r"turn (?:the )?sound (?:back )?on|remets le son|remet le son|enleve la sourdine|"
                     r"retire la sourdine)$")
_STOP_WORDS = {"stop", "cancel", "nevermind", "never mind", "forget it", "forget about it", "forget that",
               "nothing", "no nothing", "cancel that", "cancel it", "stop it", "stop that", "that s all", "thats all",
               "laisse tomber", "annule", "annuler", "arrete", "arrete toi", "oublie", "oublie ca", "rien",
               "c est rien", "non rien", "ce n est rien", "stop stop", "never mind then", "no never mind"}

MORE_ELSEWHERE = "basic_music_more_elsewhere"
MORE_MUSIC = (r"^(?:play|play it|play again|play on|play more|play some more|play (?:some )?more music|"
              r"play (?:the )?music again|(?:some )?more music|music again|continue playing|"
              r"(?:put|turn|switch) the music back on|(?:put|turn|switch) the music on again|start the music again|"
              r"joue|rejoue|encore de la musique|remets de la musique)$")      # not "continue", "carry on": may be the agent's
# What the speaker plays. "the music" and its like are optional; a room, a title or anything else is the agent's.
_WHAT = r"(?:the |this |that |my )?(?:music|song|track|tune|radio|playlist|podcast|album|playback|one)"
_QUOI = r"(?:la |le |cette |ce |ma )?(?:musique|chanson|morceau|titre|piste|radio|playlist|lecture)"
_MUSIC = [
    ("music_pause", re.compile(
        r"^(?:pause|pause it|pause (?:" + _WHAT + r")|(?:mets|met|mettre) (?:(?:" + _QUOI + r") )?(?:en|sur) pause|"
        r"pause (?:" + _QUOI + r")|mets pause)$")),
    ("music_resume", re.compile(
        r"^(?:resume|resume it|resume (?:" + _WHAT + r")|unpause|unpause it|unpause (?:" + _WHAT + r")|"
        r"continue (?:" + _WHAT + r")|carry on playing|keep playing|play it again|"
        r"reprends|reprend|reprends (?:" + _QUOI + r")|reprend (?:" + _QUOI + r")|remets (?:" + _QUOI + r")|"
        r"relance (?:" + _QUOI + r")|continue (?:" + _QUOI + r")|enleve la pause)$")),
    # 10 Dec: "play", "more music", "carry on" after a pause went to the agent, which offered a scene. What is paused
    # goes on; with nothing paused it is a request for music (gateway/speaker_music.py), not the agent's.
    ("music_more", re.compile(MORE_MUSIC)),
    ("music_next", re.compile(
        r"^(?:next|skip|skip it|next one|(?:play |skip to )?(?:the )?next (?:song|track|tune|one)|"
        r"skip (?:" + _WHAT + r")|suivant|suivante|(?:la |le |au |a la )?(?:chanson|piste|morceau|titre) suivant(?:e)?|"
        r"passe (?:a |au |a la )?(?:la |le )?(?:chanson |piste |morceau |titre )?suivant(?:e)?|"
        r"(?:passe|saute|zappe) (?:" + _QUOI + r"))$")),
    ("music_previous", re.compile(
        r"^(?:previous|(?:play |go back to |back to )?(?:the )?(?:previous|last) (?:song|track|tune|one)|"
        r"precedent|precedente|(?:la |le |au |a la )?(?:chanson|piste|morceau|titre) precedent(?:e)?|"
        r"(?:reviens|retourne|remets) (?:a |au |a la )?(?:la |le )?(?:chanson |piste |morceau |titre )?precedent(?:e)?)$")),
    ("music_stop", re.compile(
        r"^(?:stop (?:" + _WHAT + r")|stop playing|(?:turn|switch) (?:" + _WHAT + r") off|(?:turn|switch) off (?:" + _WHAT + r")|"
        r"(?:arrete|stoppe|coupe|eteins) (?:" + _QUOI + r"))$")),
]


def _level(words: str) -> Optional[int]:
    from gateway import timers as tm
    toks = words.split()
    if toks and toks[0] in ("a", "au", "to", "at"):
        toks = toks[1:]
    if not toks:
        return None
    got = tm._number(toks, 0)
    if got is None or got[1] != len(toks):
        return None
    n = int(got[0])
    return n if 0 <= n <= 100 and n == got[0] else None


def _test_on(sid: str) -> bool:
    try:
        from gateway import speaker_tests
        return speaker_tests.on(sid)
    except Exception:
        return False


def clock_ask(text: Any) -> Optional[Ask]:
    """The time, the date or tomorrow's day asked in a chat (speaker test ``time_and_date``, 7 Dec), else None."""
    if not _test_on("time_and_date"):
        return None
    ask = match(text)
    return ask if ask is not None and ask.kind in ("time", "date", "tomorrow") else None


def match(text: Any, names: Sequence[str] = ()) -> Optional[Ask]:
    """These words, all of them, as one of the everyday asks; else None (the agent answers). ``names``: the agent's
    spoken names, allowed around a stop ("Home, never mind")."""
    s = _norm(text)
    if not s or len(s.split()) > 10:
        return None
    if _TIME.match(s):
        return Ask("time")
    if _TOMORROW.match(s):
        return Ask("tomorrow")
    if _DATE.match(s):
        return Ask("date")
    if (_TIME_SHORT.match(s) or _DATE_SHORT.match(s)) and _test_on("time_and_date"):
        return Ask("time" if _TIME_SHORT.match(s) else "date")
    if _UP.match(s):
        return Ask("volume_up")
    if _DOWN.match(s):
        return Ask("volume_down")
    if _MUTE.match(s):
        return Ask("mute")
    if _UNMUTE.match(s):
        return Ask("unmute")
    m = _SET.match(s)
    if m:
        n = _level(m["n"])
        if n is not None:
            return Ask("volume_set", n)
    for kind, pattern in _MUSIC:
        if pattern.match(s):
            return Ask(kind)
    named = {w for n in names for w in _norm(n).split()}
    bare = " ".join(w for w in s.split() if w not in named and w not in ("ok", "okay", "oh", "ah", "please", "merci"))
    if bare in _STOP_WORDS:
        return Ask("stop")
    return None


# ── what is said ─────────────────────────────────────────────────────────────────────────────

_DAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December"]
_DAYS_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
_MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
              "novembre", "décembre"]


def _ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def said_time(now: datetime, lang: str = "en") -> str:
    if lang == "fr":
        if now.minute == 0 and now.hour in (0, 12):
            return "Il est minuit." if now.hour == 0 else "Il est midi."
        return f"Il est {now.hour} h." if now.minute == 0 else f"Il est {now.hour} h {now.minute:02d}."
    if now.minute == 0 and now.hour in (0, 12):
        return "It's midnight." if now.hour == 0 else "It's midday."
    h = now.hour % 12 or 12
    return f"It's {h} o'clock." if now.minute == 0 else f"It's {h}:{now.minute:02d}."


def _day(d: datetime, lang: str) -> str:
    if lang == "fr":
        return f"{_DAYS_FR[d.weekday()]} {'1er' if d.day == 1 else d.day} {_MONTHS_FR[d.month - 1]}"
    return f"{_DAYS_EN[d.weekday()]} the {_ordinal(d.day)} of {_MONTHS_EN[d.month - 1]}"


def said_date(now: datetime, lang: str = "en", tomorrow: bool = False) -> str:
    d = now + timedelta(days=1) if tomorrow else now
    if lang == "fr":
        return f"Demain, on sera le {_day(d, lang)}." if tomorrow else f"On est le {_day(d, lang)}."
    return f"Tomorrow is {_day(d, lang)}." if tomorrow else f"It's {_day(d, lang)}."


def said_volume(kind: str, level: Optional[int], lang: str = "en") -> str:
    fr = lang == "fr"
    if kind == "mute":
        return "Son coupé." if fr else "Muted."
    if kind == "unmute":
        return "Le son est remis." if fr else "Sound back on."
    if kind == "volume_up" and level == 100:
        return "C'est déjà au maximum." if fr else "That's as loud as it goes."
    if kind == "volume_down" and level == 0:
        return "C'est déjà au minimum." if fr else "That's as quiet as it goes."
    return f"Volume à {level} %." if fr else f"Volume {level}%."


NOTHING_PLAYING = {"en": "Nothing is playing.", "fr": "Rien n'est en lecture."}
NOTHING_PAUSED = {"en": "Nothing is paused.", "fr": "Rien n'est en pause."}
CANNOT = {"en": "This speaker can't do that.", "fr": "Cette enceinte ne sait pas faire ça."}
CANNOT_SKIP = {"en": "This speaker can't skip tracks.", "fr": "Cette enceinte ne sait pas changer de morceau."}
NO_PLAYER = {"en": "I can't reach this speaker's music.", "fr": "Je n'ai pas accès à la musique de cette enceinte."}
MUSIC_FAILED = {"en": "Sorry, that didn't work.", "fr": "Désolé, ça n'a pas marché."}

NO_SPEAKER = {"en": "I can't change this speaker's volume.", "fr": "Je ne peux pas régler le volume de cette enceinte."}
FAILED = {"en": "Sorry, the volume didn't change.", "fr": "Désolé, le volume n'a pas changé."}


# ── Home Assistant: the speaker's media player ───────────────────────────────────────────────

def player_for(device: str, env: Mapping[str, str]) -> str:
    """The media player of the speaker that heard it, "" when none is known."""
    from gateway import timers_api, tts_host
    try:
        values = tts_host.parse_env((tts_host.config_dir(env) / tts_host.SETTINGS_FILE).read_text())
    except OSError:
        values = {}
    for part in str(values.get("SPEAKER_PLAYERS") or "").split(","):
        dev, _, ent = part.strip().partition(":")
        if dev.strip() == device and _PLAYER.fullmatch(ent.strip()):
            return ent.strip()
    conf = timers_api.speaker_conf(env)
    sat = conf["speakers"].get(device) or conf["entity"]
    m = _SATELLITE.fullmatch(sat or "")
    return f"media_player.{m[1]}_media_player" if m else ""


def _ha(env: Mapping[str, str]) -> Dict[str, str]:
    from gateway import house_host
    return house_host.ha_settings(env)


def _call(ha: Mapping[str, str], method: str, path: str, data: Optional[dict] = None) -> Any:
    req = urllib.request.Request(f"{ha['url']}{path}", method=method,
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": f"Bearer {ha['token']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:        # noqa: S310 - fixed LAN address
        if r.status >= 300:
            raise OSError(f"answer {r.status}")
        body = r.read()
    return json.loads(body) if body else None


def state(entity: str, env: Mapping[str, str]) -> Dict[str, Any]:
    """``{"state", "volume" (0-100 or None), "muted"}`` of the media player. Raises OSError (or HouseError)."""
    got = _call(_ha(env), "GET", f"/api/states/{entity}") or {}
    attrs = got.get("attributes") or {}
    vol = attrs.get("volume_level")
    can = attrs.get("supported_features")
    return {"state": str(got.get("state") or ""),
            "volume": round(float(vol) * 100) if isinstance(vol, (int, float)) else None,
            "muted": bool(attrs.get("is_volume_muted")),
            "can": can if isinstance(can, int) and not isinstance(can, bool) else 0}


def set_volume(entity: str, ask: Ask, env: Mapping[str, str]) -> Optional[int]:
    """Do it; the level it is now (None for mute and unmute). Raises on failure."""
    ha = _ha(env)
    if ask.kind in ("mute", "unmute"):
        _call(ha, "POST", "/api/services/media_player/volume_mute",
              {"entity_id": entity, "is_volume_muted": ask.kind == "mute"})
        return None
    if ask.kind == "volume_set":
        level = int(ask.level or 0)
    else:
        now = state(entity, env)["volume"]
        if now is None:
            raise OSError("no volume")
        level = max(0, min(100, now + (STEP if ask.kind == "volume_up" else -STEP)))
        if level == now:
            return level
    _call(ha, "POST", "/api/services/media_player/volume_set", {"entity_id": entity, "volume_level": level / 100})
    return level


def playing(entity: str, env: Mapping[str, str]) -> bool:
    """Something plays on that speaker (music, a radio): "stop" is then for it, not for nothing."""
    if not entity:
        return False
    try:
        return state(entity, env)["state"] in ("playing", "buffering")
    except Exception:
        return False


# What a media player says it can do (Home Assistant's MediaPlayerEntityFeature bits) and the fixed service for each.
_CAN = {"music_pause": 1, "music_previous": 16, "music_next": 32, "music_stop": 4096, "music_resume": 16384}
_SERVICE = {"music_pause": "media_pause", "music_resume": "media_play", "music_stop": "media_stop",
            "music_next": "media_next_track", "music_previous": "media_previous_track"}
_GOING = ("playing", "buffering")


def music(entity: str, kind: str, env: Mapping[str, str], lang: str = "en") -> Tuple[str, str]:
    """Do it to what that speaker plays. (the reply, the intent): the reply is "" when it was done (the music is the
    answer) and words when there was nothing to do it to, or the speaker cannot. Raises when Home Assistant fails."""
    got = state(entity, env)
    going, paused, can = got["state"] in _GOING, got["state"] == "paused", got["can"]
    if kind == "music_resume":
        if going:
            return "", "basic_music_resume"              # already playing: nothing to say or do
        if not paused:
            return NOTHING_PAUSED[lang], "basic_music_nothing"
    elif kind == "music_pause" and paused:
        return "", "basic_music_pause"
    elif not going and not (paused and kind in ("music_next", "music_previous", "music_stop")):
        return NOTHING_PLAYING[lang], "basic_music_nothing"
    if kind == "music_stop" and not can & _CAN["music_stop"] and can & _CAN["music_pause"]:
        kind = "music_pause"                             # a speaker with no stop of its own: pausing is the stop
    elif kind == "music_pause" and not can & _CAN["music_pause"] and can & _CAN["music_stop"]:
        kind = "music_stop"
    if not can & _CAN[kind]:
        return (CANNOT_SKIP if kind in ("music_next", "music_previous") else CANNOT)[lang], "basic_music_cannot"
    _call(_ha(env), "POST", f"/api/services/media_player/{_SERVICE[kind]}", {"entity_id": entity})
    return "", f"basic_{kind}"


# ── answering ────────────────────────────────────────────────────────────────────────────────

def now_for(definition: Mapping[str, Any]) -> datetime:
    from gateway import speaker_say
    return speaker_say.now_for(definition)


def answer(ask: Ask, definition: Mapping[str, Any], device: str, lang: str = "en",
           env: Optional[Mapping[str, str]] = None, now: Optional[datetime] = None) -> Tuple[bool, str, str]:
    """Blocking. (handled, the reply, the intent for the log). Not handled: the agent answers instead."""
    env = os.environ if env is None else env
    lang = "fr" if lang == "fr" else "en"
    if ask.kind == "time":
        return True, said_time(now or now_for(definition), lang), "basic_time"
    if ask.kind in ("date", "tomorrow"):
        return True, said_date(now or now_for(definition), lang, ask.kind == "tomorrow"), f"basic_{ask.kind}"
    if ask.kind == "stop":
        entity = player_for(device, env)
        if not playing(entity, env):
            return True, "", "basic_stop"
        try:                                              # something plays there: "stop" is for it
            said, intent = music(entity, "music_stop", env, lang)
        except Exception as e:
            logger.warning("speaker basics: what plays did not stop (%s)", type(e).__name__)
            return False, "", ""                          # the agent answers, as before
        return (True, "", intent) if not said else (False, "", "")
    entity = player_for(device, env)
    if ask.kind == "music_more":
        try:
            waiting = bool(entity) and state(entity, env)["state"] in _GOING + ("paused",)
            said, intent = music(entity, "music_resume", env, lang) if waiting else ("", "")
        except Exception as e:
            logger.warning("speaker basics: what plays did not go on (%s)", type(e).__name__)
            waiting = False
        if not waiting or said:
            return False, "", MORE_ELSEWHERE              # nothing paused there: Spotify's, else a request for music
        return True, "", intent
    if ask.kind.startswith("music_"):
        if not entity:
            return True, NO_PLAYER[lang], "basic_music_unknown"
        try:
            said, intent = music(entity, ask.kind, env, lang)
        except Exception as e:
            logger.warning("speaker basics: what plays did not change (%s)", type(e).__name__)
            return True, MUSIC_FAILED[lang], "basic_music_failed"
        return True, said, intent
    if not entity:
        return True, NO_SPEAKER[lang], "basic_volume_unknown"
    try:
        level = set_volume(entity, ask, env)
    except Exception as e:
        logger.warning("speaker basics: the volume did not change (%s)", type(e).__name__)
        return True, FAILED[lang], "basic_volume_failed"
    return True, said_volume(ask.kind, level, lang), f"basic_{ask.kind}"
