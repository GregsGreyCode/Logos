# Agent jobs and time slots

Every agent runs a set of scheduled jobs that Logos installs for it (hermes cron jobs, put back on every
`up` by `ensure_jobs` in `gateway/agent_runtime.py`). Some only run a script; some wake the model.

The model answers **one request at a time** (llama-server `--parallel 1`; see `docs/llama-swap.md`), so
when every agent had the same schedules their model jobs all fired at the same minute and queued behind
each other, and behind people's chats. Since 4 Dec each agent has its own **time slot**
(`gateway/agent_slots.py`), and its model jobs run at that slot's own minutes.

## The slot

- A small number per agent, kept in `~/.logos/agent-slots.json` (`{"household": 0, "alex": 1, …}`). It is
  given the first time the agent's jobs are installed and never changes, so adding or removing an agent
  does not move anyone else's times. A removed agent's number is not reused.
- The household agent gets 0. People's agents get the next free number from 1. Agents first seen together
  (the first deploy with slots) are numbered in the order they were created: when their definition was
  added to git (`agents/`), or the file's time for one added from the dashboard.
- To move an agent to another slot, edit the file and run `scripts/logos-agent up <name>`.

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
  Agents › Routines shows it: "Weekdays 07:00 (sent 07:03)".

`thread-summaries` (every 15 minutes at the agent's minutes, no agent: it asks the model directly) writes a summary of
each thread quiet for an hour with something new since its last one, at most three a run, into the agent's
`thread-summaries.json`; the logos-thread-memory plugin gives it to the agent when that thread's conversation started
afresh, with the thread's last six messages. Threads are never given the daily fresh start (8 Dec).

## What does not move

Jobs that never call the model keep their times: `brain-commit` (hourly), `brain-index` (:50),
`noticeboard-urgent` (every minute), `lists-mirror` (every 15 minutes), `model-watch` (every minute),
`rerun-after-outage` (every 5 minutes), `morning-briefing-check` and `changes-check` (plain fallbacks,
which follow their job).

## An explicit time wins

- A time someone chose in **Agents › Routines** (briefing, weekly digest, what changed) is kept as chosen.
- In an agent's definition: `consolidation.schedule`, `digest.schedule`, `changes.daily|week|check`, and for
  the model jobs above, `lists-mirror` and `changes-check` a `schedules:` map (the other jobs, such as brain-commit,
  brain-index, model-watch and the briefings, do not read it):

  ```yaml
  schedules:
    mail-calendar: "1,31 * * * *"     # this agent's mail check twice an hour, at these minutes
  ```

  The repo's own agents leave `digest.schedule` out so their digests are spread; their consolidations
  were already staggered by hand (`consolidation.schedule`) and stay so.

## Seeing it

**Agents › (agent) › Routines** shows each job at the time it actually runs: the built-in cards (briefing,
digest, what changed) with the slot already applied, and under *Agent managed routines* each job's
schedule as hermes has it ("Every 15 minutes, from :05"). Inside a sandbox, `hermes cron list` shows the
same.

On that page these are the **At a time** group. Since 6 Dec it has a second group, **When you say**: routines
that start with a phrase ("it's tea time": a timer, then a line said on the speaker), whose steps Logos does
itself, at once. They are not scheduled jobs: see [routines.md](routines.md), which also says how the two fit
together.

## Where a job speaks (9 Dec 2026)

A job that says something to its person speaks in the main chat, unless its person has it speak in a conversation
of its own:

- **A new conversation.** The person asks their agent ("keep the email notifications in a conversation of their
  own"). The agent calls `job_conversation` (the `logos-job-where` plugin) with the job and a short title: it posts
  the title in the person's chat, a first line under it (so the conversation shows in Chats at once), and the job
  speaks there from its next message.
- **A conversation that exists.** The person asks from inside it; the agent sets the job's `deliver` to `origin`
  there (5 Dec).
- **Back to the main chat.** The same, asked in the main chat.

It holds over a restart: `up` makes Logos's own jobs again, so `carry_monitor_state.py save` keeps each job's
conversation by name (`cron/.job_places.json` in the agent's home) and `origin` puts it back.

**Logos's own jobs keep speaking.** An agent cannot change the `deliver` of a Logos job that speaks to its person
(the digest, the briefings, calendar events from email, the noticeboard checks) to `local` or anything but the
chat: the call is refused with words that name `job_conversation`. (An agent once answered "a different chat
thread" by sending the job's questions to a file.) A job the agent made for its person is theirs to move.

Not built: choosing the conversation on the Routines page. Today it is asked of the agent.
