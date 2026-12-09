# Sub-agents

An agent can hand part of a task to a **sub-agent**: a child run with a fresh conversation that does one job
(read ten pages, sort a list) and gives back only its result. This is the agent software's own `delegate_task`
tool; Logos decides whether an agent has it and how far it goes.

## What was found (9 Dec 2026)

- The tool was **on for every agent** with the software's own limits: ten children at once, 250 model calls each
  (the agent's own cap is 40), and no time limit. No agent had used it.
- A child runs **inside its parent's sandbox**, so it reaches nothing the parent cannot: the same calendars, mail
  rights, web reader and network rules. It cannot delegate again, write the agent's memory, send a chat message,
  ask the person a question or schedule a job.
- It can still use the parent's own tools (save a draft, change a calendar the parent may change), and its
  requests go to the model as the parent's, in the parent's place in the queue.

## What Logos does now

- **Off for every agent** (`delegation` among the disabled tool groups).
- `subagents: true` in an agent's definition turns it on with Logos's limits (`SUBAGENTS` in
  `gateway/agent_runtime.py`): two at a time, three in one turn, 20 model calls each, stopped after ten minutes
  without progress, one level only.

## Still to do before it is switched on for anyone

- Show a sub-agent's work on the agent's Activity page and in the model's queue as the parent's own ("research"),
  with Stop.
- Put its requests behind a person's message and the house speaker in the queue.
- Try it on the dev machine with the local model before any household agent has it.
