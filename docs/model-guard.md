# The model guard

A small proxy between the model gateway and the local model server (`gateway/model_guard.py`, stdlib only). Every
local model call passes through it. It is the one place that decides whose turn it is on the model, and what a
caller is told when the model cannot be had.

```
agent sandbox --> model gateway (8089) --> model guard (8094) --> local model server
```

- Container `logos-model-guard`, port 8094 (`model_gateway.GUARD_PORT`) on the Docker bridge address, which
  sandboxes can reach and the LAN cannot. `scripts/logos-models up` starts it (`ModelGateway.guard_up`), in the
  agent image, with its one file mounted read-only. See [model-gateway.md](model-gateway.md).
- What people and agents experience when it refuses a request, and what parks and re-sends the work:
  [model-downtime.md](model-downtime.md).
- It keeps no text. Its log and `/guard/health` carry names, kinds, sizes and times only.

## The queue

The model writes **one reply at a time**, so each agent gets nearly the whole window as its context
([llama-swap.md](llama-swap.md#how-logos-reads-the-window-and-slots)). Chat requests wait their turn in `Gate`.

| Order | Kind (`who`) | How the guard knows it |
| --- | --- | --- |
| 1 | `speaker` | a question from the house speaker. It does not cut a running reply short: it goes next |
| 2 | `person` | everything else that names an agent, first come, first served |
| 3 | `scheduled` | the request carries hermes's "You are running as a scheduled cron job" line (`CRON_MARK`): consolidation, digests, briefings, noticeboard checks |
| 3 | `sub` | a sub-agent's request (the `user: "logos-sub:<agent>"` field, `SUB_MARK`): it waits with scheduled work, by arrival. See [subagents.md](subagents.md#how-it-queues) |
| 4 | `test` | the model test's requests (below): last, never moved up |

- **Slots.** `SLOTS` is 1. It is never more than the server's own slots, which the guard reads every ten minutes
  (`OPTIONS_TTL`): on llama-swap from llama-server's `/upstream/<model>/props` `total_slots`, else `--parallel` in
  `/running`'s command line. If the server runs several slots the guard still sends one reply at a time, and the
  Models page warns "The model PC still runs 3 slots: set --parallel 1 in config.yaml and Restart the model".
- **Only the first in line may go**, so a large request is never passed over. One request always runs alone,
  however large.
- **Nothing waits for ever.** Every 300 s in line (`AGE_BUMP`) moves a scheduled or sub-agent request one step
  up: it then joins people's messages by arrival, never ahead of the speaker.
- **After 300 s** (`MAX_QUEUE_WAIT`) the first in line may go in beside another reply, but only when the server
  has a free slot of its own. With one slot on the server it keeps its place. A speaker question's limit is 5 s
  (`SPEAKER_MAX_WAIT`), but it goes in beside another reply only when the guard's own `SLOTS` is more than one.
- **Lookups never queue** (model lists, health), nor does a request sent while the server is known to be off.
- **Whose a request is.** The guard reads the agent's name from the one line every agent's instructions carry
  ("In Logos you are called **…**", `gateway/agent_rename.py`; `agent_of`).

## Stop

Whoever manages the models has a **Stop** button on the running request and on each one in line (the Models
page's **The model now** card and the **Model queue** widget; `POST /api/v2/models/queue/stop`, which calls the
guard's `POST /guard/cancel {"id"}`).

- The guard closes its connection to the model server, which stops writing, and gives the caller a whole,
  well-formed reply that says only "Stopped." (`STOP_SAID`; after the answer so far, when it had begun). The
  agent's turn ends there.
- The same request sent again within two minutes (`STOP_MEMORY`) gets that reply at once, without the model.
- A waiting request never reaches the model.
- What the agent had already done in that turn (a light switched, a note written) is not undone.
- No sandbox may call it: their policy allows only `GET /guard/health`.

## When the model server does not answer

- The guard gives the server 3 s to accept a connection. If it does not, it tries again every 5 s
  (`RETRY_EVERY`) for up to a minute (`WAIT`), so a reload or a short close only makes the reply slower.
- Then it answers 503 `model_server_off`: "I can't answer right now: the AI computer is off. I'll reply here as
  soon as it's back on." (`OFF_MESSAGE`).
- After a request has waited the whole minute in vain, requests in the next 2 minutes (`KNOWN_OFF`) are answered
  at once and logged as `chat_off`, so a caller's own retries do not each wait a minute.
- **Context full.** A server that shares one window between slots can refuse a request with "Context size has
  been exceeded" inside an otherwise normal reply. The guard holds a reply's headers until its first bytes
  arrive; if they are that refusal, it waits and sends the request again within the same minute. A request that
  really is too large still fails, and hermes then shortens the conversation.

## The loop watch

`LoopWatch` reads each streamed reply and cuts one that goes round in circles. Text that repeats compresses far
better than real text, so the score is a compression ratio.

| What is watched | Cut when | Constant |
| --- | --- | --- |
| The reply's thinking | the newest 12,000 characters (`LOOP_WINDOW`) compress 8 times or more, checked every 2,000 characters (`LOOP_EVERY`) | `LOOP_RATIO` 8.0 |
| A tool call's arguments, per call | the newest 12,000 characters score 50 or more, or are one piece repeated word for word at least 3 times | `TOOL_LOOP_RATIO` 50.0, `TOOL_LOOP_REPEATS` 3 |

- The answer itself is not watched: a long table can repeat and be right, and hermes's own check covers answers.
- For scale: real thinking scores under 5 and a loop 27 or more. Arguments are alike by nature (files, emails
  and docs score 2 to 4, tables 5, JSON lists 9 to 11, objects identical but for an id about 35), which is why
  their bar is higher.
- A cut drops the connection without the closing chunk. hermes takes that as a dropped stream and asks again by
  itself. The guard remembers the request for 600 s (`LOOP_MEMORY`) and sends the retry on with a little more
  temperature (+0.3, `LOOP_TEMPERATURE`; from 0.6 when the request sets none, at most 1.0).
- The log line has `loop_ratio`; a cut logs `"status": "loop_cut"`, with `"loop_in": "tool_args"` for arguments.
- A model's profile can change these settings or switch the watch off (`loop_watch_for`;
  [model-profiles.md](model-profiles.md)).

## The model test's requests

The model test ([model-testing-ground.md](model-testing-ground.md)) must never hold the household up. Its
requests are the kind `test`.

- **How they are known.** By the test agents' names (`GUARD_TEST_AGENTS`, from every agent with `role: test`),
  and by the path they come in on. `/test/v1/...` (`TEST_PATH`, `scripts/logos-eval --via`: the speed checks and the
  screening's figures) is passed on exactly as sent. `/test/agent/v1/...` (`--via-agent`: the mail and group chat
  checks, which stand in for an agent) gets the model profile's fixes as an agent's request does, and the test's own
  version of a fix from `/guard/test-fixes`; its log line says `"door": "agent"`.
- **Last in line**, never moved up by waiting, never sent in beside another reply.
- **Cut for the household.** A test request that has the model is cut once a household request has waited 90 s
  behind it (`TEST_YIELD`; the house speaker: at once). It is logged as `yielded` and its caller asks again.
- **A caller that hung up.** A test request whose caller is gone, while it waits or while the model reads its
  prompt, is dropped (`gone`). `GUARD_DROP_GONE=all` does the same for every kind, `off` for none.
- **`POST /guard/drop {"who": "test"}`** stops every test request, running and waiting. Nothing of the
  household's can be cleared that way.

### Requests with no name on them

Some of the test agent's requests carry no agent's name: hermes's own side calls (its summarising and
command-safety helpers). So the test says which model it is running, and a chat request that names no agent, is
not the house speaker's and asks for **exactly that model** is the test's. It is logged with `"who": "test"` and
`"by_model": true`.

- **`plain_model`.** Model ids are compared as the model server names them. The model gateway passes
  `lm-studio/example/model-a` on as `example/model-a` (`lm-studio` is the gateway's name for the local provider,
  `LOCAL_PREFIX`), and the guard takes that prefix off both sides. Nothing else is loosened.
- A sub-agent's request and a named agent's are never taken this way.
- **With the model held** (below), the test says the model with the hold: `"model": "<id>"` in
  `POST /guard/hold`, at each change of model and every minute. It ends with the hold.
- **When the test gives way**, it says it for a candidate only: `POST /guard/test-model {"model": "<id>"}`, again
  every minute; `{"model": ""}` takes it back. The guard forgets it 2 minutes after it was last said
  (`TEST_MODEL_KEEP`). `/guard/health` shows what counts now as `test_model`.
- **While a test that gives way runs the household's own model, nothing is said.** The household's own unnamed
  requests ask for that model too, and the two cannot be told apart from the request. They stay a person's. What
  that means for the test's figures: [model-testing-ground.md](model-testing-ground.md#telling-that-a-model-is-failing).
- **One fix's version for the test.** `POST /guard/test-fixes {"model": "<id>", "fixes": [{"id", "does", "on",
  "settings", "models"}]}` gives the test agents' own named requests for that model, and those under `/test/agent/v1`, that version of those
  profile fixes (the with-and-without proof, [model-improvement.md](model-improvement.md)). Never the household's,
  even for the same model, and never an unnamed request on the ordinary path. Said again every minute, forgotten after 2; `{"fixes": []}` clears it. `/guard/health` shows it as
  `test_fixes`, and each such request's log line has `"test_fixes"`.

## Hold: the model to the test alone

A model test started with "Agents wait" has the model to itself for a chosen window, so that nothing swaps the
model away under its runs (`Hold`).

- **Setting it.** `POST /guard/hold {"until": <epoch seconds>, "by": "test", "says": "14:00", "model": "<id>"}`
  begins the hold and says it again. `model` is the one the test is running now (left out: as it was; `""`:
  none). `says` is the end as a clock time in the household's own time (the guard's container has no time zone).
  `DELETE /guard/hold`, or `POST /guard/hold {"release": true}`, ends it.
- **While it holds**, nothing of the household's runs.
  - A request of an agent that can park it is refused at once with a 503 `model_busy` (below).
  - A request that cannot be parked (an agent without the mark, a sub-agent's, one that names no agent) stays in
    the line. Its caller's own time limits still apply, and one whose caller hung up leaves the line.
  - The test's requests go first and are not cut for a household request that waits.
  - While the test runs the household's own model, the household's unnamed requests for it (Logos's own small
    calls) pass too: they need no swap.
  - A reply already being written when the hold began finishes.
- **The house speaker** never waits in silence. A speaker request gets a whole, ordinary reply at once: "The model
  is being tested until 14:00." It is logged as `chat_held` and nothing reaches the model. Logos says the same
  before it hands a spoken request to the agent (`gateway/model_ready.py`, reason `model_testing`), so this is the
  backstop for a turn already under way.
- **When it ends**, `/guard/health` says the model is free again (`busy: null`) and each agent sends what it
  parked. What stayed in the line goes as it would have: people's messages first, oldest first, then scheduled
  work. Time spent held does not count as waiting, neither for `AGE_BUMP` nor for `LINE_BOUND`.
- **It always ends.** Each end is logged (`hold_ended`, with why):
  - at `until`;
  - never later than 12 hours after it began, however often it is set again (`HOLD_MAX`);
  - when nobody has said it again for 2 minutes (`HOLD_WATCHDOG`). A test that crashed cannot leave the household
    without its agents for longer than that.
- **Over a restart.** The hold is kept in `GUARD_STATE` (`hold.json`, beside `recent.json`) and restored when the
  guard starts, if its time has not come. Whoever set it then has 2 minutes to say so again.
- **Where the chat reads it.** `testing_until` in `/api/v2/activity`, `/api/v2/model` and `/api/v2/home`, and
  `hold_until` in `/api/v2/models/progress`.

## Refused to be done later (`model_busy`)

The guard's second refusal, beside `model_server_off`: the model is there, but this request would wait too long.

```json
{"error": {"code": "model_busy", "type": "model_busy_testing" | "model_busy_line",
           "reason": "testing" | "line", "until": <epoch or null>, "says": "14:00", "message": "<the plain line>"}}
```

- **`BUSY_CODE`** is `model_busy`. Reason `testing`: a hold, refused at once (a request already waiting when the
  hold begins is refused then). Reason `line`: a person's message or a scheduled job has waited `LINE_BOUND`
  (600 s) in the line. 0 turns the line bound off.
- **Why 600 s.** The model gateway gives a silent request 900 s (`REQUEST_TIMEOUT`), so the refusal always
  arrives while the caller is still there, and an ordinary wait behind one long reply is never refused.
- **Who is refused.** Only an agent that can park: one whose instructions carry `<!-- logos:parks -->`
  (`PARKS_MARK`), which `scripts/logos-agent up` writes at the end of SOUL.md when it copies the plugin that
  understands the refusal. An agent without the mark, a sub-agent's request, a request that names no agent and
  the test's own requests wait in the line instead.
- **`busy` in `/guard/health`** says when parked work may be sent again: `null`; or `{"reason": "testing",
  "until", "says"}` while a hold lasts; or `{"reason": "line", "waited_s"}` while something of the household's has
  waited 120 s or more (`LINE_FREE`).
- `queue.refused` counts them; each is logged as `chat_busy`.
- What each agent does with it: [model-downtime.md](model-downtime.md#busy-tested-or-too-slow).

## Paths

All on the guard's port. Everything not listed is passed on to the model server.

| Path | What |
| --- | --- |
| `GET /guard/health` | the state below. The only path a sandbox may call (sandbox rule `model_health`) |
| `POST /guard/cancel {"id"}` | stop one request, running or waiting. 404 when there is none |
| `POST /guard/drop {"who": "test"}` | stop every request of the model test |
| `POST /guard/hold`, `DELETE /guard/hold` | begin, repeat or end a hold |
| `POST /guard/test-model {"model"}` | the candidate a test that gives way is running |
| `POST /guard/test-fixes {"model", "fixes"}` | one fix's version for the test's requests |
| `/test/v1/...` | the model test's own door: passed on unchanged, as the kind `test` |
| `/test/agent/v1/...` | the test's door for checks that stand in for an agent: kind `test`, with the model profile's fixes |

The `POST` and `DELETE` paths are open to whatever can reach the guard's port; a sandbox's policy does not allow
them.

### `/guard/health`

It tests the connection to the model server for at most a second (`HEALTH_PROBE`), so it answers inside its
callers' 3 s limit.

| Field | What |
| --- | --- |
| `model_server_off`, `off_since` | whether the last try found the server off, and since when |
| `hold` | `null`, or `until`, `since`, `by`, `says`, `left_s`, and `model` when said |
| `busy` | when parked work may be sent again (above) |
| `queue` | `slots`, `server_slots`, `running`, `waiting`, `held`, `line` (each: `id`, `who`, `seconds`, `agent`, `est_tokens`, in the order they will go), `tokens_running`, `window`, `test_running`, `test_waiting`, and since start: `served`, `queued`, `forced`, `refused`, `wait_avg_s`, `wait_max_s` |
| `live` | the replies streaming now: `seconds`, `who`, `thinking_chars`, `answer_chars`, `loop_ratio` |
| `doing` | each request that has the model: `id`, `who`, `agent`, `seconds`, `est_tokens`, `waited_s`, and `phase` (`reading`, `thinking` or `answering`) |
| `recent` | the last 40 finished requests (`RECENT`), kept for a day and over a restart (`recent.json`) |
| `tools`, `turns` | per agent: the tool its turn in progress last called, and the turn's start and request count |
| `test_agents`, `test_model`, `test_fixes` | what counts as the test's now |
| `warm` | the house speaker's warm-ups |

Who reads it: the Models page's **The model now** card and the **Model queue** widget
(`GET /api/v2/models/queue`, `gateway/ui/model-queue.js`), the chat's "is thinking" line
(`GET /api/v2/models/progress`: "waiting its turn" when the model is busy with the speaker or a scheduled job,
and after a minute how far the reply has got), each agent's waiting list, and the model test. Whoever manages the
models sees the agents' names; other people see the kind of work only.

## The log

One JSON line per chat request: `docker logs logos-model-guard | grep '"event": "chat"'`.

- **Fields.** `who`, `agent`, `est_tokens`, `waited_s`, `alongside` (how many others were running), `seconds`,
  `first_s`, `status`, `loop_ratio`, and the token counts when the server reports them. What the Models page adds
  up from them: [models-page.md](models-page.md).
- **`status`.** An HTTP status, or `loop_cut`, `model_off`, `yielded`, `gone`, `stopped`, `dropped`.
- **Other events.** `chat_off` (refused at once, the server known to be off), `chat_busy`, `chat_held`, `hold`,
  `hold_ended`, `test_fixes`, `warm`. Each has a name of its own so nothing that adds up `chat` lines counts it
  as a reply.
- **`prompt_shape`.** The line of a named agent's chat (not the model test's) also has `shape`: the sizes, in
  characters, of the parts of its prompt, the count of messages, pictures and tools, the tool descriptions' size
  per tool server, and the largest tools by name. Sizes and tool names only. See
  [models-page.md](models-page.md#fixed-prompt-size).

## What else it changes in a request

- **The model's profile** ([model-profiles.md](model-profiles.md)): a `reasoning_effort` level the model cannot
  take becomes one it can (`fix_reasoning`), a chat request gets the model's sampling where it sets none, and a
  tool call the model wrote as text becomes a real one.
- **The model PC's thinking level** wins over the agent's ask for a model not set to `default`
  ([model-pc.md](model-pc.md#a-models-settings)).
- **The house speaker.** A speaker request answers without thinking (`reasoning_effort: "none"`,
  `quick_for_speaker`), unless Logos marked that turn as one that may think. A speaker turn Logos marked short gets only its short prompt and the speaker's tools
  (`short_for_speaker`). The guard also keeps the latest speaker request's instructions and tools in memory
  (never what was said) and sends them again every 900 s (`WARM_EVERY`) when nothing has run for 60 s, with a
  one-character question and a one-token answer, so the server still holds them when someone speaks (`Warmer`).
  See [speaker.md](speaker.md#keeping-the-prompt-warm).

## Environment

`scripts/logos-models up` sets the first group. The guard reads the second group too, but nothing in Logos sets
them: they are for running the guard by hand.

| Variable | Default | What |
| --- | --- | --- |
| `GUARD_UPSTREAM` | (required) | the model server's address |
| `GUARD_PORT` | 8094 | the port it listens on |
| `GUARD_STATE` | | where `recent.json` and `hold.json` are kept: `/state`, on the volume `logos-guard-state` |
| `GUARD_PROFILES` | | the model profiles file it reads |
| `GUARD_LOAD` | `{}` | each model's window, for a server that loads a model on request |
| `GUARD_TEST_AGENTS` | | the test agents' names, `\|`-separated |
| `GUARD_PC_THINKING` | `{}` | the model PC's thinking level of each model not set to `default` |
| `GUARD_WARM_EVERY` | 900 | seconds between warm-ups; 0 turns them off. Set from `LOGOS_VOICE_WARM_EVERY` |
| `GUARD_SLOTS` | 1 | `SLOTS` |
| `GUARD_WAIT` | 60 | `WAIT` |
| `GUARD_CONNECT_TIMEOUT` | 3 | seconds to accept a connection |
| `GUARD_MAX_QUEUE_WAIT` | 300 | `MAX_QUEUE_WAIT` |
| `GUARD_SPEAKER_MAX_WAIT` | 5 | `SPEAKER_MAX_WAIT` |
| `GUARD_AGE_BUMP` | 300 | `AGE_BUMP` |
| `GUARD_LOOP_RATIO` | 8 | `LOOP_RATIO` |
| `GUARD_TEST_YIELD` | 90 | `TEST_YIELD` |
| `GUARD_DROP_GONE` | `test` | whose requests are dropped when their caller hangs up: `test`, `all` or `off` |
| `GUARD_HOLD_WATCHDOG` | 120 | `HOLD_WATCHDOG` |
| `GUARD_LINE_BOUND` | 600 | `LINE_BOUND` |
| `GUARD_SPEAKER_THINKING` | | `1` leaves speaker requests' thinking as hermes sent it |

## Checking

```shell
docker exec logos-model-guard python3 -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8094/guard/health').read().decode())"
docker logs logos-model-guard | tail          # "model server not answering", "answering again"
```
