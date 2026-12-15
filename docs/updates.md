# Updates, and going back (30 Nov 2026)

Settings › Logos › **Updates** (whoever manages Logos). The work is done by `scripts/logos-deploy`;
the screen shows what it would do and starts it as its own job, so it carries on while it restarts
the dashboard.

**Who can update (4 Dec).** Any admin: whoever manages Logos, and a household admin of any household
(the `updates` capability, docs/roles.md). They see what is new and what will restart, press **Update now**,
follow the steps and see how it ended. An update is for the whole of Logos: the agents listed stop answering
for about a minute for everyone, in every household, and the page says so above the button. Who pressed it is
kept with the update ("Started by" under Last update, and on hover in Recent updates; an update run from a
terminal has no name). **Go back**, the **Log** and the text of an error are for whoever manages Logos only
(`updates_back`): a household admin is told an update had problems and who can read why.

## Going back to an earlier version

Under **Recent updates**, an earlier version has a **Go back** button. After an update with problems
there is also **Go back to the previous version** under the status line. Either opens a sheet that
lists the changes it takes off and exactly what restarts (the dashboard, the agent image, each agent),
from the same plan `logos-deploy --plan-json --to <commit>` prints. **Go back** runs
`logos-deploy --yes --to <commit>`.

It lasts until the next **Update now**, which brings the changes back. A lasting undo is still a
revert commit on the branch the machine follows (`main` or `v2`).

## Never past a bigger change

Older code cannot read data that newer code has already changed. So going back is never offered
across a **bigger change**: the button becomes **Can't go back**, with the reason on hover or on a
tap ("Can't go back past a bigger change: a database change in gateway/…"). The server refuses it
too (`POST /api/v2/updates` with `{"to": …}` answers 409), and so does `logos-deploy --to`.

`gateway/rollback_guard.py` decides, from git alone, looking at everything between the two versions.
It is cautious on purpose: a false alarm only hides a button. A bigger change is any of:

| What | How it is seen |
|---|---|
| A commit marked as one | `[major]` or `[no-rollback]` anywhere in the message, `BREAKING` (in capitals), or a Conventional Commits `feat!:` / `fix(x)!:` subject |
| A database or state migration | added lines with `ALTER TABLE`, `DROP TABLE`, `RENAME TO`/`RENAME COLUMN`, `PRAGMA user_version`, `schema_flags`, or a new `def migrate…` / `def _migrate…`; any file under a `migrations/` folder. In a brand-new file only `ALTER TABLE`, renames, `schema_flags` and migrate functions count (a new store that builds its own tables is fine) |
| A stored format's version | a `…_VERSION = n` constant (for example `CONFIG_VERSION`, `SCHEMA_VERSION`; not the MCP `PROTOCOL_VERSION`) or a `"version": n` key changing number, or appearing at 2 or more |
| A new major version | `pyproject.toml`'s major number, or the agent image's hermes (`FROM …:vX.Y` in `infra/agent-image/Dockerfile`; for 0.x the minor number counts) |

Tests, docs and evals are never looked at.

### Marking a change you cannot go back past

If a change alters stored data in a way the checks above would miss (a file moved, a format read
differently, a one-way clean-up), put `[no-rollback]` (or `[major]`) in its commit message:

```
feat(notes)!: keep all notes in one file [no-rollback]
```

When in doubt, mark it.

### At the shell

```shell
scripts/logos-deploy --to previous --dry-run      # the plan, and why not if it is past a bigger change
scripts/logos-deploy --to <commit> --past-major   # go back anyway: only after making sure the data is fine
```

The dashboard never passes `--past-major`.

## What's new, for everyone (1 Dec 2026)

After an update, each person hears what changed from Logos itself, not only from the household agent's
daily post. The first time they open Logos that day, if it was updated since they last looked, a sheet
**What's new in Logos** lists the changes in plain words, by day ("Today", "Yesterday", "Friday 27
November"), at most 12 lines and "and N more". **Got it** closes it and marks that version seen; **See
everything** opens Settings › Logos › **What's new**, a calendar of the last year, for everyone. On a phone it is a
sheet from the bottom, on a desktop a dialog in the middle; it moves as Settings › Animations and the
device's reduced motion say, in each person's own look.

**When it shows.** A person's day starts at their morning (`morning_time`, or `morning_time_weekend` on
Saturday and Sunday, when they set one; else 07:00, the default Settings shows), in their time zone (the browser's, else their own
agent's). The first look of the day decides: something new, and the switch on, shows the sheet; nothing
new counts as the day's look, so an update later that day waits for tomorrow. Never more than once a day.
It waits while a text field has the focus (typing) and while another pop-up, the account panel or
first-visit tips are open. The page asks on opening, on coming back to the screen (at most every five
minutes) and every 15 minutes while it stays open, so an app left open overnight shows it the next
morning. The very first time (nothing seen yet) it notes the running version and shows nothing: no
history dump.

**Switching it off.** Settings › Notifications › *Show what's new after updates* (default on), also at
the foot of Settings › What's new. Kept with the login, like every other option.

**What is remembered.** In `user_settings.ui_prefs`, so it follows the person between devices:
`whats_new_seen` = `{"commit": <last version shown>, "shown": <day it last opened>, "visited": <day of the
last look>}` and `whats_new` = `"on"` / `"off"`.

**Where the lines come from** (`gateway/whats_new.py`):

- the commits between the version seen and the one running: a named merge ("Merge quick home commands:
  lights at once") is one line; a branch merged by its name alone ("Merge ov-energy (1 Dec)") or in git's
  own words gives its commits instead, each dated when it reached `v2`; titles cleaned as the daily list
  (`clean_title`), without story codes, `(file_names)` or `#/routes`; several changes to one thing on one
  day become one line ("Calendar: a; b", or "…, and 3 more changes");
- for a whole day already in the household brain's changelog (`changelog/YYYY-MM.md`, the day's plain-words
  post) and before the running version's day, that post's lines instead (its *Logos* part; *Homelab* only
  for an admin);
- left out: tests, screen checks, docs, CI, fixtures and scrubs (by title, or when every file changed is a
  test or a doc); and for anyone who does not manage Logos, what only an admin sees (Updates, Homelab,
  People, Models, Claude Advisor, Metrics, Households, deploying and the scripts).

| Endpoint | |
| --- | --- |
| `GET /api/v2/whats-new[?tz=Area/City]` | `{show, groups: [{day, label, items}], more, commit, day, enabled, first}` |
| `POST /api/v2/whats-new/shown` | the sheet opened: nothing more today |
| `POST /api/v2/whats-new/seen {commit}` | Got it: that version (else the running one) is seen |
| `GET /api/v2/whats-new/history[?day=YYYY-MM-DD][&since=<commit>]` | For Settings › What's new: `calendar` (`[{day, count}]`, the days with changes in the last `weeks` weeks, `first` to `today`) and `groups`, one day's lines (`day`'s, else the newest day's); with `since`, also `fresh` and `since_known`, and `groups` empty until a day is asked for |

Since 4 Dec, tapping **Reload** on "Logos has been updated" (or **Update now** here) starts over on
Settings › What's new with what is new since the version that device ran, highlighted; an update that
reloads by itself only shows a small "Logos was updated · See what's new" card. Hand-written notes and a
commit's own `What's new:` line give the words: [whats-new.md](whats-new.md).

## While the model test runs

`scripts/logos-deploy` refuses to deploy while the nightly model test is running (the restarts spoiled its
results on 10 and 11 Dec 2026): wait for it, stop it (`systemctl --user stop logos-testing-ground`), or pass
`--during-test`. `--dry-run` only says so.
