"""Music asked for at the house speaker, played from a person's own Spotify (8 Dec; docs/music.md).

"Play some jazz", "play Kind of Blue by Miles Davis", "play my playlist Sunday", "play my liked songs", "mets du
jazz", "joue l'album Random Access Memories": Logos finds it on Spotify and starts it on the household's chosen
Spotify Connect speaker (Settings › Spotify), without the model. Then "pause", "next", "stop", "turn the music
up", "what's playing" are for that music too. Spotify itself is gateway/spotify.py.

**Whose Spotify.** Each person connects their own account. Which one plays:

1. the one named: "… on Béré's Spotify", "… sur le Spotify de Greg" (someone of this household, connected);
2. else the speaker's, told from their voice (gateway/voice_id.py), when theirs is connected;
3. else, the voice not recognised: the only account connected here, or, with several, the question "Whose
   Spotify: Greg's or Béré's?", and the answer is listened for.

A recognised person whose own account is not connected is told so; nobody else's is used unasked. With more than
one account connected here the answer always says whose it is: "Playing Kind of Blue by Miles Davis, on Greg's
Spotify."

Pause, next, previous, stop and the music's volume need no name: they go to whichever connected account is
playing on that speaker. Never logged: what was asked for or played, only the kind ("music_play", "music_whose").
"""
from __future__ import annotations

import difflib
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from gateway import echo_wake, spotify

logger = logging.getLogger(__name__)

ASK_KEEP_S = 30.0            # "Whose Spotify?": the answer is expected within this
VOLUME_STEP = 10


@dataclass
class Ask:
    kind: str                # play, whats_playing, volume_up, volume_down, volume_set
    what: str = ""           # play: the words to look for, as said
    form: str = ""           # play: "", track, album, artist, playlist, mine, liked, any (nothing named)
    by: str = ""             # play: the artist named
    whose: str = ""          # play: the person named ("my" is ""), as said
    level: Optional[int] = None


@dataclass
class Result:
    handled: bool = False
    reply: str = ""
    intent: str = ""
    ask: bool = False        # the reply is a question: the answer is listened for


# ── the words ────────────────────────────────────────────────────────────────────────────────

def _norm(text: Any) -> str:
    from gateway import speaker_basics
    return speaker_basics._norm(text)


_VERB = re.compile(
    r"^(?:(?P<strong>play me|play us|play|listen to|i want to hear|i want to listen to|i d like to hear|"
    r"i would like to hear|i d like to listen to|can we listen to|let s listen to|"
    r"joue moi|joue nous|joue|fais jouer|je veux ecouter|j aimerais ecouter|je voudrais ecouter|fais moi ecouter|"
    r"on ecoute)|(?P<weak>put on|stick on|mets moi|mets nous|mets|lance|passe moi|passe)) (?P<rest>.+)$")
# Not music, or not Spotify's: the agent answers as before.
_NOT = re.compile(
    r"\b(?:game|games|chess|quiz|jeu|jeux|radio|news|podcast|podcasts|video|videos|film|films|movie|movies|youtube|"
    r"netflix|tv|television|telly|tele|light|lights|lamp|heating|timer|alarm|list|lumiere|lumieres|lampe|chauffage|"
    r"volet|volets|liste|minuteur|alarme|reveil|infos|journal)\b")
_ROOM = re.compile(r" (?:in|dans) (?:the |la |le |l )")
_WHOSE = [
    re.compile(r"^(?P<x>.+?) (?:on|from|with|using|off) (?:(?P<my>my)|(?P<who>[a-z]+)(?: s)?) (?:spotify|account|spotify account)$"),
    re.compile(r"^(?P<x>.+?) (?:sur|avec|depuis) (?:(?P<my>mon) (?:spotify|compte)(?: spotify)?|"
               r"(?:le )?(?:spotify|compte)(?: spotify)? (?:de |d )(?P<who>[a-z]+))$"),
]
_PLACE = re.compile(r"^(?P<x>.+?) (?:on spotify|from spotify|sur spotify|on the echo(?: studio)?|sur l echo(?: studio)?|"
                    r"on the (?:big |main )?speaker|sur l enceinte|sur la grosse enceinte)$")
def _more() -> str:
    from gateway import speaker_basics
    return speaker_basics.MORE_MUSIC


_MORE = re.compile(_more())
_SPOTIFY_ONLY = re.compile(r"^(?:spotify|some spotify|my spotify|mon spotify)$")
_ANY = re.compile(r"^(?:music|some music|more music|some more music|more|some more|a bit of music|something|anything|a song|some songs|songs|some tunes|tunes|"
                  r"the music|de la musique|la musique|un peu de musique|quelque chose|une chanson|des chansons)$")
_LIKED = re.compile(r"^(?:my liked songs|my likes|liked songs|my favourites|my favorites|my favourite songs|"
                    r"my favorite songs|my music|my songs|mes titres likes|mes titres aimes|mes favoris|ma musique|"
                    r"mes chansons|mes titres|mes coups de coeur)$")
_FORMS = [
    ("mine", re.compile(r"^(?:my playlist|ma playlist) (?P<x>.+)$")),
    ("mine", re.compile(r"^my (?P<x>.+) playlist$")),
    ("playlist", re.compile(r"^(?:the playlist|playlist|a playlist of|la playlist|une playlist de|une playlist) (?P<x>.+)$")),
    ("playlist", re.compile(r"^the (?P<x>.+) playlist$")),
    ("album", re.compile(r"^(?:the album|album|l album) (?P<x>.+)$")),
    ("track", re.compile(r"^(?:the song|the track|song|track|la chanson|le morceau|le titre) (?P<x>.+)$")),
    ("artist", re.compile(r"^(?:something by|anything by|music by|songs by|some songs by|the artist|the band|"
                          r"something from|quelque chose de|quelque chose d|des chansons de|l artiste|le groupe) (?P<x>.+)$")),
]
_PARTITIVE = re.compile(r"^(?:some|a bit of|a little|du|de la|de l|des|un peu de|un peu d) (?P<x>.+)$")
_BY = re.compile(r"^(?P<x>.+?) (?:by|de|d|par) (?P<y>.+)$")
_BY_EN = re.compile(r"^(?P<x>.+?) by (?P<y>.+)$")

_WHATS = re.compile(
    r"^(?:whats playing|what is playing|whats this song|what is this song|what song is this|what song is that|"
    r"whats this track|what track is this|whats this music|what music is this|who is this|whos this|who sings this|"
    r"whats this|c est quoi cette chanson|c est quoi ce morceau|c est quoi cette musique|qu est ce qui passe|"
    r"qu est ce qu on ecoute|quelle est cette chanson|c est qui qui chante|c est quoi ca)$")
_VOL_UP = re.compile(r"^(?:turn the music up|turn up the music|music up|music louder|the music louder|"
                     r"make the music louder|monte la musique|la musique plus fort|musique plus fort)$")
_VOL_DOWN = re.compile(r"^(?:turn the music down|turn down the music|music down|music quieter|the music quieter|"
                       r"make the music quieter|baisse la musique|la musique moins fort|musique moins fort)$")
_VOL_SET = re.compile(r"^(?:(?:set )?(?:the )?music volume (?:to |at )?|(?:set |turn )?the music (?:to |at )|"
                      r"(?:mets |regle )?(?:le volume de )?la musique (?:a |sur ))(?P<n>\d{1,3})(?: percent| pour cent)?$")


def match(text: Any) -> Optional[Ask]:
    """The request, when it is one of these and nothing more; None: the agent answers."""
    s = _norm(text)
    if not s:
        return None
    if _WHATS.match(s):
        return Ask("whats_playing")
    if _VOL_UP.match(s):
        return Ask("volume_up")
    if _VOL_DOWN.match(s):
        return Ask("volume_down")
    m = _VOL_SET.match(s)
    if m and int(m["n"]) <= 100:
        return Ask("volume_set", level=int(m["n"]))
    if _MORE.match(s):                                   # 10 Dec: "play", "more music" with nothing paused
        return Ask("play", form="any")
    m = _VERB.match(s)
    if not m:
        return None
    rest, weak, sure = m["rest"], bool(m["weak"]), False
    whose = ""
    for _ in range(2):                                   # "… on Spotify on my account" either way round
        for pat in _WHOSE:
            w = pat.match(rest)
            if w:
                rest, whose, sure = w["x"], ("" if w["my"] else w["who"]), True
        p = _PLACE.match(rest)
        if p:
            rest, sure = p["x"], True
    if _SPOTIFY_ONLY.match(rest):
        return Ask("play", form="any", whose=whose)
    if _NOT.search(rest) and not _ANY.match(rest) or _ROOM.search(" " + rest):
        return None
    if _ANY.match(rest):
        return Ask("play", form="any", whose=whose)
    if _LIKED.match(rest):
        return Ask("play", form="liked", whose=whose)
    form = ""
    for f, pat in _FORMS:
        k = pat.match(rest)
        if k:
            form, rest, sure = f, k["x"], True
            break
    if not form:
        k = _PARTITIVE.match(rest)
        if k:
            rest, sure = k["x"], True
    by = ""
    if form in ("", "track", "album"):
        k = (_BY if form else _BY_EN).match(rest)       # "X de Y" only for a named song or album ("Clair de lune")
        if k:
            rest, by, sure = k["x"], k["y"], True
    if weak and not sure:                                # "put on the …", "mets le …": not known to be music
        return None
    if not rest.strip() or len(rest) > 120:
        return None
    return Ask("play", what=rest.strip(), form=form, by=by.strip(), whose=whose)


# ── whose Spotify ────────────────────────────────────────────────────────────────────────────

@dataclass
class Person:
    username: str
    name: str                # as shown and said: "Greg"


def _close(heard: str, name: str) -> float:
    a, b = _norm(heard), _norm(name)
    if not a or not b:
        return 0.0
    if a == b or a == b.split()[0]:
        return 1.0
    return max(difflib.SequenceMatcher(None, a, b).ratio(), difflib.SequenceMatcher(None, a, b.split()[0]).ratio())


def named(heard: str, people: Sequence[Person], floor: float = 0.6) -> Optional[Person]:
    """The person a heard name means (speech to text spells names its own way), None when none is close enough
    or two are as close."""
    scored = sorted(((max(_close(heard, p.name), _close(heard, p.username)), p) for p in people),
                    key=lambda t: t[0], reverse=True)
    if not scored or scored[0][0] < floor:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.08:
        return None
    return scored[0][1]


def possessive(name: str, lang: str) -> str:
    if lang == "fr":
        return f"le Spotify {'d’' if name[:1].lower() in 'aeiouyhéèê' else 'de '}{name}"
    return f"{name}’ Spotify" if name.endswith(("s", "S")) else f"{name}’s Spotify"


def _either(people: Sequence[Person], lang: str) -> str:
    names = [p.name for p in people]
    if lang == "fr":
        which = " ou ".join([", ".join(f"celui {'d’' if n[:1].lower() in 'aeiouyhéèê' else 'de '}{n}" for n in names[:-1]),
                             f"celui {'d’' if names[-1][:1].lower() in 'aeiouyhéèê' else 'de '}{names[-1]}"])
        return f"Quel Spotify : {which} ?"
    which = " or ".join([", ".join(n + ("’" if n.endswith("s") else "’s") for n in names[:-1]),
                         names[-1] + ("’" if names[-1].endswith("s") else "’s")])
    return f"Whose Spotify: {which}?"


SAID = {
    "not_set_up": {"en": "Spotify isn't set up in Logos yet: that's in Settings, Spotify.",
                   "fr": "Spotify n'est pas encore configuré dans Logos : c'est dans Réglages, Spotify."},
    "nobody": {"en": "Nobody here has connected their Spotify yet: that's in Settings, Spotify.",
               "fr": "Personne ici n'a encore connecté son Spotify : c'est dans Réglages, Spotify."},
    "yours_missing": {"en": "Your Spotify isn't connected, {name}: that's in Settings, Spotify.",
                      "fr": "Ton Spotify n'est pas connecté, {name} : c'est dans Réglages, Spotify."},
    "theirs_missing": {"en": "I don't know a Spotify under that name here.",
                       "fr": "Je ne connais pas de Spotify à ce nom ici."},
    "no_speaker": {"en": "No speaker is chosen for music yet: that's in Settings, Spotify.",
                   "fr": "Aucune enceinte n'est choisie pour la musique : c'est dans Réglages, Spotify."},
    "speaker_away": {"en": "Spotify can't see the {device} right now. Start any song on it from the Spotify app once, "
                           "then ask again.",
                     "fr": "Spotify ne voit pas {device} pour l'instant. Lance une chanson dessus depuis l'appli Spotify, "
                           "puis redemande."},
    "speaker_away_tried": {"en": "Spotify can't see the {device}, and waking it through Home Assistant did not work "
                                 "either. Start any song on it from the Spotify app once, then ask again.",
                           "fr": "Spotify ne voit pas {device}, et le réveiller via Home Assistant n'a pas marché non "
                                 "plus. Lance une chanson dessus depuis l'appli Spotify, puis redemande."},
    "not_found": {"en": "I couldn't find that on Spotify.", "fr": "Je n'ai pas trouvé ça sur Spotify."},
    "no_likes": {"en": "There are no liked songs on that Spotify yet.",
                 "fr": "Il n'y a pas encore de titres likés sur ce Spotify."},
    "premium": {"en": "Spotify only lets Premium accounts be played this way.",
                "fr": "Spotify ne permet cela qu'aux comptes Premium."},
    "sign_in_again": {"en": "{whose} needs connecting again: that's in Settings, Spotify.",
                      "fr": "Il faut reconnecter {whose} : c'est dans Réglages, Spotify."},
    "failed": {"en": "Sorry, Spotify didn't answer.", "fr": "Désolé, Spotify n'a pas répondu."},
    "nothing": {"en": "Nothing is playing.", "fr": "Rien n'est en lecture."},
    "okay": {"en": "Okay.", "fr": "D'accord."},
}


def _say(key: str, lang: str, **kw: str) -> str:
    return SAID[key][lang].format(**kw)


def said_playing(found: Mapping[str, Any], whose: Optional[Person], lang: str) -> str:
    """"Playing Kind of Blue by Miles Davis, on Greg's Spotify." ``whose``: None when only one account is here."""
    title, by, kind = str(found.get("title") or ""), str(found.get("by") or ""), found.get("kind")
    fr = lang == "fr"
    if kind == "liked":
        what = "tes titres likés" if fr and whose is None else ("les titres likés" if fr else
                                                                ("your liked songs" if whose is None else "liked songs"))
    elif kind == "playlist":
        what = f"la playlist {title}" if fr else f"the playlist {title}"
    elif kind == "resume":
        what = "la musique" if fr else "music"
    else:
        what = f"{title} {'de' if fr else 'by'} {by}" if by else title
    tail = ""
    if whose is not None:
        tail = f", sur {possessive(whose.name, lang)}" if fr else f", on {possessive(whose.name, lang)}"
    return (f"Je lance {what}{tail}." if fr else f"Playing {what}{tail}.")


# ── doing it ─────────────────────────────────────────────────────────────────────────────────

_pending: Dict[str, Tuple[float, Ask, List[Person]]] = {}      # speaker -> the request "Whose Spotify?" was asked for


def _refusal(e: Exception, whose: Optional[Person], lang: str) -> Tuple[str, str]:
    if isinstance(e, spotify.SpotifyError):
        if e.reason in ("invalid_grant", "not_connected") or e.status == 401:
            name = possessive(whose.name, lang) if whose else "Spotify"
            return _say("sign_in_again", lang, whose=name[:1].upper() + name[1:]), "music_sign_in"
        if e.status == 403 or e.reason == "PREMIUM_REQUIRED":
            return _say("premium", lang), "music_premium"
    return _say("failed", lang), "music_failed"


def play(env: Mapping[str, str], ask: Ask, person: Person, chosen: Mapping[str, Any], say_whose: bool, lang: str,
         http: Any = None, waker: Any = None) -> Result:
    """Blocking: find it on that person's Spotify and start it on the household's speaker. A speaker Spotify does
    not list is woken through Home Assistant first (gateway/echo_wake.py), once per request. ``waker``: a stand-in
    for ``echo_wake.wake`` in tests."""
    acc = spotify.Account(env, person.username, http or spotify._http)
    shown = person if say_whose else None
    tried = False
    away = lambda: Result(True, _say("speaker_away_tried" if tried else "speaker_away", lang,       # noqa: E731
                                     device=chosen.get("name") or "speaker"), "music_no_device")

    def wake_it() -> str:
        nonlocal tried
        got = (waker or echo_wake.wake)(env, acc, chosen)
        tried = tried or got.tried
        return got.device_id

    try:
        device, seen = spotify.device_for(acc, chosen)
        if not seen:
            woke = wake_it()
            if woke:
                device, seen = woke, True
        if not device:
            return away()
        if ask.form == "any":
            found: Optional[dict] = {"kind": "resume"}
            now = acc.now()
            if not now.get("title"):                     # nothing to go on with: their liked songs
                found = spotify.find(acc, "", "liked")
                if found is None:
                    return Result(True, _say("no_likes", lang), "music_not_found")
        else:
            found = spotify.find(acc, ask.what, ask.form, ask.by)
            if found is None and ask.by and ask.form == "":      # "Stand by Me" is a title, not a song by "Me"
                found = spotify.find(acc, f"{ask.what} by {ask.by}", "")
            if found is None:
                return Result(True, _say("no_likes" if ask.form == "liked" else "not_found", lang), "music_not_found")
        try:
            try:
                acc.play(device, str(found.get("context") or ""), found.get("uris"))
            except spotify.SpotifyError as e:
                if e.status != 404 or tried:
                    raise
                woke = wake_it()                         # listed, yet not found: wake it, then one more go
                if not woke:
                    raise
                acc.play(woke, str(found.get("context") or ""), found.get("uris"))
        except spotify.SpotifyError as e:
            if e.status == 404 or not seen:              # the speaker Spotify no longer lists did not wake
                return away()
            raise
    except Exception as e:
        said, intent = _refusal(e, person, lang)
        logger.warning("music: not played (%s)", type(e).__name__)
        return Result(True, said, intent)
    return Result(True, said_playing(found, shown, lang), "music_play")


def choose(ask: Ask, who: str, people: Sequence[Person], everyone: Sequence[Person], lang: str
           ) -> Tuple[Optional[Person], Optional[Result]]:
    """Whose Spotify plays (the person), or what is said instead. ``people``: this household's connected accounts;
    ``everyone``: all its people, to tell "not connected" from "nobody of that name"."""
    if not people:
        return None, Result(True, _say("nobody", lang), "music_nobody")
    if ask.whose:
        p = named(ask.whose, people)
        if p is None:
            return None, Result(True, _say("theirs_missing", lang), "music_whose_unknown")
        return p, None
    if who:
        mine = [p for p in people if p.username == who]
        if mine:
            return mine[0], None
        me = [p for p in everyone if p.username == who]
        return None, Result(True, _say("yours_missing", lang, name=me[0].name if me else who.capitalize()),
                            "music_not_connected")
    if len(people) == 1:
        return people[0], None
    return None, Result(True, _either(people, lang), "music_whose", ask=True)


def household(runtime: Any, agent: str, definition: Mapping[str, Any]) -> Tuple[Optional[str], List[Person]]:
    """Blocking: (the household of the agent that was spoken to, its people). No households: everyone, together."""
    from gateway import households as hh, voice_id
    from gateway.households_api import agents_of
    env = getattr(runtime, "env", None) or os.environ
    try:
        agents = agents_of(runtime)
        homes = hh.homes(env, agents)
    except Exception:
        agents, homes = {}, None
    if homes is None:
        import gateway.auth.db as auth_db
        try:
            names = sorted(str(u.get("username") or "") for u in auth_db.list_users() if u.get("username"))
        except Exception:
            names = []
        hid: Optional[str] = None
    else:
        hid = hh.agent_household(definition, homes) or hh.agent_home(definition)
        names = hh.members(homes, hid) if hid else []
    return hid, [Person(n, voice_id.display_name(n)) for n in names]


def still_asking(device: str, now: Optional[float] = None) -> None:
    """The answer to "Whose Spotify?" was not made out and is listened for once more: the question stays open."""
    got = _pending.get(device)
    if got:
        _pending[device] = (time.monotonic() if now is None else now,) + tuple(got[1:])


def answer_whose(device: str, words: Any, now: Optional[float] = None) -> Tuple[Optional[Ask], Optional[Person], bool]:
    """The answer to "Whose Spotify?" on this speaker: (the request, the person, it was an answer). A "never mind"
    is an answer with no person; anything else is not an answer and the question is dropped."""
    now = time.monotonic() if now is None else now
    got = _pending.pop(device, None)
    if not got or now - got[0] > ASK_KEEP_S:
        return None, None, False
    _, ask, people = got
    s = _norm(words)
    if re.fullmatch(r"(?:never mind|nevermind|cancel|nothing|no|nobody|forget it|laisse tomber|annule|rien|non|personne)", s):
        return ask, None, True
    s = re.sub(r"^(?:on |from |use |sur |avec |celui de |celui d |le spotify de |le spotify d |le )", "", s)
    s = re.sub(r"(?: s)?(?: spotify| account| one)?$", "", s).strip()
    p = named(s, people) if s else None
    return (ask, p, True) if p is not None else (None, None, False)


async def at_speaker(app: Any, runtime: Any, agent: str, definition: Mapping[str, Any], words: str, device: str,
                     who: str = "", lang: str = "en", http: Any = None) -> Result:
    """voice_converse: a music request, done without the agent. Not handled: the turn goes on as before."""
    import asyncio
    lang = "fr" if lang == "fr" else "en"
    env = getattr(runtime, "env", None) or os.environ
    try:
        ask, picked, was_answer = answer_whose(device, words)
        if was_answer and picked is None:
            return Result(True, _say("okay", lang), "music_whose_cancel")
        if ask is None:
            ask = match(words)
        if ask is None:
            return Result()
        if not spotify.app_id(env):
            return Result() if ask.kind != "play" else Result(True, _say("not_set_up", lang), "music_not_set_up")
        hid, everyone = await asyncio.to_thread(household, runtime, agent, definition)
        people = [p for p in everyone if spotify.connected(env, p.username)]
        if ask.kind != "play":
            return await asyncio.to_thread(control, env, hid, people, ask.kind, lang, ask.level, http)
        chosen = spotify.player(env, hid)
        if not chosen and people:
            return Result(True, _say("no_speaker", lang), "music_no_speaker")
        person = picked
        if person is None:
            person, instead = choose(ask, who, people, everyone, lang)
            if instead is not None:
                if instead.ask:
                    _pending[device] = (time.monotonic(), ask, people)
                return instead
        return await asyncio.to_thread(play, env, ask, person, chosen, len(people) > 1, lang, http)
    except Exception as e:                               # never the speaker's whole turn for this
        logger.warning("music: not answered (%s)", type(e).__name__)
        return Result()


# ── what is playing: pause, next, the volume ─────────────────────────────────────────────────

def _playing(env: Mapping[str, str], people: Sequence[Person], chosen: Mapping[str, Any], http: Any,
             paused_too: bool = False) -> Tuple[Optional[spotify.Account], dict]:
    """The connected account that plays on the household's speaker now (else on any device), with what it plays."""
    want = spotify._plain(chosen.get("name")) if chosen else ""
    best: Tuple[Optional[spotify.Account], dict] = (None, {})
    failed = idle = 0
    for p in people:
        acc = spotify.Account(env, p.username, http or spotify._http)
        try:
            now = acc.now()
        except Exception as e:                           # said in the log: "nothing is playing" must be explainable
            failed += 1
            logger.warning("music: Spotify did not say what an account plays (%s%s)", type(e).__name__,
                           f" {e.status}" if isinstance(e, spotify.SpotifyError) else "")
            continue
        if not now or not (now.get("playing") or paused_too):
            idle += 1
            continue
        if want and spotify._plain(now.get("device")) == want and now.get("playing"):
            return acc, now
        if best[0] is None or (now.get("playing") and not best[1].get("playing")):
            best = (acc, now)
    if best[0] is None:
        logger.info("music: no connected account plays anything (%d asked: %d playing nothing, %d not answered)",
                    len(people), idle, failed)
    return best


def control(env: Mapping[str, str], hid: Optional[str], people: Sequence[Person], kind: str, lang: str = "en",
            level: Optional[int] = None, http: Any = None) -> Result:
    """Blocking. ``kind``: music_pause, music_stop, music_resume, music_next, music_previous (the speaker's own
    words, gateway/speaker_basics.py), whats_playing, volume_up, volume_down, volume_set. Not handled: no connected
    account plays anything, so it was not about this music."""
    chosen = spotify.player(env, hid)
    acc, now = _playing(env, people, chosen, http, paused_too=kind in ("music_resume", "whats_playing"))
    if acc is None:
        # "What's this?" with no music on is a question for the agent; the music's volume has nothing to change.
        return Result(True, _say("nothing", lang), "music_nothing") if kind.startswith("volume") else Result()
    try:
        if kind in ("music_pause", "music_stop"):
            acc.pause()
            return Result(True, "", "music_pause")
        if kind == "music_resume":
            if not now.get("playing"):
                acc.play("")
            return Result(True, "", "music_resume")
        if kind in ("music_next", "music_previous"):
            acc.skip(back=kind == "music_previous")
            return Result(True, "", kind)
        if kind == "whats_playing":
            title, by = now.get("title") or "", now.get("by") or ""
            if not title or not now.get("playing"):
                return Result()
            fr = lang == "fr"
            return Result(True, (f"C'est {title}" + (f" de {by}." if by else ".")) if fr else
                          (f"That's {title}" + (f" by {by}." if by else ".")), "music_whats_playing")
        vol = now.get("volume")
        if kind == "volume_set":
            target = int(level or 0)
        elif isinstance(vol, int):
            target = max(0, min(100, vol + (VOLUME_STEP if kind == "volume_up" else -VOLUME_STEP)))
        else:
            return Result(True, _say("failed", lang), "music_failed")
        acc.volume(target, str(now.get("device_id") or ""))
        return Result(True, f"Musique à {target} %." if lang == "fr" else f"Music at {target}%.", "music_volume")
    except Exception as e:
        said, intent = _refusal(e, None, lang)
        logger.warning("music: not changed (%s)", type(e).__name__)
        return Result(True, said, intent)


async def instead_of_basic(app: Any, runtime: Any, agent: str, definition: Mapping[str, Any], kind: str,
                           lang: str = "en", http: Any = None) -> Result:
    """"Pause", "next", "stop" when the speaker that heard it plays nothing itself: for the Spotify music, if a
    connected account of this household plays some. Not handled: as before."""
    import asyncio
    env = getattr(runtime, "env", None) or os.environ
    try:
        if not spotify.app_id(env):
            return Result()
        hid, everyone = await asyncio.to_thread(household, runtime, agent, definition)
        people = [p for p in everyone if spotify.connected(env, p.username)]
        if not people:
            logger.info("music: nobody of this household has connected Spotify (%d people)", len(everyone))
            return Result()
        return await asyncio.to_thread(control, env, hid, people, kind, "fr" if lang == "fr" else "en", None, http)
    except Exception as e:
        logger.warning("music: not changed (%s)", type(e).__name__)
        return Result()
