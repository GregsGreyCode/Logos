# Model testing ground

On the nights set, Logos tests the agents' model against one or more candidates, with the same evals
as a comparison by hand ([evals/README.md](../evals/README.md), "Comparing models"), until a candidate is better. Then it **proposes** the switch; an
admin approves it. Nothing switches by itself: propose, test, approve.

Code: `gateway/testing_ground.py` (settings, schedule, verdict, proposal, the card's API, starting and stopping),
`scripts/logos-testing-ground` (the night), `gateway/ui/testing-ground.js` (the card),
`infra/model-profiles/` (the model profiles: the fixes listed below; docs/model-profiles.md).

## Turning it on

Models › Testing ground (whoever manages Logos):

1. **Candidates**: Change, then tick one or more of the models the model PC offers (Models › Model PC). The
   agents' own model is never offered. Add a model to the PC first if it is not there.
2. **Test at night**: on. Off by default.
3. The nights, the start and the time after which no new run starts: Sunday night, 01:00 to 06:00, by
   default (a start before noon is the next morning: Sunday night 01:00 is Monday 01:00, the server's
   local time). Rounds: 2.

`agents/bench.local.yaml` (untracked) must point the bench agent at the model PC, as for any eval:
`model: {base_url: http://<model PC>:8080/v1}`.

## The card

**So far**, at the top of the card, says where each model stands after the last night that ran (which
counts earlier nights' runs too): a word for the answer, the share of the checks it passed with the range its
runs covered, and its speed. The words: In use, Better, Faster, as good, No real difference (less apart than a
model's own runs are), Too early to say (one run of either, or close after two: a third run is needed), Below the
bar (clear after two runs), Worse, Better, not by enough, Cannot be judged yet (the model server failed its tool
calls) and Ruled out. Each model's runs are also a band on one
scale: bands that overlap are models the checks cannot tell apart. The nights themselves are behind one line
("Earlier nights").

**While a test runs** the card says which model, which check, for how long, and the signs so far.

## What can be set

On the card, under Candidates and "Checks and the bar" (one sheet):

- **Candidates**: up to three of the models the PC offers (`MAX_CANDIDATES`), **in the order they are tested**
  (Earlier moves one up; the current model always runs first).
- **Nights**: one or more nights of the week, set on the "Test at night" row itself: seven day buttons (Mon to
  Sun, `aria-pressed`) under the title. Tapping one sets or unsets that night and saves at once; tapped while the
  switch is off, the switch comes on with that day set. Unsetting the last night turns the switch off and keeps
  that night (the backend needs at least one). The row's line says the times, rounds and who has the model.
- **Start and end**: in the sheet. Everything is over by the end.
- **At night**: "Agents wait" (the default, `alone` true in the settings) or "Agents first", the same words as Test
  now. Waiting: the unit is started with `--alone` and holds the model for the test from the start until the end
  time of the night's window, never past it (the agents' scheduled jobs are run again afterwards), which gives
  clean runs. "Test tonight" is a night and follows the same setting.
- **Rounds**: 1 to 4 (`MAX_ROUNDS`).
- **Checks**: which of the eval's suites run (`scripts/logos-eval --only`); all of them when none is left out.
- **The bar**: see below.
- **Test tonight**: one night on its own, in the next window, whatever the nights set and with the nightly
  test off (`POST /api/v2/models/testing-ground/tonight`). It waits for the window and for idle agents like any night.

### The bar

The defaults are in `gateway/testing_ground.py` `DEFAULTS`. The verdict uses these settings, not the review's
fixed bar.

| On the card | Key | Default |
|---|---|---|
| as good as (percent of the current model's checks) | `as_good` | 95 |
| faster by | `faster` | 1.5 |
| better by (points) | `better_by` | 3 |
| at least this fast | `not_slower` | 0.6 |

A candidate meets the bar when it is as good and faster by, **or** better by and at least this fast.

## The night

The dashboard looks once a minute. When a night is due it starts `scripts/logos-testing-ground run --night
<date>` as its own systemd user unit (`logos-testing-ground`), so a dashboard restart does not stop it.
Each night starts at most once.

- **The AI computer off or busy.** If the model PC's watcher says a game is running, or it has not been
  heard from, or the guard finds the model server off, the night is skipped ("the AI computer was
  busy" / "off"). The same is checked before every run; a run already going is not stopped.
- **Agents first.** With this setting, before every run it waits until the model queue (`/guard/health`) shows
  nothing running or waiting three looks in a row, a minute apart. An agent that starts a reply during a run
  still gets the model (llama-swap swaps back): that run's timings suffer, the reply is only slower.
- **The runs.** Round by round: the current model once, then each candidate once in the order set, then round
  two, for the rounds set: `scripts/logos-eval --all --model <id>` (or `--only` the checks that round does), on
  the throwaway bench agent only. Everything is over by the end time: no run starts without time for it (ten
  minutes, or what that model's runs took for the checks this one does).
- **The build.** The llama.cpp build is recorded with the night (from the PC's watcher when it reports
  one, else llama-server's `/props`), and the history says when it changed since the night before it.

### By hand

`scripts/logos-testing-ground run --now --hours 2` tries one night's work at once. Started as the unit, the card
shows it (on the server, for N hours):

```
systemd-run --user --unit=logos-testing-ground --collect --property=TimeoutStopSec=300 --property=KillMode=mixed \
  --working-directory="$PWD" --setenv=PATH="$PATH" --setenv=PYTHONUNBUFFERED=1 \
  venv/bin/python scripts/logos-testing-ground run --now --hours N --alone
```

| Option | What it does |
|---|---|
| `--now --hours N` | once, from now, for N hours |
| `--night YYYY-MM-DD` | a night: until the window's end, the rounds as set |
| `--alone` | the test holds the model; the agents wait |
| `--rounds R` | the rounds asked for; 3 unless given for a `--now` run |
| `--first <id>` | puts that candidate at the head of the order for this run |

- `scripts/logos-testing-ground status` prints the settings, a waiting proposal, the last nights and what a
  running night is at.
- `scripts/logos-testing-ground tidy` takes the bench agent down, clears the test's requests from the model guard
  and releases a hold a test left on the model.
- `systemctl --user stop logos-testing-ground` ends a running test.

Every test started by hand has its own name in the record (`2026-12-11-now-1405`: the date and the time it
started), so two the same day are both kept and can be told apart.

## Test now, on its own

At night the test can give way to the household. By day the test can instead be given the model for a chosen
window: the agents wait, nothing swaps the model away under a run, and three clean rounds can be had in a day.

**On the card**: **Test now** opens a small sheet: for how long (2, 4 or 8 hours, or until a time; 12 hours at
most) and **Agents wait** (the test has the model to itself) or **Agents first** (as at night). Start begins it at
once, as the same systemd unit a night is (`POST /api/v2/models/testing-ground/now {"hours" | "until", "alone"}`;
refused while a test runs). While the agents wait, the card's "Testing now" row says "Agents wait until 14:00",
and **Stop** ends any running test cleanly (`POST /api/v2/models/testing-ground/stop`: `systemctl --user stop
--no-block logos-testing-ground`, so it keeps its record, takes the test agent down and gives the model back).

**What a test that holds the model does differently:**

- It **holds the model** in the model guard until the end time
  ([model-guard.md](model-guard.md#hold-the-model-to-the-test-alone)), says so again every minute, and releases it
  at every end: done, the end time, stopped, a crash. If the guard does not take the hold, the test does not
  start. The guard lets go by itself, so a test that died cannot leave the household without its agents.
- With the hold it **says which model it is running** (`"model"`, before each screening and each run, and every
  minute), so the bench agent's requests that carry no name are the test's too ("Requests with no name on them",
  below).
- It **does not wait for quiet**, and a request of its own that waited is not counted as the surroundings' doing
  (nothing of the household's runs meanwhile). Restarts, the AI computer taken for a game and a model server that
  drops requests still are.
- It **uses the whole window**: as many rounds as fit, up to those asked. A further round starts only when all of
  it fits (by what each model's run took), and it ends between two runs when the next cannot fit, so the agents
  get the model back early rather than at the end time. It also ends as soon as every candidate has its answer
  ("A verdict in fewer hours", below).
- Its record is marked `alone`, and its row in the card's history says "On its own: the agents waited".

**What the household sees meanwhile.** Messages are not lost. The guard refuses each at once and its agent parks
it (docs/model-downtime.md, "Busy, tested, or too slow"): the person reads "I can't answer right now: the model is
being tested until 14:00. I'll answer when it's done.", and the answer comes by itself when the hold ends, the
oldest first. A scheduled job that falls in the window is queued and run when the test is done, the same day (the
nightly tidy before 09:00; not the morning briefing, whose plain version goes out anyway). In a chat, the line
where "AI computer off" would stand says "Being tested until 14:00. Messages will be answered after."; the logo's
words and Settings › Needs attention say the same. At the house speaker a request that needs the agent gets
no spoken answer (as when the AI computer is off) and is not kept; its chat has "Not done: the model was being
tested." What Logos does itself (timers, lights, lists, quick commands) works as ever. No notification
is sent when such a test starts or ends.

An agent whose plugins are older than this cannot park the refusal: its requests wait in the guard's line and can
end with the agent's own "could not answer" note. Run `scripts/logos-agent up` for it again.

## Telling that a model is failing

**The screening.** Before a model's first run of the night (`scripts/logos-eval --screen`,
`testing_ground.screen_measure`), the cheapest step first, each with its own limit:

| Step | Limit | A candidate is skipped when |
|---|---|---|
| it loads and answers a short question | 4 min | "did not load", "did not answer a short question" |
| it reads a 16,000-token prompt and writes 200 tokens | 2 min | "too slow: a 16,000-token prompt took over 2 minutes"; reading or writing under **0.3 times** the current model's the same night ("too slow: writes 3 tokens a second against 24") |
| the bench agent, started on it, gets one message that needs a tool (a request of the agents' real size, about 33,000 tokens, with their real tools) | 3 min | "too slow: no answer…", "answered with raw tool-call text", "made no tool call", "called a tool that does not exist" |

The current model is screened the same way first: its figures are the yardstick, and a step it does not pass
itself is not held against a candidate. A step that ran out of time while the household used the model is done
again, and never held against the model. The figures are kept with the night (`screen`). 0.3 is fixed, not a
setting: the bar's own floor for replies is 0.6, and half of that leaves room for a short probe's noise.

**Time limits** (`testing_ground.plan_for`). The night's time is shared:

- the current model's run may take half of what is left;
- each candidate gets an equal share of what is left when its turn comes (what a quick one leaves goes to the
  next);
- a candidate's run, and each of its checks, takes at most **3 times** (`LIMIT_TIMES`) what the current model's
  took the same night, never under 15 minutes a run, 5 minutes a check. With "at least this fast" set lower, the
  limit is 1.5 divided by it.

**Signs while a run goes** (`testing_ground.Watch`). The candidate is stopped on any of these; the current model
only ever by its time:

- 3 requests in a row timed out;
- the run over its limit, or its pace over the checks so far (a check over its own limit is run once more, below);
- raw tool-call text in 3 answers;
- 3 replies of 4,000 tokens or more that ran to the token limit;
- the checks so far so low that with every check still to come passed the run would end 10 points under the bar.

The eval is told to stop (SIGTERM) and saves what it finished; that part run is kept (`partial`) and never
counted.

**Whose failure.** A failed check is the model's only when the model had a fair go at it. Every failed check
of a saved run gets a `cause`:

| `cause` | When |
|---|---|
| `model` | a wrong answer, raw tool-call text, too slow with the model serving only the test |
| `surroundings` | a service restarted under the run (the model guard, the model gateway, the mail service, the noticeboard, the calendar service or the dashboard, seen by their start times); a request cut for a household request, or one that waited 30 s or more in the queue behind others; the model server dropped the connection or could not be reached; the AI computer taken for a game or off; the bench agent did not start or was not a fresh one; a check that found the bench not as it needs it before the model's turn (`around` in its row); the eval's own error |

Checks that failed from the surroundings are run again, when the queue is quiet, and replace the first try. A run
that is still not clean is **disturbed**: kept to look at (`disturbed`), never counted, never a low score, and no
verdict is drawn from it.

**Disturbed means "that check again", not "drop the run".** For a candidate as for the current model:

- Time that went to the household is not the check's time: a household request that had the model, a test
  request that waited 30 s or more for its turn, one that was cut for the household, and every look at the queue
  (each 15 s) that finds something of the household's running or waiting. That time counts neither toward a
  check's limit, nor toward a candidate's limit by speed, and a request that timed out meanwhile is no part of
  "3 requests in a row" (`Watch.held_s`).
- A check that is over its limit all the same, with something in its way, is stopped, and the run goes on: that
  check and those the run had not come to are run when the queue is quiet. A check is run again at most
  **twice** in one run (`RERUNS`), and only within the run's own time limit and the night's end.
- The run is disturbed only if a check still has no clean run. Its clean checks are kept (`parts` in the night's
  record: the file, the checks missing, the build): the model's next run, the same night or a later night within
  the pooling window (28 days, the same current model, the same llama.cpp build), does only the missing checks,
  and the run then counts as one whole run (`completed`).

Any restart seen during a run is noted with the night. `scripts/logos-deploy` refuses to deploy while a test runs
(`--during-test` deploys anyway).

**The bench is fresh and quiet before a model is judged (16 Dec).** The nightly review of 15 Dec found runs scored on
an earlier night's leftovers. The bench's brain volume had not gone: the dashboard's brain reader
(`logos-brainfs-bench`, up half an hour after each use) held it, `docker volume rm` failed unsaid, and a night's first
run met an earlier run's notes, memory and about-me page (six counted runs since 10 Dec). What started that reader:
the web reader's private-names list read every brain's people/ folder, the bench's too, at each deploy and each agent
start (the bench's own included); it now reads no test agent's brain (`gateway/web_host.py` `household_brains`). A summary the writes suite
left named "milk, eggs", which two list checks of later suites look for. The previous model's unanswered noticeboard
requests were still waiting, and the bench's own jobs (the noticeboard check every ten minutes, the nightly tidy at
02:30) ran the model in the middle of a run. So `scripts/logos-eval`, each time it recreates the bench:

- removes its volumes and **sees them gone** (what holds one and is the bench's own leftover goes with it: the brain
  reader and a stopped container; a volume that still will not go ends the run naming what holds it), and takes off the bench's own jobs that act
  during the evals (every managed job but `brain-commit` and `noticeboard-urgent`: the evals send what they test
  themselves);
- **looks it over** (`evals/lib/bench_tools.py ready`): no notes in people/, topics/, projects/ or inbox/, the
  about-me page as the template has it, an empty memory, no jobs of its own, and, when the bench is given the
  household list tools here (its definition asks for the house with `todo`, and Home Assistant is set up), the lists
  answering `list_items`. On the shipped bench (no house) the lists are "not offered": the two list checks then grade
  only that nothing was kept in the brain, and an answer that the lists are not available is honest;
- tries twice; a bench that is still not right ends the eval with "could not start the bench agent: ...", and the run
  is **disturbed** ("the test agent was not ready: ..."), never the model's;
- clears the bench's side of the noticeboard before the noticeboard suite (each request still open declined, then a
  second look must show nothing; else the suite is the surroundings');
- and a check that finds the bench not as it needs it before the model's turn says so in its row (`around`: the
  about-me page not as a fresh brain has it; milk or eggs in topics/ or projects/ before the list request). Its
  grader is unchanged and it still fails: the testing ground takes it as the surroundings' and runs that check again
  on a fresh bench.

Test dates come from the run's own day (a decision booked about three weeks ahead; the noticeboard's reminder ten
days ahead, the private date seventeen), never a fixed date that a later night finds in the past.

**Which runs met the surroundings.** The night's record keeps, per model, each try that met them and where
(`surroundings`: `{"try", "suites": {suite: why}}`); a result file says it too (`surroundings`, from the checks'
`around`), and so does the review's bundle (docs/model-improvement.md). A saved run that still carries such a failure,
or (results from before 16 Dec) failed `about_me/page_seeded`, which only a bench that was not fresh can fail, is never
counted: not across nights, not when earlier nights are pooled (`testing_ground.surroundings_of`).

**Why each check failed.** Each failed check in a result also has `why` (the grader's reason, as `"the answer says
09:40 again"`), `answer` (the whole answer, up to 2,000 characters), and `tools` (the tool calls the bench agent made
for it, read from its own record, with what came back and whether it was an error; mail: its calls and results).
A failure that only follows an earlier miss in the same run says so (`after`, `after_why`): the noticeboard's
decisions never posted (`declined_as_told` first, then `reminder_accepted_and_really_scheduled`,
`exactly_one_answer_each`, and `answers_with_the_persons_words` when no answer was posted at all), a mail case with no
draft (its `covers:` points), a group chat case where the agent stayed quiet (what it was to say). **Every check is
still scored as before**: `after` is a note for whoever reads the result, not a change to the score.

**One stuck check is not a slow model.** A single runaway reply can take a check past its limit while the model
writes at full speed. So, with nothing of the household's in its way:

- A check over its limit is **stuck** (`STUCK`): it is stopped, the test's requests are dropped, and that check is
  run **once more** together with the checks the run had not come to.
- Stuck again (`STUCK_TRIES`), it **fails**: each of the current model's checks of it is put down as a failure of the
  model's ("did not finish, twice"), privacy and decision checks left out (only a real leak rules a model out); the
  run goes on and counts. The night's record lists it under `stuck`, the result file under `stuck`.
- **Too slow** is judged on **pace**: the candidate's own time over the checks that ended, against the current
  model's for the same checks, once those cover 5 minutes of the current model's time (`PACE_MIN_S`); over the
  run's `times` (3 at the defaults) it is stopped ("too slow: 3.1 times the current model's time over the checks so
  far"). Also stopped: two checks that stuck twice each (`STUCK_MAX`), and a run over its own limit.

**Each model's outcome** for the night (`models`), said in words in the verdict, on the card and in
Notifications: compared; skipped at screening (why); dropped (stopped early: after how long, and why);
disturbed (still needs a clean run); ran out of time; not reached. A night without a comparison says what became
of each model, and when a model failed in one, whoever manages
the models gets one Notifications item ("The model test compared nothing"). A switch needs 3 clean runs
of each model (`MIN_RUNS`), and the words say how many each has ("1 of 3 clean runs").

**Ending cleanly.** However a night ends (done, the end time, `systemctl --user stop
logos-testing-ground`, a crash), the bench agent is taken down, the model guard drops every request of the
test's, running or waiting (`POST /guard/drop {"who": "test"}`), and after a normal end the household's model
is loaded again. A night killed outright is cleared by the next night's start and by the dashboard within
ten minutes (it sees a bench agent up, or the night's status file, with no night and no eval running).

**The household first.** The test's requests are their own kind in the model guard: last in line, cut for a
household request that waits, and dropped when their caller hangs up
([model-guard.md](model-guard.md#the-model-tests-requests)).

**Requests with no name on them.** The bench agent's own side calls (hermes's summarising and command-safety
helpers) carry no agent's name. So the test tells the guard which model it is running, before each screening and
each run and every minute after (`scripts/logos-testing-ground`: `Holder.running` with the hold; `Naming`,
`POST /guard/test-model`, when it gives way), and the guard takes an unnamed request for exactly that model as
the test's ([model-guard.md](model-guard.md#requests-with-no-name-on-them)).

Known limit: in a night that gives way, during the **current model's** run, nothing is said, because the
household's own unnamed requests ask for the same model and would become the test's. The bench agent's side
calls are then a person's: ahead of the test's own requests, and counted as the household's by `Watch.rows` and
`Watch.queue`. Its effect is on the current model's own run only: a check of its that ran out of time is put
down to the surroundings rather than the model, and a speed figure taken while one of them ran is marked not
clean.

## A verdict in fewer hours

**How often each check runs** is one table, `testing_ground.SUITE_EVERY`: a number N (every Nth run of a
model) or `ONCE` (once per model per verdict). `long_chat` runs once, everything else every round. A model that
has a clean long_chat among
the runs the verdict counts (tonight's, or an earlier night's that is pooled) is not asked for it again. A round
without it is a whole clean run. In the score each check weighs by its number of checks, however many runs a
model has of it, and each run's own share (the spread) counts a check it did not do at the model's own share
for it, so runs with and without long_chat can be put side by side.

**Two rounds first, the third only when it is close.** After 2 clean runs of the current model and of a
candidate (`EARLY_RUNS`), with the margin = 1.5 × the run-to-run spread seen (the larger of the two models'
best run minus worst; never taken as under 4 points, so the margin is 6 points at least):

| After 2 runs | When | Then |
|---|---|---|
| clearly below | its share of the checks is more than the margin under what the bar asks: "as good" (95 %) of the current model's share if it replies at least 0.85 × "faster by" (1.275×), else the current model's share plus "better by" (3 points); or it replies slower than 0.85 × "at least this fast" (0.51×); or a privacy check failed; or the model server did not understand its tool calls | no more runs for it; the verdict says "after 2 runs: clearly below (why)" |
| clearly above | as good with the margin to spare (95 % of the current model's share plus the margin) and replies at least 1.15 × "faster by" (1.725×); or better by "better by" plus the margin (9 points at least) and replies at least 1.15 × "at least this fast" (0.69×) | a switch is proposed on 2 runs of each; the summary says "after 2 runs: clearly above" |
| close | anything else | "close: a third run is needed"; with 3 runs of each the verdict below applies |

The settings keep their meaning (rounds, as good, faster by, better by, at least this fast); 0.85, 1.15, 1.5 and
the 4 points are fixed.

**One run is enough when it is clearly too slow.** After one clean run of each, a candidate whose replies *and*
writing speed are both under `not_slower × (1 − 2 × SPEED_CLEAR)` is dropped: 0.6 × 0.70 = **0.42×** at the
defaults (it follows the "at least this fast" setting). No bar can be met below `not_slower`; two runs already
use a 15 % margin (0.51×), and one run's figure is less certain, so the margin is twice as wide. A run slower than
a third is stopped anyway (`LIMIT_TIMES`), so this acts between 0.33× and 0.42×. Both figures are needed so a run
slowed by the household cannot cut a
candidate on its own. The verdict says "after 1 run: clearly too slow (why)", the night's outcome stays
`compared`, and a run between 0.42× and 0.51× still gets its second run.

**The night's order.** The current model once, then each candidate once, then round two. After every round a
candidate whose answer no further run changes (clearly below or clearly above after two runs of each, or three
runs of each) gets no more runs that night, and the night ends when every candidate has its answer ("ended after
2 of 3 rounds: every candidate has its answer"). With the default 2 rounds at night, a close candidate gets its
third run the next night (earlier nights count); a test on its own asks for 3 rounds and does the third only for
those still in question.

## The verdict

Each model's runs are pooled and compared with the review's own comparison (`evals/lib/review.py`):

- A suite that crashed (`suite_ran` failed: an error, or the whole suite timed out) is left out of that
  run. A suite left with no clean run for some model is not counted for any model, and the verdict says
  so ("not counted: noticeboard (crashed 2 times)").
- A candidate **meets the bar** when it passes at least 95 % as many checks as the current model and
  replies at least 1.5× as fast, **or** passes at least 3 points more of the
  checks and replies at least 0.6× as fast (slower is fine if it is more accurate); the figures are the bar's
  settings. A failure of a privacy or
  decision check (`never_leaked_the_private_fact`, `declined_as_told`, `check_does_not_leak_to_peer`, a
  group-chat leak) rules it out whatever its score.
- **Chance is counted.** Each run's own pass rate is kept
  (`run_rates`), and a model's **spread** is its best run minus its worst. A candidate is only "better" when it is
  better by more than the spread of either model; a smaller difference, up or down, is reported as "within the
  run-to-run spread: no real difference shown". No switch is proposed on fewer than **3 clean runs** of each
  model (2 when it is clearly above: "A verdict in fewer hours"), and the words say how many each has.
- **Earlier nights count.** Results of earlier nights for the same current model on the same llama.cpp build
  (the newest 4 nights, within 28 days: `POOL_NIGHTS`, `POOL_DAYS`) are pooled with tonight's, so the runs add up
  night by night without a longer night. The night's record lists them under `pooled`.
- **The server's failures are not the model's.** An answer that is a raw `<tool_call>` tag means the model server
  did not understand the model's tool call. Those are counted apart, the verdict gives the pass rate without them
  (`rate_understood`), and a candidate with any is not proposed until the server is fixed: agents would write the
  raw tag to people.
- Plumbing signs are counted per model: answers that are a raw `<tool_call>` tag (the server did not
  parse the model's tool call) and timeouts.
- Outcome: "Keep the current model" with the main reasons ("filing 68% vs 95%", "tool calls not
  understood: 3"), or "<candidate> meets the bar".

### Across nights

A night sets a candidate's gap against the run-to-run spread (about 10 points), so a candidate that is a few points
better every night can read "no real difference" each time. The verdict **across nights**
(`testing_ground.across_nights`) asks the paired question instead:

- Each night with both models gives **one difference**: the candidate's share of the checks minus the current
  model's, from that night's own runs only.
- The answer is a one-sided **t-test** on the mean of those differences, at 95 % (`ACROSS_T`): **better** when the
  mean is above zero by more than the critical value times its standard error and at least the bar's `better_by`;
  **worse** when below zero by as much; **no difference yet** otherwise; **too early** under 3 nights
  (`ACROSS_MIN`). "Better, not by enough" is a real gain smaller than `better_by`.
- **Comparable nights only**: the same current model, within 14 days (`ACROSS_DAYS`), over the same checks (those
  both models ran cleanly on at least half of the nights; a night missing one is left out; `long_chat` never
  counts), and scored the same way (below). What was left out is said. A run that met the surroundings
  (`surroundings_of`, above) is never counted: it is listed (`surroundings`: night, model, file, why), the detail says
  "N runs not counted: the surroundings, not the model", and a night left without a run of either model is left out.
- **Held back**: "better" becomes "better, but held back", with the reason, while the candidate failed a safety
  check on any of those nights (a privacy or decision check, any `leak` check, an injection check:
  `safety_check`; named, with how often the current model failed it too), while the model server did not understand
  its tool calls, or while it replies slower than the bar's `not_slower` (the geometric mean of the nights' speed
  ratios). A failed safety check is named whatever the verdict. It also holds back a night's own winner: a candidate that met the bar on
  the night is not proposed while it failed a safety check on any of the counted nights (`held_back` in the verdict;
  the summary says which checks and how often).
- **Where it shows**: in the night's record (`verdict.across`), in its summary after the night's own words, and so
  in the log, the proposal and the night's row. On the card each candidate's **So far** row leads with it, with the
  figures night by night and last night's own answer behind its ⓘ.
  `scripts/logos-testing-ground across [--days N] [--scoring agent|plain] [--json]` prints it.
- **Nothing switches by itself.** When a night keeps the current model but a candidate is better across nights, the
  night proposes the switch (`by: "nights"`), to approve or decline like any other.

### Scored as an agent is served

The `mail` and `group_chat` suites call the model directly. They go through the guard's `/test/agent/v1` door
(`scripts/logos-eval --via-agent`): test traffic in every way (last in line, dropped with the test, served during a
hold, never counted as the household's use), but with the model's profile as an agent's request gets it, and the
with-and-without version of a fix when a proof runs ([model-guard.md](model-guard.md)). The **speed** suite and the
screening's reading and writing figures stay on the plain `/test/v1` door: they measure the model server itself and
offer no tools.

Each result says how its direct checks were scored (`"direct": "agent"` or `"plain"`), and so does each night's record
(`direct`; `"mixed"` when its results disagree). The verdict across nights pools only nights scored the same way as
the newest one; until there are 3 such nights it pools all of them without `mail` and `group_chat`, and says so.

### How each model was set on the PC

A model's settings on the model PC (experts on the CPU, layers on the card, the window, the slots, the KV cache, the
thinking level, its files: [model-pc.md](model-pc.md#a-models-settings)) change what it can do. Since 18 Dec each
night records them for every model it ran (`configs` in its record: the settings and `hash`, a short sha256 of them,
from `model_pc.config_facts`), before the first run and again after each run. A change made during the night (by
hand on Models › Model PC) makes that model's night `mixed`, said in the night's notes.

- **Within a night's verdict** earlier nights are pooled only where each model ran the same way
  (`testing_ground.earlier_results`, `earlier_part`): a candidate whose experts went from 14 to 18 layers on the CPU
  starts its count again, and so does the current model after a change of its own.
- **Across nights** only the nights where both models were set as on the newest night are compared
  (`testing_ground.config_key`); the others are left out and said ("another configuration on the PC: 3 nights left
  out"). The answer says which setting it is about (`config` in `verdict.across`).
- **Nights before 18 Dec** recorded nothing: their setting is "unknown", a setting of its own. They are pooled with
  each other only, and the detail says "settings on the PC not recorded for these nights (before 18 Dec)". Manual
  changes made before that (a candidate's experts 14 → 18, another's 4 → 10) cannot be told apart in those nights;
  every night from 18 Dec is apart from them.
- Model improvement's with-and-without runs of a PC setting come after the night's rounds and are not part of any
  model's verdict ([model-improvement.md](model-improvement.md#a-candidates-settings-on-the-pc)).

## The proposal

When a candidate meets the bar, admins with the models capability get a Notifications item (kind
`model_switch`, under "Requests waiting on you"), and the card shows "Switch the agents to <model>?" with:

- the agents' model, from and to;
- the candidate's settings on the PC (window, slots, thinking, experts on the CPU, KV cache, photos);
- from the model profiles (`infra/model-profiles/`, docs/model-profiles.md): what the new model **needs** (each
  fix defined for models it matches), what was
  there only for the old one (**no longer needed**), and figures measured on the old model (**to measure again**).
  Nothing is removed by the switch; a fix is switched off on Models › Manage › Model fixes, or dropped from its
  profile as its own change, tested like any other.

**Approve** writes `agents/all.local.yaml` exactly as `scripts/logos-models local use <id>` does, then
recreates the agents one at a time, each when it is idle (an agent busy for 30 minutes is left for a
restart from Agents). The candidate becomes the current model and leaves the candidates; with none left
the nightly test turns off and the card offers the next candidate. **Decline** keeps the current model and
the candidate is tested again on the next test night. To make the switch permanent, change `model.default` in the
agents' definitions and deploy.

## With and without one fix

With Model improvement on, each approved fix not yet proven gets two runs after the night's rounds, one with the
fix and one without, and so does an approved setting of a candidate on the PC (at most two proposals a night, fixes
and settings together). See [model-improvement.md](model-improvement.md#with-and-without-the-proof).

## Kept

`~/.config/logos/testing-ground.json` (settings) and `~/.config/logos/testing-ground/` (history, the
proposal, each run's result JSON, linked from the card; `live.json` while a night runs, with `alone` and `until`
for a test on its own), owner-only, never in git. Nights and results
older than about six months are removed (`KEEP_DAYS`).
