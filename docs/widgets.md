# Homelab widgets on Home (F42, 23 Nov 2026)

The design covers adding a widget, the widgets (sixteen kinds now, Timers, Music and Bookmarks among them) on a
phone, the states they share and desktop Home. Server: `gateway/widgets.py`. Page: `gateway/ui/widgets.js`.

## Using them

Home › **Edit** › **Add** lists the widgets. A widget that is not set up is offered only to whoever can set it
up (whoever manages Logos): there it shows a dashed card saying what it shows. Others never see unset ones. Whoever sets it up taps **Set it up**, fills in the sheet, taps **Test**, then **Save**
(Save also tests first: nothing is saved that does not work).

| Widget | Who sees it | What setup asks |
|---|---|---|
| **Services** | everyone at home | One per line: `Name, http://address`. Any answer counts as up (a login page too); an error 5xx or no answer is down. |
| **Servers** | whoever manages Logos | Proxmox's address, an API token and its secret (below). |
| **Proxmox** (VMs and containers) | whoever manages Logos | Nothing more: it uses the Servers setup. |
| **Backups** | whoever manages Logos | Nothing: Logos's own nightly export always; Proxmox's backup runs once Servers is set up. Failed, or late (Logos over 26 h, Proxmox over 8 days), needs you. Looked at every hour even when nobody opens Home, so a failed or late backup still alerts. |
| **Ad blocking** | everyone at home | Pi-hole (6+, an app password) or AdGuard Home (its admin login), and the address. |
| **Jellyfin and Plex** ("Now playing" until 8 Dec) | everyone at home | What is playing there now. Jellyfin (an API key) or Plex (an X-Plex-Token), and the address. |
| **Downloads** | everyone at home | Sonarr and/or Radarr: address and API key (Settings › General). A stalled download needs you. |
| **Timers** | everyone at home | Nothing: Logos's own. The household's timers and alarms, each with a big countdown (it runs in the browser; Logos is asked every 5 s while one runs, every 30 s when none does), Pause or Resume, +1 min and ✕; a ringing one flashes, with Stop. Quick ones under them: 1, 3, 5, 10, 15 min and Custom (a length, "7" being minutes, and a name). See [voice.md › Timers and alarms](voice.md#timers-and-alarms-2-dec). |
| **Music** | everyone at home | Nothing here: each person connects their own Spotify in Settings › Spotify ([music.md](music.md)). What a Spotify account of your household plays now, the artist, where ("on Echo Studio") and whose Spotify when more than one is connected, with previous, play or pause and next: the same music as "pause" and "next" at the speaker. Music started from an account not connected here is not seen. Not put on anyone's Home by itself: add it from Home › Edit › Add. Spotify is asked at most every 8 s for the whole household. |
| **Agents today** | everyone at home | Nothing: Logos counts itself. Messages each of your agents sent today in your chats (not other people's) and when the last went, and whether the AI computer is on. Never what was said. Also exposed to Prometheus: see [metrics.md](metrics.md). |
| **Las Vegas sign** | everyone at home | Text that scrolls across the top of Home, between the date and Edit, on a wide screen (not shown on a phone). Your own lines, one per line, and RSS or Atom feeds, one address per line, up to 5; each feed item's title scrolls past, so a stock or crypto price feed works as a ticker ("BTC $64,210 (+1.2%)"). Speed: slow, medium or fast. Pauses when pointed at. A feed that fails is skipped, the rest still scroll. Feeds are fetched by the Logos server, never by a browser. |
| **Bookmarks** | everyone at home | One per line: `Name, address`. |
| **Energy** | everyone at home | Which Home Assistant sensors: power now, energy today, and optionally a price and the UPS (battery, status, time left). Uses the Home Assistant account Logos already has for the lights; Test lists sensors when one is not found. On battery needs you. |
| **Model queue** | whoever manages Logos | Nothing: it reads Logos's own model guard. What the model is answering now, for which agent and how long so far, who waits in line, and what held it lately ([model-gateway.md](model-gateway.md)). |
| **Network** | whoever manages Logos | Speedtest Tracker's address and a read-only API token. Under half the usual download speed needs you. |
| **Cameras** | whoever manages Logos | Frigate's address (and its login, if it asks). Snapshots come through Logos; the browser never talks to Frigate. |

### A read-only Proxmox token

1. Proxmox › Datacenter › Permissions › Users › Add: `logos@pve` (no password needed).
2. Permissions › Add › User permission: path `/`, user `logos@pve`, role **PVEAuditor** (read only).
3. API Tokens › Add: user `logos@pve`, token ID `home`, untick "Privilege separation". Copy the secret
   (Proxmox shows it once).
4. In Logos: address `https://<proxmox>:8006`, token ID `logos@pve!home`, the secret, and tick
   "Proxmox uses its own certificate" (Proxmox makes its own unless you gave it one).

## How it fits

- **Keys stay on the server**, in `~/.config/logos/widgets.json` (owner-only). A browser sees a secret
  only as "set"; agents never see any of it. The server asks the service and hands Home the numbers.
- **The five states** every widget shares: loading (placeholders in its shape), fine, needs you (the
  problem first, in red, and a line in Notifications), can't reach the source (the last copy, dimmed,
  "as of 01:40", with why), and needs setup (the dashed card).
- **Fetched at most once per refresh** (Services 60 s, Servers 30 s), whoever asks. The page keeps the
  last copy too, so Home opens at once.

## Adding a kind

1. In `gateway/widgets.py`: an async `fetch(conf, session, memo)` returning
   `{"state": "ok" | "needs", "summary": "…", ...its numbers}`, raising `Problem("plain words")` when it
   cannot; then a `Kind(id, name, who, refresh, fields, fetch, about=…)` in `KINDS`.
2. In `gateway/ui/widgets.js`: a `DRAW[id](data)` that returns its elements.
3. Tests: the fetch against a stand-in (tests/unit/test_widgets.py), and a screen check.

All the widgets in the design are built.

A kind may share another's setup (`uses="servers"`: Proxmox reads and edits the Servers token), read
another's alongside its own (`extra={"with": "servers"}`: Backups), or need none (no fields).

## Lists: Compact, Full, and ticking things off

**Edit** shows **Compact / Full** in the Lists widget's bar, each person's own choice. Compact is a tile
per list. Full shows each list's things one under another, with when they are due. In Full each thing has a box:
tap it and the item is ticked off in Home Assistant (a shared list through the house service, as the household agent;
a personal list of yours through your own agent, as on the Lists screen: `POST /api/v2/lists/tick`), with
**Undo** for a few seconds. The lists are read live from Home Assistant; if it cannot be reached the copy the
household agent keeps (refreshed every 15 minutes) shows instead, to read only. `GET /api/v2/home/lists`,
`POST /api/v2/home/lists/tick {list, item, done?}`.

**Which lists, in which order (4 Dec).** Each person chooses on the **Lists** screen: the pin on a list's card keeps
it on that person's Home ("On Home") or takes it off ("Not on Home"), and the order of the cards there is the order
here (swipe order on a phone, reading order on a desktop). Someone who never chose has every household list and none
of their own. A list only one person sees can be pinned too: it shows on that person's Home alone, read through
their own agent's access to the lists (never the household agent's copy), and only when that agent may work the
lists (Settings › Permissions). With nothing pinned the widget says "Choose lists for Home on the Lists screen".
Kept with the login as `lists_home` ({"<personal|shared>/<name>": true|false}) and `lists_order`; the older
`home_list_first` is accepted but no longer read.

## Lights: colour (4 Dec)

A room whose lights can take a colour or a warm-to-cool white has a small round button at the right end of its pill,
filled with the colour it shows now (a rainbow ring for a colour room that is off, a warm-to-cool one for a white room).
Rooms with only on/off and dimming lights have none. Tapping the button (never the pill: the pill still switches and
dims) opens a sheet (from the bottom on a phone, in the middle on a desktop) of swatches: Warm, Neutral and Cool white,
then Red, Orange, Amber, Green, Teal, Blue, Purple and Pink. A white-only room or light gets the three whites only. The
swatch nearest the colour now is ringed. A tap sets it at once (and turns the lights on); the sheet stays open to try
another. A colour reaches only the room's colour lights, a white its colour and white lights; the others are left as
they are. With more than one such light the sheet also lists them, to change one alone (the whole room is chosen at
first). There is no Undo for lights on Home (switching has none either).

A room's saved scenes (6 Dec) are in the same sheet, above the colours: one tap sets the scene, and the sheet stays
open. A room with scenes and no colour has the button too (three dots), and its sheet has the scenes alone. The scenes
are the house's own, by room (`list_scenes`); a room with neither scenes nor colour has no button, as before.

A room with more than six scenes leads with the ones set lately there (up to six, newest first, whoever set them: this
sheet, an agent or a quick command), and keeps the rest behind **All N scenes**, which adds them below. Until a scene
has been set in the room, every scene is shown. The house service notes when each scene was last set (ids and times
only, `.scenes-recent.json` beside the personal lists); nothing else is kept. Home asks for that order
by name (`list_scenes` with `recent: true`); an agent's own list of scenes does not have it.

`GET /api/v2/home/lights` gives each room `can` (`colour` or `white`, absent for none), `lights` (the ones that can:
`{name, can, on, rgb? | kelvin?}`) and `now` (`{rgb}` or `{kelvin}` of its first lit one). `POST /api/v2/home/lights
{targets, on: true, rgb: [r, g, b]}` (each 0–255) or `{..., kelvin}` (2000–6500), never both, never with `on: false`:
anything else is refused (400) before the house service is asked. The house service sends it as `light.turn_on` with
`rgb_color` or `color_temp_kelvin` to the lights that can take it only ([house.md](house.md)).

## Starting and ending Edit

**Edit** (a pencil and the word) is at the right of Home's title band, where the other screens keep their actions and
where Home Assistant has *Edit dashboard* (28 Nov: the pencil used to sit at the end of Home on a phone, out of
sight until you scrolled down). On a phone (under 600 px, since 29 Nov) the band's Edit is hidden: an **Edit Home** button sits centred at the
foot of Home instead, and a long press on any widget also starts Edit. While arranging,
**Done** takes Edit's place; on a desktop **Tidy up** and **Reset layout** sit beside it, and the band stays at the top
as you scroll.

**Settings › Layout › Arrange Home** (5 Dec) opens Home already in Edit (`#/home?edit=1`; the address is plain `#/home`
again once it opens). It sits under *Your phone* on a phone and under *Your computer* on a wider screen, since Edit
arranges the Home of the screen you are on. The Layout page also has Phone layout, the phone's Bottom bar and the
computer's Sidebar; it was called Settings › Home until 5 Dec, and old `#/settings/home` links open it.

## Moving a widget

While arranging, the whole widget is what you pick up, not only its ⠿ handle: anywhere on it except its own controls
(Compact/Full, Places and the places editor, the bin (take off Home), the resize corner, any button, link or box). Its outline is dashed in
the accent colour, solid under the mouse, and the pointer is a hand. A mouse picks it up once it moves a few pixels, so
a plain click moves nothing; a finger picks it up after a short press without moving (about 0.4 s), so swiping over Home
still scrolls. A click on a control never starts a drag, and the end of a drag never presses anything. The keyboard
still works on the handle: arrows move it (on a desktop, with Alt they resize it).

## Arranging Home on a phone

While you arrange Home on a phone, **Done** is in the title band, which stays at the top under the top bar. (Ask is a
widget now, not a fixed bar, since 2 Dec.)

## Arranging Home on a desktop (F49)

On a wide screen (1100 px and up) Home is a 12-column grid. In Edit: drag a widget (from anywhere on it) to anywhere,
resize it by its corner (double-click the corner: as tall as its content again), and the others make room and pack upward.
The layout is each person's own (`widget_grid`). With Settings › Layout › Phone layout **Same as computer**, the phone's
order follows it, reading down then across, in a single column. The default is **Separate**: the phone keeps a separate
order that the desktop never moves.

- **Compact or Full, every widget** (24 Nov): each widget's bar in Edit has **Compact / Full**, each person's own
  (`widget_sizes`, `{widget: "compact" | "full"}`), on a phone too. A widget nobody chose for looks as it always did: Lists
  Compact, every other one Full. What Compact leaves out:

  | Widget | Compact |
  |---|---|
  | Next | one line: the calendar's colour dot, the time and title (cut with …), "40 min" at the end; when today has nothing more, tomorrow's first event ("Tomorrow 09:00 Standup") or "Nothing more today" instead of disappearing (28 Nov: it used to say "null") |
  | Weather | a line a place: now, the town, tomorrow's high |
  | Calendar | today only, what is still to come, without whose and where |
  | Messages | who and when, not the message's first words |
  | Coming up | the next three, without whose |
  | Month | the small month with its dots, without today's events under it |
  | Lights | smaller pills with the room's name only (the fill still shows how bright) |
  | Lists | a tile per list (Full: every thing, with a box to tick it off) |
  | Services | six at most with their times, problems first, then "All N"; a sort picker |
  | Servers | a line a server: CPU, memory and disk as numbers, no bars |
  | Proxmox | a row a guest, running or stopped, without CPU and memory |
  | Backups | "fine", or when it ran for one that is not |
  | Ad blocking | the ring and the share blocked, without the counts and the top blocked |
  | Jellyfin and Plex | what and where, a line each, without the poster, bar and times |
  | Downloads | the first three, without bars and what is coming this week |
  | Bookmarks | the names as a row of links, without the tiles |
  | Energy | using now and today, without the cost; the UPS only when it is on battery |
  | Model queue | what has the model now and the first three in line, not what ran lately |
  | Network | down and up only |
  | Cameras | the first two snapshots, without the note |
  | Agents today | each agent and how many messages today |
  | Music | the song and the artist on a line, with play or pause only |

  The Las Vegas sign lives in the title band, not on the board, and has no sizes.
- **Each widget's own minimum size**, Compact and Full, in pixels (`MIN` in `gateway/ui/home-grid.js`), turned into
  columns for the board's width (a minimum is more columns on a small screen). Measured, not guessed: the screen check
  `tests/ui/checks/widget_minimums.mjs` draws every widget with real-looking content at widths from 160 to 640 px and keeps
  the narrowest from which nothing more spills out, is cut off or wraps onto more lines than with room; the height shows
  what the widget is for at that width (all of a fixed-shape widget, the first rows of a list). The check fails when a
  widget no longer fits its own minimum; `MEASURE=1 node tests/ui/checks/widget_minimums.mjs out` (with `serve.py`
  running) prints a new table. A widget is never smaller than its minimum: not by its corner, not by Alt+arrows, and a
  place saved before (or a Compact widget turned Full) grows to it.
- **Weather in more than one place** (24 Nov): Edit › **Places** lists your places in order, each with ↑ ↓ ✕, and finds
  another by name (up to 8; `weather_places`, a list of `{name, lat, lon}`). Weather shows a row a place, each with its
  own now, today and tomorrow, in that order. Someone who chose one town before keeps it, as the first. `GET
  /api/v2/weather` answers `{"places": [...]}` in your order (one that cannot be read says so; the others still show),
  with the first place's numbers at the top as well. Only each town's position, rounded to about a kilometre, goes to
  Open-Meteo, and each place is kept 20 minutes whoever asks.
- **While dragging or resizing**: a dashed ghost where the widget will land, the 12 columns faintly, and a guide line
  wherever one of its edges lines up with another widget's (or the board's edge).
- **Tidy up** (beside Reset layout, desktop only): everything packed neatly in the same order. The board is cut into equal
  tracks (the screen's usual widget width: 6 columns on a laptop, 4 on 1920, 3 on a very wide screen), each widget is made
  a whole number of tracks wide (the nearest to its width, never under its minimum), then, in order, goes to the highest
  free spot that still comes after the one before it. Heights you set are kept.
- **Agents today**: each agent opens its chat (`#/chat/<agent>`), by tap, click or Enter; not while arranging.

## The same board on the Models page (8 Dec)

The Models page's blocks (each local model, The model now, Replies this week, Who answers, Model PC, Testing ground,
Local vs cloud, and the totals and charts when a paid provider is on) are arranged the same way, so each person sets
the page up as they want it. The grid itself was taken out of `home.js` into `gateway/ui/board.js` (`freeGrid`: places,
drag, resize corners, guides, Tidy up, Reset layout, the layout kept per person and re-tidied at another width); Home
uses it with its own edit bars, sizes and phone list, exactly as before. `arrangeable` in the same file is a whole
simple board built on it, for a screen whose blocks are only moved and resized (no Compact / Full, nothing added or
taken off):

- **Edit**, top right of the page (Done while arranging, with **Tidy up** and **Reset layout** on a wide screen).
- **1100 px and up**: the 12-column grid. Drag a block by its handle (shown as the pointer comes over it), resize it by
  its corner, or use the handle with the keyboard (arrows move, Alt+arrows resize). The others make room.
- **Narrower** (a phone): a list; each block has its name with **↑** and **↓** while arranging.
- Kept with the login: `models_grid` (places), `models_grid_width`, `models_order` (the list's order; it follows what
  was arranged on the grid, reading down then across). The server accepts short plain block names, not a fixed list:
  a local model's block is named by its address (`server-192-0-2-10-8080`).
- **Fitted to what a block shows** (8 Dec, `fitPx`; `BLOCK_FIT` in `gateway/ui/models.js`): with nothing arranged, and
  after **Tidy up**, each block has the width that suits it, in quarters of the board, and its own height, so short
  blocks sit side by side instead of each taking the whole width.
- **On a block's edit bar**: **−** and **+** (a quarter narrower or wider), **Fit** (its own height again), **Fold**
  (one line: its name and what it says now; the line opens it again, **Fold all** does every block) and **Hide** (✕, off
  the page). As on Home, a block is on the page only once it was added: the page starts with the status words and one
  line ("Choose blocks", "Add all"), and while arranging a tray lists what can be added ("Add: + name"). Kept with the
  login: `models_folded`, `models_shown`. While arranging, the whole block picks up, not only its handle.
- **Edit itself** is in the title's strip at its right, as on Home; on a phone it is a pencil in the top bar beside
  the title (no row of its own).
- Shorter blocks on the Models page: Pause the model is a block of its own (`pause`), Loaded with is one line until
  opened (remembered on the device), the queue's rule is behind its ⓘ with three rows of Lately until more is asked
  for, and the testing ground shows the last night with earlier ones behind a line.
  Checked by `tests/ui/checks/models_tidy_fold.mjs`. No block can be made narrower than its content needs (`BLOCK_MIN` in `gateway/ui/models.js`, checked by
  `tests/ui/checks/models_arrange.mjs`).
- The page redraws every minute: each block keeps its container, so its place, a drag under way and the queue card's
  own refresh are not disturbed (no redraw happens while a block is being dragged or resized).
