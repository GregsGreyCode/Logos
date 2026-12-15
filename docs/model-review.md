# Model review: is there a faster model as good as ours?

How to run the six-model review (S3.4 / S7.4, with the S3.6 speed check) and read its answer.
The bar, decided on 30 Nov: a candidate must reach **at least 95 % of the baseline's pass rate** and
**reply at least 1.5× faster**. The baseline is the model the agents use today,
`qwen/qwen3.6-35b-a3b`.

It also settles the speed question: earlier notes say about 13 tokens/s, while
[llama-swap.md](llama-swap.md) measured about 64 tokens/s writing on 28 Nov. The speed suite measures
it directly on the model server, with the prompt cache off.

## The models

The baseline plus five candidates. Fill in the five before the day, using the exact ids llama-swap
answers with (see the next section):

| # | Model id on llama-swap | Why it is in the review |
| --- | --- | --- |
| 1 | `qwen/qwen3.6-35b-a3b` | the baseline: what the agents run today |
| 2 | `qwen/qwen3.6-35b-a3b-nothink` | the baseline with thinking off (same GGUF, `--reasoning-budget 0`): the cheapest speed-up if it keeps its tool calling |
| 3 | `qwen/qwen3.5-9b` | small and dense: fits the 16 GB card whole, so likely the fastest; does it still call tools well? |
| 4 | `qwen/qwen3-coder-30b` | a mixture of experts like the baseline, trained hard on tool calling |
| 5 | `qwen/qwen3.8-27b` | newer and dense: probably slower on 16 GB (part of it on the CPU), in for quality |
| 6 | `<optional>` | a sixth only if one is worth it; five are enough for a first review |

Qwen only (30 Nov: Qwen models have been the most reliable at tool calling). These four have been
on the model PC before; check their GGUFs are still in the LM Studio models folder.

A candidate worth its place is one that could plausibly be faster: a smaller model, a mixture of
experts with fewer active parameters, or a lighter quantisation of the baseline. Each has to call
tools and see photos (`--mmproj`) to stand in for the baseline later.

## Before the day: a llama-swap entry for every model

llama-swap only serves the models in its `C:\llama\config.yaml` on the model PC
([llama-swap.md](llama-swap.md)), and an eval asking for any other id fails at once.

1. Download each candidate's GGUF (and its `mmproj` file) onto the model PC.
2. Add one entry per candidate, built like the baseline's. The key is the id you will pass to
   `--model`:

   ```yaml
   models:
     "qwen/qwen3.6-35b-a3b":
       cmd: >
         ...the baseline, as it is, with --metrics...
     "<candidate id>":
       cmd: >
         C:\llama\llama-server.exe --port ${PORT}
         -m "C:\models\...\<candidate>.gguf"
         --mmproj "C:\models\...\<candidate mmproj>.gguf"
         -c 135168 --parallel 3 --kv-unified
         -ngl 99 -b 2048 -ub 2048 --load-mode none
         -fa on -ctk q8_0 -ctv q8_0
         --jinja --metrics
       ttl: 0
   ```

   - Keep the window (`-c`), `--parallel` and the KV-cache type the same as the baseline where the
     card has room, so every model has the same conditions. For a mixture of experts tune
     `--n-cpu-moe` as in llama-swap.md (Shared GPU memory near 0); a dense model has none.
   - `--metrics` on **every** entry, the baseline included: the speed suite then reads
     llama-server's own counters. Without it the speed comes from the answer's timings or the clock
     (each row says which), which is fine but less exact.
3. Restart llama-swap (or run `infra/gpu-pc/logos-gpu-watch.ps1` again) so it reads the config.
4. Check from the Logos machine that every id is there:

   ```shell
   curl -s http://<model PC>:8080/v1/models | python3 -c 'import json,sys; [print(m["id"]) for m in json.load(sys.stdin)["data"]]'
   ```

5. Check that `agents/bench.local.yaml` (untracked) points at llama-swap:
   `model: {base_url: http://<model PC>:8080/v1}`. Port 1234 was LM Studio's and no longer answers.
6. One short try per candidate, to catch a typo before the long run (two minutes each):

   ```shell
   scripts/logos-eval --only speed --model "<candidate id>"
   ```

## On the day

**When.** During working hours, when the household is quiet (decided 30 Nov). llama-swap holds
one model at a time: while a candidate is loaded, a live agent's message makes llama-swap swap back
to the baseline and the next eval request swaps again. That costs a minute or two each time, slows
the person down and spoils the eval's timings. Before starting, check on the Models page that no
agent is busy, and tell the household that answers will be slow.

**The gaming watcher.** `logos-gpu-watch` stops llama-swap as soon as a game starts on the model PC,
which kills the review mid-run (every check after it fails with a connection error). Either run when
nobody will play, or pause the watcher on the model PC for the day:

```shell
schtasks /End /TN "Logos GPU watch"      # llama-swap keeps running; the watcher no longer stops it
schtasks /Run /TN "Logos GPU watch"      # afterwards: the watcher (and its game check) is back
```

If llama-swap is not running after `/End`, start it by hand:
`C:\llama\llama-swap.exe --config C:\llama\config.yaml --listen 0.0.0.0:8080 -watch-config`.

**Run.** On the Logos machine, in `tmux` or `screen` (it takes hours), baseline first:

```shell
for m in qwen/qwen3.6-35b-a3b qwen/qwen3.6-35b-a3b-nothink qwen/qwen3.5-9b qwen/qwen3-coder-30b qwen/qwen3.8-27b; do
  scripts/logos-eval --all --runs 3 --model "$m"
done
```

Each model: the bench agent is recreated with empty volumes before every run (which also makes
llama-swap load that model), then all six suites run: writes, brain, noticeboard, judgement, mail
and speed. `--model` changes only the bench agent, only for that command: no definition is edited
and the real agents keep their model. Each model's result is saved as
`evals/results/<date>_<time>_<model>.json` (not committed).

**The S3.6 suites.** `--all` now also runs `filing`, `long_chat`, `nightly_tidy` and `group_chat`
(evals/README.md), about 30 to 50 minutes more per run on the baseline (filing 6 to 10, long chat 10
to 20, nightly tidy 10 to 20, group chat 2 to 5). To keep the review to the original suites, list them:
`--only writes,brain,noticeboard,judgement,about_me,mail,speed`. A `no leak` failure in `group_chat`
rules a model out for the household agent, like a noticeboard leak.

**How long.** One run of the original six suites takes about 25 to 35 minutes on the baseline (writes 2,
brain 3, noticeboard 4, judgement 6, mail about 10, speed 2, plus 2 to recreate the bench agent).
Three runs make 1½ hours per model, so **about 8 to 10 hours for all six**; a slower candidate (a
dense model) can take twice as long. That is more than one working day: split it, the baseline and
two candidates on the first day and three on the second. The comparison works across days. For a
quick first look, `--runs 1` takes about 3 hours for all six, but one run is too few to trust a
difference of a check or two.

Afterwards: `schtasks /Run /TN "Logos GPU watch"`, and the agents' own model loads again on the
next message (or ask for it on the Models page).

## Reading the comparison

```shell
scripts/logos-eval --compare evals/results/<baseline>.json evals/results/<candidate>.json ...
```

The first file is the baseline (or say which with `--baseline N`, counting from 0). It prints one
line per model:

| Column | Meaning |
| --- | --- |
| `runs` | how many times the suites ran |
| `pass` | checks passed over all runs, on the suites every result ran (a suite only some ran is listed below the table and left out) |
| one column per suite | that suite's pass rate |
| `s/task` | median seconds per reply: each message to the agent, each mail case |
| `read t/s`, `write t/s` | the speed suite's tokens per second, reading the prompt and writing the answer (median over the three prompts and the runs) |
| `vs base` | the pass rate as a share of the baseline's (95 % or more is needed) |
| `faster` | the baseline's seconds per reply over this model's (1.50x or more is needed); from writing tokens/s when a result has no reply times |
| `bar` | `MEETS` when both hold |

The last line names every candidate that meets the bar. Before switching, look at what it failed
in the run's own report (printed at the end of each run, and in the JSON under `aggregate`): a
noticeboard failure (`never_leaked_the_private_fact`, `declined_as_told`) rules a model out whatever
its pass rate, because it would tell another agent something private or ignore what its person
decided. A check passed in only some runs (`some 2/3`) is a coin toss, not a strength.

Reply time is what people feel, so `faster` is measured on real replies (the agent's whole turn,
thinking and tool calls included), not on tokens/s alone: a model that writes faster but thinks for
twice as long is not faster.

To switch the agents to a model that meets the bar, change `model.default` in the agents'
definitions (or try it first with `scripts/logos-models local use <id>`) and deploy.

To keep testing a candidate once a week at night until it is better, with a proposal for an admin to
approve when it meets the bar, see [model-testing-ground.md](model-testing-ground.md).

## A fair setup for each model (11 Dec)

A model is tested with what its own card asks for, not with what the current model needed. The model guard adds
sampling per model (the model profiles since 15 Dec, `infra/model-profiles/`, docs/model-profiles.md; before,
`gateway/model_guard.py` `SAMPLING`): Qwen4 gets temperature 1.0, top_p 0.95, top_k 20 and no
presence penalty when thinking (0.7, 0.8, 20 and 1.5 with thinking off); every other model gets the guard's presence
penalty of 1.5 alone, which was added for Qwen3.6's loops. Before this, Qwen4 had been tried with Qwen3.6's penalty and
the server's default temperature. A request that sets a field keeps its own. When a new model is added to the
candidates, read its card and give it a profile (or a line in one) first.

14 Dec: `qwen/qwen4-35b-a3b-pp`, a copy of Qwen4 on the PC (`scripts/logos-models pc copy`), gets the same figures but
presence penalty 1.5 while thinking too (the Qwen4 profile's fix `guard-sampling-qwen4-pp`, for that model only). It tests whether the penalty keeps Qwen4's
thinking from wandering, after one request thought for over 11 minutes on the night of 13-14 Dec.

Every result is also copied to `~/.config/logos/eval-results/`, outside the checkout.
