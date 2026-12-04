# Roles and admin capabilities

Logos has two roles: **admin** (whoever manages Logos) and **user** (everyone else in the household).
What an admin may do that a user may not is a list of named *admin capabilities*, kept in one place:
`ADMIN` in `gateway/auth/rbac.py`. Every check goes through it:

- `rbac.is_admin(user, "capability")` where a page shows an admin more (a reduced view for everyone else);
- `@rbac.require_admin("capability")` on a handler (or around it where its routes are registered) where a
  user is refused outright. The refusal keeps the status and body that page always gave (403, or 404 where
  the page pretends there is nothing there).

`GET /api/v2/me` returns the signed-in person's `admin_capabilities`; the dashboard asks `isAdmin()` and
`can("capability")` (`gateway/ui/util.js`) instead of reading the role.

## Scope

Each capability is tagged with where it applies:

- **logos**: the whole install: updates, models, metrics, the servers widgets, people and households.
- **household**: something done for one household's people and agents: permissions, the speaker button,
  voice tuning, every agent's pages. Today only the admin has these too; the tag is there so a
  per-household admin can later be given them for their own household.

## The capabilities

| Capability | Scope | What it allows | Routes that refuse a user | Checked in |
|---|---|---|---|---|
| `updates` | logos | Install Logos updates, go back a version, and be reminded when one is ready. | `GET /api/v2/updates`<br>`GET /api/v2/updates/back`<br>`POST /api/v2/updates` | `dashboard_api.py`, `updates.py` |
| `setup_wipe` | logos | Wipe this Logos's setup and run it again. | `POST /api/setup/wipe` | `http_api.py` |
| `people` | logos | Invite, set up, remove and restore people; see invitations and the people audit log. | `POST /api/v2/people`<br>`GET /api/v2/people/audit`<br>`POST /api/v2/people/{username}/invite`<br>`DELETE /api/v2/people/{username}/invite`<br>`POST /api/v2/people/{username}/setup`<br>`POST /api/v2/people/{username}/remove`<br>`POST /api/v2/people/{username}/restore`<br>`POST /users` | `http_api.py`, `people_api.py` |
| `households` | logos | Create, change and delete households, move people between them, set up a household agent. | `GET /api/v2/households`<br>`POST /api/v2/households`<br>`PUT /api/v2/households/people/{username}`<br>`POST /api/v2/households/{hid}/agent`<br>`PATCH /api/v2/households/{hid}`<br>`DELETE /api/v2/households/{hid}` | `households_api.py` |
| `metrics` | logos | Switch the Prometheus /metrics page on or off and make its token. | `GET /api/v2/metrics`<br>`PUT /api/v2/metrics` | `metrics.py` |
| `models` | logos | Reload or unload models on the model server, set its hardware, and see every agent's model spend and the power cost. | `POST /api/v2/models/local/{action}`<br>`GET /api/v2/models/local-cost`<br>`PUT /api/v2/models/local-cost` | `dashboard_api.py`, `local_cost.py` |
| `outlook_app` | logos | Register the Outlook app that everyone's Outlook mailbox connects through. | `PUT /api/v2/mail/outlook-app` | `mail_connect.py` |
| `widgets_admin` | logos | Set up Home widgets, and see the servers, Proxmox, backups, network and camera widgets and their problems. | `POST /api/v2/widgets/{kind}/test`<br>`PUT /api/v2/widgets/{kind}`<br>`DELETE /api/v2/widgets/{kind}`<br>`GET /api/v2/widgets/cameras/snapshot/{camera}` | `dashboard_api.py`, `widgets.py` |
| `whats_new_details` | logos | See the technical changes in What's new, not only the household ones. | – | `whats_new.py` |
| `voice_timings` | logos | See how long each step of a voice command took. | `GET /api/v2/voice/timings` | `voice_timing.py` |
| `permissions_edit` | household | Change what each agent may do in Settings › Permissions, for every household. | `PUT /api/v2/permissions` | `permissions.py` |
| `speaker_button` | household | Change what the household speaker's button does. | `PUT /api/v2/speaker/button` | `speaker_button.py` |
| `voice_tuning` | household | See everyone's voice-print progress and tune or reset the wake words. | `POST /api/v2/voice-learn/wake/reset` | `voice_id.py`, `voice_learn.py` |
| `skills_unshare_any` | household | Take any skill out of the household's skills library. | – | `skills_library.py` |
| `agents_all` | household | Open, change, stop and start every agent, read every agent's timeline and skills, and chat with private agents. | – | `agent_settings_api.py`, `dashboard_api.py`, `http_api.py`, `skills_library.py` |
| `sites_all` | household | See and take back the websites every agent was allowed. | – | `network_api.py` |
| `advisor_budgets` | household | Read another person's Claude Advisor log and raise or reset their budget. | – | `dashboard_api.py` |
| `homelab_approve` | household | Answer the household agent's homelab requests (as one of their approvers) and see the week's answers. | – | `homelab_gate.py` |

## Keeping it watertight

`tests/gateway/test_admin_capabilities.py`:

- builds every route of the dashboard's server (`http_api.add_routes`), and checks that each route behind
  `require_admin` is listed in the registry and each listed route is behind it;
- calls each of them as an ordinary user and expects a refusal (401, 403 or 404);
- fails if any code outside `gateway/auth` compares a role with `"admin"` itself (or the UI outside
  `util.js` reads `role === 'admin'`);
- checks this page lists every capability with its scope.

A new admin-only page: add its capability (or its route to one) in `gateway/auth/rbac.py`, put
`@rbac.require_admin(...)` on the handler, and add the row here.
