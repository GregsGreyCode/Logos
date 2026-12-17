# Words on screen

How explanatory text is written in the dashboard (`gateway/ui/`). Decided 7 Dec 2026.

## Why

Pages had grown paragraphs of grey text that read like notes to whoever wrote the code: which file a
setting lives in, which component did what, what changed since last week. People using Logos do not
need them, and they hide the few lines that matter (what will be lost, who can see something). The
rule is: short words in view, longer ones one tap away, internals in `docs/` and code comments.

## The four buckets

Every explanatory string goes in one of these.

**1. Remove.**

- Text that describes what the person can already see ("Tap Add to add a phrase", "The card above
  shows…", "Below are…").
- Text that repeats the heading or the button.
- Internals: file names and paths, component names, routes, flags, scripts, version history ("since
  4 Dec"), how it is built. They belong in `docs/` and code comments.
- Second and third sentences most people never need: drop them, or move them behind ⓘ.

**2. Keep in view.** At most one short sentence each, never folded away:

- what will be lost or cannot be undone ("A reply in progress is lost");
- privacy, who can see something, recording, costs;
- why a control is disabled, right next to it;
- errors, and empty states (one sentence and the action).

**3. Behind ⓘ.** Everything else explanatory, with the helpers below.

**4. Keep.** Labels, values, statuses and the one short line under a heading when the heading alone
would be unclear (aim for 70 characters or fewer).

Admin screens whose whole purpose is one system (Models, Model PC) may name what the owner must
recognise and act on, such as llama-swap and its `config.yaml`, but still do not explain internals in
paragraphs.

## Which helper

All in `gateway/ui/setting.js`. Do not add new patterns, classes or helpers for explanations.

| Where | Use |
| --- | --- |
| A settings-style row | `setRow({ title, short, keep, more })`: `short` is the one line, `keep` what must stay in view, `more` goes behind ⓘ (on a wide desktop with a pointer it shows in the side panel) |
| A section that is already drawn | `explain(section, { short, keep, more })` |
| Any other heading, card or sheet | `tip(title, ...lines)` returns `{ btn, more }`: put `btn` right after the heading text and `more` directly under the heading |
| A page's own introduction | `intro({ short, keep, more, title })`, only if the page is not self-explanatory; most pages need none |

## Examples

From the Models, Model PC, Routines and Skills pages (7 Dec 2026):

| Before | After | Bucket |
| --- | --- | --- |
| "llama-swap runs this model with the settings in config.yaml on that PC (window, slots, GPU layers, experts, KV cache). Change them there; the card above shows what is running." and a second paragraph on restarting | "Its settings are in config.yaml on that PC." with the restart rule behind ⓘ | shortened, behind ⓘ |
| "Now: 1 running, 2 waiting (one at a time: the house speaker first, then messages in order, scheduled jobs last)" | "Now: 1 running, 2 waiting · one at a time", the order behind the heading's ⓘ | behind ⓘ |
| "From the model gateway's records (the model guard does not know which agent asked)." | (removed) | internals |
| "The brain stays local: every agent answers with the model on the home server, so nothing is sent anywhere and nothing is spent." | "Every agent answers on the home server: nothing is sent out or spent." | privacy, kept in view, shortened |
| "What <agent> does on its own." above the routines | (removed: the agent bar names the page) | restates the page |
| "Saving restarts the model server: a reply in progress is lost." | (unchanged) | loss, kept in view |
| "No skill store is set up. Whoever manages Logos sets LOGOS_SKILLS_STORE_URL in the dashboard's environment…" | "To set one up, give Logos a store's address: docs/skills.md, “The skill store”." | internals |

## Words that stay off the screen

Never on everyday pages, and only where actionable on the admin Models pages:

`config.yaml`, `~/.config/…` and other paths, `llama-swap`, `hermes`, `Bifrost`, `model guard`,
`model gateway`, `OpenShell`, `sandbox`, `Wyoming`, environment variable names (`LOGOS_*`), script
names (`scripts/…`), API routes, command-line flags.

Say what it means for the household instead: "the AI computer", not "the model server" (except on
the Models pages); "Logos", not the component inside it.

## The guard

`tests/unit/test_ui_text.py` scans every string literal in `gateway/ui/*.js` that could be shown
(it has a space in it, and it is not a class, id, address or selector; comments are skipped) for
the first group of words above. A word an admin page needs goes in its `ALLOWED` list with the
reason. `PENDING` lists pages whose review was still running when the guard was added; delete an
entry once its page is clear.

## Alert rows and facts grids (13 Dec, the Models page)

A problem that needs action is one **alert row** (`alertRow` in `models-ui.js`): a "!" mark, a bold short line, a short rest, an ⓘ holding
the how-to and the action button. It stays in view; its explanation does not. Figures that were a sentence each are a **facts grid** of
label, figure and short note (`fact`), 5 columns wide, 3 below 1100 px, 2 on a phone. A verdict that explains itself (a test result,
"no real difference") is a tag with the sentence behind its ⓘ; a verdict that warns (cannot be judged yet, ruled out) keeps its short
line in view.

## Density (13 Dec)

Rules for how much a screen shows at once, from the density review. They apply to new and changed code; older screens move over
as they are touched.

**Tokens** (`app.css`, `:root`)

- Spacing: `--s-1` 4, `--s-2` 8, `--s-3` 12, `--s-4` 16, `--s-5` 24, `--s-6` 32 px. Between sections `--s-5`; row padding `--s-3`
  (`--s-2` on a phone). No other padding or gap values in new CSS.
- Type: `--t-xs` 12, `--t-sm` 13, `--t-md` 14, `--t-lg` 16, `--t-xl` 24 and `--t-display` 28 (big figures). Literal px font sizes are not used in new CSS.
- One row type: `--row-title` (16 px) over `--row-sub` (13 px). At most two sizes in a row.

**Rules**

- **One secondary line per row.** Drop it when it repeats the title, the colour dot or the section. A line that must stay (a warning,
  privacy) replaces the short line, it does not add to it.
- **Chips are choices you tap** (a filter, a quick reply). Steps, "can change", "Household", "Done" are not chips. Status is a plain
  coloured word, and only when it needs action ("Failed last time"). Mark the exception, not the norm: a lock on what cannot change,
  nothing on what can. At most one badge per row.
- **Section headings are sentence case**, in ink, `--t-md` 600, with no counts ("When I say", not "WHEN I SAY (9)"). No heading over a
  group of one row. (The hud, amber, blueprint and paper looks keep their own caps by design.)
- **One level of card.** Inside a card use dividers. A list of days or rows is one surface with headings, not a card each.
- **One chart open.** A page opens with one chart; the rest, and the comparison tiles, sit behind "More charts and figures" (a
  `foldMore`, remembered on the device). Failures are drawn in red on the same bars.
- **No idle explanations.** The Settings side panel shows only after an ⓘ is pressed, never an idle hint. Legends sit behind ⓘ in
  plain words. An ⓘ goes where the title is unclear, not on every row.
- **Rarer things start folded.** "Always on" kinds are one line with ⓘ; "More kinds" holds the rest. Filters sit behind one Filters
  button on every width.
- **Who sees what.** Token counts, disk and window sizes are for whoever manages Logos only.

## Motion

Two settings decide what moves, and nothing else does. Settings › Agent movement (Full, Calm, Still) governs the agents' circles:
drifting, bouncing, throwing, shaking, gliding and the waking words. Settings › Animations (on or off) governs everything else: slides,
swipes, fades, spinners, loading placeholders and the Agents and Groups panes sliding. A device's own reduce-motion setting (battery
saver, Remove animations) does not change either: with Calm or Full the circles move, with Animations on the screens slide. The
defaults are Calm and Animations on. Only the sign-in page and the first splash, shown before any setting is known, follow the device.
