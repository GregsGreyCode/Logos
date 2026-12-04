# Logos v2 agent image

`logos-agent:<hermes version>` is upstream `nousresearch/hermes-agent`, pinned by digest and
unmodified, plus a thin layer so it runs as an OpenShell 0.1.8 sandbox.

| Item | Value |
| --- | --- |
| Base | `nousresearch/hermes-agent:v0.23.1@sha256:276d4468…` (published 2026-11-10) |
| Size | 4.56 GB on disk (v1's `hermes-sandbox:m12` was 9.9 GB) |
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

```shell
for v in logos-home-<agent> logos-brain-<agent>; do
  docker volume create \
    --label openshell.ai/sandbox-attachable=true \
    --label openshell.ai/sandbox-attachable-workspace=default "$v"
  docker run --rm -v "$v":/v alpine:3 chown 10000:10000 /v   # fresh volumes are root-owned
done

openshell sandbox create --name <agent> --detach --restart-policy always \
  --from logos-agent:0.23.1 \
  --policy infra/agent-image/policy.yaml \
  --driver-config-json '{"docker":{"mounts":[
      {"type":"volume","source":"logos-home-<agent>","target":"/opt/data","read_only":false},
      {"type":"volume","source":"logos-brain-<agent>","target":"/opt/data/brain","read_only":false}]}}' \
  -- sh -c '/opt/hermes/docker/stage2-hook.sh; exec hermes gateway run'
```

S3.1 wraps this in one command driven by `agents/<agent>.yaml`.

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

the rules in `policy.yaml`, about twenty of them: the model (`lm_studio`, a historic name: it is
pointed at the model gateway when the agent uses it, else at `model.base_url`), `model_health`, and
one per Logos service an agent may use (`noticeboard`, `web`, `calendar`, `house`, `homelab_alerts`,
`weather`, `changes`, `attachments`, `voice`, `embed`, `advisor`, `mail`, `matrix`, `alerts`,
`speaker_say`, `agent_rename`, …). Private addresses are pinned with `allowed_ips`.

`scripts/logos-agent up` fills in the real addresses (from the untracked `agents/<name>.local.yaml`
and the services' own settings) in an untracked copy under `.rendered/` and creates the sandbox with
that. Print the path
with `scripts/logos-agent policy <name>`.

`boundary.yaml` is the most any agent may ever be granted: every destination, each with its reason.
`scripts/logos-agent up` proves each agent's rendered policy against it (F13, 30 Nov) before it
touches the sandbox, and stops with the prover's reason for anything but `within_boundary`.

openshell-prover 0.1.8 reports `unsupported` for MCP rules and `allow_encoded_slash`, so running it
on the two files by hand no longer works. `up` proves copies in which those endpoints are plain
host:port (only wider), and checks itself that each asks for no more than its rule in the boundary
(`gateway/agent_runtime.py`, `prove()`). The copies stay in `.rendered/<name>.prover-*.yaml`, so a
failed proof can be rerun:

```shell
openshell-prover check --boundary .rendered/<name>.prover-boundary.yaml .rendered/<name>.prover-policy.yaml
# result: within_boundary
```

Denials show up in `openshell logs <sandbox> --since 5m --source sandbox` (don't filter by level).

## Verified (2026-11-15)

- `hermes --version` inside the sandbox: `Hermes Agent v0.23.1 (2026.9.24) · upstream 3b421578`.
- `stage2-hook.sh` as uid 10000 exits 0 and seeds `/opt/data`; expected warnings: XDG runtime
  chown, config backend detection, dependency refresh (sealed venv, no network).
- `hermes gateway run` starts its API server and stays up until stopped.
- Network (S2.4): from Python in the sandbox, LM Studio `/v1/models` returns 200, Anthropic and the
  Telegram bot API answer 401 (reached, no credentials). example.com, other LAN ports and `curl`
  are denied. The prover reports the policy `within_boundary`, and a policy adding example.com
  `exceeds_boundary`.

## Baked-in plugins

hermes loads plugins from the agent's home, and a sandbox cannot reach GitHub, so plugins are
cloned at image build time into `/opt/logos/plugins`, pinned by commit, and copied into
`/opt/data/plugins` each time the agent starts. Logos's own plugins (about twenty, in
`infra/agent-plugins/`) are baked in too and copied into the home the same way by `up`.

| Plugin | Version (commit) | Why |
| --- | --- | --- |
| [`hermes-session-reset-policy`](https://github.com/fastfinge/hermes-session-reset-policy) | 0.3.0 (`0f2ea5a`) | hermes no longer ends conversations on a timer. With `session_reset: {mode: daily, at_hour: 3}` in an agent definition, the first message after 03:00 starts a fresh conversation, which is when new rules and the refreshed brain index take effect. Third-party code from hermes's curated catalog: 431 lines, no network or process calls (read 2026-11-16). Re-read before bumping the pin. |
