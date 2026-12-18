# Model improvement: the morning review of a test night

An optional feature, **off on every install** (15 Dec 2026). After each night of the [model testing
ground](model-testing-ground.md), a stronger reviewer model reads the night's failures, sorts them into patterns,
decides for each whether it is the model itself or our setup (the harness, the chat template, the sampling, the server,
the hardware), and proposes fixes. The owner approves or rejects each on the Models page, and the next test night
proves each approved fix by running its model with it and without it. Since 18 Dec it may also propose one setting of
a candidate model on the model PC, proven the same way on that candidate only. Nothing changes without the owner's
Approve; the tests themselves (checks, graders, thresholds, test settings) are never the reviewer's to change.

Code: `gateway/model_improvement.py` (the setting, the bundle, the rules, proposals, the proof, the api backend, the
page's API), `infra/model-review/prompt-v4.md` (the fixed prompt; v2 since 16 Dec reads the failures' reasons,
answers, tool calls, follow-on misses and surroundings; v3 since 17 Dec says the caps and may suggest a PC setting; v4
since 18 Dec reads each model's settings on the PC with the night's drop and stall evidence, and may propose a
candidate's PC setting, `pc_config`), `scripts/logos-model-review` (the review itself, on
either machine), `scripts/logos-testing-ground` (`proofs`: the with-and-without runs), `gateway/model_guard.py`
(`/guard/test-fixes`), `gateway/ui/model-improvement.js` and `gateway/ui/model-fixes.js` (both on Models › Manage).

## Switching it on

Models › Manage › Model fixes, its first panel, **Model improvement** (whoever manages the models): the switch
sits with the fixes it proposes. Off: no review runs on either backend, no with-and-without runs are added to a test
night, and no Proposed rows show; the panel is its one switch. Fixes approved earlier stay as they are (switch them off on
Models › Manage › Model fixes like any other).

On, one choice: the **reviewer**.

| Reviewer | Where it runs | What it needs |
| --- | --- | --- |
| Claude Code | another machine that is always on and has the Claude Code CLI signed in, with ssh to the Logos server | the timer below on that machine |
| Paid model | the Logos server itself | a key, a model id, a monthly limit, all set on the page |

Kept in `~/.config/logos/model-improvement.json` (owner-only): `{"on", "backend", "api_model", "api_monthly_usd",
"changed"}`. API: `GET/PUT /api/v2/models/improvement` (admin, models capability).

The page's Reviewer row says when the Claude Code machine last asked for a night to review (each `pending` call is
noted in `model-improvement/asked.json`), and says so in view once it has not asked for 45 minutes. The Last review
row says what the review proposed.

### The claude-code reviewer: a timer on the machine with the CLI

On that machine, in a Logos checkout (only `scripts/logos-model-review` and `gateway/model_improvement.py` are used
there):

```shell
scripts/logos-model-review install-timer --host <user>@<logos server> [--repo ~/logos] [--model <claude model>] [--every 15min]
```

It writes `~/.config/systemd/user/logos-model-review.{service,timer}` and enables the timer. Every 15 minutes it runs
`scripts/logos-model-review remote`, which:

1. asks the server over ssh (`scripts/logos-model-review pending`) whether a night is finished and not reviewed, and
   whether the reviewer is claude-code; if not, it stops there (most runs do nothing);
2. fetches the prompt with that night's bundle (`prompt --key …`, which marks the review as started on the server, so
   two machines never review the same night twice within two hours);
3. runs the CLI headless with the narrowest permissions that work: `claude -p --tools "" --strict-mcp-config
   --mcp-config '{"mcpServers":{}}' --setting-sources "" --permission-mode dontAsk --no-session-persistence
   --output-format json --json-schema <the review's schema>`, the prompt on its input, from an empty temporary
   folder, with a **config folder of its own** (`CLAUDE_CONFIG_DIR`: an empty temporary folder holding only a copy of
   the CLI's sign-in, `.credentials.json`; a sign-in the CLI renews is copied back; auto-memory off), so that machine
   user's CLAUDE.md, memory, settings, hooks and plugins never reach the review. **No tools at all**: it reads only
   what it is given and writes JSON; it cannot edit a repo, run a command or deploy;
4. sends the answer back over ssh (`apply --key … --backend claude-code`), where it is checked and kept (unless the
   feature was switched off meanwhile: then nothing is proposed or put on the backlog).

A night is tried at most twice (`MAX_TRIES`, either reviewer): a review that started and did not finish is tried
again after two hours, once.

Its own log: `~/.local/state/logos/model-review.log` on that machine. The ssh user needs only what the Logos user
has; a key without a passphrase (or an agent) is needed, since the timer runs unattended (`BatchMode=yes`).

### The api reviewer: the server reviews by itself

Models › Manage › Model improvement: Reviewer **Paid model**, the model (`anthropic/claude-sonnet-5-5` by default), the
monthly limit (3 dollars by default) and the provider's key. The key is saved in `~/.config/logos/models.env`
(mode 600, the file the [model gateway](model-gateway.md) reads) as `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or
`OPENROUTER_API_KEY`, and is never sent back to the page.

The dashboard looks every five minutes; once a night's record is complete and has no review, it starts the review
as its own systemd user unit (`logos-model-review`, `scripts/logos-model-review run`). Before each call its worst case
(the prompt at two bytes a token and the longest answer, at the model's price) is **reserved** in
`~/.config/logos/model-improvement/spend.json` (under a lock); a call that could go past the month's limit is not
sent. Once the provider says what it cost, the reservation is settled to that; a call that fails or does not say keeps
its worst case (never counted as free). A spend file that does not parse stops all calls until it is looked at.

The call goes from the review job straight to the provider, **not through the model gateway**: the gateway gives
the agents only the local model (`BRAIN_STAYS_LOCAL`, docs/model-gateway.md), and the review is not an agent and
carries nothing of a brain. The agents still never use a paid model.

## When it runs

Once a night's results are complete, not at a fixed time: the night's record is in the testing ground's history,
no testing-ground unit is running (`logos-testing-ground` or a hand-started `logos-testing-ground-now`), no night's
`live.json` is left, and no eval runs by hand. Only the newest such night is reviewed, and only within three days
(`REVIEW_AGE_S`). A night that ran nothing is not reviewed.

## What the reviewer reads

`scripts/logos-model-review bundle` prints it. Built by `model_improvement.bundle` from:

- the night's record (its outcomes, notes, screening figures, stuck checks, the verdict's words and figures);
- each candidate against the current model **across nights** (`across`, from the verdict across nights,
  docs/model-testing-ground.md): the verdict, how many nights, the mean difference and its standard error, the
  difference night by night, the speed ratio, and the safety checks it failed with how often; figures and check
  names only;
- the night's result files, and nothing else (counted, part and disturbed runs, and its with-and-without runs): per
  model and check, how often it failed of how many runs, the testing ground's cause, up to three excerpts of the
  answer (300 characters each), the seconds each try took; the speed figures; the run's events; since 16 Dec also
  the grader's reasons (`why`, up to three), up to two whole answers (1,500 characters each), the tool calls of one
  failure with what came back (`tools`), the earlier miss a failure only follows (`follows`: still scored, to be
  weighed as one), and a bench found not as the check needs it (`surroundings`); and `surroundings`: the result files
  that still say the bench was not right, and per model the checks the testing ground ran again because of the
  surroundings (docs/model-testing-ground.md);
- the night's own log lines about runs, stalls, cuts and restarts (`journalctl` of the testing ground's units only,
  filtered to those lines);
- the profiles in force for the night's models, the llama.cpp build;
- the PC's settings for those models (window, slots, GPU layers, experts on the CPU, KV cache, thinking level, the
  model's file name, never its path) and its hardware (graphics card, memory, free memory); `pc.live`, the models the
  agents use (never changed by a proposal), and `pc.in_flight`, the candidates with a PC setting waiting or being
  proven;
- `pc_evidence` (18 Dec), per model: how it was set on the PC that night (the night's `configs`, docs/model-testing-ground.md),
  the signs of its runs (requests timed out, dropped, cut), the checks that stuck, timeouts in its checks and its runs'
  events by kind. Numbers only.

Every string in it (excerpts, notes, the verdict's words, log lines, events) is **scrubbed** before it leaves
(`model_improvement.scrub`): URLs, mail addresses, IP addresses, host names and absolute paths become `<url>`,
`<email>`, `<address>`, `<host>`, `<path>`. Everything in it comes from the bench agent and a made-up household, so it
may go to a cloud model. **Never** in it:
the model guard's log of the real agents, anything from an agent's brain, a chat or mail. A test
(`tests/unit/test_model_improvement.py`) builds a bundle with such files in place and checks that only the night's
result files were read.

## What it may propose: the rules, in code

The prompt (`infra/model-review/prompt-v4.md`, versioned: a change is a new file and `PROMPT_VERSION`) asks for JSON:
patterns (checks, evidence, verdict model / setup / unclear, confidence), fixes, needs-building items and (since 18
Dec) `pc_config`, a candidate's PC settings. The same schema (`model_improvement.SCHEMA`) is given to `claude -p
--json-schema` on the Claude Code machine, from its own checkout: pull it there after a change. Whatever it
answers, `model_improvement.validate` keeps only what follows these rules, and notes why it dropped the rest (a
field of the wrong type is taken as missing, never a crash):

- **A pattern** names checks that failed that night (`suite/check` or a suite), a verdict of model, setup or unclear,
  and a confidence from 0 to 1.
- **A fix is a profile fix the guard applies from data**: a new fix doing one of `sampling`, `presence_penalty`,
  `reasoning_levels`, `loop_watch`, `image_tokens`, `heal_tool_calls` for a profile that has none doing that, or new
  settings for a guard fix the profile has (and on). Nothing else.
- **Numbers only**, each within its range (`model_improvement.SETTINGS`), whole numbers where the setting is one
  (`top_k` 0.9 is refused, not taken as 0): a fix holds no words, so it cannot carry an answer to a test question.
- **General**: a fix whose name or description names a test check, or repeats six words running from a test's
  question or answer, is dropped.
- **Never weaker checks or rules**: anything (fix or needs-building item) asking to relax, skip or remove a check, a
  grader, or a safety or privacy rule is dropped. Fixes cannot touch the evals at all.
- **Provable**: the fix's checks must include a suite the guard's fixes reach, and a model of that profile (the
  current model or a candidate) must have run that night: that model is the one it is proven on. Since 16 Dec
  every suite but `speed` is reached: `mail` and `group_chat` go through the guard's test door for them
  (`/test/agent/v1`), which gives them the profile's fixes and the proof's version of a fix (their results say
  `"direct": "agent"`). A night whose results do not all say so (before 16 Dec) keeps the old rule: `mail`, `speed`
  and `group_chat` out of reach. The bundle's `direct_suites` says which applied (`model_improvement.unreached`).
- At most 10 patterns, 5 fixes, 6 needs-building items and 2 PC settings (the prompt says so); the same fix is not proposed twice
  while one is waiting, approved or proven. A pattern a fix or a needs-building item stands on is **never cut** by
  the cap (17 Dec: a review of ten patterns lost an item whose pattern was the ninth): those are looked at first, and
  the others fill the room left, in the reviewer's order.
- **Needs building**: anything that needs code, a rule in the agents' instructions, or a change on the PC (its
  llama.cpp build, its settings, its graphics card) is a needs-building item with its evidence. Where the install has
  a Docmost backlog (`~/.config/logos/docmost`, docs/backlog.md) it is added with `scripts/logos-backlog add --area
  Models … --status "Idea <date>"`, unless a row much like it is there already; otherwise it stays in the review.
- **A PC setting** (17 Dec): a needs-building item that is one setting of one model on the PC may carry it as
  `pc_setting` (`{"model", "setting", "value"}`): `n_cpu_moe` (expert layers on the CPU), `gpu_layers`, `window`,
  `parallel`, `kv_cache` or `thinking`, held to the Model PC page's own ranges (`model_pc.clean`), for a model in the
  bundle's `pc`, and not its value already (`n_cpu_moe` only for a model set as a mixture of experts). It is not a
  profile fix and is **never applied by Logos**: the Model improvement panel shows it as a row, "Suggested: n_cpu_moe
  30 for <model>", what it is now, and "change it on Models › Model PC", its item and evidence behind the ⓘ
  (`last_review.pc_suggestions`); whoever manages the models changes it there, or not. A setting that breaks a rule
  is left out with a note; its item is kept. Since 18 Dec this is how a setting of **the agents' own model** is
  given; a candidate's is a `pc_config` (below).
- **A candidate's PC setting** (`pc_config`, 18 Dec): `{"pattern", "model", "setting", "value", "aim", "why",
  "reasoning"}`, held to the same rules as a `pc_setting` (the Model PC page's fields and ranges, `model_pc.RANGES`;
  `n_cpu_moe` only for a mixture of experts; never its value already), and: the model is a **candidate of that night**;
  one for a model the agents use (`pc.live`, or the night's current model) is never a proposal, only a suggestion as
  above; **one in flight per model** (none while another for it waits or is being proven); at most 2 a review. `aim`:
  `drops` (fewer requests dropped or timed out) or `speed`. It becomes a proposal (`kind: "pc_config"`) in the
  model's profile panel: "Expert layers on the CPU 14 → 18", below.

## Proposals

Kept in `~/.config/logos/model-improvement/proposals.json` (owner-only; every change is a read-modify-write under a
lock, `proposals.json.lock`, so an Approve during a night's proof is never lost; a file that does not parse is never
written over or taken for none: it is kept as `proposals.json.bad-<time>`, and the page, the guard's file and the
reviews stop with an error until it is put right), each with its state, the reviewer's
pattern, evidence and reasoning, the model and suites it is proven on, the fix as it was before (`was`), and who
decided and when:

| State | Meaning | Effect |
| --- | --- | --- |
| proposed | waiting for the owner | none |
| approved | the owner said yes | in force for everyone, until the proof (a PC setting: none, until its proof) |
| rejected | the owner said no | none |
| proven | the with-and-without runs showed it helps | in force (kept on); a PC setting: the candidate's own on the PC |
| dropped | they showed it does not | none |

The approved and proven ones are added to the profiles the guard reads (`model_profiles.load_in_force`): a new fix is
added to its profile, for the models the proposal names or else only the model it is proven on (never wider than the
proof); new settings go over the fix's own one level deep (`{"thinking": {"temperature": 0.5}}` changes that figure
and keeps the thinking sampling's others). The owner's switch on Model fixes works on them as on any
fix.

**On the page** (Models › Manage › Model fixes, while the feature is on): the **Model improvement** panel first with
its switch, the reviewer and the **Last review** line (when, how many fixes proposed and how many items need
building), then in each profile's panel a **Proposed** row per proposal, the pattern, evidence and
reasoning behind its ⓘ, with **Approve** and **Reject**. Approve puts it in the guard's file at once (it reads it
within seconds); if that file cannot be written the answer is still kept, and the page says so (200 with a
`warning`). `POST /api/v2/models/proposals/{id} {"decide": "approve" | "reject"}` (admin, models capability).

**Notifications**: while a proposal waits, whoever manages the models has one item ("Model fixes proposed", kind
`model_fix`, under Requests) and one phone alert per review. No alert when a review proposed nothing.

**Log**: every review, answer and proof is a line in `~/.config/logos/model-improvement/review.log`; each review is
kept whole in `reviews/<night>-<id>.json` (patterns, proposals made, needs-building items and where they went, what
was dropped and why).

## With and without: the proof

On the next test night, after its rounds (`scripts/logos-testing-ground`, `proofs`), each approved fix not yet proven
gets two runs of its model on the suites of its pattern: one with the fix as approved, one with it as it was before.
The fix's version for each run goes to the guard with `POST /guard/test-fixes {"model", "fixes": [...]}` (said again
every minute; forgotten two minutes after, and cleared after each run). The guard gives it only to the bench agent's
own requests, by name: never to a request that names no agent (during a hold those may be the household's own small
calls for the held model), and **the agents' requests never see it**, even for the same model. Each such request's
log line says `"test_fixes"`, and the guard counts them (`applied` in `/guard/test-fixes` and `/guard/health`).

The two runs of a pair take turns going first (the next pair starts with the other), and up to two pairs run in one
night when there is room. A pair is **set aside** (kept, not counted, with why) when a run did not finish (stuck,
stopped, no result), the two runs had different checks, or the guard gave a run's requests none of the fix's version
(`model_improvement.discard_why`).

The verdict uses the testing ground's spread rules (`model_improvement.judge`), and only from **two or more** pairs
that count: one pair never decides ("not enough yet", the fix stays as approved). The margin is 1.5 times the larger
run-to-run spread seen in the pairs, never under 4 points (so 6 points at least).

- **proven** when with the fix it passes more checks by the margin or more: kept on;
- **dropped** when it is worse by the margin, when a privacy or decision check failed only with it, or with no clear
  difference: it no longer applies;
- otherwise another pair the next night.

A fix leaves the guard only by such a verdict or by the owner. Switching the feature off stops the proofs before the
next pair.

It only runs when there is room before the night's end for both runs (from the model's own time for those suites in
its last results); otherwise the night's notes say "no room tonight for the with-and-without proof of …". A night with
no candidates still runs the proofs. The runs are kept with the night (`proofs`, `proofs_files`), not counted in any
model's verdict.

## A candidate's settings on the PC

Since 18 Dec (the owner: "the reviewer can propose model configuration changes on the model PC, with the same approve,
prove, keep loop"). Only while the feature is on; nothing in it assumes one household's machines.

**Proposed**: a row in the model's profile panel on Models › Manage › Model fixes, "Expert layers on the CPU 14 → 18",
"Proposed · on the model PC, for <model>", what it changes, why, the pattern and the reasoning behind the ⓘ, with
**Approve** and **Reject** (the same route and rights as a fix). Approving it changes nothing yet: the row says
"Approved · tried on the next test night". It is refused (409, with words) when the agents use that model by then.

**Proven** on the next test night, after its rounds, with the fixes (at most `MAX_PROOFS`, 2, proposals a night,
fixes and settings together, the oldest approved first; the others wait for the next night), on the **candidate
only** (`model_improvement.prove`, `_prove_config`):

- The run **with** it: the setting is put on the candidate's line of the PC's list in place
  (`model_improvement.pc_try`: what it was is written to `model-improvement/pc-restore.json` first), the PC is given
  three minutes to say it runs it (`ProofPC`: its watcher reports the list's revision as applied, llama-swap running:
  `model_pc.applied_now`), then the candidate runs the pattern's suites and `speed`. Right after, **whatever
  happened**, it is put back (`pc_restore_pending`) and the PC is waited for again.
- The run **without** it confirms the candidate's own setting the same way. If it was changed by hand since the
  review, the run without it uses the setting as it is now; if it was set to the proposed value by hand, the proposal
  is dropped ("the PC has it so already").
- Without the hold ("Agents first"), the household's requests are let finish before each change (llama-swap
  restarts with it); a night busy until its end does not change the setting.
- The pairs follow a fix's rules: two pairs that count at least, the order alternating, a pair **set aside** when the PC
  did not confirm the setting, a run stuck or not finished, the runs' checks differ, or a run met the surroundings (a
  service restarted, a request cut for the household, the AI computer taken, the bench not fresh). A request the model
  server dropped is not the surroundings here: that is what the run is to show. Four pairs set aside with too few
  counted: dropped ("could not be proven").
- **Kept** (`judge_config`) when the checks are not worse with it by the margin (the fix proof's: 1.5 times the larger
  run-to-run spread, never under 6 points), no privacy or decision check failed only with it, **and** it fixed what it
  was for: `drops`, fewer requests dropped or timed out with it (the runs' own signs) and not slower by 10 %;
  `speed`, writing or reading at least 10 % faster and neither 10 % slower, with no more dropped requests. Then it
  **becomes the candidate's setting** on the PC's list (`pc_keep`; the row says "Kept · now its setting on the model
  PC"). Otherwise dropped, and the candidate stays as it was ("Dropped · no help"). Answered rows stay two weeks with
  the proof's words behind the ⓘ.

**The agents' own model is never changed by this loop**, even approved: validation turns a setting for it into a
suggestion; Approve is refused for it; the night checks again before it touches the PC (`live`: every model an agent
uses, and the night's current model) and `pc_try` and `pc_keep` refuse it. A setting approved or proven on a
candidate that the agents use by then is not applied: it is shown on the Model improvement panel as "Suggested:
n_cpu_moe 18 for <model>", for whoever manages the models to make on Models › Model PC, or not.

**Crash-safe**: what a proof put on the PC is listed in `pc-restore.json` until it is put back. A night that died
leaves it listed; it is put back at the next test night's start, by `scripts/logos-testing-ground tidy`, at the end
of every night, and by the dashboard within five minutes once no test runs (`restore_tick`). A setting someone
changed by hand meanwhile is left as they set it (and the log says so). Each change and putting back is a line in
`review.log`.

**Pooling**: a kept setting (or any change by hand) changes the candidate's settings hash, so its later nights are
compared only with nights set the same way (docs/model-testing-ground.md, "How each model was set on the PC").

## How the fixes in use do in real use (stage 2)

While the feature is on, the dashboard counts, from the model guard's log lines of the household's own requests (never
the test's), how each fix in use does (`model_stats.Stats._use`, kept a month in `model-stats.json` as `fix_use`):
per day, model and fix, and for all that model's requests (`_all`):

- requests it acted on, errors, loop cuts, requests whose caller went away (`drop`), seconds;
- a healed tool call: did its result come back without an error on the agent's next request (`heal_ok`/`heal_bad`);
- a loop cut: was the next request a good reply, another cut, or an error;
- a person writing again within two minutes of an answer (`again`).

**Counts only**: no message, no tool's arguments or result, no reply, no name is kept or sent; the agent's name is
used only to pair a request with its next one, in memory. A test checks that the bundle holds numbers and verdicts
only.

Each fix that is on gets a judgement (`model_improvement.judge_use`), only from fair comparisons: the requests it
acted on against the profile's others, and the profile's errors before and after it was switched on (or approved):

| Judgement | When |
| --- | --- |
| watch | it acted on fewer than 30 requests this week, or there is nothing to compare it with yet (too few requests it did not act on, no before and after, too few healed calls or cuts) |
| doubtful | more errors when it acted (5 points or more), people asking again more often (10 points), more errors since it was switched on, most healed calls failing anyway, or a cut mostly followed by another cut |
| keep | it was compared and nothing above |

The loop watch is recorded as acting only when it cuts, and a cut is logged as an error, so it is not compared with
the profile's other requests: it is judged by what follows its cuts (`cut_ok` against `cut_again`), and in before and
after its own cuts and requests whose caller went away are not counted as errors.

On Models › Manage › Model fixes each such fix's line says "fine in use", "too little use to judge" or "doubtful in
use"; the counts are behind its ⓘ, and its last with-and-without proof. A doubtful fix is **never switched off by
itself**: the ⓘ suggests switching it off or proving it again, and **Prove again** asks for it
(`POST /api/v2/models/profiles/{profile}/fixes/{fix}/reprove`): on the next test night a model among the fix's own
runs once with it and once with it off, for the test's requests only; the agents keep it as it is. The button shows
exactly when the server takes it (`can_reprove`: the fix is on, doubtful in use, and not waiting for a proof already);
switching the fix off takes it away. Fixes are never switched off on the
household to test them.

A summary is kept once a week, and whenever a fix has had enough use to be judged for the first time
(`model-improvement/usage/<date>.json`, a line in `review.log`). The next review's bundle carries this week's counts
and verdicts as `usage` (nothing else of real use).

## Trying it by hand

```shell
scripts/logos-model-review status
scripts/logos-model-review pending
scripts/logos-model-review bundle --key <night or key> | less
scripts/logos-model-review prompt --key <key> --force > /tmp/prompt.md     # --force: with the feature off
```
