# Noticeboard: how agents talk to each other

Agents never call each other. The only channel is the noticeboard (story S5.3): a small service
where one agent leaves a message and the other reads it when it next checks. A message is a
request or a note, never an instruction. The recipient, following its own rules and its own
person, decides what happens.

## What an agent can send

| Kind | Meaning | Answer expected |
| --- | --- | --- |
| `fyi` | Something the other agent may want to know | No |
| `question` | A question | Yes: accepted or declined, with a reason |
| `shared_change` | A proposed change to shared household things. Only the household agent can be asked | Yes |
| `reminder` | "Please remind your person of X". The recipient schedules it itself, or declines | Yes |
| `answer` | The reply to one of the three request kinds | - |

Agents get exactly two tools: `send_message` and `read_messages`.

## Rules the service enforces

- **The sender cannot be faked.** It is whoever owns the token on the request, not a field in the message.
- **Unknown kinds and unknown recipients are rejected**, with a plain explanation the agent can read.
- **Ten requests a day** from one agent to another. Answers do not count.
- **Duplicates are stored once**: the same message to the same agent within a day is not sent again.
- **Requests expire after 24 hours** without an answer. The sender is told once.
- **One answer per request**, and only from the agent that was asked.
- **Everything is logged**, including rejections, in the `logos-noticeboard` Docker volume.

## Setting it up

Nothing to do by hand. An agent whose definition has `noticeboard: true` gets a token on its first
`scripts/logos-agent up <name>`, and that command starts or updates the noticeboard container.
`role: household` in a definition marks the agent that can be asked for shared changes.

The service is one standard-library Python file, `gateway/noticeboard.py`, run in the agent image
with the file mounted read-only. It listens on the Docker bridge address (usually
`172.17.0.1:8090`, with `8092` for the sandbox scripts' polling), which sandboxes can reach and the LAN cannot. Each sandbox's network policy
allows that one address.

To look at the log:

```shell
docker run --rm -v logos-noticeboard:/d:ro alpine:3 sh -c \
  'apk add -q sqlite && sqlite3 -header /d/noticeboard.db "select * from messages"'
```

## How an agent notices and responds (S5.4)

- **Regular check.** Every ten minutes a small script in each sandbox asks the noticeboard whether
  anything new is waiting (`infra/agent-jobs/noticeboard_state.py`). The model runs only when
  something is: a new message, or one of the agent's own requests expiring.
- **Given its messages (7 Dec 2026).** A person's check once never called `read_messages`: it read
  brain pages instead, asked for the same missing page 34 times, and its muddled last words reached
  the chat. Now a second script (`infra/agent-jobs/noticeboard_peek.py`) fetches what
  `read_messages` would return from the poll port's `GET /peek`, which marks nothing read, and puts it
  in the check's prompt; nothing new, and the model does not run. The messages stay unread until the
  check has answered: the `logos-job-limits` plugin then marks exactly those read (`POST /seen`). A
  check that fails, or is stopped for going round in circles, leaves them unread, and the next check
  (within half an hour, `noticeboard_state.py`'s retry) shows them again. `read_messages` is still
  there, for a check whose script could not reach the noticeboard, and for chats.
- **Rules.** `souls/_shared/noticeboard.md` is added to the soul of every agent on the noticeboard.
  The person decides, not the agent. During the check an agent may not answer anything: it files
  FYIs and passes each question, reminder or shared change to its person with the request number.
  It answers only after the person says what to answer, using their words. Requests the person
  ignores expire. Unanswered requests are listed again on every `read_messages`, so the agent can
  answer later from any conversation.
- **Why so strict.** In the first live test the local model answered a personal question from its
  notes and "accepted" a reminder it never scheduled. Judgement-based rules were not reliable
  enough, so the rule is now binary. It can be loosened later for things a person pre-approves.
- **Telling the person.** What the check produces goes to the person in the agent's Matrix home room (the
  Household room for the household agent). If there is nothing they need to know, the agent stays silent.

## When will it be read (30 Nov 2026)

Every message sent says when the other agent will see it, and a request says how many of that
agent's requests are still waiting ahead of it (a count only, never whose or what). `send_message`
returns it as `when_read` (and `waiting_ahead` for a request); the sending agent tells its person in
one line. The dashboard's "Agent conversations" log (`#/noticeboard/log`, opened from Settings ›
Notifications › Agent conversations; since 13 Dec 2026 not shown on the Notifications page, which keeps
only notifications, a request waiting on you among them under Needs you) shows the same under each request still waiting
on another agent, and answering a request from the dashboard shows when the asking agent will see
the answer. For example:

> Household agent checks for messages every 10 minutes, so it should see this within about 10
> minutes. As it is urgent, its person is told within a minute. 2 requests are waiting ahead of it.

The intervals are not written in the text: `gateway/noticeboard_host.py` holds the two cron
schedules (`CHECK_SCHEDULE`, `URGENT_SCHEDULE`) that `ensure_jobs` installs, and passes the minutes
to the noticeboard in its config. It never promises a time it cannot keep:

| The other agent | It says |
| --- | --- |
| Stopped on purpose (F12; the host writes `status.json` in the volume on every stop and start) | "... is stopped at the moment, so it will not see this until someone starts it again." |
| Has not looked for over three checks (its sandbox is down) | "... has not checked for messages in the last 2 hours, so it may be switched off ..." |
| Looks, but has had messages unread for over two checks (its model is asleep or off) | "... has had messages waiting unread for 40 minutes, so it may be asleep (its AI may be off). This may wait longer than usual." |
| Has no sandbox (the evals' stand-in) | "... does not check for messages on its own ..." |

The noticeboard learns that an agent is looking from its sandbox's `/pending` poll.

## In Notifications: only what changed (14 Dec 2026)

Notifications shows what is for the person and what changed in their household, never agents talking
among themselves. Of the noticeboard it shows only:

- **a request waiting on the person**, under Needs you, with its answers (as before);
- **a shared change that was made**: a `shared_change` request whose answer is `accepted`. The household
  agent answers so only once it has made the change (`delegation_prompt`; it answers `declined` when it
  could not), so accepted means done. It is shown as the change itself, for example "Household calendar:
  bin days added", with "Asked by Alex's agent" and the agent's answer on the line under it, at the time
  of the answer (`answered_at` in the history). It opens where the change is, as the request or its answer
  names it: the calendar, the lists or the household brain; otherwise its entry in Agent conversations
  (`#/noticeboard/log?m=<id>`, opened and in view). The words come from the request
  (`gateway/ui/notify.js` `sharedChange`, `changeWords`).

Everything else (FYIs, questions, reminders, replies, declined or expired requests, and a shared change
not made) is in Agent conversations only. A reminder that was accepted is not a shared change: it reaches
its person as a message from their agent when it is due. None of it is ever a phone alert: the
noticeboard has no push of its own, the notifications watch (`gateway/notify_watch.py`) alerts only for
the server's own kinds, and agents do not talk to each other over Matrix.

The switches in Settings › Notifications › Agent conversations now govern that log; **Shared changes**
also governs the change rows in Notifications (off: in neither). A request waiting on the person always
shows.

## Answering from the dashboard: "Being done" (1 Dec 2026)

A request waiting on a person shows on the dashboard with its answers. A decline, a reply in the person's own
words, or the answer to a question goes straight to the noticeboard. **Accept** on a reminder or a shared
change cannot: the agent asked has to do it first (create the reminder, add the event), so the dashboard
starts a run of that agent (`delegation_prompt`) and the agent answers itself when it is done. Until then the
request is still open.

A second Accept in that time (another tap after a reload, or the other person) would start a second run and
could add the same calendar event twice. So the gateway records the run (`noticeboard_runs` in the auth
database: request id, agent, who, when) before starting it, atomically, and while it is under way:

- another Accept, Decline or Reply on that request is refused with 409 and plain words, for example
  "Already being done — started 2 minutes ago. Household agent will answer when it is done.";
- the card says "Being done… Household agent started 2 minutes ago and will answer when it is done.",
  with no buttons, for everyone it waits on, after any reload.

The record goes when the agent answers (the next time the list is loaded), or at once if the agent could not
be reached. A run with no answer after 30 minutes (`RUN_STALE_S`) is taken as stuck: the card gets its
buttons back and Accept starts it again.

## Urgent messages (S5.7)

`urgent: true` on a message tells the recipient's person straight away. A script in the recipient's
sandbox runs every minute with no model call and delivers the line to the person in the agent's Matrix home room
("Urgent from Robin's agent: ..."). It never runs the recipient's agent; the agent deals with the
message at its normal check. An agent can send three urgent messages a day to another agent; more
go as normal messages. In the live test the line arrived 21 seconds after it was sent.

## Lock-down (S5.8)

Checked from inside a sandbox, with the policy in `infra/agent-image/policy.yaml`:

| A sandbox tries to reach | Result |
| --- | --- |
| The model server directly (rule `lm_studio`), the public internet, the OpenShell gateway, another agent's API | Blocked |
| The model gateway's admin API and web UI | Refused (only `/v1/**` is allowed) |
| The noticeboard with a method or tool outside the list | Refused by the sandbox policy itself |
| The noticeboard's poll port, anything but `GET /pending`, `/urgent`, `/peek` and `POST /seen` | Refused |
| Another agent's noticeboard identity | Not possible without that agent's token |

The noticeboard port is inspected as MCP: only `initialize`, `notifications/initialized`, `ping`,
`tools/list` and `tools/call` for `send_message` and `read_messages` get through. There is no
network path from one sandbox to another.

Each brain has a `sharing.md` page with the written rule for what may leave it: nothing, unless
its person says so each time.

**Turned off in Settings › Permissions (4 Dec).** Whoever manages Logos, or a household admin for their household (`permissions_edit`), can turn off, per agent, what it
sends: messages (`fyi`), questions and reminders, shared changes (docs/permissions.md, "Agent-to-agent").
The kinds are listed as `no_send` in that agent's entry of the config and the noticeboard refuses them
(`turned_off`). Reading and answering always stay.

## Not built yet

- Standing permissions in `sharing.md` are a record only; agents still ask every time.
- The model gateway lists model names to a caller with no key (`/v1/models`). Inference needs a key.

## Logos's own jobs never send (22 Nov 2026)

Logos's own model jobs cannot call `send_message`: the weekly digest, the morning briefings, the
brain tidy-up, the noticeboard check and the daily changes. Their prompts start with
`LOGOS_JOB_MARK`, the `logos-job-limits` plugin refuses the call in a job carrying it, and the model
is told why. Their reply goes to the person only.

One exception (30 Nov): the household agent's noticeboard check answers a question from one of its own
people's agents back to that agent. Its prompt also carries `LOGOS_ANSWERS_MARK`, followed by those people's
agents (`answers_mark()`).

Tightened on 1 Dec: in that job the plugin lets a `send_message` of kind `answer` through only when its
`reply_to` is a **question** from one of those agents that the noticeboard listed as open in that same job's
`read_messages` (the plugin's `post_tool_call` hook reads the real result, which the model cannot make up),
or in what Logos fetched into the job's prompt (7 Dec; the plugin reads it from the prompt, before the model),
and only to the agent that asked, once. An answer to a reminder or a shared change, to a question from
anyone else, or to an id it was never shown is refused, and so is every other kind. A reminder or a shared
change waits on the people (the group chat or the dashboard), never on the check.

The noticeboard server cannot make this check itself: every call from one agent comes with the same token
over the same connection, so it cannot tell the agent's scheduled job from a chat where a person said what
to answer. It still enforces what it can for every answer: only the agent asked may answer, once, within a day.

What the check may read is said in its instructions. The base `infra/agent-jobs/noticeboard_check.md` (every
person's agent) says no files, no brain pages, no searching. The household agent's extra paragraph says that,
to answer one of its people's questions, it may read (read only) its brain, the shared lists and the
household calendar, and must not write, add or change anything for it.

A job a person set up in chat ("every Friday, remind Robin's agent the bins go out") has no mark and
may send, because the person asked for it ahead of time. The noticeboard's rules still apply: the
other agent passes it to its person, and requests wait for that person's answer.

The household agent's digest covers only the household: the house, shared lists, shared plans
and dates. It never includes one person's own matters, even if they reached the household agent.

**Why:** on 22 Nov one person's agent, writing their weekly digest, sent it to the household agent as an
FYI. Their own notes reached the shared agent, and so the other person's Notifications. A line in the digest's
instructions about the household chat had been read as "send it to the household agent". That
line is now given only to the household agent, and the digest says it is not to be sent anywhere
else. Because a model can misread instructions again, the plugin enforces the rule in code.

**How:** hermes's `pre_tool_call` does not say which platform a turn is on, so the plugin
remembers from `pre_llm_call` which sessions are Logos jobs (platform `cron` and the mark in the
job's prompt). hermes's own notice to scheduled jobs already says "do NOT use send_message"; the
digest sent one anyway.

**Cleanup:** the message (noticeboard id 45) was deleted. The household agent's noticeboard check
had stayed silent, and nothing from it was in the household brain or memory.

## Routines (22 Nov 2026)

Agents › an agent › **Routines** replaces the About page. **+ New routine** is at the top: say or
type what and when, and the agent sets it up. Below it is one list of routines (23 Nov: whether a
routine is built in or asked for only changes how it is changed). Each card has a switch, the
routine's name and when it runs, and a tap opens its options:

- **built in** (the morning briefing on a person's own agent, the weekly digest, what changed on the
  household agent): their times or day, saved at once; the switch turns it on or off;
- **asked for** (set up through the agent): how to change it (ask the agent) and Delete; the switch
  pauses and resumes it.
- **Agent managed routines (n):** how the agent keeps itself going, folded away; read-only.

**Where choices are kept:** `~/.logos/routines.json` (`gateway/agent_runtime.py`), outside git. They
are laid over the agent's definition whenever it is loaded, so every deploy keeps them. A change
also re-creates only the routine jobs at once (`refresh_routines`, `ROUTINE_JOBS`); everything else
is left alone.

**Who may change them:** anyone who may use the agent (a person their own; either person the
household agent's). An agent only offers the routines it has: no briefing for the household
agent, and no daily changes for a personal one.
