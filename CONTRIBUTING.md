# Contributing to Logos

Logos is built for households that run their own AI agents at home: one install can hold several households.
`main` is the latest release; work goes on in `v2`.

Read [README.md](README.md) first for what exists today. Where things live is [below](#where-things-live).

## Ground rules

- **Agents are upstream hermes, unmodified.** Do not patch hermes or copy its code in. Change
  behaviour through the agent definition (`agents/<name>.yaml`), the soul, skills, the sandbox
  policy or the jobs in `infra/agent-jobs/`.
- **The brain is the durable part.** Sandboxes and containers are disposable. Anything that
  must survive belongs on the agent's home or brain volume
  ([ADR 0001](docs/adr/0001-agent-brains-on-docker-volumes.md)).
- **Keep it small.** A Logos serves a few households, not thousands of users. Do not add layers
  (routing, provider abstractions, plug-in frameworks) for a scale it will never have.
- **It must work for another household.** Nothing may assume one home's people, rooms, hardware
  or accounts: such things are settings, with a sensible default.
- **Naming.** Gateway settings are `LOGOS_*` environment variables. `HERMES_*` names are
  reserved for upstream hermes (for example `HERMES_HOME=/opt/data` inside a sandbox).
- **No secrets in git.** Tokens and personal IDs go in the environment or in untracked
  `agents/<name>.local.yaml` files.

## Development setup

Requirements: Python 3.11 or later. To create real agents you also need Docker Engine 28 or
later and OpenShell 0.1.8 ([infra/openshell/README.md](infra/openshell/README.md)).

```shell
git clone https://github.com/GregsGreyCode/Logos.git
cd Logos
git checkout v2          # work in progress; main is the latest release
python3 -m venv venv && . venv/bin/activate
pip install -e ".[dev]"
```

Run the gateway against a throwaway home so you never touch a real `~/.logos`:

```shell
export LOGOS_HOME="$(mktemp -d)" LOGOS_PORT=18091
logos doctor --host-only
logos gateway run
```

## Tests

```shell
python -m pytest -q tests
```

- The suite must be green before a change is merged. CI runs it on pushes and pull requests
  to `main` and `v2`.
- Tests never touch the real `~/.logos` or `~/.hermes`: `tests/conftest.py` points
  `LOGOS_HOME` and `HERMES_HOME` at a temp directory.
- Delete a test only when the code it tests is deleted. Never weaken a test of code that
  remains.
- `tests/ui/` holds screen checks (Playwright, against a fake server): `tests/ui/run.sh <name>` runs one.
  CI runs them all in its `ui` job.
- `evals/` holds checks that need a live sandbox. They are run by hand, not by CI.

## Where to make a change

| You want to change | Look at |
| --- | --- |
| How a sandbox is created or configured | `gateway/agent_runtime.py` (used by `scripts/logos-agent` and the gateway) |
| An agent's model or schedule | `agents/<name>.yaml` |
| What an agent may read, write or reach | `infra/agent-image/policy.yaml` |
| The agent image | `infra/agent-image/Dockerfile` |
| Brain layout and rules | `infra/brain-template/`, `infra/agent-jobs/` |
| Gateway HTTP API | `gateway/http_api.py` (app setup), `gateway/dashboard_api.py` and the `gateway/*_api.py` modules |
| Which admin may call a route | `gateway/auth/rbac.py` ([docs/roles.md](docs/roles.md)) |
| A service container | its `gateway/*_host.py` (starts it) and `gateway/*_service.py` (what runs inside) |
| Login, accounts, sessions | `gateway/auth/` |
| Dashboard | `gateway/html/app.html` and the modules in `gateway/ui/` (no build step) |
| How the gateway finds and controls sandboxes | `gateway/sandbox_backend.py` |
| The `logos` command | `logos_cli/` |

Record a decision that is hard to reverse as an ADR in `docs/adr/`.

Words on screen follow [docs/ui-text.md](docs/ui-text.md): short lines in view, longer ones behind
ⓘ, no internals (file names, component names) on everyday pages. `tests/unit/test_ui_text.py` checks the last.

## Where things live

| Folder | What is in it |
| --- | --- |
| `agents/` | agent definitions, one YAML per agent; `<name>.local.yaml` files are untracked machine overrides; `examples/` to copy from |
| `gateway/` | the Logos gateway (aiohttp) and the services it runs; `ui/` and `html/` are the pages; `auth/` is accounts and roles |
| `infra/` | things that are built, installed or copied into a sandbox: the agent image and its plugins, service images, systemd units, the model PC's watcher |
| `scripts/` | commands a person (or the Update button) runs: `logos-agent`, `logos-deploy`, `logos-models`, … |
| `souls/` | the agents' personas, and `_shared/` rules added to every one |
| `logos_cli/` | the `logos` command: gateway run/start/stop/status, doctor |
| `skills-store/` | the skills Logos offers to every household |
| `evals/` | eval cases for `scripts/logos-eval` |
| `tests/` | the pytest suite and the screen checks (what CI runs) |
| `docs/` | one page per feature; `adr/` and `architecture/` for decisions and how requests flow |

- The repo root holds only standard project files. Everything else goes in a named directory.
- Runtime state never lives in the repo. The gateway keeps its state in `~/.logos` (`LOGOS_HOME`) and
  `~/.config/logos`; an agent keeps its state on its two Docker volumes.
- A doc describes how things are now, in the present tense: no dates, no history of how it got there
  (git has that), and no detail of any one household.

## Pull requests

- Branch from `v2`. One logical change per pull request.
- A commit message is a plain sentence saying what changed, then why in the body. End it with a
  `What's new:` line in everyday words for the people who use Logos, or `What's new: -` when there is
  nothing for them to see ([docs/whats-new.md](docs/whats-new.md)).
- A change that alters stored data in a way older code cannot read (a migration, a new file
  format, a one-way clean-up) gets `[no-rollback]` in its commit message, so the Updates screen
  never offers to go back past it. Most are caught anyway; see [docs/updates.md](docs/updates.md).
- In the description say what changed, why, and how you checked it. Call out anything that
  affects security (sandbox policy, auth, secrets, network exposure).

## Reporting issues

Use [GitHub Issues](https://github.com/GregsGreyCode/Logos/issues). For a security problem see
[SECURITY.md](SECURITY.md).

## License

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE).
