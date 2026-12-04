"""Quick commands for the robot vacuum (4 Dec): "hoover the hallway" done at once, without the agent.

The agent has the tools (`clean_rooms`, `vacuum_control`, `vacuum_status`), but a model may answer
"Hoovering the hallway now." and call nothing (4 Dec, at the speaker: the robot stayed on its dock).
A plain request is therefore matched here, without a model, and sent through the very same house
service call the agent's tool makes, with that agent's own token: the same checks, the same level in
Settings › Permissions, the same refusals. What is said back is what the service answered.

Pure and deterministic: standard library only. The parts:

- :func:`parse`: the words -> an :class:`Ask` (clean these places this way; stop, pause, resume, dock;
  or "is it done?"), or None. It knows no home: the places are still only words.
- :func:`resolve`: those words against the rooms and presets the house service just gave. Every place
  must be a room or a preset of this home (or "everywhere"), else it is not a quick command and the
  agent answers as before: nothing is guessed. "Over the hall" and "hover the hall" (what a speaker
  writes for "hoover") count only with a real room or preset after them.
- :func:`started`, :func:`controlled`, :func:`status`, :func:`not_allowed`: the short fixed answers.

Only where this machine has a robot set up and the agent has it: gateway/fast_home_api.py asks the
house service first, and with no robot nothing here is reached.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable, List, Mapping, Optional, Sequence, Tuple

MAX_WORDS = 14

#: verb -> (the service's word for the way of cleaning, whether the verb alone says it is the robot's)
_VERBS = {"hoover": ("hoover", True), "vacuum": ("hoover", True), "mop": ("mop", True), "clean": ("clean", False),
          "over": ("hoover", False), "hover": ("hoover", False),            # a speaker's "hoover", misheard
          "aspire": ("hoover", True), "nettoie": ("clean", False), "lave": ("mop", False)}
_MISHEARD = ("over", "hover")
_ROBOT = r"(?:hoover|vacuum|vacuum cleaner|robot|robot vacuum|robot hoover)"
_ROBOT_FR = r"(?:laspirateur|l aspirateur|le robot|le robot aspirateur)"
_DOING = r"(?:hoovering|vacuuming|mopping|cleaning)"

_CLEAN = re.compile(r"^(?P<verb>hoover|vacuum|mop|clean|over|hover)(?: up)?(?: in| up)? (?P<rest>.+)$")
_CLEAN_FR = re.compile(r"^(?:(?P<verb>aspire|nettoie|lave)|(?P<hoover>passe(?:r|z)? (?:laspirateur|l aspirateur))|"
                       r"(?P<mop>passe(?:r|z)? la serpilliere))(?: dans| sur)? (?P<rest>.+)$")
_CONTROL = (
    ("stop", re.compile(rf"^(?:stop|cancel|halt) (?:the )?(?:{_ROBOT}|{_DOING})$")),
    ("pause", re.compile(rf"^pause (?:the )?(?:{_ROBOT}|{_DOING})$")),
    ("resume", re.compile(rf"^(?:resume|continue|carry on with|unpause) (?:the )?(?:{_ROBOT}|{_DOING})$")),
    ("dock", re.compile(rf"^(?:send|put|take|get) (?:the )?{_ROBOT} (?:back )?(?:home|back|to (?:its|the) "
                        rf"(?:dock|base|station|charger))$")),
    ("dock", re.compile(rf"^(?:dock (?:the )?{_ROBOT}|(?:the )?{_ROBOT} (?:go )?home)$")),
    ("stop", re.compile(rf"^(?:arrete|stoppe) {_ROBOT_FR}$")),
    ("pause", re.compile(rf"^mets {_ROBOT_FR} en pause$")),
    ("resume", re.compile(rf"^(?:reprends|continue) (?:le nettoyage|laspirateur|l aspirateur)$")),
    ("dock", re.compile(rf"^(?:renvoie|ramene|remets) {_ROBOT_FR} (?:a|sur) (?:sa|la) base$")),
)
_STATUS = (
    re.compile(rf"^(?:is|has) the {_ROBOT} (?:done|finished|still (?:going|cleaning|running|out)|cleaning|running|"
               rf"docked|charging|back|home)(?: yet)?$"),
    re.compile(rf"^(?:where is|wheres|what is|whats|how is|hows) the {_ROBOT}(?: doing| up to| at)?$"),
    re.compile(rf"^(?:ou est|ou en est) {_ROBOT_FR}$"),
    re.compile(rf"^(?:est ce que )?{_ROBOT_FR} a (?:fini|termine)$"),
)
#: Any of these in the words, else the house is not even asked (ordinary talk never reaches Home Assistant).
_ISH = re.compile(r"\b(hoover|hoovering|vacuum|vacuuming|mop|mopping|clean|cleaning|over|hover|robot|aspire|"
                  r"laspirateur|aspirateur|nettoie|nettoyage|lave|serpilliere)\b")
_EVERYWHERE = {"everywhere", "the whole house", "whole house", "the whole flat", "whole flat", "the whole home",
               "whole home", "the whole place", "every room", "all rooms", "all the rooms", "the house", "the flat",
               "partout", "toute la maison", "tout l appartement", "tout lappartement", "toutes les pieces"}
_LEAD = re.compile(r"^(?:the|in the|in|up|a|my|our|le|la|les|l|dans le|dans la|dans les|dans l|dans|du|de la|des|au|"
                   r"aux|a la) ")


def _plain(text: Any) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c))


def norm(text: Any) -> str:
    """As the house service compares a room's name (its ``vacuum_norm``), on plain letters: "Hall-way!" -> "hall way"."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", _plain(text).lower()).split())


def bare(text: Any) -> str:
    """Without the word "room" ("the living room" and "Living" are one), as the service's ``vacuum_bare``."""
    return " ".join(re.sub(r"\brooms?\b", " ", norm(text)).split())


def ish(words: str) -> bool:
    """Worth a look at all: cheap, on the words already normalised by fast_home."""
    return bool(_ISH.search(words))


@dataclass(frozen=True)
class Ask:
    kind: str                       # clean | control | status
    mode: str = ""                  # clean: clean | hoover | mop (the service's words)
    places: Tuple[str, ...] = ()    # clean: the places as said, each without "the"
    action: str = ""                # control: stop | pause | resume | dock
    sure: bool = False              # the words name the robot or its work themselves ("hoover …", "the vacuum …")
    misheard: bool = False          # "over …" / "hover …": only with a real room or preset after it
    lang: str = "en"


def _places(rest: str, joiner: str) -> Tuple[str, ...]:
    out: List[str] = []
    for part in re.split(rf"\s+(?:{joiner})\s+", rest):
        p = part.strip()
        for _ in range(2):
            p = _LEAD.sub("", p + " ").strip() if _LEAD.match(p + " ") else p
        p = re.sub(r" (?:too|as well|aussi)$", "", p).strip()
        if not p:
            return ()
        out.append(p)
    return tuple(out)


def parse(words: str) -> Optional[Ask]:
    """``words`` (already through ``fast_home.normalise``: lower case, no accents or punctuation, politeness off)
    -> what is asked of the robot, or None. Nothing here knows the home's rooms."""
    s = " ".join(str(words or "").split())
    if not s or len(s.split()) > MAX_WORDS or not ish(s):
        return None
    for action, pat in _CONTROL:
        if pat.match(s):
            return Ask("control", action=action, sure=True, lang="fr" if _fr(s) else "en")
    for pat in _STATUS:
        if pat.match(s):
            return Ask("status", sure=True, lang="fr" if _fr(s) else "en")
    m = _CLEAN.match(s)
    if m:
        verb = m.group("verb")
        places = _places(m.group("rest"), "and|then|plus")
        if not places:
            return None
        mode, sure = _VERBS[verb]
        return Ask("clean", mode=mode, places=places, sure=sure, misheard=verb in _MISHEARD)
    m = _CLEAN_FR.match(s)
    if m:
        places = _places(m.group("rest"), "et|puis")
        if not places:
            return None
        if m.group("verb"):
            mode, sure = _VERBS[m.group("verb")]
        else:
            mode, sure = ("hoover", True) if m.group("hoover") else ("mop", True)
        return Ask("clean", mode=mode, places=places, sure=sure, lang="fr")
    return None


def _fr(s: str) -> bool:
    return bool(re.search(r"\b(laspirateur|aspirateur|le robot|arrete|stoppe|mets|renvoie|ramene|remets|reprends|"
                          r"nettoyage|ou est|ou en est)\b", s))


def resolve(ask: Ask, rooms: Iterable[Any], presets: Iterable[Any]) -> Optional[List[str]]:
    """The places of a clean as the house service will take them (a room's own name, a preset's name, or
    "everywhere"), or None when any of them is not one of this home's: then it is not a quick command.
    ``rooms`` and ``presets`` are what ``vacuum_status`` just answered."""
    if ask.kind != "clean" or not ask.places:
        return None
    names = [str(r) for r in rooms if isinstance(r, str) and r.strip()]
    preset_names = [str(p.get("name") if isinstance(p, Mapping) else p) for p in presets]
    out: List[str] = []
    for said in ask.places:
        want = norm(said)
        if want in _EVERYWHERE or f"the {want}" in _EVERYWHERE:
            if ask.misheard or len(ask.places) > 1:     # "over everywhere" is not "hoover everywhere"; nor a list with it
                return None
            out.append("everywhere")
            continue
        hits = [n for n in names if norm(n) == want] or ([n for n in names if bare(n) == bare(said)] if bare(said) else [])
        if not hits and want.startswith("l") and len(want) > 2:      # l'entrée, written "lentree"
            hits = [n for n in names if norm(n) == want[1:]]
        if len(hits) == 1:
            out.append(hits[0])
            continue
        if hits:
            return None                                  # two rooms it could be: the agent asks
        chosen = [p for p in preset_names if p and norm(p) == want]
        if len(chosen) != 1:
            return None
        if len(ask.places) > 1:
            return None                                  # a preset is given alone (its own way of cleaning)
        out.append(chosen[0])
    return out or None


# ── what is said back ──────────────────────────────────────────────────────────

_DOING_WORD = {"en": {"clean": "Cleaning", "hoover": "Hoovering", "mop": "Mopping"},
               "fr": {"clean": "Nettoyage", "hoover": "Aspirateur", "mop": "Lavage"}}


def _join(names: Sequence[str], lang: str) -> str:
    names = [n for n in names if n]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + (" et " if lang == "fr" else " and ") + names[-1]


def _the(name: str) -> str:
    low = " ".join(str(name).split()).lower()
    return low if low.startswith("the ") else f"the {low}"


def started(out: Mapping[str, Any], lang: str = "en", everywhere: bool = False) -> str:
    """The service's answer to ``clean_rooms`` as one short line: "Hoovering the hallway and the kitchen."."""
    how = str(out.get("started") or "clean")
    rooms = [str(r) for r in out.get("rooms") or [] if isinstance(r, str)]
    if lang == "fr":
        word = _DOING_WORD["fr"].get(how, "Nettoyage")
        where = "partout" if everywhere or not rooms else _join([r.lower() for r in rooms], "fr")
        return f"{word} : {where}."
    word = _DOING_WORD["en"].get(how, "Cleaning")
    where = "every room" if everywhere or not rooms else _join([_the(r) for r in rooms], "en")
    return f"{word} {where}."


def controlled(out: Mapping[str, Any], lang: str = "en") -> str:
    done = str(out.get("done") or "")
    if lang == "fr":
        return {"stop": "L'aspirateur est arrêté.", "pause": "L'aspirateur est en pause.",
                "resume": "L'aspirateur reprend.", "dock": "L'aspirateur retourne à sa base."}.get(done, "C'est fait.")
    return {"stop": "Stopped the hoover.", "pause": "Paused the hoover.", "resume": "The hoover is carrying on.",
            "dock": "Sending the hoover back to its dock."}.get(done, "Done.")


def status(out: Mapping[str, Any], lang: str = "en") -> str:
    """``vacuum_status`` as a sentence: where it is, what it is cleaning, its battery, a problem if it has one."""
    state = str(out.get("state") or "").lower()
    rooms = [str(r) for r in out.get("cleaning_rooms") or [] if isinstance(r, str)]
    battery = out.get("battery_percent")
    error = str(out.get("error") or "").strip()
    if lang == "fr":
        said = {"docked": "L'aspirateur est sur sa base", "cleaning": "L'aspirateur nettoie",
                "paused": "L'aspirateur est en pause", "returning": "L'aspirateur retourne à sa base",
                "idle": "L'aspirateur est à l'arrêt, hors de sa base",
                "error": "L'aspirateur signale un problème"}.get(state, f"L'aspirateur est : {state or 'inconnu'}")
        if state in ("cleaning", "paused") and rooms:
            said += f" ({_join([r.lower() for r in rooms], 'fr')})"
        if error:
            said += f". Problème : {error}"
        elif isinstance(battery, int) and state != "cleaning":
            said += f", batterie à {battery} %"
        return said + "."
    said = {"docked": "The hoover is on its dock", "cleaning": "The hoover is cleaning",
            "paused": "The hoover is paused in the middle of a clean", "returning": "The hoover is on its way back to its dock",
            "idle": "The hoover is stopped, off its dock",
            "error": "The hoover reports a problem"}.get(state, f"The hoover says it is {state or 'unknown'}")
    if state in ("cleaning", "paused") and rooms:
        said += (" " if state == "cleaning" else ": ") + _join([_the(r) for r in rooms], "en")
    if error:
        said += f". It reports: {error}"
    elif isinstance(battery, int) and state != "cleaning":
        said += f", battery at {battery}%"
    return said + "."


def not_allowed(look_only: bool, lang: str = "en") -> str:
    """The plain reason when Settings › Permissions has the robot lowered for the agent asked."""
    if lang == "fr":
        return ("Je peux voir ce que fait l'aspirateur, mais pas le lancer ni l'arrêter : c'est réglé ainsi dans "
                "Réglages › Permissions." if look_only else
                "L'aspirateur est désactivé pour moi dans Réglages › Permissions, donc rien n'a été lancé.")
    return ("I can see what the hoover is doing but not start, stop or send it anywhere: that is how Settings › "
            "Permissions has it for me, so nothing was done." if look_only else
            "The hoover is turned off for me in Settings › Permissions, so nothing was started.")
