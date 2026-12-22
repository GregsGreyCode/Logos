# Set-up

One walk through what a person chooses for themselves in Logos. A new person gets it as their first
screen; anyone can go through it again from Settings. It has one list of steps.

Code: `gateway/ui/setup-tour.js` (the steps, where someone is, the bar), `gateway/ui/onboarding.js` and
`onboarding.css` (the set-up's own full-screen pages), `gateway/ui/app.js` (when it opens),
`gateway/dashboard_api.py` (`start_onboarding`, the prefs `onboarded` and `onboard_step`).
Tests: `tests/ui/checks/onboarding.mjs` (the whole run), `tests/ui/checks/setup_tour.mjs` (the list and the bar),
`tests/unit/test_home.py`, `tests/unit/test_people.py`.

## The steps

One count for all of them ("Step 3 of 5"). A step this person has no use for is left out and the count follows.

| Step | What it holds | Left out when |
|---|---|---|
| Welcome | Your name; your agent's name and colour, its mark following both | never |
| Chats on this device | The chat password, then the recovery key: the form of Settings › Chats & devices | no chat account, or this device is already connected |
| The AI computer | For whoever manages Logos, on a first run, while no model answers: what the computer Logos is on has and the model that would fit it, with Use this computer ([model-pc.md](model-pc.md#the-computer-logos-is-on)); the one line to paste into PowerShell on the PC, the PC appearing, the model's download, then one real question asked of the model with its answer and its speed (`gateway/ui/setup-model.js`, `POST /api/v2/models/pc/try`) | not whoever manages Logos; a model already answers; the set-up is run again |
| Welcome: Have an agent already? | First run only: bringing an agent in, before the agent's own rows. Taking one out is Settings › Your account, never the set-up | this Logos does not allow it, or the set-up is run again |
| Make it yours | The look and this phone's notifications, chosen in place; the house speaker as a card; the other Settings pages behind "More to set up" | the person can open none of them |
| You're set | Where Settings is, the chat with your agent, Open Home | never |

- Every step is a page of its own (`#/setup/<id>`): the whole screen, no top bar, menu or bottom bar
  (`html.in-setup`). Back and Next at the foot; "Skip for now" at the top. Its rows are the Settings pages' own.
- **Make it yours** is one step with three things: two choices made in place with one tap each (the look, and
  this phone's notifications: the controls of Settings › Appearance and › Notifications themselves), the house speaker
  as a card, and "More to set up", folded, with the other pages (`CHOICES` in `setup-tour.js`: Appearance, Layout,
  Notifications, Sign-in, Email, Spotify, Calendar). Next goes on whether or not anything was touched. A row opens the
  real Settings page, with a bar that says where the set-up is and has "Back to set-up" and "Skip for now". The bar
  stays if another screen is opened. A page the person cannot open has no row.
- **House speaker** is one card ("Talk to your agent out loud"), in place of Your voice and Speaker. It opens the guide at Settings › Speaker › Guide
  (`gateway/ui/speaker-guide.js`): what to buy, the steps to put it together, then the way on to Your voice and
  Speaker. Settings › Speaker links to the same guide while the speaker voices are off. The steps in full are in
  [speaker.md](speaker.md).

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

One pref says where someone is: `onboarded` with `onboard_step`.

## Set up again

Settings › What's new › Tips › **Set up again** (`#/setup/welcome`), for everyone: the whole thing from Welcome, showing what is
chosen now. "Skip for now" reads "Close" on its pages and "Leave" on the bar.

**It changes nothing by itself.** Going through with Next alone sends no PUT, POST or DELETE at all: no pref, no step,
nothing to the agent or the account. Only a row the person changes is saved, by that row. Nothing in the set-up makes,
resets or removes an agent or a person; the new-person mark (`start_onboarding`) is written by the server once, when an
account is first used, and never from the page. `tests/ui/checks/onboarding.mjs` walks it end to end and checks this.

## Chats on this device, for someone who already uses Logos

Where a device is not connected to the chats, the places that need it lead to the same step instead of the bare form:
the connect card on an agent's chat ("Connect this device") and Settings › Notifications › This phone open
`#/setup/chats?back=<address>`. That is the one step alone, with no count, and no other step of the set-up begins; it
returns to the address it was opened from once the device is connected, or with Later or Close; on a device that is
connected already it returns at once. It writes nothing, and
`onboarded` keeps its meaning: the set-up never opens by itself for someone who already uses Logos. A person with no chat
account, a new person whose set-up is `"todo"`, or a run already going in the tab, gets the usual behaviour. On plain http to another address, where connecting
is impossible, the page says "Chat encryption needs HTTPS or localhost".

## With the first-visit tips

The tips (`gateway/ui/tips.js`) say what a screen does, the first time it opens. The set-up is about what a person
chooses. No tip shows while the bar is up or on the set-up's own pages, and "What's new" waits until it is left.

Tips wait for what they describe, and waiting never marks a set as seen, so they show on the first visit after:

- **The set-up.** None while `onboarded` is `"todo"`, whether or not the bar is put away.
- **An agent.** None while `/api/v2/agents` lists no agent for the person. A household's agent counts.
- **This device's chat.** The sets about talking to an agent (`chat: true` in `SETS`: Home's own set, the Agents list, an
  agent's chat, a group) wait while the person has a chat account and `mx.saved()` is false (what the chat's connect
  card also goes by; on plain http the chat shows its HTTPS notice and the tips wait all the same). While a screen's own
  set waits, that screen's other sets wait with it. Screens with no such set (Calendar, Lists) show theirs.

## How it is built

- `setup-tour.js` holds `STEPS`, the list of "Make it yours" (`CHOICES`), the run for this tab (`begin`, `mark`, `go`, `end`,
  `where`) and the bar (`draw`). `settings.js` tells it which Settings pages this person can open (`use`).
- `onboarding.js` draws the pages and works out which of them this person has; it starts the run.
- Each step is an address, so the phone's Back goes one step back.
- The own pages use the look's colours, radii and fonts. The step's heading takes the focus and is read out; the
  indicator is a `progressbar`. The fade between steps is off with Animations off.
- Words follow [ui-text.md](ui-text.md).
