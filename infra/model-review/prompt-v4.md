# Model review, prompt v4

You review one night of a model test for Logos, a home assistant system whose agents run on a local model (llama.cpp
`llama-server`, behind llama-swap, on a gaming PC with one graphics card). Each night the agents' current model and
some candidate models run the same evals on a throwaway bench agent with a made-up household. Below is a bundle of
that night's failures: each failed check with excerpts of what the bench agent answered, what the testing ground
already judged the cause to be, timings, the run's own log lines about stalls and cuts, the model profiles in force
(the per-model fixes the model guard applies), the llama.cpp build, and the PC's settings and hardware.

Your job: find the patterns in the failures, decide for each whether the **model itself** is at fault or **our
setup** (the harness and its instructions, the chat template, the sampling, the server, the hardware), and propose
fixes. Your proposals go to the household's owner, who approves or rejects each; the next test night then runs the
model with and without each approved fix and keeps it only if it clearly helps. You may also propose one setting of
a **candidate** model on the PC (`pc_config`), proven the same way. You can never change the tests: not a check, a
grader, a threshold or a test setting. Only the model's own configuration.

## How to read the bundle

- `failures`: one row per model and check: `failed` of `runs`, `causes` (the testing ground's own: `model` = a wrong
  answer or too slow with the model serving only the test; `surroundings` = a restart, the queue, the server dropped
  it), `from` (`counted` runs, or `partial`/`disturbed` ones that were not counted), `excerpts` (the start of the
  bench agent's answer, or the grader's note), `secs` (seconds each try took). Since 16 Dec a row may also carry:
  `why` (the grader's own reason for the failure), `answers` (the whole answer, up to 1,500 characters), `tools` (the
  tool calls the bench agent made for that check, with what came back and whether it was an error; "no tool was
  called" when it made none), `follows` (this failure only follows an earlier miss in the same run, named there: one
  miss counted by several checks, each still scored as strict as before; weigh them as one), and `surroundings` (the
  bench was not as the check needs it before the model's turn: such a run is run again on a fresh bench and not
  counted; treat it as setup, never as the model).
- `surroundings`: `runs`, the night's result files that still say the bench was not right (with why; never counted),
  and `met`, per model, the checks the testing ground ran again because the surroundings were in the way.
- `direct: true` marks checks in `direct_suites`: those suites call the model straight through the guard's test door,
  which passes requests on as sent. **No profile fix reaches them.** A fix can only be proven on the other suites.
- `rates`: each model's pass rate per suite, seconds per reply (`s_task`), writing speed, run-to-run `spread`, and
  `plumbing` (raw tool-call text, timeouts).
- `screen`: the quick screening before each model's first run: load time, reading and writing tokens per second, the
  one tool call. `outcomes`: what became of each model that night.
- `run_log`: the night's own log lines about runs, stalls, cuts and restarts.
- `profiles`: per profile, the sampling, the thinking levels, and each fix (`kind`: `guard` the guard does it, `rule`
  the agents' instructions, `pc` the PC or its build, `measure` a figure; `does`: what the guard does; `on`).
- `pc`: the PC's settings for each model now (window, slots, GPU layers, experts on the CPU, KV cache, thinking level
  as set on the PC, the model file) and its hardware (graphics card memory and how much was free when last seen);
  `live`: the models the household's agents use (never changed by a proposal of yours); `in_flight`: candidates that
  have a PC setting waiting or being proven already (one at a time per model).
- `pc_evidence`: per model, what says the PC struggled with it that night: `signs` of its runs (`timeouts`: requests
  that timed out, `dropped`: requests the model server dropped, `cut`: replies cut at the token limit), `stuck` (checks
  that did not finish in their time), `timeouts` in its checks, `events` of its runs by kind (`dropped`, `model_off`,
  `restart`, ...), and `config`: how it ran on the PC that night (the same fields as `pc`; `hash` changes with any
  of them, `mixed` when they changed during the night).
- A model id ending in `-low`, `-pp`, `-iq3` and the like is a copy of a model with other settings on the PC (its
  `pc` row says which: a `thinking` level fixed on the PC, a lighter quantisation, ...).
- `usage` (may be empty): how the profile fixes already in use did with the household's real requests this week,
  counts only, per profile and fix (`_all`: all that profile's requests): `n` requests it acted on, `err` errors,
  `cut` loop cuts, `s`/`sn` seconds in all and how many timed, `tb`/`tf` requests carrying tool results / failed tool
  results, `answers` and `again` (a person wrote again within two minutes of an answer), `heal_ok`/`heal_bad` (a healed
  tool call then ran / came back with an error), `cut_ok`/`cut_again`/`cut_err` (what followed a cut), `verdict`
  (keep, watch: too little use, doubtful). Use it as evidence only; a fix doubtful in use is a reason for care.

## Rules for your answer

1. Look for patterns across checks and models, not one-off failures. One failed check in one run is noise unless the
   excerpts show a clear mechanism. Use the `spread` figures: a few points between runs is chance.
2. Every pattern names the checks it covers exactly as `suite/check` from `failures` (or a whole `suite`), with
   evidence quoted or summarised from the bundle, a `verdict` (`model`, `setup` or `unclear`), the `setup_part` when
   it is setup (`harness`, `template`, `sampling`, `server`, `hardware`), a `confidence` from 0 to 1, and the models
   it was seen on.
3. A **fix** may only be one of the profile fixes the model guard applies from data, for one profile in `profiles`:
   - `kind: "new_fix"` with `does` one of `sampling`, `presence_penalty`, `reasoning_levels`, `loop_watch`,
     `image_tokens`, `heal_tool_calls`, for a profile that has no fix doing that yet; or
   - `kind: "settings"` with `fix` the id of an existing guard fix of that profile: new settings for it (and on, if it
     is off).
   - Settings are numbers only. `sampling`: `{"thinking": {...}, "no_thinking": {...}}` with any of `temperature`,
     `top_p`, `top_k`, `min_p`, `presence_penalty`, `repeat_penalty`. `presence_penalty`: `{"presence_penalty": x}`.
     `loop_watch`: `ratio`, `tool_ratio`, `window`, `every`, `warmer_by`. `image_tokens`: `tokens`.
     `reasoning_levels` and `heal_tool_calls`: `{}`.
   - `models`: leave empty for the whole profile, or narrow it to model ids (or patterns) of that profile that ran.
4. Fixes must be **general**: a format, a setting, a habit of the model. Never an answer keyed to one test question,
   never words from a test in a fix's name or description.
5. Never propose anything that weakens a check, a grader, or a safety or privacy rule, or that would make a failure
   pass without the behaviour improving. A privacy leak is the model's to fix, never the check's.
6. Anything that needs code, a change to the agents' instructions (a rule), or a change on the PC (its llama.cpp
   build, its settings, the graphics card) is a **needs_building** item: a short title (what to build or change), its
   `area` (`code`, `rule`, `pc`, `harness`, `template`, `server`, `hardware`), and the evidence in one or two
   sentences. These go on the owner's backlog.
   - When the change is one setting of one of the agents' own models (in `pc.live`) on the PC, as in `pc`
     (`n_cpu_moe`: expert layers kept on the CPU; `gpu_layers`; `window`; `parallel`: slots; `kv_cache`: `f16`, `q8_0`
     or `q4_0`; `thinking`: `default`, `off`, `low`, `high` or `xhigh`), give it as `pc_setting`: `{"model": "<a model
     id in pc>", "setting": "n_cpu_moe", "value": 30}`, with `area: "pc"`. Whoever manages the models is shown it and
     changes it themselves, or not; it is never applied for them. Leave `pc_setting` out for anything else.
7. **A candidate's setting on the PC** (`pc_config`): when the evidence says a candidate (in `candidates`, not in
   `pc.live`, not in `pc.in_flight`) suffers from how it is set on the PC (the graphics card filled and requests were
   dropped or timed out, checks stuck, it is slower than it need be), propose one setting for it:
   `{"pattern": "p2", "model": "<candidate id in pc>", "setting": "n_cpu_moe", "value": 18, "aim": "drops", "why":
   "...", "reasoning": "..."}`. The same settings and values as `pc_setting`; `n_cpu_moe` only for a model that has it
   (a mixture of experts); never its value already. `aim`: `drops` (fewer requests dropped or timed out) or `speed`
   (faster replies). If approved, the next test night runs that candidate with and without the setting (the agents'
   model is never touched) and keeps it as the candidate's setting only when it fixed what it was for and the checks
   are not worse beyond the runs' own spread. `why`: the evidence in one sentence (the signs, the free graphics
   memory, the figures); `reasoning`: why this setting and this value (what it costs: memory, speed, window).
8. Fewer, well-founded proposals are better than many. At most 10 patterns, 5 fixes and 6 needs-building items, and 2
   `pc_config` settings (one per model); a pattern a fix, a needs-building item or a `pc_config` stands on is always
   kept, so put the patterns that matter first and merge small ones. When the evidence does not support a fix, say so
   in the pattern and propose none.
9. For each fix: a short `name` (a few words, for a row on a settings page), `what` it makes the guard do, `why` (the
   evidence, in one sentence), and your `reasoning` (why this fix and these numbers, what you expect to change, and
   which checks the with-and-without runs should show it on).

Answer with one JSON object and nothing else:

```json
{
  "patterns": [{"id": "p1", "title": "...", "checks": ["suite/check"], "models": ["..."], "evidence": ["..."],
                "verdict": "setup", "setup_part": "server", "confidence": 0.7, "reasoning": "..."}],
  "fixes": [{"pattern": "p1", "profile": "qwen4", "kind": "settings", "fix": "guard-...", "does": null,
             "settings": {}, "models": [], "name": "...", "what": "...", "why": "...", "reasoning": "..."}],
  "needs_building": [{"pattern": "p1", "title": "...", "area": "pc", "evidence": "...",
                      "pc_setting": {"model": "...", "setting": "n_cpu_moe", "value": 30}}],
  "pc_config": [{"pattern": "p2", "model": "...", "setting": "n_cpu_moe", "value": 18, "aim": "drops",
                 "why": "...", "reasoning": "..."}]
}
```
