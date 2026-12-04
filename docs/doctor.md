# logos doctor

`logos doctor` checks the host and the running Logos, and says what to do about anything wrong. It
only reads: it is safe to run on production while the agents are busy.

```shell
logos doctor               # everything, for people
logos doctor --json        # the same, for machines
logos doctor --host-only   # only the host checks (a new machine, or a throwaway LOGOS_HOME)
```

On the Logos machine, from the repo, with the venv the gateway runs from:

```shell
cd ~/logos && venv/bin/python -m logos_cli.main doctor
```

Each line is `PASS`, `WARN`, `FAIL` or `SKIP` (not used on this machine), with a one-line `fix:`
under a WARN or FAIL. The exit status is 1 only when something FAILs; warnings exit 0.

Code: `logos_cli/doctor.py` (the host checks and the report), `logos_cli/doctor_checks.py` (the rest).

## What it checks

| Section | Check | FAIL when | WARN when |
| --- | --- | --- | --- |
| Host | Python, Docker, OpenShell CLI version, LOGOS_HOME, auth DB | missing or broken | OpenShell is not 0.1.8 |
| OpenShell (F17) | `openshell-prover` on the PATH | missing | |
| | Each agent set up here (it has a `logos-home-<agent>` volume and is not stopped on purpose): its sandbox is Ready, and its **live** policy (`openshell policy get --base`) proves within `infra/agent-image/boundary.yaml`, with the same prover and Logos-side checks `up` uses (F13) | not Ready, or not proven | |
| | `~/.config/logos/network-approvals.json` readable | unreadable or not JSON | not 0600 |
| Secrets (S7.3) | Each running agent's home `.env`: every secret Logos manages (matrix, model, noticeboard, voice, calendar, web, changes, house, mail, advisor, homelab_alerts, alert, speaker_say) is a placeholder, has its `logos-<agent>-<secret>` provider and its real value in the host store | a secret switched to a placeholder still has a real value, or a placeholder has no provider or host value | a secret switched off still has a real value (the rollout's step 4 is still to do); names the services |
| | Host secret files ([inventory](secrets.md#host-side-secrets)) are owner-only and owned by this user; `agent-secrets/` is 0700 | any group or other bits, or another owner | |
| Fresh start (F16) | For agents with `session_reset`: the reset plugin is in their `config.yaml`; chat messages a person sent since the last 03:00 (the agent's timezone) went to a conversation started after it; the brain tidy (`consolidate`) job exists and its last run | the reset is not configured | a message after 03:00 went to an older conversation; the tidy failed or its job is missing |
| Services | Model guard (`/guard/health`), embedder (`logos-embed`), and where voice is on: speaker voices, speech to text, wake words | not answering | the model server is off |
| Deploy and backups | `~/.logos/deploy-status.json` | the last deploy failed | finished with problems, still running, or none recorded |
| | Free disk on `/`, LOGOS_HOME and Docker's disk | under 5% or 2 GB | under 15% |
| | The nightly backup export's last success (`logos_backup_export.prom` in `LOGOS_BACKUP_DIR`, [backups.md](backups.md)) | over 50 hours ago, or the share does not answer in 5 s | over 26 hours ago, or never ran here |

## How it stays read-only

- Every command goes through one runner that allows only listing and reading commands
  (`openshell sandbox list`, `openshell policy get`, `openshell provider list`, `openshell-prover check`,
  `docker ps`, `docker volume inspect`, `docker network inspect`). Anything else raises, and the
  tests check every command each check runs.
- It never enters a sandbox (`openshell sandbox exec`). It reads an agent's home volume from a
  throwaway container of the agent's image, with **no network** and the volume mounted **read-only**,
  as the metrics do. The SQLite files are opened immutable.
- Each command has a 15 s timeout, each health check 3 s; nothing retries or waits. The prover's
  input files go to a temporary folder, not `.rendered/`.
- No secret value leaves the volume or the host store. The container reports only *whether* each
  variable holds a placeholder (`openshell:resolve:env:…`), a real value, or nothing; the host store is
  read only to see whether a value is there.

## Limits

- It cannot tell whether a secret was **rotated** after the rollout ([secrets.md](secrets.md#rollout-once-per-machine),
  step 3); only where each one is kept.
- Only messages a person sent count for the fresh start. A scheduled message's delivery and a speaker
  exchange are also written into the room's conversation, but nobody sent them: they do not pass the
  reset plugin, so they stay in the old conversation until a person next writes there.
- The brain tidy's last run is lost when the agent is set up again (`logos-agent up`, most deploys: the jobs
  are made again), and hermes keeps only its newest job runs. Until the tidy is next due the line then
  says "not due since the agent was last set up", not that it never ran. The tidy calls the model only
  when the brain's inbox changed; an unchanged night is a completed run with no model call.
- The daily fresh start is seen only once someone has written in the chat since 03:00; before that
  the line says when the last conversation started. hermes's latest writes may sit in its SQLite
  write-ahead log, which an immutable read does not see, so the newest minutes can be missing.
