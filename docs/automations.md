# Automations

An automation is **one trigger and an ordered list of steps**, done by Logos itself, at once, without the
model. The first one the household asked for:

> "Alexa, it's tea time" → a 3 minute tea timer starts → three minutes later the speaker says "Your teas are
> ready".

They belong to an agent (the one the phrase is said to) and live on its **Routines** page, in the
**Automations** section, under the routines it runs on a schedule. That section is the one place to read,
change and delete them. They are not quick commands (Settings › Quick commands is the lights, scenes and
lists, per household) and not scheduled jobs (those are hermes cron jobs, see [agent-jobs.md](agent-jobs.md)).

## What exists today

| | Kind | What it is |
|---|---|---|
| Trigger | `phrase` | One or more phrases (up to 8) said to this agent at the house speaker, or written in its chat. Only the whole request counts, politeness and the agent's name aside: "it's tea time" does not start inside "what time is tea time at grandma's". |
| Step | `timer` | A timer of 5 seconds to 12 hours, with an optional label of one to three words. It is one of Logos's own timers: it shows on the speakers' LED ring and in the Timers card, and "cancel the tea timer" cancels it. The steps after it wait for it; cancelled, they are not done. |
| Step | `say` | One plain line (up to 200 characters). Said on the speaker that heard the phrase; for an automation started in the chat, posted there as a message. |

An automation has 1 to 6 steps, in any order; an agent has at most 30 automations.

**The line replaces the ring.** A timer that has steps after it does not ring when it ends: the next step
runs instead. So "timer, then say" says the line once (after the speaker's usual announcement chime) and
there is nothing to stop. A timer that is the last step is an ordinary timer and rings like one.

## How one runs

1. A request arrives at the speaker (`gateway/voice_converse.py`) or in the agent's chat (the
   `logos-fast-home` plugin's `op: try`). Timers and the speaker's own answers (the time, the volume,
   "stop") are looked at first; then the agent's automations (`gateway/automations_api.py`); then the quick
   commands; then the agent.
2. A match is answered in a few fixed words ("Tea timer, 3 minutes, starting now."). The agent need not
   be running.
3. A `timer` step starts the timer through the same code as any other timer (`Timers.start` in
   `gateway/timers_api.py`), for the speaker that heard the phrase. The steps that follow travel with the
   timer (`Timer.then` in `gateway/timers.py`), so they survive a restart of Logos.
4. When that timer ends, the timers' loop hands it back (`automations_api.after_timer`), the steps are
   checked again, and the run goes on.
5. A `say` step after a wait is announced on that speaker in the agent's voice. If the speaker cannot say
   it (Home Assistant is away, no speaker is set), or the line is more than ten minutes late because Logos
   was down, it goes to the agent's chat instead.

**A phrase that is also a quick command** starts the automation: automations are looked at first. The
page shows a warning under such a phrase, and the agent is told to pass it on. A phrase that is already a
timer command, a yes or a no, "undo", or something the speaker answers itself is refused, because it
would never reach an automation. A phrase starts one automation only.

## Making and changing one

- **On the page**: Agents › (agent) › Routines › Automations. Each is one row that reads as a sentence, with
  a switch. Its own page renames it, adds and removes phrases, edits each step, and deletes it. "New
  automation" makes one by hand.
- **By asking the agent**: "when I say it's tea time, start a 3 minute timer and then say your teas are
  ready". The agent has `list_automations`, `create_automation`, `change_automation` and
  `delete_automation` (the `logos-fast-home` plugin). It is told to use them only when a person asks, never
  to say one exists unless the tool answered that it does, and to say where it can be seen
  (`souls/_shared/automations.md`). An automation records who made it: the agent, or a person.

Whoever may open an agent's Routines may read and change its automations (the same rule as the Routines
routes). Logos checks everything on the way in, whoever sends it: known kinds and keys only, bounded
counts and lengths, plain words (no links, tags or formatting). Anything else is refused and nothing is
stored.

    GET    /api/v2/agents/{name}/automations
    POST   /api/v2/agents/{name}/automations          {name?, trigger, steps}
    PUT    /api/v2/agents/{name}/automations/{id}     {name?, enabled?, trigger?, steps?}
    DELETE /api/v2/agents/{name}/automations/{id}

## Where they are kept

`~/.config/logos/agents/<agent>/automations.json`, readable by the Logos account only, beside the agent's
other settings and outside git:

    {"version": 1, "automations": [
      {"id": "a3f9c2d1e0", "name": "Tea time", "enabled": true,
       "by": {"kind": "agent", "name": "household"}, "at": 1765000000.0, "changed": 1765000000.0,
       "trigger": {"kind": "phrase", "phrases": ["it's tea time", "tea time"]},
       "steps": [{"kind": "timer", "seconds": 180, "label": "tea"},
                 {"kind": "say", "text": "Your teas are ready"}]}]}

A row that no longer passes the checks (a hand edit, a kind from a newer Logos) is left out when the file
is read: it is not shown and never runs. Nothing an automation says, and no phrase, is ever logged.

## Adding a kind

Every trigger and step is a small dictionary with a `kind`, so a new kind needs no change to the file's
shape and no migration.

A new **step** (set a scene, add to a list, ask the agent to do something):

1. `gateway/automations.py`: a checker (`_scene_step(part) -> dict`, raising `Invalid` with words a person
   can read), added to `STEPS`; its words in `step_words`.
2. `gateway/automations_api.py`: how it runs, as one more branch in `_run`. A step that waits (as `timer`
   does) keeps the rest of the steps somewhere that outlives a restart and calls back into `_run`.
3. The page (`gateway/ui/automations.js`): its row in the step editor and in "Add a step".
4. The agent: the step in the `_STEPS` schema of `infra/agent-plugins/logos-fast-home/__init__.py`, and a
   line in `souls/_shared/automations.md`.
5. This page, and tests beside `tests/unit/test_automations.py`.

A new **trigger** (a time of day, a calendar event):

1. A checker in `TRIGGERS`, its words in `trigger_words`.
2. Whatever notices it (a clock loop, the calendar's alerts) calls `automations_api.start` with the agent
   and the automation. A trigger with no speaker and no chat has nowhere obvious for `say`: decide where
   it goes (the announcement speaker, the agent's home room) when that trigger is built.
3. The page, the agent's schema and rules, this page, tests.

Code: `gateway/automations.py` (the model), `gateway/automations_api.py` (running, routes, the agent's
door), `gateway/ui/automations.js` (the page). Tests: `tests/unit/test_automations.py`,
`tests/ui/checks/automations.mjs`.
