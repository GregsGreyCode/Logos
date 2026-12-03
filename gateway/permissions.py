"""Settings › Permissions, stage 1 (3 Dec): what each agent may read and do, ability by ability, worked out from the
rules in force. Read only: nothing here changes a rule, and no service reads this; each service still checks its own.

The grid is computed from the same functions and settings the services use (``uses_mail``, ``calendars_for``,
``house_service`` domains, ``web_host``, ...), with each agent's definition loaded exactly as ``logos-agent up`` loads it
(:meth:`gateway.agent_runtime.AgentRuntime.load`: the definition, the dashboard's settings, the ``.local.yaml`` files and
the household's add-ons). Where a rule lives only inside a separate service, its config is read the same way that
service reads it, and a unit test pins the two together (tests/unit/test_permissions.py).

Each cell is one level of a fixed scale (``LEVELS``), with what it allows in one sentence, where it is enforced, where its
value comes from, and, for a rule that can never be raised, the reason; and how strongly it holds (``STRENGTHS``: Locked,
Checked, Setting, Told; the weakest of its parts). docs/permissions.md has the scale,
the areas and the plan for stages 2 and 3.

    GET /api/v2/permissions      {scale, agents, areas, admin, editable: false}

Who sees what: a person sees the agents they may use (their own and the household's); whoever manages Logos sees all.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Dict, List, Mapping, Optional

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
    {"id": "locked", "name": "Locked", "short": "Impossible: the sandbox's network rule or the code leaves no way to do "
                                                "anything else."},
    {"id": "checked", "name": "Checked", "short": "A Logos service checks the agent's own token and refuses anything else."},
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
         why: str = "", note: str = "", gaps: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """``parts``: what the cell promises, each with its strength; the cell's ``strength`` is the weakest. ``gaps``: what
    the cell's check does not catch, each with what it rests on instead (shown in the details, not counted)."""
    assert level in LEVEL_IDS, level
    assert parts, "every cell says how strongly it holds"
    return {"level": level, "allows": allows, "enforced": enforced, "source": source,
            "locked": locked, "lock_reason": why if locked else "", "note": note,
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
                 sites: Optional[Mapping[str, Mapping[str, Any]]] = None):
        self.agents = agents
        self.env = env
        self.sites = sites or {}
        from gateway import households
        try:
            self.homes = households.homes(env, agents)
        except Exception:                       # a broken households file: the services refuse too; say none
            self.homes = {}
        self._mail: Dict[str, List[dict]] = {}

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
                where = "the household's add-ons (Settings › Households)"
            out.append(f"`{p}: {_show(v)}` in {where}")
        return "; ".join(out)


def _owners(a: Mapping[str, Any]) -> List[str]:
    owners = a.get("owners")
    if isinstance(owners, str):
        owners = [owners]
    return [str(o).strip().lower() for o in owners or [] if str(o).strip()]


# ── Email ─────────────────────────────────────────────────────────────────────────────────────────────────────────

MAIL_SERVICE = "mail service (gateway/mail_service.py), sandbox rule `mail`"
NO_SEND = ("Logos holds only read-only logins to the mailboxes (Outlook: Mail.Read; Gmail: read without marking). "
           "Nothing in Logos can send, delete or move email.")
email = area("email", "Email")


NO_HOUSEHOLD_MAIL = "It is shared by everyone in the household, so it never reads anyone's email."
HOUSEHOLD_MAIL_WHERE = ("no mail token and no `mail` sandbox rule for it (`mail_host.uses_mail`); the mail service refuses "
                        "one marked household; `logos-agent up` stops if a `mail:` is added to it")
READ_ONLY_LOGINS = part("Only reads: it can never send, delete, move or mark email.", "locked",
                        "read-only mailbox logins (Outlook Mail.Read; Gmail read without marking)")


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
    n = len(f.mailboxes(mail_host.person_of(g.a)))
    note = f"{n} mailboxes" if n > 1 else "" if n else "no mailbox connected yet"
    return cell("read", "Reads its person's own mailboxes: new mail, threads, search. Never anyone else's.",
                MAIL_SERVICE + " (its own token; its person's mailboxes only)",
                src + "; the mailboxes connected in Settings › Email", note=note,
                parts=[part("Only its person's own mailboxes, never anyone else's.", "checked",
                            MAIL_SERVICE + " (its own token)"), READ_ONLY_LOGINS])


@email("draft", "Draft replies")
def _email_draft(g: Agent, f: Facts) -> dict:
    from gateway import mail_host
    if kind_of(g.a) == "household":
        return cell("none", "Cannot draft replies: it reads no email.", MAIL_SERVICE + " (never the household agent)",
                    "the code", locked=True, why=NO_HOUSEHOLD_MAIL,
                    parts=[part("Never reads anyone's email.", "locked", HOUSEHOLD_MAIL_WHERE)])
    if not mail_host.uses_mail(g.a):
        return cell("none", "Cannot draft replies: it reads no email.", MAIL_SERVICE, g.src("mail.enabled"),
                    parts=[setting_off(g, "No email: its definition does not switch mail on.", "mail.enabled")])
    return cell("suggest", "Writes a reply in the chat for its person to copy into their own mail app; Logos keeps "
                "and sends nothing.", MAIL_SERVICE + " (the reply's facts) and the mail rules (souls/_shared/mail.md)",
                g.src("mail.enabled"), note="in chat only",
                parts=[part("The reply stays in the chat: Logos keeps and sends nothing.", "locked",
                            "read-only mailbox logins: there is no tool to save or send a draft")])


@email("send", "Send")
def _email_send(g: Agent, f: Facts) -> dict:
    return cell("none", "Cannot send email.", MAIL_SERVICE + ": read-only logins", "not built yet (story E3)",
                locked=True, why=NO_SEND, parts=[READ_ONLY_LOGINS])


@email("delete", "Delete or move")
def _email_delete(g: Agent, f: Facts) -> dict:
    return cell("none", "Cannot delete, move or mark email.", MAIL_SERVICE + ": read-only logins", "not built",
                locked=True, why=NO_SEND, parts=[READ_ONLY_LOGINS])


# ── Calendar ──────────────────────────────────────────────────────────────────────────────────────────────────────

CAL_SERVICE = "calendar service (gateway/calendar_service.py), sandbox rule `calendar`"
CAL_RULES = "souls/_shared/calendar.md"


def _calendars(g: Agent, f: Facts) -> Optional[dict]:
    """What the calendar service is given for this agent (gateway/calendar_host.calendars_for, the function the host
    writes the service's config with); None without the calendar; with "error" when the host would refuse it."""
    from gateway import calendar_host as ch
    if not ch.uses_calendar(g.a):
        return None
    try:
        return ch.calendars_for(g.a, f.people(), f.agents, f.homes, None)
    except ch.CalendarError as e:
        return {"error": str(e), "full": {}, "read": {}, "busy": {}}


def _cal_none(g: Agent, what: str, why: str = "") -> dict:
    return cell("none", f"Cannot see or change {what}.{(' ' + why) if why else ''}", CAL_SERVICE,
                g.src("calendar.enabled", "calendar.person"),
                parts=[setting_off(g, "No calendar of this kind is given to it: its definition (and the household it "
                                      "is in) decide that.", "calendar.enabled", "calendar.person")])


calendar = area("calendar", "Calendar")
CAL_CHECKED = CAL_SERVICE + " (its own token)"


@calendar("own_read", "Own calendar: read")
def _cal_own_read(g: Agent, f: Facts) -> dict:
    c = _calendars(g, f)
    if not c or "personal" not in c["full"]:
        return _cal_none(g, "a person's own calendar", "It has no person of its own." if c is not None else "")
    return cell("read", "Sees everything in its person's own calendar.", CAL_SERVICE,
                g.src("calendar.enabled", "calendar.person"),
                parts=[part("Only its person's own calendar (and those they share with it).", "checked", CAL_CHECKED)])


@calendar("own_write", "Own calendar: change")
def _cal_own_write(g: Agent, f: Facts) -> dict:
    c = _calendars(g, f)
    if not c or "personal" not in c["full"]:
        return _cal_none(g, "a person's own calendar")
    return cell("tell", "Adds, moves and cancels events in its person's own calendar when they ask, then says in one line "
                "what is there now. A change someone else proposes waits for its person's yes. It may make a repeating "
                "event, but never change or cancel a series (that is done on the phone).",
                f"{CAL_SERVICE} (`_full`); the calendar rules ({CAL_RULES})", g.src("calendar.enabled", "calendar.person"),
                parts=[part("Changes only its person's own calendar.", "checked", CAL_CHECKED + ", `_full`"),
                       part("Never changes or cancels a repeating series.", "checked", CAL_SERVICE),
                       part("Changes things only when its person asks; a change someone else proposes waits for its "
                            "person's yes.", "told", f"the calendar rules ({CAL_RULES})"),
                       told_tell(f"the calendar rules ({CAL_RULES})")])


def _shared(key: str, label: str, write: bool):
    def fn(g: Agent, f: Facts) -> dict:
        c = _calendars(g, f)
        if not c or key not in c["full"]:
            why = "" if c is None else (c.get("error") or "It is in no household.")
            return _cal_none(g, f"the {label} calendar", why)
        src = g.src("calendar.enabled") + "; the household it is in (Settings › Households)"
        walls = part(f"Only its own household's {label} calendar.", "checked", CAL_CHECKED)
        if not write:
            return cell("read", f"Sees everything in the {label} calendar.", CAL_SERVICE, src, parts=[walls])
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
    if not c or not (c["read"] or c["busy"]):
        return _cal_none(g, "anyone else's own calendar")
    if c["read"]:
        n = len(c["read"])
        return cell("read", "Sees the own calendars of the other people in its household, to tell when they are free; "
                    "never anyone outside the household.", CAL_SERVICE + " (`may_see`: one household only)",
                    g.src("calendar.person") + "; the household's people", note=f"{n} {'person' if n == 1 else 'people'}",
                    parts=[part("Only the people in its own household, and never a change.", "checked",
                                CAL_SERVICE + " (`may_see`, `_full`)")])
    return cell("read", "Sees when the household's people are busy, never what they are doing.",
                CAL_SERVICE + " (busy times only)", g.src("calendar.free_busy"), note="busy times only",
                parts=[part("Busy times only: never what or where.", "checked", CAL_SERVICE + " (busy times only)")])


PEOPLE_WHY = ("The calendar service refuses any change an agent tries in someone else's own calendar. It may only send "
              "that person's agent a question through the noticeboard; their agent makes the change if they say yes.")


@calendar("people_write", "Change people's calendars")
def _cal_people_write(g: Agent, f: Facts) -> dict:
    c = _calendars(g, f)
    src = g.src("calendar.person", "noticeboard")
    refused = part("It can never make the change itself.", "checked", CAL_SERVICE + " (`_full` refuses it)")
    if not c or not c["read"] or not g.a.get("noticeboard"):
        return cell("none", "Cannot change anyone else's own calendar.", CAL_SERVICE + " (`_full`)", src,
                    locked=True, why=PEOPLE_WHY, parts=[refused])
    return cell("suggest", "Asks the other person's agent through the noticeboard; that person says yes or no.",
                CAL_SERVICE + " (`_full` refuses the change itself); noticeboard", src,
                locked=True, why=PEOPLE_WHY, note="their OK first",
                parts=[refused,
                       part("The other agent asks its person and changes their calendar only on a yes.", "told",
                            "the noticeboard's instructions to the receiving agent (gateway/noticeboard.py `expects`)")])


@calendar("from_email", "Suggestions from email")
def _cal_from_email(g: Agent, f: Facts) -> dict:
    from gateway import agent_runtime as ar
    src = g.src("mail.calendar", "mail.enabled", "calendar.person")
    where = "the `mail-calendar` job (gateway/agent_runtime.py `mail_calendar`); calendar drafts (`propose_event`)"
    if not ar.mail_calendar(g.a):
        return cell("none", "Does not turn dates in email into calendar suggestions.", where, src,
                    parts=[setting_off(g, "The email-to-calendar job is switched off.", "mail.calendar")])
    return cell("suggest", "Turns dates in its person's new email into draft events that wait for Add or Discard on the "
                "Calendar. From a sender its person added three times, it adds them straight away, with Undo.",
                where, src + "; Settings › Email", note="trusted senders: added, with Undo",
                parts=[part("A draft waits for Add or Discard; a trusted sender's is added with Undo.", "checked",
                            CAL_SERVICE + " (`propose_event`, trusted senders)"),
                       part("Dates from email go in as drafts, not straight into the calendar. It could also add them "
                            "itself: it can change its person's calendar.", "told", "the job's instructions (infra/agent-jobs/mail_calendar.md)")])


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


def _house_domain(domain: str, allows: str, none: str):
    def fn(g: Agent, f: Facts) -> dict:
        d = _domains(g)
        src = g.src("house.enabled", "house.domains")
        if not d or domain not in d:
            return cell("none", none, HOUSE_SERVICE, src,
                        parts=[setting_off(g, f"`{domain}` is not among the house domains it is given.",
                                           "house.enabled", "house.domains")])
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
                                         "and says what it did.", "Cannot see or change the lights."))
lights("scenes", "Scenes")(_house_domain("scene", "Starts the home's scenes when asked, and says what it did.",
                                         "Cannot start scenes."))


@lights("quick", "Quick commands")
def _quick(g: Agent, f: Facts) -> dict:
    from gateway import fast_home_api
    src = g.src("house.enabled", "house.domains") + "; Settings › Quick commands"
    if not fast_home_api.uses_fast_home(g.a):
        return cell("none", "Has no quick commands.", "quick commands (gateway/fast_home_api.py), sandbox rule `fast_home`", src,
                    parts=[setting_off(g, "It is not given the lights, so it has no quick commands.",
                                       "house.enabled", "house.domains")])
    return cell("tell", "Short light commands (\"kitchen off\") done at once, without the model, with its own lights "
                "login; the person sees it happen and can Undo for two minutes.",
                "quick commands (gateway/fast_home_api.py, lights only), sandbox rule `fast_home`", src, note="with Undo",
                parts=[part("Lights only, done by Logos without the model, shown with Undo.", "checked",
                            "quick commands (gateway/fast_home_api.py)")])


# ── Switches & other devices ──────────────────────────────────────────────────────────────────────────────────────

devices = area("devices", "Switches & devices")


@devices("switches", "Switches and fans")
def _switches(g: Agent, f: Facts) -> dict:
    from gateway import house_service
    return cell("none", "Cannot see or switch switches, plugs or fans.", HOUSE_SERVICE + " (`SUPPORTED_DOMAINS`)",
                "the house service's code", locked=True,
                why="The house service offers only " + ", ".join(house_service.SUPPORTED_DOMAINS) +
                ": no setting adds another kind of device.",
                parts=[part("Never switches, plugs or fans.", "checked", HOUSE_SERVICE + " (`SUPPORTED_DOMAINS`)")])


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
    return hh.lists_mode(hh.addons_of(data, hid)) if hid else "off"


@lists("household", "Household lists")
def _lists_household(g: Agent, f: Facts) -> dict:
    from gateway import agent_runtime as ar
    src = g.src("house.enabled", "house.domains") + "; the household's add-ons"
    if ar.uses_lists(g.a):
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
    return cell("tell", "Sets, lists, pauses and cancels the household's timers and alarms when asked; they ring on the "
                "speaker and in Notifications.", "timers (gateway/timers_api.py), sandbox rule `fast_home`", src,
                parts=[part("Only timers and alarms; they always ring on the speaker and show in Notifications.",
                            "checked", "timers (gateway/timers_api.py)"),
                       part("Only when asked.", "told", "the agent's own instructions (its soul)"), told_tell()])


# ── Speaker ───────────────────────────────────────────────────────────────────────────────────────────────────────

speaker = area("speaker", "Speaker")
VOICE = "the speaker (gateway/voice_converse.py)"


@speaker("answers", "Answers at the speaker")
def _sp_answers(g: Agent, f: Facts) -> dict:
    from gateway import wake_host, voice_id
    src = g.src("speaker_name", "speaker_wake")
    if not wake_host.uses_wake(g.a):
        return cell("none", "Is not on the house speaker: no name wakes it.", VOICE + "; wake words (gateway/wake_host.py)", src,
                    parts=[setting_off(g, "No speaker name: nothing wakes it.", "speaker_name")])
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
    return cell("tell", "Says private things out loud only when the person is recognised by voice and their phone is at "
                "home; otherwise it says only that it is private, and the answer goes to the chat. In a conversation "
                "Logos holds back any answer that used a private tool (mail, its person's calendar, past chats, files, "
                "brain), whatever the model wrote; a private fact it knew without a tool rests on the model's "
                "instruction. Speaking up unasked, Logos refuses a message the agent marks private unless the "
                "person's phone is at home.",
                VOICE + " (presence.at_home + gateway/speaker_privacy.py: checked on the tools used); speaking up "
                "(gateway/speaker_say.py `decide`: checked)",
                g.src("speaker_name") + "; Settings › Your voice; the phone's presence",
                note="recognised and home only",
                parts=[part("An answer that used a private tool is held back unless the recognised person's phone is "
                            "home; it goes to the chat instead.", "checked",
                            "gateway/speaker_privacy.py, presence.at_home"),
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
    return cell("read", "Searches the web and reads pages through Logos's web reader; its words are screened for "
                "private details before they leave.", where, src,
                parts=[part("Only through Logos's web reader.", "locked", "sandbox rule `web`"),
                       part("What it searches for is screened for private details before it leaves.", "checked",
                            "web reader (gateway/web_service.py, privacy filter)")])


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
                            "skills library (gateway/skills_library.py: agents can only search and take)")])


@skills("library", "Take from the household's library")
def _skills_take(g: Agent, f: Facts) -> dict:
    from gateway import skills_library
    src = g.src("owners") + ("; " + g.src("skills_library") if "skills_library" in g.a else "")
    where = "skills library (gateway/skills_library.py), sandbox rule `skills_library`"
    if not skills_library.uses_library(g.a):
        return cell("none", "Cannot search or take the household's shared skills.", where, src,
                    parts=[setting_off(g, "The skills library is switched off for it.", "skills_library")])
    return cell("tell", "Searches the household's shared skills before writing its own, and takes a copy that is then its own.",
                where, src,
                parts=[part("Only searches and takes copies: it can never change or share the library.", "checked", where),
                       part("Looks in the library before writing its own skill.", "told",
                            "the plugin's instructions (infra/agent-plugins, `logos-skills-library`)")])


@skills("share", "Share a skill")
def _skills_share(g: Agent, f: Facts) -> dict:
    return cell("none", "Cannot share a skill; its person can, in Settings › Skills, after the privacy check.",
                "skills library (gateway/skills_library.py: sharing is a person's action)", "the skills library's code",
                locked=True, why="Only a person shares a skill, after a check for private details.",
                parts=[part("Never shares a skill.", "checked",
                            "skills library (gateway/skills_library.py: an agent's token can only search and take)")])


# ── Agent-to-agent ────────────────────────────────────────────────────────────────────────────────────────────────

agents_area = area("agents", "Agent-to-agent")
BOARD = "noticeboard (gateway/noticeboard.py), sandbox rule `noticeboard`"


@agents_area("messages", "Messages to other agents")
def _nb_messages(g: Agent, f: Facts) -> dict:
    from gateway import noticeboard
    src = g.src("noticeboard")
    if not g.a.get("noticeboard"):
        return cell("none", "Cannot send other agents anything.", BOARD, src,
                    parts=[setting_off(g, "The noticeboard is not switched on for it.", "noticeboard")])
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
    if homelab_gate.may_change(g.a):
        return cell("suggest", "Reads from a fixed menu the Household Admin wrote, and asks for changes from it; an admin "
                    "approves each one in Logos.", where, src, note="an admin approves",
                    parts=[menu, part("A change runs only after an admin presses Approve.", "checked", where)])
    if homelab_gate.uses_gate(g.a):
        return cell("read", "Reads from a fixed menu the Household Admin wrote on the machine.", where, src, parts=[menu])
    return cell("none", "The homelab gate is off.", where, src,
                parts=[setting_off(g, "The homelab gate is switched off.", "homelab.enabled")])


@network("alerts", "Homelab alerts")
def _alerts(g: Agent, f: Facts) -> dict:
    from gateway import alerts_host
    src = g.src("homelab_alerts.enabled")
    where = "homelab alerts (gateway/alerts_host.py), sandbox rule `homelab_alerts`"
    if kind_of(g.a) != "household":
        return cell("none", "Never reads the homelab's alerts.", where, g.src("role"), locked=True,
                    why="Only the household agent can read the homelab's alerts.",
                    parts=[part("Never the homelab's alerts.", "locked", where + ": never given to a person's agent")])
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
    return cell("suggest", "Prepares a question for Claude, screened for private details; its person approves each one on "
                "the dashboard before it is sent, within a monthly budget.", where, src, note="each question approved",
                parts=[part("Screened for private details; sent only after its person approves the exact words; "
                            "within a monthly budget.", "checked", "Claude Advisor (gateway/advisor_service.py)")])


# ── the grid ──────────────────────────────────────────────────────────────────────────────────────────────────────

def derive(agents: Mapping[str, Mapping[str, Any]], shown: List[str], env: Mapping[str, str],
           sites: Optional[Mapping[str, Mapping[str, Any]]] = None,
           layers: Optional[Mapping[str, Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """The grid for the agents in ``shown`` (names), each loaded as in ``agents`` (every agent, for the walls between
    households). ``sites``: each agent's always-allowed site rules; ``layers``: what each definition was made of."""
    facts = Facts(agents, env, sites)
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
                except Exception as e:          # one broken setting never hides the whole page
                    cells[g.name] = cell("none", "Could not be worked out.", "", f"error: {type(e).__name__}",
                                         parts=[part("Could not be worked out.", "told", "unknown")])
            abilities.append({"id": ab["id"], "name": ab["name"], "cells": cells})
        areas.append({"id": ar_["id"], "name": ar_["name"], "abilities": abilities})
    return {"scale": LEVELS, "strengths": STRENGTHS, "agents": out_agents, "areas": areas, "editable": False}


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


def gather(runtime: Any, shown: List[str]) -> Dict[str, Any]:
    """Blocking: load every agent as `logos-agent up` does, then derive the grid for ``shown``."""
    from gateway import network_approvals as na
    agents = {}
    for n in runtime.defined():
        try:
            agents[n] = runtime.load(n)
        except Exception:
            continue
    shown = [n for n in shown if n in agents and agents[n].get("sandbox") is not False]
    sites = {n: na.rules_for(runtime.env, n) for n in shown}
    layers = {n: layers_of(runtime, n) for n in shown} if hasattr(runtime, "definition_path") else None
    return derive(agents, shown, runtime.env, sites, layers)


# ── the endpoint ──────────────────────────────────────────────────────────────────────────────────────────────────

async def handle(request: Any) -> Any:
    """GET /api/v2/permissions: the grid for the agents this person may see (their own and the household's; whoever
    manages Logos: every agent shown on the dashboard)."""
    from aiohttp import web
    from gateway import agent_chat
    from gateway import dashboard_api as d
    user = d._user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    listed = await asyncio.to_thread(agent_chat.sync_definitions, runtime, d.auth_db)
    admin = user["role"] == "admin"
    shown = [n for n, owners in sorted(listed.items()) if admin or agent_chat.may_use(owners, user["username"])]
    out = await asyncio.to_thread(gather, runtime, shown)
    # Yours first, then the household's, then the rest (an admin's view).
    mine = {n for n, owners in listed.items() if agent_chat.may_use(owners, user["username"])}
    order = {"person": 0, "household": 1}
    out["agents"].sort(key=lambda a: (a["name"] not in mine, order.get(a["kind"], 2), a["display_name"].lower()))
    for a in out["agents"]:
        a["yours"] = a["name"] in mine
    out["admin"] = admin
    return web.json_response(out)


def register(app: Any) -> None:
    app.router.add_get("/api/v2/permissions", handle)
