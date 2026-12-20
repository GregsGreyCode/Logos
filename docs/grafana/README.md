# Grafana dashboards

Free to use and change. In Grafana: Dashboards › New › Import, choose a file, then pick your Prometheus at the top of
the dashboard.

| File | Shows | Needs |
|---|---|---|
| [logos-agents.json](logos-agents.json) | each agent: up, messages, memory and processor, crashes, scheduled jobs, brain and vault, and the model's queue | [Metrics switched on](../metrics.md#turning-it-on) and Prometheus reading `/metrics`. The computer's own memory (three panels) also needs [node_exporter](https://github.com/prometheus/node_exporter) on it |
| [logos-model.json](logos-model.json) | the local model: GPU, speed, prompt cache, queue and waits, the house speaker's answer times, and local against cloud cost | the same, without node_exporter |
| [logos-status.json](logos-status.json) | can each agent answer, and is every Logos service up | [an OpenTelemetry collector](../metrics.md#pushing-status-to-an-opentelemetry-collector) that Logos pushes to; these numbers are not in `/metrics` |

![The agents dashboard, with a made-up household](../images/grafana-agents.png)

**A scheduled job's name is in `exported_job`.** Logos calls the label `job`, which Prometheus uses for itself, so it
keeps the one from Logos under that name. With `honor_labels: true` in your scrape settings it stays `job`: change it in
the "Scheduled jobs" panel.

Numbers and agents' names only: what is never in them is in [metrics.md](../metrics.md#what-it-exposes).
