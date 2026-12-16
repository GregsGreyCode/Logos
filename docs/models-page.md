# The Models page: where its figures come from

For contributors, and for whoever wants to know what a figure on the Models page means. Linking the model PC and
choosing models: [model-pc.md](model-pc.md). The same numbers for Prometheus: [metrics.md](metrics.md).

## Overview

The charts on **Overview** (`gateway/ui/models-dash.js`) are fed by `GET /api/v2/models/series?range=1h|24h|7d|30d`
(`gateway/model_series.py`). **Fixed prompt size** and **Largest tool descriptions**, panels on Manage, come from
`GET /api/v2/models/stats` (`gateway/model_stats.py`). A rate or
amount is 0 for a moment the model was there and idle, and null only while it was off, away for a game or loading; lines of
per-request figures (first word, time in line, write speed, window fill) join across moments with no request but not across
those stretches.

What is measured, and from what:

| Figure | What it says | From |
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
A request refused to be done later (the model held for a model test, or its line too long;
docs/model-downtime.md) is logged as `chat_busy` in the same way, and counted among the week's failures as "the
model was busy or being tested", apart from "the model was off".

Kept in `~/.logos/model-stats.json` (owner-only): a row per request for 31 days (the
tools and prompt-size fields of a row only for the last eight), seconds off and watched per hour, each load, the
model's state as spans (off, game, loading, ready), the GPU as one-minute points for 3 hours, five-minute points for 8
days and hourly ones for 31 days, and llama-server's token counters (read, cached, generated) per five minutes for 8
days and per hour for 31. A file over 4 MB is logged and cut to 15 days of rows. Nothing from before it was installed is rebuilt. Anyone signed in
can read the totals; the per-agent parts only name the agents that person may see.

Limits, said plainly: how often an agent *compressed* its conversation is not counted (the guard cannot see it), so
"near the limit" stands in for it. A tool's failure is what its result says; a tool that fails silently is not
counted. Load time is to the nearest look (15 s). Only requests through the guard are seen (the local model).

## Fixed prompt size

An agent's request opens with a prompt that is the same every time: its rules and personality, its memory notes
(`MEMORY` and `USER PROFILE`), the skills list, and the descriptions of every tool it may call. Only after it does the
conversation start. The Models page panel **Fixed prompt size** on Manage (`gateway/ui/models-week.js`: one stacked bar per agent, the length of its window, cut into tool descriptions, rules, skills, memory and personality, the usual conversation hatched and a dashed mark where summarising starts; **Table** shows the split; **Largest tool descriptions** is its own panel; from
`GET /api/v2/models/stats` › `prompt`) says how big that part is per agent, and so how big a window the household needs.
A personal agent's first request of a day can be about 49,000 tokens with no conversation in it at all: almost all
of it is fixed prompt, not chat.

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

| Fixed prompt | context min | context comfortable | window min | window comfortable | Room before summarising at a context of 118,784 |
|---|---|---|---|---|---|
| 49,000 | 67,584 | 81,920 | 83,968 | 98,304 | 46,027 |
| 54,000 | 73,728 | 88,064 | 90,112 | 104,448 | 41,027 |
| 25,000 | 64,512 | 64,512 | 80,896 | 80,896 | 70,027 |

A 32,768-token window is **too small** for these agents; so are the shelf's 65,536 entries. The minimum comes out as
84,000 to 90,000 tokens and the comfortable one as 98,000 to 105,000, for fixed prompts of 49,000 to 54,000.
If `COMPRESS_AT` is raised or lowered, the figures follow (both constants, one test).

**Where it shows.** The block (tiles for the least and comfortable window, per-agent rows with the parts, the usual
conversation, the room before summarising, the largest tool descriptions, a table); Settings › Model › Context window
(the fixed prompt, and a line under each size that is too small or summarises early; picking a size under the minimum
has to be agreed to); the agent's Activity "This agent" figures; and the model PC (`docs/model-pc.md`, "The window these
agents need").
