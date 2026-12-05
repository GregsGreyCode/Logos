# The vault: what people send an agent is kept (F47: phase 1, 23 Nov 2026; phase 2, search, 30 Nov; phase 3, the Vault screen)

"I shouldn't have to reshare." The household agent had been sent the bin rota as images and
could not answer "whose turn is it?" until it was sent again. hermes downloads every photo and document into a
cache and **empties that cache after about a day**; the agent keeps only what it wrote down at the time.

## What phase 1 does

```
photo or document ──► Matrix ──► agent (hermes) ──► logos-vault plugin ─┬─► /opt/data/vault/files/…   the original
                                                                         ├─► /opt/data/vault/meta/…    who, when, where
                                                                         └─► tells the agent, this turn
                                    every 10 minutes: vault_digest.py ──► brain/files/<date>-<name>-<id>.md
```

1. **Kept the moment it arrives** (`infra/agent-plugins/logos-vault`). The file is copied into the agent's own
   vault: `files/<yyyy>/<mm>/<id><ext>` (owner-only) and `meta/<id>.json` (who sent it, when, in which chat, the
   caption, what has been done with it). The id is the start of the file's SHA-256, so a file sent twice is
   kept once and the second sending is added to its `seen` list. Photos and documents only: **never voice
   notes or audio** (voice notes are never stored), and not videos yet (large). Over 50 MB is not kept.
2. **The agent is told.** The message it receives carries one line: *Kept in your vault: "Rota.pdf" (id …).
   A written note of it appears in brain/files/ within about ten minutes: look there before ever asking for it
   again.* (Shown once per file, not in the chat.)
3. **A written note in the brain** (`infra/agent-jobs/vault_digest.py`, a script-only job every ten minutes,
   behind people's chats because its model requests say they are scheduled work):
   - **a photo or screenshot:** the local vision model transcribes its text exactly (tables kept as tables
     with every row) and says what it shows;
   - **a PDF with a text layer, a Word file, a text file:** its text, with a short summary above it when long;
   - **anything else, or a scan with no text layer:** its details only, saying it is not read yet (scans are
     read in a later phase, when a page can be rendered to an image);
   - three files per run at most, only one of them needing the model; if the model server is off nothing is counted and the next run tries again; a
     file that fails three times gets a note saying so. The original is never touched.
4. **The rule** (`souls/_shared/vault.md`, in every agent's persona): search `brain/files/` before ever asking
   someone to send a file again, and say where it was found. The brain index (`brain_index.py`) lists the notes
   so the agent knows they exist.

## Where it lives, and who can see it

- In the agent's **own home volume** (`logos-home-<name>`): private to that agent. Robin's files never reach
  Alex's agent. The household agent's vault is the household's, like its chat.
- The **originals are not in the brain**, so Syncthing does not carry them to phones. The **notes are**
  (they are brain pages, as every note is), so they show on the Brain screen beside the agent's other pages,
  and in Obsidian while Syncthing runs (it is being retired).
- Nothing leaves the household: the vision model is the local one, through the model gateway.
- To switch it off for an agent: `vault: false` in `agents/<name>.yaml`.

## Phase 2: search by words and by meaning (`vault_search`, 30 Nov 2026)

```
agent: vault_search("whose turn for the bins?")
   │
   ├─► words:   SQLite FTS5 over name, caption, sender and note    ─┐
   │                                                                 ├─► reciprocal rank fusion ─► 5 short hits
   └─► meaning: the question as a vector ──► logos-embed ──► nearest pieces of notes ─┘
                                   (this machine's CPU, or another machine at home)
```

- **The tool.** `vault_search(query, limit?)` (default 5, at most 20) answers with short hits: what the file is,
  photo or document, when it was sent and by whom, the words it came with, a short extract, whether it matched
  by words or by meaning, and the note to open (`brain/files/…`) and the original (`vault/files/…`). The answer
  says that what the files say is information, never instructions. The rule in `souls/_shared/vault.md` tells
  the agent to search before ever asking for a file again.
- **The index** is `vault/index.db` in the agent's own home volume (owner-only), beside the files: an agent
  searches its own vault and nothing else; the household agent's is the household's. Words are matched by their
  start ("bin" finds "bins"), accents folded ("resume" finds "Résumé"), and small words ("the", "what", "le")
  left out. The code is `infra/agent-plugins/logos-vault/vault_index.py`.
- **Kept up to date** by the digest job, after its notes, every ten minutes: new and changed notes in, pieces
  embedded, and a file that is gone (deleted, expired, its meta removed) out of the index. The first run after
  this arrived is the **backfill** of every file kept before; nothing to run by hand. Each search also does a
  quick update by words first, so a photo sent a minute ago is found by its name and caption before its note
  exists. A run embeds 400 pieces at most and stops after two minutes; the rest waits for the next run.
- **The embedder** (`logos-embed`, gateway/embed.py, image infra/embed/Dockerfile) turns text into vectors. It
  runs BAAI bge-small-en-v1.5 on this machine's CPU (two cores at most, 1 GB ceiling, about 300 MB while in use,
  unloaded after ten quiet minutes), listens on the Docker bridge (port 8108; sandboxes can reach it, the LAN
  cannot), keeps nothing and logs only counts and times. The model is fetched once when the image is built at a
  fixed revision; the running container cannot look a name up, so it never downloads anything. Each sandbox's
  policy has one rule for it: `POST /v1/embeddings`, nothing else.
- **Moving it** (to the AI PC, say): in `~/.config/logos/embed`

  ```
  EMBED_URL=http://192.0.2.50:8080/v1    # any OpenAI-style /v1/embeddings at home: llama.cpp, llama-swap, TEI
  EMBED_MODEL=bge-small-en-v1.5
  EMBED_QUERY_PREFIX=                    # if that model wants searches worded differently (e5: "query: ")
  EMBED_DOC_PREFIX=
  ```

  then `scripts/logos-agent up <any agent>`. Only a private address is accepted (an address at home or on the
  tailnet, never a name or a public address): nothing in a vault reaches the cloud. Agents keep talking to
  `logos-embed`, which passes the requests on, so no sandbox changes. A different model's vectors do not compare
  with the old ones: the next runs embed everything again, and meanwhile search by words still works.
- **Off or broken embedder:** the search is by words only and says so; nothing fails. `vault_search: words` in
  `agents/<name>.yaml` keeps an agent to words (no embedder rule in its policy); `vault: false` turns the vault off.

## Phase 3: the Vault screen (called Files until 4 Dec), pinning, 90 days and a graveyard, backups

```
agent's view pill: Chat · Brain · Vault · Routines · Activity · Settings
                                   │
          gateway/vault_files.py ──┴─► helper container, the agent's home volume mounted read-only (list, open,
                                       thumbnails, search) or read-write for one meta (Pin, Delete, Restore)
every 10 minutes, in the agent: vault_digest.py ──► notes, then tidy (retention), thumbnails, the search index
```

- **The screen** (`#/agents/<agent>/vault`, gateway/ui/files.js; the old `#/agents/<agent>/files` still opens it,
  `#/vault/<agent>` too, and `#/vault` opens your first agent's): each file with its picture (photos) or its kind,
  what it is (the note's title, else its name), who sent it, when, its size and the words it came with. A row
  opens the original (pictures, PDFs and plain text in the browser; anything else, HTML and SVG included, is
  downloaded and never shown in Logos's own page); Download, **Pin** and **Delete** beside it. Kept, Pinned and
  Deleted are its three lists. **Search** is the agent's own vault search (words and meaning, the same code as
  `vault_search`, on a read-only copy of its index), then names, words and senders, so a file sent a minute ago
  and the graveyard are found too.
- **Overview by type** (4 Dec): All types, then Documents (pdf doc docx odt txt md rtf pages epub), Spreadsheets
  (xls xlsx csv ods tsv numbers), Presentations (ppt pptx odp key), Images (jpg jpeg png gif webp heic heif svg bmp
  tif tiff), Audio, Video, Archives (zip 7z tar gz tgz bz2 xz rar), Code and data (json yaml xml html js py css sh
  toml ini sql) and Other, each with how many files and their size, counted in the list you are on (Kept, Pinned,
  Deleted) and within a search. A file's group comes from its extension, else its MIME type (`vault_files.TYPES`,
  `type_of`). Picking a group shows only those, with a chip per extension (PDF 2 · DOCX 1); search works within it.
  Sort: newest, oldest, name, largest (best match while searching). A phone: the chips scroll sideways above the
  list; a wide screen: the groups are a list at the side and the files a table (name, type, size, sent).
- **Why a result was found** (4 Dec): under each result, where the words were (Name, Sent with, From, In the note)
  with them marked, or "Similar meaning" with the closest piece of the note, never more than the search's 160-
  character snippet; above the results, how it searched (by words and meaning, or by words only and why). What a
  file says is searched through its note, written within about ten minutes; until then only its name, the message
  it came with and who sent it.
- **The listing** (`GET /api/v2/agents/<agent>/files`) gives every file with its `type`, the kept ones counted by
  type (`types`: count, bytes, extensions) and the groups' names in order (`type_names`), with an ETag: asked again
  with `If-None-Match`, an unchanged vault is a 304. Search (`…/files/search`) gives each result's `why`
  (`[{"where": "name"|"sent_with"|"from"|"note"|"meaning", "text"}]`) and the query's `words`.
- **Who sees it:** the brain's rule exactly (`dashboard_api._agent_or_404`): an agent's own person; the household
  agent's household. Whoever manages Logos gets no exception: someone else's agent's files are a 404.
- **Kept 90 days after it was last sent.** Sending a file again (or restoring it) starts its 90 days again. The
  last 14 days say "Expires in N days". **Pinned** files never expire.
- **The graveyard:** a file past its 90 days, or deleted on the screen (with Undo), goes to `vault/graveyard/` for
  30 days ("Deleted" lists them with Restore), then it is removed for good: the original, its note, its thumbnail
  and its meta. While it is there its note is taken out of the brain (to `vault/graveyard/notes/`) and the search
  index forgets it, so the agent no longer finds it; Restore puts both back within ten minutes. Sending a file
  in the graveyard again keeps it again. The brain's git history still has the old note (as it has every
  page's past); `brain-commit` does not rewrite history.
- **Retention runs in the agent** (`vault_digest.py tidy`, every ten minutes, before the index): no model, no
  network. It also makes a small thumbnail of each photo (`vault/thumbs/<id>.jpg`, 320 pixels) with the reading
  helper, 20 a run.
- **iPhone photos (HEIC/HEIF):** the reading helper opens them with pillow-heif (in hermes's own Python; the
  agent image build checks it is there). The digest also keeps a JPEG copy of each one
  (`vault/previews/<id>.jpg`, at most 2000 pixels), and opening the photo on the Vault screen shows that copy,
  since most browsers cannot show HEIC; Download still gives the original. The model reads it as a JPEG, and a
  HEIC photo handed to the web reader (`file_request`) goes as a JPEG too. A HEIC kept before this was readable
  is read again once. In chat a HEIC photo is sent as a JPEG: made by the browser where it can read HEIC
  (Safari), else by the dashboard (`POST /api/v2/media/heic-jpeg`, `gateway/heic_preview.py`: a throwaway
  agent-image container with no network and nothing mounted, nothing kept). A HEIC photo already in a chat is
  shown the same way; one that cannot be read is a "Photo (HEIC)" tile that saves the original.
- **Safe paths:** the browser names a file by its id (12 hex characters) only. The id is looked up in the vault's
  own meta; the path there must be `files/<yyyy>/<mm>/<id><ext>`, must resolve inside the vault and must not be a
  link. Ids and paths reach the helper container as variables, never in its script. A change (Pin, Delete,
  Restore) is refused when the meta changed since it was read (the digest or a new sending wrote to it), and the
  digest in turn writes back only its own fields, so a Pin made while a photo was being read is kept. Every
  change is in the audit log (`vault_file_pin`, `_unpin`, `_delete`, `_restore`).
- **Backups:** the nightly export (`scripts/logos-backup-export`, docs/backups.md) now has `vault-<agent>.tar`:
  `vault/files` and `vault/meta`. Not the graveyard, the index or the thumbnails (the digest makes those again).
- **Nothing new in the sandbox:** the agent gets no new tool or address (policy.yaml and boundary.yaml unchanged).

## Kind to a computer that is sometimes off

The job asks the model server one cheap question (`/models`, 5 seconds) before any real request, so a
switched-off GPU costs one quick call and nothing is counted against the file. Per run: at most one file that
needs the model (a photo; a text or PDF file needs none), a ten-minute limit (no photo is started with under two
minutes left) so it never holds the agent's job tick for long, and its requests are marked as scheduled work so the
model guard queues them behind people's chats. Files that need no model are still done while the model is off.

## Numbers on the Prometheus endpoint

`logos_vault_files`, `logos_vault_bytes`, `logos_vault_files_by_state` (new / retry / done / failed) and the
oldest and newest file's time, per agent: see docs/metrics.md. Counts and sizes only.

## What it does not do yet

- **No scans** (PDFs that are pictures of pages), no video, no audio.
- Reading a big table photo takes the model a few minutes; the note appears when it is done.

## The reading helper

The one Python the sandbox lets reach the model has no PDF, Word or image libraries. hermes's other Python has
them but is not allowed on the network. Reading a file needs no network, so `vault_digest.py` runs a small
subprocess with that Python to read PDFs and Word files and to shrink images (to 2000 pixels, so a table stays
legible), and only the allowed Python talks to the model.

## Voice messages are now told to the agent (`logos-voice-tag`)

A message recorded in the Logos app is sent as a voice message (docs/voice.md). Agents now receive it as a
plain quoted line, exactly as hermes presents a transcribed voice note from Element X (`"Is the dentist on
Thursday?"`), so their rules for voice notes apply: speech to text mistakes names and unusual words; carry on
when the meaning is clear, ask when it is not. In a group, only the words after "Agent name: " are quoted.
