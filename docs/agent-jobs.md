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
  The Routines page shows it: "Weekdays 07:00 (sent 07:03)".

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

- A time someone chose on the **Routines** page (briefing, weekly digest, what changed) is kept as chosen.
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

The **Routines** page (one page for all agents, with a choice of whose) shows each job at the time it actually runs: the built-in ones (briefing,
digest, what changed) with the slot already applied, and folded at the end of **At a time**, under *Logos's own jobs*, each upkeep job's
schedule as hermes has it ("Every 15 minutes, from :05"). Inside a sandbox, `hermes cron list` shows the
same.

On that page these are **At a time**. Beside it is **When you say**: routines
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

### "Posts in" on the Routines page (10 Dec 2026)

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
  the job. No answer (the chat is not connected, or the agent's image is from before this): "could not be made just
  now", the request is taken away and nothing changes. A request older than a minute is dropped unanswered.
- **Kept over `up`.** The script writes the job's conversation to `cron/.job_places.json` at once (and takes it out
  for the main chat), the file `carry_monitor_state.py` reads.

A built-in routine with several jobs (the briefing's weekday, weekend and fallback jobs) moves them together: a new
conversation is made for the first and the others join it.

Not built: the choice for a household agent's group chat (the plugin's tool and `carry_monitor_state.py origin` are
for one person's chat too), and renaming a conversation.

Tests: `tests/unit/test_job_place.py` (the routes run the real script on a folder; a new conversation goes through
the real plugin with only the post into the chat stood in), `tests/ui/checks/routines_posts_in.mjs`.
