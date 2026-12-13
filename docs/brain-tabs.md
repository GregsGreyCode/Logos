# Brain: tabs, two panes and delete (13 Dec 2026, phases 1 and 2)

On a desktop and a tablet (600 px and wider) the pages open in the Brain are tabs over the page column. A phone shows one
page at a time, as before.

## Tabs

- **One rule:** from the page list (a row, a search result, Pinned, Recent, "Changed this week", New page) a page opens in
  a new tab; inside a page (a `[[link]]`, a relative `.md` link, a backlink) it opens in the same tab, with a ‹ and
  Alt+← to go back. Ctrl/⌘-click or middle-click opens a tab behind. A page already open is brought to the front.
  A tab being edited is never navigated away: a link in its preview opens a new tab.
- **Close:** × on the tab, middle-click, or Delete on a focused tab. Closing the one in front brings its right
  neighbour (else the left) to the front; closing the last shows "Changed this week".
- **Eight at most.** The ninth closes the tab used longest ago that is not being edited.
- **Kept with the login** (`ui_prefs.brain_tabs`, `PUT /api/v2/agents/{name}/brain/tabs`, also in the answer of
  `GET …/brain/shelf`), and on the device (`logos.brain.tabs.<agent>`) for the first draw. The address
  (`#/brain/<agent>/<page>.md`) always names the tab in front; it is changed with `history.replaceState`, so no screen is
  drawn again and an editor stays open.
- **Each tab keeps its page** (place on the page, folds, an editor with its typed words) while another is in front. A
  tab being edited shows ✎ and the address ends in `?edit`.
- **The page list folds** to a 52 px strip (search, New page, ›); remembered on the device (`logos.brain.nav`).

## Delete

- The page's ⋯ has History and Delete. Not deletable: the key pages (`README.md`, `about-me.md`, `sharing.md`,
  `lists.md`) and notes under `files/` (they belong to a Vault file); the item is off, with the reason beside it. No folder
  delete: a folder goes when its last page does (a key folder stays).
- Who: whoever may save the page (the agent's person; any member for the household agent). No exception for admins.
- The confirmation says how many pages link to it (only when some do) and that it can be restored for 30 days. If
  another person has it open in the editor (their note in `.logos-editing/` is newer than 3 minutes) the answer is 409
  `being_edited` and the person is asked again ("Delete anyway": `force=1`).
- After it: the tab closes, a message with Undo for 10 seconds, and the page is in **Deleted** at the foot of the page
  list for 30 days, each with when, by whom and Restore. A tab of a deleted page (another device's tabs, an old link)
  shows its last version, greyed, with Restore.
- **Stored in the brain's own git history**, nothing else: the delete commits the page as it is (it may hold changes of
  the agent not yet committed) and then removes it, under the person's name ("Deleted in Logos by …"). Restore writes it
  back from the commit before the delete ("Restored in Logos by …"). Pages the agent deleted itself are listed too (once
  its hourly commit ran). After 30 days a page drops off the list and stays in the history. A brain with no history
  refuses a delete.
- Endpoints (all through `_agent_or_404`, CSRF, audit rows `brain_page_delete` / `brain_page_restore`):
  `DELETE …/brain/page?path=…[&force=1]` (400 `key_page` / `vault_note` / `no_history`, 404, 409 `being_edited`, 503 `busy`),
  `GET …/brain/deleted`, `POST …/brain/restore {path, rev}` (404 when `rev` is not a deletion of `path`, 409 `exists`).
- The agent's page index is rebuilt a few seconds after a delete or a restore. The agent is not told otherwise.

## Two panes side by side (phase 2)

From 1100 px wide the page column can hold two panes, each with its own tab strip, each reading or editing on its own.

- **Open beside:** the page's ⋯ › Open beside, Ctrl/⌘+\ for the tab in front, or drag a tab onto the right half (a dashed
  area shows while dragging). The tab **moves** to the new right pane; a page is open once at most, in one pane, so one
  editor per page. With two panes the same item reads "Move to the other side"; dragging a tab onto the other pane's strip
  (or its page) does the same, and onto its own strip puts it in a new place. A lone tab cannot go beside (the item is off,
  with the reason).
- **Focus:** a click or Tab into a pane focuses it (accent line under its strip). The address is the focused pane's page
  (`history.replaceState`, no `?beside=`); the "ask the agent" box and tree rows follow it; a link opens in the pane it is in.
- **Close:** the last tab closed in a pane removes it; the page list comes back.
- **Page list:** when two panes would each be under 460 px the page list folds by itself; › brings it back (the panes
  shrink), ‹ folds it again.
- **Under 1100 px** the two strips join in one (left pane's tabs, then the right's) and split again when the window widens.
  Dragging and Open beside are off there. A phone has no panes.
- **Narrow pane editor:** a pane under 820 px wide (a container query on the pane) edits with Write | Preview, as a phone
  does; a wide one keeps the preview beside the text.
- **Kept** in the same `brain_tabs` pref: `panes` of two lists, `active` and `focus`; nothing new in the backend.
- Each pane scrolls on its own (side by side).
