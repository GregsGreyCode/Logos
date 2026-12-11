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

Seven blocks a person can add to the Models page (Edit › Add): `gateway/ui/models-week.js`, fed by
`GET /api/v2/models/stats` (`gateway/model_stats.py`). They answer what people who run agents at home usually watch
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

Kept in `~/.logos/model-stats.json` (owner-only): a row per request for eight days, seconds off per hour and why, each
load, and 48 hours of GPU points. It starts on the day it is deployed: nothing earlier is rebuilt. Anyone signed in
can read the totals; the per-agent parts only name the agents that person may see.

Limits, said plainly: how often an agent *compressed* its conversation is not counted (the guard cannot see it), so
"near the limit" stands in for it. A tool's failure is what its result says; a tool that fails silently is not
counted. Load time is to the nearest look (15 s). Only requests through the guard are seen (the local model).
