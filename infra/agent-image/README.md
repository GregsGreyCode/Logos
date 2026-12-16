# Logos v2 agent image

`logos-agent:<hermes version>` is upstream `nousresearch/hermes-agent`, pinned by digest and
unmodified, plus a thin layer so it runs as an OpenShell 0.1.8 sandbox.

| Item | Value |
| --- | --- |
| Base | `nousresearch/hermes-agent:v0.23.1@sha256:276d4468…` (published 2026-11-10) |
| Size | 4.56 GB on disk |
| Workload user | `hermes` (uid/gid 10000) |
| Workspace | `/sandbox`, with the brain volume at `/opt/data/brain` |
| Hermes home | `/opt/data` (its own volume) |
| Bundled extras | upstream's image already includes messaging (Telegram, unused: no token and no network rule), Anthropic, OTLP, documents |

## Build

```shell
docker build -t logos-agent:0.23.1 infra/agent-image
```

The local gateway's Docker driver uses local images directly, so nothing needs pushing for a
single-host setup. Publishing to GHCR is not set up yet.

## Run as a sandbox

`scripts/logos-agent up <name>` does all of it from `agents/<name>.yaml`: the home and brain volumes
(`logos-home-<name>`, `logos-brain-<name>`, owned by uid 10000), the rendered policy and its proof (below), and the
sandbox itself, which runs upstream's `stage2-hook.sh` and then `hermes gateway run`.

## Why the extra layer

OpenShell replaces the image ENTRYPOINT/CMD with its supervisor, requires a non-root OCI `USER`,
and treats a non-`/` `WORKDIR` as the workspace. Upstream runs as root and drops privileges inside
its s6 entrypoint, with `WORKDIR /opt/hermes`. Running upstream's `stage2-hook.sh` as `hermes`
still seeds `/opt/data`; its root-only steps (UID remap, chown) print warnings and are skipped.

## Policy

`policy.yaml` grants read-only access to the system paths and `/opt/hermes`, and read-write to
`/opt/data`, `/sandbox` and `/tmp`, with Landlock as a hard requirement.

Network is deny-by-default. Only the hermes Python interpreter
(`/opt/hermes/tools/python-*/bin/python3*`; OpenShell matches real paths, not the venv symlink) may
connect, and only to:

the 26 rules in `policy.yaml` (`network_policies`): the model (`lm_studio`, a historic name: it is
pointed at the model gateway when the agent uses it, else at `model.base_url`), `model_health`, and
one per Logos service an agent may use (`noticeboard`, `web`, `calendar`, `house`, `homelab_alerts`,
`weather`, `changes`, `attachments`, `voice`, `embed`, `advisor`, `mail`, `matrix`, `alerts`,
`speaker_say`, `agent_rename`, `homelab_gate`, `agent_prefs`, `agent_panels`, `fast_home`, `skills_library`,
`models_catalogue`, …). Private addresses are pinned with `allowed_ips`.

`scripts/logos-agent up` fills in the real addresses (from the untracked `agents/<name>.local.yaml`
and the services' own settings) in an untracked copy under `.rendered/` and creates the sandbox with
that. Print the path
with `scripts/logos-agent policy <name>`.

`boundary.yaml` is the most any agent may ever be granted: every destination, each with its reason.
`scripts/logos-agent up` proves each agent's rendered policy against it before it
touches the sandbox, and stops with the prover's reason for anything but `within_boundary`.

openshell-prover 0.1.8 reports `unsupported` for MCP rules and `allow_encoded_slash`, so running it
on the two files by hand does not work. `up` proves copies in which those endpoints are plain
host:port (only wider), and checks itself that each asks for no more than its rule in the boundary
(`gateway/agent_runtime.py`, `prove()`). The copies stay in `.rendered/<name>.prover-*.yaml`, so a
failed proof can be rerun:

```shell
openshell-prover check --boundary .rendered/<name>.prover-boundary.yaml .rendered/<name>.prover-policy.yaml
# result: within_boundary
```

Denials show up in `openshell logs <sandbox> --since 5m --source sandbox` (don't filter by level).

## Baked-in plugins

hermes loads plugins from the agent's home, and a sandbox cannot reach GitHub, so plugins are
cloned at image build time into `/opt/logos/plugins`, pinned by commit, and copied into
`/opt/data/plugins` each time the agent starts. Logos's own plugins (26 folders in
`infra/agent-plugins/`) are baked in too and copied into the home the same way by `up`.

| Plugin | Version (commit) | Why |
| --- | --- | --- |
| [`hermes-session-reset-policy`](https://github.com/fastfinge/hermes-session-reset-policy) | 0.3.0 (`0f2ea5a`) | hermes does not end conversations on a timer by itself. With `session_reset: {mode: daily, at_hour: 3}` in an agent definition, the first message after 03:00 starts a fresh conversation, which is when new rules and the refreshed brain index take effect. Third-party code from hermes's curated catalog: 431 lines, no network or process calls (read 2026-11-16). Re-read before bumping the pin. |
