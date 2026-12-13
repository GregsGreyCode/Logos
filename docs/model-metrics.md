# Model status and spend in Grafana

The [Models screen](model-gateway.md) shows who answers each agent and what the paid
fallbacks cost. The same figures can be sent to an OpenTelemetry collector once a minute, to
graph and alert on them next to everything else. Logos pushes; it opens no port for this.

## Switching it on

Add the collector's OTLP/HTTP address to the gateway's environment (`~/.logos/.env`) and
restart the gateway:

```
LOGOS_OTLP_ENDPOINT=http://<collector>:4318
```

Without that line nothing is sent. If the collector stops accepting data the gateway logs it
once and keeps trying each minute.

## Metrics

All are gauges, with `service_name="logos"`.

| Metric | Labels | Meaning |
| --- | --- | --- |
| `logos_model_server_up` | | 1 when the local model server answers |
| `logos_model_server_ready` | | 1 when the agents' model is loaded there |
| `logos_service_up` | `service` | 1 when that service answers: `model_gateway`, `model_guard`, `voice`, `noticeboard`, `dashboard`, and where they run, `matrix`, `calendar_server`, `calendar_service`, `house_service`, `mail_service`, `claude_advisor`, `homelab_alerts`, `embedder` |
| `logos_agent_sandbox_running` | `agent` | 1 when the agent's sandbox is Ready (OpenShell) |
| `logos_agent_can_answer` | `agent` | 0 when nothing would answer its next message |
| `logos_agent_on_paid_fallback` | `agent` | 1 while a paid model would answer |
| `logos_agent_paid_fallback_seconds` | `agent` | how long its answers have been coming from a paid model |
| `logos_agent_spend_usd` | `agent` | paid spend this month, as the model gateway recorded it |
| `logos_agent_limit_usd` | `agent` | its monthly limit |
| `logos_agent_projected_usd` | `agent` | projected spend at month end |
| `logos_agent_requests_month` | `agent`, `kind` | model calls this month, `local` or `paid` |
| `logos_provider_spend_usd` | `provider` | paid spend this month per provider |

## Suggested alerts

| Alert | Expression | For |
| --- | --- | --- |
| An agent cannot answer | `logos_agent_can_answer{agent!="bench"} == 0` | 10m |
| On the paid fallback for a long time | `min_over_time(logos_agent_on_paid_fallback{agent!="bench"}[6h]) == 1` | 0m |
| Projected to pass its limit | `logos_agent_projected_usd > logos_agent_limit_usd` | 1h |
| Most of the limit is spent | `logos_agent_spend_usd / logos_agent_limit_usd > 0.8` | 0m |
| A Logos service is down | `logos_service_up == 0` | 5m |
| An agent's sandbox is not running | `logos_agent_sandbox_running == 0` | 5m |
| No data from Logos | `absent(logos_service_up{service="dashboard"})` | 10m |

`logos_model_server_up == 0` is normal whenever the model server's machine is used for
something else, so it is better as a panel than as an alert.

## The week on the Models page (9 Dec 2026)

What the Models page's **Overview** shows (13 Dec: charts in `gateway/ui/models-dash.js`, fed by
`GET /api/v2/models/series?range=1h|24h|7d|30d`, `gateway/model_series.py`; the seven blocks below were its first form, from
`GET /api/v2/models/stats`, `gateway/model_stats.py`, and only Fixed prompt size and Largest tool descriptions are still drawn from it, as panels on Manage). A rate or
amount is 0 for a moment the model was there and idle, and null only while it was off, away for a game or loading; lines of
per-request figures (first word, time in line, write speed, window fill) join across moments with no request but not across
those stretches. They answer what people who run agents at home usually watch
and the page did not show.

| Block | What it says | From |
| --- | --- | --- |
| How replies went | The wait for the first word (the middle one, the slowest 1 in 20, the worst), the same with the wait in line, the whole reply, and what failed and why | the guard's `chat` lines: `first_s`, `waited_s`, `seconds`, `status`, `cut`; `chat_off` |
| Who used the model | Time holding the model, requests and tokens: by agent, and by what asked (people, the speaker, scheduled work, sub-agents) | `agent`, `who` |
| How full each window got | Per agent: its largest prompt against its window, its usual one, the one now, and how many came within 85 % | `prompt_tokens`, and the window the agent runs with |
| When it was busy | Requests by hour of the day (the wait and the longest wait in the tooltip), and each day as a table | `waited_s` |
| Tools | Tool steps per answer; each tool's results and how many reported a failure | `calls`, `tools_back`, `tools_failed` |
| Was the model there | Share of the watched time the model could answer, time lost to games and to being off, and loads | the 15-second looks at the model PC and the guard |
| GPU, last 24 hours | Memory, temperature and power, a small chart each | llama-swap's GPU numbers, as five-minute averages |

What the guard adds to a `chat` line for this (names and flags only, never text): `calls` (the reply asked for a
tool), `cut` (it ran out of room: `finish_reason: length`), `tools_back` and `tools_failed` (the tools whose results
the request brought back, and which of them said they failed: a JSON result with `error`, `success: false` or
`ok: false`, or text that starts as an error), `m` (the model). A request refused at once because the model is known
to be off is logged as `chat_off`, a name of its own so nothing that adds up `chat` lines counts it as a reply.
A request refused to be done later (11 Dec: the model held for a model test, or its line too long;
docs/model-downtime.md) is logged as `chat_busy` in the same way, and counted among the week's failures as "the
model was busy or being tested", apart from "the model was off".

Kept in `~/.logos/model-stats.json` (owner-only): a row per request for 31 days (the
tools and prompt-size fields of a row only for the last eight), seconds off and watched per hour, each load, the
model's state as spans (off, game, loading, ready), the GPU as one-minute points for 3 hours, five-minute points for 8
days and hourly ones for 31 days, and llama-server's token counters (read, cached, generated) per five minutes for 8
days and per hour for 31. A file over 4 MB is logged and cut to 15 days of rows. It starts on the day it is deployed: nothing earlier is rebuilt. Anyone signed in
can read the totals; the per-agent parts only name the agents that person may see.

Limits, said plainly: how often an agent *compressed* its conversation is not counted (the guard cannot see it), so
"near the limit" stands in for it. A tool's failure is what its result says; a tool that fails silently is not
counted. Load time is to the nearest look (15 s). Only requests through the guard are seen (the local model).

## Fixed prompt size (11 Dec 2026)

An agent's request opens with a prompt that is the same every time: its rules and personality, its memory notes
(`MEMORY` and `USER PROFILE`), the skills list, and the descriptions of every tool it may call. Only after it does the
conversation start. The Models page panel **Fixed prompt size** on Manage (`gateway/ui/models-week.js`: one stacked bar per agent, the length of its window, cut into tool descriptions, rules, skills, memory and personality, the usual conversation hatched and a dashed mark where summarising starts; **Table** shows the split; **Largest tool descriptions** is its own panel; from
`GET /api/v2/models/stats` › `prompt`) says how big that part is per agent, and so how big a window the household needs.
A personal agent's first request of a day is about 49,000 tokens with no conversation in it at all: the "49k" was
almost all fixed prompt, not chat.

**How it is measured.** The model guard (`gateway/model_guard.py` `prompt_shape`) adds a `shape` to the log line of every
named agent's chat request (not the model test's): the size, in characters, of the personality, rules, memory, skills,
other context files, the tool descriptions and the conversation; the number of messages, pictures and tools; the tool
descriptions' size per tool server; and the eight largest tools by name. Sizes and tool names only, never a word of the
prompt. The server's own `prompt_tokens` is then shared out by those sizes (`model_stats.apportion`), so the parts are
approximate and their total is exact. Per agent and kind of request the newest sample is kept, and the newest one that
carried at most 4,096 tokens of conversation (or was the first message of its conversation) is the fixed part measured.
A week's rows keep `fx` (fixed) and `tk` (carried conversation), which give the usual conversation and the range of the
fixed part. The house speaker's short prompt is shown as its own figure and does not count towards the window; nor do
sub-agents'. An agent that has not answered yet is estimated from its files (`model_stats.estimate`: the size of its
instructions, the memory limits, and the tool figures other agents measured) and marked "estimated from its files".

**The rule** (`gateway/model_fit.py` `window_need`, pure and stdlib-only):

- hermes summarises a conversation when a request passes its trigger: `max(compression.threshold x context, 64,000)`,
  and when the 64,000 floor is what sets it, no more than 85 % of the context (agent image 0.23.1,
  `agent/context_compressor.py` `_compute_threshold_tokens`). hermes also refuses a context under 64,000 tokens.
- Logos writes **`compression: threshold: 0.8`** into every agent's hermes config (`agent_runtime.COMPRESS_AT`, repeated in
  `model_fit.COMPRESS_AT` and kept equal by a test). At hermes's default of 0.5 a personal agent with a ~50k fixed prompt
  had 10-15k of conversation before every chat was summarised. (hermes already raises a threshold under 75 % to 75% for a
  context under 512k; 0.8 is above that.)
- Room: 8,192 tokens for one turn (the least), 16,384 for several turns with tool results (comfortable), 16,384 more
  for the reply when one slot runs (`local_models.REPLY_RESERVE`; with several slots the window's share,
  `AUTO_SHARE`, 0.75).
- `context_min` is the smallest context whose trigger leaves the turn room above the fixed prompt (never under 64,512);
  `context_comfortable` the same with the conversation room. `window_*` adds the reply room.

| Fixed prompt | context min | context comfortable | window min | window comfortable | Room before summarising at today's context of 118,784 |
|---|---|---|---|---|---|
| 49,000 | 67,584 | 81,920 | 83,968 | 98,304 | 46,027 |
| 54,000 | 73,728 | 88,064 | 90,112 | 104,448 | 41,027 |
| 25,000 (the household's full prompt) | 64,512 | 64,512 | 80,896 | 80,896 | 70,027 |

A 32,768-token window is **too small** for these agents; so are the shelf's 65,536 entries. The minimum comes out as
84,000 to 90,000 tokens and the comfortable one as 98,000 to 105,000, for fixed prompts of 49,000 to 54,000.
If the owner raises or lowers `COMPRESS_AT`, the figures follow (both constants, one test).

**Where it shows.** The block (tiles for the least and comfortable window, per-agent rows with the parts, the usual
conversation, the room before summarising, the largest tool descriptions, a table); Settings › Model › Context window
(the fixed prompt, and a line under each size that is too small or summarises early; picking a size under the minimum
has to be agreed to); the agent's Activity "This agent" figures; and the model PC (`docs/model-pc.md`, "The window these
agents need").
