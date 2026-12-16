# Why a turn is running: the origin ticket

Agents switch lights, change calendars, set timers. A person asking, a timed job and a line of text inside an email all
start a turn that looks the same to the services. Logos gives each turn a signed **origin ticket** that says which kind of
start it was, and the calls that change things carry it. Logos issues and logs tickets; the services take the ticket and
ignore it, so nothing is refused for it yet.

## The ticket

`urlsafe base64(compact JSON {agent, origin, turn, may, exp}) + "." + HMAC-SHA256` of that first part
(`gateway/origin_ticket.py`, standard library only, so a service can carry it as `gateway/noticeboard.py` is carried).

- **agent**: whose turn. A ticket for one agent is no good for another.
- **origin**: one of the table below.
- **turn**: hermes's own id of the turn, so the log and a ticket can be matched.
- **may**: for a routine, the families of action it may do (lights, scenes, switches, vacuum, lists, calendar, timers,
  routines, noticeboard). Empty for everything else.
- **exp**: ten minutes after it was issued. A turn that runs longer asks for a new ticket (same session, same turn)
  when less than two minutes are left, so a slow local model does not lose its ticket in the middle of a turn.

The key is made from the alert key the way each agent's fast-home token is, with its own label (`origin-ticket`), so a
service holds only that key, never the alert key and never an agent's token.

## The origins

| Origin | A turn that starts... | Verified by |
| --- | --- | --- |
| `person:gary` | when Gary writes to the agent in the chat, puts ❓ or 🔁 on a message, or writes in the dashboard chat | A chat message or a reaction: Logos reads the event from the chat server as the agent. Its sender must be one of the agent's people (the chat ids of the people added in Logos, and only those the agent serves; a name that merely looks like a person's does not count), it must be recent (12 hours at most), and no other session may have claimed that event. The dashboard chat: Logos registered the session itself when it started the run, for the signed-in person. |
| `speaker:assist_satellite.kitchen` | when someone speaks to the house speaker | Logos started the run itself and registered its session. Anyone in the room counts as the person, for everything: a guest or the TV included. |
| `accepted:12` | when a person presses Accept on noticeboard request 12 and the agent is asked to do it | Logos started the run itself, after the person's Accept. |
| `routine:a1b2` | the last step of a routine that waited for the model | Logos started the run itself. The routine's `may` is every family when a person made the routine, or an agent made it in a turn a person started (see "Who made a routine"); none otherwise. |
| `job:<id>` | a timed job (the briefing, the mail check, a reminder), hermes's own scheduler | Only the platform and the session id (`cron_<job id>_<time>`), which the agent's own plugin reports. Nothing more than a job is granted. |
| `agent` | a message from another agent's chat account | The sender of the chat event. |
| `unknown` | anything else | A chat message nobody can vouch for, a replayed message, a helper whose parent has no origin, a chat server that cannot be reached. |

A helper (a sub-agent) has the origin of the parent turn that started it. A message that joins a turn already running
does not start one: the running turn keeps its ticket.

What a ticket is worth to a service (`allows` in `gateway/origin_ticket.py`): `person`, `speaker` and `accepted` are ok
for every family; `routine` only for the families in its `may`; `job`, `agent`, `unknown` and no ticket are refused.
Nothing calls `allows` yet.

## How a turn gets its ticket

The agent's plugin `logos-origin` (`infra/agent-plugins/logos-origin`) does three small things, and never blocks a turn:

1. When hermes lets a chat message in (`post_gateway_admission`) it notes the message's event id, room and sender. It
   answers nothing, so the message goes on as before.
2. At the start of a turn (`pre_llm_call`) it asks Logos for a ticket on the door the sandbox may reach
   (`op: origin`, the same door as quick commands), sending the session, the turn, the platform, a helper's parent, and
   the **candidate events** of the conversation. Logos decides the origin from what it can check itself.
3. On each call that changes something (`pre_tool_call`) it puts the ticket in the call's `_origin` argument,
   **replacing whatever the model wrote there**. With no ticket it sets `_origin` to the empty string, so a model cannot
   supply one. If Logos cannot be reached the turn goes on without a ticket. hermes keeps the model's own call in the
   conversation and passes the changed arguments only to the tool, so the model does not read the ticket back.

The calls that carry it: the house (`set_lights`, `activate_scene`, `set_switches`, `clean_rooms`, `vacuum_control`, the
list changes `add_items`, `create_list`, `change_item`, `move_item`, `tick_items`, `remove_items`, `move_list`,
`delete_list`), the calendar (`add_event`, `update_event`, `cancel_event`, `protect_rest`,
`accept_draft`, `undo_draft`), timers (`set_timer`, `cancel_timer`), routines (`create_routine`, `change_routine`,
`delete_routine`) and the noticeboard (`send_message`, whose answers are the kind `answer`). Each service takes
`_origin` off at its one entry point, before any tool sees the arguments, so a call with it behaves exactly as a call
without. Timers and routines are served by Logos itself: the ticket goes in the body to the door. The timers' door takes it off;
the routines' door reads it (who made the routine, below).

### Which message a turn answers

The plugin does not decide which admitted message a turn answers; it offers candidates and Logos picks. The candidates are
the conversation's admitted events not yet taken, at most five: the session's last event again when the turn re-sends
it, then the messages whose words the turn holds (newest first), then the others from the last half hour (oldest first).
Logos fetches them in that order, as the agent, and the first that verifies as one of the agent's people and is not
claimed by another session is the turn's; it says which, and the plugin marks that one taken and asks about it alone when
it renews. When none verifies nothing is guessed: the turn is `agent` if a candidate came from another agent's account,
else `unknown` with the first candidate's reason. At most five chat-server fetches for a turn.

A turn started by ❓ or 🔁 has no message of the person's behind it, only their reaction. `logos-reactions` learns the
reaction's own event id from hermes's handler and tells `logos-origin` (through `logos_note.py`, beside the plugins),
which offers that event, marked as a reaction. Logos accepts it as a person's only when the chat server says it is an
`m.reaction` whose sender is one of the agent's people. For 🔁 on a person's own message the re-sent turn is built with an
id of its own; the candidate is still the reaction.

A turn hermes re-sends after the model server was off (`/retry` from `logos-waitlist`) has the same words as before, so
its candidate is the session's last event, which the same session may claim again. If the agent restarted in between, the
plugin no longer knows the message and the turn is `unknown`.

## Who made a routine

A routine an agent makes or changes through the door (`create_routine`, `change_routine`) carries the turn's ticket in
the body. Logos reads and checks it there (`routines_api.asked_by_person`) and records on the routine
`by: {kind: "agent", name, asked: true | false}`: `asked` is true when the ticket is a person's, the speaker's or an
accepted request's. A change by an agent leaves `by` and is kept beside it as `touched`, the same record for that turn;
a person's change at the page takes `touched` off. A routine from before has no `asked`, which reads as false. A
parked routine step then runs with every family when a person made the routine at the page or `asked` is true, and no
agent has changed it since outside a person's own turn; with none otherwise. This records a fact; nothing is refused for it.

## What Logos keeps

- `origin-claims.json` beside the request records: for each claimed chat event a hash, the hash of the session that
  claimed it, when, and the origin. It refuses a second session the same event for 24 hours. The same session may claim
  it again for 12 hours: a long turn's new ticket, or a message that waited while the model server was off and is sent
  again. No chat id, session id or message is in the file.
- `origin-observe.jsonl` beside it, kept 14 days: for each ticket, the agent's name, the kind of origin, the platform,
  the turn id, when the origin is `unknown` one fixed word for why and, for a `job`, its name when it is one of Logos's own
  jobs (the managed jobs of `gateway/agent_runtime.py` and the voice probe), else the word `other`. The ticket itself says
  `job:<name>`. It also keeps the session and who asked (the person's username, the speaker, the request or the routine). Never a message, a chat id or a free-text name.

## Seeing it: How turns start

Settings › Permissions › **How turns start** (`#/settings/permissions/origins`), for whoever manages Logos and a household's
admin (their household's agents): for each agent the turns of the last 7 days and of the last 24 hours by kind, why some
were `unknown`, and which of Logos's own jobs ran. A turn counts once, as its last ticket said; a renewal is not a turn.
Counts only, from `GET /api/v2/permissions/origins`: no turn id, no person.

## Limits. Read these.

- The agent has a terminal. A model that deliberately runs code can read its own token, ask for tickets with a made-up
  session id, or replay a ticket it has seen within its ten minutes. A ticket stops a turn that misreads an email as an
  order; it does not stop an agent set on cheating.
- A turn a person started is the person's, whatever it reads next. "Summarise my inbox" followed by an email that says
  "start the vacuum" has a `person` ticket. The web check (`web-confirm.md`) narrows this for the web only.
- Timed jobs get `job` and no more, even a job a person asked for. Which jobs may do what is not decided by the ticket.
- A re-sent message whose conversation started a new session, or whose agent restarted, in between is `unknown`: the
  plugin no longer knows the message. A reaction turn is `unknown` when the reaction's event id could not be learned.
- A message that joins a running turn is not checked at all; the turn's ticket stands.
- The speaker is anyone in the room.
- Anyone signed in on a person's devices counts as the person.
- When the chat server is slow or down, a chat turn's ticket is `unknown`; the plugin asks again at its next gated call.
- A timed job's id is hermes's, not its name. The log names a job only when the runtime gave a name that is one of Logos's own.
- Every agent in a sandbox reaches the door for its tickets, with the lights and timers only those that have them: an agent
  without them is given the door for `op: origin` alone (`LOGOS_FAST_HOME_SCOPE=origin`, and the door refuses it every other
  op). An agent outside a sandbox has no door and no ticket.
