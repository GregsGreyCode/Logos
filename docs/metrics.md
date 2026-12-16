# Prometheus metrics, and what "Agents today" counts (F42, 23 Nov 2026)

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

## What it exposes

| Metric | Meaning |
|---|---|
| `logos_info{version}` | which Logos this is (the commit) |
| `logos_agent_up{agent}` | 1 when the agent's sandbox is running |
| `logos_agent_messages_today{agent}` | messages the agent sent today |
| `logos_agent_messages_total{agent}` | the same, ever (a counter; survives restarts) |
| `logos_agent_last_message_timestamp_seconds{agent}` | when it last sent one (0: never) |
| `logos_vault_files{agent}` | photos and documents kept in the agent's vault (F47) |
| `logos_vault_bytes{agent}` | disk the vault uses |
| `logos_vault_files_by_state{agent,state}` | files by what has been done: `new` (waiting for a note), `retry`, `done`, `failed` |
| `logos_vault_oldest_file_timestamp_seconds{agent}`, `..._newest_...` | when the oldest and newest file was kept (0: none) |
| `logos_model_server_off`, `logos_model_server_off_since_timestamp_seconds` | the model guard's own view: 1 while the GPU computer does not answer, and since when |
| `logos_model_requests_running`, `..._waiting`, `logos_model_slots` | the guard's queue: in progress, waiting their turn, and how many may run at once |
| `logos_model_context_tokens_running`, `logos_model_context_window_tokens` | context in use now, and the loaded window |
| `logos_model_requests_served_total`, `..._queued_total` | requests served since the guard started, and how many had to wait (counters) |
| `logos_model_wait_seconds_avg`, `..._max` | how long requests waited in the queue since the guard started |
| `logos_agent_home_bytes{agent}` | disk the agent's home volume uses |
| `logos_job_last_run_timestamp_seconds{agent,job}`, `..._last_success_...` | when each scheduled job last ran, and last finished without error. `job` is the name of a job Logos installs (`morning-briefing`, `brain-commit` …); a routine someone asked for is `routine-` and 8 hex digits, the same every time but not its name (as on the Activity timeline) |
| `logos_job_last_run_failed{agent,job}` | 1 when the latest run failed or was missed |
| `logos_job_runs_24h{agent,job}`, `logos_job_failures_24h{agent,job}` | runs in the last day, and those that failed (a script job exits cleanly when the model is off, so those show as successful) |
| `logos_brain_pages{agent}`, `logos_brain_bytes{agent}` | pages in the brain and the disk it uses (with history) |
| `logos_routines{agent,kind,state}` | the agent's routines, counted: `kind` built_in (briefing, digest, what changed), timed (asked for, at a time) or spoken (when you say); `state` on or off. Never a name (7 Dec) |
| `logos_brain_last_commit_timestamp_seconds{agent}` | when the brain was last saved to its history |
| `logos_brain_sync_conflicts{agent}` | conflict copies waiting to be sorted out, left from when brains were synced to phones |
| `logos_noticeboard_open_requests{agent}` | requests waiting on the agent's person |
| `logos_model_up` | 1 when the AI computer answers (absent with no local model) |
| `logos_model_server_up{server}`, `logos_model_gpu_*`, `logos_model_*_tokens_*`, `logos_model_request_seconds{who}` … | the model PC's own numbers (llama-swap, llama-server) and the guard's per-request times: see docs/llama-swap.md, "Numbers for Prometheus and Grafana", and the Grafana dashboard docs/grafana/logos-model.json |
| `logos_local_energy_kwh_total{phase}`, `logos_local_cost_total{currency}`, `logos_cloud_equivalent_cost_usd_total{model}`, `logos_tokens_total{kind}` | local vs cloud since tracking began: the GPU's energy (answering, kept loaded), its electricity cost, what Claude would have charged, and tokens (prompt, cached, completion). See docs/llama-swap.md, "Local vs cloud" |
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
any group you are in), so a shared agent's count is yours, not the whole household's (5 Dec 2026). Messages
sent today and when the last went, "Quiet today",
or "Not running", and whether the AI computer is on. It needs no setup, and answers from Logos itself
(never cached: it is only counters).

Not counted yet: scheduled jobs that run without sending a message (the briefing counts, since it sends
one), and messages from people. Both could be added to the counter later.

## Pushing status to an OpenTelemetry collector

A second, older way out, for a house that collects with OpenTelemetry: once a minute Logos pushes whether the model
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
