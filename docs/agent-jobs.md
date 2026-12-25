# Agent jobs and time slots

Every agent runs a set of scheduled jobs that Logos installs for it (hermes cron jobs, put back on every
`up` by `ensure_jobs` in `gateway/agent_runtime.py`). Some only run a script; some wake the model.

Also here: [where a job speaks](#where-a-job-speaks), and what Logos shows when
[an agent is down or restarting](#an-agent-that-is-down-planned-or-not-and-its-history).

The model answers **one request at a time** (llama-server `--parallel 1`; see `docs/llama-swap.md`), so
model jobs that fire at the same minute queue behind each other, and behind people's chats. So each agent
has its own **time slot** (`gateway/agent_slots.py`), and its model jobs run at that slot's own minutes.

## The slot

- A small number per agent, kept in `~/.logos/agent-slots.json` (`{"household": 0, "alex": 1, …}`). It is
  given the first time the agent's jobs are installed and never changes, so adding or removing an agent
  does not move anyone else's times. A removed agent's number is not reused.
- The household agent gets 0. People's agents get the next free number from 1. Agents first seen together
  are numbered in the order they were created: when their definition was
  added to git (`agents/`), or the file's time for one added from the dashboard.
- To move an agent to another slot, edit the file and run `scripts/logos-agent up <name>`.

## Who holds what

The schedule stays with each agent: hermes cron inside it runs every job at its time. Logos holds the authoritative
**record** of each job (`gateway/job_records.py`): its name, a fingerprint of its instructions (prompt text and script
names), its schedule as written and `made_by`. Logos holds the record of its own jobs (`MANAGED_JOBS`): `logos` records,
written by `sbx` when it creates a job, so every `up` refreshes them and drops those the agent does not have (the records of its paused jobs stay). A job an agent
or a person made has no `logos` record: a turn it runs is `job:other`, and the gateway notes an `agent` record of it by id
only when someone opens that job's detail, at most 200 per agent. How a job's turn is recognised, what time is checked and the limits: [turn-origin.md](turn-origin.md#timed-jobs).

## What moves

| Job | Uses the model | Default | Slot 0 / 1 / 2 |
|---|---|---|---|
| `mail-calendar`, `plan-kinds` | when there is something new | every 15 minutes | :00 / :05 / :10 past each quarter |
| `noticeboard-check`, `vault-digest` | when there is something new | every 10 minutes | :00 / :03 / :06 past each ten |
| `consolidate` | yes | 03:00 daily | 03:00 / 03:20 / 03:40 |
| `weekly-digest` | yes | Sunday 18:00 | 18:00 / 18:20 / 18:40 |
| `changes-daily`, `changes-week` (and `changes-check` with them) | yes | 16:00, Sunday 16:10 (16:20) | + 0 / 20 / 40 minutes |
| `morning-briefing`, `morning-briefing-weekend` | yes | the person's chosen time | not moved (see below) |

- **More than three agents:** every 15 minutes, slots 3, 4, 5 run at :02, :07, :12, then :01, :06, :11 and
  so on: each new agent goes halfway into the biggest gap left, so the agents stay evenly spread whatever
  their number, and nobody's minutes depend on how many there are. Every 10 minutes and hourly work the
  same way. Daily and weekly jobs move 0, 20, 40, then 10, 30, 50 … minutes, and never into the next day
  (a time that would pass midnight stays in its own hour).
- **Morning briefings** keep the time each person chose. Only if two agents' briefings would go at exactly
  the same minute does the later slot's go 3 minutes later (its plain fallback 15 minutes after that).
  The Routines page shows it: "Weekdays 07:00 (sent 07:03)".

`thread-summaries` (every 15 minutes at the agent's minutes, no agent: it asks the model directly) writes a summary of
each thread quiet for an hour with something new since its last one, at most three a run, into the agent's
`thread-summaries.json`; the logos-thread-memory plugin gives it to the agent when that thread's conversation started
afresh, with the thread's last six messages. Threads are never given the daily fresh start.

## The built-in memory: the page list, the agent's own notes and the nightly tidy

An agent's built-in memory (`memories/MEMORY.md` in its home) is put in front of every conversation. With the page
list on (`brain_index`, the default) it may hold 12,000 characters (`MEMORY_CHAR_LIMIT`, `gateway/agent_runtime.py`)
and has two kinds of entry:

- **The page list** (one entry, starting `BRAIN INDEX`): the brain's pages with a line each, newest first, written by
  `brain-index` every hour with no model (`infra/agent-jobs/brain_index.py`). It takes what the notes leave, at most
  5,000 characters (`INDEX_MAX`), and leaves 1,500 free (`RESERVE`) so that a note can be written at any time (it
  never goes under 400 characters, so the reserve shrinks once the notes alone pass about 10,000); pages that do not
  fit are counted at its end.
- **The agent's own notes**: what it saved with its memory tool.

The nightly `consolidate` job tidies the notes after the brain (step 9 of `infra/agent-jobs/consolidate.md`): two that
say the same become one, of two that contradict the newer stays, and a fact not needed in every conversation moves to
its brain page. Rules for how the agent works stay, and the page list is never touched.

Before it, the job's monitor script runs `memory_keep.py`, with no model:

- It prints a fingerprint of the notes beside the inbox's, so the tidy also runs on a night when only the notes changed
  (a tidy that changed them is such a change: the job runs once more the night after).
- It keeps the notes as they are in `memory-kept/YYYY-MM-DD-HHMMSS.md` in the agent's home when they differ from the newest
  copy, the last 14. To undo a tidy, put the entries of a copy back into `MEMORY.md` (they are separated by
  a line with only `§`):

  ```shell
  scripts/logos-agent exec <agent> -- ls /opt/data/memory-kept
  scripts/logos-agent exec <agent> -- cat /opt/data/memory-kept/<copy>.md
  ```

## What does not move

Jobs that never call the model keep their times: `brain-commit` (hourly), `brain-index` (:50),
`noticeboard-urgent` (every minute), `lists-mirror` (every 15 minutes), `model-watch` (every minute),
`rerun-after-outage` (every 5 minutes), `morning-briefing-check` and `changes-check` (plain fallbacks,
which follow their job).

## An explicit time wins

- A time someone chose on the **Routines** page (briefing, weekly digest, what changed) is kept as chosen.
- In an agent's definition: `consolidation.schedule`, `digest.schedule`, `changes.daily|week|check`, and for
  the model jobs above, `lists-mirror` and `changes-check` a `schedules:` map (the other jobs, such as brain-commit,
  brain-index, model-watch and the briefings, do not read it):

  ```yaml
  schedules:
    mail-calendar: "1,31 * * * *"     # this agent's mail check twice an hour, at these minutes
  ```

  The repo's own agents leave `digest.schedule` out so their digests are spread; their consolidations
  are staggered by hand (`consolidation.schedule`).

## Seeing it

The **Routines** page (one page for all agents, with a choice of whose) shows each job at the time it actually runs: the built-in ones (briefing,
digest, what changed) with the slot already applied, and folded at the end of **At a time**, under *Logos's own jobs*, each upkeep job's
schedule as hermes has it ("Every 15 minutes, from :05"). Inside a sandbox, `hermes cron list` shows the
same.

On that page these are **At a time**. Beside it is **When you say**: routines
that start with a phrase ("it's tea time": a timer, then a line said on the speaker), whose steps Logos does
itself, at once. They are not scheduled jobs: see [routines.md](routines.md), which also says how the two fit
together.

## Where a job speaks

A job that says something to its person speaks in the main chat, unless its person has it speak in a conversation
of its own:

- **A new conversation.** The person asks their agent ("keep the email notifications in a conversation of their
  own"). The agent calls `job_conversation` (the `logos-job-where` plugin) with the job and a short title: it posts
  the title in the person's chat, a first line under it (so the conversation shows in Chats at once), and the job
  speaks there from its next message.
- **A conversation that exists.** The person asks from inside it; the agent sets the job's `deliver` to `origin`
  there.
- **Back to the main chat.** The same, asked in the main chat.

It holds over a restart: `up` makes Logos's own jobs again, so `carry_monitor_state.py save` keeps each job's
conversation by name (`cron/.job_places.json` in the agent's home) and `origin` puts it back.

**The plumbing in hermes cron.**

- **As written.** hermes' own "Cronjob Response: ... (job_id: ...)" wrapper is switched off for every agent
  (`cron.wrap_response: false` in `gateway/agent_runtime.py`), so scheduled messages arrive exactly as written.
- **The agent knows what its jobs said.** `cron.mirror_delivery: true` also writes each delivered message into the
  chat's session, so the agent can see what its own jobs sent when the person replies (without it, a daily question
  arrives in the chat but the agent has no record of having asked it).
- **Whose conversation.** hermes needs an origin to know which session that is: a job Logos creates is delivered to
  `matrix` (the home room) and has none, and without one the copy is dropped ("Mirror: no session found"). So after
  the jobs are created, `carry_monitor_state.py origin` gives every job that speaks in a person's own chat that chat
  as its origin (the room, the one person, a direct chat). A job set to `origin` with none is given the main chat
  too, where hermes sends it anyway. An agent with several people in its home room (the household agent) is left
  as it is.
- **`deliver: "origin"` set later, and in a conversation.** hermes alone does not do it, twice over: it records an
  origin only when a job is created, and with flat scheduled messages it drops the conversation of every origin.
  The agent plugin `infra/agent-plugins/logos-job-where` does both: an update to `origin` made in a conversation
  makes that conversation the job's origin, and at send time a target that names a conversation keeps it (the copy
  goes to that conversation's own record).
- **`delivers_to`.** The plugin adds it to every job the cron tool shows ("the main chat with your person", "this
  conversation (not the main chat)", "another conversation … it began: …", "nowhere: …"), worked out as hermes
  does at send time, so the agent can say where a job speaks and not guess from the word `origin`.

**Logos's own jobs keep speaking.** An agent cannot change the `deliver` of a Logos job that speaks to its person
(the digest, the briefings, calendar events from email, the noticeboard checks) to `local` or anything but the
chat: the call is refused with words that name `job_conversation`. A job the agent made for its person is theirs to move.

### "Posts in" on the Routines page

The same choice without asking the agent. Each job that says something in its person's chat has a **Posts in** row
in the sheet a tap on it opens (a routine you asked for, a built-in one, an upkeep job that speaks): its value is
where it speaks now, and it opens a sheet with **Main chat**, each conversation of that chat by its title, and
**New conversation** (a title). It is changed at once. There is no choice that silences a job.

    GET  /api/v2/agents/{name}/job-places          {can, editable, jobs: {id: {place, thread, title}}, conversations: [{thread, title}]}
    POST /api/v2/agents/{name}/jobs/{job}/place    {where: "main"} | {where: "conversation", thread} | {where: "new", title}

`place` is `main`, `conversation`, `silent` (`deliver: local`: no row) or `elsewhere` (another room or platform: no
row). Both routes are for the agent's own people; the change needs what the Routines page's other changes need
(`dashboard_api.may_change_routines`: the household agent's, only a household admin) and the CSRF token. Unlike
edit, pause and remove, the change is also for Logos's own jobs.

How it is done, with no model:

- The dashboard runs `infra/agent-jobs/job_place.py` inside the agent with hermes' own Python: the script on
  standard input, the request as one argument. It reads the jobs and sets a job's `deliver` to `origin` with the
  person's chat, and the conversation if any, as its origin (hermes' `update_job`, as the plugin does).
- **Which conversations.** Only the chat of an agent with exactly one person (`can`; a household agent's group chat
  has no row). A conversation can be named if the agent has a record of it in that chat (`state.db`; its title is
  then how it began), if it was made for a job (its title is kept in `cron/.conversation_titles.json`, also by
  `job_conversation`), or if a job already speaks in it. The script checks the id against that list; the gateway
  never passes on a room, so no other room or thread can be reached.
- **A new conversation** is a message the agent posts, and only the running agent can post it: the chat is
  end-to-end encrypted and the keys are in that process. The script leaves a request in `cron/.conversation_asks/`
  and waits up to 20 seconds; a thread of the `logos-job-where` plugin inside the agent posts the title and the
  first line (the same code as `job_conversation`) and answers with the title message's id. Then the script moves
  the job. No answer (the chat is not connected, or the agent's image has no such plugin thread): "could not be made just
  now", the request is taken away and nothing changes. A request older than a minute is dropped unanswered.
- **Kept over `up`.** The script writes the job's conversation to `cron/.job_places.json` at once (and takes it out
  for the main chat), the file `carry_monitor_state.py` reads.

A built-in routine with several jobs (the briefing's weekday, weekend and fallback jobs) moves them together: a new
conversation is made for the first and the others join it.

Not built: the choice for a household agent's group chat (the plugin's tool and `carry_monitor_state.py origin` are
for one person's chat too), and renaming a conversation.

Tests: `tests/unit/test_job_place.py` (the routes run the real script on a folder; a new conversation goes through
the real plugin with only the post into the chat stood in), `tests/ui/checks/routines_posts_in.mjs`.

## An agent that is down: planned or not, and its history

An agent being recreated (a deploy takes about a minute for each) is not a problem and does not alert the phone;
every outage leaves a line of history. An update says nothing at all unless an agent does not come back (16 Dec).

- **The marker.** `gateway/agent_outages.py` keeps `agent-outages.json` beside `routines.json`. `AgentRuntime.up`
  sets `{agent: {reason, since}}` as it starts to recreate a sandbox and clears it when it ends, so every path that
  recreates an agent is covered: the deploy (`scripts/logos-deploy` calls `up` with `update`), Apply on the
  agent's settings (`settings`), Settings › Permissions restart (`permissions`), the testing ground's model switch
  (`model`), the revive after a reboot (`reboot`), Start of a stopped agent (`start`), a crash (`crash`, below), and `household` and `rename`
  (`REASONS`); anything else is `restart`. An `up` given no reason reads it from the `LOGOS_RESTART_REASON`
  environment variable (the dashboard's own runs of `scripts/logos-agent up` set it). A marker expires after 10 minutes: an
  agent still down then is a problem again, and alerts, so a crashed deploy cannot hide a real outage.
- **In Notifications.** While the marker holds: "Alex's agent is restarting for an update" (`agent_restarting`,
  type `update`, id `restarting:<agent>`): not a problem, not under Needs you, no phone alert (the watch alerts only
  for type `problem`). Otherwise: "is not running", `agent_down`, a problem, alerted.
- **A crash (19 Dec).** `gateway/agent_revive.py` looks every 30 seconds. An agent whose sandbox is in Error at two
  looks in a row is recreated once (`logos-agent up`, reason `crash`), about two minutes in all. Notifications says
  "is restarting after a crash" (no phone alert), then the history line; "is not running" comes only if the try failed
  or has not begun within `REVIVE_S` (3 minutes). Not done for an agent stopped on purpose, one with no sandbox, a test
  agent, one a Logos restart just failed to bring back, or one that crashed again within an hour of the last try
  (`RETRY_AFTER_S`); nor during a deploy, another agent's restart, or the first 15 minutes after a reboot (the revive
  service's). The tries are in `tried` in the same file, and each is in the audit log as `agent_revive`.
- **History.** When a restart Logos made works, `up` writes the line itself (start = marker time, end = Ready).
  An outage nobody explained is written by the gateway when it sees the agent back. Notifications then shows one
  `update` item, id `outage:<agent>:<start>`, linking to the agent's settings: "Alex's agent was not running
  18:13-18:14 (update)", or "(stopped unexpectedly)". Kept 30 days, at most 100 lines, in the same file, so a
  gateway restart keeps them.
- **A Logos update says nothing (16 Dec).** Agents recreated by a deploy (reason `update`) are left out of
  Notifications entirely, neither "restarting" nor a history line, as long as each is back within
  `GRACE_S` (5 minutes) of the end of the deploy it was restarted in. The deploy's start and end come from what
  `scripts/logos-deploy` already writes beside `agent-outages.json`: `deploy-history.jsonl` (finished deploys) and
  `deploy-status.json` (one running; counted as over `DEPLOY_MAX_S`, an hour, after its start if it never says).
  An update restart with no deploy known (`logos-agent up` by hand) has the 5 minutes from its own start. Still
  down after that, it is a problem ("is not running" / "It did not come back after the Logos update.", type
  `problem`, alerted as any agent problem) and, once back, its history line shows "(update)". A recreate that
  failed keeps why in `failed` in the same file (a day at most), so the agent is still timed from its restart. An
  agent seen down during a deploy with no marker (the dashboard was restarting meanwhile) counts as the update's.
  Other stops outside a deploy are unchanged: a problem at once (a crash: above). Older "(update)" lines already in the
  history that fall within the grace are hidden too; the rest show as before.
- **Resolution.** An unexplained outage is timed by looks (the feed when it is open, the phone-alert watch every two
  minutes): its start and end are good to about two minutes. A planned one has the runtime's own times.
- Agents stopped on purpose and test-role agents produce nothing. Muting: all three kinds follow
  "Agent problems" in Settings › Notifications. How an alert reaches a phone: [push.md](push.md).
