# The backlog page in Docmost

The Logos backlog lives on one Docmost page ("Logos backlog", its id in `DOCMOST_BACKLOG_PAGE`).
Several Claude sessions keep it up to date at once. **Change it only with `scripts/logos-backlog`**,
never by reading the page, editing a copy and putting the whole copy back with `/api/pages/update`
`operation: "replace"`: a replace built on an older read wipes whatever another session wrote in
between (it happened: Done rows came back as open).

## What it does

Each run makes **one** change (or, with `batch`, one set of changes):

1. reads the page fresh (`/api/pages/info`, markdown);
2. makes the edit in that text, touching only the lines it must (other rows stay byte for byte);
3. reads the page **again** and compares a hash with step 1. If another session changed it in
   between, it starts over on the new copy (up to 3 tries), then gives up without writing;
4. saves the page as it is now to `~/.logos/backlog-backups/backlog-<time>.md` (the last 50 are kept);
5. writes with `operation: "replace"`, then reads back and warns if the page is not what it wrote
   (someone wrote at the same instant: check with `show`, the backup has the page before the change).

An item is named by any part of its Item cell, case ignored. It must match exactly **one** row (a
whole-cell match wins over partial ones); with no match or several, nothing is written and the
candidates are listed. Exit code 0 = done, 2 = refused (nothing written), 1 = Docmost error.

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

## How a session should use it

- Never edit a local copy and replace the page. Several changes: one `batch` (preferred), or one
  command each.
- Do the "Requests from agents" triage as before, then one `batch` with an `add` (or `status` /
  `done`) line per request and a `touch` line at the end.
- If a command says the item matched several rows, give more of its words; if it says none, run
  `show --open` and check: another session may already have moved it.
- If you must restructure the page by hand (new section, new column), do it in Docmost's editor,
  not with a replace.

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
