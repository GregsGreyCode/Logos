# House: the lights and the lists, shared (in Home Assistant) and personal

The household agent, and each person's own agent, can work the lights and their scenes (story H1). Home Assistant runs on its
own VM on the home network and talks to the Hue Bridge. Logos does not replace it: schedules and automations stay in Home Assistant, and the
agent is one more way to ask.

**Notes about this home.** `~/.config/logos/house-notes.md` on the machine (not in git, the
repo is public) is added to every lights agent's instructions on `up`, under "About this home's
lights": quirks such as a light that is often off at the wall. Edit it, then redeploy or
`scripts/logos-agent up <agent>`.

**Which agents.** `gateway/house_host.py` gives the service to any agent whose definition has
`house: {enabled: true}`: the household agent (Home chat) and each person's own agent (their
own chats), each with its own token. First decided household-only; on 19 Nov it was asked for
direct light control from both people's own chats, so "turn the lights off" works wherever
they ask. Every agent has the same limits below. Home Assistant's logbook shows the one
`logos-household` account for all of them (lights, switches and the robot vacuum alike); the
service's log (`docker logs logos-house`) says which agent made each change.

## How it fits together

- The agent never holds a Home Assistant login. It calls the Logos house service
  (`gateway/house_service.py`, container `logos-house`): MCP on the Docker bridge, port 8098,
  with its own token (one of the E7 secrets, kept in the host's secret store; the home volume's `.env`
  only as a fallback).
- The service calls Home Assistant with its own **non-admin** account (`logos-household`).
  Home Assistant cannot limit a user to some devices, so the limits live in the service:
  - only the domains in the definition (`light`, `scene`, `todo`, `switch`, `vacuum`), minus `exclude`;
  - a room, zone or group with an excluded (or never-allowed) member is switched light by light,
    never as a whole, and its Hue scenes are not offered; a Home Assistant scene is offered only
    when everything it sets is an allowed light or room;
  - only `light.turn_on`, `light.turn_off`, `scene.turn_on`, `switch.turn_on`, `switch.turn_off`,
    `vacuum.start`, `vacuum.pause`, `vacuum.stop`, `vacuum.return_to_base`, `vacuum.send_command`,
    `todo.add_item`, `todo.update_item` and `todo.remove_item` can ever be called to change something (`SERVICES` in
    `gateway/house_service.py`); `todo.get_items`, a read, is called by the service itself to show a
    list. Nothing the agent sends is passed on as a service name or as raw data. The one exception is `create_list`, which uses
    a separate, optional admin login for a single kind of call (see [Creating lists](#creating-lists));
  - locks, alarms, heating, blinds, cameras, sirens, valves and water heaters are refused in code
    (`NEVER`), whatever a definition says. They need a confirmation step first (story H2).
- The sandbox rule `house` lets through only the MCP handshake and the tools for the agent's
  domains (`infra/agent-image/policy.yaml`, filled in by `logos-agent`).
- The container has its own Docker network (`logos-house`) so it can reach Home Assistant on the
  LAN. It has no DNS, runs read-only as uid 1000 with no capabilities, and is limited to 64 MB.
  The one place it writes is the `logos-lists` volume, for [personal lists](#personal-lists).

```yaml
# agents/household.yaml
house:
  enabled: true
  domains: [light, scene, todo, switch, vacuum]   # switch: only the switches and plugs ticked in Settings;
                              # vacuum: the robot vacuum, only if this machine has one set up (below)
  exclude: []                 # e.g. [light.balcony_balcony]
```

| Tool | What it does |
| --- | --- |
| `list_lights` | Every light, room by room: on or off, brightness (%), colour, and what it can take (`can`: `colour`, `white` for a warm-to-cool white only, absent for on/off and dimming only; from Home Assistant's `supported_color_modes`). `unavailable` = no power |
| `set_lights` | On, off, brightness, white temperature (kelvin) or a colour name, for rooms, zones, single lights or `everything` |
| `list_scenes` | The Hue scenes, by room |
| `activate_scene` | Switch a room to one of its scenes |
| `list_switches` | The switches and plugs the Household Admin chose for Logos, with their room and whether each is on. Empty, with a note saying where to choose them, when none is ticked |
| `set_switches` | Turn chosen switches or plugs on or off, by name (`room` tells two of a name apart). Nothing else: no other switch, no fans, never a room's worth at once without naming them (10 at most) |
| `vacuum_status` | The robot vacuum now: state, battery, the rooms it is cleaning, its dock, any problem it reports, the rooms it can be sent to and the household's presets. Only on a machine with a robot set up, see [The robot vacuum](#the-robot-vacuum-4-dec) |
| `clean_rooms` | Send the robot to rooms by name, to a preset, or `everywhere`. `mode`: `clean` (hoover and mop), `hoover` (hoover only, strongest) or `mop` (mop only). Refused while it is already cleaning; an unknown room starts nothing |
| `vacuum_control` | `pause`, `resume` (a paused clean only), `stop`, `dock` |
| `list_items` | What is on the shared lists (open items; `done: true` adds ticked ones) |
| `add_items` | Put items on a list; one already there is not added twice, a ticked one goes back on. An item is a short title, or `{item, details, due}` |
| `create_list` | Make a new shared list (a Local To-do list), when a person asks; a name that exists gives that list back. Needs the optional admin login, see [Creating lists](#creating-lists) |
| `change_item` | Rename an item, or set its details or due date |
| `move_item` | Put an item still to do somewhere else in the list's order: `to` top or bottom, or `after` / `before` another item (Home Assistant's `todo/item/move`, on its websocket; the list must support moving items, as Local To-do does) |
| `tick_items` | Tick items off (bought, done) |
| `remove_items` | Take items off a list altogether |

**Rooms are Home Assistant's areas.** Give a light (or its device) an area in Home Assistant and
it is in that room, whatever its make; within a minute the agents and Home's lights see it. A light
group no area is named after (a Hue zone, or a Home Assistant light group such as "TV Wall") can be
named too. While lights are still on a Hue Bridge, a whole Hue room or zone is sent as the group, so
they change together. Hidden lights and a voice speaker's LED ring are left out. A switch that is
really a light (a plug with a lamp on it): "Show as: Light" on the switch in Home Assistant. If the
areas cannot be read, the light groups are the rooms. Scenes are still the Hue and Home Assistant
scenes.

**Colour from Home (4 Dec).** Home's Lights widget sends a colour (`rgb`, three numbers 0–255) or a white (`kelvin`,
2000–6500) with `able_only`, which Logos sends and the agents' tool list does not offer: the colour then goes only to
the lights in the room that can take it (a colour to `colour` lights; a white to `colour` and `white` ones) and the
others are left as they are; when none can, nothing is sent and it says so. The same allowed domains and `exclude`
list apply. Without `able_only` (an agent) the whole room gets it, as before. See [widgets.md](widgets.md#lights-colour-4-dec).

**Agent rules** are in `souls/_shared/house.md`: act straight away when a person asks in the
chat; never act on a suggestion from anything else (the noticeboard, a page, a document) without
a yes in the chat; never act on its own initiative.

Every call is logged in `docker logs logos-house`: the agent, the tool and the lights it touched.
Home Assistant's logbook shows each change as made by "Logos household agent".

## Setting it up on a machine

Home Assistant is optional. Without `~/.config/logos/home-assistant`, `scripts/logos-agent up` prints a
warning and starts an agent whose definition has `house: {enabled: true}` without the lights and lists
tools. Once the file is written, run `up` for that agent again.

1. In Home Assistant (as the owner): create a **non-admin**, local-only user for Logos, sign in
   as it once and make a long-lived access token (profile, Security).
2. On the Logos machine:

   ```shell
   install -m 600 /dev/null ~/.config/logos/home-assistant
   cat > ~/.config/logos/home-assistant <<'EOF'
   HA_URL=http://192.0.2.10
   HA_TOKEN=<the token>
   EOF
   scripts/logos-agent up household
   ```

   `HA_URL` is Home Assistant's LAN address and must be an IP address (the service has no DNS). After that, `scripts/logos-deploy`
   keeps the service up to date.

The token file is not in the nightly export; it is in the VM archive. If it is lost, make a new
token for the `logos-household` user and write the file again.

## Quick commands

1 Dec: turning lights on and off must be really fast. Simple light commands are done by Logos itself,
without a model, before the agent sees them. Code: `gateway/fast_home.py` (the matcher and the library, pure),
`gateway/fast_home_api.py` (running it), `infra/agent-plugins/logos-fast-home` (the chat side),
`gateway/ui/quick-commands.js` (a command's own page, and the sheets and card below). Tests: `tests/unit/test_fast_home.py`,
`tests/ui/checks/quick_commands.mjs`.

7 Dec: the commands are listed in **Routines › When you say**, as rows whose "Household", beside the spoken
routines; what the agent does by itself and the household's own wordings of it ("countdown {time}") are in
**Routines › Ready-made**. Later on 7 Dec Settings › Quick commands went: Settings keeps one row, "Commands and
wordings · In Routines", and an old link to `#/settings/quick` lands in Routines › When you say. What was heard and
not understood, and the phrases left to the agent, are two lines at the end of Routines › Ready-made; the last
quick commands done, with Undo, are a "Just done" card on your own agent's Activity page. The household's own
on/off switch is gone: the one off switch is the agent's **Quick commands** cell in Settings › Permissions. A
library file that still says `"enabled": false` is read as on. See [routines.md](routines.md#ready-made).

**What a person sees and hears.** "Turn off the kitchen lights" at the speaker: the lights go off and the speaker
says "Done: kitchen lights off.", then stops listening (a one-time command, no offer of more help). In the chat
the reply "Done: kitchen lights off." comes at once. "Is the hall light on?" gets "The hall light is on at 80%."
Nothing else changes: anything Logos is not sure of goes to the agent, as before.

**What it understands.** On, off, toggle, a brightness ("dim the lounge" 30%, "set the lounge to 40%", "half",
"full", "brighter", "dimmer"), and "is X on?", for lights; French on and off ("allume", "éteins"). Targets are
Home Assistant's own names: rooms (areas), lights, "everything"; "the lights in the kitchen" is the room, "the
lamp in the lounge" its one lamp, "kitchen and hall" both. A misspelt long word ("kitchn", "bedrom": one letter,
words of five letters or more) is tolerated. Household words (Settings › Household words) are aliases when the
note names a light or room: the word "big lamp" with the note "Lounge floor lamp".

It falls through to the agent, untouched, when: two lights or rooms could be meant ("the desk lamp" with two of
them), a word is unknown, there is more than a command ("…and remind me", "…in 10 minutes"), there is no room
("turn off the lights"), or it is not a light: locks, alarms, covers and garage doors, heating and fans always go
to the agent, and so does anything about a switch or plug other than on, off or toggle (see Switches and plugs below).

**Permissions.** Logos calls the house service **as the agent** (its own token): the same domains, `exclude`
list and checks as the agent's own `set_lights`. The index it matches against is the service's `fast_index` (not
in the agents' tool list, and refused to an agent without the `light` domain). A household whose Home Assistant
add-on is off (F50) has none: its agents' definitions have `house.enabled: false`. A personal agent at the speaker
refuses someone else before any quick command (voice prints, as before). In the chat, only messages hermes
already let in are looked at.

**Lowered in Settings › Permissions (4 Dec).** Whoever manages Logos, or a household admin for their own
household, can lower an agent's Lights (to Read or No
access), its Scenes and its Quick commands there (docs/permissions.md, "Lights & scenes"). The house service is
given the lowered levels and refuses that agent, so the quick path, which calls as the agent, is refused with
it; Logos also asks the table before each quick command and sends the words to the agent instead. Home's
Lights widget is the person's own doing, not the agent's: for a lowered agent it uses a token of its own, so
the person still switches their lights.

The lists can be lowered there too, each kind on its own: Household lists and Personal lists, to Read (look
only) or No access (docs/permissions.md, "Lists"). The house service refuses the agent; the Lists screen and
Home's list widgets stay the person's (the same token of their own). A quick list command follows the Lists
cells, not the Quick commands cell: it calls as the agent, so a lowered agent's is refused and the words go to
the agent; with Quick commands off, list commands still work. Learning goes the same way (4 Dec): a new list
wording is offered while the agent may change the shared lists, a new light or scene wording while Quick
commands are on.

**Learnt phrases (the library).** Per household, on the server only: `~/.logos/fast-home/<household>.json`
(0600, folder 0700). The matcher's grammar is the seed; on top of it, when the agent does a home request itself
with exactly one `set_lights` call that worked (and the words were short, one request, no time, not a reply like
"yes"), the plugin sends the words and that call, and **asks first** (1 Dec): nothing is saved, and the
agent's reply ends with one short question, "Want me to remember “make it cosy” for the lounge lights?" (French
when the words were French; none when the reply already asks something). The next message in that chat (or at
that speaker, where the question keeps it listening) decides: a clear yes ("yes", "sure", "go on", "oui") saves
the phrase for that agent and Logos answers "Got it — “make it cosy” will do that from now on."; a clear no
("no", "no thanks", "non") drops it, Logos answers "Okay, I won't." and those words are not offered again for
30 days; anything else drops the suggestion and goes to the agent as usual. A suggestion lasts ten minutes, one
per chat. Once saved, the same words (or the same with a typo) are instant next time. A phrase the agent taught
is forgotten after 180 days unused. When a light a command names is renamed or gone, the agent handles its
phrases instead and the command stays, for Settings to show ("A light here was renamed or removed: pick them
again").

**Commands, many phrases each (3 Dec).** The library keeps *commands*: one thing done (which lights and rooms,
on or off, a brightness) with every phrase that does it, keyed as they are looked up (`fast_home.skeleton`). A
phrase the agent teaches that does exactly what a command does already joins it instead of making another; a
command the agent learnt replays only for that agent (1 Dec), one made in Settings for any of the household's
agents. The file from before (version 1, one entry per phrase) is read as commands, the phrases doing the same for
the same agent together, every phrase kept; it is written as version 2 at the next change.

**A command's page on a phone (8 Dec, three requests from a household member).** "Which lights" is a sheet
with Cancel and Done at its top, always in view, the list scrolling under them (Done was under the whole list). What
was just saved ("Saved: 60%.", "Made: it is done at once from now on.") is a line at the bottom of the screen
wherever the page is scrolled to, gone after a few seconds; a problem stays. A phrase refused because Logos already
understands it by itself comes back with which kind it is (`understood`: `lights` or `scenes`, from
`Library.understood_as`), and the sheet lists what that kind understands, as Routines › Ready-made does. The routine
builder says it too: after Save the list opens with "Saved" on that routine's card, in view, for a few seconds.

**Undo and corrections (1 Dec: "is there a corrective path?").** Within two minutes of a quick command:

- "undo", "put it back", "revert", "annule": puts back exactly what that command changed (on/off and brightness
  of each light), and says "Put back: kitchen lights on." At the speaker this is with the wake word again
  ("Hey Home, undo"), from the same speaker; in the chat, from the same chat, even after other messages.
- "no", "wrong one", "not that light", "non": the same, but only straight after (nothing else said since).
- "no, the lounge", "I meant the bedroom": put back, then the same command on what they meant, when that is
  certain ("Put back: hall light on. Done: bedroom lights off."). Otherwise it is put back and the agent gets
  the words with a note saying what was asked, done and put back.
- The agent's tool `undo_quick_command` (`instead`: what they meant) for when they say it in other words; the
  soul tells it to use it rather than guess.
- **Just done**, a card near the top of your own agent's Activity page (7 Dec): the last three done for your
  household in the past day, the words, when and by whom, with **Undo** while it can. Not there when there is none.

Learning from it: an undone learnt phrase is forgotten; a corrected one is replaced by the correction; a
built-in match undone twice for the same words goes to the agent from then on (listed as "Undone twice";
Remove lets it be quick again).

**Where they are** (anyone in the household sees and changes them; 7 Dec): the commands are rows of Routines › When
you say ("Office lights · on, 80%", 5 phrases), each opening its page (`#/settings/quick/<id>`): its phrases (Remove each; **Add a phrase**, the speaker's mishearings too, "the
disk lights on", refused with the reason when the words already mean something: another command's phrase, a
built-in match such as "kitchen lights off", a yes or no, an undo), what it does (the lights and rooms, on or off,
the brightness) and **Delete command**; **New routine › Lights, a scene or a list** (pick the lights, type the
phrases). **Not understood (N)**, a muted line at the end of Routines › Ready-made, opens a sheet: what was said at the speaker that sounded like a light command and was not one, with how often and
when, kept in the library file only (never in a log), at most 50, each for 30 days after it was last heard; **Add
to…** makes it a phrase of a command or a new command, ✕ or **Clear** forgets it. **Left to your agent (N)**, the
line beside it, opens the phrases undone twice, each with **Remove**. Each line is there only when it has something,
and works on the household picked above Ready-made (the routes take `?household=<id>` for someone who manages
several, refused for a household not theirs). So does a command's own page: a row of another household picked there
links with it (`#/settings/quick/<id>?household=<id>`, and `…/new?phrase=…&household=<id>` for "New command from
this"), the page names it on every call (its library and its house), and going back opens Routines with it still
picked. With one household, no `?household=`. To turn quick commands off, lower the agent's Quick commands cell in Settings › Permissions: then the
agent does everything. `PUT /api/v2/quick-commands` (the old switch) is gone and answers 405.

**How it reaches the chat.** The `logos-fast-home` plugin (hook `post_gateway_admission`: after hermes checked
who sent the message, before the model) posts each short message to `POST /api/v2/fast-home` (sandbox rule
`fast_home`, one path, the agent's own token `LOGOS_FAST_HOME_TOKEN`). A quick command is answered there and
the chat conversation is told (a note in it), so the agent knows what happened. A quick command at the speaker
is handed to the same plugin (a long poll) and posted in the agent's home room like any speaker exchange.

**Speed.** The target is under a second from the words to the Home Assistant call. `tests/unit/test_fast_home.py`
measures it over HTTP against the real house service and a stub Home Assistant: about 2 ms (16 ms for the first
call), all of it Logos; on the LAN add Home Assistant's own state read and call. The log says `voice: fast-home
off by household via … in 0.05s` or `chat: fast-home off by household (3 ms to Home Assistant)`: the intent, never
the words.

### Scenes as quick commands (3 Dec)

The house's scenes are matched too (`fast_home.match_scene`, `gateway/fast_home_api.py`): "turn on Relax", "set the
living room to Relax", "Relax in the living room", "mets la scène Détente". The service's `fast_index` lists the scenes
the agent may set (with the `scene` domain): each one's own name and room (a Hue scene's `name` and `group_name`, Home
Assistant's own scene the one room of what it sets), and, given a speaker's `assist_satellite`, that speaker's area
(`speaker_room`), so "turn on Relax" with Relax in two rooms is the speaker's room, else "Which room: …?". A light, room
or the household's word of that name wins over a scene. Logos activates it with `activate_scene` (its id, `quick:
true`: the answer then also says what each light it sets was, its state, brightness and white or colour), so "undo"
puts each back (`set_lights` with `rgb` for a colour; quick undo only). See [voice.md](voice.md#scenes-and-lists-at-once-3-dec).

A command made by hand (Routines › New routine › Lights, a scene or a list) may set a scene: **What it does › Does: A scene**, then which one (the
house's scenes, by room). **The offer to remember** works for scenes too: the agent's one `activate_scene` that worked
for a short request is offered ("Want me to remember “bedtime mood” to set Relax in the bedroom?"), with the same
rules as a light call. The agents' plugin now sends the call with its `tool` (`activate_scene`, `add_items`,
`remove_items`; a call without one is a `set_lights`, as before).

### Lists at once (3 Dec)

`gateway/quick_lists.py`: "add milk to the shopping list", "remove eggs from the list", "what's on the list?" (and
French) are done through the house service like the agent's own list tools, with an agent's own house token, before the
model; at the speaker and in the chat (`op: try`, after timers). Only the whole request, and only a list.

- **Which list.** "The list" or "shopping"/"courses": the household's shopping list (the one list whose name says
  shopping, groceries or courses); with none and only one household list, that one; else "Which list: chores or
  ideas?" and the answer is listened for. A list named without the word "list" counts only when the house has it.
- **Who may use which.** Anyone at the speaker may use the household's lists (like a timer). A person's own list only
  when the voice is recognised for certain as that person (voice id "known"; in the chat, whoever wrote), through
  their own agent's token, so the house service still decides whose lists those are. Not sure who it is: the personal
  list is not read, changed or guessed at, and nothing goes on a household list instead (a private item would land
  where everyone sees it): "There's no household list called games. I only use personal lists when I know who's
  speaking." The agent never gets those words, so it cannot do it for them either.
- **Undo** takes an added item off again (a removed one is put back).
- **The chat post** at the speaker is as a timer's, except a personal list's in a chat that is not its person's own.
- **Remembered list commands.** A fixed phrase the agent handled with one `add_items` or `remove_items` of 1 to 3 plain
  items on a household list is offered as a quick command ("we're out of milk" → "Want me to remember “we're out of
  milk” to add milk to the shopping list?"). The command keeps the list and those very items: it is for fixed phrases,
  not templates; "add X to the list" needs no command, as it works for any item already, so it is never offered. Not a
  personal list, nor items with details or a due date. In Settings it shows what it does in words; delete it to change it.

## Switches and plugs (4 Dec)

Logos turns on and off **only the switches and plugs the household's admin ticked** in Settings › Switches and
plugs. Nothing is ticked to begin with, so after an update Logos switches none until someone chooses.

- **The pick-list.** Settings › Switches and plugs (the household's admin, capability `house_switches`) shows every
  `switch` Home Assistant has, by room, with its name and whether it is on. A device's own settings (Home Assistant's
  "config" and "diagnostic" entities, such as a child lock) and switches hidden there are not offered. Nor is any
  switch on the same Home Assistant device as a robot vacuum (5 Dec): some vacuum integrations give the robot plain
  switches ("find the robot", "<room> selected for cleaning") that are its own settings, not plugs. The robot vacuum's
  cleaning does not use them (it sends room numbers, see The robot vacuum); one ticked before stays listed, so it can
  be unticked. Above the list, "Turned on here means Logos may switch it"; the line under each name says whether the
  device is on now ("It's on now"). Ticks are saved together with Save.
- **Where the list is kept.** `~/.config/logos/house-switches.json` on the machine (mode 0600), with who changed what
  for the last 20 changes. Never in the repository, and never in an agent's home. `logos-agent up` and a Save put it in
  the house service's config (`switches`), and a Save restarts that service alone (a few seconds).
- **Where it is enforced.** Inside the house service (`House` in `gateway/house_service.py`): a `switch` that is not on
  the list is dropped before anything is resolved, so it does not exist for any agent, quick command or routine. Asked
  for by its entity id, an unticked switch is refused with where to change it. A missing or unreadable file is an
  empty list. Fans, and every domain in `NEVER`, are as before: not supported at all.
- **Reading the list for the page.** Logos asks the service with a token of its own (`settings_token`, made from
  Logos's own key, which never enters a sandbox). That token answers one question, `all_switches`, and can switch
  nothing. No agent's token reaches it.
- **Each agent.** An agent needs `switch` in its `house.domains` (the three shipped definitions have it). What it may
  do with the chosen switches is Settings › Permissions › Switches and plugs: Act and tell, Read (which are on) or No
  access, held by the same service for each call. The two tools are always in a switch-enabled agent's tool list, even
  with nothing ticked (`list_switches` is then empty and says where to choose), so ticking a first switch needs no
  agent restart.
- **Quick commands.** "Turn the heater plug off", "heater plug on", "éteins la <name>", "toggle the <name>" are done at
  once, at the speaker and in chat, with Undo, for a chosen switch named by its own name (or its name without "plug",
  "switch", "socket" or "outlet"). A plug and lights can be in one request. A room, "everything" or "all the lights"
  never includes a plug. Brightness or colour for a plug, a question ("is the heater plug on?") and anything about an
  unticked switch go to the agent. The agent's own switch calls are not offered to be remembered as quick commands,
  and the quick command editor offers lights and scenes only.
- **Not there yet.** No Home widget for switches; no fans.

## The robot vacuum (4 Dec)

Logos can send one robot vacuum to rooms: "hoover the kitchen", "mop the living room", "stop the hoover", "send it
home", "is it done?". It is **off until the household's admin sets it up on the Logos machine**: a thing that drives
around the home is not switched on by an update. With no file, no agent has the tools, the sandbox rule does not
name them and the house service's config is what it was before.

**Setting it up.** One file on the machine, `~/.config/logos/house-vacuum.json`, mode 0600. It is not in git (the
repo is public, and the file names your home's rooms) and not something an agent can read or change. The names
below are made up:

```json
{
  "entity": "vacuum.example_robot",
  "room_names": {"3": "Study"},
  "hide_rooms": [4],
  "presets": {
    "After dinner": {"rooms": ["Kitchen", "Hall"], "mode": "hoover", "description": "Crumbs after a meal."},
    "Upstairs": {"rooms": ["Study", "Landing"]}
  }
}
```

| Key | What it is |
| --- | --- |
| `entity` | The robot's id in Home Assistant. The only required key |
| `room_names` | The robot's own room number, then the name people use. For rooms the robot's map calls "Room 3" |
| `hide_rooms` | Room numbers that are never offered and never cleaned, not even by "everywhere": leftovers on the map, or a room it must stay out of |
| `presets` | A name for a set of rooms: `rooms` (names as people use them, or numbers, or `"everywhere"`), an optional `mode` (`clean`, `hoover`, `mop`: used when the person says only the preset's name; a word they say wins) and an optional one-line `description` the agent is told |
| `map_select`, `sensors` | Optional. The select that shows the map in use, and the `battery`, `task`, `dock` and `error` sensors. Left out, they are the robot's id with the usual endings (`select.<robot>_switch_map`, `sensor.<robot>_battery`, `_task_status`, `_dock_status`, `_error_message`) |

Then `scripts/logos-agent up` for each agent that has `vacuum` in its `house.domains` (the three shipped definitions
do): the house service restarts with the robot, and each agent restarts once to be shown the three tools and told how
to use them. A later change to the file needs the same. To check a file without starting anything:

```shell
python3 -c "import os; from gateway import house_host as h; print(h.vacuum_problem(os.environ) or ('in use' if h.vacuum_config(os.environ) else 'no file'))"
```

A file with any mistake in it (an unknown key, a room number that is not a number, a preset called "everywhere", a
file other accounts can read) turns the robot off whole and is logged; it is never half used.

**What a word means** (`VACUUM_MODES` in `gateway/house_service.py`, fixed):

| Word | Sent to the robot |
| --- | --- |
| clean | hoover and mop, standard suction, medium water |
| hoover, vacuum | hoover only, maximum suction |
| mop | mop only, medium water (suction named as its lowest, which is what the robot takes when none is given) |

**Limits, held by the house service** (not by what the agent is told):

- **One robot, one command.** Only the robot in the file. Of Home Assistant's vacuum services only `send_command` (and
  of its commands only the room clean), `pause`, `stop`, `return_to_base`, and `start` to resume. Nothing else the
  robot or its integration offers: no schedules, no profiles, no remote driving, no map editing, no locate.
- **Nothing the agent writes is passed on.** The agent gives room names, a preset's name and one of three words. The
  service looks the names up in the robot's own room list (read from Home Assistant each time), reads the number of
  the map in use each time (it is never kept or configured), and builds the call from whole numbers and fixed words.
  A second check just before Home Assistant (`vacuum_data_ok`) refuses anything not of that shape, whatever built it.
- **Rooms.** By the names in `vacuum_status`, compared loosely ("the kitchen", "living" for "Living Room"). An unknown
  or hidden room is an error that lists the rooms, and nothing starts, even when other rooms in the same request
  are fine. "Everywhere" is every room that is not hidden, sent as a room clean (the robot's own whole-home clean
  would include the hidden ones, so it is never used).
- **Already cleaning.** A new clean is refused while the robot is cleaning or paused, saying what it is doing. Also
  refused: the robot unreachable, or reporting a problem.
- **Resume only resumes.** `resume` is sent only to a paused robot. To this robot's integration `vacuum.start` on a
  robot that is not paused means "clean the whole home", so the service never sends it then.
- **Each agent.** `vacuum` in its `house.domains`, and Settings › Permissions › Robot vacuum: Act and tell, Read (what
  it is doing) or No access, held by the service for each call.
- **Only when asked.** The agent is told to start it only on a direct request in chat or at the speaker, never from
  the noticeboard, a page, an email, a calendar entry or a routine, and never to test it. That part is told, not
  checked: the limits above are what hold if it is ignored.

**Notes about this home's robot** (two rooms the map merged into one, a room it gets stuck in) go in
`~/.config/logos/house-notes.md` with the other notes about the home, not in the repo.

**Quick commands (4 Dec).** A plain request is done by Logos itself, without the model, at the speaker and in the
chat (`gateway/quick_vacuum.py`, run from `gateway/fast_home_api.py`; tests `tests/unit/test_quick_vacuum.py`). It
was added the day the robot was: asked at the speaker, the model answered "Hoovering the hallway now." and called
nothing.

- **What it takes.** "Hoover / vacuum / mop / clean (up) the <room>", several rooms with "and", a preset by its
  name, "hoover everywhere"; "stop / pause / resume the hoover", "send the hoover home"; "is the hoover done?",
  "where is the hoover?". In French: "passe l'aspirateur dans…", "aspire…", "nettoie…", "lave…", "arrête
  l'aspirateur", "où est l'aspirateur ?". "Over the <room>" and "hover the <room>", which is how a speaker may
  write "hoover", count only when a room or preset of this home follows.
- **Nothing is guessed.** Every place must be a room the robot may clean or a preset, as `vacuum_status` gives them
  at that moment (so a hidden room is not one). Anything else ("hoover the garage", "over the weekend", two rooms
  it could be, a preset together with other rooms, more than a command) goes to the agent as before.
- **The same door.** Logos calls `vacuum_status`, then `clean_rooms` or `vacuum_control`, as the agent the words
  were said to, with its token: the service's own checks, limits and refusals. The answer is the service's:
  "Hoovering the hall." or why nothing started ("The robot vacuum is already cleaning (Kitchen)…").
- **Permissions.** With Robot vacuum lowered for that agent the request is refused in plain words ("…turned off
  for me in Settings › Permissions, so nothing was started."), not handed to the model. With Quick commands off
  (the agent's cell in Settings › Permissions, the one switch since 7 Dec) the words go to the agent.
- **No undo.** A clean is not put back like a light: "stop the hoover" and "send the hoover home" are the way
  back. It is posted in the agent's chat like any quick command, and the agent is told it happened.
- **No robot, no change.** An agent without `vacuum`, or a machine with no robot file, is exactly as before: the
  house is asked nothing more and the words go where they went.

**Not there yet.** No Home widget; no Settings screen for the file; one robot; robot commands are not listed or
made by hand in Routines.

## The shared lists

The shopping list and the to-do lists live in **Home Assistant** (decided 20 Nov): one copy, which
everyone in the household sees in the Home Assistant app, and which every agent with `todo` in `house.domains`
works through the seven list tools (each person's own agent and the household agent): `list_items`,
`add_items`, `change_item`, `move_item`, `tick_items`, `remove_items` and `create_list`; a person's own
agent also has `move_list` and `delete_list` for their personal lists. Agents never keep a
list in their brain (`souls/_shared/lists.md`).

- **The lists are Home Assistant to-do entities** (`todo.*`). The Shopping list
  (`todo.shopping_list`) exists already. For a to-do list, add one in Home Assistant: Settings >
  Devices & services > Add integration > **Local To-do**, named for example "To-do", or ask an
  agent to make it (see [Creating lists](#creating-lists)). Agents
  pick a list by name ("shopping", "to-do"); with one list, the name can be left out.
- **Short titles, details underneath.** The Home Assistant app cuts long titles in the list, so
  a title is at most 60 characters (the rules ask for about 40, in the person's own words) and the
  rest goes in the item's description, shown when it is opened, with an optional due date.
  Local To-do lists take both; the Shopping list takes titles only (the service says so). A list
  per subject (for example "Wedding") is better than tags in titles.
- **The household brain gets a copy.** The household agent's `lists-mirror` job (no model, every 15
  minutes, `infra/agent-jobs/lists_mirror.py`) writes the open items to `lists.md` in the
  household brain; Home shows it when Home Assistant cannot be reached. It says it is a copy: edits
  there are overwritten. It is rewritten only when the lists change.
- **Not synced the other way, on purpose:** two copies edited in two places conflict (the same
  reason Docmost is not synced). Alexa's shopping list cannot be reached (Amazon
  closed that API in July 2024).

## Creating lists

Decided 28 Nov: agents may make a new shared list when a person asks ("start a wedding list"),
then put the items on it. The tool is `create_list`; the agent says the new list's name back.

**Why it needs a second login.** In Home Assistant a new list is a new **Local To-do**
integration entry, and only an admin can add integrations. The `logos-household` user is not an
admin and stays that way. So there is a second, optional login, of an admin user, and the house
service uses it for exactly one thing (and, since 28 Nov, for removing a list moved to
[personal](#personal-lists); since 4 Dec also for a shared list deleted on the Lists screen):

- In code (`ListMaker` in `gateway/house_service.py`) the admin login can only start the
  `local_todo` config flow and give it the list's name (`POST /api/config/config_entries/flow`
  with `{"handler": "local_todo"}`, then `POST /api/config/config_entries/flow/<id>` with
  `{"todo_list_name": ...}`). It cannot read states, call services or anything else. Finding the
  new list afterwards, and adding items to it, use the non-admin login as before.
- The name is checked first: 1 to 40 letters, numbers, spaces and `' & -`. A name that is
  already a list (case, spacing and words like "list" ignored) gives that list back and makes
  nothing.
- At most 5 new lists per agent in 24 hours (counted in the service; a restart resets it).
- The admin token is in the service's own volume only, like the non-admin one: never in a
  sandbox, a log, a tool answer or on a command line. The sandbox rule lets agents reach the
  `create_list` tool, never Home Assistant.
- Every new list is logged: `docker logs logos-house` shows
  `house: <agent> created list <name>`, then the list's entity. Home Assistant shows the new
  integration entry as added by the admin user.

Without the admin file, `create_list` answers that creating lists needs Home Assistant admin
access and points here; everything else works as before.

**Turning it on** (on the Logos machine, once):

1. In Home Assistant, sign in as an **admin** user (the owner, or a dedicated admin user for
   Logos), open the profile (bottom left) > **Security** > **Long-lived access tokens** >
   **Create token**, name it for example "Logos lists", and copy it.
2. Write it next to the existing file:

   ```shell
   install -m 600 /dev/null ~/.config/logos/home-assistant-admin
   cat > ~/.config/logos/home-assistant-admin <<'EOF'
   HA_URL=http://192.0.2.10
   HA_TOKEN=<the admin token>
   EOF
   scripts/logos-agent up household
   ```

   Same format and rules as `~/.config/logos/home-assistant`: an IP address, mode 0600, never in
   git. `up` (or `scripts/logos-deploy`) restarts `logos-house` with it; its first log line says
   `creating lists on`. A file with the wrong mode is ignored (with a warning) and creating lists
   stays off.

**Turning it off:** delete the file and run `up` again, and revoke the token in Home Assistant
(profile > Security). A new list made by an agent shows for everyone straight away: Home
Assistant entities are not per user, so the non-admin login and the app both see it.

## Personal lists

Decided 28 Nov: besides the shared lists, each person has **personal lists** that only
they see, for example a list of video games to play, kept by their own agent. Alex does not
see Robin's, Robin does not see Alex's, and the household agent sees neither. Shared lists
(shopping, to-do, a list for a project you share) stay in Home Assistant as above.

**Where they live.** In the house service, not in Home Assistant and not in git: the
`logos-lists` Docker volume, mounted at `/lists` in `logos-house` (the only place the otherwise
read-only container can write). One file per person, `<username>.json`, mode 0600 in a 0700
folder, each change written whole to a temporary file and renamed over the old one. Each list
has a name, its owner and when it was made; each item its text, whether it is ticked, when it
was added and when it was ticked (and optional details and a due date). The nightly export
(`scripts/logos-backup-export`) copies the volume as `lists.tar.gz`.

**Why the house service.** The agents already work the shared lists through it, so personal
lists are the same tools, not a second system to choose between: one token, one sandbox rule,
and the service already knows which agent is calling. A separate container would have meant a
second MCP server with near-identical tools (`my_list_*`), which the local model would have to
choose between every time. The cost: personal lists need the house service, which needs the
Home Assistant settings (it is not started without them).

**Who gets them.** An agent whose definition has exactly **one** owner (`owners: [alex]`) and
`todo` in `house.domains` works on that person's personal lists; `logos-agent up` writes
`person: alex` into the service's config (`list_owner` in `gateway/house_host.py`). The household
agent (`role: household`, two owners) has no person, so it gets none and everything it makes is
shared. The person comes only from that config, never from anything the agent sends.

**The tools**, as a person's own agent sees them:

| Tool | What it does with personal lists |
| --- | --- |
| `list_items(list?, done?, shared?)` | No name: every shared list and every personal one, each marked `kind: "shared"` or `"personal"`. With a name, that list, found across both kinds. |
| `add_items`, `tick_items`, `remove_items`, `change_item`, `move_item` | Find the list by name across both kinds. When a shared and a personal list have the same name the tool asks which: `shared: true` or `false`, or "my ..." for the personal one. |
| `create_list(name, shared?)` | Personal by default for a person's agent; `shared: true` makes a Home Assistant list as before. The household agent makes shared lists only. |
| `move_list(name, to, copy?)` | `to: "shared"`: a new Home Assistant list (as `create_list`, so it needs the admin login), the open items copied, then the personal list removed; ticked items are left out. `to: "personal"`: only from the Lists screen, never an agent (household lists are the household's, 4 Dec): every item copied into a personal list, then the Home Assistant list removed, all or nothing (below). `copy: true` with `to: "personal"`: the items copied to a personal list and the shared list left as it is; an agent may do that. |
| `delete_list(name, shared?)` | Deletes a personal list with everything on it. An agent never deletes a shared list; only the Lists screen does (below). |

`move_list` and `delete_list` are offered only to a person's own agent, and even it never takes
or deletes a household list (4 Dec): it adds, ticks and changes their items as its Permissions
level allows, and can copy one with `copy: true`; making one personal or deleting it is its
person's doing, on the Lists screen. The agents' rules
(`souls/_shared/lists.md`): "my list" or things only about their person go on a personal list;
shopping, house jobs and anything for both on a shared one; when unsure, ask "Just for you, or
shared?"; never anything private on a shared list; moving and deleting only when asked, after a
yes.

**Removing a Home Assistant list** (`move_list` to personal, from the Lists screen's "Make mine")
uses the admin login (see [Creating lists](#creating-lists)) for its second kind of
call: it lists the Local To-do entries (`GET /api/config/config_entries/entry?domain=local_todo`)
and deletes the one whose title is exactly the list's name (`DELETE
/api/config/config_entries/entry/<id>`). A move is all or nothing (4 Dec: a "Make mine" on the
built-in Shopping list once left a personal copy beside the shared list). Before anything is
copied the service checks the list can go; it can't when it is the Shopping List integration's
(or any other integration's, by its entity's platform in Home Assistant's entity registry), was
renamed in Home Assistant, has two entries with its name, or there is no admin login. Then the
move is refused in plain words ("“Shopping list” can't be made yours: it's Home Assistant's
built-in shopping list, which Logos can't remove. Nothing was changed. …") and nothing changes.
If Home Assistant still does not remove it after the copy, the personal lists are put back as
they were and the move is refused the same way. `list_items` from the Lists screen marks each
shared list that can't go `"movable": false` with `"not_movable"` (why); the screen then shows
"Copy to mine" (`copy: true`: the items copied, the shared list kept) instead of "Make mine".

**Deleting a shared list** (4 Dec) is done by a person on the Lists screen, never by an agent: the
screen calls `delete_list` with the agent's dashboard token (`list_screen_token` in
`gateway/house_host.py`, made from Logos's own key; the service's config holds one for every
agent that works the lists), and the service deletes a shared list only for a call with that
token. Whoever may change the household's lists may delete one (the same rule as for its items);
it removes the Local To-do entry as above, so the same lists stay (no admin login, the Shopping
List integration, a renamed list), and the screen says why. The screen asks first and offers
Undo, which makes the list again and puts its items back (with due dates and notes, ticked ones
ticked); Home Assistant gives the new list a new entity id. Deleting is written to the audit log.

**Renaming a list** (9 Dec) is done by a person on the Lists screen too (the pencil at the foot of
an open card), never by an agent: the screen calls `rename_list` with the same dashboard token as a
delete. The list keeps its items, their order and what is ticked. A personal list just gets the
new name. A shared one is renamed in Home Assistant with the admin login, over its websocket (it
has no other way): `config/entity_registry/update` sets the name the list is shown under, then
`config_entries/update` sets the Local To-do entry's title to match, so Logos still knows the list
as one it made and can delete it or make it personal later. If the title will not change, the name
is put back. The entity id (`todo.…`) does not change. The same lists that can't be deleted can't
be renamed here (the Shopping List integration, one renamed in Home Assistant, no admin login),
and the screen says why. A name is checked as a new list's is, and may not be one another list of
that kind has. A routine step that adds to a shared list holds the list's name, so after a shared list is
renamed the dashboard gives the new name to every such step in the routines of that household's
agents (`routines_api.list_renamed`; another household's list of the same name is left alone), and
the screen says how many routines that was. Renaming is written to the audit log.

**The Lists screen.** Logos has a Lists screen (`#/lists`; in the menu on a desktop, in the
tab bar on a phone, and Home's Lists label opens it): one board of cards, each marked with
your initial (only you see it) or a house (the household's). Add, tick, put back and remove
items; edit an item's words, due date and notes, or move it to another list (added there, then
taken off this one); make a list (yours or shared); share one of yours or make a shared one
yours; rename a list; delete any list you can change (yours, or the household's), each asked first, with Undo. It goes
through `/api/v2/lists` with your own agent's house token, so the service decides exactly as it
does for the agent (`lists_agent` in `gateway/home.py`). Someone whose own agent does not work
the lists sees the shared lists only, through the household agent. Items and list cards can be dragged
into order. A household without Home Assistant gets Logos-kept "prepared" lists on this screen instead
(`gateway/prepared_lists.py`).

**Setting it up** on a machine: nothing to configure. Deploy (or `scripts/logos-agent up` each
agent) so that `logos-house` restarts with the new volume and each agent's sandbox rule lets the
two new tools through and its instructions include the new rules.
