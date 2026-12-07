"""Who can see what, from the configuration in force (4 Dec, later): the cells of the table
(gateway/visibility_facts.py) that a setting decides, worked out for one person by calling the same functions that
enforce them, so the page cannot drift from what Logos does:

* the calendars: ``calendar_host.calendars_for`` (what the calendar service gives each agent, with the household's
  permissions table laid over it by ``apply_levels``: ``calendar_host.table_levels``), ``calendar_host.editor_calendars``
  (what a person may see and change on the Calendar screen), the households (``households.homes``, ``admins_of``) and
  the calendars people add, with whom they are shared (``calendar_host.load_extras``: ``shared_with``, ``agents_too``);
* email: ``mail_host.service_config`` (which agent the mail service lets read whose mailboxes, with
  ``mail_host.draft_levels``);
* lists: ``house_host.list_owner`` (whose own lists an agent works on);
* who uses your agent (its chats' shared room, its notes, settings, permissions, sites, skills):
  ``agent_chat.may_use`` on the agent's owners, the rule every one of those routes applies;
* the speaker: who uses Home (``may_use`` on its owners: its chat is where what you ask it goes);
* Claude Advisor: ``advisor_host.uses_advisor`` / ``person_of`` and ``permission_table.advisor_off``;
* the energy budget: your own switch (the calendar service's ``energy_settings``, asked with your own key by
  gateway/visibility_api.py) and who sees your calendar (``calendars_for``: the service's ``_seen_people``).

Each cell carries ``source: "settings"`` and ``link`` (where the setting is changed); the page marks it "from your
current settings". ``code`` says what computed it, for whoever reads this file. Standard library only (the screen
checks' fake server calls :func:`live_cells` with made-up agents).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional

from gateway import advisor_host, calendar_host as ch, households as hh, house_host, mail_host
from gateway.visibility_facts import NO

logger = logging.getLogger(__name__)
Cell = Dict[str, str]


def _cell(short: str, full: str, link: str, code: str) -> Cell:
    return {"short": short, "full": full, "source": "settings", "link": link, "code": code}


def _names(items: List[str]) -> str:
    items = [i for i in items if i]
    if not items:
        return ""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _owners(owners: Any) -> Optional[List[str]]:
    if owners is None:
        return None
    if isinstance(owners, str):
        owners = [owners]
    return [str(o).strip().lower() for o in owners or [] if str(o).strip()]


def may_use(owners: Optional[List[str]], username: str) -> bool:
    """gateway/agent_chat.py may_use, the one rule for who uses an agent (repeated here only because that module needs
    aiohttp; tests/unit/test_visibility_api.py pins the two together)."""
    return owners is None or (username or "").strip().lower() in owners


PERM = "#/settings/permissions"


def _perm_link(agents: List[str], cell: str) -> str:
    return f"{PERM}?agent={agents[0]}&cell={cell}" if len(agents) == 1 else f"{PERM}?cell={cell}"


class Setup:
    """The configuration in force, for one person: every agent as loaded, who uses each, the households, the calendars
    people added, the permissions tables. ``energy_on``: your budget's switch (None: not known just now)."""

    def __init__(self, me: str, agents: Mapping[str, Mapping[str, Any]], owners: Mapping[str, Any],
                 env: Mapping[str, str], names: Mapping[str, str], logos_admins: List[str],
                 energy_on: Optional[bool] = None, speaker_private: Optional[bool] = None):
        self.me = me.lower()
        self.agents = {n: dict(a, name=a.get("name") or n) for n, a in agents.items()}
        self.owners = {n: _owners(owners.get(n, self.agents[n].get("owners"))) for n in self.agents}
        self.env, self.names, self.energy_on = env, dict(names), energy_on
        # Settings › Speaker › "Private requests go to my chat with Home" (speaker_private.wanted): None, not known
        self.speaker_private = speaker_private
        self.data = hh.current(env, self.agents)
        self.homes = hh.homes_of(self.data, self.agents)
        self.hid = None if self.homes is None else self.homes.get(self.me)
        accounts = set(self.names) | {self.me}
        if self.homes is None:
            self.others = sorted(p for p in accounts if p != self.me)
        else:
            self.others = sorted(p for p in hh.members(self.homes, self.hid) if p != self.me) if self.hid else []
        # Everyone who could have a calendar account (gateway/permissions.py Facts.people: the agents' people and the
        # household's members), so calendars_for never trips on a person it names.
        people = set(accounts) | set((self.homes or {}).keys())
        for a in self.agents.values():
            cal = a.get("calendar") or {}
            if cal.get("person"):
                people.add(str(cal["person"]))
            people.update(str(w) for w in (cal.get("free_busy") or {}))
        for o in self.owners.values():
            people.update(o or [])
        self.people = sorted(p for p in people if p)
        self.extras = ch.load_extras(env, self.people)
        self.cal_levels = ch.table_levels(env)
        self.mail_levels = mail_host.draft_levels(env)
        try:
            from gateway import permission_table as pt
            self.advisor_off = set(pt.advisor_off(env))
        except Exception:
            self.advisor_off = set()
        logos = [u.lower() for u in logos_admins if u.lower() != self.me]
        listed = [u for u in hh.admins_of(self.data, self.hid) if u != self.me] if self.hid else []
        self.logos_admins = logos
        # the household admin column: your household's listed admins; with none listed, whoever manages Logos is
        # (gateway/ui/who-sees-what.js columnNames says the same)
        self.hh_admins = listed if (listed or (self.hid and self.me in hh.admins_of(self.data, self.hid))) else logos

    # ── who is who ────────────────────────────────────────────────────────────────────────────────────────────────
    def who(self, u: str) -> str:
        return self.names.get(u, u)

    def label(self, n: str) -> str:
        return str(self.agents[n].get("display_name") or n)

    def is_mine(self, n: str) -> bool:
        a = self.agents[n]
        return a.get("role") not in ("household", "test") and self.owners[n] is not None and self.me in self.owners[n]

    def home(self) -> Optional[str]:
        """Home: your household's agent (any household agent when there are no households)."""
        for n, a in sorted(self.agents.items()):
            if a.get("role") == "household" and (self.homes is None or hh.agent_home(a) == self.hid
                                                  or (self.hid and ch.agent_home(a, self.homes) == self.hid)):
                return n
        return None

    def their_agents(self) -> List[str]:
        """The other people of your household's own agents (one person each, not Home, not one you use)."""
        out = []
        for n, a in sorted(self.agents.items()):
            if a.get("role") in ("household", "test") or self.is_mine(n) or a.get("dashboard") is False:
                continue
            person = (a.get("calendar") or {}).get("person") or (self.owners[n][0] if self.owners[n] and len(self.owners[n]) == 1 else "")
            if person in self.others:
                out.append(n)
        return out

    def my_agents(self) -> List[str]:
        return [n for n in sorted(self.agents) if self.is_mine(n)]

    # ── the calendars, as the calendar service and the Calendar screen get them ──────────────────────────────────────
    def agent_cals(self, n: str, lowered: bool = True) -> Dict[str, Any]:
        return ch.calendars_for(self.agents[n], self.people, self.agents, self.homes, self.extras,
                                self.cal_levels.get(n) if lowered else None)

    def person_cals(self, p: str) -> Dict[str, Any]:
        return ch.editor_calendars(p, self.people, self.agents, self.homes, self.extras)


def access(out: Mapping[str, Any], key: str) -> str:
    """full | suggest | read | busy | none: what a calendars_for / editor_calendars answer gives for one key."""
    if key in (out.get("full") or {}):
        return "suggest" if out["full"][key].get("suggest") else "full"
    if key in (out.get("read") or {}):
        return "read"
    if key in (out.get("busy") or {}):
        return "busy"
    return "none"


# ── one row's cells ──────────────────────────────────────────────────────────────────────────────────────────────
CAL_CODE = "calendar_host.calendars_for (apply_levels: the permissions table)"
ED_CODE = "calendar_host.editor_calendars (the households: households.homes)"


def _agents_summary(s: Setup, results: Dict[str, str], words: Mapping[str, str], sentences: Mapping[str, str],
                    lowered: Mapping[str, bool], cell_id: str, nobody: str, code: str) -> Cell:
    """The Agents column: one word when every agent of theirs gets the same, else each with its agent's name."""
    agents = list(results)
    if not agents:
        return _cell(NO, nobody, PERM, code)
    groups: Dict[str, List[str]] = {}
    for n in agents:
        groups.setdefault(results[n], []).append(n)
    if len(groups) == 1:
        lv = next(iter(groups))
        short = words[lv]  # one agent: the column header already names it; 2+ agents getting the same: one word
    else:
        short = " · ".join(f"{words[lv]} ({_names([s.label(n) for n in ns])})" for lv, ns in groups.items())
    full = " ".join(f"{s.label(n)}: {sentences[results[n]]}" + (" Lowered in Settings › Permissions." if lowered.get(n) else "")
                    for n in agents)
    return _cell(short, full, _perm_link(agents, cell_id), code)


def _people_summary(s: Setup, people: List[str], results: Dict[str, str], words: Mapping[str, str],
                    sentences: Mapping[str, str], link: str, code: str) -> Optional[Cell]:
    """A column of people (your household, its admin, whoever manages Logos): None with nobody in it but you."""
    if not people:
        return None
    groups: Dict[str, List[str]] = {}
    for p in people:
        groups.setdefault(results[p], []).append(p)
    if len(groups) == 1:
        lv = next(iter(groups))
        return _cell(words[lv], f"{_names([s.who(p) for p in people])}: {sentences[lv]}", link, code)
    short = " · ".join(f"{words[lv]} ({_names([s.who(p) for p in ps])})" for lv, ps in groups.items())
    full = " ".join(f"{_names([s.who(p) for p in ps])}: {sentences[lv]}" for lv, ps in groups.items())
    return _cell(short, full, link, code)


def own_calendar(s: Setup) -> Dict[str, Cell]:
    out: Dict[str, Cell] = {}
    pw = {"full": "see and change", "read": "see it", "suggest": "see and change", "busy": "busy times only", "none": NO}
    ps = {"full": "they see your own calendar in full and can change it, on the Calendar screen, on Home and on their "
                  "phones.",
          "read": "they see your own calendar, never change it.", "suggest": "they see your own calendar and can change it.",
          "busy": "they see only when you are busy.",
          "none": "they see nothing of your own calendar, not even busy times: they are not in your household."}
    link = "#/settings/households"
    for col, people in (("household", s.others), ("hh_admin", s.hh_admins), ("logos", s.logos_admins)):
        c = _people_summary(s, people, {p: access(s.person_cals(p), s.me) for p in people}, pw, ps, link, ED_CODE)
        if c:
            out[col] = c
    aw = {"full": "see and change", "suggest": "suggest changes", "read": "read in full", "busy": "busy times only",
          "none": "nothing"}
    asent = {"full": "it sees and changes your own calendar.",
             "suggest": "it may only suggest changes to your own calendar.",
             "read": "it reads your own calendar in full (titles, places and notes, to tell when you’re free); to "
                     "change it, it asks your agent.",
             "busy": "it sees only when you are busy on your own calendar: no titles.",
             "none": "it gets nothing of your own calendar, not even busy times."}
    theirs = s.their_agents()
    res = {n: access(s.agent_cals(n), s.me) for n in theirs}
    low = {n: res[n] != access(s.agent_cals(n, False), s.me) for n in theirs}
    out["agents"] = _agents_summary(s, res, aw, asent, low, "calendar.people_read",
                                    "No one else in your household has an agent of their own yet.", CAL_CODE)
    home = s.home()
    if home:
        r, base = access(s.agent_cals(home), s.me), access(s.agent_cals(home, False), s.me)
        hw = {**aw, "none": NO}
        hs = {**asent, "busy": "{home} sees only when you are busy on your own calendar: no titles, and all-day and free "
                               "events are left out.",
              "none": "{home} gets nothing of your own calendar, not even busy times" + (
                  ": lowered in Settings › Permissions." if base != r else ": you are not among its people’s busy times "
                                                                            "(its definition’s calendar.free_busy).")}
        out["home"] = _cell(hw[r], hs[r] if r == "busy" or r == "none" else f"{{home}}: {asent[r]}",
                            _perm_link([home], "calendar.people_read"), CAL_CODE)
    return out


def added_calendars(s: Setup) -> Dict[str, Cell]:
    """Calendars you add (the Calendar screen's event types): with whom each is shared, and their agents too."""
    mine = ch.extra_calendars(s.me, s.extras)[0]
    out: Dict[str, Cell] = {}
    link = "#/calendar"
    code = "calendar_host.load_extras (shared_with, agents_too) through editor_calendars and calendars_for"
    if not mine:
        for col in ("household", "agents", "hh_admin", "logos"):
            out[col] = _cell("none added", "You have added no calendars of your own. One you add is yours alone until you "
                                           "share it.", link, code)
        return out
    names = {k: v["label"] for k, v in mine.items()}

    def sentence(per: Dict[str, List[str]], nobody: str = "only you") -> str:
        return " ".join(f"{names[k]}: {_names(per[k]) or nobody}." for k in names)

    def people_cell(people: List[str]) -> Optional[Cell]:
        if not people:
            return None
        per: Dict[str, List[str]] = {k: [] for k in names}
        for p in people:
            got = s.person_cals(p)
            for k in names:
                a = access(got, k)
                if a in ("full", "suggest"):
                    per[k].append(f"{s.who(p)} (sees and changes it)")
                elif a == "read":
                    per[k].append(f"{s.who(p)} (sees it)")
        k = sum(1 for v in per.values() if v)
        return _cell(f"{k} of {len(names)} shared" if k else NO, sentence(per), link, code)

    for col, people in (("household", s.others), ("hh_admin", s.hh_admins), ("logos", s.logos_admins)):
        c = people_cell(people)
        if c:
            out[col] = c
    theirs = s.their_agents()
    per = {k: [] for k in names}
    for n in theirs:
        got = s.agent_cals(n)
        for k in names:
            if access(got, k) != "none":
                per[k].append(s.label(n))
    k = sum(1 for v in per.values() if v)
    out["agents"] = _cell(f"{k} of {len(names)} shared" if k else NO,
                          sentence(per, "no agent") + " An agent has one only when you share it with its person “and their agent”.",
                          link, code)
    home = s.home()
    if home:
        got = s.agent_cals(home)
        seen = [names[k] for k in names if access(got, k) != "none"]
        out["home"] = _cell(f"{len(seen)} of {len(names)}" if seen else NO,
                            ("{home} sees " + _names(seen) + ".") if seen else
                            "{home} never sees the calendars you add, not even busy times.", link, code)
    return out


def shared_calendars(s: Setup) -> Dict[str, Cell]:
    """Household and Other: your household's, as each person and agent gets them."""
    out: Dict[str, Cell] = {}
    if not s.hid and s.homes is not None:
        return out
    pw = {"full": "see and change", "suggest": "see and change", "read": "see them", "busy": "busy times", "none": NO}
    ps = {"full": "they see and change the Household and Other calendars.", "suggest": "they see and change them.",
          "read": "they see them.", "busy": "they see busy times.",
          "none": "they see nothing of them: they are not in your household."}
    for col, people in (("household", s.others), ("hh_admin", s.hh_admins), ("logos", s.logos_admins)):
        c = _people_summary(s, people, {p: access(s.person_cals(p), "household") for p in people}, pw, ps,
                            "#/settings/households", ED_CODE)
        if c:
            out[col] = c
    aw = {"full": "change with OK", "suggest": "suggest only", "read": "read only", "busy": "busy times", "none": "nothing"}
    asent = {"full": "it sees them; changing an event someone else added needs that person’s OK.",
             "suggest": "it sees them and may only suggest changes, which a person adds.",
             "read": "it reads them, never changes them.", "busy": "it sees busy times.", "none": "it gets nothing of them."}
    theirs = s.their_agents()
    res = {n: access(s.agent_cals(n), "household") for n in theirs}
    low = {n: res[n] != access(s.agent_cals(n, False), "household") for n in theirs}
    out["agents"] = _agents_summary(s, res, aw, asent, low, "calendar.household_read",
                                    "No one else in your household has an agent of their own yet.", CAL_CODE)
    home = s.home()
    if home:
        r = access(s.agent_cals(home), "household")
        hw = {**aw, "full": "in full", "none": NO}
        out["home"] = _cell(hw[r], "{home}: " + {**asent, "full": "it sees the Household and Other calendars in full."}[r]
                            + (" Lowered in Settings › Permissions." if r != access(s.agent_cals(home, False), "household") else ""),
                            _perm_link([home], "calendar.household_read"), CAL_CODE)
    return out


def email(s: Setup) -> Dict[str, Cell]:
    """Which agents the mail service lets read your mailboxes (its own config, built as mail_host builds it)."""
    cfg = mail_host.service_config(s.agents, {n: "" for n in s.agents}, {}, s.mail_levels)
    readers = [n for n, a in cfg["agents"].items() if a.get("person") == s.me and a.get("read") != "none"]
    others = [n for n in readers if not s.is_mine(n)]
    code = "mail_host.service_config (mail.person, the permissions table's email.read)"
    if others:
        c = _cell("reads it", f"{_names([s.label(n) for n in others])} reads your email: its definition names you as its "
                              "mail person. Only an admin changes that.", "#/settings/email", code)
    else:
        c = _cell(NO, "Agents of people in your household never get your email: the mail service gives each mailbox only "
                      "to the agent whose person you are" + (f" ({_names([s.label(n) for n in readers])})." if readers else "."),
                  "#/settings/email", code)
    return {"agents": c}


def lists(s: Setup) -> Dict[str, Cell]:
    theirs = [n for n in s.their_agents() if house_host.list_owner(s.agents[n]) == s.me]
    code = "house_host.list_owner (an agent with exactly one owner works on that person's own lists)"
    mine = [s.label(n) for n in s.my_agents() if house_host.list_owner(s.agents[n]) == s.me]
    if theirs:
        return {"agents": _cell("your own lists", f"{_names([s.label(n) for n in theirs])} works on your own lists.",
                                "#/settings/permissions?cell=lists.personal", code)}
    return {"agents": _cell("not your own lists", "Your own lists are only you and your own agent"
                            + (f" ({_names(mine)})." if mine else ": an agent works on one person’s lists only when that "
                                                                  "person is its only owner."),
                            "#/settings/permissions?cell=lists.personal", code)}


# Who uses your agent: the routes that say "the agent's own people" use may_use on its owners.
SHARED_ROWS = {
    "chats": ("its shared room", "they see its shared room and its scheduled messages, never your own conversations.",
              "dashboard_api.py visible_conversation; household_agents.py (the shared room)"),
    "brain": ("open to them", "they open its brain and files, as you do.", "dashboard_api.py _brain → _agent_or_404 (may_use)"),
    "settings": ("see and change", "they see and change its settings and can stop and start it, as you do.",
                 "agent_settings_api.py (may_use)"),
    "skills": ("open to them", "they open its skills, as you do.", "skills_library.py (the agent's own people)"),
    "permissions": ("see, not change", "they see what it may do in Settings › Permissions; only an admin changes it.",
                    "permissions.py:1715-1716 (the agents a person may use), PUT require_admin"),
    "activity": ("its jobs, not your chats", "they see its scheduled jobs on the Activity timeline and their own "
                                             "conversations with it, never yours.",
                 "dashboard_api.py:939-945 (may_use), visible_conversation"),
    "sites": ("see and allow", "they see the sites it may reach, allow new ones and answer its questions about sites.",
              "network_approvals.py (the agent's own people)"),
}
ALONE = {
    "chats": "Only you see your conversations with your agent: a web chat is only the person who had it.",
    "brain": "Your agent’s brain and files open only for the people who use your agent: you alone.",
    "settings": "Only you use your agent, so its settings page is yours (and the admins’, in their column).",
    "skills": "A skill opens only for your agent’s own people, you alone; one you put in the shared library, with Share, "
              "everyone in your household can read.",
    "sites": "Only your agent’s own people allow a site or answer its questions: you alone.",
    "permissions": "Only you use your agent, so in Settings › Permissions only you (and the admins) see it.",
    "activity": "Only you use your agent, so its Activity timeline is yours (and the admins’ times, in their column).",
}


def shared_agent(s: Setup) -> Dict[str, Dict[str, Cell]]:
    mine = s.my_agents()
    # Everyone else among its owners, in your household or not: those are who agent_chat.may_use lets in (7 Dec: an
    # owner outside your household was left out, and the page said "you alone" of what they open too).
    users = {n: [o for o in (s.owners[n] or []) if o != s.me] for n in mine}
    shared = {n: u for n, u in users.items() if u}
    out: Dict[str, Dict[str, Cell]] = {}
    for row, (short, sentence, code) in SHARED_ROWS.items():
        link = f"#/agents/{mine[0]}/settings" if len(mine) == 1 else "#/agents"
        if shared:
            full = " ".join(f"You share {s.label(n)} with {_names([s.who(u) for u in us])}: {sentence}"
                            for n, us in shared.items())
            if row == "chats":
                full = "Only you see your own conversations. " + full
            out[row] = {"household": _cell(short, full, link, f"agent_chat.may_use on its owners; {code}")}
        else:
            out[row] = {"household": _cell("only ones you share" if row == "skills" else NO, ALONE[row], link,
                                           f"agent_chat.may_use on its owners; {code}")}
    return out


def speaker(s: Setup) -> Dict[str, Cell]:
    """What you ask Home at the speaker goes in Home's chat: whoever uses Home reads it. With your switch on (Settings ›
    Speaker, speaker_private.wanted), your private requests of a recognised voice go to your own chat with Home."""
    home = s.home()
    if not home:
        return {}
    owners = s.owners.get(home)
    code = "infra/agent-plugins/logos-speaker-chat; agent_chat.may_use on Home's owners; speaker_private.route"
    private = {True: " Not your private requests once the speaker knows your voice (your email, reminders, energy budget, "
                     "a private calendar): those go to your own chat with {home}, as your switch in Settings › Speaker says.",
               False: " Your private requests too: your switch in Settings › Speaker (private requests to your own chat "
                      "with {home}) is off.",
               None: ""}[s.speaker_private]
    words = {True: "what you ask {home}", False: NO}
    sent = {True: "they use {home}, so they read its chat: what you ask {home} at the speaker (your words and its full "
                  "answer, with your name when your voice is recognised)." + private + " What you ask your own agent "
                  "there goes in your own chat with it.",
            False: "they do not use {home}, so they do not read its chat; what you ask your own agent there goes in your "
                   "own chat with it."}
    out = {}
    link = "#/settings/speaker" if s.speaker_private is not None else "#/settings/households"
    for col, people in (("household", s.others), ("hh_admin", s.hh_admins), ("logos", s.logos_admins)):
        c = _people_summary(s, people, {p: may_use(owners, p) for p in people}, words, sent, link, code)
        if c:
            out[col] = c
    out["home"] = _cell("what you ask it", "What you ask {home} at the speaker, and its answer, go in its chat with your "
                        "household" + {True: ", or your private requests (once it knows your voice) in your own chat with it.",
                                       False: ", your private requests too (your switch in Settings › Speaker is off).",
                                       None: ", or your private requests in your own chat with it (Settings › Speaker)."}[
                            s.speaker_private], "#/settings/speaker", code)
    return out


def advisor(s: Setup) -> Dict[str, Cell]:
    on = advisor_on(s)
    if on:
        return {}
    c = _cell(NO, "Claude Advisor is off for you, so there are no figures or questions of yours to see.",
              "#/settings/permissions?cell=model.advisor", "advisor_host.uses_advisor, person_of; permission_table.advisor_off")
    return {"hh_admin": c, "logos": c}


def advisor_on(s: Setup) -> bool:
    return any(advisor_host.uses_advisor(a) and advisor_host.person_of(a) == s.me and n not in s.advisor_off
               for n, a in s.agents.items())


def energy(s: Setup) -> Dict[str, Cell]:
    """Who gets your energy budget's counts: the agents that see your calendar (the calendar service's _seen_people:
    its own person, and whoever's calendars it reads or sees busy times of), only once you switch it on."""
    link, code = "#/settings/calendar", "calendar_service.py _seen_people over calendar_host.calendars_for; energy_settings on"
    off = s.energy_on is False
    out: Dict[str, Cell] = {}
    if off:
        c = _cell(NO, "Your energy budget is off, so nobody is shown anything of it.", link, code)
        return {col: c for col in ("household", "agents", "home", "hh_admin", "logos")}
    later = "" if s.energy_on else " (once you switch it on)"
    # Someone adding to your calendar is shown the rule it would break (calendar_service.py _warnings): whoever may
    # change your own calendar, which editor_calendars decides.
    words = {True: "a broken rule", False: NO}
    sent = {True: f"only you see your energy budget; when they add to your calendar they are shown the rule it breaks{later}, "
                  "for example “4 this week, budget 3”.",
            False: "they cannot add to your calendar, so they are shown nothing of your budget."}
    for col, people in (("household", s.others), ("hh_admin", s.hh_admins), ("logos", s.logos_admins)):
        c = _people_summary(s, people, {p: access(s.person_cals(p), s.me) in ("full", "suggest") for p in people},
                            words, sent, link, code + "; calendar_host.editor_calendars")
        if c:
            out[col] = c
    theirs = s.their_agents()
    seen = {n: "counts" if access(s.agent_cals(n), s.me) in ("read", "busy") else "none" for n in theirs}
    out["agents"] = _agents_summary(s, seen, {"counts": "counts only", "none": "nothing"},
                                    {"counts": f"it gets your budget’s counts{later} without event names.",
                                     "none": "it gets nothing of your budget: it does not see your calendar."},
                                    {}, "calendar.people_read", "No one else in your household has an agent of their own yet.", code)
    home = s.home()
    if home:
        r = access(s.agent_cals(home), s.me) in ("read", "busy")
        out["home"] = _cell("counts only" if r else NO,
                            (f"{{home}} gets your energy budget’s counts{later} (outings this week, rest days, free evenings) "
                             "without event names.") if r else "{home} gets nothing of your budget: it does not see your calendar.",
                            link, code)
    return out


def live_cells(s: Setup) -> Dict[str, Dict[str, Cell]]:
    """``{row id: {column id: cell}}`` for every cell the configuration decides. A part that cannot be worked out is
    left out (the page then shows the general sentence of gateway/visibility_facts.py)."""
    out: Dict[str, Dict[str, Cell]] = {}
    parts = {"calendar": own_calendar, "private_cals": added_calendars, "shared_cals": shared_calendars,
             "email": email, "lists": lists, "speaker": speaker, "advisor": advisor, "energy": energy}
    for row, fn in parts.items():
        try:
            got = fn(s)
        except Exception as e:                             # one broken setting never hides the rest
            logger.info("visibility: %s could not be worked out (%s: %s)", row, type(e).__name__, e)
            continue
        if got:
            out.setdefault(row, {}).update(got)
    try:
        for row, cells in shared_agent(s).items():
            out.setdefault(row, {}).update(cells)
    except Exception as e:
        logger.info("visibility: who uses your agent could not be worked out (%s)", type(e).__name__)
    return out


def apply(rows: List[Dict[str, Any]], live: Mapping[str, Mapping[str, Cell]]) -> List[Dict[str, Any]]:
    """The page's rows (visibility_facts.page_rows) with the computed cells in place, ``code`` left out."""
    out = []
    for r in rows:
        cells = dict(r["cells"])
        for col, c in (live.get(r["id"]) or {}).items():
            cells[col] = {k: v for k, v in c.items() if k != "code"}
        out.append({**r, "cells": cells})
    return out
