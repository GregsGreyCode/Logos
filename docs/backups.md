# Backups

Logos data is protected in two ways. The first is up to the machine's host; this is how the reference install does it.

| What | How | Offsite |
| --- | --- | --- |
| The whole machine Logos runs on (agents, conversations, Matrix, calendars, dashboard) | A nightly backup of the VM to a NAS, a few copies kept | An off-site copy of the newest VM backup, now and then |
| The small, irreplaceable parts and the conversations (below) | `scripts/logos-backup-export`, nightly 01:30 | The export folder goes off-site with the nightly file backup (restic, for example) |

## The nightly export

`scripts/logos-backup-export` writes to `$LOGOS_BACKUP_DIR/latest`. The default is `~/backup-export`; set it in `~/.logos/.env` to a share on a NAS that is copied off-site (see [Where the backup goes](#where-the-backup-goes)). It contains:

- `calendar.bundle`: the calendars, as a git bundle with their whole history.
- `calendar-etc.tar.gz`: Radicale's settings and people (bcrypt hashes). The calendar service's password is left out; it is recreated on the next `up`.
- `brain-<agent>.bundle`: each agent's brain, a git bundle with its whole history.
- `agent-<agent>.tar.gz`: each agent's memories and scheduled jobs (`cron/jobs.json`).
- `vault-<agent>.tar`: the photos and documents people sent each agent (`vault/files` and `vault/meta` in its home; [vault.md](vault.md)). Not the graveyard (deleted or expired files), the search index or the thumbnails and JPEG copies of iPhone photos: the vault digest job makes those again. A plain tar: photos and PDFs are compressed already.
- `state-<agent>.db.gz`: each agent's hermes database (conversations, reasoning, tool calls), a consistent SQLite copy taken while the agent runs.
- `matrix.tar.gz`: the whole Matrix server (accounts, rooms, encrypted history, media). Matrix is stopped for the few seconds the copy takes, because its database is only consistent at rest; phones and agents reconnect by themselves.
- `auth.db.gz`: the dashboard's accounts and sessions, a consistent SQLite copy.
- `lists.tar.gz`: each person's personal lists (the `logos-lists` volume, [house.md](house.md#personal-lists)). Restore into that volume, owned by uid 1000.
- `people-agents.tar.gz`: the definitions of agents added from People › Add a person, kept outside the repo ([people.md](people.md)).
- `repo-agents.tar.gz`: the agent definitions in `agents/` that are kept on this machine only: every `*.local.yaml`, and a household's own agents that are not in the repo.
- `manifest.json`: when it ran, plus each file's size and sha256.

It also writes `logos_backup_export.prom` next to `latest`, for the node_exporter textfile collector. The alert fires on `logos_backup_export_last_success_timestamp_seconds`.

Installed as a systemd user timer: `infra/systemd/logos-backup-export.{service,timer}`.

## Where the backup goes

The backup folder must be off the disk Logos runs on. The default, `~/backup-export`, is on that disk: if the disk
fails, Logos and its backup are lost together. Set `LOGOS_BACKUP_DIR=/path/to/folder` in `~/.logos/.env` to a NAS share
(NFS or SMB, mounted on the machine) or, at least, another disk; or leave the default and copy the folder off the
machine each night (restic, the NAS's own sync).

| Where the folder is | Settings › Backups | `logos doctor` |
| --- | --- | --- |
| a network share (nfs, cifs/smb, sshfs, 9p…) | "On a network share" | PASS |
| another disk in the machine (a USB disk, say) | "On another disk in this machine": a disk failure spares it, a fire, a theft or the machine dying does not | PASS |
| the same disk as `~/.logos` | a warning in view, and "Fine · only on this machine" | WARN: "the backup is on the same disk as Logos" |
| could not tell | nothing | PASS |

Logos tells from the folder's device and `/proc/self/mountinfo` (an automount is mounted first; partitions, LVM and RAID
count as the disks under them), within a few seconds so a dead share cannot hang the page. The backup still runs and
the state mark stays as the rule says; there is no alert for it.

## In the app: Settings › Backups

Whoever manages Logos (the `health` capability) sees the nightly export at a glance in Settings › Backups: whether it is
fine, late or failing, the last backup and the next run, its size and file count, which agents are in it, and the folder
and where it is (a warning when it is on the same disk as Logos: [Where the backup goes](#where-the-backup-goes)).
With the Servers widget set up, Proxmox's backup runs are listed under Machine backups. Restoring stays on the server
(below). The page, the Backups widget on Home and the Backups row of Settings › Health all use one rule
(`gateway/backups.py`):

| Since the last success | State |
| --- | --- |
| up to 26 h | ok |
| 26 to 50 h | late |
| over 50 h, or the last run failed | failed |
| none yet | never run |

The last success comes from `logos_backup_export.prom` (it outlives a reboot; systemd's record of the run does not),
a failed run from systemd. The Backups widget's alert, and a tap on the widget or on Health's Backups row, open the page.

**Back up now** starts the same service the timer does (`systemctl --user start --no-block logos-backup-export.service`),
at most once every ten minutes and never while one runs; the page follows it until it is done or has failed. It replaces
`latest` like the nightly run (one copy, no dated history).

**One alert**: the Backups widget's (Settings › Notifications › Homelab alerts › Backups, or the Alerts row on the
page; Quiet until switched to Alert). Health's own alert leaves the Backups row out, so a failing backup alerts once.

## Restoring

```
git clone calendar.bundle collections            # then copy into the logos-calendar volume
git clone brain-alex.bundle brain                # then into logos-brain-alex
tar -xzf agent-alex.tar.gz                       # memories/ and cron/jobs.json into logos-home-alex
tar -xf vault-alex.tar                           # vault/files and vault/meta into logos-home-alex, owned by uid 10000
gunzip -c state-alex.db.gz > state.db            # agent stopped: replace /opt/data/state.db in logos-home-alex
gunzip -c auth.db.gz > ~/.logos/auth.db          # gateway stopped
# Matrix: stop logos-matrix, empty the logos-matrix volume, then
docker run --rm -v logos-matrix:/m -v "$PWD":/in alpine:3 tar -xzf /in/matrix.tar.gz -C /m
```

Remove any `state.db-wal` and `state.db-shm` next to a restored `state.db` before starting the agent.

### Tested on 20 Nov 2026

Restore, from the 20 Nov 01:35 export, without touching anything live:

- **Checksums**: all 13 files match `manifest.json`.
- **Brains and calendars**: every bundle clones; history matches the live brains at export time.
  (`git bundle verify` needs to run inside a repository; cloning is the real check.)
- **Conversations and accounts**: the three `state-*.db` and `auth.db` pass `PRAGMA integrity_check`.
- **Matrix**: the archive restored into a throwaway volume boots a throwaway server
  (`--network none`, another name): "Services startup complete", listening.
- **A whole agent**: the household backup restored into the `bench` agent on dev (brain, memories,
  jobs, `state.db`) answered from its restored brain (a page in it) and from its restored
  conversations (a plan made in an earlier chat).

Two things learned: inside `alpine/git`, a brain volume owned by uid 10000 needs
`git config --global --add safe.directory <path>` before `git checkout`; and restoring over an
existing volume works (copy the clone over it, overwrite `state.db`, empty any `state.db-wal` /
`state.db-shm`), so nothing has to be deleted first.

Rollback, on dev: `scripts/logos-deploy --to <commit> --yes` went back one commit (dashboard, services
and agents followed), and a plain `scripts/logos-deploy --yes` came forward again. Both are in
`--history` and tagged `deploy-<time>`.

