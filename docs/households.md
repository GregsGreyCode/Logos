# Households

Several households can share one Logos, each as a household of its own, instead of each running a separate
install. A **household** is a group of people with:

- its own **household agent** (the agent with `role: household`, its own brain, chat room and speaker name);
- its own **shared calendars**: Household, Other, Birthdays, Anniversaries;
- its own **shared lists**;
- **walls**: someone outside a household sees none of its calendars, lists or household agent, and none of theirs is
  shown to it;
- **add-ons**: optional features switched on per household (Home Assistant, Lists, the house speaker and voice, email,
  calendar drafts, Home widgets).

The **Household** page under Manage (`#/people`; below, "One page: Household") lists the households, who is in each,
and their agent. Which household someone is in, and whether they are its admin, are chosen on that person's own page
(docs/roles.md).

Code: `gateway/households.py` (the data model), `gateway/households_api.py` (the endpoints),
`gateway/ui/households.js` (the page). Tests: `tests/unit/test_households.py`, `tests/ui/checks/households.mjs`.

## The data model

One file, `~/.logos/people/households.json` (0600, beside the people added from the dashboard; `LOGOS_PEOPLE_DIR` moves
it with them). It names people, so it is never in the repo.

```json
{"version": 1,
 "households": [{"id": "household", "name": "Household", "agent": "household", "addons": {"house": true, "lists": true}},
                {"id": "rivers", "name": "The Rivers", "agent": null, "addons": {"lists": true, "house": false},
                 "admins": ["sam"]}],
 "people": {"sam": "rivers", "kim": ""}}
```

- **id**: short and fixed. The first household's is always `household`: it keeps the agent called `household` and the
  calendars where they always were (`/household/...` in the calendar server). Another household's agent is called
  `household-<id>` and its calendars live under `/household-<id>/...`. Usernames starting `household-` are refused for
  people, so these never clash.
- **people**: only what an admin chose (`""` is "in no household"). Everyone else is placed by the rule that was there
  before households: **the owners of a household agent belong to that agent's household** (`owners` in
  `agents/household.yaml`, plus the people who joined it from People › Add a person). A choice in the file wins.
- **agent**: the household agent's name, or null ("No household agent yet").
- **admins** (optional): the household's own household admins (docs/roles.md), only people in it; leaving the
  household ends it. Missing (every file from before) is none: whoever manages Logos is every household's admin.
  In the household's chat they (and whoever manages Logos, when in the household) have power level 50, which covers kick and
  invite and whether its agents follow it, but not changing the room or the agent; kept in sync by
  `gateway/household_room_power.py` (docs/matrix-chat.md, "Household admins in the household's chat").
- **addons**: see below. A key that is missing means the default (everything on for the first household; for a new one
  Lists, email, drafts and widgets on, Home Assistant and the speaker off).

A household agent says which household it serves with `household_id: <id>` in its definition (none means the first).

### Migration: an existing install

Nothing to run. With no file, the install is **one household**, the first, made of the household agent's owners: exactly
who saw the household's calendars before. Reading never writes the file; the first change an admin makes in Settings ›
Households writes it from what is in force at that moment. Running that again changes nothing. A file that cannot be read
is not "no file" (7 Dec, below: the walls stand and nothing is written over it).

A new install (12 Dec) writes the file at once: the first-run setup page puts the admin (and its optional second
account) in the first household (`setup_handlers.join_first_household`), since the repository's
`agents/household.yaml` has `owners: []`. The household agent takes them in at its next start (`fit_owners`).

With no file and no household agent at all there are no walls (everyone sees everyone), as before. If an admin makes a
household on such an install, everyone who can sign in at that moment is put in the first household, so nobody loses
anything.

## What each part must respect

| Part | Rule |
|---|---|
| Calendars | People see each other's own calendars only inside one household; a household's agent reads only its people's, in full, never changing them. Household, Other, Birthdays and Anniversaries are per household: each household's people and agent get their own. Phones get `view-` links only inside one household, read only, and a private event is only a busy block there. |
| Household agent | One per household, made by **Set up** on the Household page. Its owners are the household's people; it answers only them in chat. |
| Noticeboard | A person's agent may send a shared change only to its own household's agent; agents of different households do not exchange messages. |
| Brain | The household brain is the household agent's own brain volume, so each household has its own. Lists mirror into that household's brain. |
| Lists | Each household's lists are its own: through Home Assistant when the household has it, else kept by Logos ("prepared"). |
| Voice | The house speaker belongs to one household (the first by default; see "The speaker's household" below): its button page, wake-word tuning and words are that household's, and only its people, its household admins and whoever manages Logos see them. Another household gets a speaker only with the Voice add-on and its own hardware. |
| Home, widgets, notifications, activity | A person sees the household agent and lists of their own household only; widgets are the household's add-on. |
| People admin | People › Add a person asks which household; "join the household agent" means that household's agent. |

The rule is always the same function: `households.homes()` gives `{person: household id}`; two people may see each
other's things only when theirs are equal. A person in no household sees only their own.

## Music

The viewer's own household's card also has **Music plays on** (the speaker its music plays on, see
[music.md](music.md)), once Spotify is added to this Logos.

## Add-ons

Switches for each household on the Household page (with several households: in the shown household's Add-ons group):

| Add-on | What it switches |
|---|---|
| Home Assistant (`house`) | The lights and scenes through the house service, and lists in Home Assistant. |
| Lists (`lists`) | The shared lists. Without Home Assistant they are **prepared**: kept by Logos itself, ready to move into Home Assistant when it is switched on. |
| Speaker and voice (`voice`) | The house speaker and its wake word for this household's agent. |
| Email (`email`) | Its people's agents may read the email they connect. |
| Calendar drafts (`drafts`) | Draft events proposed from email. |
| Home widgets (`widgets`) | The homelab widgets on Home. |

How it is enforced (`households.apply_addons`, run whenever a definition is loaded): what a household's add-ons leave out is
switched off in its agents' loaded definitions (the household agent's, and each of its people's own agents), so every part
that reads definitions follows: Home Assistant off sets `house.enabled: false`; Lists off takes `todo` out of
`house.domains`; the speaker off drops `speaker_name`, `speaker_wake`, `speaker_voice`; email off sets
`mail.enabled: false`; drafts off sets `mail.calendar: false`. The Home widgets (`gateway/widgets.py`) ask
`households_api.person_addon` and show a household without the add-on only each person's own widgets. A switch restarts
the household's running agents (without loading the model) so they take it in. With no file every add-on is on and
nothing changes.

Home Assistant is the first household's alone for now (it is this machine's), and the speaker's add-on is the
household's the speaker belongs to (the first, unless "The speaker's household" below says another): another
household's switches for them cannot be turned on (one already on can be turned off); with several households they
are folded under "Not available here yet", each with its reason.

Without Home Assistant on this machine (no `~/.config/logos/home-assistant`, 12 Dec), the first household's Home
Assistant counts as off wherever add-ons are in force (`households.addons_of` with `env`, `ha_ready`): its switch shows
off and cannot be turned on ("Home Assistant is not set up on this Logos"), its lists are kept by Logos (prepared), its
agents' loaded definitions have `house.enabled: false`, and Home's Lights card says "Home Assistant is not set up." (the
lights answer `no_ha`). What was chosen stays in the file and is in force again once Home Assistant is set up.

**Prepared lists** (`gateway/prepared_lists.py`): a household with Lists but not Home Assistant (every new household, by
default) gets lists kept by Logos in `~/.logos/people/lists/<id>.json` (0600). The Lists screen and Home's Lists card work
on them as on Home Assistant's (shared lists only; no personal lists, which need one's own agent working Home Assistant),
and a copy is written to the household agent's brain as `lists.md`, so it knows them (it cannot change them yet: ask it
to tell a person). Anyone in the household can make, change and delete them on the Lists screen (deleting asks
first, with Undo); nobody outside it sees them. Moving them into Home Assistant later is by hand.

## A household agent for another household

On a household without one, **Set up** (the Household page; **Try again** after a failure) runs in the background and shows
its steps on the household's card (`gateway/household_agents.py`):

1. **Its definition**, `~/.logos/people/agents/household-<id>.yaml` (0600): like `agents/household.yaml` (the household
   soul, `role: household`, `household_id: <id>`, the noticeboard, voice notes, the nightly tidy-up and weekly digest,
   the local model only, copied from the first household's agent), owned by the household's people, chatting only with
   them, and it reads their calendars. Left out: the web, Home Assistant, the house speaker, the homelab's alerts, the daily
   changes post.
2. **The household's chat**: the agent's chat account (`household-<id>-agent`) and an encrypted room named after
   the household, its people invited (they accept in the Logos chat, under Groups). It is the agent's home room. A person
   added later reads it from their invitation on (a chat it makes).
   Its household admins get power level 50 there at once (the agent keeps 100). The chat stays the household's: its name
   follows the household's name and its members follow the household's people (docs/matrix-chat.md, "The household's
   chat"). The first household's agent (set up by hand) has its chat made the same way, by default, when it has chat on and
   no `home_room`; a chat made by hand and set as its `home_room` is kept.
3. **The household agent** is started (`up`, without loading the model). Starting gives it its keys for the
   noticeboard, the voice service and the calendar service, as for any agent.
4. **Its calendars**: the calendar server and service are brought up to date.

Run again, it keeps what is done (the definition, the room). An admin can change the definition by hand and apply it
with `scripts/logos-agent up household-<id>`.

The household agents' owners follow the households (`households.fit_owners`, when a definition is loaded): someone moved
out of a household stops being one of its agent's owners (and its chat stops answering them, where their chat id is
known); someone moved in becomes one. Someone added from the dashboard
goes into the household chosen, and that household's agent takes them.

## Every part follows households

- **Calendars.** Each household has its own Household, Other, Birthdays and Anniversaries: the first under
  `/household/...` as always, another under `/household-<id>/...` (made by the calendar setup when the household has
  someone in it). A person's phone, their Calendar screen and their agent get their own household's four, linked into
  their account under the same names; the household agent gets its own household's. Moved, the links follow; out of
  every household, they have none. The calendars themselves are never deleted.
- **Noticeboard.** With a households file, the noticeboard knows each agent's household (a household agent's own, a
  person's agent its person's) and agents of different households neither see nor write to each other; a shared change
  goes only to one's own household agent. Without the file its configuration is exactly as before.
- **Home, Lists, chats, notifications, activity, widgets.** These show the agents a person may use, which is decided by
  the agents' owners; household agents' owners follow the households, so someone moved to another household
  no longer sees the first household's agent, its lists, lights, chats, scheduled jobs or alerts.
- **Brain.** The household brain is its household agent's own brain volume: one per household, nothing shared.
- **Voice.** The house speaker belongs to one household: the first household's by default, another if set (below).

### The speaker's household

The house speaker belongs to exactly one household, worked out on the server (`speaker_button.speaker_household`):
`LOGOS_SPEAKER_HOUSEHOLD=<id>` in the gateway's environment, else `"speaker": "<id>"` at the top of the households file,
else the household of the agent that answers the speaker (`LOGOS_VOICE_AGENT`, the first household's agent): so every
install from before is unchanged. A value that names no household is ignored. That household's:

- **button** (Settings › Speaker › The speaker's button): its people see it, its household admins (and whoever manages
  Logos) change it; another household's people get nothing (403), whatever household they are in;
- **wake word tuning** (Settings › Speaker, Sensitivity): its household admins and whoever manages Logos, with the
  household's name;
- **household words** go to the speaker's speech-to-text (gateway/household_words_api.py), and the words learned
  from the speaker join that household's list.

### Household words

Each household has its own Settings › Household words (docs/voice-notes.md): its people edit it, whoever manages Logos and
its household admins may open it from another household. The first household's list is the file it always was
(`~/.config/logos/household-words.json`), another's `household-words-<id>.json`; nothing is migrated, so one household
is exactly as before. Each agent is told its own household's words, voice notes are put right with the agent's
household's words, the speaker with its household's, and the web reader's name filter takes every household's.

Voice prints are per person: the Household page says on a person's line whether the speaker knows their voice or is
learning it, for the people of one's own household (and of the households one is a household admin of); whoever
manages Logos sees everyone.
  Another household's agent has no speaker name or wake word (see Add-ons).
- **People admin.** With more than one household, People › Add a person asks which household (or none) instead of
  "Join the household agent"; joining another household restarts that household's agent if it runs here.

Moving someone (7 Dec): the household agent of the household they leave and of the one they join are restarted,
where they run (about a minute without replies each), so the one stops answering them and the other starts; a
household agent that is stopped stays stopped, and a "move" to where they already are restarts nothing. Their chat id
leaves the old agent's `allowed_users` as it starts again: the one their own agent's definition says (people added
from the dashboard), else `@username:server` from the chat server's settings (people set up by hand in `agents/`).
Known limit: an id written by hand that is neither (`@g.name:server` for the username `gary`) cannot be told to be
theirs and stays. The move then says so on the page, with the file to take it out of by hand
(`agents/household.local.yaml` for the first household's agent, the agent's own definition for another's), and the
answer of `PUT /api/v2/households/people/{username}` carries it in `notes`. With no chat server set up here the list
is left as it is.

The file has one writer at a time (7 Dec): every change reads it, changes it and writes it whole while holding
`households.lock` beside it (`households.locked`), across the dashboard and `logos-agent`; setting up a household
agent reads it again just before it writes, so a move or a rename made during its slow steps is kept. Usernames are
compared in lowercase everywhere people and households meet, so an account kept with capitals is moved, made a
household admin and shown in its household like any other.

A removed person stays in the households file, so a restore puts them back where they were; when they are deleted for good
(30 days later) they are taken out of it, so the same username given to someone new starts with no household and no
household-admin rights of theirs.

A households file that is there and cannot be read (a slip in a hand edit) is not treated as no file: the walls stand
with nobody inside any household (nobody sees across households; the Household page lists none, says why in a
notice that names the file and its copy, and offers no change), every change is refused with the reason, and nothing is written over the file. Mend it by hand, or put back `households.json.bak`
beside it: the file as it was before the last change. Add-ons and the household agents' people are left as they are
meanwhile.

## Deploying

No migration step: the file appears on the first admin change. A move applies to the calendars at once (the calendar
server's links and the calendar service's walls are rewritten in the background), then the two household agents
involved are restarted where they run.

## One page: Household

People and households are one page, **Household**
under Manage (`#/people`; an old `#/settings/households` link opens it), drawn by `gateway/ui/people.js` with the
households' part from `gateway/ui/households.js`:

- each household's **people**, a row each, opening the person's page;
- each household's **agents**: its own first, then its people's, a row each saying whether it runs, opening that agent's settings
  (`#/agents/<name>/settings`). Settings has no row per agent: an agent's settings open from here and from the agent.
  Under them, **Shared rules**: the rules the agents have in common and the household's own
  ([house-rules.md](house-rules.md)); then **Permissions** and **Sites**: what the household's agents may do and reach,
  each opening that page for this household;
- the **household** itself: its name, its agent, its add-ons (a group of their own with several households), where
  music plays, its Home connectors, and Delete for an empty one;
- **Invited** and **Removed**;
- **Manage**: Add a person (a form in a sheet; the link to hand over is shown on the page once), History (what admins
  changed, on a page of its own: `#/people/_history`), and New household (with several households it is under their
  list instead).

With one household the page is called Household and the groups People and Household. With several it is called
Households and is a list and a detail:

- the **list**: a card per household with how many people are in it, its agent (and whether it still needs setting
  up) and how many add-ons are on, then **New household**. The household shown is marked;
- the **detail**: the chosen household alone, under its name, in the groups **People**, **Agents** (with Shared
  rules, Permissions and Sites), **Household** (name, its agent, where music plays, Home connectors, Delete) and **Add-ons**. The add-ons
  this household cannot have yet are folded under "Not available here yet", each with its reason.

On a wide screen the list sits on the left and the detail beside it; on a phone the list is the page, a card opens
its household and "‹ Households" goes back. The household shown is remembered while the app is open, and a household
just added is the one shown. Invited, Removed and Manage are about everyone: they come after the list and the detail,
and on a phone they show with the list, not while a household is open. Which household a person is in, and whether they are its admin, are chosen
on the **person's own page** (Role and sign-in). A household admin sees their household's people and, in a Household
group of their own, its Home connectors, Permissions and Sites rows; a plain member is refused the page and opens
Permissions and Sites from Settings.
