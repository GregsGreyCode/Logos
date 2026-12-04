# What's new: how it is written, and what people see after an update (4 Dec 2026)

Settings › Logos › **What's new** lists what changed in Logos over the last 30 days, by day. The same
lines appear in the morning pop-up after an update and on the page that opens after someone taps
**Update** (below). How it is built and when the pop-up shows: [updates.md](updates.md#whats-new-for-everyone-1-dec-2026).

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
`fresh` (what is new since then, not capped) and `since_known`, and leaves those lines out of `groups`.

In the browser: `gateway/ui/whats-new.js` (`noteUpdate` before each reload for a newer version,
`afterLoad` on start, `updatedToast`, the page), `gateway/ui/app.js` (the update bar, Update now's
events from `gateway/ui/updates.js`). Screen check: `tests/ui/checks/whats_new_after_update.mjs`.
