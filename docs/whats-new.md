# What's new: how it is written, and what people see after an update (4 Dec 2026)

Settings › Logos › **What's new** shows the last year as a calendar (15 Dec 2026): a square a day, a
column a week, darker the more changed that day. Picking a day shows what changed on it, under the
calendar; the page opens on the newest day with changes, and two arrows step to the day with changes
before and after. The calendar is never wider than the page and never scrolls sideways: it shows as many
weeks as fit (about a year on a desktop, about three months on a phone), the newest first, with two arrows
to turn to the weeks before. It comes first on the page, the "After updates" switch and the tips under
it. A busy day opens on its first ten lines with **Show all**; on a wide page the lines are in two columns. The same lines
appear in the morning pop-up after an update and on the page that opens after someone taps **Update**
(below). How it is built and when the pop-up shows: [updates.md](updates.md#whats-new-for-everyone-1-dec-2026).

## Adding entries

Lines are taken, first found first, from:

1. **The hand-written notes**, `gateway/whats_new_notes.md`, for a whole day:

   ```markdown
   ## 2026-12-05

   - Calendar: drag an event to another day to move it
   - The Updates screen shows how long an update took [admin]
   ```

   One `## YYYY-MM-DD` per day, newest first; one `- line` per change. `[admin]` at the end of a
   line: only whoever manages Logos sees it. A day written there replaces that day's commit titles
   (and the household brain's changelog post for it). Changes committed *after* the file was last
   committed still show under the day, in their own words, so add a line for them when you can.
2. **A commit's own line**: put `What's new: <one plain line>` on a line of its own in the commit
   message. `What's new: -` keeps a commit out (a fix nobody would notice); `[admin]` at the end as
   above. Best for any change someone will notice: it is used even when the person updates twice in
   one day.
3. **The household brain's changelog post** for a day that is over (`changelog/YYYY-MM.md`).
4. **The commit title**, cleaned (no story codes, file names or issue numbers). Tests, docs, CI and
   screen checks are always left out, and what only whoever manages Logos sees is left out for
   everyone else.

### Details, for whoever manages Logos

On Settings › What's new (in **New since your last update** and in the day picked on the calendar), whoever manages Logos also
sees a small **Details** button, closed at first, at the end of the line. It opens the technical version: the commit titles
as they were written, each with its short id linking to the commit (on GitHub, built from the repository's own
`origin` remote; `LOGOS_COMMIT_URL=https://…/{sha}` in the gateway's environment for anywhere else; no remote it
knows: titles and ids without links). Nobody else gets them: the server leaves them out of its answer
(`details` in `GET /api/v2/whats-new/history`, one per line or `null`), not only out of the page.

How a line finds its commits:

| The line came from | Its Details |
| --- | --- |
| A commit's `What's new:` line, or its cleaned title | That commit, under the line itself. Several changes joined into one line ("Calendar: a; b", "and 2 more changes"): all of them. |
| The notes file, for a day | One Details for all of that day's note lines, under the last of them: the day's commits up to when the notes were last committed. A change made after that keeps its own line and its own Details. |
| The changelog post for a day | The same: one Details under the post's last line, every commit of that day. |

Nothing to add to the notes file for this: write the plain lines as below, and the day's commits are found by their
dates. A note line cannot point at one commit; when one change needs its own Details, give that commit a
`What's new:` line instead of a note.

### How to write a line

- Plain household words: what someone can now do or will notice, not how it was built. "Email: your
  agent can save a reply as a draft in your own Drafts folder" — not "E3 step 1: drafts via IMAP APPEND".
- Short: one line, under about 150 characters. Start with the place ("Calendar:", "Settings › Email:")
  when that helps.
- No real people's names, places or addresses, no model or library names, no story codes, file
  names or commit ids (the repository is public; `tests/unit/test_whats_new.py` checks the notes for
  file names and ids).

## After an update

Kept per person on each device (the browser's own storage), so each person sees it once per update on
each device they use:

| How the new version arrived | What happens |
| --- | --- |
| **Reload** on "Logos has been updated" | The page starts over on Settings › What's new, with **New since your last update** at the top, highlighted: everything since the version this device ran before. Nothing worth a line: "Small fixes and improvements." **Done** (and the back arrow on a phone) goes back to the screen they were on. |
| **Update now** in Settings › Updates | The same, once the new version runs; Done goes back to Updates. |
| By itself: coming back after a minute away, the "reload by itself" choice, the app opened again later | No page: a small card **Logos was updated · See what's new** in the page's message corner for 30 seconds, which opens the same page. |

Opening it marks that version seen for the person (`POST /api/v2/whats-new/seen`), so the morning pop-up
does not repeat it. The page asks `GET /api/v2/whats-new/history?since=<version before>`, which adds
`fresh` (what is new since then, not capped) and `since_known`; the calendar sits under it with no day
picked yet.

In the browser: `gateway/ui/whats-new.js` (`noteUpdate` before each reload for a newer version,
`afterLoad` on start, `updatedToast`, the page), `gateway/ui/app.js` (the update bar, Update now's
events from `gateway/ui/updates.js`). Screen check: `tests/ui/checks/whats_new_after_update.mjs`.
