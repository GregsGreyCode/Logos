# Set-up

One walk through what a person chooses for themselves in Logos (9-10 Dec 2026). A new person gets it as their first
screen; anyone can go through it again from Settings. It began as two things made the same day, a full-screen first run
and a walkthrough of the Settings pages with a bar; they are one thing now, with one list of steps.

Code: `gateway/ui/setup-tour.js` (the steps, where someone is, the bar), `gateway/ui/onboarding.js` and
`onboarding.css` (the set-up's own full-screen pages), `gateway/ui/app.js` (when it opens),
`gateway/dashboard_api.py` (`start_onboarding`, the prefs `onboarded` and `onboard_step`).
Tests: `tests/ui/checks/onboarding.mjs` (the whole run), `tests/ui/checks/setup_tour.mjs` (the bar),
`tests/unit/test_home.py`, `tests/unit/test_people.py`.

## The steps

One count for all of them ("Step 4 of 13"). A step this person has no use for is left out and the count follows.

| Step | Kind | What it holds | Left out when |
|---|---|---|---|
| Welcome | own page | Your name; your agent's name and colour, its mark following both | never |
| Chats on this device | own page | The chat password, then the recovery key: the form of Settings › Chats & devices | no chat account, or this device is already connected |
| Your agent as a file | own page | First run: bringing an agent in (not built yet, see below). Run again: Export, the control of Settings › Your account | first run: always, until import exists. Run again: no agent to export |
| Appearance, Layout, Notifications, Your account, Sign-in, Email, Spotify, Calendar, Your voice, Speaker | Settings page | The real page, with the bar | the person cannot open that page |
| You're set | own page | Where Settings is, the chat with your agent, Open Home | never |

- **Own page** (`#/setup/<id>`): the whole screen, no top bar, menu or bottom bar (`html.in-setup`). Back and Next at
  the foot; "Skip for now" at the top. Its rows are the Settings pages' own (the same functions, the same endpoints).
- **Settings page** (`#/settings/<id>`): the page as it always is, with a bar that says the step and has Back, Next and
  "Skip for now". Nothing is asked twice and nothing is a copy; each choice is saved by its row, as always. Leaving
  Settings does not end the walk: the bar stays, with "Back to this step".
- After the last Settings page, Next opens "You're set".

### While the agent is being made

A new person's agent takes a minute or two after the invitation. Until it exists, Welcome shows the Logos tree, faint,
filling in from the ground up, with "Getting your agent ready"; their own name can be set meanwhile. Logos is asked
every four seconds; when the agent is there the tree gives way to its mark in its colour and its Name and Colour rows
appear, with no reload. With reduced motion (the device's, or Animations off) nothing moves: the faint tree and the line.

### Bringing an agent in

Import (docs/agent-export.md) is the row of Settings › Your account, shown on a first run where this Logos allows it (`can`).
Until something calls it, a first run has no "Your agent as a file" step. Run again, the step shows Export only.

## When it shows

- **By itself, once, for a new person.** When an invitation is accepted (`POST /auth/invite/accept`,
  [people.md](people.md)), and for the accounts made by the first set-up of a new Logos, the server writes
  `onboarded: "todo"` into their prefs (`dashboard_api.start_onboarding`). The page then opens `#/setup` instead of
  Home. This is the only trigger: nobody is offered it on Home, and nothing is guessed from tips seen or prefs saved.
- **Never by itself for someone who already uses Logos.** They have no `onboarded` pref, or not `"todo"`.
- **Only Home is replaced.** A link to another screen opens that screen, with the bar: "Set-up is not finished ·
  Continue" (✕ puts it away for this visit).
- **It resumes.** For a new person the step is kept with their login (`onboard_step`), so another device, or the next
  day, opens the same step. In one tab the place is also kept in `sessionStorage`, so a reload stays put.
- **It ends** at "You're set" (`onboarded: "done"`) or with Skip for now (`"skipped"`).

One pref says where someone is: `onboarded` with `onboard_step`. The walkthrough's earlier `setup_tour` pref is no
longer read or written.

## Set up again

Settings › Tips › **Set up again** (`#/setup/welcome`), for everyone: the whole thing from Welcome, showing what is
chosen now. "Skip for now" reads "Close" on its own pages and "Leave" on the bar.

**It changes nothing by itself.** Going through with Next alone sends no PUT, POST or DELETE at all: no pref, no step,
nothing to the agent or the account. Only a row the person changes is saved, by that row. Nothing in the set-up makes,
resets or removes an agent or a person; the new-person mark (`start_onboarding`) is written by the server once, when an
account is first used, and never from the page. `tests/ui/checks/onboarding.mjs` walks it end to end and checks this.

## With the first-visit tips

The tips (`gateway/ui/tips.js`) say what a screen does, the first time it opens. The set-up is about what a person
chooses. No tip shows while the bar is up or on the set-up's own pages, and "What's new" waits until it is left.

## How it is built

- `setup-tour.js` holds `STEPS` (own pages marked `page: true`), the run for this tab (`begin`, `mark`, `go`, `end`,
  `where`) and the bar (`draw`). `settings.js` tells it which Settings pages this person can open (`use`).
- `onboarding.js` draws the own pages and works out which of them this person has; it starts the run.
- Each step is an address, so the phone's Back goes one step back.
- The own pages use the look's colours, radii and fonts. The step's heading takes the focus and is read out; the
  indicator is a `progressbar`. The fade between steps is off with reduced motion or Animations off.
- Words follow [ui-text.md](ui-text.md).
