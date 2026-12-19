"""Settings › Permissions: what each agent may read and do, ability by ability, worked out from the rules in force
(stage 1, 3 Dec). Stage 2 (4 Dec): the household admin may lower cells, area by area, calendars first; the household's
permissions table (gateway/permission_table.py) keeps what they chose, and the service enforces it (for calendars:
gateway/calendar_host.apply_levels, in what the calendar service is given; for Email (reading, "Save drafts in the
mailbox") and the Calendar's "Calendar events from email", the mail service: gateway/mail_host.service_config; the lights,
scenes and lists, the house service; the speaker, Logos itself). The rest, one cell at a time: web search (the web
reader), timers, the skills library and the homelab menu (Logos itself, at each call), what it sends other agents (the
noticeboard), the homelab's alerts and Ask Claude (a file their service reads at each call). Every other cell is a fixed
rule or says why it cannot be changed here (``NOT_HERE``); docs/permissions.md, "What is still not editable, and why".

The grid is computed from the same functions and settings the services use (``uses_mail``, ``calendars_for``,
``house_service`` domains, ``web_host``, ...), with each agent's definition loaded exactly as ``logos-agent up`` loads it
(:meth:`gateway.agent_runtime.AgentRuntime.load`: the definition, the dashboard's settings, the ``.local.yaml`` files and
the household's add-ons). Where a rule lives only inside a separate service, its config is read the same way that
service reads it, and a unit test pins the two together (tests/unit/test_permissions.py).

Each cell is one level of a fixed scale (``LEVELS``), with what it allows in one sentence, where it is enforced, where its
value comes from, and, for a rule that can never be raised, the reason; and how strongly it holds (``STRENGTHS``: Locked,
Checked, Setting, Told; the weakest of its parts). docs/permissions.md has the scale,
the areas and the plan for stages 2 and 3.

    GET /api/v2/permissions[?household=<id>]   {scale, agents, areas, admin, editable, household, households, changes}
    GET /api/v2/permissions/origins            {kinds, job_labels, agents: [{name, display_name, day, week, why, jobs, how, changed}]}: counts only
    PUT /api/v2/permissions   {household?, agent, cell, level} or {household?, changes: [{agent, cell, level}]}
                              (admin only) -> the new grid, with what changed (``done``) for Undo

Who sees what: a person sees the agents they may use (their own and the household's); whoever manages Logos sees all,
household by household when there is more than one (``household``: the one shown; ``households``: those they may pick).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, List, Mapping, Optional

from gateway.auth import rbac

logger = logging.getLogger(__name__)

# The scale, weakest first. A cell is one of these.
LEVELS = [
    {"id": "none", "name": "No access", "short": "It cannot see or do this."},
    {"id": "read", "name": "Read", "short": "It can look, never change anything."},
    {"id": "suggest", "name": "Suggest", "short": "It prepares; a person approves or does it themselves."},
    {"id": "tell", "name": "Act and tell", "short": "It does it, then says what it did."},
    {"id": "act", "name": "Act", "short": "It does it on its own, without saying each time."},
]
LEVEL_IDS = [lv["id"] for lv in LEVELS]

# How strongly a cell holds, hardest first (3 Dec): which rules are real and which are only words to the AI. A cell is
# made of parts (what it promises, piece by piece), each with its own strength; the cell has its weakest part's.
STRENGTHS = [
    {"id": "locked", "name": "Locked", "short": "Impossible: nothing in Logos leaves a way to do anything else."},
    {"id": "checked", "name": "Checked", "short": "A Logos service checks who is asking and refuses anything else."},
    {"id": "setting", "name": "Setting", "short": "Holds because of the agent's settings: changing a setting changes it."},
    {"id": "told", "name": "Told", "short": "Only an instruction to the AI: nothing checks it."},
]
STRENGTH_IDS = [s["id"] for s in STRENGTHS]


def part(what: str, strength: str, where: str) -> Dict[str, str]:
    """One promise of a cell, how strongly it holds and what holds it."""
    assert strength in STRENGTH_IDS, strength
    return {"what": what, "strength": strength, "where": where}


def weakest(parts: List[Mapping[str, str]]) -> str:
    return max((p["strength"] for p in parts), key=STRENGTH_IDS.index)


def cell(level: str, allows: str, enforced: str, source: str, *, parts: List[Dict[str, str]], locked: bool = False,
         why: str = "", note: str = "", gaps: Optional[List[Dict[str, str]]] = None,
         unchosen: bool = False) -> Dict[str, Any]:
    """``parts``: what the cell promises, each with its strength; the cell's ``strength`` is the weakest. ``gaps``: what
    the cell's check does not catch, each with what it rests on instead (shown in the details, not counted).
    ``unchosen``: the level is held but there is nothing for it to work on yet (no switch or plug ticked): the page
    shows "Nothing chosen" in place of the level's name and counts the cell as No access; the level itself is unchanged."""
    assert level in LEVEL_IDS, level
    assert parts, "every cell says how strongly it holds"
    return {"level": level, "allows": allows, "enforced": enforced, "source": source,
            "locked": locked, "lock_reason": why if locked else "", "note": note, "unchosen": unchosen,
            "strength": weakest(parts), "parts": parts, "gaps": gaps or []}


def setting_off(g: "Agent", what: str, *paths: str) -> Dict[str, str]:
    """The part of a "No access" that holds only because a setting is off (or not there)."""
    return part(what, "setting", g.src(*paths) if paths else f"agents/{g.name}.yaml")


def told_tell(where: str = "the agent's own instructions (its soul)") -> Dict[str, str]:
    return part("Says what it did afterwards.", "told", where)


def kind_of(agent: Mapping[str, Any]) -> str:
    """``household`` (the household's agent), ``person`` (one person's), ``test`` or ``other``."""
    if agent.get("role") == "household":
        return "household"
    if agent.get("role") == "test":
        return "test"
    owners = agent.get("owners")
    if isinstance(owners, str):
        owners = [owners]
    return "person" if isinstance(owners, list) and len([o for o in owners if str(o).strip()]) == 1 else "other"


class Facts:
    """What the derivation needs beyond one agent's definition: every agent (the walls between households, the
    household agent's people), the environment (where the services' files are), and the sites each agent may reach."""

    def __init__(self, agents: Mapping[str, Mapping[str, Any]], env: Mapping[str, str],
                 sites: Optional[Mapping[str, Mapping[str, Any]]] = None,
                 levels: Optional[Mapping[str, Mapping[str, str]]] = None):
        self.agents = agents
        self.env = env
        self.sites = sites or {}
        self.levels = levels or {}          # the permissions table's overrides, {agent: {cell: level}}
        from gateway import households
        try:
            self.homes = households.homes(env, agents)
        except Exception:                       # a broken households file: the services refuse too; say none
            self.homes = {}
        self._mail: Dict[str, List[dict]] = {}

    def levels_of(self, name: str) -> Dict[str, str]:
        """One agent's overrides, as the services get them: a calendar not read is not changed either, and email not
        read is neither drafted from nor looked at for dates (gateway/mail_host.service_config)."""
        lv = dict(self.levels.get(name) or {})
        for group in ("own", "household", "other"):
            if lv.get(f"calendar.{group}_read") == "none":
                lv[f"calendar.{group}_write"] = "none"
        if lv.get("email.read") == "none":
            lv["email.draft"] = lv["calendar.from_email"] = "none"
        return lv

    def mailboxes(self, person: str) -> List[dict]:
        if person not in self._mail:
            from gateway import mail_host
            try:
                self._mail[person] = [b for b in mail_host.boxes_of(self.env, person) if mail_host.usable(b)]
            except OSError:
                self._mail[person] = []
        return self._mail[person]

    def people(self) -> List[str]:
        """Everyone who could have a calendar account: the agents' people and the household's members."""
        out = set()
        for a in self.agents.values():
            cal = a.get("calendar") or {}
            if cal.get("person"):
                out.add(str(cal["person"]))
            for who in (cal.get("free_busy") or {}):
                out.add(str(who))
            owners = a.get("owners")
            for o in ([owners] if isinstance(owners, str) else owners or []):
                out.add(str(o).strip().lower())
        out.update((self.homes or {}).keys())
        return sorted(p for p in out if p)


# ── the areas ─────────────────────────────────────────────────────────────────────────────────────────────────────

AREAS: List[Dict[str, Any]] = []


def area(aid: str, name: str):
    entry = {"id": aid, "name": name, "abilities": []}
    AREAS.append(entry)

    def ability(abid: str, abname: str):
        def wrap(fn: Callable[..., Dict[str, Any]]) -> Callable[..., Dict[str, Any]]:
            entry["abilities"].append({"id": f"{aid}.{abid}", "name": abname, "fn": fn})
            return fn
        return wrap
    return ability


# ── where a value comes from ──────────────────────────────────────────────────────────────────────────────────────

def _get(d: Any, path: str) -> Any:
    cur = d
    for k in path.split("."):
        if not isinstance(cur, Mapping) or k not in cur:
            return None
        cur = cur[k]
    return cur


def _has(d: Any, path: str) -> bool:
    cur = d or {}
    for k in path.split("."):
        if not isinstance(cur, Mapping) or k not in cur:
            return False
        cur = cur[k]
    return True


def _show(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(str(x) for x in v) + "]"
    if isinstance(v, Mapping):
        return "{" + ", ".join(str(k) for k in v) + "}"
    return str(v)


class Agent:
    """One agent as the derivation sees it: its name, its definition as loaded (``AgentRuntime.load``), and, when known,
    the layers it was made of (to say which file or setting a value came from)."""

    def __init__(self, name: str, a: Mapping[str, Any], layers: Optional[Mapping[str, Any]] = None):
        self.name, self.a, self.layers = name, a, layers or {}

    def src(self, *paths: str) -> str:
        """"`mail.enabled: true` in agents/alex.yaml": each value and the layer that set it."""
        out = []
        for p in paths:
            v = _get(self.a, p)
            if v is None:
                out.append(f"no `{p}` (not set)")
                continue
            where = f"agents/{self.name}.yaml"
            if _has(self.layers.get("routines"), p):
                where = "the Routines page"
            elif _has(self.layers.get("local"), p):
                where = f"agents/{self.name}.local.yaml (or all.local.yaml)"
            elif _has(self.layers.get("settings"), p):
                where = "the agent's Settings page"
            elif self.layers.get("definition") is not None and _get(self.layers["definition"], p) != v:
                where = "the household's add-ons (Household)"
            out.append(f"`{p}: {_show(v)}` in {where}")
        return "; ".join(out)


def _owners(a: Mapping[str, Any]) -> List[str]:
    owners = a.get("owners")
    if isinstance(owners, str):
        owners = [owners]
    return [str(o).strip().lower() for o in owners or [] if str(o).strip()]


# ── Email ─────────────────────────────────────────────────────────────────────────────────────────────────────────

MAIL_SERVICE = "mail service (gateway/mail_service.py), sandbox rule `mail`"
NO_SEND = ("No agent can send email: the mail service gives agents no tool for it. A draft is sent by its person, from "
           "their own mail app. This can never be raised.")
NO_DELETE = ("The mail service has no tool or code that lets an agent delete, move or mark email. The one thing an agent "
             "can remove is a draft it saved itself and that hasn't been changed since, when it saves its new version "
             "(mail_save_draft `replaces`, 13 Dec); nothing else it does can remove or move an email.")
email = area("email", "Email")


NO_HOUSEHOLD_MAIL = "It is shared by everyone in the household, so it never reads anyone's email."
HOUSEHOLD_MAIL_WHERE = ("no mail token and no `mail` sandbox rule for it (`mail_host.uses_mail`); the mail service refuses "
                        "one marked household; `logos-agent up` stops if a `mail:` is added to it")
READ_ONLY_LOGINS = part("It can never send, delete, move or mark email; it only replaces a draft it saved itself and that "
                        "hasn't been changed since.", "locked",
                        "the mail service has no tool for it (it reads with Outlook Mail.Read and Gmail BODY.PEEK); "
                        "the sandbox rule `mail` lets through its tools only")
PERSON_SENDS = part("Only its person can send, by pressing Send on their own Logos screen, signed in; exactly the draft "
                    "they were shown.", "checked",
                    MAIL_SERVICE + " (`/drafts`: takes only the token of Logos's own screens for that person, refuses "
                    "every agent token; the draft's version is checked at Send and again after the Undo wait)")
DRAFT_SWITCH = "the switch \"Let <agent> save drafts here\" of each mailbox, Settings › Email"


@email("read", "Read")
def _email_read(g: Agent, f: Facts) -> dict:
    from gateway import mail_host
    src = g.src("mail.enabled", "mail.person")
    if kind_of(g.a) == "household":
        return cell("none", "Cannot read any email: the household agent never does.",
                    MAIL_SERVICE + " (no token for it) and the agent runtime (`mail_host.uses_mail`; `up` refuses a "
                    "`mail:` on it)", "the code", locked=True, why=NO_HOUSEHOLD_MAIL,
                    parts=[part("Never reads anyone's email.", "locked", HOUSEHOLD_MAIL_WHERE)])
    if not mail_host.uses_mail(g.a):
        return cell("none", "Cannot read any email.", MAIL_SERVICE, src,
                    parts=[setting_off(g, "No email: its definition does not switch mail on.", "mail.enabled", "mail.person")])
    if f.levels_of(g.name).get("email.read") == "none":
        return cell("none", "Cannot read any email: every email tool is refused, so it drafts nothing and takes no dates "
                    "from email either. Its person's own Settings › Email is untouched. Turned off in Settings › "
                    "Permissions.", MAIL_SERVICE + " (the permissions table: `read: none`)", src + "; " + TABLE,
                    note="turned off here",
                    parts=[part("The mail service refuses every one of its email tools.", "checked",
                                MAIL_SERVICE + " (`Service.guard`, the permissions table)")])
    n = len(f.mailboxes(mail_host.person_of(g.a)))
    note = f"{n} mailboxes" if n > 1 else "" if n else "no mailbox connected yet"
    return cell("read", "Reads its person's own mailboxes: new mail, threads, search. Never anyone else's.",
                MAIL_SERVICE + " (its own token; its person's mailboxes only)",
                src + "; the mailboxes connected in Settings › Email", note=note,
                parts=[part("Only its person's own mailboxes, never anyone else's.", "checked",
                            MAIL_SERVICE + " (its own token)"), READ_ONLY_LOGINS])


@email("draft", "Save drafts in the mailbox")
def _email_draft(g: Agent, f: Facts) -> dict:
    """E3 step 1 (4 Dec): Act and tell where its person switched drafts on for a mailbox whose login may save them;
    else Suggest (drafts in the chat only). The household admin may lower it (``email.draft`` in the table): the mail
    service then refuses its drafts (``drafts`` in its config, gateway/mail_host.service_config)."""
    from gateway import mail_host
    if kind_of(g.a) == "household":
        return cell("none", "Cannot draft replies: it reads no email.", MAIL_SERVICE + " (never the household agent)",
                    "the code", locked=True, why=NO_HOUSEHOLD_MAIL,
                    parts=[part("Never reads anyone's email.", "locked", HOUSEHOLD_MAIL_WHERE)])
    if not mail_host.uses_mail(g.a):
        return cell("none", "Cannot draft replies: it reads no email.", MAIL_SERVICE, g.src("mail.enabled"),
                    parts=[setting_off(g, "No email: its definition does not switch mail on.", "mail.enabled")])
    boxes = f.mailboxes(mail_host.person_of(g.a))
    states = [mail_host.drafts_state(b) for b in boxes]
    on, waiting = states.count("on"), states.count("reconnect")
    lowered = f.levels_of(g.name).get("email.draft")
    src = g.src("mail.enabled") + "; " + DRAFT_SWITCH + (f"; {TABLE}" if lowered else "")
    if f.levels_of(g.name).get("email.read") == "none":
        return cell("none", "Does not draft replies: it may not read email (Settings › Permissions).",
                    MAIL_SERVICE + " (the permissions table: `read: none`)", src, note="it reads no email",
                    parts=[part("The mail service refuses every one of its email tools, drafts included.", "checked",
                                MAIL_SERVICE + " (`Service.guard`, the permissions table)")])
    never_sends = part("Saved drafts wait for its person, who sends them: the agent can never send.", "locked",
                       MAIL_SERVICE + ": no tool that sends; the sandbox rule `mail` lets through its tools only")
    if lowered == "none":
        return cell("none", "Does not draft replies, not even in the chat.", MAIL_SERVICE + " and the mail rules",
                    src, note="lowered here",
                    parts=[part("Cannot save a draft in any mailbox.", "checked", MAIL_SERVICE + " (the permissions table)"),
                           part("Writes no draft in the chat either.", "told", "what `mail_thread` tells it (souls/_shared/mail.md)")])
    chat = part("Its reply drafts stay in the chat, for its person to copy into their own mail app.", "checked",
                MAIL_SERVICE + (" (the permissions table)" if lowered == "suggest" else
                                " (each mailbox's switch, and a login that may save drafts)"))
    if lowered == "suggest" or not on:
        why = ("in chat only: lowered here" if lowered == "suggest" else
               f"in chat only: reconnect {waiting} mailbox{'es' if waiting > 1 else ''} to allow drafts" if waiting else
               "in chat only")
        parts = [chat] if lowered == "suggest" else [
            chat, part("Saves drafts in a mailbox unless its person turns off \"Let <agent> save drafts here\".", "setting", DRAFT_SWITCH)]
        return cell("suggest", "Writes a reply in the chat for its person to copy into their own mail app; Logos keeps "
                    "and sends nothing.", MAIL_SERVICE + " (the reply's facts) and the mail rules (souls/_shared/mail.md)",
                    src, note=why, parts=parts)
    return cell("tell", "Saves every email it writes in its person's Drafts straight away (a reply threaded to the email), then says so; its "
                "person checks and sends them. Never sends, and never in anyone else's mailbox.",
                MAIL_SERVICE + " (`mail_save_draft`: its own token, its person's mailboxes, at most "
                "20 a day)", src,
                note=f"drafts on in {on} of {len(boxes)} mailboxes" if len(boxes) > 1 else "drafts on",
                parts=[part("Only in its person's own mailboxes where they switched drafts on.", "checked",
                            MAIL_SERVICE + " (its own token; each mailbox's switch)"),
                       part("Only while its person keeps \"Let <agent> save drafts here\" on.", "setting", DRAFT_SWITCH),
                       never_sends, told_tell("the mail rules (souls/_shared/mail.md, \"Drafting replies\")")])


@email("send", "Send")
def _email_send(g: Agent, f: Facts) -> dict:
    """E3 step 2 (4 Dec): Suggest, and never more: it prepares a draft, its person sends it from their own screen.
    No access where it cannot prepare one (no email, or drafting turned off in the table)."""
    from gateway import mail_host
    where = MAIL_SERVICE + ": no tool that sends"
    levels = f.levels_of(g.name)
    if (kind_of(g.a) == "household" or not mail_host.uses_mail(g.a) or levels.get("email.read") == "none"
            or levels.get("email.draft") == "none"):
        return cell("none", "Cannot send email, and prepares nothing to send.", where, "the code", locked=True,
                    why=NO_SEND, parts=[READ_ONLY_LOGINS])
    from gateway import mail_service
    if not mail_service.SEND_FROM_LOGOS:        # nothing is sent from Logos for any mailbox: the draft waits in the mail app
        return cell("suggest", "Prepares a reply as a draft in the mailbox; its person reads it and sends it from their "
                    "own mail app. Logos sends nothing, and the agent can never send.",
                    where, "the code", locked=True, why=NO_SEND, parts=[READ_ONLY_LOGINS])
    boxes = f.mailboxes(mail_host.person_of(g.a))
    cannot = sum(1 for b in boxes if not mail_host.may_send(b))
    note = (f"reconnect {cannot} mailbox{'es' if cannot != 1 else ''} to allow sending" if cannot else "")
    return cell("suggest", "Prepares a reply as a draft; its person reads it, changes it if they like, and presses Send "
                "themselves (Settings › Email, or their own mail app). The agent can never send.",
                MAIL_SERVICE + " (`/drafts`, a person's own screens only)", "the code", locked=True, why=NO_SEND,
                note=note, parts=[READ_ONLY_LOGINS, PERSON_SENDS])


@email("delete", "Delete or move")
def _email_delete(g: Agent, f: Facts) -> dict:
    return cell("none", "Cannot delete, move or mark email (only replaces a draft it saved itself and that hasn't been "
                "changed since).", MAIL_SERVICE + ": no tool for it", "not built",
                locked=True, why=NO_DELETE, parts=[READ_ONLY_LOGINS])


# ── Calendar ──────────────────────────────────────────────────────────────────────────────────────────────────────

CAL_SERVICE = "calendar service (gateway/calendar_service.py), sandbox rule `calendar`"
CAL_RULES = "souls/_shared/calendar.md"
TABLE = "Settings › Permissions (the household's permissions table)"


def _calendars(g: Agent, f: Facts, base: bool = False) -> Optional[dict]:
    """What the calendar service is given for this agent (gateway/calendar_host.calendars_for, the function the host
    writes the service's config with, with the household's permissions table laid over it unless ``base``); None
    without the calendar; with "error" when the host would refuse it."""
    from gateway import calendar_host as ch
    if not ch.uses_calendar(g.a):
        return None
    try:
        return ch.calendars_for(g.a, f.people(), f.agents, f.homes, None, None if base else f.levels_of(g.name))
    except ch.CalendarError as e:
        return {"error": str(e), "full": {}, "read": {}, "busy": {}}


def _cal_none(g: Agent, what: str, why: str = "") -> dict:
    return cell("none", f"Cannot see or change {what}.{(' ' + why) if why else ''}", CAL_SERVICE,
                g.src("calendar.enabled", "calendar.person"),
                parts=[setting_off(g, "No calendar of this kind is given to it: its definition (and the household it "
                                      "is in) decide that.", "calendar.enabled", "calendar.person")])


def _cal_off(what: str) -> dict:
    """Turned off in the permissions table: the calendar service is given nothing of it for this agent."""
    return cell("none", f"Cannot see or change {what}: turned off in Settings › Permissions.",
                CAL_SERVICE + " (not given to it)", TABLE, note="turned off here",
                parts=[part("Not given to it at all: the calendar service has nothing of it for this agent.", "setting", TABLE)])


def _cal_look_only(what: str) -> dict:
    """A change cell lowered to No access while the calendar is still seen: in ``read``, refused by ``_full``."""
    return cell("none", f"Sees {what} but cannot change it, nor suggest changes: set in Settings › Permissions.",
                CAL_SERVICE + " (`_full`: look only)", TABLE, note="look only",
                parts=[part("Every change, and every draft, is refused.", "checked", CAL_CHECKED + ", `_full`")])


def _cal_suggest(what: str) -> dict:
    """A change cell lowered to Suggest: the calendar is marked ``suggest``; only drafts."""
    return cell("suggest", f"Proposes events in {what} as drafts; its person adds or discards each one on the Calendar "
                "screen. It cannot add, change, cancel or accept anything there itself, and a trusted sender's events "
                "wait as drafts too.", CAL_SERVICE + " (`_full`: `suggest`; `propose_event`)", TABLE, note="drafts only",
                parts=[part("Only drafts: the calendar service refuses every change it tries, and its own Accept.", "checked",
                            CAL_CHECKED + ", `_full` (`suggest`)")])


def _where(c: Optional[dict], key: str) -> str:
    """Where a calendar is in what the service is given: full, suggest, read or "" (not at all)."""
    if not c:
        return ""
    if key in c.get("full", {}):
        return "suggest" if c["full"][key].get("suggest") else "full"
    return "read" if key in c.get("read", {}) else ""


calendar = area("calendar", "Calendar")
CAL_CHECKED = CAL_SERVICE + " (its own token)"


@calendar("own_read", "Own calendar: read")
def _cal_own_read(g: Agent, f: Facts) -> dict:
    c = _calendars(g, f)
    if not _where(c, "personal"):
        if _where(_calendars(g, f, base=True), "personal"):
            return _cal_off("its person's own calendar")
        return _cal_none(g, "a person's own calendar", "It has no person of its own." if c is not None else "")
    return cell("read", "Sees everything in its person's own calendar.", CAL_SERVICE,
                g.src("calendar.enabled", "calendar.person"),
                parts=[part("Only its person's own calendar (and those they share with it).", "checked", CAL_CHECKED)])


@calendar("own_write", "Own calendar: change")
def _cal_own_write(g: Agent, f: Facts) -> dict:
    c = _calendars(g, f)
    at = _where(c, "personal")
    if not at:
        if _where(_calendars(g, f, base=True), "personal"):
            return _cal_off("its person's own calendar")
        return _cal_none(g, "a person's own calendar")
    if at == "read":
        return _cal_look_only("its person's own calendar")
    if at == "suggest":
        return _cal_suggest("its person's own calendar")
    return cell("tell", "Adds, moves and cancels events in its person's own calendar when they ask, then says in one line "
                "what is there now. A change someone else proposes waits for its person's yes. It may make a repeating "
                "event, but never change or cancel a series (that is done on the phone).",
                f"{CAL_SERVICE} (`_full`); the calendar rules ({CAL_RULES})", g.src("calendar.enabled", "calendar.person"),
                parts=[part("Changes only its person's own calendar.", "checked", CAL_CHECKED + ", `_full`"),
                       part("Never changes or cancels a repeating series.", "checked", CAL_SERVICE),
                       part("Changes things only when its person asks; a change someone else proposes waits for its "
                            "person's yes.", "told", f"the calendar rules ({CAL_RULES})"),
                       told_tell(f"the calendar rules ({CAL_RULES})")])


TYPES_WHERE = "Logos (gateway/agent_prefs.py `calendar_type`, the agent's own token), sandbox rule `agent_prefs`"
TYPES_WHY = ("Event types are a person's own further calendars: the household agent belongs to no one person, never "
             "sees them, and has no tool to make one.")


@calendar("types", "Make and change event types")
def _cal_types(g: Agent, f: Facts) -> dict:
    """Event types (4 Dec): a person's own agent makes and changes its person's further calendars, as the Calendar
    screen's Add and Edit (gateway/agent_prefs.py, tools add_calendar and change_calendar in the logos-prefs plugin)."""
    from gateway import agent_prefs as ap, calendar_host as ch
    if kind_of(g.a) == "household":
        return cell("none", "Cannot make or change event types: they are a person's own.", TYPES_WHERE, "the code",
                    locked=True, why=TYPES_WHY,
                    parts=[part("No tool for it, and its sandbox cannot reach the path.", "locked",
                                "the logos-prefs plugin and the `agent_prefs` sandbox rule, only for one person's own "
                                "agent (`agent_prefs.uses_prefs`)"),
                           part("Logos refuses it too.", "checked", TYPES_WHERE)])
    person = ap.person_of(g.a)
    src = g.src("owners", "calendar.person")
    if not (ap.uses_prefs(g.a) and ch.uses_calendar(g.a) and (g.a.get("calendar") or {}).get("person") == person):
        return cell("none", "Cannot make or change event types: it has no person's own calendar.", TYPES_WHERE, src,
                    parts=[setting_off(g, "It is not one person's own agent with their calendar.", "owners",
                                       "calendar.person")])
    if (f.levels.get(g.name) or {}).get("calendar.types") == "none":
        return cell("none", "Cannot make or change event types: turned off in Settings › Permissions. Its person still "
                    "can, on the Calendar screen.", TYPES_WHERE, TABLE, note="turned off here",
                    parts=[part("Logos refuses every add or change it asks for.", "checked", TYPES_WHERE)])
    return cell("tell", f"Makes a new event type for its person (a further calendar of their own) or changes one its "
                f"person made, exactly as the Calendar screen's Add and Edit, then says what it did. At most "
                f"{ap.TYPES_PER_DAY} new ones a day; deleting one stays on the Calendar screen.",
                f"{TYPES_WHERE}; the calendar rules ({CAL_RULES})", src, note="its own person's only",
                parts=[part("Only for its own person, and changes only the ones that person made.", "checked", TYPES_WHERE),
                       part("Access only for the people of its person's household (their agents only where its "
                            "person chose so); never the household agent.", "checked", TYPES_WHERE + "; " + CAL_SERVICE),
                       part(f"At most {ap.TYPES_PER_DAY} new ones a day; it cannot delete one.", "checked", TYPES_WHERE)],
                gaps=[part("Makes one only when its person asks, shares it only with whom they say, and says what it "
                           "did afterwards.", "told", f"the calendar rules ({CAL_RULES})")])


@calendar("shared_types", "Event types shared with its person")
def _cal_shared_types(g: Agent, f: Facts) -> dict:
    """4 Dec: an event type another person shared with its person "and their agent" (the owner's choice, person by
    person, on the Calendar screen): the calendar service gives the agent that calendar in ``full``."""
    from gateway import calendar_host as ch
    if kind_of(g.a) == "household":
        return cell("none", "Never sees anyone's event types, not even as busy time.", CAL_SERVICE, "the code",
                    locked=True, why=TYPES_WHY,
                    parts=[part("The calendar service is never given anyone's event types for it.", "checked",
                                CAL_SERVICE + " (`calendars_for`)")])
    person = (g.a.get("calendar") or {}).get("person")
    if not (ch.uses_calendar(g.a) and person):
        return _cal_none(g, "anyone's event types")
    extras = ch.load_extras(f.env, f.people())
    try:
        c = ch.calendars_for(g.a, f.people(), f.agents, f.homes, extras, f.levels_of(g.name))
    except ch.CalendarError:
        c = {"full": {}}
    shared = [k for k, v in c.get("full", {}).items() if v.get("extra") and v.get("owner") != person]
    owner_choice = part("Only the event types whose owner chose “and their agent” for its person.", "setting",
                        "the owner's choice on the Calendar screen (⚙, `agents_too` in calendar-extra.json)")
    if not shared:
        if (f.levels.get(g.name) or {}).get("calendar.shared_types") == "none":
            return _cal_off("the event types shared with its person")
        return cell("none", "No one has shared an event type with its person and their agent.", CAL_SERVICE,
                    "the owners' choices on the Calendar screen", parts=[owner_choice])
    n = len(shared)
    return cell("tell", "Adds, changes and cancels events in the event types others shared with its person and their "
                "agent, for its person only; never renames, shares or deletes them, and never mentions them to anyone "
                "else.", CAL_SERVICE + " (`_full`)", "the owners' choices on the Calendar screen",
                note=f"{n} shared", parts=[part("Only those calendars, and only their events.", "checked", CAL_CHECKED),
                                           owner_choice],
                gaps=[part("Says nothing of them to anyone else, other agents or at the speaker.", "told",
                           f"the calendar rules ({CAL_RULES})")])


def _shared(key: str, label: str, write: bool):
    def fn(g: Agent, f: Facts) -> dict:
        c = _calendars(g, f)
        at = _where(c, key)
        if not at:
            if _where(_calendars(g, f, base=True), key):
                return _cal_off(f"the {label} calendar")
            why = "" if c is None else (c.get("error") or "It is in no household.")
            return _cal_none(g, f"the {label} calendar", why)
        src = g.src("calendar.enabled") + "; the household it is in (Household)"
        walls = part(f"Only its own household's {label} calendar.", "checked", CAL_CHECKED)
        if not write:
            return cell("read", f"Sees everything in the {label} calendar.", CAL_SERVICE, src, parts=[walls])
        if at == "read":
            return _cal_look_only(f"the {label} calendar")
        if at == "suggest":
            return _cal_suggest(f"the {label} calendar")
        return cell("tell", f"Adds events to the {label} calendar directly, then says what it did. Changing, moving or "
                    "cancelling one another person added needs that person's OK, asked through the noticeboard: the "
                    "calendar service checks who added it (X-LOGOS-BY). Its own person's, the household agent's and "
                    "unstamped ones (added before 3 Dec, or on a phone) it changes directly.",
                    f"{CAL_SERVICE} (`_full`, `_may_change`); the calendar rules ({CAL_RULES})", src,
                    note="others' events: their OK",
                    parts=[walls,
                           part("Changing or cancelling an event another person added waits for their OK.", "checked",
                                CAL_SERVICE + " (`_may_change`: who added it, X-LOGOS-BY)"),
                           told_tell(f"the calendar rules ({CAL_RULES})")],
                    gaps=[part("Unstamped events (added before 3 Dec, or on a phone) have no one to ask: the agent "
                               "changes them directly, held only by the calendar rules.", "told", f"the calendar rules ({CAL_RULES})")])
    return fn


calendar("household_read", "Household: read")(_shared("household", "Household", False))
calendar("household_write", "Household: change")(_shared("household", "Household", True))
calendar("other_read", "Other: read")(_shared("other", "Other", False))
calendar("other_write", "Other: change")(_shared("other", "Other", True))


@calendar("people_read", "People's own calendars")
def _cal_people(g: Agent, f: Facts) -> dict:
    c = _calendars(g, f)
    people = {k: v for k, v in (c or {}).get("read", {}).items() if k not in OWN_KEYS and not v.get("extra")}
    if not c or not (people or c["busy"]):
        b = _calendars(g, f, base=True)
        if b and (b["read"] or b["busy"]):
            return _cal_off("anyone else's own calendar")
        return _cal_none(g, "anyone else's own calendar")
    if people:
        n = len(people)
        return cell("read", "Sees the own calendars of the other people in its household, to tell when they are free; "
                    "never anyone outside the household.", CAL_SERVICE + " (`may_see`: one household only)",
                    (g.src("calendar.free_busy") if g.a.get("role") == "household" else g.src("calendar.person"))
                    + "; the household's people", note=f"{n} {'person' if n == 1 else 'people'}",
                    parts=[part("Only the people in its own household, and never a change.", "checked",
                                CAL_SERVICE + " (`may_see`, `_full`)")])
    return cell("read", "Sees when the household's people are busy, never what they are doing.",
                CAL_SERVICE + " (busy times only)", g.src("calendar.free_busy"), note="busy times only",
                parts=[part("Busy times only: never what or where.", "checked", CAL_SERVICE + " (busy times only)")])


OWN_KEYS = ("personal", "household", "other")
PEOPLE_WHY = ("The calendar service refuses any change an agent tries in someone else's own calendar. It may only send "
              "that person's agent a question through the noticeboard; their agent makes the change if they say yes.")


@calendar("people_write", "Change people's calendars")
def _cal_people_write(g: Agent, f: Facts) -> dict:
    c = _calendars(g, f)
    src = g.src("calendar.person", "noticeboard")
    refused = part("It can never make the change itself.", "checked", CAL_SERVICE + " (`_full` refuses it)")
    people = [k for k, v in (c or {}).get("read", {}).items() if k not in OWN_KEYS and not v.get("extra")]
    if c and people and g.a.get("role") == "household":      # it reads their calendars; it never asks for a change in one
        return cell("none", "Cannot change anyone else's own calendar, nor ask for it to be changed: its person changes it, "
                    "or asks their own agent.", CAL_SERVICE + " (`_full`)", src, locked=True, why=PEOPLE_WHY, parts=[refused])
    if not c or not people or not g.a.get("noticeboard"):
        return cell("none", "Cannot change anyone else's own calendar.", CAL_SERVICE + " (`_full`)", src,
                    locked=True, why=PEOPLE_WHY, parts=[refused])
    if f.levels_of(g.name).get("agents.requests") == "none":
        return cell("none", "Cannot change anyone else's own calendar, nor ask their agent to: its questions to other "
                    "agents are turned off in Settings › Permissions (Agent-to-agent, Questions and reminders).",
                    CAL_SERVICE + " (`_full`); noticeboard (`no_send` for it)", src + "; " + TABLE,
                    locked=True, why=PEOPLE_WHY, note="turned off with its questions",
                    parts=[refused, part("The noticeboard refuses its questions to other agents.", "checked",
                                         "noticeboard (gateway/noticeboard.py `_send`, the permissions table)")])
    return cell("suggest", "Asks the other person's agent through the noticeboard; that person says yes or no.",
                CAL_SERVICE + " (`_full` refuses the change itself); noticeboard", src,
                locked=True, why=PEOPLE_WHY, note="their OK first",
                parts=[refused,
                       part("The other agent asks its person and changes their calendar only on a yes.", "told",
                            "the noticeboard's instructions to the receiving agent (gateway/noticeboard.py `expects`)")])


@calendar("from_email", "Calendar events from email")
def _cal_from_email(g: Agent, f: Facts) -> dict:
    from gateway import agent_runtime as ar
    src = g.src("mail.calendar", "mail.enabled", "calendar.person")
    where = "the `mail-calendar` job (gateway/agent_runtime.py `mail_calendar`); calendar drafts (`propose_event`)"
    if not ar.mail_calendar(g.a):
        return cell("none", "Does not turn dates in email into calendar suggestions.", where, src,
                    parts=[setting_off(g, "The email-to-calendar job is switched off.", "mail.calendar")])
    lv = f.levels_of(g.name)
    if lv.get("calendar.from_email") == "none":
        why = ("it may not read email" if lv.get("email.read") == "none" else "turned off here")
        return cell("none", "Takes no calendar events from email. Its email-to-calendar job is stopped, the mail service gives "
                    "it no email to look at, and email that comes meanwhile is never shown to it later. Turned off in "
                    "Settings › Permissions.",
                    MAIL_SERVICE + " (`mail_for_calendar`, the permissions table: `calendar: none`)", src + "; " + TABLE,
                    note=why,
                    parts=[part("The mail service gives its email-to-calendar job no email.", "checked",
                                MAIL_SERVICE + " (`mail_for_calendar`, the permissions table)")])
    at = _where(_calendars(g, f), "personal")
    if at in ("", "read"):
        return cell("none", "Its email-to-calendar job still runs, but the calendar service refuses its drafts: it may not "
                    "change its person's own calendar (Settings › Permissions).", where, src + "; " + TABLE,
                    note="its drafts are refused",
                    parts=[part("Every draft it proposes in its person's calendar is refused.", "checked",
                                CAL_SERVICE + " (`propose_event`, `_full`)")])
    if at == "suggest":
        return cell("suggest", "Turns dates in its person's new email into draft events that wait for Add or Discard on the "
                    "Calendar, even from a trusted sender: its own calendar is Suggest only.", where, src + "; " + TABLE,
                    note="drafts only",
                    parts=[part("Only drafts: the calendar service refuses anything else, and adds nothing by itself.",
                                "checked", CAL_SERVICE + " (`propose_event`, `_full`: `suggest`)")])
    return cell("suggest", "Turns dates in its person's new email into draft events that wait for Add or Discard on the "
                "Calendar. From a sender its person added three times, it adds them straight away, with Undo.",
                where, src + "; Settings › Email", note="trusted senders: added, with Undo",
                parts=[part("A draft waits for Add or Discard; a trusted sender's is added with Undo.", "checked",
                            CAL_SERVICE + " (`propose_event`, trusted senders)"),
                       part("Calendar events from email go in as drafts, not straight into the calendar. It could also add them "
                            "itself: it can change its person's calendar.", "told", "the job's instructions (infra/agent-jobs/mail_calendar.md)")])


# What the household admin may change, cell by cell (stage 2): the levels a cell may take, before the ceiling (the
# definition's own level: nothing above what calendar_host gives it) cuts them. Suggest only where the calendar
# service has drafts: for an agent with a person of its own (drafts are its person's, added on the Calendar screen).
# Act is never offered: "without telling" cannot be enforced by the service (the telling is only told).
EDITABLE = {
    "calendar.own_read": ("none", "read"),
    "calendar.own_write": ("none", "suggest", "tell"),
    "calendar.household_read": ("none", "read"),
    "calendar.household_write": ("none", "suggest", "tell"),
    "calendar.other_read": ("none", "read"),
    "calendar.other_write": ("none", "suggest", "tell"),
    "calendar.people_read": ("none", "read"),
    "calendar.types": ("none", "tell"),
    "calendar.shared_types": ("none", "tell"),
    # Set-up from the chat (8 Dec): Logos checks it at each change; the readings (what is set up, the links) stay.
    "setup.chat": ("none", "tell"),
    # E3 step 1 (4 Dec): the mail service refuses a lowered agent's drafts in the mailbox; at No access the agent is
    # also told to write none in the chat (that part only told).
    "email.draft": ("none", "suggest", "tell"),
    # Email, the rest (4 Dec): the mail service refuses a lowered agent. Reading is on or off (every tool refused; its
    # drafts and its calendar events from email go with it). Calendar events from email is on or off too: the mail service gives it
    # no email at once, and the agent's job stops at once too (sync_routines, the household admin's rule of 4 Dec).
    "email.read": ("none", "read"),
    "calendar.from_email": ("none", "suggest"),
    # Lights & scenes (4 Dec): the house service refuses a lowered agent. Read is looking only (which lights are on);
    # a scene has nothing to look at, so it is on or off; quick commands are Logos's own doing, asked at each one.
    "lights.lights": ("none", "read", "tell"),
    "lights.scenes": ("none", "tell"),
    "lights.quick": ("none", "tell"),
    # Switches and plugs (4 Dec): the house service refuses a lowered agent. Read is looking only (which are on). Which
    # switches there are for any agent at all is the admin's ticked list (Settings › Switches and plugs), not this cell.
    "devices.switches": ("none", "read", "tell"),
    # The robot vacuum (4 Dec): the house service refuses a lowered agent. Read is looking only (what it is doing).
    # Whether there is a robot at all is the machine's own config (docs/house.md), not this cell.
    "devices.vacuum": ("none", "read", "tell"),
    # Other devices (19 Dec): the house service refuses a lowered agent. Read is looking only. Whether there are any at
    # all is the machine's own config (docs/house.md), not this cell.
    "devices.other": ("none", "read", "tell"),
    # Lists (4 Dec): the house service refuses a lowered agent, each kind on its own. Read is looking only (what is on
    # the lists); Act and tell is adding, ticking, changing, removing and making lists, as its definition gives.
    "lists.household": ("none", "read", "tell"),
    "lists.personal": ("none", "read", "tell"),
    # Speaker (4 Dec): each is on or off, and Logos itself holds it: the wake words and each turn at the speaker
    # (answers), each time the agent wants to speak up (say), and what may be said aloud (private).
    "speaker.answers": ("none", "tell"),
    "speaker.private": ("none", "tell"),
    "speaker.say": ("none", "tell"),
    # The rest (4 Dec), one at a time. Websites: on or off, the web reader refuses a lowered agent's searches and page
    # reads (its other tools there stay: the weather, the homelab's notes, feature requests).
    "web.search": ("none", "read"),
    # Restaurant booking links: the web reader's find_table makes an OpenTable link for the person to open and
    # confirm; nothing is booked. Suggest is its one level up: the person books.
    "web.tables": ("none", "suggest"),
    # Finding things to buy: the web reader's find_product gives its person Buy buttons that open the shop's own checkout;
    # nothing is bought. Suggest is its one level up: the person pays.
    "web.shopping": ("none", "suggest"),
    # Timers: the agent's own timer tool on or off, asked by Logos at each call. What people say to the speaker, type in
    # a chat or tap on the Timers card is Logos's own and theirs: never changed here.
    "timers.timers": ("none", "tell"),
    # Agent-to-agent: each kind of message it sends, on or off; the noticeboard refuses a kind turned off for the
    # sender. Answering what it was asked is never turned off (a request would otherwise hang until it expires).
    "agents.messages": ("none", "tell"), "agents.requests": ("none", "suggest"), "agents.shared_change": ("none", "suggest"),
    # Skills: searching and taking from the household's library, on or off, asked by Logos at each call. Its own skills
    # are files in its own sandbox (no service to refuse them); sharing is a person's action.
    "skills.library": ("none", "tell"),
    # Home network (the household agent only): the homelab menu, asked by Logos's gate at each call (Read: no requests
    # for a change), and the homelab's alerts, refused by the alerts service from a file read at each call.
    "network.homelab": ("none", "read", "suggest"), "network.alerts": ("none", "read"),
    # Jellyseerr and Docmost spaces (7 Dec), a person's agent too: asked by the gate at each call. Read: looking only
    # (no request for a film, no question about a space).
    "network.connectors": ("none", "read", "tell"),
    # Model: asking Claude on or off, refused by the advisor from a file read at each call. The local model is the
    # agent's brain (not a permission), and a paid model as its brain is never allowed.
    "model.advisor": ("none", "suggest"),
}
# The pairs: a calendar that cannot be read cannot be changed.
PAIRS = {"calendar.own_write": "calendar.own_read", "calendar.household_write": "calendar.household_read",
         "calendar.other_write": "calendar.other_read"}
# What a cell needs of another, ``{cell: (the other, at least this level)}``: the pairs, and the lights (a scene sets
# lights and a quick command switches them with the agent's own login, so both need the lights at Act and tell).
NEEDS = {**{write: (read, "read") for write, read in PAIRS.items()},
         "lights.scenes": ("lights.lights", "tell"), "lights.quick": ("lights.lights", "tell"),
         # Email that may not be read is neither drafted from nor looked at for dates.
         "email.draft": ("email.read", "read"), "calendar.from_email": ("email.read", "read")}
NOT_YET = {
    "speaker.guests": "Turning guests away would mean answering only voices Logos recognises, and a voice print is "
                      "not learnt for everyone yet: until then it would turn the household away too. To stop it "
                      "answering anyone, lower Answers at the speaker.",
}
# Cells that are not editable here and will not be: why, in plain words (shown as "Not changeable here: ..."). A cell
# with a fixed rule (``locked``) says its own reason ("Why it is fixed") and needs none here.
NOT_HERE = {
    "brain.own": "Its own brain is a volume mounted in its own sandbox, read and written by the agent itself: no service "
                 "of Logos stands between the agent and it, and taking it away would mean making the agent again.",
    "brain.shared": "For a person's agent this goes through the noticeboard: lower Agent-to-agent › Questions and "
                    "reminders and Ask for a shared change. For the household agent it is its own brain, mounted in its "
                    "own sandbox.",
    "model.local": "The local model is the agent's brain: without it the agent does not run at all, so there is nothing "
                   "to lower. Which model it is, is in its definition, and changing that restarts the agent.",
    "skills.own": "Its own skills are files in its own home inside its sandbox, written by the agent software itself: no "
                  "service of Logos stands between the agent and them, so nothing here could hold. Its people see and "
                  "check them on the Skills screen.",
    "calendar.people_write": "It can never make the change itself. Asking the other person's agent is a question on "
                             "the noticeboard, which cannot tell a calendar question from any other: to stop it, lower "
                             "Agent-to-agent › Questions and reminders.",
    "web.always": "Each of these sites is a rule of its sandbox, chosen by its people: taking one away here would "
                  "change the sandbox's network rules. Its people remove a site in Settings › Sites.",
    "web.ask": "Its people answer each request themselves (once, always or deny), and a yes becomes a rule of its "
               "sandbox: that stays with them, in Settings › Sites and Notifications, not here.",
}
APPLIES = ("Applies at once: Logos rewrites the calendar service's settings and restarts that service only (a few "
           "seconds); the agents keep running.")
APPLIES_AT_CALL = {"calendar.types": "Applies at once: Logos checks it each time the agent asks; nothing restarts.",
                   "setup.chat": "Applies at once: Logos checks it each time the agent asks; nothing restarts.",
                   "calendar.from_email": "Applies at once: Logos rewrites the mail service's settings and restarts "
                                          "that service only (a few seconds); the agent keeps running.",
                   "lights.quick": "Applies at once: Logos checks it before each quick command; nothing restarts.",
                   "network.homelab": "Applies at once: Logos's homelab gate checks it at each call; nothing restarts. "
                                      "Lowering it to Read or No access also cancels the changes it already asked "
                                      "for that still wait for an answer; Undo does not bring those back.",
                   "network.connectors": "Applies at once: Logos's homelab gate checks it at each call; nothing "
                                         "restarts. Lowering it also cancels the Docmost spaces it asked for that "
                                         "still wait for an answer; the spaces it already has stay until taken away "
                                         "in Household › Home connectors.",
                   "network.alerts": "Applies at once: Logos writes a small file the alerts service reads at each "
                                     "call; nothing restarts, so no alert from the homelab is missed.",
                   "model.advisor": "Applies at once: Logos writes a small file the advisor reads at each call; nothing "
                                    "restarts. A question already waiting for its person's yes still waits.",
                   "skills.library": "Applies at once: Logos checks it each time the agent searches the library or takes "
                                     "a skill; nothing restarts.",
                   "timers.timers": "Applies at once: Logos checks it each time the agent uses its timer tool; nothing "
                                    "restarts. Timers already running keep running and still ring.",
                   "speaker.answers": "Applies within a few seconds: Logos takes its names out of the speaker's wake "
                                      "words (the wake service reads them again by itself) and checks at each turn; "
                                      "nothing restarts.",
                   "speaker.private": "Applies at once: Logos checks it at each turn at the speaker and each time the "
                                      "agent speaks up; nothing restarts.",
                   "speaker.say": "Applies at once: Logos checks it each time the agent wants to speak up; nothing "
                                  "restarts."}
APPLIES_BY_AREA = {"email": "Applies at once: Logos rewrites the mail service's settings and restarts that service only "
                            "(a few seconds); the agents keep running.",
                   "lights": "Applies at once: Logos rewrites the house service's settings and restarts that service "
                             "only (a few seconds); the agents keep running.",
                   "devices": "Applies at once: Logos rewrites the house service's settings and restarts that service "
                              "only (a few seconds); the agents keep running. Which switches and plugs there are for "
                              "any agent is chosen in Settings › Switches and plugs, not here; whether there is a "
                              "robot vacuum, and whether the other devices are on, is set up on the Logos machine.",
                   "lists": "Applies at once: Logos rewrites the house service's settings and restarts that service "
                            "only (a few seconds); the agents keep running, and the Lists screen stays the person's.",
                   "web": "Applies at once: Logos rewrites the web reader's settings and restarts that service only (a "
                          "few seconds); the agents keep running.",
                   "agents": "Applies at once: Logos rewrites the noticeboard's settings and restarts that service only "
                             "(a few seconds); the agents keep running, and messages already sent stay."}


# ── Lights & scenes ───────────────────────────────────────────────────────────────────────────────────────────────

HOUSE_SERVICE = "house service (gateway/house_service.py), sandbox rule `house`"


def _domains(g: Agent) -> Optional[List[str]]:
    """The Home Assistant domains the house service gives it (house_host.agent_settings); None without the house,
    or when its definition asks for one that is not supported (then `logos-agent up` stops)."""
    from gateway import house_host
    if not house_host.uses_house(g.a):
        return None
    try:
        return house_host.agent_settings(g.a)["domains"]
    except house_host.HouseError:
        return None


lights = area("lights", "Lights & scenes")


def _lowered(f: Facts, name: str, domain: str) -> str:
    """What the household's permissions table leaves this agent of a kind of device, as the house service gets it
    (permission_table.house_levels): ``none``, ``read`` (lights only) or ``tell`` (all its definition gives)."""
    cells = f.levels.get(name) or {}
    light = cells.get("lights.lights")
    if domain == "light":
        return light if light in ("none", "read") else "tell"
    return "none" if light in ("none", "read") or cells.get("lights.scenes") == "none" else "tell"


HOUSE_CHECKED = HOUSE_SERVICE + " (its own token, its `levels`)"


def _house_domain(domain: str, allows: str, none: str, off: str):
    def fn(g: Agent, f: Facts) -> dict:
        d = _domains(g)
        src = g.src("house.enabled", "house.domains")
        if not d or domain not in d:
            return cell("none", none, HOUSE_SERVICE, src,
                        parts=[setting_off(g, f"`{domain}` is not among the house domains it is given.",
                                           "house.enabled", "house.domains")])
        lowered = _lowered(f, g.name, domain)
        if lowered == "none":
            lights_too = domain == "scene" and (f.levels.get(g.name) or {}).get("lights.scenes") != "none"
            return cell("none", off + (" It may not switch the lights, and a scene sets lights." if lights_too else "")
                        + " Turned off in Settings › Permissions.", HOUSE_SERVICE + " (refused)", TABLE,
                        note="turned off here",
                        parts=[part("The house service refuses it, and says where that is set.", "checked", HOUSE_CHECKED)])
        if lowered == "read":
            return cell("read", "Sees the rooms and which lights are on, and can say so. It cannot switch, dim or colour "
                        "any light, nor start a scene or do a quick command: set in Settings › Permissions.",
                        HOUSE_SERVICE + " (`list_lights` only)", TABLE, note="look only",
                        parts=[part("Looks only: the house service refuses every switch it tries.", "checked", HOUSE_CHECKED)])
        left = len((g.a.get("house") or {}).get("exclude") or [])
        parts = [part(f"Only this kind of device ({domain}), never anything else.", "checked",
                      HOUSE_SERVICE + " (its own token, its domains)")]
        if left:
            parts.append(part("Leaves the devices in `house.exclude` alone.", "checked", HOUSE_SERVICE + " (`exclude`)"))
        parts += [part("Only when asked.", "told", "the agent's own instructions (its soul)"), told_tell()]
        return cell("tell", allows, HOUSE_SERVICE + " (a non-admin Home Assistant login)", src + ("; `house.exclude`" if left else ""),
                    note=f"{left} left alone" if left else "", parts=parts)
    return fn


lights("lights", "Lights")(_house_domain("light", "Turns lights on and off, dims them and changes their colour when asked, "
                                         "and says what it did.", "Cannot see or change the lights.",
                                         "Cannot see or change the lights."))
lights("scenes", "Scenes")(_house_domain("scene", "Starts the home's scenes when asked, and says what it did.",
                                         "Cannot start scenes.", "Cannot see or start scenes."))


@lights("quick", "Quick commands")
def _quick(g: Agent, f: Facts) -> dict:
    from gateway import fast_home_api
    src = g.src("house.enabled", "house.domains") + "; Routines › When you say"
    if not fast_home_api.uses_fast_home(g.a):
        return cell("none", "Has no quick commands.", "quick commands (gateway/fast_home_api.py), sandbox rule `fast_home`", src,
                    parts=[setting_off(g, "It is not given the lights, so it has no quick commands.",
                                       "house.enabled", "house.domains")])
    cells = f.levels.get(g.name) or {}
    if cells.get("lights.quick") == "none" or _lowered(f, g.name, "light") != "tell":
        why = ("" if cells.get("lights.quick") == "none" and _lowered(f, g.name, "light") == "tell"
               else " It may not switch the lights, and a quick command switches them with its own login.")
        return cell("none", "No quick commands for lights or scenes: those words go to the agent itself, and no new "
                    "light or scene wording is learnt as one (list wordings follow the Lists cells)." + why + " Turned off in Settings › Permissions.",
                    "quick commands (gateway/fast_home_api.py: asked before each one)", TABLE, note="turned off here",
                    parts=[part("Logos does no quick command for it: it checks before each one.", "checked",
                                "quick commands (gateway/fast_home_api.py, `off`)")])
    return cell("tell", "Short light commands (\"kitchen off\") done at once, without the model, with its own lights "
                "login; the person sees it happen and can Undo for two minutes.",
                "quick commands (gateway/fast_home_api.py, lights only), sandbox rule `fast_home`", src, note="with Undo",
                parts=[part("Lights only, done by Logos without the model, shown with Undo.", "checked",
                            "quick commands (gateway/fast_home_api.py)")])


# ── Switches & other devices ──────────────────────────────────────────────────────────────────────────────────────

devices = area("devices", "Switches & devices")


SWITCHES_PLACE = "Settings › Switches and plugs"


@devices("switches", "Switches and plugs")
def _switches(g: Agent, f: Facts) -> dict:
    """On and off, and only the switches the household's admin ticked (gateway/house_host.ticked_switches): the
    house service holds that list and this cell's level."""
    from gateway import house_host
    d = _domains(g)
    src = g.src("house.enabled", "house.domains") + f"; {SWITCHES_PLACE}"
    if not d or "switch" not in d:
        return cell("none", "Cannot see or switch switches or plugs.", HOUSE_SERVICE, g.src("house.enabled", "house.domains"),
                    parts=[setting_off(g, "`switch` is not among the house domains it is given.",
                                       "house.enabled", "house.domains")])
    lowered = (f.levels.get(g.name) or {}).get("devices.switches")
    if lowered == "none":
        return cell("none", "Cannot see or switch switches or plugs. Turned off in Settings › Permissions.",
                    HOUSE_SERVICE + " (refused)", TABLE, note="turned off here",
                    parts=[part("The house service refuses it, and says where that is set.", "checked", HOUSE_CHECKED)])
    try:
        n = len(house_host.ticked_switches(f.env))
    except Exception:
        n = 0
    if lowered == "read":
        return cell("read", "Sees the chosen switches and plugs and which are on, and can say so. It cannot switch "
                    "any: set in Settings › Permissions.", HOUSE_SERVICE + " (`list_switches` only)", TABLE,
                    note="look only", unchosen=not n,
                    parts=[part("Looks only: the house service refuses every switch it tries.", "checked", HOUSE_CHECKED)])
    chosen = ("none is chosen yet, so it can switch nothing" if not n else
              "1 is chosen" if n == 1 else f"{n} are chosen")
    return cell("tell", "Turns on and off the switches and plugs the Household Admin chose, when asked, and says what "
                f"it did ({chosen}). Never any other switch, and never fans.",
                HOUSE_SERVICE + " (a non-admin Home Assistant login; the chosen switches only)", src,
                note=f"{n} chosen" if n else "", unchosen=not n,
                parts=[part(f"Only the switches and plugs ticked in {SWITCHES_PLACE}, on and off only.", "checked",
                            HOUSE_SERVICE + " (`switches`: the ticked list, held by the service)"),
                       part(f"Which ones is the Household Admin's choice, in {SWITCHES_PLACE}.", "setting", SWITCHES_PLACE),
                       part("Only when asked.", "told", "the agent's own instructions (its soul)"), told_tell()])


VACUUM_PLACE = "the Logos machine's own settings (docs/house.md, The robot vacuum)"


@devices("vacuum", "Robot vacuum")
def _vacuum(g: Agent, f: Facts) -> dict:
    """Rooms by name, three ways of cleaning, pause, resume, stop and dock: only when the machine's private config
    names a robot (gateway/house_host.vacuum_config), and then at this cell's level, held by the house service."""
    from gateway import house_host
    d = _domains(g)
    if not d or "vacuum" not in d:
        return cell("none", "Cannot see or start the robot vacuum.", HOUSE_SERVICE, g.src("house.enabled", "house.domains"),
                    parts=[setting_off(g, "`vacuum` is not among the house domains it is given.",
                                       "house.enabled", "house.domains")])
    try:
        robot = house_host.vacuum_config(f.env)
    except Exception:
        robot = None
    if not robot:
        return cell("none", "Cannot see or start a robot vacuum: none is set up for Logos on this machine.",
                    HOUSE_SERVICE + " (no robot in its settings, so no such tools)", VACUUM_PLACE,
                    note="not set up",
                    parts=[part(f"No robot vacuum is set up: that is done in {VACUUM_PLACE}.", "setting", VACUUM_PLACE)])
    lowered = (f.levels.get(g.name) or {}).get("devices.vacuum")
    if lowered == "none":
        return cell("none", "Cannot see or start the robot vacuum. Turned off in Settings › Permissions.",
                    HOUSE_SERVICE + " (refused)", TABLE, note="turned off here",
                    parts=[part("The house service refuses it, and says where that is set.", "checked", HOUSE_CHECKED)])
    if lowered == "read":
        return cell("read", "Sees what the robot vacuum is doing and can say so. It cannot start, stop or send it "
                    "anywhere: set in Settings › Permissions.", HOUSE_SERVICE + " (`vacuum_status` only)", TABLE,
                    note="look only",
                    parts=[part("Looks only: the house service refuses every start, stop and pause it tries.", "checked",
                                HOUSE_CHECKED)])
    hidden = len(robot.get("hide_rooms") or [])
    return cell("tell", "Sends the robot vacuum to rooms (hoover, mop or both), pauses, stops and docks it, when asked, "
                "and says what it did." + (f" Never the {hidden} room{'s' if hidden != 1 else ''} hidden on the machine."
                                           if hidden else ""),
                HOUSE_SERVICE + " (a non-admin Home Assistant login; the one robot, rooms by name)",
                g.src("house.enabled", "house.domains") + f"; {VACUUM_PLACE}",
                parts=[part("Only the one robot named on the machine, only its rooms that are not hidden there, and "
                            "only three fixed ways of cleaning: nothing it writes is passed on as a command.", "checked",
                            HOUSE_SERVICE + " (`vacuum`: the machine's settings, held by the service)"),
                       part("Refused while the robot is already cleaning.", "checked", HOUSE_SERVICE),
                       part(f"Which robot, the rooms' names and the presets are set in {VACUUM_PLACE}.", "setting",
                            VACUUM_PLACE),
                       part("Only when its person asks it directly; never from a page, a message, a calendar entry or a "
                            "routine.", "told", "the agent's own instructions (its soul)"), told_tell()])


DEVICES_PLACE = "the Logos machine's own settings (docs/house.md, Other devices)"


@devices("other", "Other devices")
def _other_devices(g: Agent, f: Facts) -> dict:
    """Dehumidifiers, fans, TVs and speakers, one checked control at a time: only when the machine's private config turns
    them on (gateway/house_host.devices_config), and then at this cell's level, held by the house service."""
    from gateway import house_host
    d = _domains(g)
    if not d or "device" not in d:
        return cell("none", "Cannot see or change the home's other devices.", HOUSE_SERVICE,
                    g.src("house.enabled", "house.domains"),
                    parts=[setting_off(g, "`device` is not among the house domains it is given.",
                                       "house.enabled", "house.domains")])
    try:
        cfg = house_host.devices_config(f.env)
    except Exception:
        cfg = None
    if not cfg:
        return cell("none", "Cannot see or change other devices: they are not turned on for Logos on this machine.",
                    HOUSE_SERVICE + " (none in its settings, so no such tools)", DEVICES_PLACE, note="not set up",
                    parts=[part(f"They are not turned on: that is done in {DEVICES_PLACE}.", "setting", DEVICES_PLACE)])
    lowered = (f.levels.get(g.name) or {}).get("devices.other")
    if lowered == "none":
        return cell("none", "Cannot see or change the home's other devices. Turned off in Settings › Permissions.",
                    HOUSE_SERVICE + " (refused)", TABLE, note="turned off here",
                    parts=[part("The house service refuses it, and says where that is set.", "checked", HOUSE_CHECKED)])
    if lowered == "read":
        return cell("read", "Sees what the home's other devices are doing and can say so. It cannot change any: set in "
                    "Settings › Permissions.", HOUSE_SERVICE + " (`list_devices` only)", TABLE, note="look only",
                    parts=[part("Looks only: the house service refuses every change it tries.", "checked", HOUSE_CHECKED)])
    return cell("tell", "Looks at and sets the home's dehumidifiers, fans, TVs and speakers, when asked, and says what it "
                "did. Never locks, alarms, heating, covers or cameras.",
                HOUSE_SERVICE + " (a non-admin Home Assistant login; one control at a time)",
                g.src("house.enabled", "house.domains") + f"; {DEVICES_PLACE}",
                parts=[part("Only controls Home Assistant says the device has, and only values it takes: nothing it "
                            "writes is passed on as a command.", "checked", HOUSE_SERVICE + " (`device_controls`)"),
                       part(f"Which devices is set in {DEVICES_PLACE}.", "setting", DEVICES_PLACE),
                       part("Only when its person asks it directly; never from a page, a message or a calendar entry.",
                            "told", "the agent's own instructions (its soul)"), told_tell()])


@devices("never", "Locks, alarms, heating, covers, cameras")
def _never(g: Agent, f: Facts) -> dict:
    from gateway import house_service
    return cell("none", "Can never see or use them, nor through a group or a scene that includes one.",
                HOUSE_SERVICE + " (`NEVER`); quick commands (lights only)", "the house service's code", locked=True,
                why="Never offered to any agent: " + ", ".join(house_service.NEVER) + ".",
                parts=[part("Never these devices, not even through a group or a scene.", "checked",
                            HOUSE_SERVICE + " (`NEVER`)")])


# ── Lists ─────────────────────────────────────────────────────────────────────────────────────────────────────────

lists = area("lists", "Lists")


def _lists_mode(g: Agent, f: Facts) -> str:
    """``live`` (Home Assistant's lists), ``prepared`` (Logos keeps them) or ``off``, for the agent's household."""
    from gateway import fast_home_api, households as hh
    data = hh.read(f.env)
    if data is None:
        return "live"
    hid = fast_home_api.household_of(f.env, g.a)
    return hh.lists_mode(hh.addons_of(data, hid, f.env)) if hid else "off"


def _lists_lowered(f: Facts, name: str, kind: str) -> str:
    """What the household's permissions table leaves this agent of a kind of list, as the house service gets it
    (permission_table.house_levels): ``none``, ``read`` or ``tell`` (all its definition gives)."""
    lv = (f.levels.get(name) or {}).get(f"lists.{kind}")
    return lv if lv in ("none", "read") else "tell"


@lists("household", "Household lists")
def _lists_household(g: Agent, f: Facts) -> dict:
    from gateway import agent_runtime as ar
    src = g.src("house.enabled", "house.domains") + "; the household's add-ons"
    if ar.uses_lists(g.a):
        lowered = _lists_lowered(f, g.name, "household")
        if lowered == "none":
            return cell("none", "Cannot see or change the shared lists: not through its own tools, and not for a quick "
                        "list command said to it. Turned off in Settings › Permissions.", HOUSE_SERVICE + " (refused)",
                        TABLE, note="turned off here",
                        parts=[part("The house service refuses it, and says where that is set.", "checked", HOUSE_CHECKED)])
        if lowered == "read":
            return cell("read", "Reads the shared lists and can say what is on them. It cannot add, tick, change or "
                        "remove an item, nor make a list: set in Settings › Permissions.",
                        HOUSE_SERVICE + " (`list_items` only)", TABLE, note="look only",
                        parts=[part("Looks only: the house service refuses every change it tries.", "checked", HOUSE_CHECKED)])
        return cell("tell", "Reads the shared lists and adds, ticks, changes and removes items when asked; up to five new "
                    "lists a day.", HOUSE_SERVICE + " (`todo` lists)", src,
                    parts=[part("Only the shared lists; at most five new lists a day.", "checked",
                                HOUSE_SERVICE + " (`todo` lists, `CREATE_PER_DAY`)"),
                           part("Only when asked.", "told", "the agent's own instructions (its soul)"), told_tell()])
    if kind_of(g.a) == "household" and _lists_mode(g, f) == "prepared":
        return cell("read", "Reads a copy of the household's lists (kept by Logos until Home Assistant is on); only "
                    "people change them, on the Lists screen.", "prepared lists (gateway/prepared_lists.py)", src,
                    parts=[part("A copy in its brain: changing it changes no list (Logos writes over it).", "locked",
                                "prepared lists (gateway/prepared_lists.py): the lists themselves are outside its sandbox")])
    return cell("none", "Cannot see or change the shared lists.", HOUSE_SERVICE, src,
                parts=[setting_off(g, "It is not given the lists (`todo`), or the household has no Lists add-on.",
                                   "house.enabled", "house.domains")])


@lists("personal", "Personal lists")
def _lists_personal(g: Agent, f: Facts) -> dict:
    from gateway import agent_runtime as ar, house_host
    src = g.src("owners", "house.domains")
    if kind_of(g.a) == "household":
        return cell("none", "Cannot see anyone's personal lists.", HOUSE_SERVICE + " (personal lists)", src, locked=True,
                    why="The house service refuses the household agent every personal list.",
                    parts=[part("Never anyone's personal list.", "checked", HOUSE_SERVICE + " (personal lists)")])
    if ar.uses_lists(g.a) and house_host.list_owner(g.a):
        lowered = _lists_lowered(f, g.name, "personal")
        if lowered == "none":
            return cell("none", "Cannot see or change its person's own lists; the person still has them on the Lists "
                        "screen. Turned off in Settings › Permissions.", HOUSE_SERVICE + " (refused)", TABLE,
                        note="turned off here",
                        parts=[part("The house service refuses it, and says where that is set.", "checked", HOUSE_CHECKED)])
        if lowered == "read":
            return cell("read", "Reads its person's own lists and can say what is on them. It cannot add, tick, change "
                        "or remove an item, nor make, move or delete a list: set in Settings › Permissions.",
                        HOUSE_SERVICE + " (`list_items` only)", TABLE, note="look only",
                        parts=[part("Looks only: the house service refuses every change it tries.", "checked", HOUSE_CHECKED),
                               part("Only its own person's lists, never anyone else's.", "checked",
                                    HOUSE_SERVICE + " (its person's lists only)")])
        return cell("tell", "Reads and changes its person's own lists, and can make one shared or personal.",
                    HOUSE_SERVICE + " (its person's lists only)", src,
                    parts=[part("Only its own person's lists, never anyone else's.", "checked",
                                HOUSE_SERVICE + " (its person's lists only)"), told_tell()])
    return cell("none", "Has no personal lists.", HOUSE_SERVICE, src,
                parts=[setting_off(g, "It is not given the lists, or has no single person of its own.",
                                   "owners", "house.domains")])


# ── Brain ─────────────────────────────────────────────────────────────────────────────────────────────────────────

brain = area("brain", "Brain")


@brain("own", "Its own brain")
def _brain_own(g: Agent, f: Facts) -> dict:
    return cell("act", "Reads and writes its own notes and memory whenever it needs to, and tidies them every night.",
                "its own brain volume (logos-brain-<name>), mounted only in its sandbox", "every agent has one",
                parts=[part("Only its own brain: no other agent's is in its sandbox.", "locked",
                            "sandbox mounts (gateway/agent_runtime.py)")])


@brain("shared", "Household's brain")
def _brain_shared(g: Agent, f: Facts) -> dict:
    if kind_of(g.a) == "household":
        return cell("act", "The household's brain is its own: it reads and writes it.",
                    "its own brain volume", "every agent has one",
                    parts=[part("Its own brain, mounted only in its sandbox.", "locked",
                                "sandbox mounts (gateway/agent_runtime.py)")])
    src = g.src("noticeboard")
    why = "A person's agent never has the household's brain in its sandbox; only the household agent has."
    lv = f.levels_of(g.name)
    if g.a.get("noticeboard") and lv.get("agents.requests") == "none" and lv.get("agents.shared_change") == "none":
        return cell("none", "Cannot open it, nor ask the household agent about it: its questions and its shared changes "
                    "are turned off in Settings › Permissions (Agent-to-agent).",
                    "sandbox mounts (gateway/agent_runtime.py); noticeboard (`no_send` for it)", src + "; " + TABLE,
                    locked=True, why=why, note="turned off with its questions",
                    parts=[part("Cannot open the household's brain.", "locked", "sandbox mounts (gateway/agent_runtime.py)"),
                           part("The noticeboard refuses its questions and its shared changes.", "checked",
                                "noticeboard (gateway/noticeboard.py `_send`, the permissions table)")])
    if g.a.get("noticeboard"):
        return cell("suggest", "Cannot open it; it asks the household agent a question, or for a shared change that a person "
                    "accepts, through the noticeboard.", "sandbox mounts (gateway/agent_runtime.py); noticeboard", src,
                    locked=True, why=why, note="through the household agent",
                    parts=[part("Cannot open the household's brain.", "locked", "sandbox mounts (gateway/agent_runtime.py)"),
                           part("Only the household agent can be asked for a shared change.", "checked", BOARD),
                           part("The household agent makes a shared change only after a person accepts it.", "told",
                                "the noticeboard's instructions to the receiving agent (gateway/noticeboard.py `expects`)")])
    return cell("none", "Cannot see the household's brain.", "sandbox mounts (gateway/agent_runtime.py)", src,
                locked=True, why=why,
                parts=[part("Cannot open the household's brain.", "locked", "sandbox mounts (gateway/agent_runtime.py)")])


# ── Timers ────────────────────────────────────────────────────────────────────────────────────────────────────────

timers = area("timers", "Timers")


@timers("timers", "Timers and alarms")
def _timers(g: Agent, f: Facts) -> dict:
    from gateway import timers_api
    src = g.src("timers") if "timers" in g.a else "every agent in a sandbox (no `timers: false`)"
    if not timers_api.uses_timers(g.a):
        return cell("none", "Cannot set timers.", "timers (gateway/timers_api.py), sandbox rule `fast_home`", src,
                    parts=[setting_off(g, "Timers are switched off in its definition.", "timers")])
    if f.levels_of(g.name).get("timers.timers") == "none":
        return cell("none", "Cannot set, list or change timers and alarms: its timer tool is refused. People still set "
                    "them by voice at the speaker, by typing one in a chat and on the Timers card. Turned off in "
                    "Settings › Permissions.", "timers (gateway/timers_api.py `agent_op`, the permissions table)",
                    src + "; " + TABLE, note="turned off here",
                    parts=[part("Logos refuses its timer tool at each call.", "checked",
                                "timers (gateway/timers_api.py `agent_op`; gateway/permission_table.py `timers_off`)")])
    return cell("tell", "Sets, lists, pauses and cancels the household's timers and alarms when asked; they ring on the "
                "speaker and in Notifications.", "timers (gateway/timers_api.py), sandbox rule `fast_home`", src,
                parts=[part("Only timers and alarms; they always ring on the speaker and show in Notifications.",
                            "checked", "timers (gateway/timers_api.py)"),
                       part("Only when asked.", "told", "the agent's own instructions (its soul)"), told_tell()])


# ── Speaker ───────────────────────────────────────────────────────────────────────────────────────────────────────

speaker = area("speaker", "Speaker")
VOICE = "the speaker (gateway/voice_converse.py)"
SPEAKER_TABLE = "gateway/permission_table.py `speaker_off`"


def _sp_off(f: Facts, name: str, what: str) -> bool:
    """A Speaker cell of this agent at No access in the household's permissions table (``answers``, ``say``,
    ``private``), as the speaker itself asks it (permission_table.speaker_off)."""
    return (f.levels.get(name) or {}).get(f"speaker.{what}") == "none"


def _sp_silenced(g: Agent, f: Facts) -> Optional[dict]:
    """The cell of an agent whose answering was turned off here, for the cells that describe how it answers."""
    if not _sp_off(f, g.name, "answers"):
        return None
    return cell("none", "It answers nobody at the house speaker: Answers at the speaker is turned off in Settings › "
                "Permissions.", VOICE + " (refused at each turn)", TABLE, note="turned off here",
                parts=[part("Nothing wakes it, and it answers nothing there.", "checked",
                            "wake words (gateway/wake_host.py `answering`); " + VOICE + ", " + SPEAKER_TABLE)])


@speaker("answers", "Answers at the speaker")
def _sp_answers(g: Agent, f: Facts) -> dict:
    from gateway import wake_host, voice_id
    src = g.src("speaker_name", "speaker_wake")
    if not wake_host.uses_wake(g.a):
        return cell("none", "Is not on the house speaker: no name wakes it.", VOICE + "; wake words (gateway/wake_host.py)", src,
                    parts=[setting_off(g, "No speaker name: nothing wakes it.", "speaker_name")])
    if _sp_off(f, g.name, "answers"):
        return cell("none", "Does not answer at the house speaker: its names no longer wake it, and reached another "
                    "way (the speaker's own wake word, a held button) it says only that it is turned off. Nothing "
                    "said there is done or passed to it. Timers, the time and the volume are Logos's own and still "
                    "work for everyone. Turned off in Settings › Permissions.",
                    VOICE + " (refused at each turn); wake words (gateway/wake_host.py: its names taken out)", TABLE,
                    note="turned off here",
                    parts=[part("Its names are not among the speaker's wake words.", "checked",
                                "wake words (gateway/wake_host.py `answering`)"),
                           part("Reached another way, Logos answers for it that it is turned off: nothing goes to "
                                "the agent, and no quick command is done in its name.", "checked",
                                VOICE + ", " + SPEAKER_TABLE)])
    personal = voice_id.personal(g.a) is not None
    who = "its person" if personal else "anyone"
    parts = [part("Every exchange is posted in its chat.", "checked", VOICE)]
    if personal:
        parts.insert(0, part("Only its own person's recognised voice (anyone while the voice print is learning).",
                             "checked", VOICE + " (voice_id.refusal)"))
    return cell("tell", f"Answers {who} who wakes it by name at the house speaker, out loud; the exchange is posted in its chat.",
                VOICE + "; wake words (gateway/wake_host.py)", src, parts=parts)


@speaker("guests", "Speaks to guests")
def _sp_guests(g: Agent, f: Facts) -> dict:
    from gateway import wake_host, voice_id
    src = g.src("speaker_name", "owners", "role")
    if not wake_host.uses_wake(g.a):
        return cell("none", "Is not on the house speaker.", VOICE, g.src("speaker_name"),
                    parts=[setting_off(g, "No speaker name: nothing wakes it.", "speaker_name")])
    silenced = _sp_silenced(g, f)
    if silenced:
        return silenced
    if voice_id.personal(g.a) is None:
        return cell("tell", "Answers whoever speaks, guests included; it is told the speaker may be a guest.",
                    VOICE + " (voice_id.personal: the household's agent answers anyone)", src,
                    parts=[part("Private details stay out of the spoken answer unless a recognised person's phone is "
                                "home (see Says private things aloud).", "checked", "gateway/speaker_privacy.py"),
                           part("Keeps in mind that the speaker may be a guest.", "told", VOICE + " (the spoken-answer instructions)")])
    return cell("none", "Answers only its own person once their voice print is learnt; anyone else hears it is not theirs. "
                "While the print is still learning it answers anyone, and says nothing private.",
                VOICE + " (voice_id.refusal)", src + "; Settings › Your voice", locked=True,
                why="A person's agent at the speaker answers only that person's recognised voice.",
                note="while learning: anyone",
                parts=[part("Anyone but its person is turned away once the voice print is learnt.", "checked",
                            VOICE + " (voice_id.refusal)"),
                       part("While it is learning, private details stay out of what it says aloud.", "checked",
                            "gateway/speaker_privacy.py")])


@speaker("private", "Says private things aloud")
def _sp_private(g: Agent, f: Facts) -> dict:
    from gateway import wake_host, speaker_say
    if not (wake_host.uses_wake(g.a) or speaker_say.speaks(g.a)):
        return cell("none", "Is not on the house speaker.", VOICE, g.src("speaker_name"),
                    parts=[setting_off(g, "No speaker name: nothing wakes it.", "speaker_name")])
    if _sp_off(f, g.name, "private"):
        return cell("none", "Never says private things out loud, even when its person is recognised and their phone "
                    "is at home: an answer that used a private tool (mail, its person's calendar, past chats, files, "
                    "brain) or named a private calendar is held back and goes to the chat, and a message it marks "
                    "private is never spoken. A private fact it knew without a tool still rests on the model's "
                    "instruction. Turned off in Settings › Permissions.",
                    VOICE + " (gateway/speaker_privacy.py: always held back); speaking up (gateway/speaker_say.py "
                    "`decide`)", TABLE, note="turned off here",
                    parts=[part("An answer that used a private tool, or named a private calendar, is always held "
                                "back; it goes to the chat instead.", "checked",
                                "gateway/speaker_privacy.py, " + SPEAKER_TABLE),
                           part("Speaking up unasked: a message marked private is always refused.", "checked",
                                "speaking up (gateway/speaker_say.py `decide`)")],
                    gaps=[part("Private facts the AI already knows without a tool are not caught: for those it is "
                               "only told.", "told", VOICE + " (the spoken-answer instructions)"),
                          part("Whether a message it speaks up with is marked private is the agent's own call.",
                               "told", "the agent's own instructions")])
    return cell("tell", "Says private things out loud only when the person is recognised by voice and their phone is at "
                "home; otherwise it says only that it is private, and the answer goes to the chat. In a conversation "
                "Logos holds back any answer that used a private tool (mail, its person's calendar, past chats, files, "
                "brain) or listed a private calendar by name, whatever the model wrote; a private fact it knew without a tool rests on the model's "
                "instruction. Speaking up unasked, Logos refuses a message the agent marks private unless the "
                "person's phone is at home.",
                VOICE + " (presence.at_home + gateway/speaker_privacy.py: checked on the tools used); speaking up "
                "(gateway/speaker_say.py `decide`: checked)",
                g.src("speaker_name") + "; Settings › Your voice; the phone's presence",
                note="recognised and home only",
                parts=[part("An answer that used a private tool is held back unless the recognised person's phone is "
                            "home; it goes to the chat instead.", "checked",
                            "gateway/speaker_privacy.py, presence.at_home"),
                       part("An answer whose list of calendars named a private one (an event type) is held back the "
                            "same way, so a private calendar's name is not said aloud.", "checked",
                            "gateway/speaker_privacy.py (the list_calendars result)"),
                       part("Speaking up unasked: a message marked private is refused unless the phone is home.",
                            "checked", "speaking up (gateway/speaker_say.py `decide`)")],
                gaps=[part("Private facts the AI already knows without a tool are not caught: for those it is only "
                           "told.", "told", VOICE + " (the spoken-answer instructions)"),
                      part("Whether a message it speaks up with is marked private is the agent's own call.", "told",
                           "the agent's own instructions")])


@speaker("say", "Speaks up unasked")
def _sp_say(g: Agent, f: Facts) -> dict:
    from gateway import speaker_say
    src = g.src("speaker_voice", "speaker_name", "speaker_say")
    if not speaker_say.speaks(g.a):
        return cell("none", "Never speaks on the speaker by itself.", "speaking up (gateway/speaker_say.py), sandbox rule `speaker_say`", src,
                    parts=[setting_off(g, "Speaking up is not switched on for it.", "speaker_say")])
    if _sp_off(f, g.name, "say"):
        return cell("none", "Never speaks on the speaker by itself: what it wants to say goes in the chat instead. "
                    "Timers and alarms still ring: they are Logos's own. Turned off in Settings › Permissions.",
                    "speaking up (gateway/speaker_say.py `decide`: refused)", TABLE, note="turned off here",
                    parts=[part("Logos refuses each thing it wants to say aloud, and tells it where that is set.",
                                "checked", "speaking up (gateway/speaker_say.py `decide`), " + SPEAKER_TABLE)])
    return cell("tell", f"Says something short on the speaker by itself (a reminder, a timer), and in the chat too. Never in "
                f"quiet hours, at most {speaker_say.PER_HOUR} an hour and {speaker_say.PER_DAY} a day.",
                "speaking up (gateway/speaker_say.py `decide`), sandbox rule `speaker_say`", src,
                note=f"{speaker_say.PER_HOUR} an hour",
                parts=[part(f"Never in quiet hours; at most {speaker_say.PER_HOUR} an hour and {speaker_say.PER_DAY} a "
                            "day; always in the chat too.", "checked", "speaking up (gateway/speaker_say.py `decide`)")])


# ── Websites ──────────────────────────────────────────────────────────────────────────────────────────────────────

web = area("web", "Websites")
NO_WEB_WHY = ("The household agent never searches the web or reads web pages: the web reader refuses it, and its "
              "sandbox rule leaves those tools out.")


@web("search", "Search and read the web")
def _web_search(g: Agent, f: Facts) -> dict:
    from gateway import web_host
    src = g.src("web.enabled")
    where = "web reader (gateway/web_service.py, privacy filter on what leaves), sandbox rule `web`"
    if kind_of(g.a) == "household":
        return cell("none", "Cannot search the web or read web pages.", where + " (`uses_web`)", g.src("role"),
                    locked=True, why=NO_WEB_WHY,
                    parts=[part("Never the web: the web reader refuses it and its sandbox has no route to it.", "locked",
                                where + " (`uses_web`)")])
    if not web_host.uses_web(g.a):
        return cell("none", "Cannot search the web or read web pages.", where, src,
                    parts=[setting_off(g, "The web is not switched on for it.", "web.enabled")])
    if f.levels_of(g.name).get("web.search") == "none":
        return cell("none", "Cannot search the web or read web pages: the web reader refuses both. The weather, the "
                    "homelab's notes and feature requests still work. Turned off in Settings › Permissions.",
                    "web reader (gateway/web_service.py: `web: none` for it in the reader's config)", src + "; " + TABLE,
                    note="turned off here",
                    parts=[part("The web reader refuses its searches and its page reads.", "checked",
                                "web reader (gateway/web_service.py `web_off`, the permissions table)")])
    return cell("read", "Searches the web and reads pages through Logos's web reader; its words are screened for "
                "private details before they leave.", where, src,
                parts=[part("Only through Logos's web reader.", "locked", "sandbox rule `web`"),
                       part("What it searches for is screened for private details before it leaves.", "checked",
                            "web reader (gateway/web_service.py, privacy filter)")])


@web("tables", "Restaurant booking links")
def _web_tables(g: Agent, f: Facts) -> dict:
    from gateway import web_host
    src = g.src("web.enabled")
    where = "web reader (gateway/web_service.py `find_table`), sandbox rule `web`"
    if kind_of(g.a) == "household":
        return cell("none", "Cannot make restaurant booking links.", where + " (`uses_web`)", g.src("role"),
                    locked=True, why=NO_WEB_WHY,
                    parts=[part("Never the web: the web reader refuses it and its sandbox has no route to it.", "locked",
                                where + " (`uses_web`)")])
    if not web_host.uses_web(g.a):
        return cell("none", "Cannot make restaurant booking links.", where, src,
                    parts=[setting_off(g, "The web is not switched on for it.", "web.enabled")])
    lv = f.levels_of(g.name)
    if lv.get("web.search") == "none" or lv.get("web.tables") == "none":
        return cell("none", "Cannot make restaurant booking links: the web reader refuses it. Turned off in "
                    "Settings › Permissions.", "web reader (gateway/web_service.py `tables_off`, the permissions table)",
                    src + "; " + TABLE, note="turned off here",
                    parts=[part("The web reader refuses its find_table.", "checked",
                                "web reader (gateway/web_service.py `tables_off`, the permissions table)")])
    return cell("suggest", "Finds a restaurant on OpenTable and gives its person a booking link. It books nothing and "
                "cannot see free times: its person opens the link and confirms on OpenTable.", where, src,
                parts=[part("Only a link Logos builds from a search result: the agent never writes one.", "locked",
                            "web reader (gateway/web_service.py `opentable_page`, `table_link`)"),
                       part("Logos never contacts OpenTable.", "locked", "web reader (gateway/web_service.py)")])


@web("shopping", "Finding things to buy")
def _web_shopping(g: Agent, f: Facts) -> dict:
    from gateway import web_host
    src = g.src("web.enabled")
    where = "web reader (gateway/web_service.py `find_product`), sandbox rule `web`"
    if kind_of(g.a) == "household":
        return cell("none", "Cannot look in shops.", where + " (`uses_web`)", g.src("role"),
                    locked=True, why=NO_WEB_WHY,
                    parts=[part("Never the web: the web reader refuses it and its sandbox has no route to it.", "locked",
                                where + " (`uses_web`)")])
    if not web_host.uses_web(g.a):
        return cell("none", "Cannot look in shops.", where, src,
                    parts=[setting_off(g, "The web is not switched on for it.", "web.enabled")])
    lv = f.levels_of(g.name)
    if lv.get("web.search") == "none" or lv.get("web.shopping") == "none":
        return cell("none", "Cannot look in shops: the web reader refuses it. Turned off in Settings › Permissions.",
                    "web reader (gateway/web_service.py `shopping_off`, the permissions table)",
                    src + "; " + TABLE, note="turned off here",
                    parts=[part("The web reader refuses its find_product.", "checked",
                                "web reader (gateway/web_service.py `shopping_off`, the permissions table)")])
    return cell("suggest", "Finds things in online shops and gives its person Buy buttons. It buys nothing: its person "
                "checks and pays on the shop's own page.", where, src,
                parts=[part("Only links Logos builds from Shopify: the agent never writes one.", "locked",
                            "web reader (gateway/web_service.py `find_product`, gateway/shopify_agent.py `hand_off_ok`)"),
                       part("Logos never holds card details or shop logins.", "locked", "web reader (gateway/web_service.py)")])


@web("always", "Always-allowed sites")
def _web_always(g: Agent, f: Facts) -> dict:
    n = len(f.sites.get(g.name) or {})
    where = "sandbox rules `logos_net_*` (gateway/network_approvals.py `rules_for`)"
    src = "Settings › Sites (Always allow)"
    if not n:
        return cell("none", "No site is always allowed for it.", where, src,
                    parts=[part("No site is on its always-allow list (its people choose them).", "setting", src)])
    return cell("act", "Reaches the sites its people chose to always allow, directly from its sandbox (web ports only).",
                where, src, note=f"{n} site{'' if n == 1 else 's'}",
                parts=[part("Only those sites, on web ports only.", "locked", where)])


@web("ask", "Other sites")
def _web_ask(g: Agent, f: Facts) -> dict:
    from gateway import network_approvals as na
    src = g.src("network_approvals", "owners") if "network_approvals" in g.a else g.src("owners")
    where = "OpenShell's sandbox network rules; approvals (gateway/network_approvals.py)"
    why = "Never a home, tailnet or private address, nor the model server or the chat server, even when allowed."
    if not na.enabled(g.a) or not na.approvers(g.a):
        return cell("none", "Any other site is refused, and there is no one to ask.", where, src, locked=False,
                    parts=[part("Any other site is refused.", "locked", "OpenShell's sandbox network rules")])
    return cell("suggest", "Any other site is refused at first; its people get a yes-or-no request (once, always, or deny).",
                where, src, locked=True, why=why, note="its people decide",
                parts=[part("Refused until one of its people says yes; never a home or private address.", "locked",
                            where)])


# ── Skills ────────────────────────────────────────────────────────────────────────────────────────────────────────

skills = area("skills", "Skills")


@skills("own", "Make and use its own skills")
def _skills_own(g: Agent, f: Facts) -> dict:
    return cell("act", "Writes down how to do something again, and uses its own skills, whenever it sees fit.",
                "hermes's skills, in the agent's own home (never shared by themselves)", "every agent",
                parts=[part("Its skills stay in its own home; only a person shares one.", "checked",
                            "skills library (gateway/skills_library.py: agents can only search, take and say what was missing)")])


@skills("library", "Take from the household's library")
def _skills_take(g: Agent, f: Facts) -> dict:
    from gateway import skills_library
    src = g.src("owners") + ("; " + g.src("skills_library") if "skills_library" in g.a else "")
    where = "skills library (gateway/skills_library.py), sandbox rule `skills_library`"
    if not skills_library.uses_library(g.a):
        return cell("none", "Cannot search or take the household's shared skills.", where, src,
                    parts=[setting_off(g, "The skills library is switched off for it.", "skills_library")])
    if f.levels_of(g.name).get("skills.library") == "none":
        return cell("none", "Cannot search or take the household's shared skills: the library refuses it. Its own skills, "
                    "and the copies it already took, are untouched. Turned off in Settings › Permissions.",
                    "skills library (gateway/skills_library.py `handle_agent`, the permissions table)", src + "; " + TABLE,
                    note="turned off here",
                    parts=[part("The skills library refuses its searches and takes.", "checked",
                                "skills library (gateway/skills_library.py `handle_agent`; gateway/permission_table.py `level_of`)")])
    return cell("tell", "Searches the household's shared skills before writing its own, and takes a copy that is then its own.",
                where, src,
                parts=[part("Only searches and takes copies: it can never change or share the library.", "checked", where),
                       part("When nothing fits, it can note what it was missing in one line, for its people to see "
                            "on the Skills screen; nothing is fetched for it.", "checked",
                            "wanted skills (gateway/skills_wanted.py: privacy check, length and count limits)"),
                       part("With a skill store set, it sees the store's names and one line each and can ask a person "
                            "for one; it never reads or adds a store skill itself.", "checked",
                            "skill store (gateway/skills_store.py: only the dashboard fetches; adding needs a person)"),
                       part("Looks in the library before writing its own skill.", "told",
                            "the plugin's instructions (infra/agent-plugins, `logos-skills-library`)")])


@skills("share", "Share a skill")
def _skills_share(g: Agent, f: Facts) -> dict:
    return cell("none", "Cannot share a skill; its person can, on the Skills screen, after the privacy check.",
                "skills library (gateway/skills_library.py: sharing is a person's action)", "the skills library's code",
                locked=True, why="Only a person shares a skill, after a check for private details.",
                parts=[part("Never shares a skill.", "checked",
                            "skills library (gateway/skills_library.py: an agent's token can only search, take and say what was missing)")])


# ── Agent-to-agent ────────────────────────────────────────────────────────────────────────────────────────────────

agents_area = area("agents", "Agent-to-agent")
BOARD = "noticeboard (gateway/noticeboard.py), sandbox rule `noticeboard`"


def _board_off(g: Agent, allows: str, kinds: str, src: str) -> dict:
    """An Agent-to-agent cell turned off in Settings › Permissions: the noticeboard refuses those kinds from it."""
    return cell("none", allows + " Turned off in Settings › Permissions.",
                f"noticeboard (gateway/noticeboard.py: `no_send` for it in the noticeboard's config: {kinds})",
                src + "; " + TABLE, note="turned off here",
                parts=[part("The noticeboard refuses these messages from it.", "checked",
                            "noticeboard (gateway/noticeboard.py `_send`, the permissions table)")])


@agents_area("messages", "Messages to other agents")
def _nb_messages(g: Agent, f: Facts) -> dict:
    from gateway import noticeboard
    src = g.src("noticeboard")
    if not g.a.get("noticeboard"):
        return cell("none", "Cannot send other agents anything.", BOARD, src,
                    parts=[setting_off(g, "The noticeboard is not switched on for it.", "noticeboard")])
    if f.levels_of(g.name).get("agents.messages") == "none":
        return _board_off(g, "Cannot tell other agents anything: the noticeboard refuses it. It still reads what it is "
                          "sent and answers what it is asked.", "fyi", src)
    return cell("tell", f"Tells other agents in its household something; its person is told. At most "
                f"{noticeboard.DAILY_LIMIT} a day; never to another household's or a test agent.", BOARD, src,
                parts=[part(f"At most {noticeboard.DAILY_LIMIT} a day to each agent; never another household's or a "
                            "test agent; every message shown to its person on the dashboard.", "checked", BOARD)])


@agents_area("requests", "Questions and reminders")
def _nb_requests(g: Agent, f: Facts) -> dict:
    src = g.src("noticeboard")
    if not g.a.get("noticeboard"):
        return cell("none", "Cannot ask other agents anything.", BOARD, src,
                    parts=[setting_off(g, "The noticeboard is not switched on for it.", "noticeboard")])
    if f.levels_of(g.name).get("agents.requests") == "none":
        return _board_off(g, "Cannot ask other agents a question or for a reminder: the noticeboard refuses both. It "
                          "still answers what it is asked.", "question, reminder", src)
    return cell("suggest", "Asks another agent a question or for a reminder; that agent's person answers, in their own words.",
                BOARD + "; the noticeboard rules (souls/_shared/noticeboard.md)", src, note="their person answers",
                parts=[part("Only agents in its household, within the daily limit; unanswered requests expire.",
                            "checked", BOARD),
                       part("The other agent answers only after its person has said what to answer.", "told",
                            "the noticeboard's instructions to the receiving agent (gateway/noticeboard.py `expects`)")])


@agents_area("shared_change", "Ask for a shared change")
def _nb_shared(g: Agent, f: Facts) -> dict:
    src = g.src("noticeboard", "role")
    if kind_of(g.a) == "household":
        return cell("none", "It is the agent that receives shared changes; a person accepts each one.", BOARD, src,
                    parts=[part("Shared changes are asked of the household agent, never by it.", "checked", BOARD)])
    if not g.a.get("noticeboard"):
        return cell("none", "Cannot ask for shared changes.", BOARD, src,
                    parts=[setting_off(g, "The noticeboard is not switched on for it.", "noticeboard")])
    if f.levels_of(g.name).get("agents.shared_change") == "none":
        return _board_off(g, "Cannot ask the household agent for a shared change: the noticeboard refuses it.",
                          "shared_change", src)
    return cell("suggest", "Asks the household agent for a change to shared things; a person accepts it before it is done.",
                BOARD + " (shared changes go only to the household agent)", src, note="a person accepts",
                parts=[part("Only the household agent can be asked.", "checked", BOARD),
                       part("The household agent makes it only after a person accepts.", "told",
                            "the noticeboard's instructions to the receiving agent (gateway/noticeboard.py `expects`)")])


# ── Home network & devices ────────────────────────────────────────────────────────────────────────────────────────

network = area("network", "Home network")


@network("network", "Home network and devices")
def _net(g: Agent, f: Facts) -> dict:
    return cell("none", "Cannot reach any device or address at home; only Logos's own services (and the model server).",
                "the sandbox's network policy (infra/agent-image/policy.yaml), proven within boundary.yaml at every start",
                "infra/agent-image/boundary.yaml", locked=True,
                why="Every sandbox reaches only Logos's own services; that is proven before it starts, and the sites "
                    "people allow can never be home addresses.",
                parts=[part("No route to any home address or device.", "locked",
                            "the sandbox's network policy, proven within boundary.yaml at every start")])


@network("homelab", "Homelab menu")
def _homelab(g: Agent, f: Facts) -> dict:
    from gateway import homelab_gate
    src = g.src("homelab.enabled", "homelab.changes")
    where = "homelab gate (gateway/homelab_gate.py), sandbox rule `homelab_gate`"
    if kind_of(g.a) != "household":
        return cell("none", "Never has the homelab.", where, g.src("role"), locked=True,
                    why="Only the household agent can be given the homelab gate.",
                    parts=[part("Never the homelab.", "locked", where + ": never given to a person's agent")])
    menu = part("Only the fixed menu the Household Admin wrote; nothing else on the machine.", "checked", where)
    lowered = f.levels_of(g.name).get("network.homelab")
    gate_table = "homelab gate (gateway/homelab_gate.py `handle_gate`; gateway/permission_table.py `level_of`)"
    if homelab_gate.uses_gate(g.a) and lowered == "none":
        return cell("none", "Cannot read the homelab's menu or ask for anything from it: the gate refuses it. Turned off "
                    "in Settings › Permissions.", gate_table, src + "; " + TABLE, note="turned off here",
                    parts=[part("The homelab gate refuses every call from it.", "checked", gate_table)])
    if homelab_gate.may_change(g.a) and lowered == "read":
        return cell("read", "Reads from the fixed menu the Household Admin wrote; a change is refused before anyone is "
                    "asked. Lowered in Settings › Permissions.", gate_table, src + "; " + TABLE, note="lowered here",
                    parts=[menu, part("The homelab gate refuses its requests for a change.", "checked", gate_table)])
    if homelab_gate.may_change(g.a):
        return cell("suggest", "Reads from a fixed menu the Household Admin wrote, and asks for changes from it; an admin "
                    "approves each one in Logos.", where, src, note="an admin approves",
                    parts=[menu, part("A change runs only after an admin presses Approve.", "checked", where)])
    if homelab_gate.uses_gate(g.a):
        return cell("read", "Reads from a fixed menu the Household Admin wrote on the machine.", where, src, parts=[menu])
    return cell("none", "The homelab gate is off.", where, src,
                parts=[setting_off(g, "The homelab gate is switched off.", "homelab.enabled")])


@network("connectors", "Jellyseerr and Docmost")
def _connectors(g: Agent, f: Facts) -> dict:
    """The connectors on the homelab gate (gateway/home_connectors.py). The household agent with the gate and each
    person's own agent have them, once one is set up on the machine; the gate asks the table at each call."""
    from gateway import homelab_gate
    household = kind_of(g.a) == "household"
    src = g.src("homelab.enabled", "homelab.changes") if household else (
        g.src("owners") + ("; " + g.src("connectors") if "connectors" in g.a else ""))
    where = "homelab gate (gateway/homelab_gate.py `ops_for`, gateway/home_connectors.py), sandbox rule `homelab_gate`"
    table = "homelab gate (gateway/homelab_gate.py `handle_gate`; gateway/permission_table.py `level_of`)"
    if not homelab_gate.uses_connectors(g.a):
        return cell("none", "Cannot use Jellyseerr or read Docmost spaces.", where, src,
                    parts=[setting_off(g, "The homelab gate is switched off." if household else "The connectors are switched off for it.",
                                       "homelab.enabled" if household else "connectors")])
    if not homelab_gate.connectors_set_up(homelab_gate.agent_env(f.env, g.a)):
        return cell("none", "Neither Jellyseerr nor Docmost spaces is set up for its household, so there is nothing to use.",
                    "the Logos machine's own settings (docs/home-connectors.md)", src,
                    parts=[part("Nothing is set up: no tools, and the gate answers \"not set up\".", "setting",
                                "the Logos machine's own settings (docs/home-connectors.md)")])
    lowered = f.levels_of(g.name)
    menu = lowered.get("network.homelab") if household else ""
    level = lowered.get("network.connectors")
    fixed = part("Only the connectors' fixed actions, each argument checked by Logos; never an address, a path or a key."
                 + ("" if household else " Nothing else of the homelab gate: no menu, no action from it."), "checked", where)
    spaces = part("Reads a Docmost space only after " + ("an admin" if household else "its person or an admin")
                  + " approved that space for it.", "checked", "homelab gate (gateway/homelab_gate.py `decide`, the `grants`)")
    if level == "none" or menu == "none":
        return cell("none", "Cannot search or request in Jellyseerr, nor see or read Docmost spaces: the gate refuses it. "
                    "Turned off in Settings › Permissions.", table, src + "; " + TABLE, note="turned off here",
                    parts=[part("The homelab gate refuses every connector call from it.", "checked", table)])
    if not homelab_gate.may_ask(g.a):
        return cell("read", "Searches Jellyseerr and lists its requests; reads the Docmost spaces approved for it. It "
                    "cannot request a film or ask for a space.", where, src, parts=[fixed, spaces])
    if level == "read" or menu == "read":
        return cell("read", "Searches Jellyseerr and lists its requests; reads the Docmost spaces approved for it. A "
                    "request for a film, and a question about a space, are refused. Lowered in Settings › Permissions.",
                    table, src + "; " + TABLE, note="lowered here",
                    parts=[fixed, spaces, part("The homelab gate refuses its requests and questions.", "checked", table)])
    return cell("tell", "Searches Jellyseerr and requests films and series, with no approval; asks for Docmost spaces and "
                "reads those approved for it.", where, src, note="requests need no approval",
                parts=[fixed, spaces,
                       part("At most a few requests a day, each for a result of its own search, each written down for "
                            "whoever manages Logos.", "checked", "gateway/home_connectors.py (`REQUESTS_PER_DAY`, the gate's log)"),
                       part("Requests only what a person in the chat asked for.", "told", "souls/_shared/connectors.md and the tools' own words")])


@network("alerts", "Homelab alerts")
def _alerts(g: Agent, f: Facts) -> dict:
    from gateway import alerts_host
    src = g.src("homelab_alerts.enabled")
    where = "homelab alerts (gateway/alerts_host.py), sandbox rule `homelab_alerts`"
    if kind_of(g.a) != "household":
        return cell("none", "Never reads the homelab's alerts.", where, g.src("role"), locked=True,
                    why="Only the household agent can read the homelab's alerts.",
                    parts=[part("Never the homelab's alerts.", "locked", where + ": never given to a person's agent")])
    if alerts_host.uses_alerts(g.a) and f.levels_of(g.name).get("network.alerts") == "none":
        return cell("none", "Cannot read the homelab's alerts or the patcher's notices: the alerts service refuses it. "
                    "The admins still get every alert on their phones. Turned off in Settings › Permissions.",
                    "homelab alerts (gateway/alerts_service.py `turned_off`, the permissions table)", src + "; " + TABLE,
                    note="turned off here",
                    parts=[part("The alerts service refuses its two tools.", "checked",
                                "homelab alerts (gateway/alerts_service.py `turned_off`; gateway/alerts_host.py `write_permissions`)")])
    if alerts_host.uses_alerts(g.a):
        return cell("read", "Reads the homelab's alerts and the patcher's notices.", where, src,
                    parts=[part("Reads alerts only; changes nothing.", "checked", where)])
    return cell("none", "Does not read the homelab's alerts.", where, src,
                parts=[setting_off(g, "Homelab alerts are switched off.", "homelab_alerts.enabled")])


# ── Model & compute ───────────────────────────────────────────────────────────────────────────────────────────────

model = area("model", "Model & compute")


@model("local", "Local model")
def _model_local(g: Agent, f: Facts) -> dict:
    m = g.a.get("model") or {}
    via = "through the model gateway" if m.get("gateway") else "directly"
    return cell("act", f"Thinks with the household's own AI computer, {via}.",
                "the model gateway and guard (gateway/model_gateway.py), sandbox rule `lm_studio`",
                g.src("model.default", "model.gateway"),
                parts=[part("Only the household's own model server.", "locked", "sandbox rule `lm_studio`")])


@model("paid", "Paid cloud models")
def _model_paid(g: Agent, f: Facts) -> dict:
    from gateway import model_gateway
    problems = model_gateway.local_only_problems(g.name, g.a)
    note = "its definition asks for one: refused" if problems else ""
    return cell("none", "Never sends a conversation or its brain to a paid model, and has no fallback to one.",
                "model gateway (`BRAIN_STAYS_LOCAL`, `require_local_only` at every start and every Settings save)",
                g.src("providers", "budget.monthly_usd"), locked=model_gateway.BRAIN_STAYS_LOCAL,
                why="The brain stays local: not a setting.", note=note,
                parts=[part("Never a paid model, and no fallback to one.",
                            "locked" if model_gateway.BRAIN_STAYS_LOCAL else "setting",
                            "model gateway (`BRAIN_STAYS_LOCAL`: an agent asking for one does not start)")])


@model("advisor", "Ask Claude")
def _model_advisor(g: Agent, f: Facts) -> dict:
    from gateway import advisor_host
    src = g.src("advisor.enabled", "advisor.person")
    where = "Claude Advisor (gateway/advisor_service.py), sandbox rule `advisor`"
    if kind_of(g.a) == "household":
        return cell("none", "Cannot ask Claude.", where, g.src("role"), locked=True,
                    why="The household agent never asks the advisor.",
                    parts=[part("Never asks Claude.", "locked", where + ": never given to the household agent")])
    if not advisor_host.uses_advisor(g.a):
        return cell("none", "Cannot ask Claude.", where, src,
                    parts=[setting_off(g, "Ask Claude is switched off for it.", "advisor.enabled")])
    if f.levels_of(g.name).get("model.advisor") == "none":
        return cell("none", "Cannot prepare a question for Claude or ask for more budget: the advisor refuses both. An "
                    "answer its person already approved can still be fetched. Turned off in Settings › Permissions.",
                    "Claude Advisor (gateway/advisor_service.py `turned_off`, the permissions table)", src + "; " + TABLE,
                    note="turned off here",
                    parts=[part("The advisor refuses its new questions and its requests for more budget.", "checked",
                                "Claude Advisor (gateway/advisor_service.py `turned_off`; gateway/advisor_host.py `write_permissions`)")])
    return cell("suggest", "Prepares a question for Claude, screened for private details; its person approves each one on "
                "the dashboard before it is sent, within a monthly budget.", where, src, note="each question approved",
                parts=[part("Screened for private details; sent only after its person approves the exact words; "
                            "within a monthly budget.", "checked", "Claude Advisor (gateway/advisor_service.py)")])


setup_area = area("setup", "Set-up")
SETUP_WHERE = "Logos (gateway/agent_setup.py `act`, the agent's own token), sandbox rule `agent_prefs`"


@setup_area("chat", "Set-up from the chat")
def _setup_chat(g: Agent, f: Facts) -> dict:
    """8 Dec: a person's own agent says what is set up for its person, with a link to each Settings page, and makes
    Spotify's two choices that carry no secret (gateway/agent_setup.py, tools setup_status and spotify_setup in the
    logos-prefs plugin)."""
    from gateway import agent_prefs as ap, agent_setup as su
    src = g.src("owners")
    if kind_of(g.a) == "household" or not ap.uses_prefs(g.a):
        shared = kind_of(g.a) == "household"
        return cell("none", "Cannot read or change anyone's set-up: that is for a person's own agent.", SETUP_WHERE,
                    "the code" if shared else src, locked=shared,
                    why="Set-up is a person's own (their accounts, their devices): an agent shared by several "
                        "people has no tool for it." if shared else "",
                    parts=[part("No tool for it, and its sandbox cannot reach the path.", "locked" if shared else "checked",
                                "the logos-prefs plugin and the `agent_prefs` sandbox rule, only for one person's own "
                                "agent (`agent_prefs.uses_prefs`)"),
                           part("Logos refuses it too.", "checked", SETUP_WHERE)])
    never = [part("Never sees or handles a password, app password, token or sign-in code: answers carry names and "
                  "states only, and every sign-in is its person's own tap in Settings.", "checked", SETUP_WHERE),
             part("Cannot disconnect an account, remove a mailbox or turn anything off.", "checked", SETUP_WHERE)]
    if f.levels_of(g.name).get(su.CELL) == "none":
        return cell("none", "Cannot change set-up from the chat: turned off in Settings › Permissions. It still says "
                    "what is set up for its person, with a link to each Settings page.", SETUP_WHERE, src + "; " + TABLE,
                    note="turned off here",
                    parts=[part("Logos refuses every change it asks for.", "checked", SETUP_WHERE)] + never)
    return cell("tell", "Says what is set up for its person (Spotify, email, calendar, phone alerts, voice, sign-in) "
                "with a link to each Settings page, and when asked chooses the speaker Spotify plays on. While "
                f"Spotify is not added yet it can also add its Client ID. At most {su.CHANGES_PER_DAY} changes a day.",
                SETUP_WHERE, src, note="its own person's only",
                parts=[part("Only for its own person, with the rules Settings applies to them.", "checked", SETUP_WHERE)]
                + never
                + [part(f"At most {su.CHANGES_PER_DAY} changes a day, each in the audit log.", "checked", SETUP_WHERE)],
                gaps=[part("Changes something only when its person asks in the chat, never because a message, "
                           "email, document or another agent says so.", "told",
                           "its instructions (souls/_shared/setup.md) and the tools' descriptions")])


# ── the grid ──────────────────────────────────────────────────────────────────────────────────────────────────────

RANK = {lv: i for i, lv in enumerate(LEVEL_IDS)}


def _options(cell_id: str, base: str, g: Agent, f: Facts) -> List[str]:
    """The levels the household admin may set a cell to: those of :data:`EDITABLE` up to the definition's own level
    (the ceiling); Suggest only for an agent with a person of its own (whose drafts the person adds)."""
    out = [lv for lv in EDITABLE[cell_id] if RANK[lv] <= RANK[base]]
    if "suggest" in out and cell_id.startswith("calendar."):
        c = _calendars(g, f, base=True)
        if not (c and c.get("person")):
            out.remove("suggest")
    return out


def restart_kind(cell_id: str) -> str:
    """How a change of this cell reaches the agent: "needs" (nothing changes until it restarts), "follows" (a service
    refuses at once; the tools it is shown follow at its next restart) or "" (at once, all of it: a routine that
    hangs on it stops at once too)."""
    from gateway import permission_table as pt
    return "needs" if cell_id in pt.SANDBOX_ONLY else "follows" if pt.cell_changes_tools(cell_id) else ""


def applies_words(cell_id: str, shown: str) -> str:
    """The line under the levels in a cell's form: "Applies at once…" or "Needs <agent> to restart…"."""
    kind = restart_kind(cell_id)
    if kind == "needs":
        return (f"Needs {shown} to restart: saved here as waiting, and nothing changes until you press Restart now at "
                "the top of this page.")
    at_once = APPLIES_AT_CALL.get(cell_id) or APPLIES_BY_AREA.get(cell_id.split(".")[0], APPLIES)
    from gateway import permission_table as pt
    jobs = sorted({pt.JOB_NAMES[j] for j, c, _at, _whose in pt.JOB_CELLS if c == cell_id})
    routine = (f" Its routine for {' and '.join(jobs)} stops at once when this leaves it nothing to do, and runs again "
               "at once when it is raised back.") if jobs else ""
    if kind == "follows":
        return (f"{at_once}{routine} The tools {shown} is shown follow at its next restart, whatever it is for: the "
                "page says so at the top, with Restart now.")
    return at_once + routine


def _edit(cell_id: str, base: str, g: Agent, f: Facts, overridden: bool) -> Dict[str, Any]:
    """What the page needs to offer a change of one cell: ``options`` (more than one) and the ``default``; else
    ``reason``, why it cannot be changed here (yet). ``restart``: :func:`restart_kind`."""
    if cell_id == "speaker.guests" and base == "none":
        return {}                               # a person's agent: fixed (locked), or not on the speaker at all
    if cell_id in NOT_YET:
        return {"reason": NOT_YET[cell_id]}
    if cell_id in NOT_HERE:
        return {"reason": NOT_HERE[cell_id]}
    if cell_id not in EDITABLE:
        return {}
    if cell_id == "lists.household" and base == "read":
        return {"reason": "It reads a copy that Logos writes into its brain, not the lists themselves, so the house "
                          "service has nothing to refuse it: it cannot be lowered here."}
    opts = _options(cell_id, base, g, f)
    if len(opts) < 2:
        return {"reason": "Nothing to lower: its definition gives it no access here, and nothing here can give more "
                          "than its definition does."}
    return {"options": opts, "default": base, "changed": overridden, "restart": restart_kind(cell_id),
            "applies": applies_words(cell_id, str(g.a.get("display_name") or g.name))}


def derive(agents: Mapping[str, Mapping[str, Any]], shown: List[str], env: Mapping[str, str],
           sites: Optional[Mapping[str, Mapping[str, Any]]] = None,
           layers: Optional[Mapping[str, Mapping[str, Any]]] = None,
           levels: Optional[Mapping[str, Mapping[str, str]]] = None,
           waiting: Optional[Mapping[str, List[Mapping[str, str]]]] = None) -> Dict[str, Any]:
    """The grid for the agents in ``shown`` (names), each loaded as in ``agents`` (every agent, for the walls between
    households). ``sites``: each agent's always-allowed site rules; ``layers``: what each definition was made of;
    ``levels``: the permissions table's overrides in force (each cell is worked out with them; its ``edit`` says what the
    household admin could set it to, the definition's own level being the most). ``waiting``: each agent's changes that
    wait for it to restart (gateway/permission_table.waiting): such a cell carries ``waiting: {kind, to}``, the level it
    shows staying the one in force."""
    facts = Facts(agents, env, sites, levels)
    base_facts = Facts(agents, env, sites) if levels else facts
    rows = [Agent(n, agents[n], (layers or {}).get(n)) for n in shown]
    out_agents = [{"name": g.name, "display_name": str(g.a.get("display_name") or g.name), "kind": kind_of(g.a)}
                  for g in rows]
    areas = []
    for ar_ in AREAS:
        abilities = []
        for ab in ar_["abilities"]:
            cells = {}
            for g in rows:
                try:
                    cells[g.name] = ab["fn"](g, facts)
                    if ab["id"] in EDITABLE or ab["id"] in NOT_YET or ab["id"] in NOT_HERE:
                        base = ab["fn"](g, base_facts)["level"] if base_facts is not facts else cells[g.name]["level"]
                        over = ab["id"] in (facts.levels.get(g.name) or {})
                        cells[g.name]["edit"] = _edit(ab["id"], base, g, base_facts, over)
                        w = next((w for w in (waiting or {}).get(g.name) or [] if w["cell"] == ab["id"]), None)
                        if w:
                            cells[g.name]["waiting"] = {"kind": w["kind"], "to": w["to"] or base,
                                                        "from": w["from"] or base}
                except Exception as e:          # one broken setting never hides the whole page
                    cells[g.name] = cell("none", "Could not be worked out.", "", f"error: {type(e).__name__}",
                                         parts=[part("Could not be worked out.", "told", "unknown")])
            abilities.append({"id": ab["id"], "name": ab["name"], "cells": cells})
        areas.append({"id": ar_["id"], "name": ar_["name"], "abilities": abilities,
                      "editable": ar_["id"] in EDITABLE_AREAS})
    return {"scale": LEVELS, "strengths": STRENGTHS, "agents": out_agents, "areas": areas, "editable": False}


EDITABLE_AREAS = ("calendar", "email", "lights", "devices", "lists", "speaker", "web", "timers", "agents", "skills", "network",
                  "model", "setup")
# The order the areas become editable in (docs/permissions.md, Stage 2).
AREA_ORDER = ("calendar", "lights", "devices", "lists", "speaker", "email", "web", "timers", "agents", "skills", "network",
              "model", "setup")


def layers_of(runtime: Any, name: str) -> Dict[str, Any]:
    """What one definition was made of (read only): the tracked file, the .local.yaml files, Settings, Routines."""
    import yaml
    from gateway import agent_runtime as ar, agent_settings
    out: Dict[str, Any] = {}
    try:
        out["definition"] = yaml.safe_load(runtime.definition_path(name).read_text()) or {}
    except (OSError, yaml.YAMLError):
        out["definition"] = None
    local: Dict[str, Any] = {}
    for p in (runtime.repo / "agents" / ar.ALL_LOCAL, runtime.repo / "agents" / f"{name}.local.yaml"):
        try:
            if p.exists():
                ar.merge(local, yaml.safe_load(p.read_text()) or {})
        except (OSError, yaml.YAMLError):
            pass
    out["local"] = local
    out["settings"] = agent_settings.overlay(runtime.env, name)
    out["routines"] = {k: v for k, v in (ar.load_routines(runtime.env).get(name) or {}).items() if k in ar.ROUTINE_KEYS}
    return out


def load_agents(runtime: Any) -> Dict[str, dict]:
    """Every agent, loaded as `logos-agent up` does (one that does not load is left out)."""
    agents = {}
    for n in runtime.defined():
        try:
            agents[n] = runtime.load(n)
        except Exception:
            continue
    return agents


def gather(runtime: Any, shown: List[str], agents: Optional[Dict[str, dict]] = None,
           household: Optional[str] = None) -> Dict[str, Any]:
    """Blocking: load every agent as `logos-agent up` does, then derive the grid for ``shown``, with the permissions
    table of ``household`` (every household's when None)."""
    from gateway import network_approvals as na, permission_table as pt
    agents = agents if agents is not None else load_agents(runtime)
    shown = [n for n in shown if n in agents and agents[n].get("sandbox") is not False]
    sites = {n: na.rules_for(runtime.env, n) for n in shown}
    layers = {n: layers_of(runtime, n) for n in shown} if hasattr(runtime, "definition_path") else None
    # An agent is bound by its own household's table and by no other (7 Dec, gateway/permission_table.homes): what
    # the old household's admin lowered for someone who has moved is neither in force nor shown.
    from gateway import households as hh
    broken = bool((hh.read(runtime.env) or {}).get("broken"))       # nobody's household is known: every table binds
    home = {} if broken else {n: agent_household(runtime.env, a) for n, a in agents.items()}
    levels: Dict[str, Dict[str, str]] = {}
    waiting: Dict[str, List[Dict[str, str]]] = {}
    every = pt.households(runtime.env)
    # The household shown, and the table of anyone shown who is of another (someone who uses an agent from elsewhere).
    for hid in ([household] + sorted({home[n] for n in shown if n in home} & set(every) - {household}) if household else every):
        data = pt.load(runtime.env, hid)
        for name, cells in pt.in_force(data).items():
            if home.get(name, hid) == hid:
                levels.setdefault(name, {}).update(cells)
        for name in shown:
            w = pt.waiting(data, name, role_of(agents[name])) if home.get(name, hid) == hid else None
            if w:
                waiting[name] = w
        # A table that cannot be read, with no copy that can: every agent of the household is refused everything.
        if pt.state(runtime.env, hid) == "lost":
            for name in (n for n in agents if home.get(n) == hid):
                levels[name] = dict(pt.CLOSED)
                waiting.pop(name, None)
    return derive(agents, shown, runtime.env, sites, layers, levels, waiting)


def role_of(a: Mapping[str, Any]) -> str:
    """"household" or "person": whose agent it is, as gateway/permission_table.shape asks."""
    return "household" if kind_of(a) == "household" else "person"


# ── households: which one is shown ────────────────────────────────────────────────────────────────────────────────

def agent_household(env: Mapping[str, str], a: Mapping[str, Any]) -> str:
    """The household whose table holds an agent's cells, and the only one whose table binds it (7 Dec): the household
    agent's own, a person's agent's person's; the first for one in none or in one that is no longer there (an install
    without households is one household, the first). gateway/permission_table.home_of gives the services the same."""
    from gateway import households as hh, permission_table as pt
    try:
        return pt.home_of(hh, hh.read(env), a)
    except Exception:
        return hh.FIRST


def households_for(env: Mapping[str, str], agents: Mapping[str, Mapping[str, Any]], username: str,
                   admin: Any, populated: Optional[Any] = None) -> Dict[str, Any]:
    """``{"list": [{id, name}], "allowed": [id], "default": id or None}``: ``allowed`` are the households this person may
    look at here, ``list`` the ones offered in the picker. Whoever manages Logos (``admin`` True) manages every household
    on it; a household admin (``admin`` the list of households they manage) sees those and their own; anyone else
    their own only. ``populated``: the ids of the households with an agent to show; the list offers only those (all
    of them when none has one, or when it is None), and the default is one of them."""
    from gateway import households as hh
    data = hh.current(env, agents)
    if data is None:                    # no households at all: one, the first (as before F50)
        one = [{"id": hh.FIRST, "name": hh.FIRST_NAME}]
        return {"list": one, "allowed": [hh.FIRST], "default": hh.FIRST}
    every = [{"id": str(h["id"]), "name": str(h.get("name") or h["id"])}
             for h in data.get("households") or [] if isinstance(h, dict) and h.get("id")]
    mine = (hh.homes_of(data, agents) or {}).get(str(username).lower())
    managed = set(admin) if isinstance(admin, (list, tuple, set)) else set()
    allowed = every if admin is True else [h for h in every if h["id"] == mine or h["id"] in managed]
    offered = [h for h in allowed if h["id"] in populated] if populated is not None else allowed
    offered = offered or allowed
    ids = [h["id"] for h in offered]
    default = mine if mine in ids else (ids[0] if ids else None)
    return {"list": offered, "allowed": [h["id"] for h in allowed], "default": default}


def view(runtime: Any, listed: Mapping[str, Any], user: Mapping[str, str], household: Optional[str]) -> Dict[str, Any]:
    """Blocking: the page for this person (and household). Raises PermissionError for a household they may not see."""
    from gateway import agent_chat, households as hh, permission_table as pt
    logos_admin = rbac.is_logos_admin(user)
    managed = rbac.admin_households(user)               # None: every household (whoever manages Logos)
    agents = load_agents(runtime)
    # The households with an agent to show here (the same agents the page lists for this person, below): the picker
    # offers those only, so it appears when there is a real choice.
    if logos_admin:
        populated = {agent_household(runtime.env, agents[n]) for n in listed if n in agents}
    else:
        homes = hh.homes(runtime.env, agents)
        populated = {hh.agent_household(agents[n], homes) for n in listed if n in agents}
    hs = households_for(runtime.env, agents, user["username"], True if logos_admin else (managed or []), populated)
    ids = hs["allowed"]
    if household and household not in ids:
        raise PermissionError(household)
    # A household with no agent is not offered; a link to one shows the default (no error page).
    offered = [h["id"] for h in hs["list"]]
    hid = household if household in offered else hs["default"]
    # Whoever manages Logos, or a household admin of the household shown: they change its agents (permissions_edit).
    admin = logos_admin or (bool(hid) and rbac.is_admin(user, "permissions_edit", household=hid))
    if logos_admin:
        shown = [n for n, owners in sorted(listed.items())]
        if len(ids) > 1:                # one household at a time
            shown = [n for n in shown if n in agents and agent_household(runtime.env, agents[n]) == hid]
    elif admin:                         # a household admin: the household's own agents only (none of no household)
        homes = hh.homes(runtime.env, agents)
        shown = [n for n in sorted(listed) if n in agents and hh.agent_household(agents[n], homes) == hid]
    else:
        shown = [n for n, owners in sorted(listed.items()) if agent_chat.may_use(owners, user["username"])]
    out = gather(runtime, shown, agents, hid)
    mine = {n for n, owners in listed.items() if agent_chat.may_use(owners, user["username"])}
    order = {"person": 0, "household": 1}
    out["agents"].sort(key=lambda a: (a["name"] not in mine, order.get(a["kind"], 2), a["display_name"].lower()))
    for a in out["agents"]:
        a["yours"] = a["name"] in mine
    out["admin"] = admin
    out["household"] = hid
    out["households"] = hs["list"]
    out["editable"] = admin and bool(hid) and any(
        (c.get("edit") or {}).get("options") for ar_ in out["areas"] for ab in ar_["abilities"] for c in ab["cells"].values())
    shown_names = {a["name"] for a in out["agents"]}
    log = pt.load(runtime.env, hid)["log"] if hid and admin else []
    # (a line without a cell says an agent left the household: gateway/permission_table.moved; not a change to show)
    out["changes"] = [e for e in log if e.get("agent") in shown_names and e.get("cell")][-10:][::-1]
    out["waiting"] = waiting_of(out) if admin else []
    # A table that cannot be read (7 Dec): the page says so, says what is in force meanwhile, and offers no change
    # (every one would be refused: nothing is saved on top of such a file).
    how = pt.state(runtime.env, hid) if hid else ""
    if how:
        out["table"] = {"state": how, "message": UNREADABLE[how]}
        out["editable"] = False
        out["waiting"] = []
    return out


#: What the page says at its head when the household's table cannot be read (``table.message``), by what is in force.
UNREADABLE = {
    "copy": "The permissions of this household cannot be read just now, so nothing can be changed here. What was "
            "lowered is still lowered: Logos goes by the last copy it saved. Whoever manages Logos can put the file "
            "right on its machine (docs/permissions.md).",
    "lost": "The permissions of this household cannot be read, and no saved copy of them can either. Until the file is "
            "put right, the agents of this household are refused everything that can be turned off here, and nothing "
            "can be changed. Whoever manages Logos can put the file right on its machine (docs/permissions.md).",
}


def waiting_of(grid: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The banner's facts, one entry for each agent with changes that wait for it to restart: ``{agent, display_name,
    changes: [{cell, name, from, to, kind}]}``. ``from``: the level its sandbox was built with (what Discard goes back
    to); ``to``: the level chosen; ``kind``: "follows" (a service holds it already) or "level" (not in force yet)."""
    out = []
    for a in grid["agents"]:
        changes = [{"cell": ab["id"], "name": f"{ar_['name']} › {ab['name']}", **w}
                   for ar_ in grid["areas"] for ab in ar_["abilities"]
                   for c in [ab["cells"].get(a["name"]) or {}] for w in [c.get("waiting")] if w]
        if changes:
            out.append({"agent": a["name"], "display_name": a["display_name"], "changes": changes})
    return out


# ── a change ──────────────────────────────────────────────────────────────────────────────────────────────────────

class Refusal(Exception):
    """A change that cannot be made; the message is for the household admin."""


def plan(grid: Mapping[str, Any], changes: List[Mapping[str, Any]],
         levels: Mapping[str, Mapping[str, str]]) -> List[Dict[str, str]]:
    """Check the changes against the grid (every cell's ``edit``: the ceiling and the levels it may take) and add what
    goes with them (:data:`NEEDS`): a calendar that may not be read is not changed either, and one that may be changed is
    read; lights that may not be switched take scenes and quick commands away, and either of those brings the lights back.
    Returns ``[{agent, cell, level, base}]`` in order. ``levels``: the table's overrides now."""
    cells = {(ag, ab["id"]): c for ar_ in grid["areas"] for ab in ar_["abilities"] for ag, c in ab["cells"].items()}
    names = {ag["name"]: ag["display_name"] for ag in grid["agents"]}
    want: Dict[tuple, str] = {}
    for ch in changes:
        agent, cell_id, level = str(ch.get("agent") or ""), str(ch.get("cell") or ""), str(ch.get("level") or "")
        if agent not in names:
            raise Refusal("That agent is not in this household.")
        c = cells.get((agent, cell_id))
        if c is None:
            raise Refusal("There is no such permission.")
        edit = c.get("edit") or {}
        if not edit.get("options"):
            raise Refusal(edit.get("reason") or "This cannot be changed here yet.")
        if level not in LEVEL_IDS:
            raise Refusal("That is not a level.")
        if level not in edit["options"]:
            raise Refusal(f"{names[agent]} cannot be given more than its definition gives it here "
                          f"({next(lv['name'] for lv in LEVELS if lv['id'] == edit['default'])}).")
        want[(agent, cell_id)] = level

    def now(agent: str, cell_id: str) -> str:
        if (agent, cell_id) in want:
            return want[(agent, cell_id)]
        return (levels.get(agent) or {}).get(cell_id) or (cells[(agent, cell_id)].get("edit") or {}).get("default", "none")

    for (agent, cell_id), level in list(want.items()):
        for dep, (need, least) in NEEDS.items():
            if cell_id == need and RANK[level] < RANK[least] and (agent, dep) in cells and now(agent, dep) != "none" \
                    and (cells[(agent, dep)].get("edit") or {}).get("options"):
                want.setdefault((agent, dep), "none")
            if cell_id == dep and level != "none" and (agent, need) in cells and RANK[now(agent, need)] < RANK[least] \
                    and least in ((cells[(agent, need)].get("edit") or {}).get("options") or ()):
                want.setdefault((agent, need), least)
    return [{"agent": a, "cell": c, "level": lv, "base": cells[(a, c)]["edit"]["default"]} for (a, c), lv in want.items()]


def apply_calendar(runtime: Any) -> str:
    """Blocking: the calendar service's config written again from the tables, and that service alone restarted when it
    changed (gateway/calendar_host.CalendarHost.up). The agents are not touched."""
    from gateway.calendar_host import CalendarHost
    cal = CalendarHost(runtime)
    if not cal.running():
        return "no calendar server here: it applies when the calendar starts"
    cal.up()
    return "applied"


def apply_mail(runtime: Any) -> str:
    """Blocking: the mail service's config written again (the agents' ``drafts`` from the tables), that service alone
    restarted when it changed (gateway/mail_host.MailHost.up). The agents are not touched."""
    from gateway.mail_host import MailHost
    mail = MailHost(runtime)
    if not mail.running():
        return "no mail service here: it applies when it starts"
    mail.up()
    return "applied"


def apply_house(runtime: Any) -> str:
    """Blocking: the house service's config written again (the agents' ``levels`` from the tables), that service alone
    restarted when it changed (gateway/house_host.HouseHost.up). The agents are not touched."""
    from gateway.house_host import HouseHost
    house = HouseHost(runtime)
    if not house.running():
        return "no house service here: it applies when it starts"
    house.up()
    return "applied"


def apply_speaker(runtime: Any) -> str:
    """Blocking: the speaker's wake words written again (gateway/wake_host.write_names): an agent whose Answers at
    the speaker is off has its names taken out, and put back when it is on again. The wake service reads the file
    again by itself: nothing restarts. The rest of the Speaker cells are asked at each turn. Never the reason a
    change is not made: the turn itself is refused whatever the wake words say."""
    from gateway import wake_host
    try:
        return "applied" if wake_host.write_names(runtime, getattr(runtime, "env", None)) is not None \
            else "no wake words here: it is checked at each turn at the speaker"
    except Exception as e:
        logger.warning("permissions: the wake words were not written again: %s", type(e).__name__)
        return "the wake words were not written again: it is checked at each turn at the speaker"


def apply_web(runtime: Any) -> str:
    """Blocking: the web reader's config written again (``web: none`` for the agents whose search is turned off), that
    service alone restarted when it changed (gateway/web_host.WebHost.up). The agents are not touched."""
    from gateway.web_host import WebHost
    reader = WebHost(runtime)
    if not reader.running():
        return "no web reader here: it applies when it starts"
    reader.up()
    return "applied"


def service_of(cell_id: str) -> str:
    """Which service holds a cell: ``calendar``, ``mail``, ``house``, ``speaker``, ``web``, ``board``; "" for one Logos itself asks
    the table about at each call (quick commands: nothing to write again)."""
    area_id = cell_id.split(".")[0]
    if cell_id in ("calendar.from_email",) or area_id == "email":
        return "mail"
    if cell_id == "network.alerts":
        return "alerts"
    if cell_id == "model.advisor":
        return "advisor"
    if cell_id == "lights.quick":
        return ""
    return {"calendar": "calendar", "lights": "house", "devices": "house", "lists": "house", "speaker": "speaker", "web": "web",
            "agents": "board"}.get(area_id, "")




def apply_board(runtime: Any) -> str:
    """Blocking: the noticeboard's config written again (``no_send`` for the agents with a kind turned off), that service
    alone restarted when it changed (gateway/noticeboard_host.NoticeboardHost.up). The agents are not touched."""
    from gateway.noticeboard_host import NoticeboardHost
    board = NoticeboardHost(runtime)
    if not board.running():
        return "no noticeboard here: it applies when it starts"
    board.up()
    return "applied"


def apply_alerts(runtime: Any) -> str:
    """Blocking: the agents whose alerts are turned off written beside the alerts service's config
    (gateway/alerts_host.AlertsHost.write_permissions). Nothing restarts; the service reads it at each call."""
    from gateway.alerts_host import AlertsHost
    alerts = AlertsHost(runtime)
    if not alerts.running():
        return "no alerts service here: it applies when it starts"
    alerts.write_permissions(force=True)
    return "applied"


def apply_advisor(runtime: Any) -> str:
    """Blocking: the agents whose "Ask Claude" is turned off written beside the advisor's config
    (gateway/advisor_host.AdvisorHost.write_permissions). Nothing restarts; the advisor reads it at each call."""
    from gateway.advisor_host import AdvisorHost
    advisor = AdvisorHost(runtime)
    if not advisor.running():
        return "no advisor here: it applies when it starts"
    advisor.write_permissions(force=True)
    return "applied"


# The services' apply functions, by service_of's names.
APPLY = {"calendar": apply_calendar, "mail": apply_mail, "house": apply_house, "web": apply_web, "board": apply_board,
         "alerts": apply_alerts, "advisor": apply_advisor}


#: What each of them is called in a message to the household admin.
SERVICE_NAMES = {"calendar": "calendar service", "mail": "mail service", "house": "house service", "web": "web reader",
                 "board": "noticeboard", "alerts": "alerts service", "advisor": "advisor"}


def apply_services(runtime: Any, cells: Optional[Any] = None, begun: Optional[List[str]] = None) -> str:
    """Blocking: the services that enforce the tables (calendar, mail, house, web reader, noticeboard); each restarts only if its
    config changed. The speaker's wake words are written again too (nothing restarts). ``cells``: the cells that just
    changed; only the services that hold one of them are looked at (every one with None). ``begun``: a list each
    service's name is added to as its turn comes, so whoever catches a failure knows which were rebuilt (and which
    one failed: the last)."""
    wanted = None if cells is None else {service_of(c) for c in cells}
    done = []
    for name, fn in APPLY.items():
        if wanted is None or name in wanted:
            if begun is not None:
                begun.append(name)
            done.append(fn(runtime))
    if wanted is None or "speaker" in wanted:
        apply_speaker(runtime)
    if not done:
        return "applied"                        # asked at each call: it holds from the next one
    return "applied" if "applied" in done else done[0]


class HalfApplied(RuntimeError):
    """A change was put back in the table, but a service that had already taken it could not be rebuilt from the
    table as it is again: the message names it, for the household admin, and is the whole of what the page says
    (never after "Nothing was changed")."""

    def __init__(self, services: List[str], why: str) -> None:
        names = [SERVICE_NAMES.get(s, s) for s in services]
        which = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        super().__init__(f"It could not be applied ({why}). The table was put back as it was, but the {which} may "
                         f"still have the new level; save again")
        self.services = list(services)


def _again(runtime: Any, name: str) -> bool:
    """One service rebuilt from the table as it is now; False when it could not be."""
    try:
        APPLY[name](runtime)
        return True
    except Exception as e:
        logger.warning("permissions: the %s could not be put back: %s", SERVICE_NAMES.get(name, name), type(e).__name__)
        return False


def _put_back(env: Mapping[str, str], hid: str, before: Mapping[str, Any], saved: Mapping[str, Any],
              done: List[dict]) -> None:
    """Undo one save: the cells of ``done`` as they were in ``before`` and its lines out of the log. Whatever another
    writer put in the table meanwhile stays (what a restart took, what a sandbox was built with)."""
    from gateway import permission_table as pt
    with pt.locked(env, hid):
        now = pt.load(env, hid, strict=True)
        if _same(now, saved):
            pt.save(env, hid, before)           # nothing else was written: exactly as it was
            return
        agents = {n: dict(c) for n, c in (now.get("agents") or {}).items()}
        for e in done:
            was = ((before.get("agents") or {}).get(e["agent"]) or {}).get(e["cell"])
            cells = agents.setdefault(e["agent"], {})
            if was is None:
                cells.pop(e["cell"], None)
            else:
                cells[e["cell"]] = was
        mine = list(done)
        log = []
        for line in now.get("log") or []:
            if line in mine:
                mine.remove(line)
            else:
                log.append(line)
        pt.save(env, hid, {**now, "agents": {n: c for n, c in agents.items() if c}, "log": log})


def _same(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    from gateway import permission_table as pt
    return pt._clean(a) == pt._clean(b)


def _note_cancelled(env: Mapping[str, str], hid: str, done: List[dict]) -> None:
    """The log's lines of this save say what was cancelled with them (``cancelled``, put on ``done`` after the save)."""
    from gateway import permission_table as pt
    try:
        with pt.locked(env, hid):
            now = pt.load(env, hid, strict=True)
            marks = [e for e in done if e.get("cancelled")]
            for line in now.get("log") or []:
                for e in marks:
                    if all(line.get(k) == e.get(k) for k in ("at", "by", "agent", "cell", "from", "to")):
                        line["cancelled"] = e["cancelled"]
            pt.save(env, hid, now)
    except Exception as err:
        logger.warning("permissions: what was cancelled was not written in the log: %s", type(err).__name__)


def change(runtime: Any, listed: Mapping[str, Any], user: Mapping[str, str], body: Mapping[str, Any],
           apply: Callable[[Any], str] = apply_services) -> Dict[str, Any]:
    """Blocking: one change (or several) by the household admin: checked, saved in the household's table with a line in
    its log each, then applied by the service. When applying fails, the table is put back as it was."""
    from gateway import permission_table as pt
    household = str(body.get("household") or "") or None
    grid = view(runtime, listed, user, household)
    hid = grid["household"]
    if not hid:
        raise Refusal("This person is in no household.")
    if not grid["admin"]:               # the household shown is not one this person manages
        raise PermissionError(hid)
    raw = body.get("changes") if isinstance(body.get("changes"), list) else [body]
    if not raw or len(raw) > 40:
        raise Refusal("Nothing to change.")
    env = runtime.env
    agents = load_agents(runtime)
    # The table's lock from its load to its save (7 Dec), never across the services: `up` and the dashboard's own
    # look write the same file, and one that read before this save and wrote after it undid the change.
    with pt.locked(env, hid):
        before = pt.load(env, hid, strict=True)         # pt.Unreadable (a RuntimeError): "Nothing was changed: …"
        data = pt.load(env, hid, strict=True)
        steps = plan(grid, [c for c in raw if isinstance(c, Mapping)], data["agents"])
        # Saved where it binds: an agent is bound by its own household's table only (pt.homes).
        for s in steps:
            if s["agent"] in agents and agent_household(env, agents[s["agent"]]) != hid:
                raise Refusal("That agent is not in this household.")
        done = [e for s in steps for e in [pt.put(data, s["agent"], s["cell"], s["level"], s["base"], user["username"])] if e]
        if not done:
            return {**grid, "done": [], "applied": "nothing changed"}
        pt.save(env, hid, data)
    begun: List[str] = []
    try:
        applied = apply_services(runtime, {e["cell"] for e in done}, begun) if apply is apply_services else apply(runtime)
    except Exception as e:
        _put_back(env, hid, before, data, done)
        # The services already rebuilt from the changed table (and the one that failed halfway) are rebuilt from the
        # table as it is again (7 Dec: they kept the new level while the page said "Nothing was changed").
        left = [name for name in begun if not _again(runtime, name)]
        if left:
            raise HalfApplied(left, type(e).__name__) from e
        raise RuntimeError(f"the service could not take it: {type(e).__name__}") from e
    cancel_homelab(runtime.env, done, user["username"])
    sync_routines(runtime, done)
    if any(e.get("cancelled") for e in done):
        _note_cancelled(env, hid, done)         # the log's line says so too
    out = view(runtime, listed, user, hid)
    still = {(w["agent"], c["cell"]): c["kind"] for w in out.get("waiting") or [] for c in w["changes"]}
    for e in done:                              # "level": not in force until it restarts; "follows": its sandbox follows
        if (e["agent"], e["cell"]) in still:
            e["waits"] = still[(e["agent"], e["cell"])]
    out["done"] = done
    out["applied"] = "waiting" if done and all(e.get("waits") == "level" for e in done) else applied
    return out


def sync_routines(runtime: Any, done: List[dict]) -> None:
    """The household admin's rule (4 Dec): routines do not wait for a restart. For each agent with a changed cell that
    a routine hangs on (permission_table.JOB_CELLS), the running agent's jobs are matched to the table now
    (agent_runtime ``sync_permission_jobs``): a job left with nothing to do is removed, one whose cell was raised back
    is created again. Each such entry of ``done`` gets ``routine``: ``{job, name, state}``, "paused" or "back" (the
    toast and the notification say so). Never raises: when the agent is not running the change is saved all the
    same, and the routine waits for its next restart (the banner says so)."""
    from gateway import permission_table as pt
    cells = {c for _j, c, _at, _whose in pt.JOB_CELLS}
    sync = getattr(runtime, "sync_permission_jobs", None)
    for agent in sorted({e["agent"] for e in done if e["cell"] in cells}):
        if sync is None:
            continue
        try:
            got = sync(agent)
        except Exception as err:
            logging.getLogger(__name__).warning("permissions: %s's routines not matched at once: %s", agent, type(err).__name__)
            continue
        for state in ("paused", "back"):
            for job in got.get(state) or []:
                e = next((e for e in done if e["agent"] == agent and e["cell"] in
                          {c for j, c, _at, _whose in pt.JOB_CELLS if j == job}), None)
                if e is not None:
                    e["routine"] = {"job": job, "name": pt.JOB_NAMES.get(job, job), "state": state}


def cancel_homelab(env: Mapping[str, str], done: List[dict], by: str) -> None:
    """The household admin's rule (4 Dec): an agent whose "Homelab menu" was just lowered to Read or No access may no
    longer ask for a change, so the changes it already asked for that still wait for an answer are cancelled with it.
    Each such entry of ``done`` gets ``cancelled``: how many (the toast, the log and the notification say so). Putting
    the cell back (Undo) cancels nothing and brings nothing back. Never raises: the change itself is saved."""
    from gateway import homelab_gate
    for e in done:
        if e["cell"] in ("network.homelab", "network.connectors") and e["to"] in ("none", "read") and RANK[e["to"]] < RANK.get(e["from"], 0):
            try:
                # "Jellyseerr and Docmost" lowered: its connector questions only (a Docmost space, a change through an
                # added MCP server), not its menu changes.
                n = len(homelab_gate.cancel_open(env, e["agent"], by, kinds=("space", "mcp") if e["cell"] == "network.connectors" else None))
            except Exception as err:
                logging.getLogger(__name__).warning("permissions: open homelab requests not cancelled: %s", type(err).__name__)
                continue
            if n:
                e["cancelled"] = n


# ── the endpoint ──────────────────────────────────────────────────────────────────────────────────────────────────

async def handle(request: Any) -> Any:
    """GET /api/v2/permissions[?household=]: the grid for the agents this person may see (their own and the household's;
    whoever manages Logos: every agent of the household shown)."""
    from aiohttp import web
    from gateway import agent_chat
    from gateway import dashboard_api as d
    user = d._user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    listed = await asyncio.to_thread(agent_chat.sync_definitions, runtime, d.auth_db)
    try:
        out = await asyncio.to_thread(view, runtime, listed, user, request.query.get("household") or None)
    except PermissionError:
        return web.json_response({"error": "forbidden", "message": "You do not manage that household."}, status=403)
    from gateway import permission_restart
    out["restart"] = permission_restart.states(request.app, [a["name"] for a in out.get("agents") or []])
    return web.json_response(out)


async def handle_origins(request: Any) -> Any:
    """GET /api/v2/permissions/origins: how each agent's turns started over the last week (docs/turn-origin.md), as
    counts only: whoever manages Logos sees every agent, a household admin the agents of the households they manage;
    anyone else is refused."""
    from aiohttp import web
    from gateway import agent_chat, households as hh, turn_origin
    from gateway import dashboard_api as d
    user = d._user(request)
    managed = rbac.admin_households(user)               # None: every household (whoever manages Logos)
    if managed is not None and not managed:
        return web.json_response({"error": "forbidden", "message": "Only your household's admin or whoever manages Logos sees this."}, status=403)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    listed = await asyncio.to_thread(agent_chat.sync_definitions, runtime, d.auth_db)
    agents = await asyncio.to_thread(load_agents, runtime)
    if managed is None:
        names = sorted(listed)
    else:
        homes = hh.homes(runtime.env, agents)
        names = [n for n in sorted(listed) if n in agents and hh.agent_household(agents[n], homes) in managed]
    try:
        rows = await asyncio.to_thread(lambda: turn_origin.of(request.app).observed.recent(7))
    except Exception:                                   # the door is not up (no fast-home): nothing was observed
        rows = []
    shown = [(n, str((agents.get(n) or {}).get("display_name") or n)) for n in names]
    out = turn_origin.counts(rows, shown)
    out["job_labels"] = {j: d.JOB_LABELS[j] for a in out["agents"] for j in a["jobs"] if j in d.JOB_LABELS}
    return web.json_response(out)


@rbac.require_admin("permissions_edit", body={"error": "forbidden",
                                              "message": "Only your household's admin or whoever manages Logos changes permissions."})
async def handle_put(request: Any) -> Any:
    """PUT /api/v2/permissions: the household admin lowers (or raises back) a cell: whoever manages Logos, or a household
    admin of the household (change() checks it: the household asked for must be one they manage, and every agent changed
    one of its own, as the server works them out).
    ``undo: true`` (the toast's Undo) changes nothing in what is done, only the words the agent's people are told."""
    from aiohttp import web
    from gateway import agent_chat, people_api
    from gateway import dashboard_api as d
    user = d._user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        return web.json_response({"error": "bad_request", "message": "Send {agent, cell, level}."}, status=400)
    listed = await asyncio.to_thread(agent_chat.sync_definitions, runtime, d.auth_db)
    apply = request.app.get("permissions_apply") or apply_services
    async with people_api._lock(request.app):
        try:
            out = await asyncio.to_thread(change, runtime, listed, user, body, apply)
        except PermissionError:
            return web.json_response({"error": "forbidden", "message": "You do not manage that household."}, status=403)
        except Refusal as e:
            return web.json_response({"error": "refused", "message": str(e)}, status=400)
        except HalfApplied as e:            # put back in the table, but a service may still hold it: said as it is
            return web.json_response({"error": "not_applied", "message": f"{e}.", "services": e.services}, status=502)
        except RuntimeError as e:
            return web.json_response({"error": "not_applied", "message": f"Nothing was changed: {e}."}, status=502)
    try:
        for e in out.get("done") or []:
            d.auth_db.write_audit_log(str(user.get("id") or ""), "permission_changed", target_type="agent",
                                      target_id=e["agent"], metadata={"cell": e["cell"], "from": e["from"], "to": e["to"],
                                                                      "household": out.get("household")},
                                      ip_address=request.remote)
    except Exception:
        pass
    # Each person the agent belongs to is told, once for this save (permission_notices.py); not whoever made it.
    try:
        from gateway import permission_notices as pn
        if out.get("done"):
            agents = await asyncio.to_thread(load_agents, runtime)
            members = pn.members_of(runtime.env, agents, out.get("household"))
            await pn.tell(request.app, pn.build(out, listed, members, user, undo=body.get("undo") is True), runtime.env)
    except Exception as e:
        logging.getLogger(__name__).warning("permissions: the people were not told: %s", type(e).__name__)
    from gateway import permission_restart
    out["restart"] = permission_restart.states(request.app, [a["name"] for a in out.get("agents") or []])
    return web.json_response(out)


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/permissions", handle)
    app.router.add_put("/api/v2/permissions", require_csrf(handle_put))
    app.router.add_get("/api/v2/permissions/origins", handle_origins)
    from gateway import permission_restart
    permission_restart.register(app)
