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
| `person:gary` | when Gary writes to the agent in the chat, or in the dashboard chat | A chat message: Logos reads the event from the chat server as the agent. Its sender must be one of the agent's people (the chat ids of the people added in Logos, and only those the agent serves; a name that merely looks like a person's does not count), it must be recent (12 hours at most), and no other session may have claimed that event. The dashboard chat: Logos registered the session itself when it started the run, for the signed-in person. |
| `speaker:assist_satellite.kitchen` | when someone speaks to the house speaker | Logos started the run itself and registered its session. Anyone in the room counts as the person, for everything: a guest or the TV included. |
| `accepted:12` | when a person presses Accept on noticeboard request 12 and the agent is asked to do it | Logos started the run itself, after the person's Accept. |
| `routine:a1b2` | the last step of a routine that waited for the model | Logos started the run itself. The routine's `may` is every family when a person made the routine, none when an agent did. |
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
   the event of the message the turn answers. Logos decides the origin from what it can check itself.
3. On each call that changes something (`pre_tool_call`) it puts the ticket in the call's `_origin` argument,
   **replacing whatever the model wrote there**. With no ticket it sets `_origin` to the empty string, so a model cannot
   supply one. If Logos cannot be reached the turn goes on without a ticket.

The calls that carry it: the house (`set_lights`, `activate_scene`, `set_switches`, `clean_rooms`, `vacuum_control`, the
list changes `add_items`, `create_list`, `change_item`, `move_item`, `tick_items`, `remove_items`, `move_list`,
`delete_list`), the calendar (`add_event`, `update_event`, `cancel_event`, `protect_rest`,
`accept_draft`, `undo_draft`), timers (`set_timer`, `cancel_timer`), routines (`create_routine`, `change_routine`,
`delete_routine`) and the noticeboard (`send_message`, whose answers are the kind `answer`). Each service takes
`_origin` off at its one entry point, before any tool sees the arguments, so a call with it behaves exactly as a call
without. Timers and routines are served by Logos itself: the ticket goes in the body to the door, and is taken off there.

## What Logos keeps

- `origin-claims.json` beside the request records: for each claimed chat event a hash, the hash of the session that
  claimed it, when, and the origin. It refuses a second session the same event for 24 hours. The same session may claim
  it again for 12 hours: a long turn's new ticket, or a message that waited while the model server was off and is sent
  again. No chat id, session id or message is in the file.
- `origin-observe.jsonl` beside it, kept 14 days: for each ticket, the agent's name, the kind of origin, the platform,
  the turn id and, when the origin is `unknown`, one fixed word for why. Never a message, a person's name or a chat id.

## Limits. Read these.

- The agent has a terminal. A model that deliberately runs code can read its own token, ask for tickets with a made-up
  session id, or replay a ticket it has seen within its ten minutes. A ticket stops a turn that misreads an email as an
  order; it does not stop an agent set on cheating.
- A turn a person started is the person's, whatever it reads next. "Summarise my inbox" followed by an email that says
  "start the vacuum" has a `person` ticket. The web check (`web-confirm.md`) narrows this for the web only.
- Timed jobs get `job` and no more, even a job a person asked for. Which jobs may do what is not decided by the ticket.
- A reaction that starts a turn (❓ or 🔁 on a message) and a re-sent message whose conversation started a new session in
  between are `unknown`: no chat message is behind them that Logos can check.
- A message that joins a running turn is not checked at all; the turn's ticket stands.
- The speaker is anyone in the room.
- Anyone signed in on a person's devices counts as the person.
- When the chat server is slow or down, a chat turn's ticket is `unknown`; the plugin asks again at its next gated call.
- A timed job's id is hermes's, not its name.
