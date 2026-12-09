# Sub-agents

An agent can hand part of a task to a **sub-agent**: a child run with a fresh conversation that does one job
(read ten pages, sort a list) and gives back only its result. This is the agent software's own `delegate_task`
tool; Logos decides whether an agent has it and how far it goes.

## What was found (9 Dec 2026)

- The tool was **on for every agent** with the software's own limits: ten children at once, 250 model calls each
  (the agent's own cap is 40), and no time limit. No agent had used it.
- A child runs **inside its parent's sandbox**, so it reaches nothing the parent cannot: the same calendars, mail
  rights, web reader and network rules. It cannot delegate again, write the agent's memory, send a chat message,
  ask the person a question or schedule a job. It is given none of the agent's instructions (SOUL.md): only the
  task its parent wrote.
- It can still use the parent's own tools (save a draft, change a calendar the parent may change), and its
  requests went to the model looking like a person's message from no agent (fixed below).

## What Logos does now

- **Off for every agent** (`delegation` among the disabled tool groups).
- **The switch** is on the agent's Settings page, under Model: **Sub-agents**, shown to whoever manages Logos and to
  no one else (a household admin or the agent's own person neither sees nor sets it). It is in use after the
  restart the page offers. A `subagents:` line in a `.local.yaml` on the machine comes first and shows the switch
  as fixed.
- `subagents: true` in an agent's definition turns it on with Logos's limits (`SUBAGENTS` in
  `gateway/agent_runtime.py`): two at a time, three in one turn, 20 model calls each, stopped after ten minutes
  without progress, one level only.
- **A child's model requests are marked.** With the switch on, Logos also writes
  `delegation.request_overrides: {user: "logos-sub:<the agent's name>"}`. hermes adds that to every request a
  child run sends and to no other, the model gateway passes `user` on, and the model guard reads it (`sub_of` in
  `gateway/model_guard.py`). Nothing depends on hermes's wording of a child's prompt.
- **In the queue they wait with scheduled work**, in order of arrival: behind the house speaker and every
  person's message, and moved up by waiting as a scheduled job is, so neither starves the other. Not below
  scheduled work, because a person is usually waiting on the turn that started the sub-agent.
- **They show as a kind of their own** (`who: "sub"`, under the parent's name): "Alex › sub-agent" on the Models
  page for whoever manages the models, "Sub-agent" for everyone else, and on the agent's Activity page under
  Now. **Stop** works on them as on any request: the child run ends with "Stopped." and its parent carries on
  with that as the result.

## What was checked, and how (9 Dec)

- hermes 0.23.1 from the agent image, in a throwaway container with a stand-in model: the parent's requests
  carried no `user`; the child's carried `user: "logos-sub:<name>"` and no agent name of their own.
- The model gateway (the pinned Bifrost image) with a stand-in model server: `user` reached the server; an
  unknown field and a custom header did not, which is why `user` is the mark.
- Unit tests (`tests/unit/test_subagent_queue.py`) and a screen check (`tests/ui/checks/subagents_queue.mjs`).

## Known limits

- The mark carries the agent's name as it was when the agent was last made. After a rename, a sub-agent's rows
  keep the old name (and are missing from the Activity page's Now) until the agent is made again.
- Local cost and the optional metrics count a sub-agent's requests with people's messages.
- A sub-agent started by a scheduled job or at the house speaker is shown and queued the same way.
- Not checked: side requests hermes may make for a child without the override (shortening a long child
  conversation). If unmarked they queue as a message from no agent, as a child's requests did before.
- Not looked at: the Activity page's timeline of runs. A sub-agent's time is expected to sit inside its parent's
  run, not to be a run of its own.

## Still to do before it is switched on for anyone

- Try it on the dev machine with the local model, through the real gateway and guard, for one agent: that the
  local model calls `delegate_task` sensibly, that the rows appear as above, that Stop on a child leaves the
  parent's turn in a good state, and how long a turn with three children takes one request at a time.
