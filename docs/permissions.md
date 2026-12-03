# Permissions (stage 1: a read-only overview)

**Settings › Permissions** shows, for every agent you may see, what it may read and do in each area of Logos.
It is worked out from the rules in force now. Nothing on the page changes a rule: each service still checks
its own, exactly as before. Stages 2 and 3 (below) will make it editable.

- **Who sees what.** A person sees their own agents and the household agent. Whoever manages Logos sees
  every agent on the dashboard. This is the same `owners` rule the rest of the dashboard uses
  (`agent_chat.may_use`), with the admin's wider view, as on Settings › Skills.
- **Desktop.** There is one grid per area: abilities down, agents across. A cell opens its details in the
  side panel.
- **Phone.** You see one agent at a time, chosen with the picker at the top. Its abilities are rows, and
  each row opens the same details in a sheet.
- **Details.** Each cell's details give:
  - what the level allows, in one sentence;
  - where it is enforced (the service or sandbox rule);
  - where the value comes from (the agent's definition key, a `.local.yaml` file, the agent's Settings
    page, the Routines page or the household's add-ons);
  - for a fixed rule, why it can never be raised;
  - "Not changeable here yet".

```
GET /api/v2/permissions     {scale, agents: [{name, display_name, kind, yours}], areas: [{id, name,
                             abilities: [{id, name, cells: {agent: {level, allows, enforced, source,
                             locked, lock_reason, note}}}]}], admin, editable: false}
```

## The scale

| Level | Means |
| --- | --- |
| No access | It cannot see or do this. |
| Read | It can look, never change anything. |
| Suggest | It prepares; a person approves, or does it themselves. |
| Act and tell | It does it, then says what it did. |
| Act | It does it on its own, without saying each time. |

A **lock** marks a fixed rule. No setting can raise it today, because the code refuses it whatever an
agent's definition says.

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

Some levels rest on the agents' shared rules (the souls), not on a check in code. The details say so:

- "Act and tell" on calendar changes, and waiting for a yes when someone else proposes a change.
- Private things at the speaker in a conversation.

Stage 2 is meant to turn those into checks.

## Where the code and the docs disagreed (found 3 Dec, while building this)

All but one were fixed the same day:

- **The household agent and email** (fixed). "The household agent never reads email" is now enforced in
  code: `mail_host.uses_mail` is false for it, the mail service is given no token for it (and refuses
  one marked household), and `scripts/logos-agent up` stops with an error if a `mail:` is added to it.
  The page shows it as No access, locked.
- **Household calendar writes** (not a bug, as decided). An agent's change to Household (and Other) is
  direct in code. The "owner's OK through the noticeboard" rule (30 Nov) is for other people's own
  calendars only.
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
