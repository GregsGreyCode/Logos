# Routines

A routine is **what starts it, then steps**, each step done by Logos or by the agent. Every agent's routines
are on one page, **Agents › (agent) › Routines**, grouped by how they start:

| Group on the page | Starts | Steps | Kept and run by |
|---|---|---|---|
| **At a time** | by the clock (a schedule) | one: the agent is asked to do something (the morning briefing, the digest, what you asked it to do every day) | hermes cron jobs in the agent's sandbox, as before: [agent-jobs.md](agent-jobs.md), [briefing.md](briefing.md) |
| **When you say** | a phrase said to the agent at the house speaker, or written in its chat | several, in order, done by Logos at once; the last may ask the agent | Logos itself (6 Dec): this page |

**The page (7 Dec)**: one Routines page lists every routine you may see, across agents, with a search over every
card's words and the two groups folding to their heading and count. On a phone its round + moves where you hold and
drag it, as the Calendar's (`gateway/ui/add-move.js`). A routine you asked the agent for opens in a sheet that changes
its name, when (every day, weekdays, weekends, a day of the week, or once, at a time) and what it does (the agent's
own instruction), with Run now, Pause and Delete:

    GET  /api/v2/agents/{name}/jobs/{job}              its name, schedule, instruction, and whether you may change it
    POST /api/v2/agents/{name}/jobs/{job}/edit         any of {name, schedule (a cron line or "YYYY-MM-DDTHH:MM"), prompt}
    POST /api/v2/agents/{name}/jobs/{job}/run          once, at the scheduler's next tick (also pause, resume, remove)

**Who may change them**: a person's own agent's routines, its people. **The household agent's, only a household
admin of its household or whoever manages Logos** (`household_routines`, [roles.md](roles.md)); its other people see
them, read only (no switch, and a sheet saying who may change them). The server checks every change
(`dashboard_api.may_change_routines`): the built-in times, the spoken ones, and the jobs' edit, run, pause, resume,
remove and cancel. Someone who is not an admin can still ask the household agent in its chat to set one up: the
agent does that itself.

A later "When something happens" (a calendar event, someone coming home) would be a third group. Nothing about how
the "At a time" routines are stored or run changed; one way of keeping both is for later. **A time of day that
starts steps Logos does itself is not built yet; when it is, it will use the scheduling that exists (the agent's
cron jobs and time slots), not a second scheduler.**

The rest of this page is about the routines that start when you say something. The first one the household asked
for:

> "Alexa, it's tea time" → a 3 minute tea timer starts → three minutes later the speaker says "Your teas are
> ready".

They are not quick commands (Settings › Quick commands: one light, scene or list change per phrase, per household,
learnt as you go). A routine belongs to one agent, has several steps, and is made on purpose.

## What exists today

One way to start: `phrase`. One or more phrases (up to 8). Only the whole request counts, politeness and the
agent's name aside: "it's tea time" does not start inside "what time is tea time at grandma's".

| Step | What it does | Done by |
|---|---|---|
| `timer` | A timer of 5 seconds to 12 hours, with an optional label of one to three words. One of Logos's own timers: it shows on the speakers' LED ring and in the Timers card, and "cancel the tea timer" cancels it. The steps after it wait for it; cancelled, they are not done. | Logos |
| `wait` | 5 seconds to 1 hour with nothing to see, then the next step. | Logos |
| `say` | One plain line (up to 200 characters). Said on the speaker that heard the phrase; for a routine started in the chat, posted there as a message. | Logos |
| `scene` | Sets one of the house's scenes. | Logos |
| `lights` | Rooms or lights (up to 10) on, off, or on at a brightness. Lights, and the switches and plugs an admin ticked: never locks, covers, heating or the like. | Logos |
| `list_add` | Adds one fixed item to one of the household's shared lists. Never a personal list: who starts a routine is not known. | Logos |
| `ask_agent` | Hands a fixed request (up to 300 characters) to the agent, as if you had said it at that speaker or written it in that chat ("tell me today's calendar"). The one step that uses the model, so it takes longer. At most one, always the last step, and not after a timer or a wait. | the agent |

A routine has 1 to 8 steps; an agent has at most 30 of these routines. The page and the sentence say who does each
step: "…, then ask Alexa: “tell me today's calendar” (Alexa does this part, so it takes longer)".

**A timer's line replaces its ring.** A timer that has steps after it does not ring when it ends: the next step
runs instead. So "timer, then say" says the line once (after the speaker's usual announcement chime) and there is
nothing to stop. A timer that is the last step is an ordinary timer and rings like one.

## How one runs

1. A request arrives at the speaker (`gateway/voice_converse.py`) or in the agent's chat (the `logos-fast-home`
   plugin's `op: try`). Timers and the speaker's own answers (the time, the volume, "stop") are looked at first;
   then the agent's routines (`gateway/routines_api.py`); then the quick commands; then the agent.
2. Logos does the steps in order, each with the code it already had for that thing: a timer through
   `Timers.start`; a scene, lights or a list item through the house service with **the agent's own login**,
   exactly as a quick command calls it (`activate_scene`, `set_lights` / `set_switches`, `add_items`). So the house
   service's own limits hold.
3. It answers in a few fixed words, one part per step ("Done: Cinema in the lounge. …"). The agent need not be
   running.
4. A `timer` or a `wait` holds the steps after it. A timer carries them (`Timer.then`), so they survive a restart
   of Logos; a wait is kept in memory only, and a restart ends it. When it is over the run goes on; a `say` then is
   announced on that speaker in the agent's voice, or goes to the agent's chat when the speaker cannot say it, the
   agent may not speak up there (Settings › Permissions), or the line is more than ten minutes late.
5. **`ask_agent`**, the last step. At the speaker the turn simply goes on to the agent with the step's request in
   place of the phrase, through the same code as any spoken request: who may hear private things, the short
   prompt, the check of what the agent claims it did, a model that is off ("the AI computer is off", and the
   request put in its chat) all work as they always do. What Logos already did is said first. In the chat the
   message goes on to the agent with a note saying which routine this is and what to do.

**Checked twice.** When a step is made, and again every time it runs:

- What **Settings › Permissions** took from the agent refuses the step: lights and scenes (Lights, Scenes), a
  list item (Household lists), a timer (Timers and alarms). So does an agent that never had the house's lights.
- A scene, a room, a light or a list is looked up in the house as that agent sees it, and kept by its id and the
  name it had. Run later, a scene or light that is gone or renamed is not guessed at.

**A step that cannot be done is skipped and the rest go on.** The spoken answer says a step could not be done, and
one plain line in the agent's chat says which and why ("Routine “Movie time”: step 1 (set Cinema in the lounge) was
not done: the house no longer has that scene under that name."). The exception is a timer that could not start:
the steps that wait for it are not done early.

**A phrase that is also a quick command** starts the routine: routines are looked at first. The page shows a
warning under such a phrase, and the agent is told to pass it on. A phrase that is already a timer command, a yes
or a no, "undo", or something the speaker answers itself is refused, because it would never reach a routine. A
phrase starts one routine only.

## Last runs

Each time one starts, a small record is kept: when, where (the speaker or the chat), what started it, and for each
step its kind, who did it and what became of it (`done`, `skipped`, `failed`, `started` for a timer still running,
`waiting`, `handed` to the agent, `not reached`), with a fixed reason when it was not done. The last 20 per routine
are shown on its page under **Last runs**. Outcomes only: no phrase, no line, no name of who said it.

    {"id": "r1a2b3c4d", "at": 1765000000.0, "where": "speaker", "trigger": "phrase",
     "steps": [{"kind": "scene", "by": "logos", "outcome": "done", "reason": ""},
               {"kind": "ask_agent", "by": "agent", "outcome": "handed", "reason": ""}]}

The shape is meant to grow into a wider record of "what handled this request, and what happened".

## Making and changing one

- **On the page**: Agents › (agent) › Routines › When you say. Each is one row that reads as a sentence, with a
  switch. Its own page renames it, adds and removes phrases, adds, changes, moves up or down and removes steps
  (scenes, rooms and lights, and lists are picked from what the house has), shows its last runs, and deletes it.
  "New routine" there makes one by hand. ("+ New routine" at the top of the page still asks the agent for one at a
  time, as before.)
- **By asking the agent**: "when I say movie time, set the cinema scene and turn off the kitchen lights". The
  agent has `list_routines`, `routine_options` (the scenes, rooms, lights and lists it may name, by name),
  `create_routine`, `change_routine` and `delete_routine` (the `logos-fast-home` plugin). Its rules
  (`souls/_shared/routines.md`) make the split plain: a routine that starts at a time is a scheduled job, set up as
  before; one that starts with a phrase is set up with these tools; "what routines do we have?" is answered from
  both, never from memory. It never says one exists unless the tool answered that it does, points to the Routines
  page, and when asked for something no step covers it says so and notes it under Skills › Wanted
  (`skills_library_want`, [skills.md](skills.md)), so the household admin sees what people asked for.

Whoever may open an agent's Routines may read these, and change them by the rule above (the household agent's:
its household admin). Logos
checks everything on the way in, whoever sends it: known kinds and keys only, bounded counts and lengths, plain
words in what is typed (no links, tags or formatting). A name from the house (a scene, a room, a light, a list) is
kept as the house has it, "kitchen_ceiling" or "Lamp #2" too: only tags are refused. Anything else is refused and nothing is stored.

    GET    /api/v2/agents/{name}/routines/spoken
    GET    /api/v2/agents/{name}/routines/spoken/options   scenes, rooms and lights, lists; what is off, and why
    POST   /api/v2/agents/{name}/routines/spoken           {name?, trigger, steps}
    PUT    /api/v2/agents/{name}/routines/spoken/{id}      {name?, enabled?, trigger?, steps?}
    DELETE /api/v2/agents/{name}/routines/spoken/{id}

(`/api/v2/agents/{name}/routines` itself is the "At a time" group's own route, unchanged.)

## Where they are kept

`~/.config/logos/agents/<agent>/routines.json`, readable by the Logos account only, beside the agent's other
settings and outside git (the "At a time" choices stay where they were, `~/.logos/routines.json` and the agent's
cron jobs):

    {"version": 1, "routines": [
      {"id": "a3f9c2d1e0", "name": "Tea time", "enabled": true,
       "by": {"kind": "agent", "name": "household"}, "at": 1765000000.0, "changed": 1765000000.0,
       "trigger": {"kind": "phrase", "phrases": ["it's tea time", "tea time"]},
       "steps": [{"kind": "timer", "seconds": 180, "label": "tea"},
                 {"kind": "say", "text": "Your teas are ready"}]}]}

A row that no longer passes the checks (a hand edit, a kind from a newer Logos) is left out when the file is read:
it is not shown and never runs, and stays in the file as it is, so a fix or a rollback brings it back. The last runs are beside it in `routine-runs.json`. Nothing a routine says, and no
phrase, is ever logged.

## Adding a kind

Every trigger and step is a small dictionary with a `kind`, so a new kind needs no change to the file's shape and
no migration.

A new **step**:

1. `gateway/routines.py`: a checker (raising `Invalid` with words a person can read), added to `STEPS`; its words
   in `step_words`; in `BY_AGENT` if the agent does it.
2. `gateway/routines_api.py`: what the agent's permissions must allow (`forbidden`), how it is looked up in the
   house when made (`_FROM_HOUSE`, if it names something there), and how it runs (`_DO`, or a branch in `_run`).
   Reuse the executor that already exists for the thing.
3. The page (`gateway/ui/routines.js`): its form, and its line in "Add a step".
4. The agent: the step in the `_STEPS` schema of `infra/agent-plugins/logos-fast-home/__init__.py`, and its row in
   `souls/_shared/routines.md`.
5. This page, and tests beside `tests/unit/test_routine_steps.py`.

A new **trigger** (a calendar event, someone coming home):

1. A checker in `TRIGGERS`, its words in `trigger_words`, and its group on the page.
2. Whatever notices it calls `routines_api.start` with the agent and the routine. A trigger with no speaker and no
   chat has nowhere obvious for `say` and `ask_agent`: decide where they go when that trigger is built.
3. The agent's schema and rules, this page, tests.

Code: `gateway/routines.py` (the model, the runs), `gateway/routines_api.py` (running, routes, the agent's door),
`gateway/ui/routines.js` (the page). Tests: `tests/unit/test_routines.py`, `tests/unit/test_routine_steps.py`,
`tests/ui/checks/routines_said.mjs`.
