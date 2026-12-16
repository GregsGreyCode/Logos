# Model gateway

Every agent with `model.gateway: true` sends its model calls through one gateway container
instead of talking to a model provider itself (story S2.9).

```
agent sandbox --(its own capped key)--> model gateway --+--> local model server (llama-swap; free)
                                                        +--> paid providers (real keys live here only)
```

## Why

- **A hard spend cap per agent.** Each agent has `budget.monthly_usd`. Past it, the gateway answers
  HTTP 402 until the month rolls over. Local model calls cost nothing and never count.
- **Real API keys never enter a sandbox.** An agent holds only its own gateway key, and its network
  policy allows the gateway address, not the providers.
- **One place to add a provider.** Add a key, list the provider on the agents that may use it.

## Setting it up

There is nothing to install by hand. `scripts/logos-agent up <name>` starts the gateway when the
agent needs it and restarts it when budgets, agents or provider keys change. To manage it directly:

```shell
scripts/logos-models up       # write config from agents/*.yaml, start or restart
scripts/logos-models status   # address, paid providers, each agent's budget
scripts/logos-models down     # stop (spend history stays on the logos-models volume)
```

In an agent definition:

```yaml
model:
  provider: lmstudio
  base_url: http://192.0.2.117:1234/v1   # real address in agents/<name>.local.yaml
  default: qwen/qwen3.6-35b-a3b
  context_length: 65536        # fallback only: set from the server's window when the agent starts
                               # (one slot: the window less 16,384 for the reply; several: 3/4 of it)
  load_context_length: 96512   # only for a server that loads a model on request: the window Logos
                               # loads it with, if larger. On llama-swap the window is llama-swap's
                               # own config (config.yaml on the model PC) and Logos sends none.
  gateway: true
  allow: []            # paid providers this agent may use, e.g. [anthropic]
budget:
  monthly_usd: 5
```

## Adding a paid provider

1. Put its key in `~/.config/logos/models.env` (create it, mode 600):

   ```
   ANTHROPIC_API_KEY=sk-ant-...
   ```

   Recognised names: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `GEMINI_API_KEY`.
2. Add the provider to `model.allow` of each agent that may use it.
3. Run `scripts/logos-models up`.

The agent then asks for a paid model by its full name, `<provider>/<model>`. To make one the
agent's default, set `model.default` to that name.

## How it works

- The gateway is [Bifrost](https://github.com/maximhq/bifrost), pinned by image digest in
  `gateway/model_gateway.py`. Its config file is generated; do not edit it.
- It listens on the Docker bridge address (usually `172.17.0.1:8089`), which sandboxes can reach and
  the LAN cannot. Its admin API and web UI stay locked.
- Each agent's gateway key is generated on its first `up` and kept in its home volume (`.env`,
  `LOGOS_MODEL_KEY`). hermes is configured with `provider: custom` pointing at the gateway.
- Spend is tracked in the `logos-models` Docker volume and survives restarts and config changes.

## What was tested

With a made-up price on the local model: a key over its cap is refused (HTTP 402) for plain and
streaming requests, a wrong key gets 401, spend survives a restart, and a changed cap in the config
takes effect on restart. An agent behind the gateway passed the brain-write checks.

Not yet tested: a real paid provider (no key has been attached).

## The local model server

Local model calls end at the local model server. The reference server is llama-swap
(docs/llama-swap.md): it loads the model with the settings in its own config.yaml, and Logos only lists,
wakes and unloads models there. The rest of this section is about a server that loads a model by itself when a request names one
(not llama-swap): it does so with its own default context size, and may treat a second download of the same model (for
example `qwen3.6-35b-a3b` next to `qwen/qwen3.6-35b-a3b`) as a different model and load both.
`gateway/local_models.py` is the one place that decides what should be loaded:

```shell
scripts/logos-models local               # what the agents need, what is loaded, anything extra
scripts/logos-models local load          # load what the agents need, with their context size
scripts/logos-models local unload <id>   # unload one model
scripts/logos-models local tidy          # unload loaded models that no agent uses
scripts/logos-models local use <id>      # switch every agent to another model on the server
scripts/logos-models local use default   # back to the model in each agent's definition
```

`use` is for when the graphics card is needed for something else: it writes the model into the
untracked `agents/all.local.yaml` (which applies to every agent), unloads the model the agents
were using, loads the new one and restarts the agents, about two minutes in all. If the model
server is switched off it still switches the agents; the model loads when the server is back.

- On such a server, `logos-agent up` loads the agent's model if it is missing, and replaces it if it is
  loaded with too small a window. It never loads a second copy. On llama-swap it only checks that the
  model answers (`/upstream/<model>/health`).
- Web chat checks before each message. If the model was unloaded, it loads it with the agent's
  settings and the chat says "Loading the model" while it waits.
- Matrix messages go straight from the agent to the gateway, so there the server's own
  on-demand loading applies.

## Taking turns on the model (the queue)

Three agents share one model on one GPU. Two long requests at once split the server's one window
("Context size has been exceeded": seen in the same minute across agents at 01:31, 09:51 and 09:53
on 20 Nov), and on one 16 GB card two replies at once are each slower. So since 4 Dec the model
writes **one reply at a time**, and each agent gets nearly the whole window as its memory
(llama-server `--parallel 1`, docs/llama-swap.md; 118,784 of a 135,168 window). The model guard
queues chat requests (`Gate` in `gateway/model_guard.py`):

- **One at a time** (`SLOTS` = 1; `GUARD_SLOTS` overrides; never more than the server's own
  `parallel`, read every ten minutes: on llama-swap from llama-server's own `/props` `total_slots`, else
  `/running`'s command line).
  If the server still runs several slots the guard keeps to one, and the Models page warns: "The
  model PC still runs 3 slots: set --parallel 1 in config.yaml and Restart the model".
- **The speaker first, then people, then scheduled work.** A question from the house speaker goes
  before everything waiting; it does not cut a running reply short, it goes next. Then people's
  messages, first come, first served. A request carrying hermes's "You are running as a scheduled
  cron job" line (consolidation, digests, briefings, noticeboard checks) waits behind both.
  A sub-agent's request (`who: "sub"`, known by the `user: "logos-sub:<agent>"` field Logos has hermes add
  to a child run's requests) waits with scheduled work, by arrival: see [subagents.md](subagents.md).
- **Nothing waits for ever.** Every 5 minutes (`AGE_BUMP`, `GUARD_AGE_BUMP`) in line moves a
  request one step up: scheduled work then joins people's messages by arrival, so a busy chat
  cannot hold a job back for good (never ahead of the speaker). Only the first in line may go, so a
  large request is never passed over.
- **Never stuck.** One request always runs alone, however large. After 300 s in the queue the
  first in line may go in beside another only if the server has a free slot of its own; with one
  slot it keeps its place (the server would only queue it, out of order). A reply that loops is cut
  (`LoopWatch`: its thinking or a tool call's arguments), and every reply ends by Bifrost's 900 s. When the model server is known to be off,
  requests skip the queue and get the "AI computer is off" answer at once. The "context full" retry
  stays as a backstop.
- **Who is waiting.** `/guard/health` shows `queue.line`: who is in line (speaker, person,
  scheduled) and for how long, in the order they will go, and `server_slots`. The chat's "is thinking"
  line says "waiting its turn" when the model is busy with the speaker or a scheduled job, and how many
  more replies wait.
- **What holds it (8 Dec).** The Models page's **The model now** card and the **Model queue** widget
  (`GET /api/v2/models/queue`, `gateway/ui/model-queue.js`) show what has the model this moment
  (whose, what kind of work, for how long, and whether the model is still reading the conversation,
  thinking or answering), who is in line, and the last replies with what each took and how long it
  had waited. A long scheduled job followed by a message that "waited 85 s" is the hold-up. The guard
  tells whose a request is from the one line every agent's instructions carry ("In Logos you are
  called **…**", `gateway/agent_rename.py`): `doing` and `recent` in `/guard/health`, and `agent` in
  each log line. Names and numbers only, never what was said. Whoever manages the models sees the
  agents' names; other people see the kind of work only.
- **What waits for the AI computer (8 Dec).** The same answer carries what is parked until it is back
  (`parked`, `parked_n`, `parked_kinds`, `parked_more`): every agent's waiting chat messages, the scheduled
  jobs that will be run again and a noticeboard check the outage stopped. Since 9 Dec the agents tell Logos
  themselves (`POST /api/v2/agent-parked`, `gateway/parked_work.py`) and the answer is a list in memory. The guard
  does not hold these: each is tried again by the part that kept it (docs/model-downtime.md, "One list of
  what is waiting").
- **Stopping one (8 Dec).** A long turn asked at the house speaker could not be stopped. Whoever manages
  the models gets a **Stop** button on the running request and on each one in line (the card and the
  widget; `POST /api/v2/models/queue/stop`, the guard's `POST /guard/cancel {"id"}`). The guard closes
  its connection to the model server, which stops writing, and gives the caller a whole, well-formed
  reply that says only "Stopped." (after the answer so far, when it had begun), so the agent's turn
  ends there; the same request sent again within two minutes gets that reply at once, without the
  model. A waiting one never reaches the model. What the agent had already done in that turn (a
  light switched, a note written) is not undone. No sandbox may call it (their policy allows only
  `GET /guard/health`).

**Measuring.** Each chat request is logged as one JSON line
(`docker logs logos-model-guard | grep '"event": "chat"'`): who (person or scheduled), the
estimate, `waited_s`, `alongside` (how many others were running), `seconds`, and the token counts
when the server reports them. `/guard/health` shows the queue now and since start. Before 4 Dec,
with two at once, sharing roughly doubled `seconds` (`alongside: 1`), which is why one slot answers
each person about as soon and leaves the whole window to one conversation.
Since 11 Dec the line of a named agent's chat (not the model test's) also has `shape`: the sizes, in characters, of the
parts of its prompt (personality, rules, memory, skills, other, tool descriptions, conversation), the count of messages,
pictures and tools, the tool descriptions' size per tool server, and the largest tools by name. Sizes and tool names only,
never any of the prompt's words (`model_guard.prompt_shape`; `docs/models-page.md`, "Fixed prompt size").

## When the model server is off

The model server runs on a machine that is also used for other things, so it is sometimes off.
That machine then drops connections without answering, and without help every caller would
wait out a fifteen-minute timeout in silence. Three things prevent that:

| Where | What happens | How fast |
| --- | --- | --- |
| Model guard (`logos-model-guard`, `gateway/model_guard.py`) | Sits between the gateway and the model server. If the server does not accept the connection, the guard tries again every 5 seconds for up to a minute, then refuses the call with a plain 503: "The local model server is switched off or busy". Otherwise traffic passes straight through, streamed. | up to 60 s |
| Agents (hermes `agent.auto_recovery_cycles: 0`) | After the normal three attempts the agent tells the person the model is unavailable, with the guard's words, instead of retrying in the background for another eight minutes. This is what a Matrix message gets. | about 20 s |
| Web chat | Checks the model server before handing the message to the agent. If it is off, the chat says so, gives the typed words back, and shows "AI computer off" in the header. | 3 s |

Scheduled jobs that need the model fail the same way while it is off and run again at their
next time. Voice notes are still turned into text, because that runs on this server.

## Paid fallbacks (switched off: the brain stays local)

**Since 2026-11-17 no agent may use a paid model.** Every agent request carries its memories
and brain index, so any request that reaches a cloud provider takes the brain out of the house.
`BRAIN_STAYS_LOCAL` in `gateway/model_gateway.py` enforces this in code: the gateway config
gives each agent only the local model, the gateway container never receives `models.env`, and
`logos-agent up` refuses a definition with `model.fallbacks`, a paid provider in `model.allow`,
a model provider in `providers`, a non-local `model.provider`, or a paid model for the
consolidation or digest job. When the local model is off, agents say so and do not answer.

The planned replacement is a brain-free advisor: a stateless cloud helper that only ever sees
questions the private agent writes for it, through a filter that checks them for personal
identifiers and logs what was sent. The fallback code below is kept, and tested, for that work.


The local model is free but not always there. An agent can name paid models to fall back on,
tried in order:

```yaml
model:
  fallbacks:
    - model: anthropic/claude-haiku-5-5     # first choice when the local model cannot answer
      monthly_usd: 4                        # this provider's share of the agent's monthly total
    - openrouter/google/gemini-2.5-flash-lite   # gets what is left of the total
budget:
  monthly_usd: 5                            # the agent's total for the month, across all paid providers
```

Then `scripts/logos-models up`. Agents do not need restarting: they keep asking the gateway for
their local model, and the gateway does the rest.

- **When it falls back.** Whenever the local model fails: the model guard's refusal while the model
  server is off, a connection error, a timeout, an error reply. And again from one paid model to
  the next when a provider fails (5xx, 429) or has no budget left.
- **Providers need a key.** An entry whose provider has no key in `models.env` is left out, so
  the chain can be written before the keys exist.
- **The money limit is per paid provider, and it is hard.** Each provider may spend its share
  and no more; the shares add up to at most `budget.monthly_usd`. When a provider's share is
  spent it is skipped and the next is tried. When every share is spent the agent has the local
  model only, and says the model is unavailable while that is off.
- **The local model is never refused for money.** The limit is deliberately not put on the
  agent's key as a whole: Bifrost enforces a key-wide limit on every call, including free local
  ones, so reaching it would stop the agent altogether. (When a key-wide limit from an earlier
  config is no longer wanted, `logos-models up` removes it from the gateway's store; Bifrost
  does not do that by itself.)
- **Which model answered.** Every reply carries it: `model` in the body, and the
  `x-bifrost-provider` / `x-bifrost-resolved-model` / `x-bifrost-routing-info-is-fallback`
  headers. The gateway's log (`logs.db` on the `logos-models` volume) records it with the cost.
- **Waiting for the model server** (story D1). When the server does not accept a model request, the
  guard tries again every 5 seconds for up to a minute before answering "switched off" (503,
  `model_server_off`), so a reload or a short close only makes the reply slower. The same goes
  for the "Context size has been exceeded" refusal when other requests fill its shared
  context: the guard holds the reply until its first bytes arrive, and if they are that refusal
  it sends the request again. Lookups (model lists, health) never wait. After a request has
  waited the whole minute in vain, the next ones in the following 2 minutes are answered at once
  (hermes retries a failed call). Tune with `GUARD_WAIT` (seconds). `GET /guard/health` tests
  the connection to the model server and says whether it is off and since when. What the agents do
  while it is off: `docs/model-downtime.md`.
- **`model.fallbacks` replaces `model.allow`** for that agent: with a chain, only the models in
  it can be reached.

Under the hood this is one Bifrost routing rule per agent (`governance.routing_rules`, scoped
to the agent's virtual key) and a `budgets` entry on each paid provider config.

### The model test's requests

The nightly model test (docs/model-testing-ground.md) must never hold the household up. The guard knows its
requests two ways: by the test agents' names (`GUARD_TEST_AGENTS`, from every agent with `role: test`) and by
the path they come in on: `/test/v1/...` (`scripts/logos-eval --via`: the speed checks and the screening's
figures; passed on exactly as sent) and `/test/agent/v1/...` (`--via-agent`, 16 Dec: the mail and group chat checks,
which stand in for an agent; they get the model profile's fixes as an agent's request does, the test's own version
of a fix from `/guard/test-fixes` too, and their log line says `"door": "agent"`). They are the kind `test`: last in the line,
never moved up by waiting, never sent in beside another reply. A test request that has the model is cut once a
household request has waited 90 s behind it (`GUARD_TEST_YIELD`; the house speaker: at once), logged as
`yielded`. A test request whose caller hung up, while it waits or while the model reads its prompt, is dropped
(`gone`; `GUARD_DROP_GONE=all` does the same for every kind, `off` for none). `POST /guard/drop {"who":
"test"}` stops every test request, running and waiting; nothing of the household's can be cleared that way.

**Requests with no name on them (11 Dec 2026).** The test's bench agent also sends requests that carry no agent's
name: hermes's own side calls (its summarising and command-safety helpers, some 8,600 tokens each). The guard
took them for a person's. So the test says which model it is running, and a chat request that names no agent, is
not the house speaker's and asks for **exactly that model** is the test's (logged with `"who": "test"` and
`"by_model": true`). Model ids are compared as the model server names them: the model gateway passes
`lm-studio/example/model-a` on as `example/model-a`, and the guard takes the provider's name off both sides
(`plain_model`); nothing else is loosened. A sub-agent's request and a named agent's are never taken this way.

- With the model held (below), the test says it with the hold: `"model": "<id>"` in `POST /guard/hold`, at each
  change of model and every minute. It ends with the hold.
- When the test gives way (a night), it says it for a **candidate only**: `POST /guard/test-model {"model":
  "<id>"}`, again every minute; `{"model": ""}` takes it back. The guard forgets it 2 minutes after it was last
  said (`TEST_MODEL_KEEP`). `/guard/health` shows what counts now as `test_model`.
- While a night runs the household's **own** model, nothing is said: the household's own unnamed requests ask for
  that model too, and the two cannot be told apart from the request. They stay a person's, as before (see
  docs/model-testing-ground.md, "Requests with no name on them").
- **One fix's version for the test (15 Dec)**: `POST /guard/test-fixes {"model": "<id>", "fixes": [{"id", "does",
  "on", "settings", "models"}]}` gives the requests the guard takes for the test's, for that model, that version of
  those profile fixes (Model improvement's with-and-without proof, docs/model-improvement.md): the bench agent's own
  named requests and those under `/test/agent/v1` (by their path, only the test's). Never the household's, even for
  the same model, and never an unnamed request on the ordinary path. Said again every minute, forgotten after 2; `{"fixes": []}` clears it. `/guard/health`
  shows it as `test_fixes`, and each such request's log line as `"test_fixes"`.

### The model held for the test ("Test now, on its own", 11 Dec 2026)

The other way round, by the owner's choice and for a window he sets: a model test started with "Agents wait"
(docs/model-testing-ground.md) has the model to itself, so that nothing swaps the model away under its runs.

- `POST /guard/hold {"until": <epoch seconds>, "by": "test", "says": "14:00", "model": "<id>"}` begins the hold,
  and says it again (the test does, every minute, and at once when it turns to another model). `model` is the one
  the test is running now (left out: as it was; `""`: none). `DELETE /guard/hold`, or `POST /guard/hold
  {"release": true}`, ends it.
  `/guard/health` shows it as `hold` (`until`, `since`, `by`, `says`, `left_s`, `model` when said; `null` when there is none) and
  `queue.held`. `says` is the end as a clock time in the household's own time (the guard's container has no time
  zone of its own).
- **While it holds**, nothing of the household's runs. A request of an agent that can park it is refused at once
  with a 503 `model_busy` (reason `testing`, with `until` and `says`), and the agent does the work when the hold
  is over (docs/model-downtime.md, "Busy, tested, or too slow"). A request that cannot be parked (an agent made
  before 11 Dec, a sub-agent's, one that names no agent) stays in the line (`queue.line`) as before: its caller's
  own time limits still apply, and one whose caller hung up leaves the line. The test's requests go first and are
  not cut for a household request that waits. A request that names no agent and asks for the model the test is
  running is the test's (above): the bench agent's own side calls, which were held with the household's in the
  first such test and made a check of 193 s take 641 s. While the test runs the household's own model, the
  household's unnamed requests for it (Logos's own small calls) pass too: they need no swap. A reply that was already being written when the hold began
  finishes.
- **The house speaker** never waits in silence: a speaker request gets a whole, ordinary reply at once, "The model
  is being tested until 14:00." (logged as `chat_held`; nothing reaches the model). Logos itself says the same
  before it hands a spoken request to the agent (`gateway/model_ready.py`: reason `model_testing`, from the
  guard's `hold`), so this is the backstop for a turn already under way.
- **When it ends**, `/guard/health` says the model is free again (`busy: null`) and each agent sends what it
  parked, oldest first, one at a time. What stayed in the line goes as it would have: people's messages first,
  oldest first, then scheduled work. Time spent held does not count as waiting, so a job is not moved up among
  people's messages for it (nor refused for the line's bound).
- **It always ends.** At `until`, whatever the test does; never later than 12 hours after it began, however often
  it is set again (`HOLD_MAX`); and when nobody has said it again for 2 minutes (`HOLD_WATCHDOG`,
  `GUARD_HOLD_WATCHDOG`): a test that crashed or was killed cannot leave the household without its agents for
  longer than that. Each end is logged (`hold_ended`, with why).
- **Over a restart.** The hold is kept in `GUARD_STATE` (`hold.json`, beside `recent.json`) and restored when the
  guard starts, if its time has not come; whoever set it then has 2 minutes to say so again.
- The chat says why no answer comes ("Being tested until 14:00. Messages will be answered after.", where "AI
  computer off" is said), from `testing_until` in `/api/v2/activity`, `/api/v2/model` and `/api/v2/home`, and
  `hold_until` in `/api/v2/models/progress`.

These paths are as open as `/guard/cancel` and `/guard/drop`: to whatever can reach the guard's port.

### Refused to be done later (`model_busy`, 11 Dec 2026)

The guard's second refusal, beside `model_server_off`: the model is there but this request would wait too long.
Reason `testing` (a hold, at once) or `line` (it has waited `LINE_BOUND`, 600 s, `GUARD_LINE_BOUND`, in the line;
0 turns that off). Sent only to an agent whose instructions carry `<!-- logos:parks -->` (written by
`scripts/logos-agent up` with the plugin that parks it); everything else waits in the line as before. The body,
who is refused, what `/guard/health`'s `busy` says and what each agent does with it:
docs/model-downtime.md, "Busy, tested, or too slow". `queue.refused` counts them; each is logged as `chat_busy`.
