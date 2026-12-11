"""Music for the agents (10 Dec: "play" at the speaker reached the household agent, which had no way to play
anything and offered a scene instead).

The fixed words at the speaker ("play some jazz", "pause", "next": gateway/speaker_music.py) are done by Logos
without the agent. Anything they miss, and any chat, reaches an agent: this gives it one tool, ``music``, in the
plugin every agent already has (logos-fast-home), on the one path that plugin reaches::

    POST /api/v2/fast-home  {agent, token, op: "music", action, what?, kind?, by?, whose?, level?}
        action: now | play | pause | resume | next | previous | volume | speakers
        ->  {"done", "said", "tell", ...}

It does what the speaker's own words do, through the same functions, for the same people: the Spotify accounts
connected in the agent's household (a person's own agent: that person's account first), on the household's music
speaker (Settings › Spotify). Rules, all enforced here:

* **Nothing of a login** is in an answer: account names as shown in Logos (first names), titles, speaker names.
* **Whose Spotify**: the person named (``whose``), else the agent's own person, else the only account connected,
  else the one that plays or is paused now; otherwise nothing plays and the agent is told to ask whose.
* **The speaker is not chosen here**: ``speakers`` lists what Spotify offers and which one is the household's; the
  choice stays in Settings › Spotify (and a person's own agent's ``spotify_setup``).
* Never logged: what was asked for or played, only the action.

Standard library only at the top.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, List, Mapping, Optional

logger = logging.getLogger(__name__)

ACTIONS = ("now", "play", "pause", "resume", "next", "previous", "volume", "speakers")
#: The tool's ``kind`` -> speaker_music.Ask.form
KINDS = {"": "", "any": "any", "song": "track", "track": "track", "album": "album", "artist": "artist",
         "playlist": "playlist", "my_playlist": "mine", "liked": "liked"}
CONTROL = {"pause": "music_pause", "resume": "music_resume", "next": "music_next", "previous": "music_previous"}
PAGE = "Settings › Spotify"
MAX_WORDS = 120


def _no(tell: str, **more: Any) -> dict:
    return {"done": False, "said": "", "tell": tell, **more}


def _names(people: List[Any]) -> str:
    names = [p.name for p in people]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def act(runtime: Any, agent: str, definition: Mapping[str, Any], body: Mapping[str, Any], http: Any = None) -> dict:
    """Blocking: one action for ``agent``. The agent's arguments are never trusted: the people are its household's,
    worked out here."""
    from gateway import agent_prefs, speaker_music as sm, spotify
    env = getattr(runtime, "env", None) or os.environ
    action = str(body.get("action") or "now")
    if action not in ACTIONS:
        return _no("action is one of: " + ", ".join(ACTIONS) + ".")
    if not spotify.app_id(env):
        return _no(f"Spotify is not set up on this Logos yet. Anyone here can add it in {PAGE}.")
    hid, everyone = sm.household(runtime, agent, definition)
    people = [p for p in everyone if spotify.connected(env, p.username) and not spotify.stale(env, p.username)]
    if not people:
        return _no(f"Nobody in this household has connected their Spotify. Each person does that in {PAGE}.")
    chosen = spotify.player(env, hid)
    speaker = str(chosen.get("name") or "")
    own = agent_prefs.person_of(definition) if (definition or {}).get("role") != "household" else None
    mine = next((p for p in people if p.username == own), None)

    def now_of() -> tuple:
        acc, now = sm._playing(env, people, chosen, http, True)
        who = next((p for p in people if acc is not None and p.username == acc.username), None)
        return who, now

    if action == "now":
        who, now = now_of()
        out = {"done": True, "said": "", "speaker": speaker, "connected": [p.name for p in people]}
        if who is None or not now.get("title"):
            return {**out, "playing": False, "tell": "Nothing is playing or paused on a Spotify account connected "
                                                     "here." + ("" if speaker else f" No speaker is chosen for music: "
                                                                                   f"that is in {PAGE}.")}
        return {**out, "playing": bool(now.get("playing")), "paused": not now.get("playing"),
                "title": str(now.get("title") or ""), "by": str(now.get("by") or ""),
                "on": str(now.get("device") or ""), "whose": who.name,
                "tell": "Say what plays in a few words. It is paused, not playing." if not now.get("playing")
                        else "Say what plays in a few words."}
    if action == "speakers":
        first = mine or people[0]
        try:
            devices = spotify.Account(env, first.username, http or spotify._http).devices()
        except Exception as e:
            logger.info("agent music: the speakers could not be read (%s)", type(e).__name__)
            return _no("Spotify did not answer. Try again in a moment.")
        rows = [{"name": str(d.get("name") or ""), "type": str(d.get("type") or ""),
                 "chosen": spotify._plain(d.get("name")) == spotify._plain(speaker)} for d in devices]
        tell = (f"Music plays on {speaker}." if speaker else "No speaker is chosen for music.") + \
               f" The speaker is chosen in {PAGE}, not here. A speaker Spotify does not list is asleep: Logos " \
               "wakes it itself (through Home Assistant) when asked to play."
        if speaker and not any(r["chosen"] for r in rows):
            tell = f"{speaker} is the speaker for music, and Spotify does not list it now: it is asleep. " \
                   f"Playing wakes it by itself; do not ask anyone to start a song on it. {tell}"
        return {"done": True, "said": "", "speakers": rows, "speaker": speaker, "tell": tell}
    if action in CONTROL:
        got = sm.control(env, hid, people, CONTROL[action], "en", None, http)
        if not got.handled:
            return _no("Nothing is playing or paused on a Spotify account connected here, so there was nothing to "
                       f"{action}. To start music use action play.")
        if got.intent in ("music_failed", "music_premium", "music_sign_in"):
            return _no("Not done. Say this: " + (got.reply or "Spotify did not do that."))
        logger.info("agent %s: music %s", agent, action)
        return {"done": True, "said": got.reply or "", "tell": "Done. Say so in a few words, nothing more."}
    if action == "volume":
        try:
            level = int(body.get("level"))
        except (TypeError, ValueError):
            return _no("level is a number from 0 to 100.")
        if not 0 <= level <= 100:
            return _no("level is a number from 0 to 100.")
        got = sm.control(env, hid, people, "volume_set", "en", level, http)
        if got.intent != "music_volume":
            return _no("Not done. " + (got.reply or "Nothing is playing, so there is no music volume to change."))
        logger.info("agent %s: music volume", agent)
        return {"done": True, "said": got.reply or "", "tell": "Done. Say so in a few words, nothing more."}
    # play
    if not speaker:
        return _no(f"No speaker is chosen for music yet, so nothing can play. Someone who has connected Spotify "
                   f"chooses it in {PAGE}.")
    kind = str(body.get("kind") or "").strip().lower()
    if kind not in KINDS:
        return _no("kind is one of: " + ", ".join(k for k in KINDS if k) + ".")
    what = " ".join(str(body.get("what") or "").split())[:MAX_WORDS]
    form = KINDS[kind]
    if not what and form not in ("liked", "any"):
        form = "any"
    whose = " ".join(str(body.get("whose") or "").split())[:60]
    person: Optional[Any] = None
    if whose:
        person = sm.named(whose, people)
        if person is None:
            known = sm.named(whose, everyone)
            return _no(f"{known.name} has not connected their Spotify ({PAGE})." if known else
                       f"Nobody of that name has connected Spotify here. Connected: {_names(people)}.")
    elif mine is not None:
        person = mine
    elif len(people) == 1:
        person = people[0]
    else:
        person, _now = now_of()
    if person is None:
        return _no(f"More than one Spotify is connected here ({_names(people)}) and you did not say whose. Ask "
                   "them whose Spotify to use, then call this again with whose.", ask=True)
    ask = sm.Ask("play", what=what.lower(), form=form, by=" ".join(str(body.get("by") or "").split())[:MAX_WORDS].lower())
    got = sm.play(env, ask, person, chosen, len(people) > 1, "en", http)
    if got.intent != "music_play":
        return _no("Not played. Say this: " + (got.reply or "Spotify did not play that."))
    logger.info("agent %s: music play", agent)
    return {"done": True, "said": got.reply, "whose": person.name, "speaker": speaker,
            "tell": "It is playing. Say this in a few words, nothing more."}


async def agent_op(app: Any, agent: str, body: Mapping[str, Any]) -> dict:
    """The plugin's ``op: music`` (gateway/fast_home_api.py handle_agent, which has checked the agent's token)."""
    from gateway import agent_chat
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is None:
        return _no("Logos could not do that just now.")
    try:
        definition = await asyncio.to_thread(runtime.load, agent)
        out = await asyncio.to_thread(act, runtime, agent, definition or {}, body)
    except Exception as e:
        logger.warning("agent music: not done (%s)", type(e).__name__)
        return _no("Logos could not do that just now. Say so.")
    if out.get("done") and str(body.get("action") or "") in ("play", "pause", "resume", "next", "previous"):
        try:                                             # the Music widget on Home shows it at once
            from gateway import spotify_api
            spotify_api._now_kept.clear()
        except Exception:
            pass
    return out
