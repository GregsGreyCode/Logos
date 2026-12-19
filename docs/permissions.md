# Permissions

**Settings › Permissions** shows, for every agent you may see, what it may read and do in each area of Logos.
It is worked out from the rules in force now. Whoever manages Logos, or a household admin for their own household
(`permissions_edit`), can lower a cell on the page. The service behind the cell then enforces the lower level: the
calendar, house or mail service, the web reader, the noticeboard, the alerts service, the advisor, or Logos itself.
The other cells are read only, and each says why.

Whoever manages Logos, and a household admin, open the page from the household's **Permissions** row on the
Household page (`#/settings/permissions?household=<id>`), and have no row for it in the Settings list. Everyone else
has the row in Settings. Settings search finds it for everyone.

- **Who sees what.** A person sees their own agents and the household agent. Whoever manages Logos sees
  every agent on the dashboard (one household at a time when there are several); a household admin sees
  their household's agents. This is the same `owners` rule the rest of the dashboard uses
  (`agent_chat.may_use`), with the admin's wider view, as on the Skills screen.
- **One table.** The page is one table. Rows are the areas (Email, Calendar, Lights & scenes, …), columns are the
  agents (as many as the household has, each with its name and colour dot), and each cell is one chip with the
  level in force, its name written in the chip. The levels are one ordered scale: No access is neutral grey, and
  Read, Suggest, Act and tell and Act are one blue that deepens at each step (no amber); the words are always
  written, and keep a contrast of at least 4.5:1 against the chip in both themes. On a desktop a chip is as wide as
  its words, with a common least width so the columns line up. Each overview chip is one line: the highest level
  of the area for that agent. Where an area's rules differ, a small quiet "…" follows the name, and the title and
  label say "Act and tell; some rules lower, down to No access". One legend line above the overview explains the
  mark ("Some rules in the area are lower."). Rows are one line high and even. A chip carries a clock when a change
  waits for the agent to restart. The overview has no told mark. The table has room at its left and right edges. On a phone a level's name wraps, and a grid of four or more agents scrolls inside its own box with the area names staying on the left; the page never scrolls sideways. Over the overview is one line, "You can lower some cells; a lock marks the fixed ones." for someone who may change it (a "Read only" line otherwise), with an ⓘ that opens what each level means (Act and tell: "It does it, then says what it did."; Act: "It does it on its own, without saying each time.") and what "…" means. An area's page has the line without the ⓘ. With two or more households offered the household picker sits under the line. An
  area that cannot be changed at all has a lock beside its name.
- **Households.** Whoever manages Logos manages every household on it. A household is offered only when it has
  an agent to show here (when none of the person's households has one, all of them are offered), and the picker at
  the top (one household's agents at a time) appears only when two or more are offered; the link keeps the choice
  (`#/settings/permissions?household=<id>`). A link naming a household the person may look at that has no agent
  shows the default one, with no error; a household they may not look at is refused. Who may look at a household
  is as in [roles.md](roles.md): the household's own page links here with its household, and a household admin is
  offered the households they are in or manage that have agents. Anyone else sees their own household's agents only.
- **An area's page.** An area's name opens `#/settings/permissions/<area id>`: the same table with a row for
  each rule of the area and a button in each cell. A chip is the level's name and nothing else: a qualifier
  ("its own person's only", "others' events: their OK") is muted small text beside the chip on a desktop (under it
  where the column is too narrow). On a phone it is not in the table: the chip has a small quiet "…" and the note is
  in the dialog. The note is in the cell's aria-label always. The breadcrumb reads Settings › Permissions › Email with
  Permissions a link back; on a phone the top bar's back arrow goes to Permissions. Unknown area ids go back to
  the overview.
- **A cell's dialog.** A cell opens a dialog (a sheet on a phone). Where the cell can be changed it is the form
  sheet below. Its title is the rule's name; the agent, with its colour dot, is a small line under it, with the cell's note, as it is, under that. The form
  lists the levels it may take, each with one short line, then one line saying "Applies at once." or that the agent
  needs a restart, with the longer explanation behind its ⓘ, and Save. Where the cell is fixed it shows the level,
  a lock and one line, "Not changeable here: <why>". Under either, a closed **Technical details** fold holds what
  is not for everyday reading: one line on how strongly it holds, one line for each part (its mark and a plain
  sentence) and anything not caught. "In force now" appears only where the level in force differs from the level set
  (a change waiting for a restart, or a cell lowered here). A second closed fold inside it, **Where it is
  enforced**, holds the services, files, sandbox rules and where the value is set. Nothing technical is visible
  until a fold is opened. There is no side panel on this page.
- **Phone.** The same table. The first column (areas, or rules) stays put and the agent columns scroll sideways
  inside the table when they do not fit; three agents fit at 412 px. The page itself never scrolls sideways.
- **Only told to the AI.** A rule that is only an instruction to the AI, not enforced by code, carries a
  small, muted speech-bubble mark inside the right edge of its cell on the area's page, and one line under that
  table says what the mark means ("Only an instruction to the AI: nothing checks it."). The overview has no such mark; its only
  legend is the "…" line. There is no filter. The other strengths (Locked, Checked, Setting) are
  named only behind Technical details.
- **Recent changes.** For whoever may change cells, once there is a change to show, one row under the table
  ("Recent changes", the count and when the latest was made) opens the list in a dialog.
- **How turns start.** For the same people, a row under the Recent changes row (directly under the table when there are no changes) opens `#/settings/permissions/origins`: for each agent, how many
  of its turns started each way (a person, the speaker, an accepted request, a routine, a timed job, an agent, not known) over the last
  7 days and 24 hours, why some starts were not known, how a person's message was matched to the turn, and which of Logos's own jobs ran
  ([turn-origin.md](turn-origin.md)). Counts only (`GET /api/v2/permissions/origins`: whoever manages Logos sees every
  agent, a household admin their household's); nothing on it changes anything.
- **Links.** A Settings search result, or a link to a cell
  (`#/settings/permissions?cell=calendar.own_write&agent=<name>`), opens the area's page and puts the focus on
  the cell.
- **Details.** A cell's dialog gives, in view: what the level allows in one sentence, why a fixed rule can never be
  raised, and whether it can be changed here or why not. Behind Technical details: how strongly it holds (each
  part of what it promises, with its own strength and what enforces it), anything the check does not catch,
  where it is enforced (the service or sandbox rule) and where the value comes from (the agent's definition
  key, a `.local.yaml` file, the agent's Settings page, the Routines page or the household's add-ons).

```
GET /api/v2/permissions[?household=<id>]
    {scale, agents: [{name, display_name, kind, yours}], areas: [{id, name, editable,
     abilities: [{id, name, cells: {agent: {level, allows, enforced, source, locked, lock_reason, note,
     unchosen?, strength, parts: [{what, strength, where}], gaps: [{what, strength, where}],
     edit?: {options, default, changed, applies} | {reason}}}}]}], strengths,
     admin, editable, household, households: [{id, name}] (those offered), changes: [{at, by, agent, cell, from, to}]}
    403 for a household the person may not see.
GET /api/v2/permissions/origins
    {kinds, agents: [{name, display_name, day: {kind: n}, week: {kind: n}, why: {word: n}, how: {word: n}, jobs: {name: n}, changed: n}],
     job_labels: {job: label}}
    403 for anyone who is not whoever manages Logos or a household admin; 503 `no_backend` without a sandbox backend.
PUT /api/v2/permissions     {household?, agent, cell, level} or {household?, changes: [{agent, cell, level}]}
    Whoever manages Logos, or an admin of that household (`permissions_edit`); 403 otherwise; with the CSRF check. 400 for a level above the cell's
    ceiling, a cell that is not editable, or an agent of another household. The new grid, with `done`
    (what changed, with `from`, for Undo) and `applied`. 502 when a service the change applies to (calendar, mail,
    house, web reader, noticeboard, alerts, advisor) could not take it: the table is put back as it was.
```

## The scale

| Level | Means |
| --- | --- |
| No access | It cannot see or do this. |
| Read | It can look, never change anything. |
| Suggest | It prepares; a person approves, or does it themselves. |
| Act and tell | It does it, then says what it did. |
| Act | It does it on its own, without saying each time. |

A **fixed rule** can never be raised by a setting, because the code refuses it whatever an agent's
definition says. The details say so, with the reason.

## How strongly each rule holds

A permission is only as real as what enforces it. Each cell has one of four strengths, hardest first:

| Strength | Mark | Means |
| --- | --- | --- |
| Locked | lock | Impossible: the sandbox's network rule (OpenShell policy, proven within `infra/agent-image/boundary.yaml`) or the code leaves no way to do anything else. |
| Checked | shield | A Logos service checks the agent's own token and refuses (calendar service, mail service, the house service's never-list, lists, noticeboard, ...). |
| Setting | gear | Holds only because of the agent's config (`agents/*.yaml`, its Settings page, the household's add-ons). A config edit changes it. |
| Told | speech bubble | Only an instruction to the model (souls, job and tool instructions, the speaker's spoken-answer rules). Nothing checks it. |

Many cells promise more than one thing. Calendar "Act and tell" is a Checked write (the calendar service
decides which calendars it may change) and a Told "says what it did afterwards". A cell has the strength
of its **weakest** promised part, and its details list every part with its own strength. What a check
does not catch is listed under "Not caught" (for example: at the speaker, private facts the AI already
remembers are not caught by the filter).

On an area's table only Told is marked (a speech bubble, named in the cell's label and tooltip and in the legend line
under the table); the four strengths are named in words behind Technical details, so nothing depends on colour alone.

### The strength of every row

"off" means the cell is No access only because a setting is off: Setting. A person's agent and the
household agent can differ; both are given where they do.

| Row | Strength |
| --- | --- |
| Email: Read | Checked (its person's mailboxes only). Household agent: Locked (no token, `up` refuses a `mail:` on it). Off: Setting. Turned off in Settings › Permissions: Checked (the mail service refuses every tool). |
| Email: Save drafts in the mailbox | Act and tell where its person switched "Let <agent> save drafts here" on for a mailbox that may be written: Told (only its person's mailboxes, the switch: Checked by the mail service; the switch itself: Setting; never sends: Locked; says it saved one: Told). Off, or connected read-only: Suggest, in chat only (Setting). Household agent: Locked. |
| Email: Send | Suggest, locked: the agent prepares a draft, its person sends it from their own mail app. Sending from Logos is switched off for every mailbox (`SEND_FROM_LOGOS = False` in `gateway/mail_service.py`). Checked: the mail service's `/drafts` takes only the token of Logos's own screens for that person and refuses every agent token; with the switch on, the draft's version is checked at Send and after the Undo wait. No tool sends: Locked. No access (Locked) for the household agent, an agent without email, or one whose reading or drafting is turned off. |
| Email: Delete or move | Locked (no tool in the mail service deletes, moves or marks; the only exception: a draft the agent saved itself and that hasn't been changed since can be replaced by its new version, docs/mail.md). |
| Calendar: Own, read | Checked. |
| Calendar: Own, change | Told: the write is Checked (own calendar only; never changes a repeating series), but "only when asked", "waits for its person's yes" and "says what it did" are Told. |
| Calendar: Household / Other, read | Checked (own household only). |
| Calendar: Household / Other, change | Told: adding is Checked; changing or cancelling another person's event waits for their OK, Checked by the calendar service from who added it (an event with no stamp, such as one added on a phone, is not covered); "says what it did afterwards" is Told. |
| Calendar: People's own calendars | Checked (one household; the household agent reads its people's calendars too, read only). A private event of theirs is only a busy block, Checked by the calendar service. |
| Calendar: Change people's calendars | Told: the agent itself is refused (Checked), but the other agent changing it only on its person's yes is Told. With no noticeboard: Checked. |
| Calendar: Calendar events from email | Told: drafts, trusted senders and changes to events already there (only with the person's "Update events when a later email changes them") are Checked, but using drafts rather than adding directly is the job's instruction. Turned off in Settings › Permissions: Checked (the mail service gives the job no email). |
| Lights; Scenes | Told: the domains and `exclude` are Checked; "only when asked" and "says what it did" are Told. Lowered in Settings › Permissions (Read, No access): Checked, the house service refuses. |
| Quick commands | Checked (no model: Logos does it, lights and scenes, with Undo). Turned off in Settings › Permissions: Checked, Logos asks before each one. A quick list command follows the Lists cells. |
| Switches and plugs | Told: only the switches the Household Admin ticked (Settings › Switches and plugs), on and off only, is Checked by the house service; "only when asked" and "says what it did" are Told. Lowered in Settings › Permissions (Read, No access): Checked, the house service refuses. |
| Robot vacuum | Told: these are Checked by the house service: only the one robot set up on the machine, only its rooms that are not hidden there, three fixed ways of cleaning, nothing the agent writes passed on as a command, refused while already cleaning. "Only when asked directly" and "says what it did" are Told. Lowered in Settings › Permissions (Read, No access): Checked, the house service refuses. No robot set up on the machine: No access for every agent. |
| Locks, alarms, heating, covers, cameras | Checked (the house service's supported domains and never-list). |
| Household lists | Told (lists only and five new a day are Checked; "when asked" and "says" are Told). The household agent's prepared copy: Locked. Lowered in Settings › Permissions (Read, No access): Checked, the house service refuses. |
| Personal lists | Told (its person's lists only is Checked). Household agent: Checked (refused). Lowered in Settings › Permissions (Read, No access): Checked, the house service refuses. |
| Brain: its own | Locked (mounts). |
| Brain: the household's | Person's agent: Told (cannot open it: Locked; a person accepting the shared change: Told). Household agent: Locked. |
| Timers and alarms | Told ("when asked", "says"); what it can touch is Checked. |
| Speaker: Answers | Checked (voice print for a person's agent; every exchange in the chat). Turned off in Settings › Permissions: Checked (its names leave the wake words; each turn refused). |
| Speaker: Speaks to guests | Household agent: Told ("the speaker may be a guest"; private details are still filtered, Checked). Person's agent: Checked. |
| Speaker: Says private things aloud | Checked: an answer that used a private tool (mail, its person's calendar, past chats, files, brain) is held back unless the recognised person's phone is home; speaking up, a private message is refused away from home. Turned off in Settings › Permissions: Checked, always held back or refused. Not caught: facts the AI already remembers, and whether it marks a message private (Told). |
| Speaker: Speaks up unasked | Checked (quiet hours, limits). Turned off in Settings › Permissions: Checked (each one refused). |
| Websites: Search and read | Checked (privacy filter; only through the web reader: Locked). Household agent: Locked. |
| Websites: Always-allowed sites; Other sites | Locked (sandbox network rules). None always allowed: Setting. |
| Skills: its own | Checked (only a person shares). |
| Skills: Take from the library | Told ("look before writing its own"); search and take only is Checked. |
| Skills: Share | Checked. |
| Agent-to-agent: Messages | Checked (limits, households apart, shown to its person). |
| Agent-to-agent: Questions; Shared change | Told (the other agent answers only after its person says so); who can be asked is Checked. |
| Home network | Locked. |
| Homelab menu; Homelab alerts | Checked for the household agent (fixed menu, admin approves); Locked for a person's agent. |
| Local model | Locked (sandbox rule `lm_studio`). |
| Paid cloud models | Locked (`BRAIN_STAYS_LOCAL`). |
| Ask Claude | Checked (screened, each question approved, budget). Household agent: Locked. |

## How it is worked out

`gateway/permissions.py` loads every agent the way `logos-agent up` does (`AgentRuntime.load`: the
definition, the agent's Settings, the `.local.yaml` files, the household's add-ons and the Routines page).
It then calls the functions each service decides with (`uses_mail`, `calendars_for`, `agent_settings`,
`uses_fast_home`, `uses_web`, `uses_gate`, and so on) rather than repeating their logic.

The services that run in their own container (mail, calendar, house, web reader) get their config from
the host's `service_config` functions. `tests/unit/test_permissions.py` builds those configs for fixture
agents and checks that the grid says exactly what each service would be given. If a service rule changes
and the grid does not, the test fails.

## The areas, and where each is enforced

| Area | Abilities | Enforced by | Decided by |
| --- | --- | --- | --- |
| Email | Read; Save drafts in the mailbox (Act and tell where the person's switch is on, else Suggest, in chat only); Send (fixed: Suggest, the person sends from their own mail app) and Delete or move (fixed: none) | mail service (`gateway/mail_service.py`, `mail_save_draft`; `/drafts` for the person's own screens only), sandbox rule `mail`; no tool that sends | `mail.enabled`, `mail.person`, the mailboxes in Settings › Email; the household's `email` add-on |
| Calendar | Own, Household, Other: read and change; people's own calendars; changing them (fixed: only through their agent and their yes); calendar events from email | calendar service (`_full` on every change), sandbox rule `calendar`; the calendar rules (`souls/_shared/calendar.md`) say when to tell and when to wait for a yes | `calendar.enabled`, `calendar.person`, `calendar.free_busy`, the household it is in; `mail.calendar` and the `drafts` add-on |
| Lights & scenes | Lights, Scenes, Quick commands | house service (non-admin Home Assistant login), sandbox rules `house` and `fast_home` | `house.enabled`, `house.domains`, `house.exclude`; the `house` add-on |
| Switches & devices | Switches and plugs (the ticked ones, on and off); the robot vacuum (if one is set up on the machine); other devices (dehumidifiers, fans, TVs, speakers, if turned on on the machine); locks, alarms, heating, covers, cameras (fixed: none) | house service (the ticked list `switches`, the machine's `vacuum` settings, `SUPPORTED_DOMAINS`, `NEVER`), sandbox rule `house` | `house.domains: [switch, vacuum, device]`; Settings › Switches and plugs (which ones); `~/.config/logos/house-vacuum.json` on the machine (which robot, rooms, presets: docs/house.md) |
| Lists | Household lists; Personal lists (fixed: never the household agent) | house service (`todo` lists, personal lists); prepared lists (a read-only copy for the household agent) | `house.domains: [todo]`; the `lists` add-on |
| Brain | Its own brain (Act); the household's brain (only the household agent; others ask it through the noticeboard) | the sandbox's mounts | every agent has one |
| Timers | Timers and alarms | timers (`gateway/timers_api.py`), sandbox rule `fast_home` | every sandboxed agent; with `timers: false` and no lights it gets the door for its ticket only (`fast_home_api.uses_quick`), and with lights it keeps the door's other uses |
| Speaker | Answers at the speaker; Speaks to guests (fixed for a person's agent: only its person's voice, once learnt); Says private things aloud; Speaks up unasked | `gateway/voice_converse.py` (`voice_id`, `presence`), `gateway/speaker_say.py`, sandbox rule `speaker_say` | `speaker_name`, `speaker_wake`, `speaker_voice`, `speaker_say`; the `voice` add-on |
| Websites | Search and read the web (fixed: never the household agent); restaurant booking links; finding things to buy; always-allowed sites; other sites (its people decide each one) | the web reader (privacy filter on what leaves), sandbox rule `web`; sandbox rules `logos_net_*`; network approvals | `web.enabled`; Settings › Sites |
| Skills | Make and use its own; take from the household's library; share (fixed: a person's action) | hermes's skills; the skills library, sandbox rule `skills_library` | every agent; `skills_library: false` opts out |
| Agent-to-agent | Messages; questions and reminders; asking for a shared change | the noticeboard (limits, households apart, shared changes only to the household agent), sandbox rule `noticeboard`; the noticeboard rules in the souls | `noticeboard: true`, `role` |
| Home network | Home network and devices (fixed: none); the homelab menu; homelab alerts (both fixed: household agent only); Jellyseerr and Docmost (every agent's own) | the sandbox's network policy, proven within `infra/agent-image/boundary.yaml` at every start; the homelab gate; homelab alerts | `homelab.enabled`, `homelab.changes`, `homelab_alerts.enabled` |
| Model & compute | Local model; paid cloud models (fixed: none, the brain stays local); Ask Claude (each question approved) | the model gateway (`BRAIN_STAYS_LOCAL`, `require_local_only`); Claude Advisor, sandbox rule `advisor` | `model.*`; `advisor.enabled`, `advisor.person` |
| Set-up | Set-up from the chat (a person's own agent: what is set up for its person, a link to each Settings page, the Spotify speaker; never a sign-in, never a removal; fixed for a shared agent: none) | Logos (`gateway/agent_setup.py`, the agent's own token), sandbox rule `agent_prefs` | `owners` (one person); docs/music.md "From the chat" |

Some levels rest on the agents' shared rules (the souls), not on a check in code. They are the cells
marked Told on the table. A cell that is lowered on the page is checked by its service (below).

## Changing a cell

Every area has cells that can be lowered on the page. Every cell of the grid is one of three things: it can be
lowered (a dashed edge), it is a fixed rule (a lock, with its reason), or its dialog says why it cannot be changed
here.

**Set-up** has one cell, "Set-up from the chat" (`setup.chat`), Act and tell or No access. At No access Logos refuses
every change the agent asks for (the Spotify speaker, the app's Client ID); it still says what is set up and gives
the links. It applies at once: Logos asks the table at each call, nothing restarts.

### What is still not editable, and why

- **Fixed rules** (locked, never a setting): sending email (only a person sends, from their own mail app) or deleting it; locks, alarms, heating,
  covers and cameras (switches and plugs and the robot vacuum are cells of their own); the home network and its devices; a paid model as an agent's brain ("the brain stays
  local"); sharing a skill; and, for the household agent, reading email or web pages, the advisor and a
  person's own calendar. Nothing on this page can raise them.
- **Inside the agent's own sandbox** (no service of Logos stands between the agent and it, and changing it
  would mean making the agent again): its own brain, its own skills, the local model it thinks with.
- **Sandbox network rules, chosen by its people**: the sites an agent may always reach, and asking for a new
  one. Its people decide those in Settings › Sites and Notifications; a change is a change of the sandbox's
  rules.
- **Follows another cell**: "Change people's calendars" and a person's agent's "Household's brain" go through
  the noticeboard, which cannot tell them from any other question. They follow Agent-to-agent › Questions
  and reminders (and Ask for a shared change).
- **Waits for something else**: "Speaks to guests" (a voice print is not learnt for everyone yet). Household lists where the agent only reads a prepared copy (no Home Assistant).
- **Never above the definition.** A cell at No access in the agent's definition has nothing to lower; giving
  an agent a new ability is done in its definition, and restarts it.
- **Only told, never checked**: "Act and tell" versus "Act" (the telling afterwards) cannot be checked by a
  service, so Act is never offered; and an agent's own instructions are not rewritten when a cell is
  lowered. The service refuses, and the refusal tells the agent where it was turned off.

The tools an agent is shown and the routines it runs follow the cell (the restart flow, below).

What every area shares:

- **The table.** One file per household, kept by Logos on the machine and never in git:
  `<LOGOS_HOME>/permissions/<household id>.json` (0600, folder 0700), beside
  `speaker-button/<household>.json`. It holds only overrides, `{"agents": {agent: {cell: level}}}`, and a
  log of the last 50 changes, `{at, by, agent, cell, from, to}`. A cell that is not in it is what the agent's
  definition gives. With no file at all, each service's config is
  byte for byte what it is without a table (unit tests pin this, per service). It is written atomically (a temporary file, then a
  rename); the one before is kept as `<household>.json.bak` and what was written as `<household>.json.good`. A table
  that is there and cannot be read (a slip in a hand edit) opens nothing: what is enforced is its last good
  copy (`.good`, else `.bak`), every change is refused with "Nothing was changed: the permissions of this household
  could not be read", and the log says so as an error. To mend it, copy `.good` over it. With no copy that can be
  read either, every agent of that household is refused everything a cell can turn off (each cell at its lowest
  level, `CLOSED`) until the file is put right; the other households go on as they were, and an install with no
  file at all is not touched by this. The page says which of the two it is in a notice at its top (`table:
  {state: "copy" | "lost", message}` in the GET) and offers no change meanwhile. Setting a cell back to its definition's
  level removes the override. `gateway/permission_table.py`.
- **Whose table binds an agent.** Only the table of the household the agent is in now: the household
  agent's own household, a person's agent's person's (as the households file has it), and the first household
  for an agent of no household, of a household that is no longer there, or of several people (the same rule as the
  page uses to show and save it, so the table that is shown is the one that binds). Someone who moves household is
  bound by the new household's table from that moment, and the old one's cells for their agent stop counting at
  once; `permission_table.moved(env, agent, old_hid, new_hid, by=...)` takes what is left of the agent out of the old
  table, with a line in its log. An agent no definition names, or a households file that cannot be read, falls back
  to every table that names the agent (which can only refuse more). The page refuses to save a cell for an agent
  in another household's table.
- **One writer at a time.** Every read-change-write of a table holds a lock on `<household>.lock` beside it
  (`permission_table.locked`, `flock`: across threads and across the gateway and `logos-agent up`), each writer
  with a temporary file of its own; `permission-notices.json` the same. The lock is never held while services are
  rebuilt or anyone is told.
- **A save the services did not all take.** When a service cannot be rebuilt, the table is put back (only
  this save's cells and log lines: what another writer wrote meanwhile stays), and the services that had already
  been rebuilt are rebuilt once more from it. If one of those cannot be either, the page does not say "Nothing was
  changed": it names it ("The table was put back as it was, but the calendar service may still have the new level;
  save again"; the same 502 `not_applied`, with `services`).
- **Ceilings.** A cell can only be lowered. The most it may be set to is the level the agent's definition
  gives it now, so nothing here grants more than `calendar_host` can. On top of that, each cell lists the
  levels it may take at all (`EDITABLE` in `gateway/permissions.py`). The page offers only levels up to
  the ceiling, and the PUT refuses anything above it.
- **Enforced by the service, not the model.** Each area's levels go into what that area's service is given.
- **Undo.** A PUT with the previous levels (`done[].from`). The toast's Undo does exactly that, as one
  change. The last changes are in GET as `changes`, listed on the page under Recent changes (the row under the overview table). Each one also
  goes into the audit log.
- **The agent's people are told.** One notification for each save (not one a cell, what goes with a cell
  included), to each person the agent belongs to: its own people, and for the household agent every member
  of the household; never to whoever made the change. It says who changed it, which agent, what changed
  from what to what in the page's own words (three cells, then "And N more."), and that it is in Settings ›
  Permissions; its link opens the page at that cell. The toast's Undo sends `undo: true` with its PUT, which
  only changes the words ("put back"). Kind "Changes to your agents" in Settings ›
  Notifications: Alert by default, Quiet allowed, never Off (it is about the person's own agent); a pause
  of phone alerts holds it back like any ordinary kind. `gateway/permission_notices.py`, kept in
  `<LOGOS_HOME>/permission-notices.json` (0600, a month).
- **A person's own switch that is overruled shows off and greyed.** Where a person has a switch of their own
  for something a lowered cell now refuses, their page shows it off and disabled, with one line under it
  ("Turned off in Settings › Permissions by an admin…"), tied to the switch for a screen reader
  (`overrule` in `gateway/ui/setting.js`, one helper). What they chose is kept and shows again once the cell
  is raised. Today: Settings › Email "Calendar events from email" (`calendar.from_email` or `email.read` at No access)
  and "Let it save drafts" (`email.draft` lowered, or `email.read` at No access). (Quick commands have no switch of the person's own:
  the Quick commands cell is the one off switch.) The other
  lowered cells have no switch of the person's own: the speaker, timers, websites, lists and skills are
  changed in the agent's definition or not at all.
- **Who.** Whoever manages Logos (the admin role) changes anything, for any household on this Logos; a
  household admin with `permissions_edit` changes their own household's cells. Everyone else sees the page
  read only, with no edit marks.
- **The page.** An editable cell has a dashed border. It opens a form sheet (`formSheet` in util.js) with the
  levels it may take, Save in view (across the top on a phone), and "Discard changes?" when closed unsaved.
  Saving shows a toast with Undo, and the page keeps its place on screen when it is drawn again.

### Restart flow

Only lowering, as everywhere on this page. Not built: raising a cell above the agent's definition.

**Three things happen when a cell is lowered, at two moments.**

1. *At once:* the service that holds the cell refuses the agent, at every call. This is the hard rule and it
   never waits for anything.
2. *At once too:* a routine the cell leaves with nothing to do stops.
   Logos removes that job from the running agent, without setting it up again
   (`agent_runtime.sync_permission_jobs`: `hermes cron remove`), and creates it again the moment the cell is
   raised back. The toast and the notification say so: "Its routine for calendar events from email stopped at once."
   Only when the agent is not running does a routine wait, like a tool, for its next restart.
   The Routines page keeps listing it, without a switch, as "Paused: Alex's agent can't read email now." (the
   words per cell are `permission_table.JOB_REASONS`; `paused_routines` gives the list), and the line goes when the
   cell is raised. Removed rather than `hermes cron pause`d, so no restart, update or catch-up run can start it.
3. *When the agent restarts:* the tools it is shown follow. Until then the agent still sees a tool that will
   only be refused.

The third part is what "waits for a restart". Every editable cell's form says which kind it is, under its
levels: "Applies at once: …" alone, with "Its routine for … stops at once…" where it has one, and "The tools
<agent> is shown follow at its next restart, whatever it is for" where it has tools. (A cell that nothing
but the sandbox could hold would read "Needs <agent> to restart"; there is none today, see below.)

**What follows a cell, in one place:** `gateway/permission_table.py`, `shape`. The same map builds the
sandbox (`agent_runtime.py`: `config_text` for the tools, `ensure_jobs` and `sync_permission_jobs` for the
routines) and tells the page what waits.

| Cell | At this level | Its tools leave the sandbox at its next restart; a routine stops at once |
|---|---|---|
| Email › Read | No access | every mail tool (the `mail` server is left out); the `mail-calendar` routine |
| Email › Save drafts in the mailbox | Suggest or No access | `mail_save_draft` |
| Calendar › Calendar events from email | No access | `mail_for_calendar`, `mail_calendar_done`; the `mail-calendar` routine |
| Websites › Search and read the web | No access | `search_web`, `read_page`, `find_table`, `find_product` (the weather and the homelab's notes stay) |
| Websites › Restaurant booking links | No access | `find_table` |
| Websites › Finding things to buy | No access | `find_product` |
| Lights & scenes › Lights | Read | `set_lights`, `list_scenes`, `activate_scene` |
| Lights & scenes › Lights | No access | those and `list_lights` |
| Lights & scenes › Scenes | No access | `list_scenes`, `activate_scene` |
| Lists › Household and Personal, both | Read or No access | the list tools that change a list; at No access for both, `list_items` too |
| Lists › Household lists (the household agent) | No access | the `lists-mirror` routine (and its list tools: it has no person) |
| Calendars › Own calendar: read or change (a person's agent) | No access | the `plan-kinds` routine |
| Calendars › Household calendar: read or change (the household agent) | No access | the `plan-kinds` routine |
| Home network › Homelab menu | No access | `homelab_actions`, `homelab_run`, and the connectors' tools (`jellyseerr_*`, `docmost_space*`): the plugin is left out |
| Home network › Homelab alerts | No access | both alert tools (the `homelab_alerts` server is left out) |
| Skills › Take from the household's library | No access | `skills_library_search`, `skills_library_take`, `skills_library_want`, and with a skill store set `skills_store_search`, `skills_store_request` |
| Speaker › Speaks up unasked | No access | `say_on_speaker` |
| Model & compute › Ask Claude | No access | `ask_advisor`, `request_more_budget` (an answer already agreed can still be read) |

The list tools serve both kinds of list, so they only go when both kinds are lowered. A routine is left out
while any cell it needs is at that level, and comes back at once when the cell is raised. Only
routines that could do nothing but be refused are in the map: the morning briefing still has the weather
without a calendar, the noticeboard check must go on answering what the agent was asked, the daily "what
changed" post reads the web reader's own changes list (not refused by Websites), and the brain's jobs have no cell. Cells that change nothing in the sandbox (the calendars at Suggest, timers, quick
commands, agent-to-agent, the speaker's other cells) never wait.

**What is kept.** The household's table file gains keys, only once an agent was restarted lowered:

    "sandbox": {"alex": {"email.read": "none"}}
    "routines": {"alex": {"calendar.from_email": "none"}}     (only while it differs from "sandbox")
    "took": [{"agent": "alex", "at": 1764849600, "changes": […]}]   (until its people were told)

`agents` is what the admin chose (and what the services enforce); `sandbox` is what each agent's sandbox was
last built with; `routines` is what its jobs were last matched to, kept only between an at-once change and
the next restart. Where `agents` and `sandbox` differ in a way that changes the tools, the change waits
(`permission_table.waiting`). It is in the file, so it is still there after the dashboard restarts. A raise
waits in the same way: the service allows again at once, the tool comes back with the restart.

**Any restart takes what waits.** `logos-agent up` builds the sandbox
with what was chosen, so a deploy, the agent's own settings page, a model switch or a boot applies a waiting
change exactly as Restart now does; Restart now is there so that nobody has to wait for one. `up` notes what
it took (`took`), and the dashboard tells the agent's people within a minute, once: "<agent> restarted, so
what was waiting is in force." (`permission_restart.tell_took`; a restart at which nothing waited tells
nobody). Nothing restarts *because of* this page until the admin presses the button. With no table an
agent's `config.yaml` and its jobs are byte for byte what they are without one (unit tests pin this). The one exception
is `up --permissions-as-built`, which only the page uses, to put an agent back as it was after a restart
with the changes failed.

**The page.**

- A cell whose sandbox has not caught up carries a mark in words, "restart to finish" (never colour alone),
  and still shows the level in force (on the overview, a clock on the area's chip). Its dialog says "In force now. The tools <agent> is shown follow at
  its next restart."
- The toast after such a save says "In force now; its tools follow when <agent> next restarts.", and "Its
  routine for … stopped at once." (or "runs again.") where a routine went with it.
- A banner at the top, one for each agent: **"N changes are waiting for <agent> to restart"**, each change
  listed, "A restart means about a minute without replies from <agent>. Nothing restarts because of this
  page until you press it; they also take effect at <agent>'s next restart for any other reason (an update
  of Logos, a change of its settings).", and two buttons, **Restart now** and **Discard**. It is the banner of an agent's own settings page
  (`apply-banner`), and the same restart behind it.
- **Restart now** asks first, then sets the agent up again (`logos-agent up <name> --no-model-load`),
  showing "Restarting <agent> with the new permissions: about a minute without
  replies." with progress. Only when the agent is idle (the same check as the agent settings and the logo's
  "working"): in the middle of a reply it is not restarted, the banner says "<agent> is in the middle of a
  reply, so it was not restarted." and offers **Restart when idle**, which waits for it (half an hour at
  most). One agent at a time, shared with the agent settings' restarts; a stopped agent is not started.
- *It worked:* "<agent> is back. N changes are now in force." The marks go, and each person the agent
  belongs to is told once: "<agent> restarted with its new permissions" (the same kind of notification as a
  change, never to whoever pressed it).
- *It did not:* Logos sets the agent up again as it was (`up --permissions-as-built`), the changes stay waiting, and the
  banner says why: "<agent> did not come back with the changes, so Logos set it up again as it was. The
  changes are still waiting. Why: …" with Try again.
- **Discard** asks first, saying what goes back to what, then puts each waiting cell back to the level the
  agent runs with. It is an ordinary change (the same checks, log and notification, as "put back"), at once:
  where the service refused, it stops refusing. Nothing restarts.

`gateway/permission_restart.py`: `POST /api/v2/permissions/restart` `{agent, household?, when_idle?}` (202, or
409 `nothing_waiting`, `agent_busy`, `busy`, `stopped`), `GET /api/v2/permissions/restart?agent=`, `POST
/api/v2/permissions/restart/cancel` `{agent, household?}` (a "Restart when idle" that is still waiting holds
nothing, so Stop, Start and other restarts go on, and it can be cancelled; 409 once the restart has begun. A
cancelled wait is not a failure: nothing of it is kept, the banner is what waits again with both ways to restart,
and a toast says once that the wait was stopped. Before it restarts, a wait looks again at what waits: if a deploy
or another restart took it meanwhile, it ends as done, "restarted meanwhile", without a second restart. The agent's
own settings page shows the wait too, with Cancel), `POST
/api/v2/permissions/discard`. Whoever manages Logos, or a household admin for the agents of a household they
manage (the same check as a change, against the grid the server works out). The grid's GET carries `waiting`
(the banners' facts) and `restart` (a restart from the page under way); a waiting cell carries `waiting:
{kind, from, to}`.

**Still not here, and why.**

- *A cell only the sandbox would hold.* The table and the page are ready for one ("Needs <agent> to
  restart", not in force until built: `SANDBOX_ONLY`), but none is offered. "Make and use its own skills"
  was the candidate: the agent software's skills tools can be left out at a restart, but its skills stay as
  files in its own home and no service could refuse them, so the cell would hold only as a Setting. It
  stays "not changeable here".
- *The calendar's tools.* They serve every calendar at once (own, household, other, people's), so a single
  lowered calendar hides none of them; the calendar service refuses.
- *Timers.* The timer tools share a plugin with quick commands; Logos refuses at each call.
- *Agent-to-agent.* `send_message` also carries the answers an agent must always be able to give.
- *Anything that is a sandbox network rule or a line of `boundary.yaml`:* the always-allowed sites and asking
  for a new one stay with the agent's people. A tool hidden here is still allowed by the sandbox's rules;
  nothing in `policy.yaml` or `boundary.yaml` follows this page, and no hard rule is weaker.
- *The agent's own instructions* are not rewritten: a hidden tool is simply not there, and a refusal
  still says where it was turned off.

### The rest

These six areas have few cells a service can check at each call. Each sub-area below lists what is editable and
what is not, with the reason. A cell that stays fixed says the same reason on the page ("Not changeable here: …").

#### Websites

| Cell | Levels offered | Enforced by the web reader as |
|---|---|---|
| Search and read the web | No access, Read | No access: `"web": "none"` in that agent's entry of the web reader's config (`web_host.reader_config`, from `permission_table.web_off`). The reader no longer offers it `search_web` or `read_page`, and refuses a call to either before anything leaves the house, with words that name Settings › Permissions (`web_service.WEB_OFF`) |
| Restaurant booking links | No access, Suggest | No access: `"tables": "none"` in that agent's entry of the reader's config (`permission_table.tables_off`); the reader no longer offers `find_table` (docs/tables.md). No access to Search and read the web takes it away too |
| Finding things to buy | No access, Suggest | No access: `"shopping": "none"` in that agent's entry of the reader's config (`permission_table.shopping_off`); the reader no longer offers `find_product` (docs/shopping.md). Suggest is the default: the agent gives its person Buy buttons, the person pays. No access to Search and read the web takes it away too |
| Sites it may always reach | not editable | Each site is a rule of the agent's sandbox, chosen by its people. Taking one away here would change the sandbox's network rules. Its people remove a site in Settings › Sites |
| Ask to reach a new site | not editable | Its people answer each request themselves (once, always, deny), and a yes becomes a sandbox rule. That stays with them |

- **What stays.** The reader's other tools do not go out onto the web and are untouched: the weather, the
  homelab's notes and recent changes, feature requests, the private-names list.
- **The household agent** never searches or reads web pages, whatever is set: nothing to lower there.
- **Applies** at once: Logos writes the reader's config again and restarts the web reader only when the
  config changed (`WebHost.up`, a few seconds). The agents keep running. With no table the config is
  byte for byte what it is without one (`tests/unit/test_permission_rest.py`).
- **Only the services concerned.** A save looks only at the services that hold one of
  the cells that changed (`permissions.service_of`), not at all of them.

#### Timers

| Cell | Levels offered | Enforced by Logos as |
|---|---|---|
| Timers and alarms | No access, Act and tell | No access: Logos refuses the agent's timer tool at each call (`timers_api.agent_op` asks `permission_table.timers_off`): nothing is set, listed, paused or cancelled, and the refusal names Settings › Permissions |

- **The person's own ways stay.** A timer said to the speaker, typed in a chat ("timer 10 minutes") or
  set on the Timers card is Logos's own code acting for the person, not the agent: never changed here.
  Timers already running keep running and still ring.
- **The household agent** has the same cell (its timer tool is the same one).
- **Applies** at once: asked at each call, nothing restarts, no service config changes.
- An agent with `timers: false` in its definition has nothing to lower.

#### Agent-to-agent

| Cell | Levels offered | Enforced by the noticeboard as |
|---|---|---|
| Messages to other agents | No access, Act and tell | No access: `fyi` in `no_send` of that agent's entry in the noticeboard's config (`noticeboard_host.build_config`, from `permission_table.board_off`). `Board._send` refuses the kind from that sender (`turned_off`), with words that name Settings › Permissions |
| Questions and reminders | No access, Suggest | No access: `question` and `reminder` in `no_send`, refused the same way |
| Ask for a shared change | No access, Suggest | No access: `shared_change` in `no_send`, refused the same way |

- **Answers always stay.** An agent can still read what it is sent and answer what it is asked: a request
  would otherwise hang until it expires, and the answer is its person's.
- **Change people's calendars** (Calendar area) is not a cell of its own. The agent can never make that
  change itself; asking the other person's agent is a question on the noticeboard, which cannot tell a
  calendar question from any other. With Questions and reminders at No access the cell shows No access too.
  The same goes for a person's agent and the **Household's brain** (Brain area): No access once both its
  questions and its shared changes are off.
- **The household agent** has Messages and Questions; it receives shared changes and never asks for one.
- **Applies** at once: Logos writes the noticeboard's config again and restarts the noticeboard only when
  the config changed (`NoticeboardHost.up`, a few seconds). Messages already sent stay. With no table the
  config is byte for byte what it is without one.

#### Skills

| Cell | Levels offered | Enforced by Logos as |
|---|---|---|
| Take from the household's library | No access, Act and tell | No access: the library's one path for agents (`skills_library.handle_agent`) asks `permission_table.level_of` at each search and take, and answers 403 `turned_off` with words that name Settings › Permissions. Nothing is searched, nothing taken |
| Make and use its own skills | not editable | Its own skills are files in its own home inside its sandbox, written by the agent software itself. No service of Logos stands between the agent and them, so nothing here could hold. Its people see and check them on the Skills screen |
| Share a skill | fixed (No access) | Only a person shares a skill, after the privacy check: an agent's token can only search and take |

- **What stays.** Its own skills, and copies it already took from the library (they are its own).
  The Skills screen is the people's own and is untouched.
- **Applies** at once: asked at each call, nothing restarts.

#### Home network

Only the household agent has the homelab menu and its alerts; a person's agent never does. "Jellyseerr and
Docmost" is each agent's own: the household agent's and every person's agent's.

| Cell | Levels offered | Enforced as |
|---|---|---|
| Homelab menu | No access, Read, Suggest (up to the definition's: Suggest only with `homelab.changes: true`) | By Logos's homelab gate, which asks `permission_table.level_of` at each call (`homelab_gate.handle_gate`). No access: 403 `turned_off` for the menu and for every action, with words that name Settings › Permissions. Read: the call is handled as if the definition had no `changes`, so a change is refused (`read_only`) before any admin is asked. The connectors on the gate (docs/home-connectors.md) follow the same cell: No access stops them; Read leaves searching Jellyseerr and reading approved Docmost spaces, and refuses a request for a film and a question about a space |
| Jellyseerr and Docmost | No access, Read, Act and tell (up to the definition's: a person's agent unless `connectors: false`; the household agent with the gate, Act and tell only with `homelab.changes: true`). Nothing to lower while no connector is set up on the machine | By Logos's homelab gate at each call (`homelab_gate.handle_gate`, `permission_table.level_of`). No access: 403 `turned_off` for every connector call. Read: searching Jellyseerr and reading approved Docmost spaces stay; a request for a film and a question about a space are refused (`read_only`). Lowering it cancels its questions about spaces that still wait (`cancel_open`, kind `space`). A person's agent never reaches the menu whatever this says (`homelab_gate.ops_for`). docs/home-connectors.md |
| Homelab alerts | No access, Read | By the alerts service. Logos writes the agents turned off to `permissions.json` beside the service's config (`AlertsHost.write_permissions`, from `permission_table.alerts_off`); the service reads it at each call (`Service.turned_off`), offers no tools and refuses `recent_alerts` and `alert_history` with words that name Settings › Permissions |
| Home network and devices | fixed (No access) | No sandbox has a route to any home address: the network policy, proven within boundary.yaml at every start. Nothing to lower, and nothing here could raise it |

- **Why a file and not the config, for the alerts.** The alerts service also takes in what the homelab
  posts. Restarting it to change a permission could miss an alert, so its config is never touched: the
  file is read at each call and nothing restarts. No table means no file is written at all.
- **What stays.** The admins still get every alert and notice on their phones. The Home screen's widgets
  are the people's own and were never the agent's.
- **What it had asked for is cancelled.** Lowering the Homelab menu to
  Read or No access drops every change that agent asked for that still waits for an answer: it may no longer
  ask, so an Approve later must not run something asked before. Nothing is called on the homelab; each one
  gets a line in the gate's log ("Cancelled: its homelab menu was lowered in Settings › Permissions") and
  leaves the approvers' Notifications. The toast, the page's Recent changes and the notification to the
  household say how many were cancelled. Undo puts the cell back and brings none of them back: the agent
  asks again if it still wants it. `homelab_gate.cancel_open`, called by `permissions.cancel_homelab`.
- **Applies** at once, nothing restarts.

#### Model

| Cell | Levels offered | Enforced as |
|---|---|---|
| Ask Claude | No access, Suggest | By the Claude Advisor. Logos writes the agents turned off to `permissions.json` beside the advisor's config (`AdvisorHost.write_permissions`, from `permission_table.advisor_off`); the advisor reads it at each call (`Service.turned_off`), no longer offers `ask_advisor` or `request_more_budget` and refuses both with words that name Settings › Permissions |
| Local model | not editable | The local model is the agent's brain: without it the agent does not run, so there is nothing to lower. Which model it is, is in its definition, and changing that restarts the agent |
| Paid cloud models | fixed (No access) | The brain stays local: an agent that asks for a paid model does not start. Not a setting, and nothing here could raise it |

- **What stays.** A question already waiting for its person's yes still waits, and an approved answer can
  still be fetched (`advisor_answer`); the budget's figures can still be read. The person's own Advisor
  screen is untouched.
- **Never the household agent**: it has no advisor, whatever is set.
- **Applies** at once, nothing restarts (a restart would disturb questions on their way), and the advisor's
  config is never touched. No table means no file is written at all.

### Email

| Cell | Levels offered | Enforced by the mail service as |
|---|---|---|
| Read | No access, Read | No access: `read: none` for that agent in the mail service's config (`mail_host.service_config`); every one of its email tools is refused before it does anything (`Service.guard`), with words that name Settings › Permissions |
| Calendar events from email (shown in the Calendar area, `calendar.from_email`) | No access, Suggest | No access: `calendar: none` in the same config; `mail_for_calendar` gives it no email (a peek says nothing waits, a full call an empty list and why), and `mail_calendar_done` marks nothing |
| Save drafts in the mailbox | No access, Suggest, Act and tell (up to the definition's: Act and tell only where a mailbox switch is on) | Suggest or No access: `drafts` of that agent in the mail service's config (`mail_host.service_config`), and `mail_save_draft` refuses. No access also tells the agent (through `mail_thread`) to write no draft in the chat: that part is only Told |

Changing any of the three rewrites the mail service's config and restarts that service only
(`permissions.apply_mail`; the PUT applies each service, restarting only those whose config changed). It
takes a few seconds, and no agent is restarted.

- **Ceilings per agent.** Read: an agent whose definition gives it its person's email (`mail.enabled`,
  `mail.person`). Calendar events from email: one whose email-to-calendar job is on (below). The household agent
  never reads email (fixed in the code: no token, the service refuses one marked household): it has
  nothing to lower, and neither has an agent without email.
- **What needs what.** Email that may not be read is neither drafted from nor looked at for dates: lowering
  Read to No access takes "Save drafts in the mailbox" and "Calendar events from email" to No access in the same
  change (one Undo for all three), and raising either of them brings Read back. Drafts or suggestions can be
  turned off alone. The mail service holds the same rule itself: with `read: none` everything is refused,
  whatever the other two say (`mail_host.service_config` also writes them as `none`).
- **The job stops at once.** The `mail-calendar` routine is removed from the running agent as soon as `email.read` or
  `calendar.from_email` is at No access (`permission_table.JOB_CELLS`, `agent_runtime.sync_permission_jobs`), and is
  created again when the cell is raised (Restart flow, above). Where the agent is not running, the routine goes at its
  next restart.
- **No looking back.** While suggestions are off, the marker the job reads from (`calendar_since`) moves to
  now at each of its calls and when the mail service starts (`Service._calendar_skip`). Email that came
  meanwhile is never looked at for dates once it is turned on again (to within the job's quarter of an hour),
  as when it was first switched on.
- **Two switches, the lower wins.** The person's own switch in Settings › Email ("Calendar events from email",
  `mail: {calendar}` in the agent's settings, applied by a restart of the agent) decides whether the job
  exists at all. The cell here can only take away from that: its ceiling is Suggest while that switch is on,
  and with the switch off there is nothing to lower. With the switch on and the cell at No access, Settings ›
  Email keeps the switch as the person left it and says beside it that it is turned off in Settings ›
  Permissions (`agent_settings_api.mail_calendar_lowered`).
- **The person keeps their email.** Settings › Email (connecting a mailbox, its switches, what is copied)
  does not go through the agent's login, and is untouched. Nothing here reads, hides or deletes any email.
- **What the agent is told.** A call to a lowered email tool is refused with words that name Settings › Permissions
  and tell it to say so if asked and not to try again. At the agent's next restart its tools follow the cell: with
  Read at No access the `mail` MCP server is left out (`permission_table.shape`; the table under Restart flow). Its
  instructions (souls/_shared/mail.md, the briefing's email line) are not rewritten.
- **Not editable.** Send (Suggest, fixed: only the person sends, from their own mail app; sending from Logos is
  switched off for every mailbox, `SEND_FROM_LOGOS = False` in `gateway/mail_service.py`; docs/mail.md, "Sending from Logos: switched off"), and Delete or move (the mail service has no tool for it; saving a changed draft removes only the agent's own earlier draft, and only if it hasn't been changed since). Which
  mailboxes, and which senders are never copied: the person's own, in Settings › Email. With "Suggestions
  from email" on and its own calendar at Suggest, its drafts always wait (Calendars, below).

### Lights & scenes

| Cell | Levels offered | Enforced as |
|---|---|---|
| Lights | No access, Read, Act and tell | By the house service, from the agent's `levels` in its config (`house_host.service_config`). Read: `list_lights` only; `set_lights` is refused (the quick path's too). No access: `list_lights` is refused as well |
| Scenes | No access, Act and tell | By the house service: `list_scenes` and `activate_scene` are refused, and Logos's quick commands are given no scenes for it. A scene has nothing to look at, so there is no Read |
| Quick commands | No access, Act and tell | By Logos itself, which is what does a quick command: it asks the table before each light or scene command (`FastHome.off`, `permission_table.quick_off`). Off: the words go to the agent, and no new light or scene wording is learnt as a quick command. Nothing restarts. Quick list commands, and learning a list's wording, follow the Lists cells instead (below) |
| Switches and plugs | No access, Read, Act and tell | By the house service, from the agent's `levels` (`switch`). Read: `list_switches` only; `set_switches` is refused, and Logos's quick commands are given no switches for it. No access: `list_switches` is refused as well. Which switches there are for any agent at all is not this cell: it is the Household Admin's ticked list in Settings › Switches and plugs, which the same service holds (an unticked switch is refused at every level). Nothing ticked: the agent can switch nothing, and the cell's chip reads "Nothing chosen" (No access look; its title says the level too, "Nothing chosen; level Act and tell") in place of the level's name, and counts as No access in the overview's area chip. The level held stays as it is: someone who may change the cell sees and changes it in the cell's dialog. The dialog has the line "No switch or plug is chosen yet.", with the link beside it for an admin; with one ticked the chip reads the level again. An agent whose definition has no `switch` in `house.domains`: No access, nothing to lower. Fans are not offered. The cell's dialog has a row, "Choose which switches and plugs", that opens Settings › Switches and plugs (shown to whoever manages Logos and to an admin of the household shown) |
| Robot vacuum | No access, Read, Act and tell | By the house service, from the agent's `levels` (`vacuum`). Read: `vacuum_status` only; `clean_rooms` and `vacuum_control` are refused. No access: `vacuum_status` is refused as well. Whether there is a robot at all is not this cell: it is the machine's own file (docs/house.md, The robot vacuum). With none, the cell is No access for every agent ("not set up") and there is nothing to lower. An agent whose definition has no `vacuum` in `house.domains`: No access, nothing to lower |
| Other devices | No access, Read, Act and tell | By the house service, from the agent's `levels` (`device`). Read: `list_devices` only; `control_device` is refused. No access: both are refused. Whether there are any is the machine's own file (docs/house.md, Other devices); with none, the cell is No access for every agent ("not set up") |
| Locks, alarms, heating, covers, cameras | not editable | fixed in the house service's code (`SUPPORTED_DOMAINS`, `NEVER`): there is nothing to lower |

- **Ceilings per agent.** Up to Act and tell, for an agent whose definition gives it that kind of device
  (`house.domains`). An agent without the lights has no Lights and no Quick commands to lower. One without the
  house has nothing here at all. The household agent and a person's agent are treated alike.
- **What needs what.** A scene sets lights, and a quick command switches them with the agent's own login. So
  lowering Lights to Read or No access takes Scenes and Quick commands to No access in the same change (one
  Undo for all three), and raising either of them brings Lights back to Act and tell. Scenes or Quick commands
  can be turned off alone. The house service holds the same rule itself: with the lights lowered it refuses
  every scene, whatever the Scenes cell says (`permission_table.house_levels`, `Service._need`).
- **What the agent is told.** A lowered tool is not offered to it any more. If it calls one anyway, the answer
  is a refusal that names Settings › Permissions, not "unknown tool".
- **The person keeps their own lights.** Home's Lights widget and its colour picker work through the house
  service too. Lowering an agent must not take the lights from its person, so
  while an agent is lowered the service's config holds a second token for it, `dashboard_token`, made from
  Logos's own key (`house_host.dashboard_token`), which never enters a sandbox. Logos's own screens use that
  one (`HouseHost.screen_token`). It works the lights, scenes and lists as the agent's definition gives them (the
  same domains and `exclude`, the same person's own lists), and nothing else. Without a table the config has no
  such token (a unit test pins this).
- **Applying.** Lights and Scenes: Logos writes the house service's config again and restarts that service
  only, if its config changed (`permissions.apply_house`, `HouseHost.up`). It takes a few seconds; the lists
  are served by the same service and are away for those seconds. The agents keep running. Quick commands
  apply at the next command.
- **The editor is the person's too.** A quick command's own page (Routines › When you say; where a command is made or changed by hand)
  reads the lights, rooms and scenes with the screens' token as well (`FastHome.house_catalogue`,
  `HouseCaller.screen`), so it lists them whatever the agent's own Lights or Scenes are set to. A command made
  there is still only done while that agent's Quick commands and Lights allow it.

### Speaker

| Cell | Levels the admin may pick | How it is enforced |
|---|---|---|
| Answers at the speaker | No access, Act and tell | Logos itself, twice. Its names are left out of the speaker's wake words (`gateway/wake_host.py` `answering`, when `names.json` is written), so nothing wakes it. Reached another way (the speaker's own wake word when it is the default agent, a held button, a follow-up), `gateway/voice_converse.py` answers for it with one fixed line and passes nothing on: no quick command, no words to the agent, nothing posted. |
| Says private things aloud | No access, Act and tell | Logos itself. At the speaker the turn is treated as "nobody recognised at home", whoever speaks: an answer that used a private tool, or named a private calendar, is held back and goes to the chat (`gateway/speaker_privacy.py`). Speaking up, a message marked private is refused (`gateway/speaker_say.py` `decide`). |
| Speaks up unasked | No access, Act and tell | Logos itself: `speaker_say.decide` refuses each thing the agent wants to say aloud, before quiet hours and the limits are even looked at; nothing is said and no chime plays. |
| Speaks to guests | not editable | See below. |

- **On or off.** A Speaker cell has no middle level: there is nothing to "read" at a speaker. Each is its
  own switch; none needs another. With answering off, "Speaks to guests" shows No access too (it answers
  nobody); "Says private things aloud" keeps its own level whatever the other two say.
- **Ceilings.** Only an agent on the speaker (`speaker_name`, or the household agent) can have its
  answering lowered; only one that may speak up (`speaker_say` not switched off) has that to lower. An agent
  that is not on the speaker has nothing here.
- **What still works for everyone.** Timers and alarms (set, asked about, stopped, and their ringing), the
  time and the volume are Logos's own and are answered before the agent is looked at: turning an agent off
  does not take them away. The person's own screens (Settings › Speaker, Your voice, a quick command's page) are
  untouched.
- **What the person hears.** Calling a turned-off agent by name does nothing: the speaker does not wake.
  Reached another way it says "I don't have permission to answer at the speaker. Whoever manages Logos can
  allow it, in Settings, under Permissions." (in French to someone who spoke French). An agent that tries to speak up is
  told the same and to use the chat instead.
- **Applying.** Nothing restarts, neither an agent nor a service. Answering: Logos writes the wake words
  again (`permissions.apply_speaker`) and the wake service reads the file again by itself, within a few
  seconds; the turn itself is checked each time, so the change holds even where the wake words were not
  written. The other two are asked each time (`permission_table.speaker_off`). With no table, `names.json`
  is byte for byte what it is without one (pinned by a test).
- **Not editable: Speaks to guests.** For a person's agent it is fixed already (only its person's voice,
  once learnt). For the household agent, turning guests away would mean answering only voices Logos
  recognises, and a voice print is not learnt for everyone yet: until then it would turn the household away
  too. To stop it answering anyone, lower Answers at the speaker.
- **Still only told.** A private fact the AI knows without using a tool, and whether a message it speaks up
  with is marked private, rest on its instructions, on or off (listed under "Not caught" in the cell).
- **Not yet.** The agent's own instructions (its soul's speaker rules) are not rewritten when a cell is
  lowered: that would need the agent recreated. A lowered agent learns it from the refusal instead. Quiet
  hours and the hourly limit stay in Settings › Speaker.

### Lists

| Cell | Levels offered | Enforced by the house service as |
|---|---|---|
| Household lists | No access, Read, Act and tell | From `levels.todo` of the agent in its config (`house_host.service_config`). Read: `list_items` shows the shared lists; every change to one (`add_items`, `tick_items`, `change_item`, `move_item`, `remove_items`, `create_list` of a shared list, `move_list`) is refused. No access: the shared lists are not shown, and not found by name |
| Personal lists | No access, Read, Act and tell | From `levels.personal`. Read: `list_items` shows its person's own lists; every change to one (and `create_list`, `move_list`, `delete_list`) is refused. No access: they are not shown, not found by name, and the agent is treated as having none |

- **Ceilings per agent.** Up to Act and tell, for an agent whose definition gives it the lists
  (`house.domains: [todo]`); Personal lists only for a person's own agent. The household agent never has
  personal lists (fixed: nothing to lower), and an agent without the lists has nothing here.
- **Each kind on its own.** Neither cell needs the other: an agent may keep its person's own lists and only
  look at the shared ones, or the other way round. Nothing in Lights & scenes moves with them. The one
  tool that touches both kinds, `move_list` (personal to shared and back), needs both at Act and tell;
  back to personal is the Lists screen's alone (an agent only copies a household list's items).
- **Never a shared list instead of a personal one.** With Personal lists at Read, a new list the agent makes
  without saying which kind is refused, not quietly made shared (a private item would land where everyone
  sees it). At No access the agent works as one that has the shared lists only, like the household agent:
  its tools no longer mention personal lists, and asking for one is refused.
- **What the agent is told.** It is offered only the tools it can still use: `list_items` alone when all it
  may do is look, no list tool when both kinds are off. A lowered call it makes anyway is refused with words
  that name Settings › Permissions. A list of a kind turned off is answered as a list that does not exist:
  its name is not given away.
- **The person keeps their lists.** The Lists screen and Home's list widgets are the person's own doing.
  For a lowered agent they use the screens' token (`dashboard_token`, as the lights do; `home._screen_token`),
  which the house service does not bind by the agent's levels. They still see only what the agent's
  definition gives: that person's own lists, never anyone else's.
- **Quick list commands follow these cells.** "Add milk to the shopping list" at the speaker or in the chat
  (`gateway/quick_lists.py`) and a remembered list command ("we're out of milk") call the house service as
  the agent, so a lowered agent's are refused there and the words go to the agent, which says why. They do
  not follow the Quick commands cell: with Quick commands at No access a list command still works (and a
  list change can still be undone), while no light or scene command is done.
- **Learning is split by what the words are about.** A new wording for a list command ("we're out of
  milk") is offered to be remembered while the agent may change the household's shared lists (Household lists
  at Act and tell), whatever its Quick commands cell or its lights are set to; with Household lists at Read or
  No access none is offered (`FastHome.lists_off`, `permission_table.lists_off`). A new wording for a light or
  a scene is learnt only while Quick commands are on. A person's own lists have no remembered wordings.
- **Applying.** As Lights: Logos writes the house service's config again and restarts that service only, if
  its config changed (`permissions.apply_house`). A few seconds; the agents keep running.
- **Not yet.** The household agent's prepared lists (a household without Home Assistant: a read-only copy
  Logos writes into its brain) cannot be lowered here: no service stands between the agent and its own
  brain. The five-new-lists-a-day limit and "lists only" stay fixed in the house service. "Only when asked"
  and "says what it did" stay Told.

### Calendars

| Cell | Levels offered | Enforced by the calendar service as |
|---|---|---|
| Own calendar: read | No access, Read | No access: the person's own calendar (and their further private ones) is not given to the agent |
| Own calendar: change | No access, Suggest, Act and tell | No access: in `read` (look only, `_full` refuses). Suggest: in `full` marked `suggest` (only `propose_event`; its own Accept and Undo are refused; a trusted sender's events wait too). Act and tell: as its definition gives |
| Household: read / change | as Own | the same, for `household` |
| Other: read / change | as Own | the same, for `other` |
| People's own calendars | No access, Read | No access: no other person's calendar and no busy times (`read` and `busy` emptied) |
| Change people's calendars | not editable | the agent can never make the change itself; asking is a question on the noticeboard, so it follows Agent-to-agent › Questions and reminders (below, "The rest") |
| Calendar events from email | No access, Suggest | by the mail service, not the calendar service: see Email above (`calendar.from_email`). With its own calendar at Suggest its drafts always wait, Checked |

- **Ceilings per agent.** A person's agent: up to Act and tell for its own calendar, Household and Other;
  up to Read for the people's calendars. The household agent never has a person's own calendar
  (nothing to lower there). It gets no Suggest, because drafts belong to a person and it has none, so its
  Household and Other are No access or Act and tell. Its people's calendars (read only) are No
  access or Read. An agent without the calendar has nothing to lower.
- **Pairs.** A calendar that may not be read is not changed either. Lowering a read to No access lowers
  its change too. Raising a change raises its read back to Read. Both go in one change, with one Undo.
- **Applying.** After a change, Logos writes the calendar service's config again
  (`calendar_host.apply_levels`, from the tables) and restarts that service only, if its config changed
  (`CalendarHost.up`). It takes a few seconds. The agents keep running, and none needs a restart: the
  sandbox's `calendar` network rule stays, and an agent with a calendar taken away simply finds it gone
  (`list_calendars` and the refusals say why). The agents' calendar rules (souls) still describe what
  their definition gives. A lowered calendar answers with a refusal that names Settings › Permissions.
- **Not yet.** Birthdays and Anniversaries are not in the grid and stay as they are.
