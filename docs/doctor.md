# logos doctor

`logos doctor` checks the host and the running Logos, and says what to do about anything wrong. It
only reads: it is safe to run while the agents are busy.

```shell
logos doctor               # everything, for people
logos doctor --json        # the same, for machines
logos doctor --host-only   # only the host checks (a new machine, or a throwaway LOGOS_HOME)
```

On the Logos machine, from the top of the repository (wherever you cloned it), with the venv the
gateway runs from:

```shell
venv/bin/python -m logos_cli.main doctor
```

Each line is `PASS`, `WARN`, `FAIL` or `SKIP` (not used on this machine), with a one-line `fix:`
under a WARN or FAIL. The exit status is 1 only when something FAILs; warnings exit 0.

Code: `logos_cli/doctor.py` (the host checks and the report), `logos_cli/doctor_checks.py` (the rest).

## In the app: Settings › Health

Whoever manages Logos (the `health` capability, [roles.md](roles.md)) sees the same checks in Settings › Health,
in plain words, a row per area, each ok, needs a look, failing or not used here:

| Row | From the doctor's lines | Says, for example |
| --- | --- | --- |
| Backups | Backup export | "Last one 3 h ago" |
| Model server | Model guard | "Answering", "The AI computer is off" |
| Disk | Disk / , LOGOS_HOME, docker | "62% used" (the fullest), "91% used: getting full" |
| Agents | Sandbox *, openshell-prover | "3 running, each within its limits", "household: not running or not within its limits" |
| Daily fresh start | Fresh start * | "Each chat starts fresh every morning" |
| Keys and passwords | Secrets *, Host secret files, Network approvals, Calendar service (the household agent's ticket key matches the gateway's, and it has people under read) | "Kept where they should be", "Something to tidy for household" |
| Last update | Last deploy | "Finished", "None yet", "Failed" |
| File search | Embedder | "Answering" |
| Web search | Web search | "Answering", "The last search found nothing useful", "Not working: searches find nothing useful" |
| Voice notes | Voice notes (logos-voice) | "Answering", "Not used on this machine" |
| Speaker services | Speaker voices, Speech to text, Wake words | "Answering", "Not used on this machine" |
| The server | Python, Docker, OpenShell CLI, LOGOS_HOME, Auth DB | "Docker, OpenShell and Logos's files are fine" |

A doctor line none of these rows knows goes in one more row, **Other checks**. When the doctor itself could not
run, the page shows a single row instead: **The checks**, "Could not run (…)", with why in a word.

- **The same checks.** The dashboard runs `python -m logos_cli.main doctor --json` as a child process (the
  Logos user, as by hand; 4 minutes at most). Nothing needs root, so every check runs from the dashboard; a check
  that cannot run there says so in its row, as on the server.
- **No secrets, addresses or content.** The page never shows the doctor's text: each row's words are made in
  `gateway/health.py` from the statuses and the numbers in them (hours, a percentage, agent names that are plain
  short names). A row that needs a look says "For the details, run logos doctor on the server."
- **When.** Every 6 hours (the first 5 minutes after the dashboard starts; `LOGOS_HEALTH_SCHEDULE=0` turns the
  schedule off) and on **Check now**: at most once a minute, never two at once (409 while one runs, 429 within the
  minute). The last result is kept in `~/.logos/health.json` (the rows and when, owner-only).
- **Web search, sooner.** Every ten minutes the dashboard asks the web reader how many of the agents' searches in a
  row went wrong (one local request; no search is made). At three, the doctor's "Web search" line fails and a run is
  made at that look, so the row turns red (and alerts whoever switched the alert on); another run is made when
  searching works again. Not during an update, and not with the schedule off.
- **An alert when a row turns red**, off to begin with: "Tell me when something fails" on the page (the
  Notifications kind "Logos health", Quiet until switched to Alert). Once per row, when it was not failing the
  time before; the alert says which row ("Backups: failing"), nothing more.

`GET /api/v2/health` (the rows), `POST /api/v2/health/run` (Check now), both for the `health` capability only.

## What it checks

| Section | Check | FAIL when | WARN when |
| --- | --- | --- | --- |
| Host | Python, Docker, OpenShell CLI version, LOGOS_HOME, auth DB | missing or broken | OpenShell is not 0.1.8 |
| OpenShell (F17) | `openshell-prover` on the PATH | missing | |
| | Each agent set up here (it has a `logos-home-<agent>` volume and is not stopped on purpose): its sandbox is Ready, and its **live** policy (`openshell policy get --base`) proves within `infra/agent-image/boundary.yaml`, with the same prover and Logos-side checks `up` uses | not Ready, or not proven | |
| | `~/.config/logos/network-approvals.json` readable | unreadable or not JSON | not 0600 |
| Secrets (S7.3) | Each running agent's home `.env`: every secret Logos manages (matrix, model, noticeboard, voice, calendar, web, changes, house, mail, advisor, homelab_alerts, alert, speaker_say) is a placeholder, has its `logos-<agent>-<secret>` provider and its real value in the host store | a secret switched to a placeholder still has a real value, or a placeholder has no provider or host value | a literal token in its config.yaml while every secret is a placeholder. A secret whose placeholder is off (by choice, or by default for those not yet proven) is a note under PASS, not a warning |
| | Host secret files ([inventory](secrets.md#host-side-secrets)) are owner-only and owned by this user; `agent-secrets/` is 0700 | any group or other bits, or another owner | |
| Fresh start (F16) | For agents with `session_reset`: the reset (through logos-thread-memory) is in their `config.yaml`; chat messages a person sent since its last reset hour (`session_reset.at_hour`, 03:00 by default, in the agent's timezone), outside threads, went to a conversation started after it; the brain tidy (`consolidate`) job exists and its last run | the reset is not configured | a message after the reset hour went to an older conversation; the tidy failed or its job is missing |
| Services | Model guard (`/guard/health`), embedder (`logos-embed`), web search (how the agents' last searches went, from the reader's `/health`), and where voice is on: speaker voices, speech to text, wake words | not answering; the last three web searches or more in a row went wrong | the model server is off; the last web search found nothing with engines not answering, or the last two went wrong |
| Deploy and backups | `~/.logos/deploy-status.json` | the last deploy failed | finished with problems, or still running (none yet, on a new install, is fine) |
| | Free disk on `/`, LOGOS_HOME and Docker's disk | under 5% or 2 GB | under 15% |
| | The nightly backup export's last success (`logos_backup_export.prom` in `LOGOS_BACKUP_DIR`, [backups.md](backups.md)) | over 50 hours ago, or the share does not answer in 5 s | over 26 hours ago, never ran here, or the folder is on the same disk as Logos ([backups.md](backups.md#where-the-backup-goes)) |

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

- It cannot tell whether a secret was **rotated** ([secrets.md](secrets.md#rotation-runbook)); only where each one is
  kept.
- Only messages a person sent count for the fresh start. A scheduled message's delivery and a speaker
  exchange are also written into the room's conversation, but nobody sent them: they do not pass the
  reset plugin, so they stay in the old conversation until a person next writes there. They are told apart
  by the chat's message id, which they lack. A person's message stored without one still counts when the
  agent answered it (its reply comes next); one the agent never answered, or one that came in mid-reply,
  is not seen.
- The brain tidy's last run is lost when the agent is set up again (`logos-agent up`, most deploys: the jobs
  are made again), and hermes keeps only its newest job runs. Until the tidy is next due the line then
  says "not due since the agent was last set up", not that it never ran. The tidy calls the model only
  when the brain's inbox changed; an unchanged night is a completed run with no model call.
- The daily fresh start is seen only once someone has written in the chat since the reset hour; before that
  the line says when the last conversation started. hermes's latest writes may sit in its SQLite
  write-ahead log, which an immutable read does not see, so the newest minutes can be missing.
