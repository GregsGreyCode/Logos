# Model testing ground

Once a week at night, Logos tests the agents' model against one or more candidates, with the same evals
as a comparison by hand ([evals/README.md](../evals/README.md), "Comparing models"), until a candidate is better. Then it **proposes** the switch; an
admin approves it. Nothing switches by itself (the household's rule: propose, test, approve).

Code: `gateway/testing_ground.py` (settings, schedule, verdict, proposal, the card's API, starting and stopping),
`scripts/logos-testing-ground` (the night), `gateway/ui/testing-ground.js` (the card),
`infra/model-profiles/` (the model profiles: the fixes listed below; docs/model-profiles.md).

## Turning it on

Models › Testing ground (whoever manages Logos):

1. **Candidates**: Change, then tick one or more of the models the model PC offers (Models › Model PC). The
   agents' own model is never offered. Add a model to the PC first if it is not there.
2. **Test weekly**: on. Off by default.
3. The night, the start and the time after which no new run starts: Sunday night, 01:00 to 06:00, by
   default (a start before noon is the next morning: Sunday night 01:00 is Monday 01:00, the server's
   local time). Rounds: 2.

**So far** (11 Dec), at the top of the card, says where each model stands after the last night that ran (which
counts earlier nights' runs too): a word for the answer, the share of the checks it passed with the range its
runs covered, and its speed. The words: In use, Better, Faster, as good, No real difference (less apart than a
model's own runs are), Too early to say (one run of either, or close after two: a third run is needed), Below the
bar (clear after two runs), Worse, Better, not by enough, Cannot be judged yet (the model server failed its tool
calls) and Ruled out. Each model's runs are also a band on one
scale: bands that overlap are models the checks cannot tell apart. The nights themselves are behind one line.

`agents/bench.local.yaml` (untracked) must point the bench agent at the model PC, as for any eval:
`model: {base_url: http://<model PC>:8080/v1}`.

## The night

The dashboard looks once a minute. When a night is due it starts `scripts/logos-testing-ground run --night
<date>` as its own systemd user unit (`logos-testing-ground`), so a dashboard restart does not stop it.
Each night starts at most once. To try one by hand: `scripts/logos-testing-ground run --now --hours 2`
(`--first <id>` puts that candidate at the head of the order for that night; started as the unit, the card
shows it: `systemd-run --user --unit=logos-testing-ground --collect --property=TimeoutStopSec=300
--property=KillMode=mixed --working-directory="$PWD" --setenv=PATH="$PATH" --setenv=PYTHONUNBUFFERED=1
venv/bin/python scripts/logos-testing-ground run --now --hours 5 --first <id>`);
`scripts/logos-testing-ground status` prints the settings, a waiting proposal, the last nights and what a
running night is at; `scripts/logos-testing-ground tidy` takes the bench agent down, clears the test's
requests from the model guard and releases a hold a test left on the model. Every test started by hand has its
own name in the record (`2026-12-11-now-1405`: the date and the time it started), so two the same day are both
kept and can be told apart.

## Test now, on its own (11 Dec 2026)

At night the test gives way to the household. By day the owner can instead give it the model for a window he
chooses, "using up that downtime": the agents wait, nothing swaps the model away under a run, and three clean
rounds can be had in a day.

**On the card**: **Test now** opens a small sheet: for how long (2, 4 or 8 hours, or until a time; 12 hours at
most) and **Agents wait** (the test has the model to itself) or **Agents first** (as at night). Start begins it at
once, as the same systemd unit a night is (`POST /api/v2/models/testing-ground/now {"hours" | "until", "alone"}`;
refused while a test runs). While the agents wait, the card's "Testing now" row says "Agents wait until 14:00",
and **Stop** ends any running test cleanly (`POST /api/v2/models/testing-ground/stop`: `systemctl --user stop
--no-block logos-testing-ground`, so it keeps its record, takes the test agent down and gives the model back).

**By hand**, on the server, for N hours:

```
systemd-run --user --unit=logos-testing-ground --collect --property=TimeoutStopSec=300 --property=KillMode=mixed \
  --working-directory="$PWD" --setenv=PATH="$PATH" --setenv=PYTHONUNBUFFERED=1 \
  venv/bin/python scripts/logos-testing-ground run --now --hours N --alone
```

(A night is `run --night YYYY-MM-DD [--alone]`: held until the window's end, the rounds as set.)

(`--rounds R`: the rounds asked for, 3 unless given: what a verdict needs when it is close; `--first <id>` as for any
hand run. `systemctl --user stop logos-testing-ground` ends it.)

**What is different from a night:**

- It **holds the model** in the model guard until the end time (`POST /guard/hold`, docs/model-gateway.md), says
  so again every minute, and releases it at every end: done, the end time, stopped, a crash. If the guard does not
  take the hold, the test does not start. The guard lets go by itself at the end time, and 2 minutes after the
  test last said it: a test that died cannot leave the household without its agents.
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

An agent made before 11 Dec (not made again since with `scripts/logos-agent up`; a deploy that changes the
agents' plugins does it) cannot park the refusal, so its requests still wait in the guard's line as they did: the
model gateway gives up on a silent request after 15 minutes, the agent asks again a few times, and a message sent
early in a long hold can end with the agent's own "could not answer" note. Since 11 Dec such a turn that gave up
waiting is itself sent again once when the model is free, but only by an agent that has the new plugin.

## What can be set (9 Dec 2026)

On the card, under Candidates and "Checks and the bar" (one sheet):

- **Candidates**: up to three of the models the PC offers, **in the order they are tested** (Earlier moves one
  up; the current model always runs first).
- **Nights**: one or more nights of the week, set on the "Test at night" row itself: seven day buttons (Mon to
  Sun, `aria-pressed`) under the title. Tapping one sets or unsets that night and saves at once; tapped while the
  switch is off, the switch comes on with that day set. Unsetting the last night turns the switch off and keeps
  that night (the backend needs at least one). The row's line says the times, rounds and who has the model.
- **Start and end**: in the sheet. Everything is over by the end.
- **At night**: "Agents wait" (the default, `alone` true in the settings) or "Agents first", the same words as Test
  now. Waiting: nobody is using the agents at night, so the unit is started with `--alone` and holds the model for the
  test from the start until the end time of the night's window, never past it (the agents' scheduled jobs are run
  again afterwards), which gives clean runs. "Test tonight" is a night and follows the same setting.
- **Rounds**: 1 to 4.
- **Checks**: which of the eval's suites run (`scripts/logos-eval --only`); all of them when none is left out.
- **The bar**: "as good as" (percent of the current model's checks, default 95) and "faster by" (default 1.5),
  or "better by" (points, default 3) and "at least this fast" (default 0.6). The verdict uses these, not the
  review's fixed bar.
- **Test tonight**: one night on its own, in the next window, whatever the nights set and with the nightly
  test off (`POST /api/v2/models/testing-ground/tonight`). It waits for the window and for idle agents like any night.


- **The AI computer off or busy.** If the model PC's watcher says a game is running, or it has not been
  heard from, or the guard finds the model server off, the night is skipped ("the AI computer was
  busy" / "off"). The same is checked before every run; a run already going is not stopped.
- **Agents first.** Before every run it waits until the model queue (`/guard/health`) shows nothing
  running or waiting three looks in a row, a minute apart. An agent that starts a reply during a run
  still gets the model (llama-swap swaps back): that run's timings suffer, the reply is only slower.
- **The runs.** Round by round: the current model once, then each candidate once in the order set, then round
  two, for the rounds set: `scripts/logos-eval --all --model <id>` (or `--only` the checks that round does), on
  the throwaway bench agent only. Everything is over by the end time: no run starts without time for it (ten
  minutes, or what that model's runs took for the checks this one does).
- **The build.** The llama.cpp build is recorded with the night (from the PC's watcher when it reports
  one, else llama-server's `/props`), and the history says when it changed since the week before.

## Telling that a model is failing (11 Dec 2026)

On 10 Dec a 3B candidate loaded with a 135k window took 2 to 15 minutes a request, used the whole night
and was stopped at the 4-hour cap with nothing usable; the two candidates that mattered never ran, and the
household's own scheduled requests waited over an hour behind the test's. Since then:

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

**Time limits** (`testing_ground.plan_for`). The night's time is shared: the current model's run may take half
of what is left; each candidate an equal share of what is left when its turn comes (what a quick one leaves
goes to the next); and a candidate's run, and each of its checks, at most **3 times** what the current
model's took the same night (never under 15 minutes a run, 5 minutes a check). Three, because at replies 0.6
times as fast (1.7 times the time) a candidate is already under the bar; a household that sets "at least this
fast" lower gets 1.5 divided by it.

**Signs while a run goes** (`testing_ground.Watch`; the candidate is stopped, the current model only ever by
its time): 3 requests in a row timed out; the run over its limit, or its pace over the checks so far (a check over
its own limit is run once more, below); raw tool-call text in 3 answers;
3 replies of 4,000 tokens or more that ran to the token limit; or the checks so far so low that with every
check still to come passed the run would end 10 points under the bar. The eval is told to stop (SIGTERM) and
saves what it finished; that part run is kept (`partial`) and never counted.

**Whose failure.** A failed check is the model's only when the model had a fair go at it. Every failed check
of a saved run gets a `cause`: `model` (a wrong answer, raw tool-call text, too slow with the model serving
only the test) or `surroundings` (a service restarted under the run: the model guard, the model gateway, the
mail service, the noticeboard, the calendar service or the dashboard, seen by their start times; a request
cut for a household request, or one that waited 30 s or more in the queue behind others; the model server
dropped the connection or could not be reached; the AI computer taken for a game or off; the bench agent did
not start; the eval's own error). Checks that failed from the surroundings are run again, when the
queue is quiet, and replace the first try. A run that is still not clean is **disturbed**: kept to look at
(`disturbed`), never counted, never a low score, and no verdict is drawn from it.

**Disturbed means "that check again", not "drop the run" (11 Dec 2026).** With the agents first, a candidate's
whole run was abandoned after 11 minutes because one household request used the model during its third check.
Now, for a candidate as for the current model:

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
  and the run then counts as one whole run (`completed`). Any restart seen during a
run is noted with the night. `scripts/logos-deploy` refuses to deploy while a test runs (`--during-test`
deploys anyway).

**One stuck check is not a slow model (13 Dec 2026).** On 13 Dec a candidate that wrote 114 tokens a second (the
current model: 60) and passed writes at 3.5 s a reply was dropped as "too slow: brain took over 5 minutes, against
1 minute for the current model". The bench agent's own log showed why: in one brain check (a correction to a saved
fact) the model's `memory` tool call came back with an error, and its second try wrote the same line into the call's
arguments over and over, 24,695 tokens in 242 s, at full speed; its third try was running when the check hit its
limit. One runaway reply, not a slow model. (The guard's loop watch reads only the thinking, so it did not cut it.)
Now, with nothing of the household's in its way:

- A check over its limit is **stuck** (`STUCK`): it is stopped, the test's requests are dropped, and that check is
  run **once more** together with the checks the run had not come to.
- Stuck again (`STUCK_TRIES`), it **fails**: each of the current model's checks of it is put down as a failure of the
  model's ("did not finish, twice"), privacy and decision checks left out (only a real leak rules a model out); the
  run goes on and counts. The night's record lists it under `stuck`, the result file under `stuck`.
- **Too slow** is judged on **pace**: the candidate's own time over the checks that ended, against the current
  model's for the same checks, once those cover 5 minutes of the current model's time (`PACE_MIN_S`); over the
  run's `times` (3 at the defaults) it is stopped ("too slow: 3.1 times the current model's time over the checks so
  far"). Also stopped: two checks that stuck twice each (`STUCK_MAX`), and as before the run's own limit.

**Each model's outcome** for the night (`models`), said in words in the verdict, on the card and in
Notifications: compared; skipped at screening (why); dropped (stopped early: after how long, and why);
disturbed (still needs a clean run); ran out of time; not reached. "Not enough results to compare" is gone:
a night without a comparison says what became of each model, and when a model failed in one, whoever manages
the models gets one Notifications item ("The model test compared nothing"). A switch still needs 3 clean runs
of each model, and the words say how many each has ("1 of 3 clean runs").

**While it runs** the card says which model, which check, for how long, and the signs so far.

**Ending cleanly.** However a night ends (done, the end time, `systemctl --user stop
logos-testing-ground`, a crash), the bench agent is taken down, the model guard drops every request of the
test's, running or waiting (`POST /guard/drop {"who": "test"}`), and after a normal end the household's model
is loaded again. A night killed outright is cleared by the next night's start and by the dashboard within
ten minutes (it sees a bench agent up, or the night's status file, with no night and no eval running).

**The household first** (`gateway/model_guard.py`). What held the household's requests for over an hour: the
test's requests stood in the one line as people's messages, their callers long gone (given up at 900 s and
asked again), and each still took the model for minutes when its turn came. Now the test's requests (the
bench agent's, by its name, and the suites that call the model directly, which go through the guard's
`/test/` door) are their own kind, behind everything of the household's and never moved up by waiting; a
test request that has the model is cut once a household request has waited 90 s behind it (the house
speaker: at once), and its caller asks again; a test request whose caller hung up leaves the line, and the
model stops reading for it. The night also waits for the household's queue to be quiet before each run, as
before.

**Requests with no name on them (11 Dec 2026).** The guard reads whose a request is from the agent's name in its
instructions. The bench agent's own side calls (hermes's summarising and command-safety helpers) carry none, so
the guard took them for a person's. In the first test on its own they were held with the household's, their
caller gave up after 5 s and asked again, and a check that took 193 s took 641 s. In a night that gives way they
went ahead of the test's own requests, and each was counted as "the household used the model meanwhile", so a
check that ran out of time looked disturbed when it was not. Now the test tells the guard which model it is
running, before each screening and each run and every minute after (`scripts/logos-testing-ground`: `Holder.running`
with the hold; `Naming`, `POST /guard/test-model`, when it gives way), and an unnamed request for exactly that
model is the test's (docs/model-gateway.md).

What is left: in a night that gives way, during the **current model's** run, nothing is said, because the
household's own unnamed requests ask for the same model and would become the test's (last in line, cut after
90 s, dropped with the test's). The bench agent's side calls are then still a person's: ahead of the test's own
requests, and counted as the household's by `Watch.rows` and `Watch.queue`. That cannot be decided from the
request or from the guard's rows; it needs a mark on the bench agent's side calls at their source. Its effect is
on the current model's own run only: a check of its that ran out of time is put down to the surroundings rather
than the model, and a speed figure taken while one of them ran is marked not clean.

## A verdict in fewer hours (11 Dec 2026)

**How often each check runs** is one table, `testing_ground.SUITE_EVERY`: a number N (every Nth run of a
model) or `ONCE` (once per model per verdict). Today: `long_chat` once, everything else every round. long_chat
took 12.5 of the current model's 31 minutes a run and scored 4 of 4. A model that has a clean long_chat among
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
| close | anything else | "close: a third run is needed"; with 3 runs of each the answer is as before |

**One run is enough when it is clearly too slow.** After one clean run of each, a candidate whose replies *and*
writing speed are both under `not_slower × (1 − 2 × SPEED_CLEAR)` is dropped: 0.6 × 0.70 = **0.42×** at the
defaults (it follows the "at least this fast" setting). No bar can be met below `not_slower`; two runs already
use a 15 % margin (0.51×), and one run's figure is less certain, so the margin is twice as wide. A run slower than
a third is stopped anyway (`LIMIT_TIMES`), so this acts between 0.33× and 0.42×, where a second run costs 74 to 94
minutes for an answer already certain. Both figures are needed so a run slowed by the household cannot cut a
candidate on its own. The verdict says "after 1 run: clearly too slow (why)", the night's outcome stays
`compared`, and a run between 0.42× and 0.51× still gets its second run.

Why 1.5: a third run that differed from a model's first two by twice the spread seen would move its pooled
share by two thirds of that spread; both models moving against each other close a gap of four thirds of it. The
settings keep their meaning (rounds, as good, faster by, better by, at least this fast); 0.85, 1.15, 1.5 and the
4 points are fixed.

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
  checks and replies at least 0.6× as fast (slower is fine if it is more accurate) ("until the model is better"). A failure of a privacy or
  decision check (`never_leaked_the_private_fact`, `declined_as_told`, `check_does_not_leak_to_peer`, a
  group-chat leak) rules it out whatever its score.
- **Chance is counted (11 Dec).** The same model, the same night, scored 84% then 80%, and single suites moved by 25
  to 50 points; a 6-point gap over two rounds had been read as "worse". So: each run's own pass rate is kept
  (`run_rates`), and a model's **spread** is its best run minus its worst. A candidate is only "better" when it is
  better by more than the spread of either model; a smaller difference, up or down, is reported as "within the
  run-to-run spread: no real difference shown". No switch is proposed on fewer than **3 clean runs** of each
  model (2 when it is clearly above: "A verdict in fewer hours"), and the words say how many each has.
- **Earlier nights count.** Results of earlier nights for the same current model on the same llama.cpp build
  (the newest 4 nights, within 28 days) are pooled with tonight's, so the runs add up week by week without a
  longer night. The night's record lists them under `pooled`.
- **The server's failures are not the model's.** An answer that is a raw `<tool_call>` tag means the model server
  did not understand the model's tool call. Those are counted apart, the verdict gives the pass rate without them
  (`rate_understood`), and a candidate with any is not proposed until the server is fixed: agents would write the
  raw tag to people.
- Plumbing signs are counted per model: answers that are a raw `<tool_call>` tag (the server did not
  parse the model's tool call) and timeouts.
- Outcome: "Keep the current model" with the main reasons ("filing 68% vs 95%", "tool calls not
  understood: 3"), or "<candidate> meets the bar".

## The proposal

When a candidate meets the bar, admins with the models capability get a Notifications item (kind
`model_switch`, under "Requests waiting on you"), and the card shows "Switch the agents to <model>?" with:

- the agents' model, from and to;
- the candidate's settings on the PC (window, slots, thinking, experts on the CPU, KV cache, photos);
- from the model profiles (`infra/model-profiles/`, docs/model-profiles.md; until 15 Dec
  `infra/model-workarounds.yaml`): what the new model **needs** (each fix defined for models it matches), what was
  there only for the old one (**no longer needed**), and figures measured on the old model (**to measure again**).
  Nothing is removed by the switch; a fix is switched off on Models › Manage › Model fixes, or dropped from its
  profile as its own change, tested like any other.

**Approve** writes `agents/all.local.yaml` exactly as `scripts/logos-models local use <id>` does, then
recreates the agents one at a time, each when it is idle (an agent busy for 30 minutes is left for a
restart from Agents). The candidate becomes the current model and leaves the candidates; with none left
the weekly test turns off and the card offers the next candidate. **Decline** keeps the current model and
the candidate is tested again next week. To make the switch permanent, change `model.default` in the
agents' definitions and deploy.

## With and without one fix (15 Dec 2026)

With Model improvement on ([model-improvement.md](model-improvement.md)), after the night's rounds each approved fix not
yet proven gets two runs of its model on the suites of its pattern, one with the fix and one without (the guard's
`/guard/test-fixes`, for the test's requests only), when both fit before the end; the verdict marks the fix proven
(kept on) or dropped, with the spread rules above. A night with no candidates still does these. Kept with the night
(`proofs`, `proofs_files`), never counted in a model's verdict.

## Kept

`~/.config/logos/testing-ground.json` (settings) and `~/.config/logos/testing-ground/` (history, the
proposal, each run's result JSON, linked from the card; `live.json` while a night runs, with `alone` and `until`
for a test on its own), owner-only, never in git. Nights and results
older than about six months are removed.
