# logos-backlog: editing a Docmost backlog page

The manual for `scripts/logos-backlog`. An install may keep its backlog on one Docmost page (its id in
`DOCMOST_BACKLOG_PAGE`). When more than one writer changes that page, **change it only with
`scripts/logos-backlog`**, never by reading the page, editing a copy and putting the whole copy back with
`/api/pages/update` `operation: "replace"`: a replace built on an older read wipes whatever someone else wrote
in between. To restructure the page (a new section or column), use Docmost's editor.

## What it does

Each run makes **one** change (or, with `batch`, one set of changes):

1. reads the page fresh (`/api/pages/info`, markdown);
2. makes the edit in that text, touching only the lines it must (other rows stay byte for byte);
3. reads the page **again** and compares a hash with step 1. If someone else changed it in
   between, it starts over on the new copy (up to 3 tries), then gives up without writing;
4. saves the page as it is now to `~/.logos/backlog-backups/backlog-<time>.md` (the last 50 are kept);
5. writes with `operation: "replace"`, then reads back and warns if the page is not what it wrote
   (someone wrote at the same instant: check with `show`, the backup has the page before the change).

An item is named by any part of its Item cell, case ignored. It must match exactly **one** row (a
whole-cell match wins over partial ones); with no match or several, nothing is written and the
candidates are listed (several: give more of its words; none: look with `show --open`). Exit code 0 = done, 2 = refused (nothing written), 1 = Docmost error.

## Commands

Run on the host with the Docmost login (`~/.config/logos/docmost`: `DOCMOST_URL`, `DOCMOST_EMAIL`,
`DOCMOST_PASSWORD`, `DOCMOST_BACKLOG_PAGE`), from the repo:

```sh
scripts/logos-backlog show                       # the whole page; or --open, --waiting, --done, --parked
scripts/logos-backlog add --area Logos --item "Shared skills library" --status "Not started" \
    --left "Design, then build" --size M         # after the last Logos row; a new area goes at the end
scripts/logos-backlog status "skills library" "In progress: tests left"
scripts/logos-backlog done "skills library" --note "deployed abc1234"   # off Open work, dated row on top of Done recently
scripts/logos-backlog park "energy budget" --why "after households"     # to Parked or dropped, status Parked
scripts/logos-backlog drop "model review" --why "staying on the current model"   # same, status Dropped
scripts/logos-backlog wait-add "Decide the French embedding model"      # a new line in Waiting on …
scripts/logos-backlog wait-done "French embedding"                      # ticks it (--remove takes it out)
scripts/logos-backlog touch "sorted 5 agent requests"                   # the "Last updated" line (today's date added)
```

Every change command takes `--dry-run`: it prints the change as a diff and writes nothing.

Several changes at once: `batch` reads one command per line from standard input (shell quoting,
`#` comments, blank lines skipped) and applies them all in one read-check-write with one login. If
any line fails (no match, two matches, a bad line), none of them is written. `--dry-run` goes on
`batch` itself.

```sh
scripts/logos-backlog batch <<'EOF'
status "energy budget" "In progress"
done "week view" --note "deployed abc1234"
wait-add "Pick the colour"
touch "sorted 3 agent requests"
EOF
```

Docmost limits logins (HTTP 429 "Too Many Requests" after a dozen runs in a row). So the login
cookie is kept in `~/.cache/logos/docmost-session-<tag>` (mode 0600, used for 30 minutes, ignored if
anyone else can read it; a refused session just logs in again), and a 429 is waited out (its
`Retry-After`, else 2, 4, 8, 16 s) before giving up with exit code 1.

## What it expects of the page

Headings (any level) whose words include **Open work** (a table with Area, Item, Status, What is
left, Size), **Waiting** (a checklist or list), **Parked** or **Dropped** (a table or list) and
**Done** (a table or list), plus a line with **Last updated**. Columns are found by their header
names, so their order may change; a moved row keeps what fits the target table's columns (a reason
goes into Why, else into Status). Docmost writes tables with an empty header row, the separator, sometimes
several empty rows, and only then the real header: the header is the first row with anything in it,
and empty rows are skipped and left exactly as they are. Ordinary markdown tables work too. New rows are written
unpadded (`| a | b |`); Docmost re-pads them on its next export.

Code: `scripts/logos-backlog`; tests: `tests/unit/test_logos_backlog.py` (a fake Docmost that edits
the page between the read and the write, the real export's table shape, batch, 429s, the cached
login against a local HTTP stand-in).

## Requests from agents

Where new items come from: the web reader's `file_request` tool ([web-reader.md](web-reader.md)). With kind
`feature` | `issue`, area `logos` | `homelab` | `other`, a title and details, it adds a dated entry at the bottom of
the "Requests from agents" page in Docmost (in the space the reader's login may write to), as the reader's own
Docmost user `Logos`. Whoever keeps the backlog moves each entry on from there; the backlog page itself
(`DOCMOST_BACKLOG_PAGE`) is changed only with `scripts/logos-backlog`.

- An agent files what its person asks it to note and, unasked, an ability it was asked for and does not have (the
  ability only, no names or details).
- One request, one entry: the same title from the same agent again within the hour
  (`SAME_REQUEST`) is not added a second time. Pictures that come with the repeat (a screenshot
  sent just after, or the right id after a wrong one) go under a short "Sent after it" line.
- Every agent of the reader has it. The household agent reaches the reader's MCP port with
  its changes token ([daily-changes.md](daily-changes.md), "Access"), and both the reader and its sandbox rule
  let it call `file_request` but never search.
- Login and page: `~/.config/logos/docmost` on the machine (mode 0600): `DOCMOST_EMAIL`,
  `DOCMOST_PASSWORD`, `DOCMOST_URL`, `DOCMOST_REQUESTS_PAGE`. `up` copies the login into the
  reader's volume; it never enters a sandbox. Without the file the tool is not offered.
- At most 20 requests per agent a day; a request that looks like it holds a key is refused.
  The agents' instructions are in `souls/_shared/requests.md`.
- Screenshots: `files` takes the vault ids of pictures the person sent, at most 5.
  The reader never reads a vault. The agent's own `logos-vault` plugin (`pre_tool_call`) looks up
  each id in its vault and sends the picture (PNG, JPEG, GIF or WebP, at most 8 MB) to
  `POST /attachment` on the reader's REST port (8097), using the agent's reader token. Sandbox rule `attachments`
  allows that one path, and `LOGOS_ATTACH_URL` holds its address. The plugin then swaps each id
  for the ref it gets back. The reader keeps a staged picture in memory for 15 minutes, for that
  agent only. Filing uploads it to the Requests page (`/api/files/upload`) and shows it under the
  entry. A picture that cannot go is listed in `not_attached`, and the request is still filed. The entry on the
  page then says so too, in one line above its status ("1 picture sent with this could not be attached", with
  why), so a reader knows a picture was meant.
