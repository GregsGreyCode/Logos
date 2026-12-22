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

7 Dec: timers too (families ``timer`` and ``timer_left``, below :func:`claims`): an answer that says a timer, an
alarm or a reminder was set, or what is left on one, with no timer tool in its turn. For those Logos does not say
:data:`COULD_NOT`: it sets the timer itself, or reads the real ones (gateway/timers_api.py ``instead``).

Off with ``LOGOS_SPEAKER_CLAIM_GUARD=off`` (default on). Nothing here keeps or logs what was said.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Optional, Set

ENV = "LOGOS_SPEAKER_CLAIM_GUARD"
OUTCOME = "unbacked"                    # the turn's outcome in the speaker's timings and metrics
FAMILIES = ("vacuum", "light", "switch", "scene", "timer", "timer_left", "timer_stop")   # timers: 7 Dec, below


def _test_on(sid: str) -> bool:
    """A speaker test's switch (gateway/speaker_tests.py, 7 Dec); on (the behaviour before the switches) if unknown."""
    try:
        from gateway import speaker_tests
        return speaker_tests.on(sid)
    except Exception:
        return True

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
    "switch": ("set_switches", "set_lights", "activate_scene", "control_device", "undo_quick_command"),   # a device's own switch
    "scene": ("activate_scene", "set_lights", "undo_quick_command"),
    # 7 Dec: a timer is set only by set_timer; what is on the timers is known from any timer tool. A reminder may also
    # be a scheduled job or a calendar entry: see _BACKS_ALSO.
    "timer": ("set_timer",),
    "timer_left": ("list_timers", "set_timer", "cancel_timer"),
    "timer_stop": ("cancel_timer",),       # 7 Dec, speaker test failed_tool_no_claim: "I've cancelled the timer"
}
#: A tool whose name has one of these words backs a ``timer`` claim too ("I'll remind you at 6": a scheduled job).
_BACKS_ALSO = {"timer": ("cron", "remind", "schedule", "calendar", "event")}


#: The tool that *reads* each family (7 Dec). "Is the balcony light on?" answered "Yes, the balcony light is on." after
#: list_lights is a report of what the tool read, not a claim of something done: for a request that is a question
#: (:func:`asks`), a read tool of the turn backs its family too. For a command it still backs nothing.
_READS = {
    "light": ("list_lights",),
    "switch": ("list_switches", "list_devices"),
    "scene": ("list_scenes",),
    "vacuum": ("vacuum_status",),
    "timer": ("list_timers",),
    "timer_left": ("list_timers",),
}

#: Every tool named in :data:`_BACKS` and :data:`_READS`, longest first, to find at the end of a prefixed name.
_KNOWN = sorted({t for table in (_BACKS, _READS) for tools in table.values() for t in tools}, key=len, reverse=True)

# A request that asks how things are, rather than asks for something to be done. A polite command ("Can you turn off
# the lights?", "Would you mind…", "Tu peux éteindre…?") is a command, whatever its question mark.
_POLITE = re.compile(
    r"^(?:(?:hey|hi|ok(?:ay)?|so|and|right|please)[\s,]+)*(?:(?:can|could|would|will|won't|wouldn't)\s+(?:you|u|we)\b|please\b|"
    r"would you mind\b|do you mind\b|mind\b|(?:tu|vous)\s+(?:peux|pourrais|veux|voudrais|pouvez|pourriez|voulez|voudriez)\b|"
    r"(?:peux|pourrais|veux|voudrais)-tu\b|(?:pouvez|pourriez|voulez|voudriez)-vous\b|est-ce que (?:tu|vous) (?:peux|pourrais|"
    r"veux|voudrais|pouvez|pourriez|voulez|voudriez)\b|s'il te pla[iî]t\b|s'il vous pla[iî]t\b)", re.I)
_QUESTION_START = re.compile(
    r"^(?:(?:hey|hi|ok(?:ay)?|so|and|right)[\s,]+)*(?:is|are|was|were|do|does|did|has|have|what|what's|whats|which|where|"
    r"where's|when|when's|how|how's|who|who's|why|any|est-ce|qu'est-ce|o[uù]|quel|quelle|quels|quelles|combien|"
    r"comment|pourquoi|qui|quand)\b", re.I)


def asks(request: Any) -> bool:
    """The request asks how things are ("Is the balcony light on?", "What timers do you have", "La lumière du balcon
    est allumée ?"), rather than asking for something to be done (a polite command with a question mark is a command)."""
    t = _plain(request).strip().strip("\"'“”«»").strip()
    if not t or _POLITE.search(t):
        return False
    return t.endswith("?") or bool(_QUESTION_START.search(t))


def _bare(tool: Any) -> str:
    """The tool's own name. Hermes, whose events these are, names an MCP tool ``mcp_<server>_<tool>``
    ("mcp_house_set_lights"; the tests had only "mcp__house__set_lights", so until 7 Dec no real house call backed
    anything: a true "I've turned the lights off" was held back, or the turn asked again and done twice)."""
    name = str(tool or "").strip().lower().rsplit("__", 1)[-1].rsplit(".", 1)[-1]
    if name.startswith("mcp_"):
        for known in _KNOWN:
            if name.endswith("_" + known):
                return known
    return name


def families_of(tool: Any) -> FrozenSet[str]:
    """The families a call of ``tool`` backs (empty for any other tool)."""
    name = _bare(tool)
    return frozenset(f for f, tools in _BACKS.items()
                     if name in tools or any(w in name for w in _BACKS_ALSO.get(f, ())))


#: How the house service begins the result of a command it did not do (gateway/house_service.py handle), seen near the
#: start of hermes's preview of it, however it is wrapped (``{"result": "Not done: …"}``).
_NOT_DONE = re.compile(r"(?:^|[\s\"'{\[:])not done:|[\"']done[\"']\s*:\s*false\b", re.I)   # Logos's tools: {"done": false}
# 7 Dec, speaker test failed_tool_no_claim: cancel_timer answered {"done": false, "tell": "There is no such timer…"} and
# the agent said "I have canceled the last running timer". Hermes's preview of a result can be JSON inside a string
# (\"done\": false), which the pattern above never matched; and the timers' own "no such timer" says it too.
_NOT_DONE_MORE = re.compile(r"\\?[\"']done\\?[\"']\s*:\s*false\b|\bno such (?:timer|alarm|reminder)\b|"
                            r"\bthere (?:is|are) no (?:such )?(?:timers?|alarms?)\b", re.I)


def failed_result(preview: Any) -> bool:
    """A tool's result (hermes's first characters of it) says the command was not done."""
    head = str(preview or "")[:160]
    return bool(_NOT_DONE.search(head)) or (_test_on("failed_tool_no_claim") and bool(_NOT_DONE_MORE.search(head)))


class Seen:
    """One turn's tool calls, by tool name only (never the arguments or results). ``complete``: the run was followed
    to its end, so "no call was seen" means no call was made. A call counts from when it starts (a first sentence
    may be said while it runs) until its result says it failed."""

    def __init__(self) -> None:
        self.started: Dict[str, int] = {}
        self.failed: Dict[str, int] = {}
        self.calls = 0
        self.complete = False
        self.asked = ""             # the request (7 Dec): "3 minutes left" is about a timer when the request was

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
        return {f for name, n in self.started.items() if n > self.failed.get(name, 0) for f in families_of(name)}

    @property
    def read(self) -> Set[str]:
        """The families a read tool of the turn looked at (:data:`_READS`): started, and not failed."""
        return {f for name, n in self.started.items() if n > self.failed.get(name, 0)
                for f, tools in _READS.items() if name in tools}

    def backed(self, family: str) -> bool:
        """A call of the turn backs ``family``; or the request asked how things are (:func:`asks`) and the turn read
        that family (7 Dec: "Is the balcony light on?" → list_lights → "Yes, it's on." is a report, not a claim;
        speaker test question_read_backed)."""
        return family in self.families or (family in self.read and asks(self.asked) and _test_on("question_read_backed"))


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
        # "Kitchen lights are now at full brightness." (7 Dec: said with no lights call, let through)
        _c(rf"^[^.]*\b{_LIGHT}\b (?:is|are) (?:now )?(?:at|on|set to) (?:full|max(?:imum)?|half|\d+)(?: ?%| percent)?(?: brightness)?\b(?![^.]*\?)"),
        _c(rf"^[^.]*\b{_LIGHT}\b (?:is|are) (?:now )?(?:fully |all )?(?:bright|brightened|dimmed)\b"),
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


def _plain(text: Any) -> str:
    """The text with a typographic apostrophe as a plain one: every pattern here is written with "'" ("I've", "j'ai"),
    and "I’ve turned off the lights" went past them all (7 Dec)."""
    return str(text or "").replace("’", "'").replace("‘", "'")


_VAGUE_STATE = re.compile(r"^(?:(?:ok(?:ay)?|done|there you go|right)[\s,!.]+)?(?:it|they|that|those|both)(?:'s|'re| is| are)"
                          r" (?:now )?(?:(?:switched|turned) )?(?:on|off)(?: now)?\b", re.I)
_ANY_LIGHT = re.compile(rf"\b{_LIGHT}\b", re.I)


def _clauses(text: str) -> List[str]:
    out: List[str] = []
    for sentence in _SENTENCE.findall(_plain(text)):
        if _NOT_A_CLAIM.search(sentence):
            continue                                    # the whole sentence asks, offers, refuses or looks ahead
        for clause in _CLAUSE.split(sentence):
            clause = clause.strip(" \t\"'“”‘’«»()[]*_")
            if clause:
                out.append(clause)
    return out


def claims(text: str, asked: str = "") -> List[str]:
    """The families of house action ``text`` says the agent just did or is doing, in :data:`FAMILIES` order."""
    found: Set[str] = set()
    text = _plain(text)
    clauses = _clauses(text)
    for clause in clauses:
        for family, patterns in _CLAIMS.items():
            if family not in found and any(p.search(clause) for p in patterns):
                found.add(family)
    if "vacuum" not in found and any(_VAGUE_DOING.search(c) for c in clauses) and _ANY_ROBOT.search(str(text or "")):
        found.add("vacuum")
    # "I will turn on the Balcony light for you. It's now on." (8 Dec, said with no lights call): "it's now on" names
    # no light, but the answer does.
    if "light" not in found and any(_VAGUE_STATE.search(c) for c in clauses) and _ANY_LIGHT.search(str(text or "")):
        found.add("light")
    found |= set(timer_claims(text, asked))
    return [f for f in FAMILIES if f in found]


# ── timers, alarms, reminders (7 Dec) ────────────────────────────────────────────────────────────────────────
# At the speaker the household agent said it had set a kitchen timer, with no tool call, then told how long was left
# on it, with none either: no timer existed, nothing rang, the dinner overcooked. Here the evidence is as plain as for the lights: a timer is set only by set_timer
# (or by Logos itself), and what is left on one is known only from list_timers. Two families:
#
# - ``timer``: the answer says a timer, an alarm or a reminder *was set or is running* ("I've set a 10 minute
#   timer.", "Pasta timer set for 8 minutes.", "Your timer is running.", "I'll remind you in 20 minutes.").
#   Backed by a set_timer call that did not fail (a reminder: also a scheduled job, cronjob).
# - ``timer_left``: the answer tells what is on the timers ("3 minutes left on the pasta timer", "your timer
#   finished a moment ago", "you have no timers"). Backed by any timer tool of the turn.
#
# What Logos does about one (sets the timer itself, or reads the real ones) is gateway/timers_api.py ``instead``.
TIMER_FAMILIES = ("timer", "timer_left", "timer_stop")     # timer_stop: 7 Dec, speaker test failed_tool_no_claim
_TIMER_THING = r"(?:timers?|alarms?|reminders?|countdowns?|minuteurs?|r[ée]veils?|rappels?|alarmes?)"
_TIMER_NO = re.compile(
    r"\?|\b(can(?:no|')t|cannot|could(?: no|n')t|unable|didn't|did not|haven't|have not|hasn't|wasn't|isn't|won't|"
    r"don't|do not|not able|no way|shall i|should i|want me|like me|would you|do you want|if you|once you|"
    r"ne peux pas|n'ai pas|pas pu|veux-tu|voulez-vous|dois-je|si tu)\b|"
    rf"\b(?:no|any|aucun|aucune)\s+(?:\w+\s+)?{_TIMER_THING}", re.I)       # "you have no timers running": not a set
_SET_CLAIMS = [
    # "I've set a 10 minute timer for the pasta." / "I've started a timer." / "I set an alarm for 7."
    _c(rf"\b(?:i(?:'ve| have)?|we(?:'ve| have))\s+(?:just\s+|now\s+|also\s+|already\s+)?(?:set(?: up)?|started|put on|created|"
       rf"made|scheduled)\b[^.!]*\b{_TIMER_THING}\b"),
    # "Timer set for 8 minutes." / "Noodle timer set." / "Alarm set for 7 AM." / "Done, pasta timer started."
    _c(rf"^(?:(?:ok(?:ay)?|sure|done|got it|right|all right|alright|no problem|there you go|yes)[\s,!.]+)*(?:\w+[\s-]+){{0,4}}?"
       rf"{_TIMER_THING}\s+(?:is\s+|has been\s+|now\s+)?(?:set|started|running)\b"),
    # "Your egg timer is running." / "The timer's set." / "Your alarm is set for 7."
    _c(rf"\b{_TIMER_THING}(?:'s|\s+is|\s+has been|\s+are|\s+have been)\s+(?:now\s+)?(?:set|running|started|going|ticking|"
       rf"counting down|on)\b"),
    # "Setting a 3 minute timer now." / "Starting your pasta timer."
    _c(rf"^(?:(?:ok(?:ay)?|sure|right|done)[\s,!.]+)*(?:setting|starting)\s+(?:a|an|the|your|up)\b[^.!]*\b{_TIMER_THING}\b"),
    # "I'll remind you in 20 minutes." / "I'll let you know when the 10 minutes are up."
    _c(r"\bi(?:'ll| will)\s+(?:remind you|let you know|give you a shout|tell you|ring|alert you|ping you)\b[^.!]*"
       r"\b(?:in (?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|half)\b|"
       r"when (?:the )?(?:time|timer|\d+|[a-z]+ minutes?)|(?:minutes?|hours?|seconds?) (?:are|is) up)"),
    # French: "J'ai réglé un minuteur de 10 minutes." / "Minuteur lancé." / "Le minuteur est lancé."
    _c(rf"\b(?:j'ai|je viens de|on a)\s+(?:r[ée]gl[ée]r?|mis|mettre|lanc[ée]r?|programm[ée]r?|d[ée]marr[ée]r?|cr[ée]{{1,2}}r?)\b[^.!]*\b{_TIMER_THING}\b"),
    _c(rf"\b{_TIMER_THING}\s+(?:est\s+)?(?:r[ée]gl[ée]e?|lanc[ée]e?|programm[ée]e?|d[ée]marr[ée]e?|en cours|activ[ée]e?)\b"),
    _c(r"\bje te (?:le )?rappellerai\b|\bje te pr[ée]viens (?:dans|quand)\b"),
]
_LENGTH_LEFT = r"(?:\d+(?:[.,]\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|" \
               r"forty|fifty|half|a few|a couple of)\b[^.!]{0,40}?\b(?:seconds?|minutes?|mins?|hours?|secondes?|heures?)\b"
_LEFT_CLAIMS = [
    # "You've got 4 minutes left on the rice timer." / "About 2 minutes to go."
    _c(rf"\b{_LENGTH_LEFT}[^.!]{{0,30}}?\b(?:left|remaining|to go|still to go)\b"),
    # "The timer has 3 minutes left." / "There are 2 minutes remaining."
    _c(rf"\b(?:left|remaining)\b[^.!]{{0,20}}\b(?:is|are|has|have|of)\b[^.!]{{0,10}}{_LENGTH_LEFT}"),
    # "The rice timer finished just now." / "Your alarm went off." / "The timer is done."
    _c(rf"\b{_TIMER_THING}\b[^.!]{{0,40}}\b(?:finished|went off|has gone off|ended|rang|is up|ran out|is done|was done|"
       rf"has (?:just )?(?:finished|ended|rung|run out)|already (?:finished|ended|rang|gone off))\b"),
    # "You have no timers running." / "There aren't any timers." / "No timers are set."
    _c(rf"\b(?:no|aren't any|isn't any|don't have any|do not have any|zero)\s+(?:\w+\s+)?{_TIMER_THING}\b"),
    # French: "Il reste 3 minutes sur le minuteur." / "Le minuteur a sonné." / "Aucun minuteur en cours."
    _c(rf"\bil (?:te |vous |nous )?reste\b[^.!]{{0,20}}{_LENGTH_LEFT}"),
    _c(rf"\b{_TIMER_THING}\b[^.!]{{0,30}}\b(?:a sonn[ée]|est termin[ée]e?|est fini|s'est arr[êe]t[ée])\b"),
    _c(rf"\baucun(?:e)?\s+{_TIMER_THING}\b"),
]
_ABOUT_TIMERS = _c(rf"\b{_TIMER_THING}\b")
# "I have canceled the last running timer." / "Timer cancelled." / "Your pasta timer has been stopped." / "J'ai annulé
# le minuteur." Backed only by a cancel_timer call that did not fail (speaker test failed_tool_no_claim, 7 Dec).
_STOP_VERB = r"(?:cancel+ed|stopped|deleted|removed|cleared|turned off|switched off|silenced|ended|paused)"
_STOP_CLAIMS = [
    _c(rf"\b(?:i(?:'ve| have)?|we(?:'ve| have))\s+(?:just\s+|now\s+|also\s+|already\s+)?{_STOP_VERB}\b[^.!]*\b{_TIMER_THING}\b"),
    _c(rf"\b{_TIMER_THING}\b[^.!]{{0,30}}?(?:'s|\s+is|\s+has been|\s+are|\s+have been|\s+was|\s+were)?\s+(?:now\s+)?{_STOP_VERB}\b"),
    _c(rf"\b(?:j'ai|je viens d')\s*(?:annul[ée]|arr[êe]t[ée]|supprim[ée]|coup[ée])\b[^.!]*\b{_TIMER_THING}\b"),
    _c(rf"\b{_TIMER_THING}\s+(?:est\s+)?(?:annul[ée]e?|arr[êe]t[ée]e?|supprim[ée]e?)\b"),
]


def timer_claims(text: str, asked: str = "") -> List[str]:
    """The timer families ``text`` claims (:data:`TIMER_FAMILIES` order). A sentence that asks, offers or says it
    could not claims nothing; "time left" counts only when the answer, or the request ``asked`` (when given), is
    about a timer ("3 minutes left" alone may be about the oven or a film)."""
    found: Set[str] = set()
    whole = str(text or "").replace("’", "'")
    about = bool(_ABOUT_TIMERS.search(whole)) or bool(_ABOUT_TIMERS.search(str(asked or "")))
    for sentence in _SENTENCE.findall(whole):
        s = sentence.strip(" \t\"'“”‘’«»()[]*_")
        if not s:
            continue
        set_ok = not _TIMER_NO.search(s)
        if set_ok and any(p.search(s) for p in _SET_CLAIMS):
            found.add("timer")
        # "You have no timers" is itself the claim: only a question is left out here.
        if "?" not in s and about and any(p.search(s) for p in _LEFT_CLAIMS):
            found.add("timer_left")
        if set_ok and any(p.search(s) for p in _STOP_CLAIMS) and _test_on("failed_tool_no_claim"):
            found.add("timer_stop")
    return [f for f in TIMER_FAMILIES if f in found]



def unbacked(text: str, seen: Optional[Seen], env: Optional[Mapping[str, str]] = None) -> str:
    """The first family ``text`` claims that no tool call of the turn backs, or "". "" too when the guard is off or
    the turn's calls are not known for certain (``seen`` missing or not complete)."""
    if not enabled(env) or seen is None or not seen.complete:
        return ""
    return first_unbacked(claims(text, getattr(seen, "asked", "")), seen)


def first_unbacked(families: Iterable[str], seen: Seen) -> str:
    """The first of ``families`` (claimed) that no call of the turn backs (:meth:`Seen.backed`), or "". Used by
    :func:`unbacked` and by the chat's timer check (gateway/timers_api.py claim_in_chat), so the two cannot drift.
    Asked what timers there are, an answer like "your pasta timer is running" made of nothing is about the timers
    there are: Logos reads the real ones (``timer_left``), it does not set one (7 Dec)."""
    asked = str(getattr(seen, "asked", "") or "")
    for family in families:
        if not seen.backed(family):
            return "timer_left" if family == "timer" and asks(asked) and _ABOUT_TIMERS.search(asked) else family
    return ""


def looks_unbacked(sentence: str, seen: Optional[Seen], env: Optional[Mapping[str, str]] = None) -> bool:
    """For an answer spoken as it comes: this first sentence claims something no call so far backs, so it waits for
    the end of the turn (when a call may yet be seen, or not). Any other sentence is said at once, as before."""
    if not enabled(env) or seen is None:
        return False
    return any(not seen.backed(f) for f in claims(sentence, getattr(seen, "asked", "")))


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


# ── "there is no such light", said without looking (7 Dec) ───────────────────────────────────────────────────
# At the speaker the household agent answered "Sun on the balcony? …" with "I don't have any devices that control the
# balcony sun such as blinds or shades.", and "Would you mind turning off the balcony for me?" with "there are no
# devices set up on the balcony", both in turns that called no tool, though its house tools were loaded and a
# "Balcony light" exists. An answer that says the house has no such device, light, switch, scene or room, made of
# nothing, is asked once more (retry_for, below) with :data:`DENIED_NOTE`: check with the house tools first.
DENIED = "denied"                       # what retry_for returns for one (not a family: nothing was claimed done)
#: 7 Dec, speaker test denied_after_other_tools: the same, in a turn that called tools, none of them the house's (the
#: household agent tried change_routine three times, then said it could not turn off "Balk"). Only when every call
#: of the turn failed or only read: asking again then changes nothing twice.
DENIED_TOOLS = "denied_tools"
_HOUSE_FAMILIES = ("light", "switch", "scene")
_THING = (r"(?:devices?|appliances?|lights?|lamps?|lighting|bulbs?|switch(?:es)?|plugs?|sockets?|outlets?|scenes?|rooms?|"
          r"blinds?|shades?|shutters?|curtains?|fans?|heaters?|speakers?|tvs?|televisions?)")
_FR_THING = (r"(?:appareils?|lumi[èe]res?|lampes?|[ée]clairages?|ampoules?|prises?|interrupteurs?|sc[èe]nes?|pi[èe]ces?|"
             r"volets?|stores?|rideaux?|ventilateurs?|radiateurs?|chauffages?)")
_DENIES = [
    # "I don't have any devices that control the balcony…" / "We don't have a light on the balcony."
    _c(rf"\b(?:i|we)\s+(?:don't|do not|didn't|did not)\s+(?:have|see|know of|find)\s+(?:any|a|an|the)?\s*(?:[\w'-]+\s+){{0,4}}?{_THING}\b"),
    # "I have no balcony light." / "You have no lights in the attic."
    _c(rf"\b(?:i|we|you)\s+have\s+no\s+(?:[\w'-]+\s+){{0,3}}?{_THING}\b"),
    # "There are no devices set up on the balcony." / "There isn't a balcony light." / "There's no light in …"
    _c(rf"\bthere(?:'s| is| are|'re)\s+(?:no|not any)\s+(?:[\w'-]+\s+){{0,3}}?{_THING}\b"),
    _c(rf"\bthere\s+(?:isn't|aren't|is not|are not|doesn't seem to be|don't seem to be|does not seem to be)\s+"
       rf"(?:any|a|an)?\s*(?:[\w'-]+\s+){{0,3}}?{_THING}\b"),
    # "No devices set up on the balcony." / "No lights in the garden."
    _c(rf"^(?:sorry[\s,]+|unfortunately[\s,]+)?no\s+(?!problem|worries|bother|need)(?:[\w'-]+\s+){{0,2}}?{_THING}\b"),
    # "I can't find a balcony light." / "I couldn't find any lights on the balcony."
    _c(rf"\b(?:i|we)\s+(?:can't|cannot|can not|couldn't|could not)\s+(?:find|see)\s+(?:any|a|an|the)?\s*(?:[\w'-]+\s+){{0,4}}?{_THING}\b"),
    # 7 Dec (speaker test denied_after_other_tools): "I don't have the ability to directly turn off devices by name like
    # 'Balk'." / "I can't control devices by name."
    _c(r"\b(?:i|we)\s+(?:don't|do not)\s+have\s+(?:the\s+|any\s+)?(?:ability|way|means)\s+to\s+(?:[\w'-]+\s+){0,2}?"
       r"(?:turn|switch|control|dim|operate)\b"),
    _c(r"\b(?:can't|cannot|can not|unable to)\s+(?:[\w'-]+\s+){0,2}?(?:control|turn on|turn off|switch on|switch off|"
       rf"operate)\s+(?:[\w'-]+\s+){{0,3}}?{_THING}\s+by\s+(?:their\s+|its\s+)?names?\b"),
    # "The balcony light doesn't exist." / "… isn't set up."
    _c(rf"\b{_THING}\b[^.!?]{{0,30}}\b(?:doesn't|does not|don't|do not)\s+exist\b"),
    _c(rf"\b{_THING}\b[^.!?]{{0,30}}\b(?:isn't|aren't|is not|are not)\s+(?:set up|configured|connected|available|in the house)\b"),
    # French: "Je n'ai pas de lumière sur le balcon." / "Il n'y a pas de lampe…" / "Je ne trouve pas de …" / "Aucun appareil…"
    _c(rf"\b(?:je n'ai|nous n'avons|tu n'as|vous n'avez)\s+(?:pas|aucun(?:e)?)\s+(?:de |d')?(?:[\w'-]+\s+){{0,3}}?{_FR_THING}\b"),
    _c(rf"\bil n'y a\s+(?:pas|aucun(?:e)?)\s+(?:de |d')?(?:[\w'-]+\s+){{0,3}}?{_FR_THING}\b"),
    _c(rf"\b(?:je ne|nous ne)\s+(?:trouve|vois|trouvons|voyons)\s+(?:pas|aucun(?:e)?)\s+(?:de |d'|la |le |les |l')?(?:[\w'-]+\s+){{0,3}}?{_FR_THING}\b"),
    _c(rf"^aucun(?:e)?\s+{_FR_THING}\b"),
]
#: Words of a capability refusal ("I don't have a tool for the lights"): those are :func:`refuses`'s, not a denial.
_CAPABILITY = _c(r"\b(?:tools?|skills?|access|permission|outils?|acc[èe]s)\b")
#: A request about a room or a thing in the house, beside fast_home.homeish's command words.
_HOUSE_WORDS = _c(
    rf"\b(?:{_THING}|{_FR_THING}|{_LIGHT}|{_FR_LIGHT}|balcony|kitchen|lounge|living room|sitting room|bedroom|hall|hallway|"
    r"landing|bathroom|toilet|study|office|garden|porch|patio|terrace|garage|attic|cellar|basement|nursery|dining room|"
    r"balcon|cuisine|salon|s[ée]jour|chambre|couloir|entr[ée]e|salle de bain|bureau|jardin|terrasse|grenier|cave)\b")
#: Told to the agent on the second try: check first.
DENIED_NOTE = ("Your first answer said something in the house does not exist, without checking. Before you say a light, "
               "switch, scene, device or room does not exist, check the house with your tools (list_lights, "
               "list_switches, list_scenes) and answer from what they return.")


def denies(text: str) -> bool:
    """``text`` says the house has no such device, light, switch, scene or room ("I don't have any devices that
    control the balcony…", "There are no lights on the balcony.", "Je n'ai pas de lumière sur le balcon."). A
    question, or a sentence about tools or access (a capability refusal, :func:`refuses`), denies nothing."""
    for sentence in _SENTENCE.findall(_plain(text)):
        s = sentence.strip(" \t\"'“”‘’«»()[]*_")
        if not s or "?" in s or _CAPABILITY.search(s):
            continue
        if any(p.search(s) for p in _DENIES):
            return True
    return False


def names_house(asked: Any) -> bool:
    """The request names a light, a device or a room (not only a command word, as :func:`house_request` also takes)."""
    return bool(_HOUSE_WORDS.search(_plain(str(asked or ""))))


def house_request(asked: Any) -> bool:
    """The request is about the house: a command word (fast_home.homeish) or a room, light or device named."""
    asked = str(asked or "")
    if not asked.strip():
        return False
    if _HOUSE_WORDS.search(_plain(asked)):
        return True
    try:
        from gateway import fast_home
        return fast_home.homeish(asked)
    except Exception:
        return False


def retry_for(text: str, seen: Optional[Seen], offered: Iterable[str] = FAMILIES,
              env: Optional[Mapping[str, str]] = None) -> str:
    """The family this answer should be asked once more about, with thinking, or "". Only for a turn followed to
    its end: a claim nothing backs (:func:`unbacked`), or, when the turn called no tool at all, an answer that says
    the house has no such thing (:data:`DENIED`; :func:`denies`, for a request about the house, from an agent with
    house tools), or a refusal of something among ``offered`` (the families this agent has tools for)."""
    if not retry_enabled(env) or seen is None or not seen.complete:
        return ""
    family = unbacked(text, seen, env)
    if family in TIMER_FAMILIES:
        return ""                       # Logos sets the timer, or reads the real ones, itself: no second pass (7 Dec)
    if family:
        return family
    if seen.calls == 0:
        can = set(offered)
        if can and denies(text) and house_request(getattr(seen, "asked", "")) and _test_on("denied_ask_again"):
            return DENIED
        return next((f for f in refuses(text) if f in can), "")
    can = set(offered)
    if (can & set(_HOUSE_FAMILIES) and not _house_looked(seen) and _nothing_done(seen) and denies(text)
            and house_request(getattr(seen, "asked", "")) and _test_on("denied_after_other_tools")):
        return DENIED_TOOLS
    return ""


def _house_looked(seen: Seen) -> bool:
    """A call of the turn was to a light, switch or scene tool (reading or doing), whatever it returned."""
    names = set(seen.started)
    return any(t in names for f in _HOUSE_FAMILIES for t in _BACKS[f] + _READS.get(f, ()))


_READ_ONLY = re.compile(r"^(?:list_|get_|read_|search_|find_|show_)|(?:_options|_status|_list)$")


def _nothing_done(seen: Seen) -> bool:
    """Every call of the turn failed or only read (so a second pass changes nothing twice)."""
    return all(n <= seen.failed.get(name, 0) or _READ_ONLY.search(name) for name, n in seen.started.items())


def looks_refusal(sentence: str, seen: Optional[Seen], env: Optional[Mapping[str, str]] = None) -> bool:
    """For an answer spoken as it comes: this first sentence says a house action cannot be done, or that the house
    has no such thing, and no tool was called so far, so it waits for the end of the turn (it may be asked once more
    instead)."""
    if not retry_enabled(env) or seen is None:
        return False
    if seen.calls != 0:                 # 7 Dec: other tools only, none of the house's (DENIED_TOOLS)
        return (not _house_looked(seen) and _nothing_done(seen) and denies(sentence)
                and house_request(getattr(seen, "asked", "")) and _test_on("denied_after_other_tools"))
    return bool(refuses(sentence)) or (denies(sentence) and house_request(getattr(seen, "asked", ""))
                                       and _test_on("denied_ask_again"))


_WHAT = {"vacuum": "the robot vacuum", "light": "the lights", "switch": "a switch or plug", "scene": "a scene",
         "timer": "a timer", "timer_left": "the timers", "timer_stop": "cancelling a timer"}


def retry_note(said: str, family: str) -> str:
    """For the agent's chat: the first answer was not said aloud, and the request was asked once more."""
    if family in (DENIED, DENIED_TOOLS):
        return (f"Not said aloud: “{said.strip()}” It said something in the house does not exist without checking with "
                f"the house tools, so Logos asked once more, with thinking, in a fresh conversation, to check first. "
                f"Nothing was changed by the first answer.")
    return (f"Not said aloud: “{said.strip()}” No call for {_WHAT.get(family, 'the house')} went through in that turn, "
            f"so Logos asked once more, with thinking, in a fresh conversation. Nothing was changed by the first answer.")


def could_not(lang: str) -> str:
    return COULD_NOT_FR if lang == "fr" else COULD_NOT


def chat_note(said: str, family: str) -> str:
    """For the agent's chat, after its own post of the exchange: what was not said aloud, and why."""
    what = {"vacuum": "the robot vacuum", "light": "the lights", "switch": "a switch or plug", "scene": "a scene"}.get(family, "the house")
    return (f"Not said aloud: “{said.strip()}” No command for {what} went through in that turn, so the speaker said "
            f"“{COULD_NOT}” instead. Nothing was changed.")


#: Said when an answer claims a timer no tool set, and Logos could not tell from the request what to set (7 Dec).
DID_NOT_SET = {"timer": "I didn't set that timer. Say it again and I'll set it.",
               "alarm": "I didn't set that alarm. Say it again and I'll set it.",
               "reminder": "I didn't set that reminder. Say it again with a time and I'll set a timer."}
DID_NOT_SET_FR = {"timer": "Je n'ai pas lancé ce minuteur. Redis-le et je le lance.",
                  "alarm": "Je n'ai pas réglé ce réveil. Redis-le et je le règle.",
                  "reminder": "Je n'ai pas créé ce rappel. Redis-le avec une durée et je lance un minuteur."}


def did_not_set(said: str, lang: str) -> str:
    """The honest line for a timer, an alarm or a reminder claimed and not set, as the answer named it."""
    s = str(said or "").lower()
    kind = ("alarm" if re.search(r"\b(?:alarms?|r[ée]veils?|alarmes?)\b", s) and not re.search(r"\b(?:timers?|minuteurs?)\b", s)
            else "reminder" if re.search(r"\b(?:remind|reminders?|rappel|rappels|rappellerai)\b", s)
            and not re.search(r"\b(?:timers?|minuteurs?)\b", s) else "timer")
    return (DID_NOT_SET_FR if lang == "fr" else DID_NOT_SET)[kind]


def timer_note(said: str, family: str, instead: str, how: str) -> str:
    """For the agent's chat (and so its session): an answer about timers that no timer tool backed, and what Logos
    said instead. ``how``: ``set`` (Logos set it itself), ``read`` (Logos read the real timers), ``honest``."""
    did = {"set": "so Logos set the timer itself",
           "read": "so Logos read the real timers",
           "honest": "and Logos could not tell what to set, so nothing was set"}.get(how, "")
    tool = "set_timer" if family == "timer" else "list_timers"
    return (f"Not said aloud: “{said.strip()}” No {tool} call went through in that turn, {did}, and said "
            f"“{instead.strip()}” instead. Use set_timer and list_timers for timers; never say one is set or how "
            f"long is left without them.")
