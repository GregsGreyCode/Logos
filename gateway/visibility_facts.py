"""What whoever manages Logos can and cannot do about another person, in the app (Settings › Who can see what,
gateway/visibility_api.py, gateway/ui/who-sees-what.js). Each line is backed by the code: file:line beside it.

Each "can" line names the admin capability it comes from (gateway/auth/rbac.py ``ADMIN``); the page shows a line only
while the registry still has that capability, and tests/unit/test_visibility_api.py fails when the registry gains a
capability that touches another person and this table neither says it nor sets it aside in ``NOT_ABOUT_YOU``.
Standard library only: the screen checks' fake server reads it too. A line's capability has a scope in the registry
(docs/roles.md): ``household`` lines are what your household's admin can do too (as well as whoever manages Logos);
``logos`` lines whoever manages Logos alone. The page groups them so (gateway/ui/who-sees-what.js).
"""

from typing import Dict, List

ADMIN_CAN: List[Dict[str, str]] = [
    # agents_all — agent_settings_api.py:72 (may_use … or is_admin agents_all); settings_view returns the soul, its
    # history and the changes (330); may_power (651): stop and start. Every save and stop/start: tell_people (469) →
    # agent_settings.py:255 log_change (who, when, which kinds) and permission_notices.py:107 agent_change (each of its
    # people but whoever did it).
    {"id": "settings", "capability": "agents_all", "title": "Your agent’s settings",
     "short": "Open and change them, its instructions too, and stop or start it",
     "more": "Your agent’s settings page is open to them as it is to you: its name, model and instructions. You are "
             "told when someone else changes it, stops it or starts it (what kind of change, not the words), and its "
             "settings page lists who changed what, and when."},
    # permissions_edit — permissions.py:1902-1904 (PUT: require_admin); 1499 _options and 1704: never above what its
    # definition gives; 1938-1945 and permission_notices.py:1-11: the agent's people are told, once a save.
    {"id": "permissions", "capability": "permissions_edit", "title": "What your agent may do",
     "short": "Lower it (calendar, email drafts, lights …), never above its setup",
     "more": "Settings › Permissions: they can take an ability away or give it back, never more than the agent was set up "
             "with. You get a notification saying who changed what."},
    # voice_tuning — voice_id.py handle_people: an admin also gets counts (samples, days, hits), "no voices";
    # voiceprint.py keeps embeddings, never audio (voice_id.py:28-29).
    {"id": "voice", "capability": "voice_tuning", "title": "Your voice print",
     "short": "How far along it is, as numbers; never your recordings",
     "more": "How many commands and days it has learned from. A voice print keeps no audio."},
    # sites_all — network_api.py:187-195 (every agent's sites), 234 (an admin may take one away); adding one or answering
    # a question: the agent's own people only (network_approvals.py:571, 606, 476, 504).
    {"id": "sites", "capability": "sites_all", "title": "Sites your agents may reach", "short": "See them, and take one away",
     "more": "Only your agent’s own people can allow a new site."},
    # permissions_edit — permissions.py:1649 (an admin sees every agent of the household), 276-277 and the drafts cell
    # below it: mailboxes counted and drafts switched on; never an address.
    {"id": "mail_count", "capability": "permissions_edit", "title": "That your email is connected",
     "short": "How many mailboxes, not their addresses or your mail",
     "more": "Settings › Permissions counts the mailboxes and those that may save drafts."},
    # agents_all — dashboard_api.py:914 (the timeline: every agent), 940-942 (messages a day); run_timeline.py:332-346
    # (runs, lengths, outcomes; not your routines' or tools' names, no links into chats).
    {"id": "activity", "capability": "agents_all", "title": "When your agent worked",
     "short": "Its runs and how many messages a day, not what was said",
     "more": "The Activity timeline shows them each run’s time, length and outcome, without your routines’ names or links "
             "into your chats."},
    # agents_all — skills_library.py:587-591 (every agent's skills: name and description, 119: 300 characters), 676-677
    # (the text: 404 unless readable, the agent's own people).
    {"id": "skills", "capability": "agents_all", "title": "Your agent’s skills",
     "short": "Their names and short descriptions, not the skills themselves",
     "more": "A skill itself opens only for the agent’s own people."},
    # metrics — metrics.py:302-327 (an admin switches it on and has the token); job_label (133-141): a routine someone
    # asked for is "routine-<8 hex>", only Logos's own jobs by name (dashboard_api.py MANAGED), as run_timeline.py:356-358.
    {"id": "metrics", "capability": "metrics", "title": "Scheduled jobs, with Metrics on", "short": "How often they ran, not what your routines are",
     "more": "Settings › Metrics gives a monitoring tool numbers about each agent: how often its scheduled jobs ran. "
             "Your own routines are labelled by a code, not their names."},
    # advisor_budgets — dashboard_api.py:2054-2068 handle_advisor: ?person= for an admin gets advisor_figures only
    # (2039-2051: budget, counts, cost, budget asks; no question, answer or note); the "everyone" budgets
    # (advisor_service.py:737: figures and asks). Approving stays the person's own (dashboard_api.py:2088).
    {"id": "advisor", "capability": "advisor_budgets", "when": "advisor", "title": "Your Claude Advisor spending",
     "short": "What it cost and how many questions, not the questions or answers",
     "more": "The Advisor page shows them your budget and spending, and lets them raise or reset it. Your questions and "
             "Claude’s answers are yours alone, and only you approve what is sent."},
    # people_view — people_api.py:167-172 handle_people (the household's people and agents) and 413 handle_person
    # (215 _person_household): your name, the agents you use, when you last signed in, and your page's who-can-see-what.
    # Plain members do not open People (4 Dec); the sign-in email and setup steps are "people" (whoever manages Logos).
    {"id": "people_page", "capability": "people_view", "title": "Your page on People",
     "short": "Your name, the agents you use and when you last signed in",
     "more": "Not your sign-in email, and nothing of what you say to your agents."},
    # people, households — people_api.py:515-522 (invite, set up, remove, restore), 373-376 (your sign-in email);
    # households_api.py:312-319 (who is in which household).
    {"id": "people", "capability": "people", "title": "Your sign-in and household",
     "short": "Your sign-in email; they invite, remove and move people",
     "more": "Removing someone stops their agent and keeps a copy of it for 30 days, then deletes it."},
]

# Capabilities that never touch another person's data (the install, its servers, shared settings). Every other
# capability in the registry must be one of ADMIN_CAN's (tests/unit/test_visibility_api.py).
NOT_ABOUT_YOU = {
    "updates": "Logos itself", "setup_wipe": "the install", "households": "in the people line above (moving you)",
    "models": "the model server; spend per agent, not what was said", "outlook_app": "one app for everyone's Outlook",
    "widgets_admin": "the household's servers and cameras", "whats_new_details": "release notes",
    "voice_timings": "how long each step took, no words", "speaker_button": "the shared speaker",
    "skills_unshare_any": "the shared library", "homelab_approve": "the household agent's homelab requests",
}

ADMIN_CANNOT: List[Dict[str, str]] = [
    # agent_chat.py:170-171 may_use (no admin case); dashboard_api.py:95-113 (_visible_agents, _agent_or_404),
    # 69-92 visible_conversation (a web chat is only the person who had it); http_api.py (POST /chat: may_use;
    # POST /chat/{id}/cancel, _handle_chat_cancel: only the person who started that reply, and may_use).
    {"id": "chats", "title": "Your chats with your agent", "short": "Chats go by who uses the agent: no exception for them",
     "more": "In an agent you share, each person sees only their own conversations."},
    # dashboard_api.py:1222 (_brain → _agent_or_404); vault_files.py:13-14, 440-442.
    {"id": "brain", "title": "Your agent’s notes and files", "short": "Its brain and files: only the people who use it",
     "more": "The same rule as chats."},
    # mail_connect.py:249, 303, 349, 382, 396, 416 (always the signed-in person); mail_service.py:1-4 (agents only, their
    # own person).
    {"id": "mail", "title": "Your email", "short": "No page reads email; only your own agent reads yours",
     "more": "Settings › Email shows each person only their own mailboxes."},
    # calendar_host.py:609-644 (reader and editor keys: the household's calendars and what was shared with them);
    # home.py:56-162, dashboard_api.py:2421-2452 (each person's own key); no admin case in calendar_service.py.
    {"id": "calendars", "title": "Your private calendars", "short": "Unless you shared one with them",
     "more": "Your own calendar they see like everyone else in your household (below)."},
    # voice_learn.py:697-703 (kept clips only for the signed-in person); voice_id.py:28-29 (a print keeps no audio).
    {"id": "recordings", "title": "Your voice recordings", "short": "The few clips kept to improve hearing are yours alone"},
    # auth/handlers.py:389 handle_users_patch is not registered (http_api.py:636-642: only /users/me and POST /users).
    {"id": "password", "title": "Your password", "short": "No page sets it or signs in as you"},
]
