# Permissions (stage 1: a read-only overview)

**Settings › Permissions** shows, for every agent you may see, what it may read and do in each area of Logos.
It is worked out from the rules in force now. Nothing on the page changes a rule: each service still checks
its own, exactly as before. Stages 2 and 3 (below) will make it editable.

- **Who sees what.** A person sees their own agents and the household agent. Whoever manages Logos sees
  every agent on the dashboard. This is the same `owners` rule the rest of the dashboard uses
  (`agent_chat.may_use`), with the admin's wider view, as on Settings › Skills.
- **Desktop.** There is one grid per area: abilities down, agents across. A cell opens its details in the
  side panel.
- **Phone.** You see one agent at a time, chosen with the switch at the top (one button per agent). Its
  abilities are rows, and each row opens the same details in a sheet.
- **How strongly it holds.** Every cell has a mark for how strongly it is enforced (below), and a key
  explains the marks. The chips "All · Only told to the AI · Setting only" narrow the page to the cells
  of that strength: rows with no such cell go, and the other cells in a row are dimmed.
- **Details.** Each cell's details give:
  - what the level allows, in one sentence;
  - how strongly it holds: each part of what it promises, with its own strength and what enforces it,
    and anything the check does not catch;
  - where it is enforced (the service or sandbox rule);
  - where the value comes from (the agent's definition key, a `.local.yaml` file, the agent's Settings
    page, the Routines page or the household's add-ons);
  - for a fixed rule, why it can never be raised;
  - "Not changeable here yet".

```
GET /api/v2/permissions     {scale, agents: [{name, display_name, kind, yours}], areas: [{id, name,
                             abilities: [{id, name, cells: {agent: {level, allows, enforced, source,
                             locked, lock_reason, note, strength, parts: [{what, strength, where}],
                             gaps: [{what, strength, where}]}}}]}], strengths, admin, editable: false}
```

## The scale

| Level | Means |
| --- | --- |
| No access | It cannot see or do this. |
| Read | It can look, never change anything. |
| Suggest | It prepares; a person approves, or does it themselves. |
| Act and tell | It does it, then says what it did. |
| Act | It does it on its own, without saying each time. |

A **fixed rule** can never be raised by a setting today, because the code refuses it whatever an agent's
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

The mark is an icon, and the strength's name is in the cell's label, its tooltip, the key and the
details, so it never depends on colour alone. Told is tinted, because those are the rules to read twice.

### The strength of every row (3 Dec)

"off" means the cell is No access only because a setting is off: Setting. A person's agent and the
household agent can differ; both are given where they do.

| Row | Strength |
| --- | --- |
| Email: Read | Checked (its person's mailboxes only). Household agent: Locked (no token, `up` refuses a `mail:` on it). Off: Setting. |
| Email: Draft replies | Locked (no tool can save or send). Household agent: Locked. |
| Email: Send; Delete or move | Locked (read-only logins). |
| Calendar: Own, read | Checked. |
| Calendar: Own, change | Told: the write is Checked (own calendar only; never changes a repeating series), but "only when asked", "waits for its person's yes" and "says what it did" are Told. |
| Calendar: Household / Other, read | Checked (own household only). |
| Calendar: Household / Other, change | Told: adding is Checked; changing or cancelling another person's event waits for their OK, Checked by the calendar service from who added it (unstamped events, added before 3 Dec or on a phone, are not covered); "says what it did afterwards" is Told. |
| Calendar: People's own calendars | Checked (one household; busy times only for the household agent). |
| Calendar: Change people's calendars | Told: the agent itself is refused (Checked), but the other agent changing it only on its person's yes is Told. With no noticeboard: Checked. |
| Calendar: Suggestions from email | Told: drafts and trusted senders are Checked, but using drafts rather than adding directly is the job's instruction. |
| Lights; Scenes | Told: the domains and `exclude` are Checked; "only when asked" and "says what it did" are Told. |
| Quick commands | Checked (no model: Logos does it, lights only, with Undo). |
| Switches and fans; Locks, alarms, heating, covers, cameras | Checked (the house service's supported domains and never-list). |
| Household lists | Told (lists only and five new a day are Checked; "when asked" and "says" are Told). The household agent's prepared copy: Locked. |
| Personal lists | Told (its person's lists only is Checked). Household agent: Checked (refused). |
| Brain: its own | Locked (mounts). |
| Brain: the household's | Person's agent: Told (cannot open it: Locked; a person accepting the shared change: Told). Household agent: Locked. |
| Timers and alarms | Told ("when asked", "says"); what it can touch is Checked. |
| Speaker: Answers | Checked (voice print for a person's agent; every exchange in the chat). |
| Speaker: Speaks to guests | Household agent: Told ("the speaker may be a guest"; private details are still filtered, Checked). Person's agent: Checked. |
| Speaker: Says private things aloud | Checked: an answer that used a private tool (mail, its person's calendar, past chats, files, brain) is held back unless the recognised person's phone is home; speaking up, a private message is refused away from home. Not caught: facts the AI already remembers, and whether it marks a message private (Told). |
| Speaker: Speaks up unasked | Checked (quiet hours, limits). |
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
| Email | Read; Draft replies (Suggest, in chat only); Send and Delete or move (fixed: none) | mail service (`gateway/mail_service.py`), sandbox rule `mail`; read-only logins (Outlook Mail.Read, Gmail read without marking) | `mail.enabled`, `mail.person`, the mailboxes in Settings › Email; the household's `email` add-on |
| Calendar | Own, Household, Other: read and change; people's own calendars; changing them (fixed: only through their agent and their yes); suggestions from email | calendar service (`_full` on every change), sandbox rule `calendar`; the calendar rules (`souls/_shared/calendar.md`) say when to tell and when to wait for a yes | `calendar.enabled`, `calendar.person`, `calendar.free_busy`, the household it is in; `mail.calendar` and the `drafts` add-on |
| Lights & scenes | Lights, Scenes, Quick commands | house service (non-admin Home Assistant login), sandbox rules `house` and `fast_home` | `house.enabled`, `house.domains`, `house.exclude`; the `house` add-on |
| Switches & devices | Switches and fans; locks, alarms, heating, covers, cameras (both fixed: none) | house service (`SUPPORTED_DOMAINS`, `NEVER`) | not a setting |
| Lists | Household lists; Personal lists (fixed: never the household agent) | house service (`todo` lists, personal lists); prepared lists (a read-only copy for the household agent) | `house.domains: [todo]`; the `lists` add-on |
| Brain | Its own brain (Act); the household's brain (only the household agent; others ask it through the noticeboard) | the sandbox's mounts | every agent has one |
| Timers | Timers and alarms | timers (`gateway/timers_api.py`), sandbox rule `fast_home` | every sandboxed agent unless `timers: false` |
| Speaker | Answers at the speaker; Speaks to guests (fixed for a person's agent: only its person's voice, once learnt); Says private things aloud; Speaks up unasked | `gateway/voice_converse.py` (`voice_id`, `presence`), `gateway/speaker_say.py`, sandbox rule `speaker_say` | `speaker_name`, `speaker_wake`, `speaker_voice`, `speaker_say`; the `voice` add-on |
| Websites | Search and read the web (fixed: never the household agent); always-allowed sites; other sites (its people decide each one) | the web reader (privacy filter on what leaves), sandbox rule `web`; sandbox rules `logos_net_*`; network approvals | `web.enabled`; Settings › Sites |
| Skills | Make and use its own; take from the household's library; share (fixed: a person's action) | hermes's skills; the skills library, sandbox rule `skills_library` | every agent; `skills_library: false` opts out |
| Agent-to-agent | Messages; questions and reminders; asking for a shared change | the noticeboard (limits, households apart, shared changes only to the household agent), sandbox rule `noticeboard`; the noticeboard rules in the souls | `noticeboard: true`, `role` |
| Home network | Home network and devices (fixed: none); the homelab menu; homelab alerts (both fixed: household agent only) | the sandbox's network policy, proven within `infra/agent-image/boundary.yaml` at every start; the homelab gate; homelab alerts | `homelab.enabled`, `homelab.changes`, `homelab_alerts.enabled` |
| Model & compute | Local model; paid cloud models (fixed: none, the brain stays local); Ask Claude (each question approved) | the model gateway (`BRAIN_STAYS_LOCAL`, `require_local_only`); Claude Advisor, sandbox rule `advisor` | `model.*`; `advisor.enabled`, `advisor.person` |

Some levels rest on the agents' shared rules (the souls), not on a check in code. They are the cells
marked Told; the "Only told to the AI" filter lists them. Stage 2 is meant to turn those into checks
where one is possible.

## Where the code and the docs disagreed (found 3 Dec, while building this)

All but one were fixed the same day:

- **The household agent and email** (fixed). "The household agent never reads email" is now enforced in
  code: `mail_host.uses_mail` is false for it, the mail service is given no token for it (and refuses
  one marked household), and `scripts/logos-agent up` stops with an error if a `mail:` is added to it.
  The page shows it as No access, a fixed rule, Locked (no token, no sandbox rule).
- **Household calendar writes** (fixed 3 Dec). An agent's change to Household (and Other) was direct in
  code. The calendar service now stamps who added an event (`X-LOGOS-BY`) and refuses an agent's change
  to one another person added until that person OKs it through the noticeboard. Unstamped events
  (added before 3 Dec, or on a phone) are changed directly. "Says what it did afterwards" is still Told.
- **Mail tools** (fixed). `docs/mail.md` now says the `mail` rule lets through seven read tools,
  including `mail_for_calendar` and `mail_calendar_done`.
- **Calendar tools** (fixed). The `calendar` rule's comment (policy.yaml and boundary.yaml) said "six
  tools"; it lists 23.
- **The `changes` rule** (fixed). The rendered rule allowed only `GET /changes/**`, so the changes
  job's `POST /changelog` (the Docmost Changelog page) was refused since 30 Nov. It now allows both;
  the job logs a line when the post fails, and fills in the missed days of the last week by itself.
- **Stale comments** (fixed). policy.yaml's `house` comment said "household agent only", and the
  `fast_home` comment said it is removed without the lights; it is kept for timers.
- **`docs/house.md`** (fixed): `todo.get_items` is a read the service makes itself, not one of
  `SERVICES`; seven list tools plus two for personal lists; `water_heater` is in the "never" list.
- **Spend caps** (fixed). The `budget.monthly_usd` comments now say the cap is unused while paid models
  are refused, and boundary.yaml's unused `anthropic` rule is gone.
- **A stray key** (fixed). `agents/bere.yaml` had a `calendar: true` under `advisor:` that nothing read.

## Stage 2 and 3: making it editable

- **Stage 2: one table every service checks.**
  - Each area's levels move into one permissions table on the machine, next to the agents' settings.
    It is seeded from what this page shows today, so nothing changes on the day it is switched on.
  - Every service reads its answer from that one place, instead of from scattered definition keys:
    mail, calendar, house, web reader, noticeboard, speaker, timers.
  - The service functions this page calls today (`uses_mail`, `calendars_for`, …) become readers of the
    table. The pin tests become "the service obeys the table".
  - Fixed rules stay in code and cap the table: a level above the lock is refused, whatever the table says.
  - The rules that live only in the souls today get a check in code where one is possible.
- **Stage 3: editable here, per area.** A cell becomes a choice of the levels its ability allows, up to
  its lock:
  - A person changes their own agent's cells.
  - The household agent's cells need both its people, or whoever manages Logos.
  - Every change goes in the audit log and applies at the agent's next restart, as on its Settings page.
- **The first new abilities: email drafts and sending (E3).**
  - Email gets "Draft replies: Suggest (kept as a real draft in the mailbox)" and "Send: Suggest (a
    person presses Send)". Both need write scopes on the mailbox logins, so this is the first time the
    lock on Send would move, and only to Suggest.
  - They are added as new rows of the table from the start, not as new definition keys.
