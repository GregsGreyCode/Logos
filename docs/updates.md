# Updates, and going back (30 Nov 2026)

Settings › Logos › **Updates** (whoever manages Logos). The work is done by `scripts/logos-deploy`;
the screen shows what it would do and starts it as its own job, so it carries on while it restarts
the dashboard.

## Going back to an earlier version

Under **Recent updates**, an earlier version has a **Go back** button. After an update with problems
there is also **Go back to the previous version** under the status line. Either opens a sheet that
lists the changes it takes off and exactly what restarts (the dashboard, the agent image, each agent),
from the same plan `logos-deploy --plan-json --to <commit>` prints. **Go back** runs
`logos-deploy --yes --to <commit>`.

It lasts until the next **Update now**, which brings the changes back. A lasting undo is still a
revert commit on `v2`.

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
