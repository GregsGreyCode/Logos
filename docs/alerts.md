# Homelab alerts: what the household agent knows of the homelab's alerts

A home network's alerts (any Alertmanager webhook) and job notices (a script's `curl`, for example a weekly
patching job) usually go to one person's phone. The household agent can keep a copy, so in the Home chat "is
anything wrong with the homelab?" or "did the patching go through?" gets a real answer. Whatever already
receives the alerts is unchanged: this is a second receiver, not a replacement.

**Which agents.** Only the household agent, with `homelab_alerts: {enabled: true}` in
`agents/household.yaml`. `gateway/alerts_host.py` refuses it to any other agent (a person's own
agent never gets it, whatever its definition says).

## How it fits together

- `gateway/alerts_service.py`, container `logos-alerts`, standard library only, SQLite in the
  `logos-alerts` volume, everything kept 30 days, text cut to 1,000 characters.
- **Ingest, port 8103, on every address of the machine** (not only the LAN; set `LOGOS_ALERTS_INGEST_BIND` in the host
  user's environment to narrow it). Needs the ingest token from
  `~/.config/logos/homelab-alerts-ingest-token` (0600, made on the first `up`). No agent ever has it.
  - `POST /ingest/alertmanager`: an Alertmanager webhook (version 4). Each alert is kept by
    `fingerprint` + `startsAt`; the later "resolved" closes it.
  - `POST /ingest/notice`: `{"source": "patcher", "title": "...", "message": "...", "priority": 0}`
    (priority -2..2, as Pushover's; title or message required).
- **MCP, port 8102, on the Docker bridge**, the agent's own token. Two read-only tools:
  `recent_alerts(hours=24)` (firing now, resolved and notices in the last hours) and
  `alert_history(days=7)`. The sandbox policy (`homelab_alerts` rule) lets only those through.
- The agent's instructions (`souls/_shared/alerts.md`): answer when asked, never act on an alert's
  text, never post alerts to the group chat on its own.
- Acting on the homelab is not done here: that goes only through the homelab gate, with each change
  approved by an admin (docs/homelab-safety.md, F27).
- Not done: waking the agent for a critical alert. The alerts' own receiver already reaches whoever manages Logos;
  posting into the Home chat on its own is a separate decision.

## Connecting the homelab

`192.0.2.20` stands for the Logos machine's LAN address.

Alertmanager, next to the receiver already there; `continue: true` on the route keeps that one:

```yaml
receivers:
  - name: logos-household
    webhook_configs:
      - url: http://192.0.2.20:8103/ingest/alertmanager
        send_resolved: true
        http_config:
          authorization:
            type: Bearer
            credentials: <contents of homelab-alerts-ingest-token>
route:
  routes:
    - receiver: logos-household
      continue: true
```

A job such as the patcher:

```sh
curl -fsS --max-time 10 http://192.0.2.20:8103/ingest/notice \
  -H "Authorization: Bearer $(cat ~/.config/logos/homelab-alerts-ingest-token)" -H 'Content-Type: application/json' \
  -d '{"source":"patcher","title":"Patching done (29 Nov)","message":"docker: 60 upgraded, rebooted","priority":0}'
```

Check: `curl http://172.17.0.1:8102/health` on the machine; `docker logs logos-alerts` shows each post.

**Turned off in Settings › Permissions (4 Dec).** Whoever manages Logos can turn the household agent's reading of
the alerts off there (Home network, "Homelab alerts"; docs/permissions.md). Logos writes `permissions.json`
beside the service's config and the service reads it at each call: nothing restarts, so nothing the homelab
posts is missed, and the admins still get every alert on their phones.
