"""The agent knows it may have misheard, and a command that did nothing gets one firmer try (7 Dec).

Three live failures at the house speaker that day, all handed to the household agent (a local model, weak at choosing
tools):

- heard "Turn off Balk." (balcony, clipped): it tried change_routine three times, then said "I don't have the ability
  to turn off devices by name like Balk";
- heard "Turn on kitchen to a hundred percent.": it tried the routines four times, set a 5-second timer and said the
  kitchen was at full brightness;
- heard "It's not a one minute timer" ("start a one minute timer"): it listed the timers.

Two speaker tests (gateway/speaker_tests.py, group Answering, on by default):

- ``misheard_context``: every spoken request handed to the agent ends with a short note from Logos (:func:`note`), in
  the user turn, never the system prompt (that stays the same turn after turn, so the model server keeps it): the words
  came from speech-to-text and may be misheard or cut off; the house's names (the same catalogue Logos matches against,
  fh.house_names: rooms first, 60 at most); which house tool does a light, room or scene; a timer only when one is
  asked for; and Logos's closest guesses (gateway/meaning.py ``near``: the best three that scored below acting).
- ``firm_second_try``: after the agent's turn, :func:`went_wrong` decides whether a command failed: the words look like
  a house command (:func:`command_like`), no house or timer tool did anything in any pass of the request, and the
  answer asks nothing back; or the answer says something was done that no call backs. Then the agent is asked once
  more in the same conversation with :func:`firm_note`, and if that also does nothing and asks nothing, the speaker
  says :func:`honest` ("Sorry, I couldn't do that. Did you mean the balcony light?").

Pure apart from :func:`context` (which reads the house through the quick commands, in a thread, with a short wait).
Nothing here logs or keeps what was said.
"""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from gateway import fast_home as fh

logger = logging.getLogger(__name__)

#: How a turn ended when the speaker said the honest line instead of the agent's answer (voice timings, request records).
OUTCOME = "not_done"
#: The firm try is made only with this much of the speaker's wait left; less, and the honest line is said at once.
FIRM_MIN_S = 5.0
#: The house is read for the names and guesses within this, or they are left out (the turn goes on without them).
CONTEXT_WAIT_S = 1.0
#: What marks a note as Logos's in the person's turn (infra/agent-plugins/logos_note.py PREFIX; a test checks they match).
NOTE_PREFIX = "[Note from Logos, not from your person: "
#: The most of the agent's failed answer quoted back to it.
QUOTE_MAX = 200

#: The house tool for each kind the agent has (claim_guard's families; voice_converse.families_offered).
TOOLS = (("light", "set_lights"), ("scene", "activate_scene"), ("switch", "set_switches"))
#: Tools that did something in the house or the timers (gateway/claim_guard.py _BACKS, by bare name). Reading
#: (list_lights, list_timers) is not doing.
DOING = {"set_lights", "set_switches", "activate_scene", "undo_quick_command", "clean_rooms", "vacuum_control", "control_device",
         "set_timer", "cancel_timer"}
#: Claims of these families with no call behind them make a failure (a timer claim Logos puts right itself).
CLAIMED_FAMILIES = ("vacuum", "light", "switch", "scene")

#: Words of a house command (lights, scenes, switches, timers), on fh.normalise's words (no accents).
_COMMAND = re.compile(r"\b(?:turn|turning|switch|switching|set|dim|dimmer|brighten|brighter|darker|percent|scenes?|"
                      r"timers?|alarms?|lights?|lamps?|allume\w*|rallume|eteins|eteindre|eteignez|eteint|lumieres?|"
                      r"lampes?|minuteurs?|ambiance)\b")
#: On, off or a level, beside a house name ("Balk off", "balcony on").
_STATE = re.compile(r"\b(?:on|off|up|down|full|half|max)\b")
#: Words that turn a request around. A bare "not" is not one: "It's not a one minute timer" was "Start a one minute
#: timer" (a "not" in a request Logos can act on is gateway/meaning.py's and fast_home's to refuse).
_TURNED = re.compile(r"\b(?:dont|do not|doesnt|never|leave|keep|without|no need|ne|pas|jamais)\b")


@dataclass
class Context:
    """The house as the agent is told it: ``names`` (fh.house_names) and ``guesses`` (meaning.Guess, best first)."""
    names: Dict[str, List[str]] = field(default_factory=dict)
    guesses: List[Any] = field(default_factory=list)

    @property
    def flat(self) -> List[str]:
        return [n for names in self.names.values() for n in names]


async def context(app: Any, agent: str, definition: Mapping[str, Any], words: str,
                  wait: float = CONTEXT_WAIT_S) -> Context:
    """The house's names and Logos's guesses for ``words`` (FastHome.house_context), or an empty Context: no quick
    commands here, the house not read within ``wait``, or anything going wrong. Never raises."""
    fast = app.get("fast_home") if app is not None else None
    if fast is None or not hasattr(fast, "house_context"):
        return Context()
    try:
        names, guesses = await asyncio.wait_for(asyncio.to_thread(fast.house_context, agent, words, definition), wait)
        return Context(dict(names or {}), list(guesses or []))
    except asyncio.TimeoutError:
        logger.info("misheard: the house was not read in %.1fs: the agent is told no names", wait)
    except Exception as e:
        logger.info("misheard: no names for the agent (%s)", type(e).__name__)
    return Context()


def _tools(families: Iterable[str]) -> List[str]:
    have = set(families)
    return [tool for fam, tool in TOOLS if fam in have]


def _or(items: Sequence[str], word: str = "or") -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" {word} " + items[-1]


_KINDS = {"en": {"rooms": "rooms", "scenes": "scenes", "switches": "switches", "lights": "lights"},
          "fr": {"rooms": "pièces", "scenes": "scènes", "switches": "interrupteurs", "lights": "lumières"}}


def _names(ctx: Context, lang: str) -> str:
    kinds = _KINDS.get(lang, _KINDS["en"])
    colon = " :" if lang == "fr" else ":"
    return "; ".join(f"{kinds.get(k, k)}{colon} {', '.join(v)}" for k, v in ctx.names.items() if v)


def guesses_text(ctx: Context, lang: str = "en") -> str:
    """"Logos's closest guesses: balcony light off; kitchen lights off." ("" with none)."""
    if not ctx.guesses:
        return ""
    said = "; ".join(g.does for g in ctx.guesses[:3])
    return f"Suppositions de Logos : {said}." if lang == "fr" else f"Logos's closest guesses: {said}."


def note(lang: str, ctx: Context, families: Iterable[str]) -> str:
    """The note that ends a spoken request handed to the agent (speaker test ``misheard_context``), in its language."""
    fr = lang == "fr"
    tools = _tools(families) if ctx.names else []
    parts = ["Ces mots viennent de la reconnaissance vocale de l'enceinte : ils peuvent être mal entendus ou coupés."
             if fr else "These words came from the speaker's speech-to-text and may be misheard or cut off."]
    if ctx.names:
        parts.append(f"Noms de la maison : {_names(ctx, 'fr')}." if fr else f"Names in this house: {_names(ctx, 'en')}.")
    if tools:
        parts.append(f"Lumières, pièces et scènes : avec {_or(tools, 'ou')}." if fr else
                     f"Do a light, room or scene request with {_or(tools)}.")
    parts.append("Ne lance un minuteur que s'il est demandé." if fr else "Set a timer only when one is asked for.")
    g = guesses_text(ctx, lang)
    if g:
        parts.append(g)
    return NOTE_PREFIX + " ".join(parts) + "]"


def with_note(asked: str, text: str) -> str:
    """The person's turn with Logos's note after it (the plugins that quote the words take it off again)."""
    return f"{asked}\n\n{text}" if text else asked


def _quote(said: str) -> str:
    s = " ".join(str(said or "").split())
    return s if len(s) <= QUOTE_MAX else s[:QUOTE_MAX - 1].rstrip() + "…"


def firm_note(lang: str, words: str, said: str, why: str, ctx: Context, timer_asked: bool,
              families: Iterable[str] = ("light", "scene")) -> str:
    """The note of the one firm second try (speaker test ``firm_second_try``): the words heard, that they may be
    misheard, what went wrong (``why``: ``nothing`` or ``claimed``), Logos's guesses, and the rule: do one of them with
    the house tool now, or ask one short question. In English (the agent answers in the person's language)."""
    tools = _or(_tools(families) or ["the house tools"])
    wrong = (f"You said “{_quote(said)}” without doing it: no tool call backs it." if why == "claimed" else
             f"Your answer was “{_quote(said)}”, and no tool changed anything." if said.strip() else
             "No tool changed anything.")
    g = guesses_text(ctx, "en")
    timers = ("They asked for a timer: set it with set_timer." if timer_asked else "No timers, they did not ask for one.")
    answer = " Answer in French." if lang == "fr" else ""
    return (f"{NOTE_PREFIX}Once more, firmly. The words heard were “{_quote(words)}”. They came from speech-to-text "
            f"and may be misheard or cut off. {wrong} {g + ' ' if g else ''}Now do ONE thing: do what they most likely "
            f"meant with {tools}, or ask them one short question (for example “Did you mean the balcony?”). No "
            f"excuses, no routines. {timers}{answer}]")


def command_like(words: str, names: Iterable[str] = ()) -> bool:
    """The words look like a house command: a command word (turn, switch, set, dim, brighter, percent, scene, timer,
    light; allume, éteins, minuteur …), or one of the house's names beside on, off or a level. Never a question
    (claim_guard.asks: a polite command with a question mark is a command), nor words that turn a request round
    ("don't", "leave", "never"), nor chit-chat."""
    from gateway import claim_guard
    s = fh.normalise(words)
    if not s or claim_guard.asks(words) or _TURNED.search(s):
        return False
    if _COMMAND.search(s):
        return True
    names = [n for n in names if n]
    return bool(names) and bool(_STATE.search(s)) and fh.shares_a_name(s.split(), names)


#: A reply that opens by turning the agent's question down ("No, I was asking about humidity", "Non, …").
_DECLINES = re.compile(r"^(?:no|nope|nah|non|not)\b")


def judged(question: str, reply: str) -> str:
    """The words a reply to the agent's own question is judged by: the question with the reply ("I meant that." to
    "Would you like me to turn on the balcony light?" is that command), or the reply alone when it turns the question
    down (19 Dec: "No, I was asking about humidity" after "… check what your heating is currently set to?" was read
    as a command by the question's "set", and a right answer was replaced by "Sorry, I couldn't do that.")."""
    if not question or _DECLINES.match(fh.normalise(reply)):
        return reply
    return f"{question} {reply}"


def did_something(seens: Iterable[Any]) -> bool:
    """A tool of any pass of the request did something in the house or the timers, and did not fail."""
    from gateway import claim_guard
    for seen in seens:
        for name, n in getattr(seen, "started", {}).items():
            if n > seen.failed.get(name, 0) and claim_guard._bare(name) in DOING:
                return True
    return False


def asks_back(said: str) -> bool:
    """The answer asks the person something (an offer of more help is not a question back)."""
    from gateway import voice_converse as vc
    s = vc.drop_offers(vc.spoken(said or "")) if vc.has_offer(said or "") else vc.spoken(said or "")
    return vc.expects_reply(s)


def went_wrong(outcome: str, said: str, seens: Sequence[Any], words: str, names: Iterable[str] = ()) -> str:
    """Why a spoken command failed in the agent's hands, or "": ``claimed`` (the answer says a house action was done
    that no call of the turn backs) or ``nothing`` (a command, no house or timer tool did anything, and the answer asks
    nothing back). Only for a turn followed to its end (the last pass's calls known), answered ``ok``, never "[not for
    me]" or "[need more]"."""
    from gateway import claim_guard
    if outcome != "ok" or not seens or not getattr(seens[-1], "complete", False):
        return ""
    low = str(said or "").lower()
    if "[not for me]" in low or "[need more]" in low:
        return ""
    if not command_like(words, names):
        return ""
    try:
        family = claim_guard.unbacked(said, seens[-1])
    except Exception:
        family = ""
    if family in CLAIMED_FAMILIES:
        return "claimed"
    if family in claim_guard.TIMER_FAMILIES:
        return ""                     # a timer claimed and not set: Logos sets it, or reads the real ones (timers_api)
    if did_something(seens) or asks_back(said):
        return ""
    return "nothing"


#: Said when the firm try did nothing either (or a retry had run already): no excuse, and the best guess asked about.
HONEST = {"en": "Sorry, I couldn't do that.", "fr": "Désolé, je n'ai pas pu le faire."}


def honest(lang: str, guess: Any = None) -> str:
    """"Sorry, I couldn't do that. Did you mean the balcony light?", or the first sentence alone with no guess."""
    fr = lang == "fr"
    line = HONEST["fr" if fr else "en"]
    if guess is None:
        return line
    return f"{line} Tu voulais dire : {guess.plain} ?" if fr else f"{line} Did you mean {guess.name}?"


def chat_note(said: str, line: str = "") -> str:
    """For the agent's chat (and so its session): what was not said aloud, and what Logos did instead."""
    if line:
        return (f"Not said aloud: “{_quote(said)}” Nothing in the house changed, so the speaker said “{line}” "
                f"instead. Nothing was changed.")
    return (f"Not said aloud: “{_quote(said)}” Nothing in the house changed in that turn, so Logos asked once more, "
            f"firmly, with its closest guesses.")
