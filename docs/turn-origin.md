# Why a turn is running: the origin ticket

Agents switch lights, change calendars, set timers. A person asking, a timed job and a line of text inside an email all
start a turn that looks the same to the services. Logos gives each turn a signed **origin ticket** that says which kind of
start it was, and the calls that change things carry it. Logos issues and logs tickets; the services take the ticket off
and ignore it. One service reads a ticket: the calendar service, for the household agent's `list_events` (below). The routines door
reads and verifies one to record `asked` (see "Who made a routine"); nothing else refuses or holds anything for a ticket.

## The ticket

`urlsafe base64(compact JSON {agent, origin, turn, may, exp}) + "." + HMAC-SHA256` of that first part
(`gateway/origin_ticket.py`, standard library only, so a service can carry it as `gateway/noticeboard.py` is carried).

- **agent**: whose turn. `read` (`gateway/origin_ticket.py`) accepts a ticket only for the agent it names.
- **origin**: one of the table below.
- **turn**: hermes's own id of the turn, so the log and a ticket can be matched.
- **may**: for a routine, the families of action `allows` would let it do (lights, scenes, switches, vacuum, lists,
  calendar, timers, routines, noticeboard). Empty for everything else.
- **exp**: ten minutes after it was issued. A turn that runs longer asks for a new ticket (same session, same turn)
  when less than two minutes are left, so a slow local model does not lose its ticket in the middle of a turn.

The key is made from the alert key the way each agent's fast-home token is, with its own label (`origin-ticket`). It is
derived in the gateway (`Origins.signing_key` in `gateway/turn_origin.py`); only the calendar service also holds it, to
check the household agent's `list_events` (`origin_key` in its config; `logos-rotate alert-key` brings it up to date).

**A room with an outsider.** For a household agent's chat turn the gateway asks the chat server who is in the room
(joined or invited). A member who is outside the household (not one of its people, the agent, or a household person's own agent: see
[calendar.md](calendar.md), "Who makes a room outside"), or an answer it cannot get,
puts `mixed` in the ticket (and in the turn's row of the observe log, never the room). Who is outside is in
[calendar.md](calendar.md); a helper turn carries its parent's `mixed`. The key is read again whenever the alert key's
file is replaced. The calendar service then gives that agent its people's calendars as busy times only
([calendar.md](calendar.md)). A scheduled job, a noticeboard request, an unknown start and a missing ticket
get the same; a person or the speaker, in a room without outsiders, gets them in full.

## The origins

| Origin | A turn that starts... | Verified by |
| --- | --- | --- |
| `person:gary` | when Gary writes to the agent in the chat, puts ❓, ❔, 🔁 or 🔄 on a message, or writes in the dashboard chat | A chat message or a reaction: Logos reads the event from the chat server as the agent. Its sender must be one of the agent's people (the chat ids of the people added in Logos, and only those the agent serves; a name that merely looks like a person's does not count), it must be recent (12 hours at most), and no other session may have claimed that event. The dashboard chat: Logos registered the session itself when it started the run, for the signed-in person. |
| `speaker:assist_satellite.kitchen` | when someone speaks to the house speaker | Logos started the run itself and registered its session. Anyone in the room counts as the person, for everything: a guest or the TV included. |
| `accepted:12` | when a person presses Accept on noticeboard request 12 and the agent is asked to do it | Logos started the run itself, after the person's Accept. |
| `routine:a1b2` | the last step of a routine that waited for the model | Logos started the run itself. The ticket's `may` is every family when (a person made the routine, or an agent made it with `asked` true) and no agent has changed it since outside a person's own turn (`touched`, see "Who made a routine"); none otherwise. It records that fact; nothing checks it. |
| `job:<name>` | one of Logos's own timed jobs (the briefing, the mail check), hermes's own scheduler | Logos's record of the job (see "Timed jobs"): its name and the fingerprint of its instructions match, and the time fits. |
| `job:probe` | the speaker's voice probe (two fixed questions) | Logos registers it itself when it starts the probe (`run_probe` in `gateway/voice_converse.py`); no job record is read. |
| `job:other` | any other timed job: one an agent or a person made, one whose instructions changed, one that ran at a time its schedule does not give | Nothing: the name it gave is not believed. The log says why with one word. |
| `agent` | a message from an agent's chat account, this agent's own included (any account of the form Logos makes for an agent) | The sender of the chat event. A turn started by any of the four reaction emoji on one of the agent's own messages whose reaction event id was not learned offers that message, which verifies as `agent`. |
| `unknown` | anything else | A chat message nobody can vouch for, a replayed message, a helper whose parent has no origin, a chat server that cannot be reached. |

A helper (a sub-agent) has the origin of the parent turn that started it. A message that joins a turn already running
is taken by the plugin not to start one: the running turn keeps its ticket (read in `logos-agent:0.23.1`).

What a ticket is worth to a service (`allows` in `gateway/origin_ticket.py`): `person`, `speaker` and `accepted` would be ok
for every family; `routine` only for the families in its `may`; `job` (verified or `other`), `agent`, `unknown` and no ticket
would be refused. Nothing calls `allows`.

## How a turn gets its ticket

The agent's plugin `logos-origin` (`infra/agent-plugins/logos-origin`) does three small things, and holds a turn only as long as the waits below:

1. When hermes lets a chat message in (`post_gateway_admission`) it notes the message's event id, room and sender. It
   answers nothing, so the message goes on unchanged.
2. At the start of a turn (`pre_llm_call`) it asks Logos for a ticket on the door the sandbox may reach
   (`op: origin`, the same door as quick commands), sending the session, the turn, the platform, a helper's parent, and
   the **candidate events** of the conversation; for a timed job instead, the evidence below. Logos decides the origin from
   what it can check itself.
3. On each call that changes something (`pre_tool_call`) it puts the ticket in the call's `_origin` argument,
   **replacing whatever the model wrote there**. With no ticket it sets `_origin` to the empty string, so a model cannot
   supply one. If Logos cannot be reached the turn goes on without a ticket. The plugin relies on hermes keeping the
   model's own call in the conversation and passing the changed arguments only to the tool, so the model does not read the
   ticket back (read in `logos-agent:0.23.1`; the repo cannot show it).

The waits: the plugin waits up to its `TIMEOUT` (5 s) for each ask. The gateway gives up on the chat server at
`MATRIX_WAIT_S` (8 s), which is longer than the plugin's wait, so a slow chat server means no ticket at all (`_origin`
empty) from 5 s on. `unknown` comes from a quick failure (`matrix_down`, `no_login`, `not_found`). An `unknown` ticket, or none, is asked for again after `RETRY_UNKNOWN_S` (15 s), at the next
gated call.

The calls that carry it: the house (`set_lights`, `activate_scene`, `set_switches`, `clean_rooms`, `vacuum_control`, `control_device`, the
list changes `add_items`, `create_list`, `change_item`, `move_item`, `tick_items`, `remove_items`, `move_list`,
`delete_list`), the calendar (`add_event`, `update_event`, `cancel_event`, `protect_rest`,
`accept_draft`, `undo_draft`), timers (`set_timer`, `cancel_timer`), routines (`create_routine`, `change_routine`,
`delete_routine`) and the noticeboard (`send_message`, whose answers are the kind `answer`). Each service takes
`_origin` off at its one entry point, before any tool sees the arguments, so a call with it behaves exactly as a call
without. Timers and routines are served by Logos itself: the ticket goes in the body to the door. The timers' door takes it off;
the routines' door reads it (who made the routine, below).

### Which message a turn answers

The plugin does not decide which admitted message a turn answers; it offers candidates and Logos picks. The candidates are
the conversation's admitted events not taken, at most five: the session's last event again when the turn re-sends
it, then the messages whose words the turn holds (newest first), then the others from the last half hour (oldest first).
The plugin tags each with how it was found, one of `again` (the session's last event), `reaction` (a person's reaction found in the `words` or `recent` group; one found as the
session's last event is tagged `again`), `words` or `recent` (the rest). Logos fetches them in that order, as the agent, and the first that verifies as one of the agent's people and is not
claimed by another session is the turn's; it says which, and the plugin marks that one taken and asks about it alone, with
its tag, when it renews. For a `person` turn settled by a chat event, the gateway keeps the picked event's tag in the observe log as `how`.
A candidate with no tag is accepted and leaves no `how`.
Because the rest are accepted, a turn that no message started can take a person's unrelated message from the last 30
minutes as its start; the page counts how often a turn was matched that way (`recent`). When none verifies nothing is guessed: the turn is `agent` if a candidate came from an agent's account,
else `unknown` with the first candidate's reason. At most five chat-server fetches for each ask; an `unknown` ticket is
asked again after `RETRY_UNKNOWN_S`.

A turn started by ❓, ❔, 🔁 or 🔄 has no message of the person's behind it, only their reaction. `logos-reactions` learns
the reaction's own event id from hermes's handler (all four are in `COMMANDS`; 🔁 and 🔄 are also in `RESEND`, the
fallback when the reacted message is not the agent's own) and tells `logos-origin` (through `logos_note.py`, beside the
plugins), which offers that event, marked as a reaction. Logos accepts it as a person's only when the chat server says it
is an `m.reaction` whose sender is one of the agent's people. When the reaction's own event id was not learned:

- any of the four on one of the agent's own messages offers that message, which verifies as `agent`;
- 🔁 or 🔄 on the person's own message sends it again under an id with `#again-` in it, which the gateway's event pattern
  rejects, so the turn is `unknown` (`bad_event`).

A turn hermes re-sends after the model server was off (`/retry` from `logos-waitlist`) has the same words as when first sent, so
its candidate is the session's last event, which the same session may claim again. If the agent restarted in between, the
plugin does not know the message and the turn is `unknown`.

## Who made a routine

A routine an agent makes or changes through the door (`create_routine`, `change_routine`) carries the turn's ticket in
the body. Logos reads and checks it there (`routines_api.asked_by_person`) and records on the routine
`by: {kind: "agent", name, asked: true | false}`: `asked` is true when the ticket is a person's, the speaker's or an
accepted request's. A change by an agent leaves `by` and is kept beside it as `touched`, the same record for that turn;
a person's change at the page takes `touched` off. A routine with no `asked` reads as false. The ticket of a parked
routine step has every family in `may` when (a person made the routine, or an agent made it with `asked` true) and no
agent has changed it since outside a person's own turn (`touched` has `asked` true or is absent); none otherwise
(`gateway/routine_waits.py`). This records a fact; nothing is refused for it.

## Timed jobs

The schedule stays with the agents (hermes cron, inside each agent); Logos holds the authoritative record of each job
(`gateway/job_records.py`, `job-records.json` beside the other files). For each agent and job: its name, a **fingerprint**
(sha256) of its instructions (the prompt text, and the names of its pre-run and monitor scripts), its schedule as written
and time zone, the `script` and `monitor_script` names, `made_by` and `at` (when the record was written); an `agent` record
also holds the job's `id`:

- `logos`: one of Logos's own jobs (`MANAGED_JOBS` in `gateway/agent_runtime.py`). `sbx` there is the one place Logos
  creates a job (every `hermes cron create` it runs); it writes the record from the command it runs, so the record is what was installed. `up` creates
  each job again, so every record is refreshed, and ends by dropping the records of Logos's jobs the agent does not have, except those of its paused jobs, which stay.
  A command that cannot be read with certainty leaves no record, and its job is then `job:other`.
- `agent`: a job an agent or a person made, kept by id when someone opens that job's detail (the Routines page reads one
  job's definition from the agent's `jobs.json`: name, schedule, fingerprint). Only jobs opened on the page are known, and
  at most `MAX_AGENT_JOBS` (200) per agent are kept, the oldest dropped first. No approval is attached to a record.

**The evidence.** At the start of a job's turn the plugin sends: `job` (hermes's name for the job), `job_id`,
`fingerprint`, `source` (`builtin`: the ticker, `direct`: a manual run) and `scheduled_instant` (the occurrence the run
was started for). The plugin relies on `cron.execution_identity.current_cron_execution()` for the name, id, source and
instant (hermes's own record of the run), and on `cron.jobs.get_job` for the job definition hermes stores for that id (its
`prompt`, `script` and `monitor_script`) that the fingerprint is made from, never the turn's message, which has the
script's output and other wrapping around the prompt (both read in `logos-agent:0.23.1`; the repo cannot show them). A job
whose definition cannot be read sends no fingerprint.

**The decision** (`Origins.claim`, platform `cron`; never `unknown`, never more than a job):

| Result | When |
| --- | --- |
| `job:<name>` | Logos has a `logos` record of that name for that agent, the fingerprint equals the record's, and the time is plausible. The log row says `verified`, and `timed` when the time was checked. |
| `job:other`, `no_record` | No `logos` record of that name for that agent, or no fingerprint was sent. |
| `job:other`, `changed` | A record of that name exists and the fingerprint differs: the job's instructions or script are not what Logos installed. |
| `job:other`, `off_time` | The fingerprint matches but the time does not (below). |

**Time.** A manual run (`source` `direct`) has no scheduled time and passes unchecked. Any other run must name an
occurrence of the job's schedule, in the job's time zone, no more than three hours before the turn (a job can wait behind
people's chats for the one model, and hermes catches a missed run up) and no more than two minutes ahead. Only what the
standard library can evaluate is checked: a five-field cron line of numbers, `*`, lists, ranges and steps, with a time zone
the machine knows. For any other schedule (an interval, a name such as `MON`, `@daily`, a missing time zone) the time is not
checked, only the fingerprint, and the log row has no `timed`. A job caught up more than three hours after its time reads `off_time`.
When a run that is not manual has no `scheduled_instant`, or one that cannot be read, the job is `off_time` whatever its
schedule (`job_records.plausible`).

The log gets fixed words only. For a job turn with a reason word (`no_record`, `changed`, `off_time`), the job's name is
kept as `named` when it is one of Logos's own. The page counts only the `changed` ones, as jobs whose instructions changed.

## What Logos keeps

- `origin-claims.json` beside the request records: for each claimed chat event a hash, the hash of the session that
  claimed it, when, and the origin. It refuses a second session the same event for 24 hours. The same session may claim
  it again for 12 hours: a long turn's new ticket, or a message that waited while the model server was off and is sent
  again. No chat id, session id or message is in the file.
- `job-records.json` beside it: Logos's record of each agent's jobs (above): names, fingerprints, schedules, time zones,
  script names, `made_by`, `at`, and the `id` of an `agent` record. No prompt text.
- `origin-observe.jsonl` beside it, kept 14 days. Each row holds only these fields (`turn_origin.clean`): `at` (when),
  `agent` (the agent's name), `origin` (the kind), `platform`, `turn` (the turn id) and, when they apply:
  `why`: one fixed word for why a turn is `unknown`, or for a `job:other` one of `no_record`, `changed`, `off_time`;
  `job` (a job turn only): its name when it is one of Logos's own, else the word `other`. A `job:probe` row keeps
  `job: "probe"` though it matches no record (`job_label`);
  `verified` and `timed` (a job turn): whether the job matched Logos's record and whether its time was checked;
  `named` (an unmatched job turn): the name of Logos's own job, kept whenever the row has a reason word;
  `whom`: who asked (the person's username, the speaker, the request or the routine; `person`, `speaker`, `accepted`
  and `routine` turns);
  `session`: the session id;
  `how` (a `person` turn settled by a chat event): one of `again`, `words`, `reaction`, `recent`;
  `background` (a `person` turn in a group that agents follow): how many messages of background the turn was given, `-1` when the room's history could not be read; never what they said;
  `renewal`: true on a row that is a renewed ticket.
  The session id is kept only when it fits `_SESSION` and is cut at 120 characters.
  It is, by kind of start: the speaker `voice-<agent>-<device>-<date>`, with a restart suffix `-r<time>` when the agent
  or the speaker restarted that day (`voice_converse.session_for`); a dashboard chat `web-<user id>-<chat id>`
  (`agent_chat.session_id_for`); a noticeboard accept `web-<user id>-noticeboard-<request id>`; a routine step
  `routine-<agent>-<row id>`; the voice probe `voice-probe-<agent>-<time>`; a Matrix chat and a timed job, the agent
  runtime's own session id. Never message text, a Matrix room id, an event id, a chat id or a free-text name. A row is kept
  for 14 days and the file holds at most `MAX_ROWS` (4000) rows, so a busy log holds less than 14 days.

## Seeing it: How turns start

Settings › Permissions › **How turns start** (`#/settings/permissions/origins`), for whoever manages Logos and a household's
admin (their household's agents): for each agent the turns of the last 7 days and of the last 24 hours by kind, why some
were `unknown`, how the message that settled a person's turn was matched (**Same words**, **Sent again**, **A reaction**,
**Only a recent message**, shown only when there is data), and which timed jobs ran: Logos's own by name, **Other jobs**, and **Instructions changed**, the number of
Logos's own jobs that ran with instructions that were not the ones it installed. A turn counts once, as its last ticket said; a renewal is not a turn.
Counts only, from `GET /api/v2/permissions/origins`: no turn id, no person.

## Limits. Read these.

- The agent has a terminal. A model that deliberately runs code can read its own token, ask for tickets with a made-up
  session id, or replay a ticket it has seen within its ten minutes. A service could use a ticket to tell a turn that misreads an email as an
  order from a person's ask; no service refuses a call for a ticket, so nothing is stopped, and a ticket would not stop an agent set
  on cheating.
- A turn a person started is the person's, whatever it reads next. "Summarise my inbox" followed by an email that says
  "start the vacuum" has a `person` ticket. The web check (`web-confirm.md`) narrows this for the web only.
- Timed jobs get `job` and no more, even a job a person asked for. Which jobs may do what is not decided by the ticket.
- The job evidence comes from inside the agent. A model that deliberately runs code in its agent could present an approved
  job's name and fingerprint. The record only labels the turn: a changed or invented job reads `job:other` instead of one of Logos's own; a
  determined attacker could still present a matching name and fingerprint.
- The fingerprint covers the prompt and the names of the scripts, not what a script does when it runs, and not the text a
  person adds to one manual run.
- Only jobs Logos installs have a record; a job someone made is `job:other` and is known to the gateway only after its
  detail has been opened. Nothing is held or refused for any of this.
- The time check is an extra limit on a claim the agent itself supplies; it does not run for manual runs, and not for
  schedules the standard library cannot evaluate.
- A chat turn that no message started can take a person's unrelated message from the last 30 minutes as its start (the
  `recent` candidates), as a photo with no words is. The page counts how often a turn was matched that way.
- A re-sent message whose conversation started a new session, or whose agent restarted, in between is `unknown`: the
  plugin does not know the message. A reaction turn is `agent` or `unknown` when the reaction's event id could not be
  learned (see "Which message a turn answers").
- A message that joins a running turn is not checked at all; the turn's ticket stands.
- The speaker is anyone in the room.
- Anyone signed in on a person's devices counts as the person.
- When the chat server is slow, a chat turn has no ticket from the plugin's `TIMEOUT` (5 s), before the gateway's
  `MATRIX_WAIT_S` (8 s); when it fails quickly (`matrix_down`, `no_login`, `not_found`) the ticket is `unknown`. The plugin
  asks again at its next gated call after `RETRY_UNKNOWN_S`.
- The plugin keeps the last 20 admitted messages of a conversation; a message beyond those 20 is not a candidate.
- Only the calls listed under "The calls that carry it" carry a ticket.
- A registered session keeps its origin for `REGISTER_S` (12 hours), so any other turn in the same speaker, dashboard or
  accepted-request session has it. The speaker's session is per device per day.
- `accepted:` covers whatever the accepted request's text asks, and another agent writes that text.
- The gateway's registry and issued-origins map are in memory: after a gateway restart, helpers of earlier turns and
  follow-ups in registered sessions are `unknown`.
- The plugin holds recent chat messages' words in memory to match turns; they are never sent or logged.
- An agent whose jobs were not installed by an `up` that writes records has none: its jobs read `no_record`.
- Every agent in a sandbox reaches the door for its tickets, with the lights and timers only those that have them: an agent
  without them is given the door for `op: origin` alone (`LOGOS_FAST_HOME_SCOPE=origin`, and the door refuses it every other
  op). An agent outside a sandbox has no door and no ticket.
