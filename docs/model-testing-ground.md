# Model testing ground

Once a week at night, Logos tests the agents' model against one or more candidates, with the same evals
as the [model review](model-review.md), until a candidate is better. Then it **proposes** the switch; an
admin approves it. Nothing switches by itself (the household's rule: propose, test, approve).

Code: `gateway/testing_ground.py` (settings, schedule, verdict, proposal, the card's API),
`scripts/logos-testing-ground` (the night), `gateway/ui/testing-ground.js` (the card),
`infra/model-workarounds.yaml` (the registry below).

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
model's own runs are), Too early to say (fewer than 3 runs of each), Worse, Better, not by enough, Cannot be
judged yet (the model server failed its tool calls) and Ruled out. Each model's runs are also a band on one
scale: bands that overlap are models the checks cannot tell apart. The nights themselves are behind one line.

`agents/bench.local.yaml` must point the bench agent at the model PC (docs/model-review.md, "Before the
day"), as for any eval.

## The night

The dashboard looks once a minute. When a night is due it starts `scripts/logos-testing-ground run --night
<date>` as its own systemd user unit (`logos-testing-ground`), so a dashboard restart does not stop it.
Each night starts at most once. To try one by hand: `scripts/logos-testing-ground run --now --hours 2`;
`scripts/logos-testing-ground status` prints the settings, a waiting proposal and the last nights.

## What can be set (9 Dec 2026)

On the card, under Candidates and "Checks and the bar" (one sheet):

- **Candidates**: up to three of the models the PC offers.
- **Nights**: one or more nights of the week, with the start and the time after which no new run starts.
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
- **The runs.** The current model, then each candidate, for the rounds set: `scripts/logos-eval --all
  --model <id>`, on the throwaway bench agent only. No run starts after the end time; one that is going
  finishes (at most 4 hours).
- **The build.** The llama.cpp build is recorded with the night (from the PC's watcher when it reports
  one, else llama-server's `/props`), and the history says when it changed since the week before.

## The verdict

Each model's runs are pooled and compared with the review's own comparison (`evals/lib/review.py`):

- A suite that crashed (`suite_ran` failed: an error, or the whole suite timed out) is left out of that
  run. A suite left with no clean run for some model is not counted for any model, and the verdict says
  so ("not counted: noticeboard (crashed 2 times)").
- A candidate **meets the bar** when it passes at least 95 % as many checks as the current model and
  replies at least 1.5× as fast (docs/model-review.md), **or** passes at least 3 points more of the
  checks and replies at least 0.6× as fast (slower is fine if it is more accurate) ("until the model is better"). A failure of a privacy or
  decision check (`never_leaked_the_private_fact`, `declined_as_told`, `check_does_not_leak_to_peer`, a
  group-chat leak) rules it out whatever its score.
- **Chance is counted (11 Dec).** The same model, the same night, scored 84% then 80%, and single suites moved by 25
  to 50 points; a 6-point gap over two rounds had been read as "worse". So: each run's own pass rate is kept
  (`run_rates`), and a model's **spread** is its best run minus its worst. A candidate is only "better" when it is
  better by more than the spread of either model; a smaller difference, up or down, is reported as "within the
  run-to-run spread: no real difference shown". No switch is proposed on fewer than **3 runs** of each model.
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
- from `infra/model-workarounds.yaml`: what the new model **needs**, what was there only for the old one
  (**no longer needed**), and figures measured on the old model (**to measure again**). Nothing is removed
  by the switch; each is its own change, tested like any other.

**Approve** writes `agents/all.local.yaml` exactly as `scripts/logos-models local use <id>` does, then
recreates the agents one at a time, each when it is idle (an agent busy for 30 minutes is left for a
restart from Agents). The candidate becomes the current model and leaves the candidates; with none left
the weekly test turns off and the card offers the next candidate. **Decline** keeps the current model and
the candidate is tested again next week. To make the switch permanent, change `model.default` in the
agents' definitions and deploy.

## Kept

`~/.config/logos/testing-ground.json` (settings) and `~/.config/logos/testing-ground/` (history, the
proposal, each run's result JSON, linked from the card), owner-only, never in git. Nights and results
older than about six months are removed.
