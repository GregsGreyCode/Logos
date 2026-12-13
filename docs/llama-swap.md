# llama-swap: the local model without LM Studio

The agents' model can run on llama.cpp's `llama-server` behind
[llama-swap](https://github.com/mostlygeek/llama-swap) instead of LM Studio (since 28 Nov).
Every setting (window, slots, GPU layers, experts on the CPU, KV-cache type) is in one
`config.yaml` on the model PC, so a model is only ever loaded with those settings: there is
no "just in time" load at someone else's defaults, which the model guard had to undo for
LM Studio.

Measured on the same PC (RTX 4080 Super 16 GB, qwen3.6-35b-a3b Q4_K_M), 28 Nov:

| | LM Studio | llama-swap |
| --- | --- | --- |
| Reading a 6,830-token prompt | ~735 tokens/s | ~2,450 tokens/s |
| Writing | ~40 tokens/s | ~64 tokens/s |

Most of the gain is `--n-cpu-moe`: some layers' experts on the GPU instead of all on the CPU,
which LM Studio's API cannot set.

## On the model PC (Windows)

Once the PC is linked to Logos, its `config.yaml` is written from Logos and nobody edits it by hand:
[model-pc.md](model-pc.md). The steps below are the first install, and what the file means.

1. From <https://github.com/ggml-org/llama.cpp/releases>: `llama-…-bin-win-cuda-<ver>-x64.zip`
   and the matching `cudart-llama-bin-win-cuda-<ver>-x64.zip` (CUDA 13 needs driver 580 or
   newer; otherwise 12.4). From <https://github.com/mostlygeek/llama-swap/releases>:
   `llama-swap_…_windows_amd64.zip`. Unzip the files of all three into one folder, `C:\llama`.
2. `C:\llama\config.yaml`; the model id must be the one in the agents' `model.default`:

   ```yaml
   models:
     "qwen/qwen3.6-35b-a3b":
       cmd: >
         C:\llama\llama-server.exe --port ${PORT}
         -m "C:\Users\<you>\.lmstudio\models\...\Qwen3.6-35B-A3B-Q4_K_M.gguf"
         --mmproj "C:\Users\<you>\.lmstudio\models\...\mmproj-Qwen3.6-35B-A3B-BF16.gguf"
         -c 135168 --parallel 1
         -ngl 99 --n-cpu-moe 25 -b 2048 -ub 2048 --load-mode none
         -fa on -ctk q8_0 -ctv q8_0
         --jinja
       ttl: 0
   ```

   - `--mmproj` lets the agents see photos; without it a photo fails.
   - `--parallel 1` (since 4 Dec): one reply at a time, with the whole window. The model guard
     queues the rest: a question at the house speaker first, then messages in the order they came,
     scheduled jobs last. The trade-off: a second message waits for the reply before it (at about
     13 tokens a second a long reply can take minutes), but nothing is split, so each agent keeps
     nearly the whole window as memory (118,784 of 135,168) instead of 3/4 of it, and a reply on its
     own is not slowed by another on the same GPU. Write `--parallel 1` out: without it llama-server
     picks several slots itself. `--kv-unified` (one window shared by the slots) means nothing with
     one slot and can go. After changing it, press "Restart the model" on the Models page, then
     restart the agents so they take the bigger context (In Logos, below).
   - `--n-cpu-moe N`: the experts of N layers stay on the CPU, the rest go to the GPU. Lower
     is faster until the GPU is full: keep Task Manager's "Shared GPU memory" near 0 (it was
     14.8 of 16 GB dedicated at 25, with the image part).
   - Keep every line of the `>` block at the same indent.
3. `infra/gpu-pc/logos-gpu-watch.ps1` starts llama-swap at logon and stops it while a game
   runs (install steps at its top). By hand: `llama-swap.exe --config config.yaml --listen 0.0.0.0:8080 -watch-config`.
   - `-watch-config` (4 Dec): llama-swap checks config.yaml every few seconds and reads it again when
     it is saved, so a changed setting takes effect without restarting llama-swap. Without it,
     llama-swap reads config.yaml only when it starts: "Restart the model" on the Models page unloads
     the model and llama-swap loads it again with the settings it already had. A running llama-swap
     started without the flag keeps running without it until it is stopped (the watcher then starts
     it with the flag; see the steps at the top of the script).

## In Logos

### What to put in each agent's `.local.yaml`

The agent definitions are written for the reference set-up. On a new install, give each agent the
address of your model server and the id it serves, in the untracked `agents/<name>.local.yaml`
(one for each agent you start, for example `household`):

```yaml
model:
  provider: lmstudio                    # keep this: it is Logos's name for any local model server
  base_url: http://192.0.2.10:8080/v1   # llama-swap's address, with /v1
  default: qwen/qwen3.6-35b-a3b         # exactly an id the server lists at GET /v1/models
  # context_length: 65536               # plain llama.cpp only (below)
```

- `provider` stays `lmstudio` whatever the server is: LM Studio, llama-swap or plain llama.cpp. It
  means "the local model server" (the brain stays local); there is no other value for it.
- `default` must be exactly the id the server lists at `http://<server>/v1/models`. On llama-swap
  that is the key under `models:` in its `config.yaml`. If they differ, `up` warns "llama-swap
  serves no model called ..." and every reply fails.
- **Plain llama.cpp** (`llama-server` on its own, without llama-swap) works too: `base_url` is
  `http://<host>:<its --port>/v1`, and `default` is the id it lists (start it with `--alias` to choose
  one, for example `--alias local-model`). Logos cannot load or swap anything there, so `up` prints a
  one-line note and goes on. It cannot read the window either, so set `context_length` yourself: the
  `-c` it was started with less about 16,384 tokens for the reply, and **never under 64,000** (hermes
  refuses a smaller one, and every message then fails). So start it with `-c 81920` or more: 81,920 less
  16,384 is 65,536. The model must have been trained for that length: llama.cpp caps `-c` at it without
  an error, so check `n_ctx` at `/v1/models`.
- The agents need a context of at least 64,000 tokens, so a window of at least 80k (81,920) once the reply's
  room is kept beside it: an agent's first turn is about 35,000 tokens before anyone has said anything. `up`
  stops with "its context is … under the 64,000 hermes needs" when it would be smaller. See "What you need"
  in the README.
- A chat reply that fails says why in the agent's own log: `scripts/logos-agent logs <name>` (its last
  100 lines; `--errors` for the errors only).

### How Logos uses it

- Each agent's `model.base_url` (in `agents/<name>.local.yaml`) is `http://<model PC>:8080/v1`.
- `gateway/local_models.py` tells the two servers apart (llama-swap answers `/running`) and
  gives llama-swap's list in LM Studio's shapes, so the Models page, the model picker and the
  chat's "Loading the model" work as before. Waking the model asks `/upstream/<model>/health`.
- The model guard (`gateway/model_guard.py`) loads nothing on llama-swap, and reads the
  window from its list and the slots from llama-server itself (`/upstream/<model>/props`,
  `total_slots`; the `--parallel` in `/running`'s command line only when that does not answer, as it
  is the config llama-swap started with and may be stale). The Models page and the agents' context
  use the same number.
- The Models page shows what is running (window, slots, KV cache, experts on the CPU), the context
  each agent gets, the guard's queue (who is in line, and for how long), and "Restart the model"
  (with the config's settings) instead of LM Studio's app-only advice. While the PC still runs more
  than one slot it warns: "The model PC still runs 3 slots: set --parallel 1 in config.yaml and
  Restart the model".
- Each agent's context length (what hermes compresses against) follows the window and slots the server
  runs the model with (`local_models.auto_context`), set whenever the agent is started (a deploy, or
  `scripts/logos-agent up <name>`):
  - **one slot** (`--parallel 1`): the window less 16,384 tokens kept for the reply and its thinking
    (`REPLY_RESERVE`): 118,784 of 135,168. hermes sends no `max_tokens` to the local model, so
    llama-server writes until the window is full; compression keeps the conversation under the
    agent's context, which leaves that room for the answer.
  - **several slots**: 3/4 of the window (101,376 of 135,168), the rest for a reply beside it.
  The last window and slots seen are kept in `~/.logos/model-windows.json` for a deploy while the PC is
  off (with the context each agent was last started with, for the Models page); before any, the
  definition's `context_length` is used. A size picked in Agents › Settings, or
  `model.context_auto: false` in the definition, keeps that number instead.
- After changing the slots in config.yaml: "Restart the model", then, with the agents idle, start each
  agent again so it takes the new context: `scripts/logos-agent up <name>` for each agent
  (or the next deploy that recreates them). The Models page shows each agent's context, and "runs
  with … until restarted" while one still has the old number.
- Back to LM Studio: put port 1234 back in the agents' `base_url` and run `scripts/logos-deploy`.

## Numbers for Prometheus and Grafana (28 Nov)

With Settings › Metrics on (docs/metrics.md), Logos's `/metrics` also carries the model PC's own
numbers, and the Models page shows the live ones in the model's card (GPU memory and temperature,
reading and writing speed, prompt cache, what the PC is working on). Logos asks the PC at most every
15 s, with 2.5 s timeouts, and never waits more than 4 s in a scrape; when the PC is off only
`logos_model_server_up{server} 0` is exported (never an old number).

### What llama-swap and llama-server offer

- **llama-server `/metrics`** (only with `--metrics`), reached through llama-swap at
  `/upstream/<model>/metrics`. Counters: `llamacpp:prompt_tokens_total` (read, *excluding* cached),
  `prompt_tokens_cached_total`, `prompt_seconds_total`, `tokens_predicted_total`,
  `tokens_predicted_seconds_total`, `n_decode_total`, `n_tokens_max`, `spec_decode_*`. Gauges:
  `prompt_tokens_seconds`, `predicted_tokens_seconds` (both *since the previous scrape*: llama-server
  resets them each time, so they are 0 when idle), `requests_processing`, `requests_deferred`,
  `n_busy_slots_per_decode`. Current builds have no `kv_cache_usage_ratio` / `kv_cache_tokens`;
  Logos passes them on when an older build sends them. Source: llama.cpp `tools/server/README.md`
  and `server-task.cpp` (`to_metrics`). Logos only asks `/upstream/<model>/…` for a model that
  `/running` says is `ready`: asking it for another would load that model.
- **llama-swap `/running`**: each model's `state` and `cmd` (window `-c`, `--parallel`,
  `--n-cpu-moe`, `-ctk`, `-fa` are read from the command line).
- **llama-swap `/metrics`** (its own, v212+; nvidia-smi on Windows since v217, the "using
  nvidia-smi for GPU monitoring" line): `llamaswap_gpu_memory_used_bytes`, `_memory_total_bytes`,
  `_util_percent`, `_memory_util_percent`, `_temperature_celsius`, `_power_draw_watts`,
  `_fan_speed_percent` (labels `id`, `name`), plus CPU, RAM and network. Source:
  `internal/perf/prometheus.go`, route `GET /metrics` in `internal/server/server.go`. The same data as
  JSON at `/api/performance`.
- **Not used**: `/api/metrics/activity` and `/api/metrics/stats` (per-request history of llama-swap's
  Activity page), `/api/events` (a server-sent event stream with model state changes, which would
  give load and swap timings but needs a connection kept open), `/api/hardware`. Load timings are not
  exported for now; the guard's log already shows a request that waited for a load.

### Turning on llama-server's numbers

In `C:\llama\config.yaml`, add `--metrics` to the model's `cmd` (any line of the `>` block, same
indent), for example after `--jinja`:

```yaml
         -fa on -ctk q8_0 -ctv q8_0
         --jinja --metrics
```

llama-swap reloads the config by itself only when started with `-watch-config`; otherwise restart it
(or run `infra/gpu-pc/logos-gpu-watch.ps1` again). The model restarts with it. Nothing changes in
Logos: the Models card shows "Speed: Not reported · add --metrics" until it is there. The GPU numbers
need nothing (llama-swap's own monitor).

### What Logos exports (`logos_model_…`)

Labels `server` (host:port of the model PC) and `model`:

| Metric | Meaning |
|---|---|
| `logos_model_server_up{server}` | 1 when the model server answered Logos's last look |
| `logos_model_loaded`, `logos_model_info{…,state,kv_cache_type,n_cpu_moe,flash_attention}` | ready (1) or starting; the settings as labels |
| `logos_model_load_window_tokens`, `logos_model_parallel_slots`, `logos_model_n_cpu_moe_layers` | window, slots, experts on the CPU (-1: all) |
| `logos_model_metrics_up` | 1 when llama-server answers `/metrics` (needs `--metrics`) |
| `logos_model_prompt_tokens_per_second`, `logos_model_generation_tokens_per_second` | llama-server's speed gauges (since its previous scrape) |
| `logos_model_server_requests_processing`, `..._deferred` | requests on the PC now, and waiting for a slot |
| `logos_model_prompt_tokens_processed_total`, `..._cached_total`, `logos_model_prompt_seconds_total` | prompt tokens read, reused from cache, and seconds reading |
| `logos_model_generated_tokens_total`, `logos_model_generation_seconds_total` | tokens written and seconds writing |
| `logos_model_decode_calls_total`, `logos_model_busy_slots_per_decode`, `logos_model_context_high_watermark_tokens` | decode calls, slots per call, largest request seen |
| `logos_model_spec_draft_tokens_total`, `..._accepted_tokens_total` | speculative decoding (0 when off) |
| `logos_model_kv_cache_usage_ratio`, `logos_model_kv_cache_tokens` | only from older llama.cpp builds |
| `logos_model_gpu_memory_used_bytes`, `..._total_bytes`, `logos_model_gpu_utilization_percent`, `logos_model_gpu_memory_utilization_percent`, `logos_model_gpu_temperature_celsius`, `logos_model_gpu_power_watts` `{server,gpu,name}` | from llama-swap |

From the model guard's log (`{"event": "chat"}` lines, counted since the dashboard started), label `who`
(`person`, `speaker`, `scheduled`):

| Metric | Meaning |
|---|---|
| `logos_model_request_seconds` (histogram) | a request's time from its turn to its last token |
| `logos_model_request_wait_seconds` (histogram) | its wait in the guard's queue |
| `logos_model_requests_total{who,outcome}` | `ok`, `loop_cut`, `model_off`, `dropped`, `error` |
| `logos_model_loop_cuts_total`, `logos_model_prompt_tokens_total`, `logos_model_completion_tokens_total` | loop cuts and tokens reported |
| `logos_model_guard_log_up` | 1 when Logos could read the guard's log |

Speed while working, without the idle time: `rate(logos_model_generated_tokens_total[5m]) /
rate(logos_model_generation_seconds_total[5m])`. Prompt cache hit rate (the speaker's warm-ups at work):
`rate(…_prompt_tokens_cached_total) / (rate(…_cached_total) + rate(…_processed_total))`.

### Grafana

Import `docs/grafana/logos-model.json` (Dashboards › New › Import) and pick the Prometheus that scrapes
Logos. Panels: model server on/loaded and its settings, GPU memory, temperature and use, tokens per
second (reading and writing), prompt cache hit rate, context and KV cache in use, the queue (on the PC
and in the guard), request seconds p50/p95 by who, the guard's wait p95, the house speaker's seconds
per question (`logos_voice_turn_seconds`, and the nightly check), tokens and loop cuts per hour.
Below them, *Local vs cloud*: cost per day (electricity, and each Claude model in dollars), GPU
energy per hour (answering, kept loaded) and tokens per hour (prompt, cached, written).

## Local vs cloud (28 Nov)

Models › *Local vs cloud* (for whoever manages Logos) shows what the agents' model costs to run at
home against what the same work would cost on Claude: today, this month (with a projected month, from
the last 7 days' rate) and since tracking began. Code: `gateway/local_cost.py`, prices in
`gateway/cloud_prices.py`.

**The ledger.** `~/.logos/local-usage.json` (owner-only), one entry per day (Europe/London). The
dashboard adds to it every 15 s, whether or not anyone has the page open or Prometheus is on. It is
written at most once a minute and when the dashboard stops; deleting it starts the count again.

- **Tokens and requests** come from the model guard's log: each `{"event": "chat"}` line's
  `prompt_tokens`, `completion_tokens` and `seconds`, by `who` (person, speaker, scheduled). The file
  keeps the timestamp of the last line it counted, together with the totals, so each line is counted
  once even when the dashboard restarts (lines the guard wrote while the dashboard was down are read
  on its return, as long as the guard container was not re-created meanwhile). Tracking starts when
  the ledger is first made: older log lines are not counted. The guard's warm-ups for the speaker are
  not counted as tokens (only their electricity is).
- **By agent**: the guard cannot tell agents apart (the model gateway calls it with one shared key),
  so the card's "By agent this month" comes from the model gateway's own records (Bifrost's
  `logs.db`, the same figures as the rest of the Models page).
- **Cached tokens**: llama-server counts the prompt tokens it read and those it reused from its cache
  (`prompt_tokens_total` and `prompt_tokens_cached_total`, needs `--metrics`). Their increase over the
  day gives the day's cached share, which is applied to the day's prompt tokens. Without those
  numbers nothing is counted as cached and the card says so (so the cloud price is, if anything,
  too high).
- **Energy**: the GPU's power draw from llama-swap's `/metrics` (nvidia-smi), averaged between two
  looks at most 90 s apart. *Answering*: a request was running at either look (llama-server's
  `requests_processing`, or the guard's queue) or llama-server's token counters moved in between (so a
  short request between two looks still counts). *Kept loaded*: a model was ready, nothing running.
  No model loaded, the PC off, or a longer gap (the dashboard was down): nothing is counted or
  guessed. Only the GPU is measured: not the CPU, the rest of the PC or the screen.
- **Idle baseline**: the GPU draws some power just being on. Logos keeps the median of what it draws
  with no model loaded and subtracts it (per second) from both phases, so the figure is what the
  model adds. Set your own in the card (0 counts every watt).

**The comparison.** Anthropic's list prices (US dollars per million tokens, dated 2026-11, in
`gateway/cloud_prices.py`): Claude Haiku 5.5 $0.10 in / $0.50 out ($0.50 / $2.50 for a request whose
prompt is over 100K tokens, decided per request from the guard's log), Sonnet 5.5 $2 / $10, Opus 5.5
$4 / $20. Cached prompt tokens are priced at the cache-read rate (Sonnet $0.10, Opus $0.20; Haiku's is
not published and is **assumed** to be 10 % of its input price). The cache-write premium is left out.
Dollars are turned into your currency at the rate set in the card (default 0.79 GBP per USD), and the
electricity at your price per kWh (default £0.25). "Saves" is the cloud price less the electricity;
when the cloud would have cost less (a quiet day with the model kept loaded, against Haiku) the card
says "cheaper on …" instead. Only electricity is counted: not the PC, the GPU or their wear.

**Prometheus** (with Settings › Metrics on), totals since tracking began, recomputed at the current
settings (changing the price or baseline moves them):

| Metric | Meaning |
|---|---|
| `logos_local_energy_kwh_total{phase="answering"\|"loaded"}` | GPU energy less the idle baseline |
| `logos_local_cost_total{currency}` | that energy at the price per kWh |
| `logos_cloud_equivalent_cost_usd_total{model}` | the same tokens on `haiku-5.5`, `sonnet-5.5`, `opus-5.5` |
| `logos_tokens_total{kind="prompt"\|"cached"\|"completion"}` | tokens from the guard's log (cached is part of prompt) |

