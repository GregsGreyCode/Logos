"""Who can see what about you (Settings › Who can see what, gateway/visibility_api.py, gateway/ui/who-sees-what.js), as one
table: a row for each of your things, a column for each kind of someone who could see it. Each cell is a short answer
(✓, ✗ or a few words), the full sentence the page opens on a tap, and ``code``: where the code makes it true (file:line,
under gateway/ unless another folder is named). When the code changes, change the cell. A cell nothing in the code
backs yet is ``UNKNOWN`` ("—"): the page says so rather than guess.

Columns (``COLUMNS``): the other people of your household, their agents, the household agent (``{home}`` in the words: its own name, see :func:`named`), your household's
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
    {"id": "home", "title": "{home}", "pick": "{home}", "who": "{home}, the household agent"},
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
                   "permissions.py:1821-1828 (an admin sees every agent of the household), 282-283 and the drafts cell: mailboxes "
                   "counted, never an address; mail_connect.py:249, 303, 349, 382, 396, 416 (always the signed-in person); "
                   "mail_service.py:1-4 (agents only, their own person)", "permissions_edit")
_CALS_IF_SHARED = cell("only if shared", "Only the calendars you added and shared with them; the rest are yours alone.",
                       "calendar_host.py:609-644 (reader and editor keys: the household's calendars and what was shared with "
                       "them); home.py:56-162, dashboard_api.py:2421-2452 (each person's own key); no admin case in "
                       "calendar_service.py")
_RECORDINGS = cell(NO, "The few clips kept to improve hearing are yours alone, and a voice print keeps no audio.",
                   "voice_learn.py:697-703 (kept clips only for the signed-in person); voice_id.py:28-29 (a print keeps no audio)")
_RECORDINGS_ADMIN = cell("only in a test", "The clips kept to improve hearing are yours alone. While the speaker test “Record every "
                         "command” is on, what anyone says to the speaker is recorded, and they can play it for up to 7 days.",
                         "speaker_tests.py record_commands, speaker_recordings.py (KEEP_S), speaker_clips.py (_guarded: "
                         "voice_tuning); voice_learn.py:697-703 (kept clips only for the signed-in person)", "voice_tuning")
_PRESENCE = cell(NO, "Whether you are home is not shown to anyone; Logos uses it for the speaker and timers only.",
                 "presence.py:1-21 (no route shows it; used for the speaker and timers only)")
_ADVISOR_YOURS = cell(NO, "Your questions to Claude Advisor and its answers are yours alone, and only you approve what is sent.",
                      "dashboard_api.py:2039-2051 advisor_figures (budget, counts, cost; no question, answer or note), "
                      "2088 (approving stays the person's own)")
_ADVISOR_FIGURES = cell("figures only", "The Advisor page shows them your budget and spending, and lets them raise or reset "
                                        "it. Your questions and Claude’s answers are yours alone, and only you approve what is sent.",
                        "dashboard_api.py handle_advisor: ?person= for an admin gets advisor_figures only; the budgets "
                        "they look after (advisor_service.py ?everyone=1: figures and asks, kept to the people "
                        "_advisor_budget_ok allows); raise or reset: handle_advisor_budget, then advisor_service.py "
                        "change_budget (checked); approving stays the person's own (handle_advisor_decide)", "advisor_budgets")
_SETTINGS = cell("see and change", "Your agent’s settings page is open to them as it is to you: its name, model and "
                                   "instructions, and the rules it follows, never its own notes; they can stop and start it. You are told when someone else changes it, stops "
                                   "it or starts it (what kind of change, not the words), and its settings page lists who "
                                   "changed what, and when.",
                 "agent_settings_api.py:72 (may_use … or is_admin agents_all); settings_view returns the soul, its history "
                 "and the changes (330); may_power (651): stop and start; tell_people (469) → agent_settings.py:255 "
                 "log_change and permission_notices.py:107 agent_change; house_rules_api.py agent_rules (memory: own people only)", "agents_all")
_PERMISSIONS = cell("lower it", "Settings › Permissions: they can take an ability away (calendar, email drafts, lights …) or "
                                "give it back, never more than the agent was set up with. You get a notification saying who "
                                "changed what.",
                    "permissions.py:2144-2146 (PUT: require_admin); 1612 _options: never above what its definition "
                    "gives; 2183-2188 and permission_notices.py:1-11: the agent's people are told, once a save",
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

_NOT_AGENTS_CHATS = cell(NO, "Other people’s agents never see your chats: each agent has only its own two volumes, and its chat "
                              "with you is a room only you and it are in. They can only send your agent a message on the "
                              "noticeboard; what it answers is up to it.",
                          "agent_runtime.py:6-9, 475-477, 495-500 (each agent mounts only its own home and brain volumes); "
                          "people.py:182-183 (its room: only its person); infra/agent-image/policy.yaml:55-60 and "
                          "noticeboard.py:1-24 (the only channel between agents)")
_NOT_HOME_CHATS = cell(NO, "{home} never sees your chats with your own agent: it has only its own volumes. What you say to {home} "
                           "itself is in {home}’s chat (see What you say at the speaker).",
                       "agent_runtime.py:6-9, 475-477, 495-500 (own volumes only); people.py:182-183")
_NOT_BRAIN = cell(NO, "Your agent’s notes and files are in its own brain volume, which no other agent has: there is no "
                      "brain another agent can open.",
                  "agent_runtime.py:6-9, 495-500 (logos-brain-<name> mounted only in its own sandbox); permissions.py "
                  "_brain_own 988-993, _brain_shared 996-1030 (a person's agent only asks Home through the noticeboard)")
_NO_PAGES = cell(NO, "Agents open no Logos page: they hold no sign-in, and their sandbox reaches Logos only on a few "
                     "paths, each checking the agent’s own token.",
                 "infra/agent-image/policy.yaml:339-455 (the dashboard paths an agent may call); auth/middleware.py:41-57 "
                 "(those paths take only the agent's own token)")
_SHARED_ONLY = cell("only if you share it", "Only people you share your agent with see this, as you do; nobody else in your "
                                            "household does.",
                    "agent_chat.py:170-171 may_use on its owners (agent_settings_api.py:72, dashboard_api.py:939-945, "
                    "permissions.py:1829-1830, network_api.py:198-200)")
_NOT_LISTS_ADMIN = cell(NO, "There is no admin exception for lists: your own lists open only for you and your own agent.",
                        "dashboard_api.py:2769-2782 and home.py:682-695 (lists_agent: an agent whose one owner is you); "
                        "dashboard_api.py:95-105 _visible_agents and agent_chat.py:156-171 (may_use, no admin case); "
                        "house_service.py:961-971")
_SHARED_CALS_MEMBER = cell("see and change", "Like everyone in your household: there is no admin case for calendars.",
                           "calendar_host.py:627-644 editor_calendars (the household only); no admin case in "
                           "calendar_service.py or calendar_host.py")
_SHARED_CALS_LOGOS = cell("only if in your household", "There is no admin case for calendars: whoever manages Logos sees your "
                                                       "household’s calendars only if they are in it.",
                          "calendar_host.py:627-644 editor_calendars, may_see 318-326; no admin case in calendar_service.py")
_SPEAKER_HOME_USERS = cell("if they use {home}", "What you ask {home} at the speaker goes in {home}’s chat: they read it if they use "
                                               "{home}, like anyone in your household. No admin case. Once the speaker knows "
                                               "your voice, your private requests go to your own chat with {home} instead "
                                               "(Settings › Speaker; on unless you switch it off).",
                           "infra/agent-plugins/logos-speaker-chat/__init__.py (ask_route); speaker_private.py route; "
                           "agent_chat.py:170-171 may_use")
_PRESENCE_HINT = cell("only a hint", "Not shown as such. But an agent asking the speaker to say something private for you is "
                                     "told you are not home while your phone is away, and at the speaker an answer leaves out "
                                     "private details then.",
                      "speaker_say.py:270-276 (PRIVATE_TELL); voice_converse.py:986-991 and presence.py:104-106 "
                      "(rule: no private details while the speaker's phone is away)")
_SIGNIN_NOT = cell(NO, "Your sign-in email stays hidden, and nobody but whoever manages Logos removes or moves you.",
                   "people_api.py:226-248 handle_names (username and name only), 441-444 (the email: the `people` "
                   "capability), 577-591 (remove, restore: `people`); households_api.py:367-370 (moving: `households`)")
_NAME_ONLY = cell("your name", "Your name, to label your calendar and to know who is speaking; never your sign-in email or when "
                               "you last signed in.",
                  "calendar_host.py:593-596 person_label (your calendar's label); household_agents.py:45, 63 (Home's "
                  "owners and calendar labels); agent_runtime.py (no email enters a sandbox)")

ROWS: List[Dict[str, Any]] = [
    {"id": "chats", "title": "Chats with your agent", "cells": {
        "household": cell(NO, "Only you see your conversations. In an agent you share, everyone who uses it sees its shared "
                              "room and its scheduled messages.",
                          "dashboard_api.py:69-92 visible_conversation (a web chat is only the person who had it); "
                          "http_api.py _handle_chat_cancel (the run's starter, and may_use); household_agents.py:55-57 (the "
                          "shared room has everyone the agent serves)"),
        "agents": _NOT_AGENTS_CHATS, "home": _NOT_HOME_CHATS, "hh_admin": _CHATS_NO_ADMIN, "logos": _CHATS_NO_ADMIN}},
    {"id": "brain", "title": "Your agent’s notes and files", "cells": {
        "household": cell(NO, "Your agent’s brain and files open only for the people who use your agent.",
                          "dashboard_api.py:1222 (_brain → _agent_or_404); vault_files.py:13-14, 440-442"),
        "agents": _NOT_BRAIN, "home": _NOT_BRAIN, "hh_admin": _BRAIN_NO_ADMIN, "logos": _BRAIN_NO_ADMIN}},
    {"id": "email", "title": "Email", "absent": "no_mailbox", "absent_say": "No mailbox connected", "cells": {
        "household": cell(NO, "Settings › Email shows each person only their own mailboxes; no page reads email.",
                          "mail_connect.py:249, 303, 349, 382, 396, 416 (always the signed-in person)"),
        "agents": cell(NO, "Agents of people in your household never get your email: only your own agent reads it.",
                       "mail_host.py:55-57 (one agent, its own person); mail_service.py:1-4 (agents only, their own person)"),
        "home": cell(NO, "{home} never reads your email.", "mail_host.py:50-64, mail_service.py:831-834"),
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
        "home": cell("read in full", "{home} reads your own calendar in full (titles, places and notes), in a chat of your "
                                     "household’s people alone; it never changes it.",
                     "calendar_host.py _calendars_for (the household agent's free_busy people go in read), may_see "
                     "(the same household only); calendar_service.py _full (never changed)"),
        "hh_admin": _OWN_CAL_AS_MEMBER, "logos": _OWN_CAL_LOGOS}},
    {"id": "private_cals", "title": "Calendars you add", "cells": {
        "household": cell("only if shared", "A calendar you add on the Calendar screen is yours alone until you share it, and "
                                            "then only with the people you pick: they see it and change its events. Only you "
                                            "rename it or change who has access.",
                          "calendar_host.py:419-450 extra_calendars / shared_extras; 234-241 (never linked into anyone "
                          "else's phone); home.py:417-418 (only you rename it or change who has access)"),
        "agents": cell("only if shared", "Only if you shared that calendar with the person “and their agent”.",
                       "calendar_host.py:479-486, 437-442"),
        "home": cell(NO, "{home} never sees the calendars you add, not even busy times.",
                     "calendar_host.py _calendars_for (a household agent is given no event type)"),
        "hh_admin": _CALS_IF_SHARED, "logos": _CALS_IF_SHARED}},
    {"id": "shared_cals", "title": "Household and Other calendars", "cells": {
        "household": cell("see and change", "Everyone in your household sees and changes the Household and Other calendars.",
                          "calendar_host.py:351-355, 469-471, 616, 637 (every member's keys and agents)"),
        "agents": cell("change with OK", "Their agents see them; changing an event someone else added needs that person’s OK.",
                       "calendar_host.py:469-471; calendar_service.py:238-246, 1143-1160"),
        "home": cell("in full", "{home} sees the Household and Other calendars in full.", "calendar_host.py:351-355, 616"),
        "hh_admin": _SHARED_CALS_MEMBER, "logos": _SHARED_CALS_LOGOS}},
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
        "hh_admin": _NOT_LISTS_ADMIN, "logos": _NOT_LISTS_ADMIN}},
    {"id": "voice_print", "title": "Voice print", "absent": "no_voice", "absent_say": "No voice print", "cells": {
        "household": cell("name and state", "Your household sees whether your voice print is learning or on: its name and state "
                                            "only, no numbers, no recordings. People in other households do not see it.",
                          "voice_id.py _people_seen, handle_people"),
        "agents": cell(NO, "Never your voice print. Once your voice is recognised, another person’s agent you wake is "
                           "refused before it is reached, so it is not told who you are.",
                       "voice_id.py:254-272 refusal (\"Sorry …, I only answer …\"); voice_converse.py:918-921"),
        "home": cell("your name if it’s you", "Never the print itself: when it recognises your voice, {home} is told your name "
                                              "with what you said.",
                     "voice_id.py:212-238 (says, tagged: \"[Speaker: name]\"); voice_converse.py:990-994"),
        "hh_admin": _VOICE_FIGURES, "logos": _VOICE_FIGURES}},
    {"id": "recordings", "title": "Voice recordings", "cells": {
        "household": _RECORDINGS, "agents": _RECORDINGS, "home": _RECORDINGS, "hh_admin": _RECORDINGS_ADMIN, "logos": _RECORDINGS_ADMIN}},
    {"id": "speaker", "title": "What you say at the speaker", "cells": {
        "household": cell("what you ask {home}", "What you ask {home} at the speaker (your words and its full answer, with your name "
                                               "when your voice is recognised) goes in {home}’s chat, which everyone in your "
                                               "household reads. Once the speaker knows your voice, your private requests "
                                               "(your email, reminders, energy budget, a private calendar) go to your own "
                                               "chat with {home} instead, unless you switch that off in Settings › Speaker. "
                                               "What you ask your own agent there goes in your own chat with it.",
                          "infra/agent-plugins/logos-speaker-chat/__init__.py:1-19, ask_route; speaker_private.py route; "
                          "speaker_privacy.py Watch.personal; household_agents.py:55-57 (Home's room has everyone in the "
                          "household); people.py:182-183 (a personal agent's room: only its person)"),
        "agents": cell("only if you call it", "Another person’s agent hears you only when you wake it by its name. Once your "
                                              "voice is recognised it refuses you before the agent is reached; while its "
                                              "person’s voice print is still learning, it gets your words without your name.",
                       "voice_id.py:254-272 refusal; voice_converse.py:736-737 (the agent called answers), 918-921"),
        "home": cell("what you ask it", "What you ask {home} at the speaker, and its answer, go in {home}’s chat with your "
                                        "household, or your private requests in your own chat with it.",
                     "infra/agent-plugins/logos-speaker-chat/__init__.py:1-19; speaker_private.py"),
        "hh_admin": _SPEAKER_HOME_USERS, "logos": _SPEAKER_HOME_USERS}},
    {"id": "advisor", "title": "Claude Advisor", "absent": "advisor_off", "absent_say": "Off for you", "cells": {
        "household": _ADVISOR_YOURS, "agents": _ADVISOR_YOURS,
        "home": cell(NO, "{home} never uses Claude Advisor, and your questions and its answers are yours alone.",
                     "advisor_host.py:51-53 (an agent opts in, never Home); dashboard_api.py:2039-2051"),
        "hh_admin": _ADVISOR_FIGURES, "logos": _ADVISOR_FIGURES}},
    {"id": "settings", "title": "Your agent’s settings", "cells": {
        "household": _SHARED_ONLY, "agents": _NO_PAGES, "home": _NO_PAGES, "hh_admin": _SETTINGS, "logos": _SETTINGS}},
    {"id": "permissions", "title": "What your agent may do", "cells": {
        "household": _SHARED_ONLY, "agents": _NO_PAGES, "home": _NO_PAGES, "hh_admin": _PERMISSIONS, "logos": _PERMISSIONS}},
    {"id": "activity", "title": "When your agent worked", "cells": {
        "household": _SHARED_ONLY, "agents": _NO_PAGES, "home": _NO_PAGES, "hh_admin": _ACTIVITY,
        "logos": cell("times, not words", "The Activity timeline shows them each run’s time, length and outcome and how many "
                                          "messages a day, without your routines’ names or links into your chats. With Settings "
                                          "› Metrics on, a monitoring tool gets how often each agent’s scheduled jobs ran; your "
                                          "own routines are labelled by a code, not their names.",
                      "dashboard_api.py:914, 940-942; run_timeline.py:332-346, 356-358; metrics.py:302-327 (an admin "
                      "switches it on and has the token), job_label 133-141", "metrics")}},
    {"id": "sites", "title": "Sites your agents may reach", "cells": {
        "household": _SHARED_ONLY, "agents": _NO_PAGES, "home": _NO_PAGES, "hh_admin": _SITES, "logos": _SITES}},
    {"id": "skills", "title": "Your agent’s skills", "cells": {
        "household": cell("only ones you share", "A skill itself opens only for your agent’s own people. One you put in "
                                                 "the shared library, with Share, everyone in your household can read; "
                                                 "other households do not see it.",
                          "skills_library.py:849-860 (the text: 404 unless readable, the agent's own people), 711-745 "
                          "Scope and 926-936 (a shared skill: its household's people only)"),
        "agents": cell("only ones you share", "Your household’s other agents search and take only skills a person shared "
                                             "to its library, after its privacy filter, never your agent’s own; other "
                                             "households’ agents never find them.",
                       "skills_library.py:967-1010 (search and take: the shared library only, the agent's household's: "
                       "Scope), 17-25 (shared only with Share, after a privacy filter)"),
        "home": cell("only ones you share", "Like any agent, {home} finds only skills a person shared to the library.",
                     "skills_library.py:795-845; permissions.py _skills_take 1275-1294"), "hh_admin": _SKILLS, "logos": _SKILLS}},
    {"id": "energy", "title": "Energy budget", "cells": {
        "household": _ENERGY_ADDER,
        "agents": cell("counts only", "The agents of the people in your household see your own calendar, so they get your "
                                      "energy budget’s counts without event names.",
                       "calendar_service.py:1966-1971 _seen_people, 2112-2164 energy_load (titles only for its own "
                       "person, 2156-2161; off: only that it is off, 2134-2137)"),
        "home": cell("counts only", "{home} gets your energy budget’s counts (outings this week, rest days, free evenings) "
                                    "without event names.",
                     "calendar_service.py _seen_people 1857-1862, energy 2003-2051, titles only to your own agent 2052-2056"),
        "hh_admin": _ENERGY_ADDER, "logos": _ENERGY_ADDER}},
    {"id": "people_page", "title": "Your name and Household page", "cells": {
        "household": cell("your name", "Your household sees your name and sign-in name, to add you to a group chat. Which "
                                       "agents you use is on the Household page, which only your household’s admin and "
                                       "whoever manages Logos open.",
                          "people_api.py:226 handle_names (your household's people only, everyone when there are no "
                          "households; username and name, nothing else); auth/rbac.py ADMIN people_view"),
        "agents": _NAME_ONLY, "home": _NAME_ONLY, "hh_admin": _PEOPLE_PAGE, "logos": _PEOPLE_PAGE}},
    {"id": "signin", "title": "Sign-in and household", "cells": {
        "household": _SIGNIN_NOT, "agents": _NO_PAGES, "home": _NO_PAGES,
        "hh_admin": cell(NO, "Only whoever manages Logos sees your sign-in email and invites, removes or moves people, and "
                             "only they can reset your password. Nobody sets your password or signs in as you.",
                         "auth/rbac.py ADMIN: people, households and password_reset are Logos's scope; auth/handlers.py "
                         "handle_users_patch is not registered (http_api.py: only /users/me and POST /users)"),
        "logos": cell("sign-in email", "Your sign-in email; they invite, remove and move people. Removing someone stops their "
                                       "agent and keeps a copy of it for 30 days, then deletes it. No page sets your password "
                                       "or signs in as you.",
                      "people_api.py register (invite, set up, remove, restore: `people`), handle_person (your sign-in "
                      "email); households_api.py handle_move (who is in which household); auth/handlers.py "
                      "handle_users_patch is not registered (http_api.py)", "people")}},
    # 4 Dec: People › a person: their role, and a password reset (gateway/people_api.py, docs/people.md).
    {"id": "role", "title": "Your role", "cells": {
        "household": cell(NO, "The others in your household cannot change your role.",
                          "auth/rbac.py ADMIN roles (logos), household_admins (household admins only)"),
        "agents": _NO_PAGES, "home": _NO_PAGES,
        "hh_admin": cell("household admin", "Your household’s admin can make you its household admin too, or no longer. Never a "
                                            "Logos admin. You are told who did it.",
                         "people_api.py handle_household_admin (the route checks household_admins for your household, "
                         "_person_household); account_notices.py tell", "household_admins"),
        "logos": cell("any role", "Whoever manages Logos can make you a Logos admin or an ordinary member (never the last "
                                  "one), and your household’s admin. You are told who did it.",
                      "people_api.py handle_role (the last Logos admin stays one), handle_household_admin; "
                      "account_notices.py tell", "roles")}},
    {"id": "password", "title": "Your password", "cells": {
        "household": cell(NO, "Nobody in your household can see or change your password.",
                          "auth/password.py (only a hash is kept); auth/rbac.py ADMIN password_reset (logos)"),
        "agents": _NO_PAGES, "home": _NO_PAGES,
        "hh_admin": cell(NO, "Your household’s admin cannot reset your password.",
                         "auth/rbac.py ADMIN password_reset is Logos's scope; people_api.py register"),
        "logos": cell("reset link", "Whoever manages Logos can reset it: your old password stops working, you are signed out "
                                    "everywhere and told who did it, and they get a one-time link for you to choose a new one. "
                                    "They never see your password, but whoever opens that link sets it, so it should reach "
                                    "you alone.",
                      "people_api.py handle_password_reset (end_sessions, a password nobody knows, the link's hash only), "
                      "handle_reset_accept; account_notices.py tell", "password_reset")}},
    {"id": "presence", "title": "Whether you’re home", "cells": {
        "household": _PRESENCE, "agents": _PRESENCE_HINT, "home": _PRESENCE_HINT, "hh_admin": _PRESENCE, "logos": _PRESENCE}},
]

# The cells a setting decides (4 Dec, later): gateway/visibility_live.py works them out for the signed-in person by calling
# the functions that enforce them (calendar_host.calendars_for and editor_calendars, mail_host.service_config,
# house_host.list_owner, agent_chat.may_use, advisor_host, the permissions tables, the households), and they replace the
# general sentence above, marked "from your current settings". The cell here is what the page says when the
# configuration cannot be read just now. Every other cell is fixed by the code it cites.
CONFIG_CELLS: Dict[str, List[str]] = {
    "chats": ["household"], "brain": ["household"], "settings": ["household"], "permissions": ["household"],
    "activity": ["household"], "sites": ["household"], "skills": ["household"],
    "email": ["agents"], "lists": ["agents"],
    "calendar": ["household", "agents", "home", "hh_admin", "logos"],
    "private_cals": ["household", "agents", "home", "hh_admin", "logos"],
    "shared_cals": ["household", "agents", "home", "hh_admin", "logos"],
    "speaker": ["household", "home", "hh_admin", "logos"], "advisor": ["hh_admin", "logos"],
    "energy": ["household", "agents", "home", "hh_admin", "logos"],
}

# Capabilities that never touch another person's data (the install, its servers, shared settings). Every other
# capability in the registry must be named by an admin cell of ROWS (tests/unit/test_visibility_api.py).
NOT_ABOUT_YOU = {
    "updates": "Logos itself", "updates_back": "Logos itself (an earlier version, the update's log)", "households": "in the sign-in row (moving you)",
    "models": "the model server; spend per agent, not what was said", "outlook_app": "one app for everyone's Outlook", "shopify": "the household's shop search key",
    "widgets_admin": "the household's servers and cameras", "whats_new_details": "release notes",
    "voice_timings": "how long each step took, no words", "speaker_button": "the shared speaker",
    "house_switches": "the home's switches and plugs", "health": "the server's checks, nobody's things",
    "skills_unshare_any": "the shared library", "skills_wanted": "what the agents said they had no skill for", "skills_store_add": "skills added from the skill store", "homelab_approve": "the household agent's homelab requests", "home_connectors": "the household's home connectors",
    "household_routines": "the household agent's routines, which its people share",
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


# The household agent is called by its own name (4 Dec: renamed in Agents › Settings, e.g. "Nova"): the words above say
# ``{home}`` where they name it, and the page gets them with its display name in place (gateway/visibility_api.py, at
# each request, so a rename shows at once). ``{home}`` never means the Home screen: that one is written "Home".
HOME = "{home}"
NO_HOME_NAME = "the household agent"


def _named(text: Any, name: str) -> Any:
    if not isinstance(text, str) or HOME not in text:
        return text
    out = text.replace(HOME, name)
    return out[:1].upper() + out[1:] if text.startswith(HOME) else out


def named(columns: List[Dict[str, str]], rows: List[Dict[str, Any]], name: str = "") -> Dict[str, Any]:
    """COLUMNS and the page's rows with ``{home}`` replaced by the household agent's name (``name``; "" or None: none
    is known, so "the household agent")."""
    name = " ".join(str(name or "").split()) or NO_HOME_NAME
    cols = []
    for c in columns:
        c = {k: _named(v, name) for k, v in c.items()}
        if c.get("id") == "home" and "household" in name.lower():
            c["who"] = NO_HOME_NAME                   # not "Household agent, the household agent"
        cols.append(c)
    out_rows = [{**r, "cells": {col: {k: _named(v, name) for k, v in cell.items()} for col, cell in r["cells"].items()}}
                for r in rows]
    return {"columns": cols, "rows": out_rows}
