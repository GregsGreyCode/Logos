# Daily changes

What changed in the homelab and in Logos, posted by the household agent in the household
group chat.

The two repositories it reads are fixed in `gateway/web_host.py` (`REPOS`: the keys `logos` and `homelab`, each
with its GitHub repository, such as `example/homelab`, and branch).

| Job (household agent) | When | What |
| --- | --- | --- |
| `changes-daily` | 16:00 daily | one post: Logos commits and merged PRs on its branch (each marked live or not yet; direct commits included) and the homelab repository's commits + merged (Renovate) PRs, last 24 hours |
| `changes-week` | 16:10 Sunday | the week's roll-up of both, as one post |
| `changes-check` | 16:20 daily | no model: the plain list for any post above that did not go out |

- **Facts by code, words by the model.** `infra/agent-jobs/changes_facts.py` (installed as
  `changes_daily.py` and `changes_week.py`; its file name says how many days) asks the web reader's
  `GET /changes/<repo>/<days>` for both repositories and puts the lists into the prompt (`changes_summary.md`). Nothing changed in either: it prints
  `{"wakeAgent": false}`, so the model is not woken and nothing is sent.
- **The model writes** one message: a bold heading ("What changed today"), then exactly two sections,
  "Logos" and "Homelab", with short bullets grouped by theme, in plain words (no repository names,
  PR numbers or "Renovate"; app updates are gathered into one bullet). See [messages.md](messages.md). The household agent's history stays on the Logos machine and the local model server.
- **Model server off:** the job fails, and `changes-check` posts the plain list at 16:20, with the titles cleaned up
  (`clean_title`: "chore(deps): update jellyfin docker tag to v10.10.4" -> "Jellyfin updated to 10.10.4").
  A run missed while the machine was off is skipped, never sent late.
- **Settings** (`changes:` in `agents/household.yaml`): `enabled`, and optionally `daily`,
  `week`, `check` (cron times) and `weekly: false`. The daily time and on/off are also set on
  **Routines › What changed** (kept in `~/.logos/routines.json`, which wins over the definition); a
  change there moves `week` (+10 minutes, Sundays) and `check` (+20 minutes) with it, so the daily time
  is 23:39 at the latest.

## Access

The lists come from the web reader ([web-reader.md](web-reader.md)), which holds the GitHub token; no sandbox does.

- **`GET /changes/<repo>/<days>`** on the reader's REST port 8097, `repo` = `logos` or `homelab`, `days` = 1 to 14.
  Logos: the merged PRs and direct commits on its branch, each marked `live`
  (true, false, or null when unknown). The reader reads the commit this machine runs from the
  checkout's `.git` (mounted read-only) and asks GitHub which commits of the branch are not in it.
  Homelab: the commits on its branch plus merged PRs (Renovate), without listing a PR twice. One
  day carries each PR description (cut to 600 characters); longer periods carry titles only.
  Answers are cached for ten minutes.
- **Who.** Only agents with `changes: {enabled: true}` (the household agent) get it, with their own
  token (`LOGOS_CHANGES_TOKEN`) that opens `/changes` and `POST /changelog` (below), and never search or page
  reading (at the reader's MCP port it may only ask the weather, file requests, read the changes and read the
  docs: `mcp_agent` in `gateway/web_service.py`). Their
  `changes` sandbox rule allows only `GET /changes/**` and `POST /changelog`. Web tokens do not open `/changes`.
- **GitHub token:** `~/.config/logos/github-changes-token` on the machine (mode 0600), a
  fine-grained token with read access to Contents and Pull requests of the repositories in `REPOS` only.
  `up` copies it into the reader's volume; it never enters a sandbox.
  Without it `/changes` answers 503 and the rest of the reader works.

## On demand

Any agent of the web reader (each person's own agent and the household agent) has the `recent_changes`
tool: ask "what changed in Logos today?" or "what changed in the homelab this week?" and it
answers in that chat from the same list (1 to 14 days; titles, live marks and short
descriptions). The household agent gets it next to `file_request`, with no search.
Instructions in `souls/_shared/changes.md`.

## Kept for good

The daily post is also kept, so "when did we add vault search?" still has an answer after the
14 days `recent_changes` covers. One section a day (`## Monday 30 November 2026`), newest first,
with the post's text (the Logos and Homelab bullets). Only the daily post: the model's when it went
out, else the plain list `changes-check` sent instead, never both. Weekly roll-ups are not kept
(they repeat the days). Writing a day again replaces its section; it is never added twice.

- **The household brain:** `changelog/YYYY-MM.md`, one file a month, and `topics/changelog.md`
  pointing to them (so the brain index lists it). Any agent that searches the household brain
  finds the day. Written in the sandbox by `changes_check.py` at 16:20.
- **Docmost:** the page "Changelog" (the last 120 days) and, under it, one page a month for older
  days ("Changelog 2026-07"), listed at the bottom of the main page. Written by the web reader,
  which holds the Docmost login (its own Docmost user, `Logos`): `changes-check` hands it the day with
  `POST /changelog` on the REST port (the household agent's changes token only, sandbox rule `changes`; the
  sandbox never has the Docmost login). Set `DOCMOST_CHANGELOG_PAGE` in
  `~/.config/logos/docmost` to choose the page; without it the reader finds or makes "Changelog"
  next to `DOCMOST_BACKLOG_PAGE` (else next to the requests page) and remembers its id in its names
  volume. The reader also adds the page to the docs the agents can read (`search_docs`,
  `read_doc`), so every agent, not only the household one, can look a change up there.
- **A day missed** (the machine was off at 16:20): the next run fills in any day of the last week
  that is not kept yet, from that day's model post if there was one, else the plain list. A day
  the reader could not take is handed to it again the next day.
- Code: `infra/agent-jobs/changelog_book.py` (the sections, the month files, the Docmost pages).

### Filling it from history

```
scripts/logos-changelog backfill --dry-run     # look first
scripts/logos-changelog backfill               # the whole history of both repositories
scripts/logos-changelog backfill --days 60     # or only the last 60 days
```

Run on the Logos machine, after `up`.
It walks each repository's branch (Logos: its first-parent history, back to the first commit)
with the read-only GitHub token, one line per change in the plain wording (`clean_title`), a
merged pull request as one line, other merge commits left out, a day's app updates as one line
("App updates: Jellyfin 10.10.4, Immich 2.3.1"), "(not live yet)" only where the machine can tell.
Days are cut in the household agent's time zone. Days the daily post already kept are left alone
(`--replace` to overwrite). It prints its progress, waits out GitHub's rate limit, and keeps the
GitHub pages it read in `~/.cache/logos/changelog-backfill/<today>/`, so a run that stopped starts
again cheaply. Re-running is safe.
