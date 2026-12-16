# What's new: how it is written, and what people see after an update

Settings › Logos › **What's new** shows the last year as a calendar: a square a day, a
column a week, darker the more changed that day. Picking a day shows what changed on it, under the
calendar; the page opens on the newest day with changes, and two arrows step to the day with changes
before and after. The calendar is never wider than the page and never scrolls sideways: it shows as many
weeks as fit (about a year on a desktop, about three months on a phone), the newest first, with two arrows
to turn to the weeks before. It comes first on the page, the "After updates" switch and the tips under
it. A busy day opens on its first ten lines with **Show all**. The same lines
appear in the morning pop-up after an update ([below](#the-morning-pop-up)) and on the page that opens after
someone taps **Update** ([below](#after-an-update)). Updating itself: [updates.md](updates.md).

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
  agent can save a reply as a draft in your own Drafts folder", not "drafts via IMAP APPEND".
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
| **Reload** on "Logos has been updated" | The page starts over on Settings › What's new, with **New since your last update** under the calendar (above the After updates switch), highlighted: everything since the version this device ran before. Nothing worth a line: "Small fixes and improvements." **Done** (and the back arrow on a phone) goes back to the screen they were on. |
| **Update now** in Settings › Updates | The same, once the new version runs; Done goes back to Updates. |
| By itself: coming back after a minute away, the "reload by itself" choice, the app opened again later | No page: a small card **Logos was updated · See what's new** in the page's message corner for 30 seconds, which opens the same page. |

Opening it marks that version seen for the person (`POST /api/v2/whats-new/seen`), so the morning pop-up
does not repeat it. The page asks `GET /api/v2/whats-new/history?since=<version before>`, which adds
`fresh` (what is new since then, not capped) and `since_known`; the calendar sits above it with no day
picked yet.

In the browser: `gateway/ui/whats-new.js` (`noteUpdate` before each reload for a newer version,
`afterLoad` on start, `updatedToast`, the page), `gateway/ui/app.js` (the update bar, Update now's
events from `gateway/ui/updates.js`). Screen check: `tests/ui/checks/whats_new_after_update.mjs`.

## The morning pop-up

After an update, each person hears what changed from Logos itself, not only from the household agent's
daily post. The first time they open Logos that day, if it was updated since they last looked, a sheet
**What's new in Logos** lists the changes in plain words, by day ("Today", "Yesterday", "Friday 27
November"), at most 12 lines and "and N more". **Got it** closes it and marks that version seen; **See
everything** opens Settings › Logos › **What's new**. On a phone it is a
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

**Switching it off.** Settings › What's new › *Show what's new after updates* (default on), and nowhere else. Kept
with the login, like every other option.

**What is remembered.** In `user_settings.ui_prefs`, so it follows the person between devices:
`whats_new_seen` = `{"commit": <last version shown>, "shown": <day it last opened>, "visited": <day of the
last look>}` and `whats_new` = `"on"` / `"off"`.

## How the lines are built

`gateway/whats_new.py`, for the sources listed under [Adding entries](#adding-entries):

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

## Endpoints

| Endpoint | |
| --- | --- |
| `GET /api/v2/whats-new[?tz=Area/City]` | `{show, groups: [{day, label, items}], more, commit, day, enabled, first}` |
| `POST /api/v2/whats-new/shown` | the sheet opened: nothing more today |
| `POST /api/v2/whats-new/seen {commit}` | Got it: that version (else the running one) is seen |
| `GET /api/v2/whats-new/history[?day=YYYY-MM-DD][&since=<commit>]` | For Settings › What's new: `calendar` (`[{day, count}]`, the days with changes in the last `weeks` weeks, `first` to `today`) and `groups`, one day's lines (`day`'s, else the newest day's); with `since`, also `fresh` and `since_known`, and `groups` empty until a day is asked for; for whoever manages Logos, `details` |
