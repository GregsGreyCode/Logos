# The first-run setup

A new person's first screen in Logos (9 Dec 2026): a few short steps, one topic each, that set up what Settings holds
for them personally. Before it, a new person landed on Home with everything at its default and never found most of it.

Code: `gateway/ui/onboarding.js` (the steps), `gateway/ui/onboarding.css`, `gateway/ui/app.js` (when it opens, the
card that leads back), `gateway/dashboard_api.py` (`start_onboarding`, the prefs `onboarded` and `onboard_step`).
Tests: `tests/ui/checks/onboarding.mjs`, `tests/unit/test_home.py`, `tests/unit/test_people.py`.

## When it shows

- **By itself, once, for a new person.** When an invitation is accepted (`POST /auth/invite/accept`, [people.md](people.md)),
  and for the accounts made by the first setup of a new Logos, the server writes `onboarded: "todo"` into their prefs
  (`dashboard_api.start_onboarding`). The page then opens `#/setup` instead of Home.
- **Never for someone who already uses Logos.** An account from before has no `onboarded` pref at all, and the page
  only acts on `"todo"`. Nothing is guessed from how few prefs someone has saved.
- **Only Home is replaced.** A link to another screen (a notification, the way back from Spotify) opens that screen,
  with a small card: "Setup is not finished · Continue". The card is on every screen until the setup is finished or
  skipped; ✕ puts it away until Logos is opened again.
- **It resumes.** The step someone is on is kept with their login (`onboard_step`), so closing Logos midway, on any
  device, opens the same step next time. Every choice is saved the moment it is made, so nothing is lost.
- **It ends** at the last step (`onboarded: "done"`) or with **Skip for now** (`"skipped"`), which is on every step
  but the last. Neither can be undone by the page; opening it again is always possible (below).

## Opening it again

Settings › Tips › **Set up again** (`#/setup/welcome`), for everyone. It starts at the first step and shows what is
chosen now. Opened this way "Skip for now" reads "Close", and no step is remembered.

## The steps

Each step is the Settings page's own rows: the same functions draw them in both places and save through the same
endpoints, so there is one implementation of each setting. A step whose feature the person does not have is left out,
and the step counter follows ("Step 2 of 5").

| # | Step | What it holds | Saved through | Left out when |
|---|---|---|---|---|
| 1 | Welcome | Your name; your agent's name and colour, with its mark following both | `PATCH /users/me`, `PUT /api/v2/agents/<name>/settings`, `PUT /api/v2/agents/<name>/colour` | never (the agent rows wait until the agent exists) |
| 2 | Look | The look, light or dark, your two colours | `PUT /api/v2/me/look`, prefs `primary`, `attention` | never |
| 3 | Chat | Your messages (with its preview), Show thinking | prefs `chat_mine`, `thinking` | no agent |
| 4 | Notifications | Alerts on this device (switch, test), what an alert shows | the push sign-up, pref `alerts` | no chat account |
| 5 | Layout | A phone: which hand, the bottom bar. A computer: the sidebar | prefs `hand`, `phone_tabs`, `side_nav` | never |
| 6 | Calendar | Energy budget: the bar, what it counts, the weekly check-in; off: Turn on, with its two questions | prefs `energy_bar`, `energy_bar_shows`, `PUT /api/v2/me/energy` | no calendar |
| 7 | Connect | Email, Spotify: each row says whether it is connected and opens its page in Settings; the main button reads "Later" until something is connected | the pages' own flows | nothing to connect |
| 8 | Done | Where Settings is, the chat with your agent, Open Home | | never |

The agent's name is used at once (no restart), so it is offered in step 1 beside the colour.

Connecting email or Spotify is a walk-through of its own (an app password, a sign-in code, Spotify's own page), so the
step opens the page in Settings and the card "Setup is not finished · Continue" leads back to the same step.

## What is in a step and what stays in Settings

Everything a person sets for themselves, page by page. "Settings" means: not in the setup, found in Settings as before.

| Settings page | Setting | Where | Why |
|---|---|---|---|
| Your account | Name | Step 1 | |
| | Username | Settings | never changes |
| | Password | Settings | just chosen with the invitation; needs a secret |
| | Export your agent | Settings | nothing to export yet |
| | Who can see what | Settings | to read, not to set |
| Appearance | Look, Light or dark | Step 2 | |
| | Primary and glow, Attention | Step 2 | |
| | Your agent's colour | Step 1 | |
| | A shared agent's colour (the household's) | Settings | everyone's, not a first-day choice |
| | Your messages | Step 3 | |
| | Show thinking | Step 3 | |
| | Agent movement, Animations, Agent names on their marks | Settings | the device's reduced motion is already honoured |
| | Chats panel (desktop) | Settings | only makes sense once in a chat |
| Layout | Phone hand | Step 5 (phone) | |
| | Bottom bar | Step 5 (phone) | |
| | Sidebar | Step 5 (computer) | |
| | Phone layout, Arrange Home | Settings | Home's own Edit; nothing to arrange yet |
| | The + button, A place on each page | Settings | set by dragging it on its page |
| Notifications | Phone notifications, Send a test | Step 4 | |
| | What an alert shows | Step 4 | |
| | Pause phone alerts, Your morning starts at | Settings | defaults are right on day one |
| | Where messages appear, When Logos has been updated | Settings | |
| | Each kind: Alert, Quiet or Off (about 25 rows) | Settings | too many for a step; the defaults are sound |
| | Show what's new after updates | Settings | |
| Sign-in | Fingerprint or face, App lock and PIN | Settings | a secret; fingerprint is offered by itself after a password sign-in |
| Email | Connect a mailbox | Step 7 (a link) | |
| | Private senders, Reply drafts, Wait before sending, Calendar events from email | Settings | only once a mailbox is connected |
| Spotify | Connect | Step 7 (a link) | |
| | Speaker for music | Settings | the household's, not one person's |
| Calendar | Energy budget on or off (two questions) | Step 6 | |
| | Weekly check-in | Step 6 | |
| | The rules (outings a week and the rest), what each plan costs | Settings | the two questions set the main ones |
| Calendar's own settings | Energy bar, The bar counts | Step 6 | |
| | Fewer outings during, Days not counted, Event types and colours | Settings (the Calendar's gear) | |
| Chats & devices | Connect this device, recovery key | Settings | needs the chat password and recovery key; step 4 links there when this device is not connected |
| | When I sign out of Logos | Settings | |
| Your voice | Voice print | Settings | a recording at the house speaker |
| Speaker | Voices, the button, private requests | Settings | the household's speaker |
| Household words, Commands and wordings | | Settings | grow with use |
| Tips | First-visit tips, Set up again | Settings | |
| Your agent's page | Name | Step 1 | |
| | Personality, Model, Sub-agents, Name at the speaker, voice note text | Settings | take effect at a restart, or need the speaker |
| Permissions, Sites, Switches, Households, Updates, Metrics, Health, Home connectors | | Settings | admin, or about the agents' safety |

## With the first-visit tips

The tips (`gateway/ui/tips.js`) are about what can be done on a screen, shown the first time that screen opens. The
setup is about what a person chooses. They do not overlap and neither marks the other: after the setup, Home's own tips
show as they always did. No tip is shown on the setup itself, and "What's new" waits until it is left.

## How it is built

- One screen, `#/setup/<step>`; each step is its own address, so the phone's Back goes one step back.
- Full screen: `html.in-setup` hides the top bar, the menu and the bottom bar. On a phone Back and Next stay at the
  foot of the screen; on a computer the steps are a card in the middle whose size does not change.
- It uses the look's own colours, radii and fonts, so it changes with the look chosen in step 2. The step's heading
  takes the focus on each step and is read out; the indicator is a `progressbar` with "Step 2 of 8: Look". The step's
  fade is off with reduced motion or Animations off.
- Words follow [ui-text.md](ui-text.md): labels and one short line, the longer words behind each row's ⓘ.
