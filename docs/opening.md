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

## Measuring

`tests/ui/measure/run.sh` opens the app in a real browser on a slowed connection, with this serving in front of
the screen checks' stand-in server, and prints the times (`plain` as its argument: nothing compressed, no list of scripts in the page, to compare).
`tests/ui/measure/run.sh versions` checks that files are kept between openings, all replaced after a change, and
never mixed. It needs Python with aiohttp (`PY=…`) as well as what the screen checks need.

`FILES=1` prints what a first open fetched.

The stand-in server answers the data at once, and the browser reaches it over HTTP/1.1; a real phone goes through
the proxy over HTTP/2 and waits for real data, so its numbers differ. The proportions are what to read.

## Not done

- After any change to the app's files, every file is fetched again, not only the changed ones.
- The Matrix library (`/ui/vendor/matrix/matrix.js`) is asked for by its plain address, so the browser asks
  whether it changed on each opening (one short answer; it does not hold up Home).
