"""Which tools make a speaker answer private (Voice decision D2, enforced by Logos since 3 Dec).

D2 (gateway/presence.py, docs/speaker.md): private details are said out loud at the house speaker only while their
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
  shared ones only: ``list_calendars`` and the Birthdays and Anniversaries tools. The household agent reads its
  people's own calendars in full too (``list_events``; ``find_free_time`` gives free times, no titles), so for it the
  tool is not private as called but by its result (see below): its ``list_events`` result leads with
  ``"people_events": n``, how many events it returns in full from people's own calendars (not Household, Other,
  Birthdays or Anniversaries, not busy times), and a turn is held when n is above 0 or missing. At the speaker the
  calendar service gives the household agent its people's calendars as busy times (n is 0) unless the call says
  ``people: "full"``, which the model uses when asked what a named person is doing (the short prompt says so). So
  "what's on today?" is spoken, and so is a day with no one's own event in it.
- **Private calendars' names** (approved 4 Dec), for any agent: since 3 Dec a person has private event-type
  calendars (their own, and others' shared with them "and their agent"), and ``list_calendars`` names them. Its
  result is watched too (hermes's ``tool.completed`` preview): it counts its private calendars first
  (``"private_calendars": n``, each one marked ``"private": true``), and a turn whose list named one is held. A
  list of the shared calendars and people's own only is said as usual.
- **A person's agent's own memory of them**: past chats (``session_search``), the files they sent it
  (``vault_search``), and its brain read as files (``read_file`` / ``search_files`` on a path under ``brain``).
  The household agent's are household things.

Not private: lists, lights, timers, weather, the web, birthdays, the noticeboard.

What this cannot catch: a private fact the model already has without calling a tool this turn (its memory and
brain index in its instructions, an earlier turn of the same speaker session). The instruction is all there is
for those.

**The chat post alerts** (approved 3 Dec): the speaker has just told the person the answer is in their chat, so the
plugin posts a held answer as a normal message that alerts the phone, not its usual quiet notice. Each speaker turn's
watch is kept here (:data:`TURNS`, by agent and speaker session); as the plugin posts the exchange it asks Logos
whether that turn was held (``op: speaker_held`` on the fast-home path, gateway/fast_home_api.py). The watch has seen
the private tool well before the plugin asks (the agent still had to write its answer after the tool), and the
answer does not depend on the model.

**Private requests go to the person's own chat with Home** (4 Dec, approved by the household admin). Home's speaker
exchanges are posted in the household's shared room. A turn that was private to the person asking is posted in that
person's own chat with Home instead (gateway/speaker_private.py finds or makes it), when all of these hold:

- the speaker recognised the voice for certain (voice prints: ``Who.known``), so it is known whose request it was;
- the turn was **personal** (:meth:`Watch.personal`): a tool :func:`private_tool` treats as someone's private things,
  a ``list_calendars`` result naming a private calendar, a household agent's ``list_events`` result with events from
  people's own calendars, a turn held as private, or, for the household agent (whose calendar is the household's), one of the tools that act for the one person asking (:func:`personal_tool`: their
  energy budget and calendar drafts, their reminders: hermes's ``cronjob_manage``, or ``cronjob``);
- the person's switch, Settings › Speaker › "Private requests go to my chat with Home", is on (the default);
- they have joined that chat (until then, the shared room as before; Settings › Speaker offers to join it).

A household-wide request (the lights, the shared lists, the household calendar, timers) or a voice not recognised for
certain stays in the shared room. Whether a turn was personal does not depend on the words, only on the tools the
agent called, as for D2. The watch keeps whether, never what.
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
#: What is set up for a person (gateway/agent_setup.py, the logos-prefs plugin): their mailboxes by address.
SETUP_TOOLS = frozenset({"setup_status"})
#: A person's agent's memory of its person.
PERSONAL_MEMORY_TOOLS = frozenset({"session_search", "vault_search"})
FILE_TOOLS = frozenset({"read_file", "search_files"})

#: For the household agent only: tools that act for the one person asking (its calendar service's "your person": the
#: energy budget, the drafts) and reminders (hermes's routines tool: "remind me at five"). Their result is that person's,
#: not the household's, though not private enough to hold an answer from the speaker.
PERSONAL_CALENDAR_TOOLS = frozenset({
    "energy_load", "energy_check", "protect_rest", "suggest_energy_rules", "untagged_events", "set_kind",
    "propose_event", "list_drafts", "accept_draft", "discard_draft", "undo_draft",
})
REMINDER_TOOLS = frozenset({"cronjob", "cronjob_manage"})            # the framework names it cronjob_manage; older ones cronjob

OUTCOME = "private_held"
HELD = {
    "en": {"yours": "That's private, so I've put it in your chat.", "chat": "That's private: it's in the chat."},
    "fr": {"yours": "C'est privé, je l'ai mis dans ta conversation.", "chat": "C'est privé : c'est dans la conversation."},
}


#: The household agent's one calendar tool that lists the household's people's own events (titles, places): private by
#: its result, not as called (:func:`private_result`).
LIST_EVENTS = CALENDAR_PREFIX + "list_events"
#: What the household agent remembers of a past turn, which may hold what it read of a person's calendar.
HOUSEHOLD_PRIVATE_TOOLS = frozenset({"session_search"})
#: list_events' count of events in full from people's own calendars, the first key of its result (household agent only).
_PEOPLE_EVENTS = re.compile(r'\\*"people_events\\*"\s*:\s*(\d+)')
LIST_CALENDARS = CALENDAR_PREFIX + "list_calendars"
#: list_calendars' count of private calendars in its result (gateway/calendar_service.py ``calendars``), its first
#: key; the result reaches the gateway as hermes's preview JSON of ``{"result": "<the text>"}``, so quotes may be
#: escaped.
_PRIVATE_COUNT = re.compile(r'\\*"private_calendars\\*"\s*:\s*(\d+)')


def household(definition: Mapping[str, Any]) -> bool:
    return (definition or {}).get("role") == "household"


def one_form(name: Any) -> str:
    """A tool's name with single underscores: hermes writes an MCP tool ``mcp__<server>__<tool>`` in some places and
    ``mcp_<server>_<tool>`` in others (9 Dec), and a private tool is private under either."""
    name = str(name or "")
    while "__" in name:
        name = name.replace("__", "_")
    return name


def private_tool(name: str, definition: Mapping[str, Any], preview: str = "") -> bool:
    """Whether a call of tool ``name`` (``preview``: hermes's short view of its main argument) by this agent reads or
    writes someone's private things."""
    name = one_form(name)
    if name.startswith(MAIL_PREFIX):
        return True
    if household(definition):
        return name in HOUSEHOLD_PRIVATE_TOOLS          # its past chats may hold what it read of a person's calendar
    if name.startswith(CALENDAR_PREFIX):
        return name[len(CALENDAR_PREFIX):] not in SHARED_CALENDAR_TOOLS
    if name in PERSONAL_MEMORY_TOOLS or name in EVENT_TYPE_TOOLS or name in SETUP_TOOLS:
        return True
    if name in FILE_TOOLS:
        p = str(preview or "").lower()
        return p.startswith("brain") or "/brain" in p
    return False


def personal_tool(name: str, definition: Mapping[str, Any], preview: str = "") -> bool:
    """Whether a call of tool ``name`` by this agent is about the one person asking, not the household: a
    :func:`private_tool`, or for the household agent one of :data:`PERSONAL_CALENDAR_TOOLS` / :data:`REMINDER_TOOLS`."""
    name = one_form(name)
    if private_tool(name, definition, preview):
        return True
    if not household(definition):
        return False
    if name.startswith(CALENDAR_PREFIX):
        return name[len(CALENDAR_PREFIX):] in PERSONAL_CALENDAR_TOOLS
    return name in REMINDER_TOOLS


def private_result(name: str, preview: str = "", definition: Optional[Mapping[str, Any]] = None) -> bool:
    """Whether a tool's result (``preview``: hermes's first 500 characters of it, ``tool.completed``) names a private
    thing. Only list_calendars: it names the calendars the agent may use, and a person's event types among them are
    private (their names can say something private). It counts them first in its result; a result without the count
    (not this calendar service's, or cut) is taken as private. The household agent's ``list_events`` too: private when
    it returned events in full from people's own calendars (``people_events``), or does not say how many."""
    if household(definition or {}) and one_form(name) == LIST_EVENTS:
        m = _PEOPLE_EVENTS.search(str(preview or ""))
        return m is None or int(m.group(1)) > 0
    if one_form(name) != LIST_CALENDARS:
        return False
    m = _PRIVATE_COUNT.search(str(preview or ""))
    return m is None or int(m.group(1)) > 0


def judged(name: Any, definition: Mapping[str, Any]) -> bool:
    """Whether a call of this tool is judged by its result: ``list_calendars`` (any agent) and the household agent's
    ``list_events``. The turn is held from the call until a completed result says nothing private."""
    name = one_form(name)
    return name == LIST_CALENDARS or (household(definition) and name == LIST_EVENTS)


class Watch:
    """One speaker turn: told each tool call and result; ``held`` once a private one was made (or a result named a
    private calendar) while private details may not be said. Never keeps the calls or results themselves."""

    def __init__(self, definition: Optional[Mapping[str, Any]], private_ok: bool) -> None:
        self.definition = definition or {}
        self.private_ok = bool(private_ok)
        self._held = False
        self._open = 0              # calls judged by their result (:func:`judged`) that have started and not completed
        self.mine = False           # a personal tool or result was seen (whatever private_ok): see personal
        self.who = ""               # the person recognised by voice for certain (voice_converse sets it), else ""

    @property
    def held(self) -> bool:
        """Held once a private tool was called or a result named a private thing; also while a call judged by its result
        has started and no completed result cleared it (a call hermes reports as failed never completes: held)."""
        return self._held or (not self.private_ok and self._open > 0)

    @held.setter
    def held(self, value: bool) -> None:
        self._held = bool(value)

    @property
    def personal(self) -> bool:
        """The turn was about the one person asking: a personal tool or result, or held as private."""
        return self.mine or self.held

    def see(self, tool: Any, preview: Any = "") -> bool:
        tool, preview = str(tool or ""), str(preview or "")
        if not self.mine and personal_tool(tool, self.definition, preview):
            self.mine = True
        if judged(tool, self.definition):
            self._open += 1             # armed now; a completed result with nothing private in it clears it
        if not self.private_ok and not self._held and private_tool(tool, self.definition, preview):
            self._held = True
        return self._held

    def result(self, tool: Any, preview: Any = "") -> bool:
        """Told each tool's result as it completes: held too when it names a private thing (:func:`private_result`)."""
        if judged(str(tool or ""), self.definition) and self._open:
            self._open -= 1
        named = private_result(str(tool or ""), str(preview or ""), self.definition)
        if named:
            self.mine = True
        if not self.private_ok and not self._held and named:
            self._held = True
        return self.held


def held_line(lang: str, recognised: bool, definition: Optional[Mapping[str, Any]] = None, own_chat: bool = False) -> str:
    """What the speaker says instead of a private answer. "Your chat" only to the recognised person of their own
    agent (its home room is theirs), or of the household agent when the answer goes to their own chat with it
    (``own_chat``: gateway/speaker_private.py); else the household agent's home room is everyone's."""
    words = HELD.get(lang, HELD["en"])
    return words["yours" if recognised and (own_chat or not household(definition or {})) else "chat"]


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

    def get(self, agent: str, session_id: str) -> Optional[Watch]:
        got = self._turns.get((str(agent), str(session_id)))
        return got[1] if got is not None and self.clock() - got[0] <= self.KEEP_S else None

    def held(self, agent: str, session_id: str) -> bool:
        w = self.get(agent, session_id)
        return w is not None and bool(w.held)

    def clear(self) -> None:
        self._turns.clear()


TURNS = Turns()
