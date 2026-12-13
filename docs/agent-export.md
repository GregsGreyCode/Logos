# Exporting an agent, and bringing one in

Someone's agent as one file they can take to another Logos (7 Dec): what it knows, what was sent to it, and what is
the person's own. For someone who moves out, or who is in two households and wants their agent in the other. Removing
someone ([people.md](people.md)) is different: it keeps a copy only this Logos can put back, for 30 days, with the
agent's secrets in it.

Three steps. **Made: the export (7 Dec) and bringing a file in (10 Dec, [below](#bringing-one-in)).** Not yet:
"export and remove" in one step.

Code: `gateway/agent_export.py` (the file, the copy, the reader), `gateway/agent_export_api.py` (the endpoints),
`gateway/ui/agent-export.js` (the sheet); `gateway/agent_import.py`, `gateway/agent_import_api.py`,
`gateway/ui/agent-import.js` for bringing one in. Tests: `tests/unit/test_agent_export.py`,
`tests/gateway/test_agent_export_api.py`, `tests/ui/checks/agent_export.mjs`, and the same three names with `import`;
`tests/ui/checks/agent_copies.mjs` for the copies kept.

## Who may

- **The person themselves**, for their own agent: Settings › Your account › Your agent.
- **Whoever manages Logos** (the `people` capability), for anyone's: People › their name › Export agent.
- Not a household admin: the file holds everything the agent knows about its person.

"Their own agent" is the agent of their name, else the only agent that is theirs alone and of no household (someone set
up by hand may have named it otherwise). An agent defined in the repo is exported like any other: nothing changes on
this Logos. An agent that was never started has nothing to export, and its page says so.

Starting, downloading and deleting are each written to the audit log (`agent_export_started`,
`agent_export_downloaded`, `agent_export_deleted`: who, whose, which file), and show in People › Admin actions.
Starting is limited to 6 an hour for whoever asks.

## The passphrase

Chosen when the file is made, typed twice, at least as long as an account password (10 characters). It is sent to the
server once, kept in memory while the file is made, and nowhere after: not in a log, not in the audit log, not beside
the file. Without it the file cannot be opened by anyone. Whoever has the file and the passphrase can read all of it.

## What travels

| Part | File inside | What it is | How it is copied |
|---|---|---|---|
| `definition` | `definition.json` | The agent's name for itself, its soul, its schedules (consolidation, digest, briefing, session reset), web, noticeboard and voice choices; and `had`: whether chat, calendar and mail were set up here | from its definition |
| `brain` | `brain.bundle` | The brain with its whole history | `git bundle create --all` |
| `memories` | `agent.tar.gz` | `memories/` and `cron/jobs.json` (its scheduled jobs) | tar of those two names |
| `conversations` | `state.db.gz` | Its conversations (the agent's own record of them) | SQLite's backup API, so it is consistent while the agent runs; gzipped |
| `skills` | `skills.tar.gz` | `skills/` | tar |
| `vault` | `vault.tar` | The photos and documents sent to it: `vault/files` and `vault/meta` | tar, not compressed (photos do not shrink) |
| `calendar` | `calendar.tar.gz` | The person's own calendars: every real file under their folder on the calendar server | tar of `find -type f` |
| `lists` | `lists.json` | Their personal lists | the one file that is theirs |
| `voice` | `voice-print.json` | Their voice profile: numbers worked out from their voice, never a recording | from the accounts database |
| `mail` | `mail.tar` | Their mailbox connection(s). **A sign-in to their mail** (`credential: true`) | the files of their mail folder |

A part with nothing in it is left out (someone with no calendar has no `calendar` part); the manifest lists what is there.

The mailbox connection is a part of its own so that whoever imports can leave it out and connect the mailbox again
instead. It is in the file only because the file is encrypted.

The voice profile is the samples; the level at which a voice counts as theirs was tuned for this house's speaker and
the other voices in it, so the receiving Logos should tune it again.

## What does not, and why

| Left out | Why |
|---|---|
| `.env`, `config.yaml`, any token | This install's secrets and settings; the receiving Logos writes its own |
| `matrix-recovery-key`, the Matrix device and crypto store (`platforms/`) | The agent's identity on this chat server; on another it is a new account |
| `plugins/`, `scripts/` | They come from the agent image |
| The vault's index, thumbnails and deleted files | Made again from the files (the index and thumbnails); deleted is deleted |
| The model, image, policy, budget, timezone, names, ids and rooms of the definition | The receiving Logos's to give |
| Household calendars and lists, the household agent, the noticeboard | They are the household's, not the person's. A household calendar shows in the person's calendar folder as a link, and links are not followed |
| The permission tables | In a new household they are bound by its table |
| Their calendar password, their Logos and chat passwords | Set again where they arrive |
| The chat rooms themselves and their history on the chat server | They are on this chat server, encrypted with keys that stay here; the agent's own record of its conversations (`conversations`) does travel |
| **Phone notifications (push subscriptions)** | A subscription belongs to one browser and one Logos address; it cannot work elsewhere. Notifications are turned on again on each device |

This is done by naming what to copy, never by copying a volume whole. What was copied is then read back before it is
encrypted, and the export stops if any tar holds a name outside its part (`ALLOWED`), a link, or one of `.env`,
`config.yaml`, `matrix-recovery-key`, `crypto.db`, `service-password`. The finished file is read back once more, whole.

## Where the file is, and for how long

`<people dir>/exports/<username>/<id>.logos-agent` (0600, in 0700 folders; the people dir is `~/.logos/people` unless
`LOGOS_PEOPLE_DIR` says otherwise), with `<id>.json` beside it: when, by whom, how big, which parts. It is downloaded
from the sheet (`<username>-agent-<date>.logos-agent`), sent from the disk in pieces.

**A finished export is deleted after 7 days** (checked each hour, and whenever the list is opened), or at once with
Delete. What a run that died left behind is cleared after a day. The exports folder is not in the nightly backup.

While a file is made the parts sit unencrypted in a `.work-<id>` folder next to it (0700), deleted when it ends,
whichever way. The disk needs room for about twice the agent's size for that time.

One export is made at a time, and none while someone is being set up, removed or restored (they share a lock): a
removal cannot take the volumes from under a copy.

## The endpoints

| | |
|---|---|
| `GET /api/v2/people/{username}/exports` | `can`, `why_not`, `min_passphrase`, `keep_days`, `job` (`state` running, done or failed; `label`; `error`; `id`), `exports` (newest first) |
| `POST /api/v2/people/{username}/exports` `{passphrase}` | Starts one: 202. 400 a passphrase too short, 409 already running or nothing to export, 429 too many |
| `GET /api/v2/people/{username}/exports/{id}/download` | The file |
| `DELETE /api/v2/people/{username}/exports/{id}` | Deletes it |

Anyone but the person or whoever manages Logos gets 403, before being told whether there is such a person.

## The format (version 1)

```
"LOGOSAGX"        8 bytes
version           1 byte: 1
header length     2 bytes, big endian
header            JSON: {"kdf": "scrypt", "n": 131072, "r": 8, "p": 1, "salt": <base64, 16 bytes>, "chunk": 1048576}
pieces, to the end of the file, each:
  length          4 bytes, big endian: the bytes that follow (plaintext + 16)
  sealed          AES-256-GCM of up to `chunk` bytes
```

- **Key**: scrypt(passphrase as UTF-8, salt, n, r, p), 32 bytes.
- **Nonce** of piece number *i* (from 0): 3 zero bytes, 1 byte that is 1 for the last piece and 0 otherwise, then *i*
  as 8 bytes big endian.
- **Associated data** of every piece: everything before the first piece (magic, version, header length, header),
  as written.
- **Piece 0 is empty.** It fails to open with a wrong passphrase, so that is told apart from damage further on.
- The last piece is the one after which the file ends; it must have been sealed as the last. A file cut short, with
  pieces moved, repeated or changed, or with a changed header, does not open.
- A reader refuses a header that asks for more than n = 2^20, r = 16, p = 4, or pieces over 16 MiB.

The pieces, opened and joined, are a plain **tar**:

1. `manifest.json`, first:

   ```json
   {"format": 1, "logos": "2.0.0", "agent_image": "nousresearch/hermes-agent:v0.23.1",
    "created": 1796668800, "exported_by": "gary", "username": "ann", "display_name": "Ann",
    "agent": "ann", "agent_display_name": "Juno",
    "parts": [{"name": "brain", "file": "brain.bundle", "kind": "git-bundle", "what": "Its brain, with its history",
               "bytes": 1234567, "sha256": "…"},
              {"name": "mail", "file": "mail.tar", "kind": "tar", "what": "…", "bytes": 2048, "sha256": "…",
               "credential": true}]}
   ```

   `kind` is one of `json`, `git-bundle`, `sqlite.gz`, `tar`, `tar.gz`.
2. `parts/<file>` for each part, in the manifest's order, and nothing else.

## Reading one (for the import)

```python
from gateway import agent_export as ax
r = ax.Reader(path, passphrase)
r.manifest()                      # WrongPassphrase, Damaged or UnknownFormat (all ExportError)
r.verify()                        # the whole file: every part's size and sha256, every tar's members
for entry, src in r.parts():      # one pass; src.read(n) streams the part; checked when the next is asked for
    ...
r.extract("brain", dest)          # one part to a file (0600); nothing is left at dest if the file fails
```

`ax.check_member(part, tarinfo)` is the rule for each member of a tar part: a plain file or folder, a relative path
with no `..`, under what the part may hold, none of the names that never travel. The import unpacks through it
(a file may come from anyone), and refuses a manifest whose `logos` or `agent_image` is newer than its own.

## Bringing one in

**Off unless switched on** (10 Dec, a trial): the gateway's environment needs `LOGOS_AGENT_IMPORT=1`. Without it the
routes answer 503 and the row is not shown. It has been tried once end to end, on a development machine with two
made-up people ([below](#checked-against-a-running-agent-10-dec)); not yet in a real household.

A file made with Export on another Logos, put into **a person's own agent here** (10 Dec). For someone who joins a
household and had an agent elsewhere: they are added as anyone is ([people.md](people.md)), their new agent starts,
and then the file is brought into it. It never makes an account or an agent, and never touches another agent.

Where: Settings › Your account › Agent from another Logos. The set-up walkthrough can show the same row
(`importRow(state, { fresh: true })` from `gateway/ui/agent-import.js`, which exports that and `copiesRow(state)`
for [the copies kept](#the-copies-kept)).

Who may: as for exporting. The person themselves, for their own agent; whoever manages Logos, for anyone's; not a
household admin.

### Two steps

1. **The file is sent** and kept as it is, still encrypted: `<people dir>/imports/<username>/upload.logos-agent`
   (0600 in 0700 folders). One file for a person at a time: a new one takes the place of the one before. It is
   written to the disk as it arrives and never held in memory. A file that does not begin as an exported agent does is
   refused at its first bytes; one larger than half the free room on the disk (or 200 GB) is refused.
   **It is opened** with its passphrase and read whole (`Reader.verify()`): where it is from, when it was made, and
   each part with its size, what it would do here, and whether it can come in here. Refused, in plain words: a wrong
   passphrase, a damaged file, a file that is not an exported agent, one from a newer Logos or a newer (or another)
   agent image, one holding anything that never travels.
2. **The chosen parts are put back** (a job; the page shows how far it is). The passphrase is given again with this
   step: it is kept nowhere in between, and in no log.

A file that was sent and not brought in is deleted after a day; one that was brought in, at once.

### Nobody loses an agent

- **An agent that already has things of its own needs to be told twice.** "Things of its own": something a person
  said to it (not what a scheduled job was told, nor what a job sent into a chat), or a brain that was written in
  after it was started. Without `replace: true` the server refuses (`needs_replace`), whatever the parts. The page
  asks "Replace what this agent has?" and names the copy.
- **A copy of the agent as it was, first.** The agent is stopped, and both its volumes are copied whole to
  `<people dir>/import-copies/<username>/<id>/` (`brain.tar.gz`, `home.tar`, with their lists file and the choices of
  the agent's settings page; `meta.json` says when, by whom, and what file), then read back. 0600 in 0700 folders,
  like a removed person's copy, and with this install's secrets in it like that one, so only this Logos can use it.
  **Kept 30 days**, then deleted (checked each hour), and in the nightly backup meanwhile
  ([backups.md](backups.md#a-kept-copy)). If the copy cannot be made, nothing is brought in.
- **If a part fails, everything goes back.** The volumes are emptied and unpacked from the copy, what was added to
  their calendars, lists, mailboxes, voice profile and the agent's name is taken out again, the agent is started,
  and the answer says that nothing was brought in. Only if that putting back fails too is the copy kept, and named
  in the answer (`rolled_back_partly`). Their lists file is written beside theirs and moved over it as the last
  step, so a write that failed changed nothing and is not undone (the way back would only meet what stopped the
  way in); the helper refuses, changing nothing, when a folder is where either file goes.
- The agent is started again afterwards if it was running. One that was stopped on purpose stays stopped.

### What each part does here

| Part | Replace or add | What happens, and why |
|---|---|---|
| `definition` | adds | Only the agent's name, if no agent or person here has it (the same check as its settings page). Schedules, web, noticeboard and voice choices are left as this Logos set them: in a new household they are that household's to give. The file never held the soul's text, only which of the repo's souls it was |
| `brain` | **replaces** | The file's history is fetched from the bundle and becomes the working tree and the current branch. Two brains written by two lives cannot be merged by a machine, so nothing is merged. What was here is committed first (what was not committed yet too) and stays in the same repository as the branch `before-import-<date>-<time>`, for a new agent as well. A brain with a link or another repository in it is refused |
| `memories` | **replaces** the memories, adds the jobs | `memories/` becomes the file's (memory files are whole texts the agent rewrites; two cannot be joined). Of `cron/jobs.json` only the agent's own jobs are added to the jobs here, see below |
| `conversations` | **replaces**, only into an agent with none | `state.db` becomes the file's, checked first (`integrity_check`), and what the old database left beside it (`-wal`, `-shm`) goes. Into an agent that has conversations it is refused: two records cannot be joined, and the agent's open conversations point into the one it has |
| `skills` | adds | Each skill (a folder with a `SKILL.md`) that has no folder of that name here is copied in whole. One that is here is left exactly as it is: the skills that came with this agent image are the right ones for it |
| `vault` | adds | The files and their details that are not here. One of the same name here is never written over. The index and the thumbnails are made again by the vault's own job, as after any new file |
| `calendar` | adds | Events (`<calendar>/<name>.ics`) that are not here, into their folder on the calendar server; a calendar that is not here comes with what it is called. An event here is never written over. A folder that is a link here (the household's calendars) is never written into. Committed in the calendar's history. A calendar this Logos does not list yet is still served to their phone; adding it to the Calendar screen is done there |
| `lists` | adds | Lists of a name that is not here. A list here is never changed |
| `voice` | adds, only when they have none here | The samples; it starts learning again, since the level at which a voice counts as theirs was tuned for another house |
| `mail` | adds, **only when chosen** | Each mailbox that is not here already (the same kind and address), under a new id. Off on the page until switched on; never part of anything by default |

The copy is made before any of this, whichever parts are chosen.

### The copies kept

Settings › Your account › Kept copies, under the Import row (`copiesRow`), shown only while there is a copy and
bringing in is switched on. Its sheet lists each copy: when it was made, its size, what it was made before (an
import, or a copy being put back), and the day it will be deleted.

- **Put back** asks once ("The agent stops while this runs: a reply in progress is lost. What it has now is copied
  first and kept for 30 days."), then starts the job of the restore endpoint and shows how far it is and how it
  ended. So a put back can itself be put back: the list then has one more copy.
- **Delete** (pressed twice) deletes that copy now. Not while anything is being done for them (409 `busy`): a copy
  being put back is not taken from under it.

Who may, for both: the person themselves and whoever manages Logos. While bringing in is switched off the copies
made earlier stay on the disk until their 30 days are over (the hourly clean-up only runs while it is on, so they
go the first hour it is on again), and are neither listed, put back nor deleted from the page.

### Ids of the other Logos

- **Scheduled jobs.** Left out: the jobs Logos makes itself (it makes its own at the next start), a job that runs a
  script (scripts never travel), one that is here already (same id or name). A job that spoke in a chat is set to
  speak in this agent's own chat (`deliver: matrix`, its home room; at the next start it gets that chat as its origin
  like any job made here), or nowhere (`local`) when the agent has no chat here. The room, thread and person it spoke
  to (`origin`) are dropped.
- **Conversations.** In `sessions`, a room (`!…:server`) or a person (`@…:server`) of a chat server that is not this
  agent's has its room, thread and person taken out, with the conversation's key and origin, which name them too. A
  newer room's id names no server (`!` and letters): it counts as this server's only when the person who spoke in it
  is. What was said stays. hermes's other tables (its routing and what it still owed a room) are brought in as they
  are: not looked at with a real conversation yet.
- The details of a photo or document (`vault/meta`) still say who sent it and in which room, as ids of the other
  chat server; nothing here acts on them. The definition's names, ids and rooms were never exported.
- **What arrives is new to the agent's own jobs.** After the start they see it as they see anything new: a coming
  event that does not say what kind of plan it is, a photo not yet read, are given to the model once, as usual.

### What is never written

`.env`, `config.yaml`, the Matrix identity, `plugins/`, `scripts/`: the export never holds them, the reader refuses a
file that does, and the import refuses it again as it unpacks. What a helper container unpacks is never the file's own
tar but one written here from the members that passed `check_member`, as plain files and folders. A folder of the
agent's storage that is a link is not written into.

### The endpoints

| | |
|---|---|
| `GET /api/v2/people/{username}/imports` | `can`, `why_not`, `keep_days`, `max_bytes`, `upload` (the file sent: `id`, `bytes`, `sent`), `job` (`kind`, `state`, `label`, `error`, `code`, `result`), `copies`; with `?look=1` also `fresh` and `has` (`conversations`, `brain_commits`), for which the agent is read |
| `POST /api/v2/people/{username}/imports` | The file as the body (`application/octet-stream`): 201 `{upload: {id, bytes, sent}}`. 400 not an exported agent, 409 no agent or busy, 413 too large, 429 too many |
| `POST …/imports/{id}/open` `{passphrase}` | `from` (`username`, `display_name`, `agent_display_name`, `logos`, `agent_image`, `created`, `exported_by`), `bytes`, `parts` (`name`, `what`, `bytes`, `how` replace or add, `does`, `can`, `why_not`, `credential`), `fresh`, `has`, `needs_replace`, `keep_days`. 400 `wrong_passphrase`, `damaged`, `unknown_format`; 409 `newer`; 404 `no_file` |
| `POST …/imports/{id}/apply` `{passphrase, parts: [...], replace}` | Starts it: 202. 409 `needs_replace` (an agent with things of its own, without `replace: true`), `part` (a part that cannot come in here), `no_parts`, `busy`. The job's `result`: `parts` (`name`, `what`, `how`, `result` in words), `copy` (`id`, `made`, `delete_after`, `bytes`), `notes` |
| `DELETE …/imports/{id}` | Forgets the file that was sent |
| `POST …/imports/copies/{copy}/restore` | Puts the agent's two volumes back as a copy has them (a job). What is there now is copied first. 404 no such copy of theirs, 409 `busy` |
| `DELETE …/imports/copies/{copy}` | Deletes that copy now. 404 no such copy of theirs, 409 `busy` |

Sending is limited to 6 an hour, opening to 30 (each is a guess at a passphrase), starting to 6. Started, done, failed
and put back are written to the audit log (`agent_import_started` with the parts and whether it may replace,
`agent_import_done`, `agent_import_failed`, `agent_import_put_back_*`; a copy deleted by hand:
`agent_import_copy_deleted`), and show in People › Admin actions.

### Putting the agent back by hand

The endpoint above does it. By hand, as whoever runs Logos, with the agent down:

```sh
scripts/logos-agent down <agent>
cd ~/.logos/people/import-copies/<username>/<id>        # meta.json says when it was made, and why
docker run --rm -v logos-brain-<agent>:/v -v "$PWD":/c:ro alpine:3 sh -c \
  'find /v -mindepth 1 -maxdepth 1 -exec rm -rf {} + && tar -C /v -xzf /c/brain.tar.gz'
docker run --rm -v logos-home-<agent>:/v -v "$PWD":/c:ro alpine:3 sh -c \
  'find /v -mindepth 1 -maxdepth 1 -exec rm -rf {} + && tar -C /v -xf /c/home.tar'
scripts/logos-agent up <agent>
```

Only the brain, without the copy: it is still in its own history. In the brain's folder,
`git reset --hard before-import-<date>-<time>`.

What was added to their calendars, lists and mailboxes is not taken out by either: nothing there was written over,
and each is removed where it is shown (the Calendar, Lists and Email screens).

### Checked against a running agent (10 Dec)

One trial on a development machine: two made-up people added as People › Add a person adds them, the first one's
agent given a brain with history, memories, a skill, two vault files, two events, two lists, two scheduled jobs and
a few conversations (written into its files, not said to it), exported, and brought into the second one's agent.
The unit tests still run the helper containers' scripts on folders that stand in for the volumes
(`tests/unit/test_agent_import.py`).

Seen to work:

- every part arrives, owned as the agent's own files are (the brain, memories, skills and vault by the agent's user,
  the events and lists by their services' user). What comes in is owner-only (0600, folders 0700) where the agent's
  own files are 0644 and 0755; the agent reads and writes them all the same;
- the agent starts with the `state.db` and the `cron/jobs.json` it was given, connects to its chat and stays up; a
  job that spoke in a chat of the other Logos speaks in this agent's home room after the start;
- the calendar server shows the events at once, to the agent's calendar tools too: nothing is reloaded;
- a second import is refused without `replace`, conversations are refused into an agent that has some, and what was
  not yet committed in the brain is in the `before-import-…` branch;
- a part that fails puts everything back: the two volumes file for file (but what the agent itself writes at each
  start: its logs, its jobs file, its `.env`), the event that had been added taken out again;
- the copy put back later gives the agent it was, file for file in the same way;
- a wrong passphrase, a file cut short, a file with one bit changed (found on opening, or, in a large file, while
  the parts are read: the agent is started again and nothing was copied or changed).

Not looked at yet: a mailbox and a voice profile brought in; an imported calendar on a phone; the name of the agent
(the trial's two agents were on one Logos, so the name was taken); conversations hermes itself recorded from a real
chat (the trial's rows were written by hand in its schema), and hermes's other tables that go with them; a scheduled
job whose time passed while the file travelled (hermes may run it at the start); an agent of many GB.

## Possible later

- Export-and-remove.
- Bringing in for someone else from their page in People (the endpoints allow it; only Settings has the row).
- The copies kept, for someone else, from their page in People (`copiesRow(state, { username, name })` is ready
  for it; only Settings has the row).
- argon2id in place of scrypt (a new `kdf` value; the format has room).
- Choosing parts when exporting (today: when importing).
