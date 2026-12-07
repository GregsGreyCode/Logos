# Exporting an agent

Someone's agent as one file they can take to another Logos (7 Dec): what it knows, what was sent to it, and what is
the person's own. For someone who moves out, or who is in two households and wants their agent in the other. Removing
someone ([people.md](people.md)) is different: it keeps a copy only this Logos can put back, for 30 days, with the
agent's secrets in it.

This is the first of three steps. **Made so far: the export, and the reader an import will be written on.** Not yet:
importing a file, and "export and remove" in one step.

Code: `gateway/agent_export.py` (the file, the copy, the reader), `gateway/agent_export_api.py` (the endpoints),
`gateway/ui/agent-export.js` (the sheet). Tests: `tests/unit/test_agent_export.py`,
`tests/gateway/test_agent_export_api.py`, `tests/ui/checks/agent_export.mjs`.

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
   {"format": 1, "logos": "1.0.20", "agent_image": "nousresearch/hermes-agent:v0.23.1",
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
with no `..`, under what the part may hold, none of the names that never travel. An import must unpack through it
(a file may come from anyone), and should refuse a manifest whose `logos` or `agent_image` is newer than its own.

Putting the parts back: `git clone`/`fetch` from the bundle into the brain volume; `gunzip` the database to
`state.db`; untar `agent.tar.gz`, `skills.tar.gz` and `vault.tar` at the top of the home volume (then run the vault's
index job); untar `calendar.tar.gz` into the person's folder on the calendar server and commit; write `lists.json` as
`<person>.json` in the lists volume; `auth_db.set_voice_print`; and, only if asked, the files of `mail.tar` into
their mail folder. The ids inside (`cron/jobs.json` delivery rooms, conversation ids) are this Logos's and need
looking at when the import is written.

## Possible later

- Importing, and export-and-remove.
- argon2id in place of scrypt (a new `kdf` value; the format has room).
- Choosing parts when exporting (today: when importing).
