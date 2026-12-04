"""Who can see what about you (Settings › Who can see what, gateway/visibility_api.py, gateway/ui/who-sees-what.js), as one
table: a row for each of your things, a column for each kind of someone who could see it. Each cell is a short answer
(✓, ✗ or a few words), the full sentence the page opens on a tap, and ``code``: where the code makes it true (file:line,
under gateway/ unless another folder is named). When the code changes, change the cell. A cell nothing in the code
backs yet is ``UNKNOWN`` ("—"): the page says so rather than guess.

Columns (``COLUMNS``): the other people of your household, their agents, Home (the household agent), your household's
admin, whoever manages Logos (docs/roles.md). An admin cell that comes from an admin capability names it
(gateway/auth/rbac.py ``ADMIN``); tests/unit/test_visibility_api.py fails when the registry gains a capability that
touches another person and this table neither says it nor sets it aside in ``NOT_ABOUT_YOU``, and when a "household"
admin cell rests on a capability whose scope is Logos's alone. Standard library only: the screen checks' fake server
reads it too.
"""

from typing import Any, Dict, List

COLUMNS: List[Dict[str, str]] = [
    {"id": "household", "title": "Your household", "pick": "Household", "who": "the other people in your household"},
    {"id": "agents", "title": "Their agents", "pick": "Agents", "who": "the agents of the other people in your household"},
    {"id": "home", "title": "Home", "pick": "Home", "who": "Home, the household agent"},
    {"id": "hh_admin", "title": "Household admin", "pick": "Admin", "who": "your household’s admin"},
    {"id": "logos", "title": "Manages Logos", "pick": "Logos", "who": "whoever manages Logos"},
]

YES, NO = "✓", "✗"
UNKNOWN = {"short": "—", "full": "Not worked out yet: Logos has no checked answer for this one.", "code": ""}


def cell(short: str, full: str, code: str, capability: str = "") -> Dict[str, str]:
    c = {"short": short, "full": full, "code": code}
    if capability:
        c["capability"] = capability
    return c


# Statements more than one cell uses.
_CHATS_NO_ADMIN = cell(NO, "Chats go by who uses the agent, with no exception for an admin: in an agent you share, each person "
                           "sees only their own conversations.",
                       "agent_chat.py:170-171 may_use (no admin case); dashboard_api.py:95-113 (_visible_agents, _agent_or_404), "
                       "69-92 visible_conversation (a web chat is only the person who had it); http_api.py POST /chat: may_use; "
                       "_handle_chat_cancel: only the person who started that reply")
_BRAIN_NO_ADMIN = cell(NO, "Your agent’s brain and files open only for the people who use it, the same rule as chats.",
                       "dashboard_api.py:1222 (_brain → _agent_or_404); vault_files.py:13-14, 440-442")
_MAIL_COUNT = cell("mailbox count only", "How many mailboxes you connected and how many may save drafts (Settings › Permissions), "
                                         "never their addresses. No page reads email: only your own agent reads yours.",
                   "permissions.py:1649 (an admin sees every agent of the household), 276-277 and the drafts cell: mailboxes "
                   "counted, never an address; mail_connect.py:249, 303, 349, 382, 396, 416 (always the signed-in person); "
                   "mail_service.py:1-4 (agents only, their own person)", "permissions_edit")
_CALS_IF_SHARED = cell("only if shared", "Only the calendars you added and shared with them; the rest are yours alone.",
                       "calendar_host.py:609-644 (reader and editor keys: the household's calendars and what was shared with "
                       "them); home.py:56-162, dashboard_api.py:2421-2452 (each person's own key); no admin case in "
                       "calendar_service.py")
_RECORDINGS = cell(NO, "The few clips kept to improve hearing are yours alone, and a voice print keeps no audio.",
                   "voice_learn.py:697-703 (kept clips only for the signed-in person); voice_id.py:28-29 (a print keeps no audio)")
_PRESENCE = cell(NO, "Whether you are home is not shown to anyone; Logos uses it for the speaker and timers only.",
                 "presence.py:1-21 (no route shows it; used for the speaker and timers only)")
_ADVISOR_YOURS = cell(NO, "Your questions to Claude Advisor and its answers are yours alone, and only you approve what is sent.",
                      "dashboard_api.py:2039-2051 advisor_figures (budget, counts, cost; no question, answer or note), "
                      "2088 (approving stays the person's own)")
_ADVISOR_FIGURES = cell("figures only", "The Advisor page shows them your budget and spending, and lets them raise or reset "
                                        "it. Your questions and Claude’s answers are yours alone, and only you approve what is sent.",
                        "dashboard_api.py:2054-2068 handle_advisor: ?person= for an admin gets advisor_figures only "
                        "(2039-2051); the everyone budgets (advisor_service.py:737: figures and asks); approving stays the "
                        "person's own (dashboard_api.py:2088)", "advisor_budgets")
_SETTINGS = cell("see and change", "Your agent’s settings page is open to them as it is to you: its name, model and "
                                   "instructions; they can stop and start it. You are told when someone else changes it, stops "
                                   "it or starts it (what kind of change, not the words), and its settings page lists who "
                                   "changed what, and when.",
                 "agent_settings_api.py:72 (may_use … or is_admin agents_all); settings_view returns the soul, its history "
                 "and the changes (330); may_power (651): stop and start; tell_people (469) → agent_settings.py:255 "
                 "log_change and permission_notices.py:107 agent_change", "agents_all")
_PERMISSIONS = cell("lower it", "Settings › Permissions: they can take an ability away (calendar, email drafts, lights …) or "
                                "give it back, never more than the agent was set up with. You get a notification saying who "
                                "changed what.",
                    "permissions.py:1902-1904 (PUT: require_admin); 1499 _options and 1704: never above what its definition "
                    "gives; 1938-1945 and permission_notices.py:1-11: the agent's people are told, once a save",
                    "permissions_edit")
_VOICE_FIGURES = cell("progress figures", "How far along your voice print is, as numbers: how many commands and days it has "
                                          "learned from. Never your recordings: a voice print keeps no audio.",
                      "voice_id.py handle_people: an admin also gets counts (samples, days, hits), no voices; voiceprint.py "
                      "keeps embeddings, never audio (voice_id.py:28-29)", "voice_tuning")
_ACTIVITY = cell("times, not words", "The Activity timeline shows them each run’s time, length and outcome and how many "
                                     "messages a day, without your routines’ names or links into your chats.",
                 "dashboard_api.py:914 (the timeline: every agent), 940-942 (messages a day); run_timeline.py:332-346 (runs, "
                 "lengths, outcomes; not your routines' or tools' names, no links into chats)", "agents_all")
_SITES = cell("see, take away", "They see the sites your agents may reach and can take one away. Only your agent’s own "
                                "people can allow a new site.",
              "network_api.py:187-195 (every agent's sites), 234 (an admin may take one away); adding one or answering a "
              "question: the agent's own people only (network_approvals.py:571, 606, 476, 504)", "sites_all")
_SKILLS = cell("names only", "Your agent’s skills by name and short description; a skill itself opens only for the agent’s "
                             "own people.",
               "skills_library.py:587-591 (every agent's skills: name and description, 119: 300 characters), 676-677 (the "
               "text: 404 unless readable, the agent's own people)", "agents_all")
_ENERGY_ADDER = cell("a broken rule", "Only you see your energy budget. Someone adding to your calendar is shown the rule it "
                                      "breaks, for example “4 this week, budget 3”.",
                     "home.py:485-495 (the Calendar shows only your own); calendar_service.py:1921-1956, 968-992 (adding to "
                     "your calendar shows the adder which of your rules it breaks, by name)")
_OWN_CAL_AS_MEMBER = cell("see and change", "Your own calendar they see and change like everyone else in your household; "
                                            "nobody outside it sees it, not even busy times.",
                          "calendar_host.py:627-644 (editor key, the loop at 638-640), may_see 318-326 (the same household "
                          "only); no admin case in calendar_service.py")
_OWN_CAL_LOGOS = cell("only if in your household", "There is no admin case for calendars: your own calendar is seen by the "
                                                   "people of your household, and nobody outside it sees it, not even busy times.",
                      "calendar_host.py may_see 318-326 (the same household only), 627-644; no admin case in "
                      "calendar_service.py")
_PEOPLE_PAGE = cell("name, agents, last sign-in", "Your page on People: your name, the agents you use and when you last "
                                                  "signed in. Not your sign-in email, and nothing of what you say to your "
                                                  "agents.",
                    "people_api.py:167-172 handle_people (the household's people and agents), 413 handle_person (215 "
                    "_person_household); plain members do not open People; the sign-in email and setup steps are "
                    "\"people\" (whoever manages Logos)", "people_view")

ROWS: List[Dict[str, Any]] = [
    {"id": "chats", "title": "Chats with your agent", "cells": {
        "household": cell(NO, "Only you see your conversations. In an agent you share, everyone who uses it sees its shared "
                              "room and its scheduled messages.",
                          "dashboard_api.py:69-92 visible_conversation (a web chat is only the person who had it); "
                          "http_api.py _handle_chat_cancel (the run's starter, and may_use); household_agents.py:55-57 (the "
                          "shared room has everyone the agent serves)"),
        "agents": UNKNOWN, "home": UNKNOWN, "hh_admin": _CHATS_NO_ADMIN, "logos": _CHATS_NO_ADMIN}},
    {"id": "brain", "title": "Your agent’s notes and files", "cells": {
        "household": cell(NO, "Your agent’s brain and files open only for the people who use your agent.",
                          "dashboard_api.py:1222 (_brain → _agent_or_404); vault_files.py:13-14, 440-442"),
        "agents": UNKNOWN, "home": UNKNOWN, "hh_admin": _BRAIN_NO_ADMIN, "logos": _BRAIN_NO_ADMIN}},
    {"id": "email", "title": "Email", "absent": "no_mailbox", "absent_say": "No mailbox connected", "cells": {
        "household": cell(NO, "Settings › Email shows each person only their own mailboxes; no page reads email.",
                          "mail_connect.py:249, 303, 349, 382, 396, 416 (always the signed-in person)"),
        "agents": cell(NO, "Agents of people in your household never get your email: only your own agent reads it.",
                       "mail_host.py:55-57 (one agent, its own person); mail_service.py:1-4 (agents only, their own person)"),
        "home": cell(NO, "Home never reads your email.", "mail_host.py:50-64, mail_service.py:831-834"),
        "hh_admin": _MAIL_COUNT, "logos": _MAIL_COUNT}},
    {"id": "calendar", "title": "Your own calendar", "absent": "no_calendar", "absent_say": "No calendar of yours here", "cells": {
        "household": cell("see and change", "Everyone in your household sees your own calendar in full and can change it: on "
                                            "the Calendar screen, on Home and on their phones. Nobody outside your household "
                                            "sees it, not even busy times.",
                          "calendar_host.py:627-644 (editor key, the loop at 638-640), 132-137 (their phones: a read-write "
                          "link), 609-624 (Home: reader key), may_see 318-326 (the same household only); "
                          "dashboard_api.py:2462-2486"),
        "agents": cell("read in full", "Agents of people in your household can read your own calendar in full (titles, places "
                                       "and notes, to tell when you’re free); to change it they ask your agent. Agents in other "
                                       "households see nothing of it.",
                       "calendar_host.py:464 _calendars_for, the loop at 490-493, may_see 318-326; calendar_service.py:"
                       "1188-1199 (titles, places, notes), 1108-1113 (never changed: they ask your agent through the "
                       "noticeboard)"),
        "home": cell("busy times only", "Home sees only when you are busy on your own calendar: no titles, and all-day and free "
                                        "events are left out.",
                     "calendar_service.py:1224-1226, 1236-1244 (all-day and free events dropped)"),
        "hh_admin": _OWN_CAL_AS_MEMBER, "logos": _OWN_CAL_LOGOS}},
    {"id": "private_cals", "title": "Calendars you add", "cells": {
        "household": cell("only if shared", "A calendar you add on the Calendar screen is yours alone until you share it, and "
                                            "then only with the people you pick: they see it and change its events. Only you "
                                            "rename it or change who has access.",
                          "calendar_host.py:419-450 extra_calendars / shared_extras; 234-241 (never linked into anyone "
                          "else's phone); home.py:417-418 (only you rename it or change who has access)"),
        "agents": cell("only if shared", "Only if you shared that calendar with the person “and their agent”.",
                       "calendar_host.py:479-486, 437-442"),
        "home": cell(NO, "Home never sees the calendars you add, not even busy times.",
                     "calendar_service.py:1224-1226 (busy times of your own calendar only)"),
        "hh_admin": _CALS_IF_SHARED, "logos": _CALS_IF_SHARED}},
    {"id": "shared_cals", "title": "Household and Other calendars", "cells": {
        "household": cell("see and change", "Everyone in your household sees and changes the Household and Other calendars.",
                          "calendar_host.py:351-355, 469-471, 616, 637 (every member's keys and agents)"),
        "agents": cell("change with OK", "Their agents see them; changing an event someone else added needs that person’s OK.",
                       "calendar_host.py:469-471; calendar_service.py:238-246, 1143-1160"),
        "home": cell("in full", "Home sees the Household and Other calendars in full.", "calendar_host.py:351-355, 616"),
        "hh_admin": UNKNOWN, "logos": UNKNOWN}},
    {"id": "lists", "title": "Lists", "cells": {
        "household": cell("shared lists only", "Shared lists are the household’s; your own lists are only you and your agent.",
                          "house_host.py:126-133 (a personal list is an agent with exactly one owner); fast_home_api.py:"
                          "1173-1175 (never posted in a chat that is not that person's own)"),
        "agents": cell("not your own lists", "Your own lists are only you and your own agent.",
                       "house_host.py:126-133 (an agent with exactly one owner)"),
        "home": cell("not your own lists", "Your own lists are never the household agent’s. At the house speaker they are used "
                                           "only when it is sure the voice is yours.",
                     "house_host.py:126-133 (never the household agent); quick_lists.py:23-27 (only when the voice is "
                     "recognised for certain)"),
        "hh_admin": UNKNOWN, "logos": UNKNOWN}},
    {"id": "voice_print", "title": "Voice print", "absent": "no_voice", "absent_say": "No voice print", "cells": {
        "household": cell("name and state", "Your household sees whether your voice print is learning or on: its name and state "
                                            "only, no numbers, no recordings. People in other households do not see it.",
                          "voice_id.py _people_seen, handle_people"),
        "agents": UNKNOWN, "home": UNKNOWN, "hh_admin": _VOICE_FIGURES, "logos": _VOICE_FIGURES}},
    {"id": "recordings", "title": "Voice recordings", "cells": {
        "household": _RECORDINGS, "agents": _RECORDINGS, "home": _RECORDINGS, "hh_admin": _RECORDINGS, "logos": _RECORDINGS}},
    {"id": "speaker", "title": "What you say at the speaker", "cells": {
        "household": cell("what you ask Home", "What you ask Home at the speaker (your words and its full answer, with your name "
                                               "when your voice is recognised) goes in Home’s chat, which everyone in your "
                                               "household reads. What you ask your own agent there goes in your own chat with it.",
                          "infra/agent-plugins/logos-speaker-chat/__init__.py:1-19; household_agents.py:55-57 (Home's room has "
                          "everyone in the household); people.py:182-183 (a personal agent's room: only its person)"),
        "agents": UNKNOWN,
        "home": cell("what you ask it", "What you ask Home at the speaker, and its answer, go in Home’s own chat.",
                     "infra/agent-plugins/logos-speaker-chat/__init__.py:1-19"),
        "hh_admin": UNKNOWN, "logos": UNKNOWN}},
    {"id": "advisor", "title": "Claude Advisor", "absent": "advisor_off", "absent_say": "Off for you", "cells": {
        "household": _ADVISOR_YOURS, "agents": _ADVISOR_YOURS,
        "home": cell(NO, "Home never uses Claude Advisor, and your questions and its answers are yours alone.",
                     "advisor_host.py:51-53 (an agent opts in, never Home); dashboard_api.py:2039-2051"),
        "hh_admin": _ADVISOR_FIGURES, "logos": _ADVISOR_FIGURES}},
    {"id": "settings", "title": "Your agent’s settings", "cells": {
        "household": UNKNOWN, "agents": UNKNOWN, "home": UNKNOWN, "hh_admin": _SETTINGS, "logos": _SETTINGS}},
    {"id": "permissions", "title": "What your agent may do", "cells": {
        "household": UNKNOWN, "agents": UNKNOWN, "home": UNKNOWN, "hh_admin": _PERMISSIONS, "logos": _PERMISSIONS}},
    {"id": "activity", "title": "When your agent worked", "cells": {
        "household": UNKNOWN, "agents": UNKNOWN, "home": UNKNOWN, "hh_admin": _ACTIVITY,
        "logos": cell("times, not words", "The Activity timeline shows them each run’s time, length and outcome and how many "
                                          "messages a day, without your routines’ names or links into your chats. With Settings "
                                          "› Metrics on, a monitoring tool gets how often each agent’s scheduled jobs ran; your "
                                          "own routines are labelled by a code, not their names.",
                      "dashboard_api.py:914, 940-942; run_timeline.py:332-346, 356-358; metrics.py:302-327 (an admin "
                      "switches it on and has the token), job_label 133-141", "metrics")}},
    {"id": "sites", "title": "Sites your agents may reach", "cells": {
        "household": UNKNOWN, "agents": UNKNOWN, "home": UNKNOWN, "hh_admin": _SITES, "logos": _SITES}},
    {"id": "skills", "title": "Your agent’s skills", "cells": {
        "household": cell("can’t open them", "A skill itself opens only for your agent’s own people.",
                          "skills_library.py:676-677 (the text: 404 unless readable, the agent's own people)"),
        "agents": UNKNOWN, "home": UNKNOWN, "hh_admin": _SKILLS, "logos": _SKILLS}},
    {"id": "energy", "title": "Energy budget", "cells": {
        "household": _ENERGY_ADDER, "agents": UNKNOWN,
        "home": cell("counts only", "Home gets your energy budget’s counts (outings this week, rest days, free evenings) "
                                    "without event names.",
                     "calendar_service.py _seen_people 1857-1862, energy 2003-2051, titles only to your own agent 2052-2056"),
        "hh_admin": _ENERGY_ADDER, "logos": _ENERGY_ADDER}},
    {"id": "people_page", "title": "Your name and People page", "cells": {
        "household": cell("your name", "Your household sees your name and sign-in name, to add you to a group chat. Which "
                                       "agents you use is on the People screen, which only your household’s admin and "
                                       "whoever manages Logos open.",
                          "people_api.py:226 handle_names (your household's people only, everyone when there are no "
                          "households; username and name, nothing else); auth/rbac.py ADMIN people_view"),
        "agents": UNKNOWN, "home": UNKNOWN, "hh_admin": _PEOPLE_PAGE, "logos": _PEOPLE_PAGE}},
    {"id": "signin", "title": "Sign-in and household", "cells": {
        "household": UNKNOWN, "agents": UNKNOWN, "home": UNKNOWN,
        "hh_admin": cell(NO, "Only whoever manages Logos sees your sign-in email and invites, removes or moves people. Nobody "
                             "can set your password or sign in as you.",
                         "auth/rbac.py ADMIN: people and households are Logos's scope; auth/handlers.py:389 "
                         "handle_users_patch is not registered (http_api.py:636-642: only /users/me and POST /users)"),
        "logos": cell("sign-in email", "Your sign-in email; they invite, remove and move people. Removing someone stops their "
                                       "agent and keeps a copy of it for 30 days, then deletes it. No page sets your password "
                                       "or signs in as you.",
                      "people_api.py:515-522 (invite, set up, remove, restore), 373-376 (your sign-in email); "
                      "households_api.py:312-319 (who is in which household); auth/handlers.py:389 handle_users_patch is "
                      "not registered (http_api.py:636-642)", "people")}},
    {"id": "presence", "title": "Whether you’re home", "cells": {
        "household": _PRESENCE, "agents": _PRESENCE, "home": _PRESENCE, "hh_admin": _PRESENCE, "logos": _PRESENCE}},
]

# Capabilities that never touch another person's data (the install, its servers, shared settings). Every other
# capability in the registry must be named by an admin cell of ROWS (tests/unit/test_visibility_api.py).
NOT_ABOUT_YOU = {
    "updates": "Logos itself", "setup_wipe": "the install", "households": "in the sign-in row (moving you)",
    "models": "the model server; spend per agent, not what was said", "outlook_app": "one app for everyone's Outlook",
    "widgets_admin": "the household's servers and cameras", "whats_new_details": "release notes",
    "voice_timings": "how long each step took, no words", "speaker_button": "the shared speaker",
    "skills_unshare_any": "the shared library", "homelab_approve": "the household agent's homelab requests",
}


def page_rows(capabilities: Dict[str, str]) -> List[Dict[str, Any]]:
    """ROWS for the page: ``code`` left out (it is for whoever reads this file), and an admin cell whose capability the
    registry (``capabilities``: name → scope) no longer has is "—"."""
    out = []
    for r in ROWS:
        cells = {}
        for col, c in r["cells"].items():
            if c.get("capability") and c["capability"] not in capabilities:
                c = UNKNOWN
            cells[col] = {k: v for k, v in c.items() if k not in ("code", "capability")}
        out.append({**{k: v for k, v in r.items() if k != "cells"}, "cells": cells})
    return out
