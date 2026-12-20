# Prometheus metrics, and what "Agents today" counts

For people who run Prometheus or Grafana at home. Off by default. Numbers only.

## Turning it on

Settings › Logos › **Metrics**: its switch (whoever manages Logos; on, the row says the address the numbers are read
at). It shows a token **once**, and a
`prometheus.yml` section with it filled in. Logos keeps only the token's hash
(`~/.config/logos/metrics.json`, owner-only). **New token** replaces it (the old one stops working);
switching it off asks first, forgets the token, and `/metrics` stops answering. The token is the password
Prometheus sends to read the numbers; the Token row says so.

Prometheus sends the token as `Authorization: Bearer …`:

```yaml
scrape_configs:
  - job_name: logos
    metrics_path: /metrics
    scheme: http
    authorization:
      credentials: <the token>
    static_configs:
      - targets: ['<logos address>:8091']
```

Off, or without the right token, `/metrics` answers 404 as if it were not there.

Ready-made Grafana dashboards: [docs/grafana](grafana/README.md).

## What it exposes

| Metric | Meaning |
|---|---|
| `logos_info{version}` | which Logos this is (the commit) |
| `logos_agent_up{agent}` | 1 when the agent's sandbox is running |
| `logos_agent_messages_today{agent}` | messages the agent sent today |
| `logos_agent_messages_total{agent}` | the same, ever (a counter; survives restarts) |
| `logos_agent_last_message_timestamp_seconds{agent}` | when it last sent one (0: never) |
| `logos_vault_files{agent}` | photos and documents kept in the agent's vault |
| `logos_vault_bytes{agent}` | disk the vault uses |
| `logos_vault_files_by_state{agent,state}` | files by what has been done: `new` (waiting for a note), `retry`, `done`, `failed` |
| `logos_vault_oldest_file_timestamp_seconds{agent}`, `..._newest_...` | when the oldest and newest file was kept (0: none) |
| `logos_model_server_off`, `logos_model_server_off_since_timestamp_seconds` | the model guard's own view: 1 while the GPU computer does not answer, and since when |
| `logos_model_requests_running`, `..._waiting`, `logos_model_slots` | the guard's queue: in progress, waiting their turn, and how many may run at once |
| `logos_model_context_tokens_running`, `logos_model_context_window_tokens` | context in use now, and the loaded window |
| `logos_model_requests_served_total`, `..._queued_total` | requests served since the guard started, and how many had to wait (counters) |
| `logos_model_wait_seconds_avg`, `..._max` | how long requests waited in the queue since the guard started |
| `logos_agent_memory_bytes{agent}`, `logos_agent_memory_limit_bytes{agent}`, `logos_agent_cpu_seconds_total{agent}` | what the agent's sandbox uses of this machine: memory (without files kept only as a cache), the most it may use, and processor time (a counter: `rate(...[5m])` is cores in use) |
| `logos_service_memory_bytes{component}`, `logos_service_memory_limit_bytes{component}`, `logos_service_cpu_seconds_total{component}` | the same for each Logos service (`stt`, `wake`, `matrix` …; `supervisor-<agent>` is OpenShell's part beside a sandbox). No limit line where there is no limit. Read from the kernel's cgroup v2 files (`gateway/container_stats.py`); absent on a machine without them |
| `logos_agent_restarts_30d{agent,why}` | times the agent was down and came back in 30 days: `crash` (nobody planned it) or `planned` (updates, settings, starts); from the outage history, which keeps 100 lines for all agents |
| `logos_agent_home_bytes{agent}` | disk the agent's home volume uses |
| `logos_job_last_run_timestamp_seconds{agent,job}`, `..._last_success_...` | when each scheduled job last ran, and last finished without error. `job` is the name of a job Logos installs (`morning-briefing`, `brain-commit` …); a routine someone asked for is `routine-` and 8 hex digits, the same every time but not its name (as on the Activity timeline) |
| `logos_job_last_run_failed{agent,job}` | 1 when the latest run failed or was missed |
| `logos_job_runs_24h{agent,job}`, `logos_job_failures_24h{agent,job}` | runs in the last day, and those that failed (a script job exits cleanly when the model is off, so those show as successful; a job that asks the model is refused, and is counted in neither) |
| `logos_job_model_off_24h{agent,job}` | runs refused in the last day because the AI computer was off |
| `logos_brain_pages{agent}`, `logos_brain_bytes{agent}` | pages in the brain and the disk it uses (with history) |
| `logos_routines{agent,kind,state}` | the agent's routines, counted: `kind` built_in (briefing, digest, what changed), timed (asked for, at a time) or spoken (when you say); `state` on or off. Never a name |
| `logos_brain_last_commit_timestamp_seconds{agent}` | when the brain was last saved to its history |
| `logos_brain_sync_conflicts{agent}` | conflict copies waiting to be sorted out, left from when brains were synced to phones |
| `logos_noticeboard_open_requests{agent}` | requests waiting on the agent's person |
| `logos_model_up` | 1 when the AI computer answers (absent with no local model) |
| `logos_model_server_up{server}`, `logos_model_gpu_*`, `logos_model_*_tokens_*`, `logos_model_request_seconds{who}` … | the model PC's own numbers (llama-swap, llama-server) and the guard's per-request times: see "The model PC's numbers" below, and the Grafana dashboard docs/grafana/logos-model.json |
| `logos_local_energy_kwh_total{phase}`, `logos_local_cost_total{currency}`, `logos_cloud_equivalent_cost_usd_total{model}`, `logos_tokens_total{kind}` | local vs cloud since tracking began: the GPU's energy (answering, kept loaded), its electricity cost, what Claude would have charged, and tokens (prompt, cached, completion). See [models-page.md](models-page.md#cost-local-vs-cloud) |
| `logos_widget_needs{widget}` | 1 when a Home widget's last check needs someone |
| `logos_voice_turn_seconds{agent,model,turn,outcome}` | histogram: how long a question through the house speaker took. `turn` is `first` (the day's first, which reads the agent's whole instructions) or `followup`; `outcome` is `ok`, `slow` (answer promised in the chat), `failed` or `down`. Since the dashboard last started |
| `logos_voice_e2e_seconds{path,stage,thinking}` | histogram over the last 7 days of house-speaker turns, by stage (wake word to answer) |
| `logos_quick_commands_total`, `logos_voice_quick_missed_total`, `logos_voice_basics_total` | quick commands done at once, ones the speaker missed, and everyday questions Logos answered itself |
| `logos_voice_turns_week`, `logos_voice_misheard_week`, `logos_voice_misheard_ratio`, `logos_voice_clips_kept`, `logos_voice_wake_misses_*` | the speaker's learning numbers (voice_learn): turns and misheard words this week, clips kept, wake words missed |
| `logos_voice_probe_seconds{agent,model,turn,outcome}`, `logos_voice_probe_timestamp_seconds` | the nightly fixed check (04:30, `LOGOS_VOICE_PROBE_AT`, `off` to stop): the same two questions every night, fresh and follow-up, so a faster GPU or model shows as a step in the line |

The jobs and the brain are read the same way (a helper container with no network and the volume mounted read-only: the agent's own Python for the job history, which it opens immutable, and alpine/git for the brain), and kept five minutes. The vault numbers are counted by a short helper container with no network that mounts the agent's volume read-only; the count is kept five minutes (`gateway/vault_stats.py`), so a frequent scrape costs nothing. Only counts and sizes: never a file name or what is in it.

**Never:** a message, a person's name, a room, a key. Agent names only as labels (`alex`, not "Alex's
agent"). The widget numbers come from each widget's last copy: `/metrics` never calls a service itself.

### Watching the speaker get faster (Grafana)

- The nightly check, the cleanest line: `logos_voice_probe_seconds{turn="first"}` and `{turn="followup"}`.
- Real questions, typical time: `histogram_quantile(0.5, sum by (le, turn) (rate(logos_voice_turn_seconds_bucket{outcome="ok"}[1d])))`
  (0.9 for the slow ones).
- Split by `model` to compare models after a swap.

## The model PC's numbers

With Metrics on, `/metrics` also carries the model PC's own numbers, and the Models page shows the live ones
(GPU memory and temperature, reading and writing speed, prompt cache, what the PC is working on).

- Logos asks the PC at most every 15 s, with 2.5 s timeouts, and never waits more than 4 s in a scrape
  (`gateway/model_server_metrics.py`).
- When the PC is off only `logos_model_server_up{server} 0` is exported, never an old number.
- Logos only asks `/upstream/<model>/…` for a model that `/running` says is `ready`: asking for another would
  load that model.

### What llama-swap and llama-server offer

- **llama-server `/metrics`** (only with `--metrics`), reached through llama-swap at
  `/upstream/<model>/metrics`.
  - Counters: `llamacpp:prompt_tokens_total` (read, *excluding* cached), `prompt_tokens_cached_total`,
    `prompt_seconds_total`, `tokens_predicted_total`, `tokens_predicted_seconds_total`, `n_decode_total`,
    `n_tokens_max`, `spec_decode_*`.
  - Gauges: `prompt_tokens_seconds`, `predicted_tokens_seconds` (both *since the previous scrape*: llama-server
    resets them each time, so they are 0 when idle), `requests_processing`, `requests_deferred`,
    `n_busy_slots_per_decode`.
  - Current builds have no `kv_cache_usage_ratio` / `kv_cache_tokens`; Logos passes them on when an older build
    sends them.
  - Source: llama.cpp `tools/server/README.md` and `server-task.cpp` (`to_metrics`).
- **llama-swap `/running`**: each model's `state` and `cmd`. The window (`-c`), `--parallel`, `--n-cpu-moe`,
  `-ctk` and `-fa` are read from the command line.
- **llama-swap `/metrics`** (its own, v212 and later; nvidia-smi on Windows from v217):
  `llamaswap_gpu_memory_used_bytes`, `_memory_total_bytes`, `_util_percent`, `_memory_util_percent`,
  `_temperature_celsius`, `_power_draw_watts`, `_fan_speed_percent` (labels `id`, `name`), plus CPU, RAM and
  network. Source: `internal/perf/prometheus.go`, route `GET /metrics` in `internal/server/server.go`. The same
  data as JSON at `/api/performance`.
- **Not used**: `/api/metrics/activity` and `/api/metrics/stats` (per-request history of llama-swap's Activity
  page), `/api/events` (a server-sent event stream with model state changes, which would give load and swap
  timings but needs a connection kept open), `/api/hardware`. Load timings are not exported; the guard's log
  shows a request that waited for a load.

### Turning on llama-server's numbers

- **A linked model PC** needs nothing: its watcher writes `--metrics` into every model's command
  ([model-pc.md](model-pc.md)).
- **A `config.yaml` written by hand**: add `--metrics` to the model's `cmd`, for example after `--jinja`, then
  restart the model ([llama-swap.md](llama-swap.md#by-hand-without-linking-a-pc)).
- Until it is there, the Models page's speed tile says "no --metrics" and Live lists "No speed figures."
  (`gateway/ui/models-live.js`). The GPU numbers need nothing: they are llama-swap's own.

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

From the model guard's log (`{"event": "chat"}` lines, counted since the dashboard started;
[model-guard.md](model-guard.md#the-log)), label `who` (`person`, `speaker`, `scheduled`):

| Metric | Meaning |
|---|---|
| `logos_model_request_seconds` (histogram) | a request's time from its turn to its last token |
| `logos_model_request_wait_seconds` (histogram) | its wait in the guard's queue |
| `logos_model_requests_total{who,outcome}` | `ok`, `loop_cut`, `model_off`, `dropped`, `error` |
| `logos_model_loop_cuts_total`, `logos_model_prompt_tokens_total`, `logos_model_completion_tokens_total` | loop cuts and tokens reported |
| `logos_model_guard_log_up` | 1 when Logos could read the guard's log |

Two useful expressions:

- Speed while working, without the idle time: `rate(logos_model_generated_tokens_total[5m]) /
  rate(logos_model_generation_seconds_total[5m])`.
- Prompt cache hit rate: `rate(…_prompt_tokens_cached_total) / (rate(…_cached_total) +
  rate(…_processed_total))`.

### The model's Grafana dashboard

Import `docs/grafana/logos-model.json` (Dashboards › New › Import) and pick the Prometheus that scrapes Logos.

- **Panels:** model server on/loaded and its settings, GPU memory, temperature and use, tokens per second
  (reading and writing), prompt cache hit rate, context and KV cache in use, the queue (on the PC and in the
  guard), request seconds p50/p95 by who, the guard's wait p95, the house speaker's seconds per question
  (`logos_voice_turn_seconds`, and the nightly check), tokens and loop cuts per hour.
- **Below them, *Local vs cloud*:** cost per day (electricity, and each Claude model in dollars), GPU energy per
  hour (answering, kept loaded) and tokens per hour (prompt, cached, written). Where those figures come from:
  [models-page.md](models-page.md#cost-local-vs-cloud).

## Where the numbers come from

`gateway/activity.py`: each time an agent sends a text message, its `logos-alert-text` plugin tells Logos
(the same hand-over the phone alerts use), and Logos adds one to that agent's count for the day. Only the
agent's name, the day and the time are kept (`~/.logos/activity.json`, 62 days, so the Activity page can compare 30 days with the 30 before). Not the text.

The plugin also says which room each message went to. Logos asks the chat server (as that agent) who has joined
the room and adds one to each of those people's own count for the agent; it keeps their logins and the numbers,
never the room. An exchange at the house speaker counts only for the person the speaker recognised, and for no
one when it recognised no one. Prometheus and the Activity page keep the household-wide numbers.

## "Agents today" on Home

The numbers for the agents you may use, counting only the chats you are in (your own chat with an agent, and
any group you are in), so a shared agent's count is yours, not the whole household's. Messages
sent today and when the last went, "Quiet today",
or "Not running", and whether the AI computer is on. It needs no setup, and answers from Logos itself
(never cached: it is only counters).

## Pushing status to an OpenTelemetry collector

A second way out, for a house that collects with OpenTelemetry: once a minute Logos pushes whether the model
server, each Logos service and each agent is up (`gateway/model_metrics.py`). Logos pushes; it opens no port for this.

Add the collector's OTLP/HTTP address to the gateway's environment (`~/.logos/.env`) and restart the gateway:

```
LOGOS_OTLP_ENDPOINT=http://<collector>:4318
```

Without that line nothing is sent. If the collector stops accepting data the gateway logs it once and keeps trying
each minute. All are gauges, with `service_name="logos"`:

| Metric | Labels | Meaning |
| --- | --- | --- |
| `logos_model_server_up` | | 1 when the local model server answers |
| `logos_model_server_ready` | | 1 when the agents' model is loaded there |
| `logos_service_up` | `service` | 1 when that service answers: `model_gateway`, `model_guard`, `voice`, `noticeboard`, `dashboard`, and where they run, `matrix`, `calendar_server`, `calendar_service`, `house_service`, `mail_service`, `claude_advisor`, `homelab_alerts`, `embedder` |
| `logos_agent_sandbox_running` | `agent` | 1 when the agent's sandbox is Ready (OpenShell) |
| `logos_agent_can_answer` | `agent` | 0 when nothing would answer its next message |
| `logos_agent_requests_month` | `agent`, `kind` | model calls this month |

Alerts that work well:

| Alert | Expression | For |
| --- | --- | --- |
| An agent cannot answer | `logos_agent_can_answer{agent!="bench"} == 0` | 10m |
| A Logos service is down | `logos_service_up == 0` | 5m |
| An agent's sandbox is not running | `logos_agent_sandbox_running == 0` | 5m |
| No data from Logos | `absent(logos_service_up{service="dashboard"})` | 10m |

`logos_model_server_up == 0` is normal whenever the model server's machine is used for something else, so it is
better as a panel than as an alert. The gauges for paid fallbacks and their spend (`logos_agent_spend_usd` and the
like) are no longer sent: agents answer from the local model only.
