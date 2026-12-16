# Model profiles and fixes

Model-specific fixes of the harness, kept apart from the code so they can follow the models.
Code: `gateway/model_profiles.py` (reading, switches, the page's API, the guard's file), `gateway/model_guard.py`
(`Profiles`, the fixes themselves), `gateway/ui/model-fixes.js` (the page), `infra/model-profiles/*.yaml` (the profiles).

## Profiles

One YAML file per model family in `infra/model-profiles/`: `qwen3.6.yaml`, `qwen4.yaml` and `default.yaml` (any
model no other profile names). A profile holds:

- `models`: the ids or patterns it is for, as the model server names models (`qwen/qwen4*`); an id with its provider
  first (`lm-studio/qwen/qwen4-…`) matches too. Of all profiles the most particular pattern wins (the most
  characters that are not `*` or `?`), so `default`'s `*` comes last.
- `sampling`: `thinking` and `no_thinking` (a request with `reasoning_effort: "none"`), added to a chat request field
  by field unless the request sets the field itself. Used only while the profile's `does: sampling` fix is on.
- `thinking_levels`: the levels the model takes, used only while the model server has not published them yet.
- `fixes`: each with `id`, `name` (short, for the page), `kind` (`guard`: the model guard does it; `rule`: the agents' instructions; `pc`: the
  model PC or its llama.cpp build; `measure`: a figure measured on one model), `does` (what the guard does:
  `sampling`, `presence_penalty`, `reasoning_levels`, `loop_watch`, `image_tokens`, `heal_tool_calls`), `enabled`,
  `settings`, `models` (narrower than the profile's, e.g. the Qwen4 copy `-pp`), and `what`, `why`, `since`,
  `where`. `use: qwen3.6/guard-loop-watch` takes a fix another profile defines, with its own `enabled` and
  `settings`. (`enabled`, not `on`: YAML reads a key `on` as true; a profile that has one is refused.)

Example (`qwen4.yaml`, shortened):

```yaml
name: Qwen4
models: ["qwen/qwen4*"]
sampling:
  thinking: {temperature: 1.0, top_p: 0.95, top_k: 20, presence_penalty: 0.0}
  no_thinking: {temperature: 0.7, top_p: 0.8, top_k: 20, presence_penalty: 1.5}
thinking_levels: [low, high, xhigh]
fixes:
  - id: guard-sampling-qwen4-pp
    kind: guard
    does: presence_penalty
    enabled: true
    models: ["qwen/qwen4-35b-a3b-pp"]
    settings: {presence_penalty: 1.5}
    what: The model guard gives the Qwen4 copy "-pp" … presence_penalty 1.5 while thinking too
    why: one Qwen4 request thought for over 11 minutes in the testing ground
    since: 14 Dec
    where: gateway/model_guard.py add_sampling
  - use: qwen3.6/guard-loop-watch
```

Rules-kind fixes stay where they are (`souls/_shared/judgement.md`); the profile only names them. A profile that
cannot be read fails its unit test (`tests/unit/test_model_profiles.py`) rather than being skipped.

What the guard does for a model, from its profile, in the order it happens to a request: the PC's thinking level wins
over the agent's ask (always, not a fix); a thinking level the model does not take becomes the nearest one it does
(`reasoning_levels`); the sampling, then the presence penalty, are added where the request sets none; a picture counts
`image_tokens` in the queue (with that fix off its base64 text counts); the reply's thinking and
tool-call arguments are watched for loops (`loop_watch`, with its ratio, window and the warmer retry); a tool call
written as text is made a real one (`heal_tool_calls`, below). `default.yaml` has, for every model no other profile names, the presence penalty, the loop watch, the level
mapping and the picture figure.

## Switches

Models › Manage › **Model fixes** (whoever manages Logos): each profile, the one the agents use now first, then the
testing ground's candidates', each fix a row with a switch, what/why/since behind its ⓘ, and for a guard fix how many
requests it acted on in the last 7 days (from the guard's log, `model-stats.json` `fixes`).

A switch is kept in `~/.config/logos/model-fixes.json` (owner-only; `{"switches": {profile: {fix: bool}}, "changed":
…}`; an entry back at the profile's own setting is dropped). API: `GET /api/v2/models/profiles`, `PUT
/api/v2/models/profiles/{profile}/fixes/{fix} {"on": bool}` (admin, models capability).

The guard has Python's standard library only, so it reads JSON, not the YAML: `gateway/model_profiles.py` writes the
profiles with the switches applied to `~/.logos/guard-profiles/profiles.json` (mounted read-only at `/profiles`,
`GUARD_PROFILES`). It is written on every guard start or check (every deploy: an edited profile takes effect then) and
after every switch. The guard looks at the file's time every 5 s and reads it again when it changed: **a switch takes
effect within seconds, without a restart**. The guard logs `{"event": "profiles", …}` when it reads it, and
`profiles_unread` (keeping what it had) when it cannot. With no file at all it falls back to the built-in default.

## Healing tool calls written as text

Qwen models sometimes write a tool call into the answer instead of making it, in Qwen3-Coder's XML form, which
llama-server's parser misses (seen with Qwen4 and its copies in the testing ground's group chat checks):

```
<tool_call>
<function=execute_code>
<parameter=code>
import subprocess; print(subprocess.run(['date'], capture_output=True, text=True).stdout)
</parameter>
</function>
</tool_call>
```

With a profile's `heal_tool_calls` on (Qwen4: on; Qwen3.6: off), the guard turns into
OpenAI `tool_calls`: `<tool_call>` blocks holding `<function=…><parameter=…>` or JSON (`{"name", "arguments"}`), bare
`<function=…>` elements, and an answer that is only JSON (an object or a list of them, or a fenced block). Only tools
the request offered count; arguments must parse (an object; an XML value typed by the tool's schema, JSON for anything
but a string). Text before the first mark stays the answer's text; anything after the calls, or anything that does not
parse, and the whole answer goes on untouched. A parameter the tool does not have still parses (hermes then tells the
model what is wrong, which is better than the person reading the raw call).

Streamed replies (as hermes asks): the text is passed on as it comes until a sign of a mark (`<tool_call>`,
`<function=`, the start of one at the end of a piece, or an answer that starts with `{`); from there it is held, and
released as it came as soon as it is clearly not a mark, or at the end of the reply when it does not parse. Healed, the
held text becomes the `tool_calls` pieces and the reply finishes with `finish_reason: "tool_calls"`; the usage after
it passes as it came. Thinking is never held back. Whole replies are healed the same way. The test's plain door
(`/test/v1`, the evals' `--via`: the speed checks and the screening's figures) is never touched; its other door
(`/test/agent/v1`, `--via-agent`: the mail and group chat checks, since 16 Dec) gets the profile as an agent's
request does, healing included (docs/model-testing-ground.md, "Scored as an agent is served").

Each healed reply's log line says `"healed": n` and has the fix in `"fixes"`; the page counts them per profile.

## A new model

A model is tested with what its own card asks for, not with what the current model needed. Before a new model is
added to the candidates, read its card and give it a profile (or a line in one): its sampling figures above all.

## Fixes a review proposes

With Model improvement on ([model-improvement.md](model-improvement.md)), a reviewer reads each test night and proposes
profile fixes: a new guard fix (a `does` type) or new settings for one a profile has. A proposed fix has no effect; an
approved or proven one is added to its profile (`model_profiles.load_in_force`, from
`~/.config/logos/model-improvement/proposals.json`), so it is in the guard's file and on the page like any other, its
row saying which proposal made it. A `sampling` fix may carry its own figures (`settings: {"thinking": {...},
"no_thinking": {...}}`), used over the profile's.

How a fix is proven with and without it (`/guard/test-fixes`, `Profiles.over`) is in
[model-improvement.md](model-improvement.md).
