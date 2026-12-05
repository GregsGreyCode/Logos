"""The speaker never says a house action happened when nothing was sent (4 Dec).

That evening the household agent answered "Hoovering the hallway now." and then "Already sending it — hoovering
the hallway as we speak." at the speaker in turns that made no tool call at all: the robot stayed docked, and the
person was told otherwise three times. A model that answers without thinking does this now and then, whatever its
instructions say, so Logos checks the one thing it can know for certain: which tools the turn called.

Two pure halves, used by gateway/voice_converse.py on the model path only (a quick command answers from the house
service's own result, so it needs no check):

- :func:`claims`: the families of house action an answer says were *just done or are under way* (``vacuum``,
  ``light``, ``switch``, ``scene``). Conservative on purpose: a question, an offer ("Shall I…"), a refusal ("I
  can't…"), anything future or conditional ("I'll…", "if you…"), and a report of how things are ("The robot is
  docked.", "The kitchen lights are on.") claim nothing. Only what the agent says *it* did or is doing counts:
  "I've turned off the kitchen lights.", "Hoovering the hallway now.", "Done, lights off.", "J'ai éteint le salon."
- :class:`Seen`: told each tool the turn calls and each result (the run's own event stream), it says whether a
  family is :meth:`~Seen.backed`: a tool of that family was called and did not fail (5 Dec: a command the house
  service refused, "Not done: …", or that the run marks as failed, backs nothing). The family is enough, not the
  arguments: this catches the answer made of nothing, not a wrong room.

:func:`unbacked` puts them together: the first family claimed that nothing backs, or "". The caller then says
:data:`COULD_NOT` instead of the claim. When the turn's events were not seen to the end (``Seen.complete`` false)
there is no evidence either way and nothing is held back: a diagnostics gap never mutes the speaker.

Off with ``LOGOS_SPEAKER_CLAIM_GUARD=off`` (default on). Nothing here keeps or logs what was said.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Optional, Set

ENV = "LOGOS_SPEAKER_CLAIM_GUARD"
OUTCOME = "unbacked"                    # the turn's outcome in the speaker's timings and metrics
FAMILIES = ("vacuum", "light", "switch", "scene")

#: Said instead of a claim nothing backs.
COULD_NOT = "I couldn't do that just now. Try saying it again."
COULD_NOT_FR = "Je n'ai pas pu le faire à l'instant. Redis-le-moi."


def enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    return (env if env is not None else os.environ).get(ENV, "").strip().lower() not in ("0", "off", "false", "no")


# ── which tool backs which family ────────────────────────────────────────────────────────────────────────────
# By the tool's own name, whatever prefix the agent's MCP client gives it ("mcp__house__set_lights"). A scene sets
# lights and a lamp may be on a plug, so lights, switches and scenes back one another: the guard is for the answer
# made of nothing. (Looked at again on 5 Dec, to match the kind more closely: each cross is one a real answer makes:
# "I've turned the lamp off" for a lamp on a plug (set_switches), a plug Home Assistant shows as a light
# (set_lights), "I've dimmed the lights for a cosy mood" (a "scene" word, done with set_lights), a scene that turns a
# plug on. Holding any of them back would mute a true answer, so they stay.) Undoing a quick command puts lights, switches or a scene back. A robot's status backs nothing
# said to have been *done*.
_BACKS = {
    "vacuum": ("clean_rooms", "vacuum_control"),
    "light": ("set_lights", "activate_scene", "set_switches", "undo_quick_command"),
    "switch": ("set_switches", "set_lights", "activate_scene", "undo_quick_command"),
    "scene": ("activate_scene", "set_lights", "undo_quick_command"),
}


def _bare(tool: Any) -> str:
    return str(tool or "").strip().lower().rsplit("__", 1)[-1].rsplit(".", 1)[-1]


def families_of(tool: Any) -> FrozenSet[str]:
    """The families a call of ``tool`` backs (empty for any other tool)."""
    name = _bare(tool)
    return frozenset(f for f, tools in _BACKS.items() if name in tools)


#: How the house service begins the result of a command it did not do (gateway/house_service.py handle), seen near the
#: start of hermes's preview of it, however it is wrapped (``{"result": "Not done: …"}``).
_NOT_DONE = re.compile(r"(?:^|[\s\"'{\[:])not done:", re.I)


def failed_result(preview: Any) -> bool:
    """A tool's result (hermes's first characters of it) says the command was not done."""
    return bool(_NOT_DONE.search(str(preview or "")[:160]))


class Seen:
    """One turn's tool calls, by tool name only (never the arguments or results). ``complete``: the run was followed
    to its end, so "no call was seen" means no call was made. A call counts from when it starts (a first sentence
    may be said while it runs) until its result says it failed."""

    def __init__(self) -> None:
        self.started: Dict[str, int] = {}
        self.failed: Dict[str, int] = {}
        self.calls = 0
        self.complete = False

    def see(self, tool: Any, preview: Any = "") -> None:
        self.calls += 1
        name = _bare(tool)
        self.started[name] = self.started.get(name, 0) + 1

    def result(self, tool: Any, preview: Any = "", failed: bool = False) -> None:
        """A call's result (the same shape as speaker_privacy.Watch). ``failed``: the run marked it so."""
        if failed or failed_result(preview):
            name = _bare(tool)
            self.failed[name] = min(self.failed.get(name, 0) + 1, self.started.get(name, 0))

    @property
    def families(self) -> Set[str]:
        """The families a call of the turn backs: started, and not failed."""
        return {f for f, tools in _BACKS.items()
                if any(self.started.get(t, 0) > self.failed.get(t, 0) for t in tools)}

    def backed(self, family: str) -> bool:
        return family in self.families


# ── what an answer claims ───────────────────────────────────────────────────────────────────────────────────
_SENTENCE = re.compile(r"[^.!?…\n]+[.!?…]*")
_CLAUSE = re.compile(r"\s+[—–-]\s+|[;:]\s+|\s+(?:and|et)\s+(?=(?:i|i'm|i've|we|je|j'|on)\b)", re.I)

# Nothing is claimed by a sentence that asks, offers, refuses, or speaks of what could or will be.
_NOT_A_CLAIM = re.compile(
    r"\?|"
    r"\b(can(?:no|')t|cannot|could(?: no|n')t|couldn't|unable|won't|wouldn't|didn't|doesn't|don't|haven't|hasn't|isn't|"
    r"aren't|wasn't|not|no way|never|sorry|afraid|failed|refused|nothing)\b|"
    r"\b(i'll|i will|i'd|i would|i can|i could|we can|we could|shall|should|would|could|will|if|unless|once|when you|"
    r"let me|going to|about to|want me|like me|need to|try|trying|tried|please|you can|you could|you'll)\b|"
    r"\b(ne|n')\s*\w+(?:\s+\w+)?\s+(pas|plus|jamais|rien)\b|"
    r"\b(je ne|impossible|désolée?|desolee?|je vais|je peux|je pourrais|si tu|si vous|veux-tu|voulez-vous|dois-je|"
    r"essaie|essaye|puis-je)\b", re.I)

_ROBOT = r"(?:hoover|vacuum(?: cleaner)?|robot|robovac|mop)"
_VAC_ING = r"(?:hoovering|vacuuming|mopping|cleaning)"
_LIGHT = r"(?:lights?|lamps?|lighting|bulbs?|brightness)"
_SWITCH = r"(?:plugs?|sockets?|switch(?:es)?|outlets?)"
_SCENE = r"(?:scene|mood)"
_ME = r"(?:i(?:'ve| have)(?: just| now| already)?|i(?: just| already)?|i'm(?: now| already| just)?|i am(?: now| already| just)?|we've|we have)"
_LEAD = r"(?:(?:ok(?:ay)?|sure|right|all right|alright|yes|yep|done|got it|on it|no problem|of course|certainly|absolutely|there you go|"\
        r"already|now|just)[\s,!.]*)*"
_DID = r"(?:turn(?:ed|ing)|switch(?:ed|ing)|set(?:ting)?|dimm(?:ed|ing)|brighten(?:ed|ing)|put(?:ting)?|chang(?:ed|ing)|" \
       r"lower(?:ed|ing)|rais(?:ed|ing)|activat(?:ed|ing)|start(?:ed|ing)|sen[td](?:ing)?|stopp(?:ed|ing)|paus(?:ed|ing)|" \
       r"resum(?:ed|ing)|dock(?:ed|ing)|kill(?:ed|ing)|shut(?:ting)?|cut(?:ting)?)"

_FR_ME = r"(?:j'ai|je viens (?:de|d')|on a|nous avons)"
_FR_LEAD = r"(?:(?:d'accord|ok|oui|voilà|voila|c'est fait|c'est bon|bien sûr|bien sur|très bien|tres bien|entendu|parfait|ça marche|" \
           r"ca marche|déjà|deja|maintenant)[\s,!.]*)*"
_FR_ROBOT = r"(?:aspirateur|robot|serpilli[èe]re)"
_FR_LIGHT = r"(?:lumi[èe]res?|lampes?|éclairage|eclairage|ampoules?)"
_FR_SWITCH = r"(?:prises?|interrupteurs?)"
_FR_DID = r"(?:allum[ée]e?s?|éteinte?s?|eteinte?s?|éteindre|baiss[ée]e?s?|mont[ée]e?s?|tamis[ée]e?s?|lanc[ée]e?s?|envoy[ée]e?s?|" \
          r"arrêt[ée]e?s?|arret[ée]e?s?|activ[ée]e?s?|mise?s?|coup[ée]e?s?|démarr[ée]e?s?|demarr[ée]e?s?|renvoy[ée]e?s?|pass[ée]e?s?)"


def _c(pattern: str) -> "re.Pattern[str]":
    return re.compile(pattern, re.I)


# Each pattern is tried on one clause (a sentence, cut at a dash, semicolon, colon or "and I…"), from its start.
_CLAIMS = {
    "vacuum": [
        # "Hoovering the hallway now." / "Already mopping the kitchen."
        _c(rf"^{_LEAD}{_VAC_ING}\b(?![^.]*\b(?:is|are|was|were|takes?|can|needs?)\b)"),
        # "I'm hoovering the hall." / "I've started cleaning the kitchen."
        _c(rf"^{_LEAD}{_ME}\s+(?:{_DID}\s+)?{_VAC_ING}\b"),
        # "I've sent the robot to the kitchen." / "I've started the hoover." / "Sending the hoover home."
        _c(rf"^{_LEAD}(?:{_ME}\s+)?{_DID}\b[^.]*\b{_ROBOT}\b"),
        # "Already sending it." needs the robot named elsewhere in the answer: see claims().
        # "The hoover is on its way to the hall." / "The robot is off to the kitchen."
        _c(rf"^{_LEAD}(?:the |your )?{_ROBOT} (?:is|has been) (?:now )?(?:on its way|off to|heading|headed|sent|started|dispatched)\b"),
        _c(rf"^{_FR_LEAD}{_FR_ME}\s+{_FR_DID}\b[^.]*\b{_FR_ROBOT}\b"),
        _c(rf"^{_FR_LEAD}je (?:passe|lance|envoie|renvoie|démarre|demarre|arrête|arrete)\b[^.]*\b{_FR_ROBOT}\b"),
        _c(rf"^{_FR_LEAD}(?:l'|le )?{_FR_ROBOT} (?:est )?(?:lanc[ée]|parti|en route|envoy[ée]|renvoy[ée]|arrêt[ée]|arret[ée])\b"),
        _c(rf"^{_FR_LEAD}{_FR_ME}\s+(?:pass[ée]|lanc[ée]) (?:l'|le )?{_FR_ROBOT}\b"),
    ],
    "light": [
        # "I've turned off the kitchen lights." / "Turning the lamp on." / "Dimming the lights."
        _c(rf"^{_LEAD}(?:{_ME}\s+)?{_DID}\b[^.]*\b{_LIGHT}\b"),
        # "Done, kitchen lights off." / "OK, the lights are off now." (a lead word, or "now": something changed)
        _c(rf"^(?:ok(?:ay)?|sure|right|all right|alright|yes|yep|done|got it|on it|there you go)[\s,!.]+[^.]*\b{_LIGHT}\b[^.]*\b(?:on|off|dimmed|brighter|dimmer|at \d+)\b"),
        _c(rf"^[^.]*\b{_LIGHT}\b (?:is|are) now (?:on|off|dimmed|brighter|dimmer|at \d+|set)\b"),
        _c(rf"^[^.]*\b{_LIGHT}\b (?:(?:have|has) (?:now |just )?been )?(?:turned|switched) (?:on|off)\b"),
        _c(rf"^{_FR_LEAD}{_FR_ME}\s+{_FR_DID}\b[^.]*\b{_FR_LIGHT}\b"),
        _c(rf"^{_FR_LEAD}j'(?:allume|éteins|eteins)\b|^{_FR_LEAD}je (?:baisse|monte|tamise)\b[^.]*\b{_FR_LIGHT}\b"),
        _c(rf"^(?:d'accord|ok|oui|voilà|voila|c'est fait|c'est bon|entendu|parfait)[\s,!.]+[^.]*\b{_FR_LIGHT}\b[^.]*\b(?:allum[ée]e?s?|éteinte?s?|eteinte?s?)\b"),
    ],
    "switch": [
        _c(rf"^{_LEAD}(?:{_ME}\s+)?{_DID}\b[^.]*\b{_SWITCH}\b"),
        _c(rf"^(?:ok(?:ay)?|sure|right|all right|alright|yes|yep|done|got it|on it|there you go)[\s,!.]+[^.]*\b{_SWITCH}\b[^.]*\b(?:on|off)\b"),
        _c(rf"^[^.]*\b{_SWITCH}\b (?:is|are) now (?:on|off)\b"),
        _c(rf"^[^.]*\b{_SWITCH}\b (?:(?:have|has) (?:now |just )?been )?(?:turned|switched) (?:on|off)\b"),
        _c(rf"^{_FR_LEAD}{_FR_ME}\s+{_FR_DID}\b[^.]*\b{_FR_SWITCH}\b"),
    ],
    "scene": [
        _c(rf"^{_LEAD}(?:{_ME}\s+)?{_DID}\b[^.]*\b{_SCENE}\b"),
        _c(rf"^[^.]*\b{_SCENE}\b (?:is|are) now (?:on|set|active)\b"),
        _c(rf"^{_FR_LEAD}{_FR_ME}\s+{_FR_DID}\b[^.]*\b(?:scène|scene|ambiance)\b"),
    ],
}

# "Already sending it." / "On it, starting now." say nothing by themselves; beside a robot word in the same answer
# they are the claim ("Already sending it — hoovering the hallway as we speak" is caught by its second half anyway).
_VAGUE_DOING = _c(rf"^{_LEAD}(?:{_ME}\s+)?(?:send(?:ing)?|sent|start(?:ing|ed))\b (?:it|that|him|her)\b")
_ANY_ROBOT = _c(rf"\b(?:{_ROBOT}|{_VAC_ING}|{_FR_ROBOT})\b")


def _clauses(text: str) -> List[str]:
    out: List[str] = []
    for sentence in _SENTENCE.findall(str(text or "")):
        if _NOT_A_CLAIM.search(sentence):
            continue                                    # the whole sentence asks, offers, refuses or looks ahead
        for clause in _CLAUSE.split(sentence):
            clause = clause.strip(" \t\"'“”‘’«»()[]*_")
            if clause:
                out.append(clause)
    return out


def claims(text: str) -> List[str]:
    """The families of house action ``text`` says the agent just did or is doing, in :data:`FAMILIES` order."""
    found: Set[str] = set()
    clauses = _clauses(text)
    for clause in clauses:
        for family, patterns in _CLAIMS.items():
            if family not in found and any(p.search(clause) for p in patterns):
                found.add(family)
    if "vacuum" not in found and any(_VAGUE_DOING.search(c) for c in clauses) and _ANY_ROBOT.search(str(text or "")):
        found.add("vacuum")
    return [f for f in FAMILIES if f in found]


def unbacked(text: str, seen: Optional[Seen], env: Optional[Mapping[str, str]] = None) -> str:
    """The first family ``text`` claims that no tool call of the turn backs, or "". "" too when the guard is off or
    the turn's calls are not known for certain (``seen`` missing or not complete)."""
    if not enabled(env) or seen is None or not seen.complete:
        return ""
    for family in claims(text):
        if not seen.backed(family):
            return family
    return ""


def looks_unbacked(sentence: str, seen: Optional[Seen], env: Optional[Mapping[str, str]] = None) -> bool:
    """For an answer spoken as it comes: this first sentence claims something no call so far backs, so it waits for
    the end of the turn (when a call may yet be seen, or not). Any other sentence is said at once, as before."""
    if not enabled(env) or seen is None:
        return False
    return any(not seen.backed(f) for f in claims(sentence))


# ── one more try, with thinking (5 Dec) ─────────────────────────────────────────────────────────────────────
# A replay of a real speaker request on 5 Dec, six runs a case: without thinking the model called a tool 5 times in
# 12, with thinking 11 in 12, for about four seconds more. So a turn answered without thinking that made no call
# at all, and either says a house action was done or says it cannot do one this agent has tools for, is asked once
# more, with thinking (gateway/voice_converse.py). Safe to repeat: the first pass sent nothing.
# Off with ``LOGOS_SPEAKER_RETRY=off`` (default on); the claim check above stays on by its own switch.
RETRY_ENV = "LOGOS_SPEAKER_RETRY"
_REFUSES = re.compile(
    r"\b(can(?:no|')t|cannot|could(?:n't| not)|unable|not able|(?:don't|do not|doesn't) have|no (?:tool|way|skill|preset|access)|"
    r"isn't (?:one|something|a)|not (?:one of|something|among)|ne peux pas|ne puis pas|n'ai pas|n'y a pas|impossible|"
    r"pas (?:d'outil|possible|capable))\b", re.I)
_ABOUT = {
    "vacuum": _c(rf"\b(?:{_ROBOT}|{_VAC_ING}|clean|{_FR_ROBOT}|aspirer|nettoyer)\b"),
    "light": _c(rf"\b(?:{_LIGHT}|{_FR_LIGHT})\b"),
    "switch": _c(rf"\b(?:{_SWITCH}|{_FR_SWITCH})\b"),
    "scene": _c(rf"\b(?:{_SCENE}|scène|ambiance)\b"),
}


def retry_enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    return (env if env is not None else os.environ).get(RETRY_ENV, "").strip().lower() not in ("0", "off", "false", "no")


def refuses(text: str) -> List[str]:
    """The families of house action ``text`` says the agent cannot do ("I can't hoover the hallway.", "I don't
    have a tool for the lights."), in :data:`FAMILIES` order. A question or an offer refuses nothing."""
    found: Set[str] = set()
    for sentence in _SENTENCE.findall(str(text or "").replace("’", "'")):
        if "?" in sentence or not _REFUSES.search(sentence):
            continue
        found |= {f for f, about in _ABOUT.items() if about.search(sentence)}
    return [f for f in FAMILIES if f in found]


def retry_for(text: str, seen: Optional[Seen], offered: Iterable[str] = FAMILIES,
              env: Optional[Mapping[str, str]] = None) -> str:
    """The family this answer should be asked once more about, with thinking, or "". Only for a turn followed to
    its end: a claim nothing backs (:func:`unbacked`), or, when the turn called no tool at all, a refusal of
    something among ``offered`` (the families this agent has tools for)."""
    if not retry_enabled(env) or seen is None or not seen.complete:
        return ""
    family = unbacked(text, seen, env)
    if family:
        return family
    if seen.calls == 0:
        can = set(offered)
        return next((f for f in refuses(text) if f in can), "")
    return ""


def looks_refusal(sentence: str, seen: Optional[Seen], env: Optional[Mapping[str, str]] = None) -> bool:
    """For an answer spoken as it comes: this first sentence says a house action cannot be done, and no tool was
    called so far, so it waits for the end of the turn (it may be asked once more instead)."""
    return retry_enabled(env) and seen is not None and seen.calls == 0 and bool(refuses(sentence))


_WHAT = {"vacuum": "the robot vacuum", "light": "the lights", "switch": "a switch or plug", "scene": "a scene"}


def retry_note(said: str, family: str) -> str:
    """For the agent's chat: the first answer was not said aloud, and the request was asked once more."""
    return (f"Not said aloud: “{said.strip()}” No call for {_WHAT.get(family, 'the house')} went through in that turn, "
            f"so Logos asked once more, with thinking, in a fresh conversation. Nothing was changed by the first answer.")


def could_not(lang: str) -> str:
    return COULD_NOT_FR if lang == "fr" else COULD_NOT


def chat_note(said: str, family: str) -> str:
    """For the agent's chat, after its own post of the exchange: what was not said aloud, and why."""
    what = {"vacuum": "the robot vacuum", "light": "the lights", "switch": "a switch or plug", "scene": "a scene"}.get(family, "the house")
    return (f"Not said aloud: “{said.strip()}” No command for {what} went through in that turn, so the speaker said "
            f"“{COULD_NOT}” instead. Nothing was changed.")
