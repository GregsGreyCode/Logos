"""Which tools make a speaker answer private (Voice decision D2, enforced by Logos since 3 Dec).

D2 (gateway/presence.py, docs/voice.md): private details are said out loud at the house speaker only while their
person's phone is home. Until 3 Dec that was only an instruction to the model (presence.rule); a model that ignored
it read the details out. Now Logos watches the tools the agent calls during the speaker turn (hermes's
``tool.started`` events, gateway/hermes_client.py): when one of them reads or writes someone's private things and
private details may not be said, the answer is not spoken. The speaker says a fixed line (:func:`held_line`) and
the whole answer is in the agent's chat (infra/agent-plugins/logos-speaker-chat posts every speaker exchange there,
in the agent's own home room). The instruction stays too.

Private (hermes names an MCP server's tools ``mcp_<server>_<tool>``):

- **Mail**: every tool of the mail service (``mcp_mail_*``), for any agent.
- **Calendar** (``mcp_calendar_*``), for a person's agent (not the household one): it sees its person's own
  calendar and the other people's, and a tool's call does not show which calendar it touched. Except the
  shared ones only: ``list_calendars`` and the Birthdays and Anniversaries tools. The household agent sees only
  the shared calendars (household, other, birthdays, anniversaries) and busy times, so its calendar is not private.
- **Private calendars' names** (approved 4 Dec), for any agent: since 3 Dec a person has private event-type
  calendars (their own, and others' shared with them "and their agent"), and ``list_calendars`` names them. Its
  result is watched too (hermes's ``tool.completed`` preview): it counts its private calendars first
  (``"private_calendars": n``, each one marked ``"private": true``), and a turn whose list named one is held. A
  list of the shared calendars and people's own only is said as usual.
- **A person's agent's own memory of them**: past chats (``session_search``), the files they sent it
  (``vault_search``), and its brain read as files (``read_file`` / ``search_files`` on a path under ``brain``).
  The household agent's are household things.

Not private: lists, lights, timers, weather, the web, the household calendar, birthdays, the noticeboard.

What this cannot catch: a private fact the model already has without calling a tool this turn (its memory and
brain index in its instructions, an earlier turn of the same speaker session). The instruction is all there is
for those.

**The chat post alerts** (approved 3 Dec): the speaker has just told the person the answer is in their chat, so the
plugin posts a held answer as a normal message that alerts the phone, not its usual quiet notice. Each speaker turn's
watch is kept here (:data:`TURNS`, by agent and speaker session); as the plugin posts the exchange it asks Logos
whether that turn was held (``op: speaker_held`` on the fast-home path, gateway/fast_home_api.py). The watch has seen
the private tool well before the plugin asks (the agent still had to write its answer after the tool), and the
answer does not depend on the model.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

MAIL_PREFIX = "mcp_mail_"
CALENDAR_PREFIX = "mcp_calendar_"
#: Calendar tools that touch only the shared calendars (gateway/calendar_service.py TOOLS).
SHARED_CALENDAR_TOOLS = frozenset({
    "list_calendars", "add_birthday", "change_birthday", "remove_birthday",
    "add_anniversary", "change_anniversary", "remove_anniversary",
})
#: A person's own event types (gateway/agent_prefs.py, the logos-prefs plugin): their private further calendars.
EVENT_TYPE_TOOLS = frozenset({"add_calendar", "change_calendar"})
#: A person's agent's memory of its person.
PERSONAL_MEMORY_TOOLS = frozenset({"session_search", "vault_search"})
FILE_TOOLS = frozenset({"read_file", "search_files"})

OUTCOME = "private_held"
HELD = {
    "en": {"yours": "That's private, so I've put it in your chat.", "chat": "That's private: it's in the chat."},
    "fr": {"yours": "C'est privé, je l'ai mis dans ta conversation.", "chat": "C'est privé : c'est dans la conversation."},
}


LIST_CALENDARS = CALENDAR_PREFIX + "list_calendars"
#: list_calendars' count of private calendars in its result (gateway/calendar_service.py ``calendars``), its first
#: key; the result reaches the gateway as hermes's preview JSON of ``{"result": "<the text>"}``, so quotes may be
#: escaped.
_PRIVATE_COUNT = re.compile(r'\\*"private_calendars\\*"\s*:\s*(\d+)')


def household(definition: Mapping[str, Any]) -> bool:
    return (definition or {}).get("role") == "household"


def private_tool(name: str, definition: Mapping[str, Any], preview: str = "") -> bool:
    """Whether a call of tool ``name`` (``preview``: hermes's short view of its main argument) by this agent reads or
    writes someone's private things."""
    name = str(name or "")
    if name.startswith(MAIL_PREFIX):
        return True
    if household(definition):
        return False
    if name.startswith(CALENDAR_PREFIX):
        return name[len(CALENDAR_PREFIX):] not in SHARED_CALENDAR_TOOLS
    if name in PERSONAL_MEMORY_TOOLS or name in EVENT_TYPE_TOOLS:
        return True
    if name in FILE_TOOLS:
        p = str(preview or "").lower()
        return p.startswith("brain") or "/brain" in p
    return False


def private_result(name: str, preview: str = "") -> bool:
    """Whether a tool's result (``preview``: hermes's first 500 characters of it, ``tool.completed``) names a private
    thing. Only list_calendars: it names the calendars the agent may use, and a person's event types among them are
    private (their names can say something private). It counts them first in its result; a result without the count
    (not this calendar service's, or cut) is taken as private."""
    if str(name or "") != LIST_CALENDARS:
        return False
    m = _PRIVATE_COUNT.search(str(preview or ""))
    return m is None or int(m.group(1)) > 0


class Watch:
    """One speaker turn: told each tool call and result; ``held`` once a private one was made (or a result named a
    private calendar) while private details may not be said. Never keeps the calls or results themselves."""

    def __init__(self, definition: Optional[Mapping[str, Any]], private_ok: bool) -> None:
        self.definition = definition or {}
        self.private_ok = bool(private_ok)
        self.held = False

    def see(self, tool: Any, preview: Any = "") -> bool:
        if not self.private_ok and not self.held and private_tool(str(tool or ""), self.definition, str(preview or "")):
            self.held = True
        return self.held

    def result(self, tool: Any, preview: Any = "") -> bool:
        """Told each tool's result as it completes: held too when it names a private thing (:func:`private_result`)."""
        if not self.private_ok and not self.held and private_result(str(tool or ""), str(preview or "")):
            self.held = True
        return self.held


def held_line(lang: str, recognised: bool, definition: Optional[Mapping[str, Any]] = None) -> str:
    """What the speaker says instead of a private answer. "Your chat" only to the recognised person of their own
    agent (its home room is theirs); the household agent's home room is everyone's."""
    words = HELD.get(lang, HELD["en"])
    return words["yours" if recognised and not household(definition or {}) else "chat"]


class Turns:
    """The watch of each speaker session's latest turn, by (agent, session id), for the agent's logos-speaker-chat
    plugin to ask about as it posts the exchange. Kept KEEP_S; only whether it was held is ever told."""

    KEEP_S = 900.0

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._turns: Dict[Tuple[str, str], Tuple[float, Watch]] = {}

    def start(self, agent: str, session_id: str, watch: Watch) -> None:
        now = self.clock()
        for k in [k for k, (t, _) in self._turns.items() if now - t > self.KEEP_S]:
            del self._turns[k]
        self._turns[(str(agent), str(session_id))] = (now, watch)

    def held(self, agent: str, session_id: str) -> bool:
        got = self._turns.get((str(agent), str(session_id)))
        return got is not None and self.clock() - got[0] <= self.KEEP_S and bool(got[1].held)

    def clear(self) -> None:
        self._turns.clear()


TURNS = Turns()
