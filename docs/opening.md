# How the app opens quickly

Opening Logos on a phone means the browser getting the app itself (about a hundred small files: scripts, styles,
fonts) and then the data for the first screen. Four things keep the first part short. All of it is in
`gateway/shell_files.py`; none of it touches data.

**Compressed.** Scripts, styles, pages and the encryption module go out gzip-compressed to a browser that accepts
it (every current one): about a third of the size. Each compressed copy is made once and kept in memory until the
file changes. Fonts and pictures are already compressed and go out as they are.

**Asked for at once.** The app's page names every script the first screen needs (`<link rel="modulepreload">`), so
the browser asks for them together instead of finding them one layer of `import` at a time. The list is read from
the scripts themselves each time one changes (everything `app.js` imports and what those import; not what a
screen asks for later with `import()`), so there is no list to keep up by hand.

**Kept between openings.** Every address the page loads carries the name of the build: `/ui/v/<name>/app.js`. The
name is made from the files (their times and sizes), so it changes when any file does and stays the same across a
restart. The scripts import one another by relative paths, so the whole app loads from under that one name. Under
the current name a file is sent with `Cache-Control: immutable`: the browser keeps it and does not ask again. So
opening the app again asks the server for the page and the data, not for a hundred files.

- **A new version is all new.** After an update the page names a new build, and every file is fetched under that
  name. Old and new files cannot be mixed.
- **A page from before the update** that asks late for one more file under the old name gets today's file, marked
  not to be kept. It is told about the update the usual way (docs/whats-new.md, "After an update").
- **The plain addresses** (`/ui/app.js`) still work and are asked about every time: the sign-in page
  and the service worker use them.
- **The service worker** (`gateway/ui/sw.js`) keeps its own copy of the app only for when the server is out of
  reach. When a new build's first script arrives it drops the copies of earlier builds.

**Straight to the app.** A session lasts 15 minutes and is renewed for a week. On a device that signed in within
the week, the app's page is sent at once (it is code, no data) and the app renews the session with its first
question, with no detour through the sign-in page. Signed out, or never signed in: the sign-in page. No data is ever
sent without a session.

**Each screen when it is first opened.** Only Home and what it draws from (the Calendar's script, for Home's Today and
Month; Notifications', for the bell) load with the app. Every other screen (Agents and the chats, Lists, Brain,
Routines, Settings, Skills, People, Models, Claude Advisor) has its script, and what only it uses, loaded the first
time it is opened (`LATER` in `gateway/ui/app.js`: an `import()` each; the line along the top shows meanwhile). The
style sheets only those screens use (an agent's Activity and Vault, the Brain, Settings › Permissions and Households,
People's admin actions) come with the first of them, each put back in the place it had in the page. Once the first
screen is in, the others load quietly one at a time while the phone is idle (your tabs first; not on a connection
set to save data), so a screen is usually there before it is asked for, and the service worker keeps them for when
the server is out of reach. They are under the build's name like everything else, so they are kept and
compressed the same way. If one cannot be loaded (the server out of reach, or updated since the page loaded, so its
files no longer fit): updated, the page starts over on the new version; else the screen says so, with Try again.

While the scripts load, the logo breathes lightly in the middle of the page (a style in the page itself; still for
someone who asked their device for less motion). The sign-in page's logo does the same while it finds out whether
you are signed in. In the Calendar app (entered at /calendar, or its own host) both are the Calendar's own logo.

## Nothing on the way waits (17 Dec)

A phone took about 11 s to open on Agents with the AI computer off, and a light tapped on Home while Home was loading
lit, went dark, and lit again only when the house had answered. What changed:

- **No question waits for the AI computer.** Whether it is on (`dashboard_api.model_server_up`, and which model is
  loaded) is answered from the last look; when that look is over 20 s old a fresh one is taken in the background, one
  per server at a time. Only the very first look after the dashboard starts is waited for, at most half a second (the
  minute's background check takes one as it starts). A computer that is off took 3 s per look, and Home, Agents and the
  logo's activity each waited for one.
- **More threads for blocking reads.** The dashboard's thread pool (`asyncio.to_thread`) has 48 threads, not
  Python's default of the CPU count + 4, so a light switched while a page's first questions are being answered does not
  wait its turn.
- **The first data is asked for by the page itself.** A small script in the page asks for your account, and for what
  the screen you open on shows first (a chat's agents; Home's day and Notifications), before the hundred scripts are
  in. The app takes each answer once (`util.js` `api`); an answer that is not a 200 is dropped and asked again the
  usual way (a session to renew).
- **A chat draws from this device first.** The agent list and the last 40 rows of the last 8 chats opened are kept on
  the device (`cache.js`, as Home's and Notifications' copies are: only what this person was shown, cleared when they
  sign out, when someone else signs in, and when chat is disconnected on this device). A chat opened again draws them at
  once, read only, while the chat library starts; the live chat replaces them. Pictures and voice held only in a page's
  memory are left out.
- **The chat starts sooner.** On a page that opens on a chat, the chat library and its encryption module start loading
  before the app knows who is signed in (`mx.warm`), and the chat connects as soon as it does, not once the chat's
  screen has drawn. On a phone the library and its encryption take about 4 s of a slowed CPU (see Measuring).
- **A control acts at once and stays as asked.** Home's lights show the new state on the tap, send it at once, and every
  drawing of the lights (Home draws itself twice as it opens: from its last copy, then fresh) shows each room as asked
  until the house has answered; an answer the house gave before the latest request was sent is not drawn. If the house
  says no, the room goes back to how it was, with the reason. A list item being ticked off is not drawn again under it.
- **The service worker hands each file over at once.** It used to write its copy of each file before giving it to the
  page, the chat's 8 MB encryption module too, on every opening. Now the file goes to the page as it comes, and the copy
  is written afterwards, only when it changed (a file under a build's name never does; any other when its tag differs).
- **The Agents screen's line along the top** ends once the agents are drawn, not once the chat has started.

## Motion

Two settings decide what moves, and nothing else does. Settings › Agent movement (Full, Calm, Still) governs the agents' circles
(drifting, bouncing, throwing, shaking, gliding, the waking words) and their own marks (the sleeping and reply marks). Still also
quiets the Agents page's own slides (the Agents and Groups panes, the stage's height and the recording guide) and the header
logo's busy colour cycle. Settings › Animations
(on or off) governs everything else: slides, swipes, fades, spinners, loading placeholders, and the header logo's busy colour cycle.
A device's own reduce-motion setting (battery saver, Remove animations) changes none of this: with Calm or Full the circles move,
with Animations on the screens slide. The defaults are Calm and Animations on. Only the sign-in page and the first splash, shown
before any setting is known, follow the device.

## Measuring

`tests/ui/measure/run.sh` opens the app in a real browser on a slowed connection, with this serving in front of
the screen checks' stand-in server, and prints the times (`plain` as its argument: nothing compressed, no list of scripts in the page, to compare).
`tests/ui/measure/run.sh versions` checks that files are kept between openings, all replaced after a change, and
never mixed. It needs Python with aiohttp (`PY=…`) as well as what the screen checks need.

`FILES=1` prints what a first open fetched.

`SCRIPT=start.mjs tests/ui/measure/run.sh` (with `DELAYS` for `front.py`) opens a chat and
Home cold and again on a phone with its CPU slowed 4x, then goes from a chat to Home and taps a light: when it shows its
new state, when its request goes out, and whether it was ever shown back off. `DELAYS='{"/api/v2/home": 3150}'` makes the
stand-in server answer that late, as the real one did with the AI computer off. `SCRIPT=mx_start.mjs` times the
real chat library and its encryption starting (no server).

The stand-in server answers the data at once, and the browser reaches it over HTTP/1.1; a real phone goes through
the proxy over HTTP/2 and waits for real data, so its numbers differ. The proportions are what to read.

## Not done

- After any change to the app's files, every file is fetched again, not only the changed ones.
- The Matrix library (`/ui/vendor/matrix/matrix.js`) is asked for by its plain address, so the browser asks
  whether it changed on each opening (one short answer; it does not hold up Home).
