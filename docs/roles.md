# Roles and admin capabilities

Logos has two admin roles, and everyone else is a member:

- **Whoever manages Logos** (the *Logos admin*: the `admin` role). Runs the whole install: models,
  people, households, going back a version. They are also the household admin of every household, without being listed as one.
- **Your household's admin** (a *household admin*). Manages one household: its agents, what they may do,
  its speaker. Any household's admin can also install a Logos update. A Logos admin makes a member of a household its household admin
  on that person's page (Household › the person); a household admin can make another
  person of their own household one there too. Whoever manages Logos makes someone a Logos admin, or an
  ordinary member again, on their page in People (never the last Logos admin; docs/people.md). A household can have none, one or several; a household
  with none is managed by whoever manages Logos, as before.
- **A member** (the `user` role, and no household admin): their own agents and settings.

What an admin may do that a member may not is a list of named *admin capabilities*, kept in one place:
`ADMIN` in `gateway/auth/rbac.py`. Every check goes through it:

- `rbac.is_admin(user, "capability", household=<id>)` where a page shows an admin more (a reduced view for
  everyone else). `household` is the household of the agent, person or thing being acted on, worked out on the
  server (never what the browser sent alone). Without it, only whoever manages Logos passes.
- `@rbac.require_admin("capability")` on a handler (or around it where its routes are registered) where a
  member is refused outright. The refusal keeps the status and body that page always gave (403, or 404 where
  the page pretends there is nothing there). For a household capability, `household=<function of the request>`
  makes the decorator check that household; without it the decorator lets through anyone who is a household
  admin somewhere, and the handler checks the household it acts on (`PUT /api/v2/permissions` does).

`GET /api/v2/me` returns `admin_capabilities` (every one for whoever manages Logos, none for anyone else),
`logos_admin` (true or false), `household_admin` (`[{id, name}]`: the households this person is a household
admin of) and `household_capabilities` (`{household id: [capability, ...]}`). The dashboard asks `isAdmin()`
("manages Logos") and `can("capability", household)` (`gateway/ui/util.js`) instead of reading the role; the
pages mostly show what the server says each person may do on that page (`admin`, `can_change`, `can_power`).

## Scope

Each capability is tagged with where it applies:

- **logos**: the whole install: models, metrics, the servers widgets, people and households, going back a version.
  Whoever manages Logos only. A household admin is refused every one of them.
- **admins**: something for the whole install that any admin may do: whoever manages Logos, and a household admin
  of any household on it. Two capabilities: `shopify` (the table below), and `updates`: see what is new in Settings › Updates, press
  *Update now*, follow the steps and see the result, and be reminded when an update is ready. An update restarts
  agents in every household (the page says which, and for how long, before the button is pressed); who pressed it
  is kept with the update ("Started by"). A household admin does not get *Go back*, nor the update's log (it names
  paths and services), nor the text of an error: those are `updates_back`, a logos capability. `GET /api/v2/me`
  lists the admins capabilities with each household in `household_capabilities`.
- **household**: something done for one household's people and agents: permissions, the speaker button,
  voice tuning, every agent's pages. Whoever manages Logos, for every household; a household admin, for
  their own household only.

| | Whoever manages Logos | Household admin of A | Member |
|---|---|---|---|
| logos capabilities | yes | no | no |
| admins capabilities (`updates`) | yes | yes | no |
| household capabilities, on household A's agents and people | yes | yes | no |
| household capabilities, on household B's | yes | no | no |
| on an agent of no household, or of people in different households | yes | no | no |

### Examples

- Sam is the household admin of The Rivers. In Settings › Permissions he sees The Rivers only (the household
  picker lists the households he is in or manages that have agents), every agent of The Rivers, and lowers what Tom's agent may
  do. He cannot open Ann's agent in the first household: it is "not found" for him, as for any member.
- Sam cannot change the speaker's button nor reset its wake words: the speaker belongs to the first household
  (by default; see docs/households.md › The speaker's household). Were it given to The Rivers, he could do both.
- Sam opens the Household screen and sees The Rivers' people and agents only, and their pages (not Ann's: "forbidden").
  A plain member such as Tom does not open People at all.
- Sam can make Tom a household admin of The Rivers from Tom's page in People (`household_admins`), or stop being one
  himself; not Ann (the first household). He cannot invite or remove anyone, create a household, make anyone a Logos
  admin or reset a password: those are logos capabilities (`people`, `households`, `roles`, `password_reset`). Inviting and removing people in one's own household is a possible
  next step, not done: it touches sign-in accounts, which are for the whole install.
- In The Rivers' chat household admins have power level 50, the household agent 100 (docs/matrix-chat.md). Membership
  follows the household, so Logos offers no Remove there; an admin cannot remove the agent or change the room.
- Whoever manages Logos has every capability everywhere, as before household admins existed.

## The household of each check

| Capability | Where | The household checked |
|---|---|---|
| `permissions_edit` | `permissions.py` view, change | The household shown (`?household=` / the body's `household`), only if it is one the person is in or manages; each changed agent must be one of that household's (worked out from its definition and the households file). |
| `speaker_button` | `speaker_button.py` | The household the speaker belongs to (`speaker_button.speaker_household`: `LOGOS_SPEAKER_HOUSEHOLD` or `"speaker"` in the households file, else its agent's: the first). Another household's people and admins are refused. |
| `house_switches` | `house_switches_api.py` | The signed-in person's own household, which must have Home Assistant (whoever manages Logos and is in none: the first). The list itself is one for the machine's Home Assistant. |
| `voice_tuning` | `voice_learn.py`, `voice_id.py` | Wake word tuning and its reset: the household the speaker belongs to (as `speaker_button`). Each person's voice-print progress: that person's household (whoever manages Logos sees everyone, with each one's household named). |
| `skills_unshare_any` | `skills_library.py` | The household the skill was shared in (each household has its own library); for one with no household recorded, its sharer's. |
| `skills_wanted` | `skills_wanted.py` | The household of the agent that said what it was missing. |
| `skills_store_add` | `skills_store.py` | The household of the person adding: the skill goes into that household's library. |
| `agents_all` | `agent_settings_api.py`, `dashboard_api.py` (timeline, what failed and why, can_power), `http_api.py` (chat), `skills_library.py`, `house_rules_api.py` | The household in the route for its house rules. Otherwise the agent's household: a household agent's own; a person's agent's owners' when they are all in one household; none otherwise. |
| `household_routines` | `dashboard_api.py` (`may_change_routines`), `routines_api.py` | The household agent's household (`households_api.agent_household`). Any other agent's routines are its own people's, as before. |
| `home_connectors` | `home_connectors.py` | The household named in `?household=` (the first when none is named; one that is not there refuses everyone but whoever manages Logos). Taking a space away: the household of the agent named. `PUT …/more/{id}` from a household admin may carry only `access`. |
| `sites_all` | `network_api.py` | The agent's household, as above. |
| `advisor_budgets` | `dashboard_api.py` | The household of the person whose log or budget it is (a household admin's own budget included). The advisor service takes the change from the dashboard with who made it and what was checked (docs/advisor.md). |
| `household_admins` | `people_api.py` | The household of the person made (or no longer) its admin (`_person_household`, by the route). |
| `people_view` | `people_api.py` | The list: the people of the households the person manages, and those households' agents (in the handler). A person's page: that person's household (`_person_household`). |

`gateway/households.py` (`agent_household`, `Where`) works these out; `households_api.where_for(app, user)` loads
them only for a household admin (whoever manages Logos needs no household, and a member is refused whatever it is).

## Data and migration

The household admins are stored with each household in `households.json` (`"admins": ["sam"]`, see
`gateway/households.py`). Nothing changes for an install from before: no household lists admins, so every
household admin check is false for everyone but whoever manages Logos, who keeps every capability. Only a
member of a household can be made its admin; moving them out of the household (or to no household) ends it.

## Yourself, or whoever manages Logos

Exporting an agent, and bringing an exported one into it ([agent-export.md](agent-export.md)), are what a
person may do for themselves and whoever manages Logos (`people`) for anyone: `/api/v2/people/{username}/exports…` and
`/api/v2/people/{username}/imports…`. Those routes are not behind `require_admin`, so they are not in the table below
(it lists routes that always refuse a member); the check is `_allowed` in `gateway/agent_export_api.py`, tested in
`tests/gateway/test_agent_export_api.py` and `tests/gateway/test_agent_import_api.py` (a household admin is refused).

Spotify ([music.md](music.md)): everyone connects and disconnects only their own account, and anyone of a
household who has connected chooses its music speaker (`/api/v2/spotify…`). Anyone signed in sets the app's Client ID
while none is set; only whoever manages Logos (`people`) puts in a different one, as that ends everyone's
connection (`PUT /api/v2/spotify/app`); the check is in `gateway/spotify_api.py`, tested in
`tests/gateway/test_spotify_api.py`.

## The capabilities

| Capability | Scope | What it allows | Routes that refuse a user | Checked in |
|---|---|---|---|---|
| `updates` | admins | See what is new, install Logos updates, follow one as it runs, and be reminded when one is ready. | `GET /api/v2/updates`<br>`POST /api/v2/updates` | `dashboard_api.py`, `updates.py` |
| `updates_back` | logos | Go back to an earlier version of Logos, and read an update's full log. | `GET /api/v2/updates/back` (and `POST /api/v2/updates` with `to`, `GET /api/v2/updates` leaves out `back` and `output`) | `updates.py` |
| `people` | logos | Invite, set up, remove and restore people; see invitations, sign-in emails and the people audit log. | `POST /api/v2/people`<br>`GET /api/v2/people/audit`<br>`POST /api/v2/people/{username}/invite`<br>`DELETE /api/v2/people/{username}/invite`<br>`POST /api/v2/people/{username}/setup`<br>`POST /api/v2/people/{username}/remove`<br>`POST /api/v2/people/{username}/restore`<br>`POST /users` | `http_api.py`, `people_api.py` |
| `households` | logos | Create, change and delete households, move people between them, set up a household agent, and make a member their household's admin. | `GET /api/v2/households`<br>`POST /api/v2/households`<br>`PUT /api/v2/households/people/{username}`<br>`PUT /api/v2/households/{hid}/admins/{username}`<br>`POST /api/v2/households/{hid}/agent`<br>`PATCH /api/v2/households/{hid}`<br>`DELETE /api/v2/households/{hid}` | `households_api.py` |
| `roles` | logos | Make someone a Logos admin (they manage Logos) or an ordinary member; never the last Logos admin an ordinary member. | `PUT /api/v2/people/{username}/role` | `people_api.py` |
| `password_reset` | logos | Make a one-time link for someone to choose a new password: their old one stops working, they are signed out everywhere, and they are told who did it. | `POST /api/v2/people/{username}/password-reset` | `people_api.py` |
| `metrics` | logos | Switch the Prometheus /metrics page on or off and make its token. | `GET /api/v2/metrics`<br>`PUT /api/v2/metrics` | `metrics.py` |
| `models` | logos | Reload or unload models on the model server, set its hardware, and see every agent's model spend and the power cost. | `POST /api/v2/models/local/{action}`<br>`GET /api/v2/models/local-cost`<br>`PUT /api/v2/models/local-cost` | `dashboard_api.py`, `local_cost.py` |
| `shopify` | admins | Connect the household's own Shopify key (Settings › Shopify) for finding things to buy. | `GET /api/v2/shopify`<br>`PUT /api/v2/shopify`<br>`POST /api/v2/shopify/test`<br>`DELETE /api/v2/shopify` | `shopify_settings.py` |
| `outlook_app` | logos | Register the Outlook app that everyone's Outlook mailbox connects through. | `PUT /api/v2/mail/outlook-app` | `mail_connect.py` |
| `widgets_admin` | logos | Set up Home widgets, and see the servers, Proxmox, backups, network and camera widgets and their problems. | `POST /api/v2/widgets/{kind}/test`<br>`PUT /api/v2/widgets/{kind}`<br>`DELETE /api/v2/widgets/{kind}`<br>`GET /api/v2/widgets/cameras/snapshot/{camera}` | `dashboard_api.py`, `widgets.py` |
| `whats_new_details` | logos | See the technical changes in What's new, not only the household ones. | – | `whats_new.py` |
| `voice_timings` | logos | See how long each step of a voice command took. | `GET /api/v2/voice/timings` | `voice_timing.py` |
| `household_admins` | household | Make a person of the household its household admin, or no longer, from their page in People. | `PUT /api/v2/people/{username}/household-admin` | `people_api.py` |
| `homelab_approve` | logos | Answer the household agents' homelab requests, and what an agent asks to change through a home connector (as one of their approvers), and see the week's answers. Set up, test and remove a household's home connectors: their addresses, keys and the Docmost spaces on offer. Whoever manages Logos only: a household admin never answers a homelab request. | `PUT /api/v2/homelab/connectors/{name}`<br>`POST /api/v2/homelab/connectors/{name}/test`<br>`DELETE /api/v2/homelab/connectors/{name}`<br>`POST /api/v2/homelab/more`<br>`POST /api/v2/homelab/more/{id}/test`<br>`DELETE /api/v2/homelab/more/{id}` | `homelab_gate.py`, `home_connectors.py` |
| `health` | logos | See Logos's health checks (backups, model server, disk, agents) in Settings › Health and run them again, and the nightly backup in Settings › Backups (and start it), with what of each agent it has. | `GET /api/v2/health`<br>`POST /api/v2/health/run`<br>`GET /api/v2/backups`<br>`GET /api/v2/backups/agents`<br>`POST /api/v2/backups/run` | `health.py`, `backups.py` |
| `permissions_edit` | household | Change what each agent of the household may do in Settings › Permissions. | `PUT /api/v2/permissions`, `POST /api/v2/permissions/restart`, `POST /api/v2/permissions/restart/cancel`, `POST /api/v2/permissions/discard` | `permissions.py` |
| `speaker_button` | household | Change what the house speaker's button does (the speaker's own household). | `PUT /api/v2/speaker/button` | `speaker_button.py` |
| `house_switches` | household | Choose which switches and plugs Logos may turn on and off. | `GET /api/v2/house/switches`<br>`PUT /api/v2/house/switches` | `house_switches_api.py` |
| `voice_tuning` | household | See the household's people's voice-print progress; tune or reset the speaker's wake words (the speaker's own household). | `POST /api/v2/voice-learn/wake/reset` | `voice_id.py`, `voice_learn.py` |
| `skills_unshare_any` | household | Take any skill shared in the household out of its skills library. | – | `skills_library.py` |
| `skills_wanted` | household | Set aside or close what the household's agents said they had no skill for (Skills › Wanted). | – | `skills_wanted.py` |
| `skills_store_add` | household | Add a skill from the skill store to the household's skills library (Skills › Store). | – | `skills_store.py` |
| `agents_all` | household | Open, change, stop and start every agent of the household, read their timelines and skills, chat with its private agents, read the rules they follow and write the household's house rules. | `GET /api/v2/households/{hid}/rules`<br>`PUT /api/v2/households/{hid}/rules` | `agent_settings_api.py`, `house_rules_api.py`, `dashboard_api.py`, `http_api.py`, `skills_library.py` |
| `household_routines` | household | Change the household agent's routines: switch them on or off, change their times and what they do, add and delete them. Its other people see them, read only. | – | `dashboard_api.py`, `routines_api.py` |
| `home_connectors` | household | See which home connectors a household has (never an address or a login) in Household › Home connectors, choose which of its agents use each MCP server, and take a Docmost space away from one of its agents. | `GET /api/v2/homelab/connectors`<br>`PUT /api/v2/homelab/more/{id}`<br>`DELETE /api/v2/homelab/spaces/{agent}/{space}` | `home_connectors.py` |
| `sites_all` | household | See and take back the websites every agent of the household was allowed. | – | `network_api.py` |
| `advisor_budgets` | household | See a household member's Claude Advisor spending (figures only, never questions or answers) and raise or reset their budget. | – | `dashboard_api.py` |
| `people_view` | household | Open the Household screen for the household: its people, the agents they use, and each one's page. | `GET /api/v2/people`<br>`GET /api/v2/people/{username}` | `people_api.py` |

## Keeping it watertight

`tests/gateway/test_admin_capabilities.py`:

- builds every route of the dashboard's server (`http_api.add_routes`), and checks that each route behind
  `require_admin` is listed in the registry and each listed route is behind it;
- calls each of them as an ordinary user and expects a refusal (401, 403 or 404);
- fails if any code outside `gateway/auth` compares a role with `"admin"` itself (or the UI outside
  `util.js` reads `role === 'admin'`);
- checks this page lists every capability with its scope;
- with two households (a household admin each, a member each, and whoever manages Logos in none): for every
  household check, a household admin of A is allowed on A's agent, person or setting and refused on B's, a
  member is refused, whoever manages Logos is allowed everywhere; every logos route refuses a household admin;
  an install from before household admins changes nothing;
- fails if a household capability is checked without `household=` (bar two "manages Logos" flags it lists).

A new admin-only page: add its capability (or its route to one) in `gateway/auth/rbac.py`, put
`@rbac.require_admin(...)` on the handler, and add the row here.
