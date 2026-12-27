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

## Kept sealed, the chat kept, Send at once (18 Dec)

- **The device's copies are encrypted.** Everything `cache.js` keeps (Home's and Notifications' last copies, the Calendar's
  months, the agent list, the chats' last rows, messages waiting to be sent) is no longer in `localStorage` as plain text.
  It is in IndexedDB (`logos-device`), each copy encrypted (AES-GCM, `seal.js`) with a key made in this browser that the
  browser will not hand out (a non-extractable `CryptoKey`, stored in the same database). The page reads and decrypts
  them all once as it opens, alongside its first questions, and hands them to the screens only after the server has
  said who is signed in and that the session is not locked; screens read them from memory, so drawing from a copy
  stays instant. The plain copies from before are deleted on the first opening,
  not carried over.
- **The chat's sync is kept between openings.** Every opening used to ask the chat server for everything (a full
  sync). The chat library's own store (`IndexedDBStore`) now keeps what the syncs brought and where to go on from (the
  sync token), sealed the same way under a key of its own (`mx-store.js`); an opening draws from it and asks only for
  what is new. Off on one device with `localStorage['logos.chat.keep-sync'] = 'off'`.
- **The chat library and its encryption run after the screen is drawn.** Running the library is one long stretch of the
  phone's main thread (about 0.4 s with the CPU slowed 4x) and starting its encryption another (about 0.15 s; compiling
  the encryption module itself happens off the main thread). On a page that opens on a chat they came just before the
  chat's first drawing. Now the page only fetches them early (`mx.warm`: a module preload, and the encryption module's
  file into the browser's cache) and runs them once the chat's copy is on the screen (`mx.screenDrawn`, or 2.5 s at
  most). On Home the chat is started when the phone is idle (at most 4 s after Home is in), not 0.3 s after. The
  library cannot run in a worker (its encryption and the screens share it), so the stretches remain; they no longer
  sit between opening and the first drawing.
- **A chat opens on what is new.** Where the device receives a chat's alerts, which conversation an agent's chat opens on
  (the conversation with the newest unread message, Main when nothing is unread) is known from two small sealed copies read
  into memory as the page opens, so the chat is drawn from its own device copy, Main's or the conversation's, with nothing
  waited for ([matrix-chat.md](matrix-chat.md)). Elsewhere it opens Main.
- **Send works at once.** A message sent while the chat is still connecting waits under the messages, "Waiting to
  send…", in order, and goes as soon as the chat is connected, one after the other. Once the chat library has it, it
  is the library's (its "sending…", its ! and retry) and leaves the waiting list, so it is never sent twice. Until then
  it is kept with the copies (sealed), so a page that starts over sends it after. If it cannot go (no chat with that
  agent yet, this device cannot connect, not in the group any more) it says so, with Send again and Back to the box.
  Files wait too, while the page is open.

### What is kept on the device, and against what

| What | Where | How |
| --- | --- | --- |
| Home's, Notifications' and the Calendar's last copies, the agent list, the last 40 rows of the last 8 chats, messages waiting to be sent | IndexedDB `logos-device`, store `copies` | each encrypted with the key `cache`; the name of each copy (an address such as `/api/v2/weather`, or `chatlog:<agent>:main`) is not |
| Where each agent's chat opens (`chat.open.<agent>`: the room, the conversation with the newest unread message or none, when) and the newest chat alert per chat room (`alert:<room>`: when, and the conversation it is in) | IndexedDB `logos-device`, store `copies` | each encrypted with the key `cache`; the name shows the room id in plain text, as the chats' copies' names do. The service worker also uses the device key to write the alert note while the app is closed or locked, and reads nothing else |
| The chat's sync: per chat its state (name, who is in it and their names, settings), its last 50 events as the server sent them (in an encrypted chat: still encrypted, never the words the page decrypts; in a chat without encryption: the words), read marks and unread counts; your chat account data (which chats are direct, notification rules, the secret-storage entries, which are themselves encrypted with your recovery key) | IndexedDB `logos-device`, store `sync` | one encrypted copy, with the key `sync`, and the version of the chat library it was made by |
| The two keys | IndexedDB `logos-device`, store `keys` | non-extractable AES-GCM keys, each with whose it is (a hash of the account name) |
| The chat's own encryption keys and its record of devices | IndexedDB `logos-<chat account>…` (the library's encryption store) | as before: not encrypted by Logos (see below) |
| What is typed and not sent (drafts), which screen to open on, the phone's tabs, view settings | `localStorage` | as before, in plain text |

**What it protects against:** someone reading the browser's stored data without running Logos in it: a copy of the
phone's or computer's browser profile, a backup of it, a tool that lists a site's storage. The copies can only be
read by code running in this browser, on this site, which the key never leaves. And deleting the key makes every
copy made with it unreadable, also pieces of one left behind on the disk.

**What it does not protect against:** someone using the app itself: anyone who can open Logos on the device, signed in
and unlocked, sees what it shows. Code running in the page (a malicious browser extension with access to the site)
could use the key as the page does. Someone who takes the whole browser profile while you are signed in holds the
encrypted copies and the key together; how well a browser protects its stored keys on disk depends on the browser and
the device (the phone's own lock and disk encryption are what stand in the way then).

**The app lock:** nothing kept reaches a screen before the server has answered that the session is signed in and not
locked (and that it is the same person's), so a locked app draws nothing from the device's copies. They are decrypted
into the page's memory as it opens, and stay there until it is closed, also while the lock screen is over it.

**Deleted:** at sign out (the keys and every copy, where each chat opens and the noted alerts included, the chat's too; the chat stays connected unless you also disconnect
it, and then syncs in full once); when someone else signs in on the browser (the last person's copies and key go
before anything is drawn); when chat is disconnected on the device (the chats' rows, where each chat opens, the noted alerts, and the chat's sync, with its
key); a chat copy also when the server no longer takes its sync token (the chat starts over once nothing typed
would be lost, with a full sync), and when the chat stalled for minutes and the page starts over.

**Not done:** the chat library's own encryption store (`logos-<chat account>…`, holding this device's chat keys) is not
encrypted by Logos. The library can encrypt it with a key given when it opens (`initRustCrypto({ storageKey })`), but
a store made without one cannot be opened with one: adding it would mean every device connecting its chat again, so
it is left as it is. Drafts and the "waiting for a reply" note stay in `localStorage` in plain text.

## Motion

Two settings decide what moves, and nothing else does. Settings › Agent movement (Full, Calm, Still) governs the agents' circles
(drifting, bouncing, throwing, shaking, gliding, the waking words) and their own marks (the sleeping and reply marks). Still also
quiets the Agents page's own slides (the Agents and Groups panes, the stage's height and the recording guide) and the header
logo's busy colour cycle. Settings › Animations
(on or off) governs everything else: slides, swipes, fades, spinners, loading placeholders, and the header logo's busy colour cycle.
A device's own reduce-motion setting (battery saver, Remove animations) changes none of this: with Calm or Full the circles move,
with Animations on the screens slide. The defaults are Calm and Animations on. Only the sign-in page and the first splash, shown
before any setting is known, follow the device.

A bounce the person made also has a soft sound and a short buzz, growing with the impact (`gateway/ui/bounce-feel.js`; the audio is made ready when a circle is taken in the hand, with the sound on): a bounce of a circle that was thrown or knocked and is still flying at more than twice its drift speed, or one involving a circle held in the hand. The idle drift bounces make neither. Settings › Appearance › Agents screen has a switch for each (Bounce sound, Bounce vibration, saved as `bounce_sound` and `bounce_buzz`, on unless off; the vibration row is drawn only where the browser can vibrate). Both are silent with Still movement and while the page is hidden; at most 12 a second.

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

`SCRIPT=mx_reopen.mjs` (or `node tests/ui/measure/mx_reopen.mjs` with `front.py` running, `PORT=…`) opens a chat with
the real chat library against a stand-in chat server (`tests/ui/mx-standin.mjs`: 12 chats of 60 messages of 700
bytes, the slowed connection applied by the stand-in; `SERVER_MS` makes it take that long to put a full sync
together, as a real server with many chats does): a first opening, an opening again, and Home with taps while the
chat starts behind it. It prints when the copy is drawn, when the chat is live, when the box takes typing, when a
message typed at once reaches the server, the long tasks until live, and whether the opening synced in full.
`KEEP=off` measures with the sync not kept.

18 Dec, phone 412x915, CPU 4x, 150 ms, 9 Mbit/s, median of 3, on a busy machine (runs differ by a few hundred ms):

| | before (v2 at 81264b8b) | after |
| --- | --- | --- |
| Opening again: chat copy drawn | 3.8 s | 4.2 s |
| Opening again: chat live | 7.4 s (server answers a full sync at once); 8.8 s (in 1.5 s) | 7.8 s; 7.8 s |
| Opening again: synced until live | full sync, 235 kB | 0 kB, no full sync |
| Opening again: long tasks until live (blocking time) | 0.74 s | 0.69–0.86 s |
| Message typed as the chat opens | lost: an error on Send (reaches the server never) | waits, reaches the server at 7.4–7.7 s, once |
| Home: lights shown / slowest tap in the 6 s after | 2.3–2.8 s / 40–48 ms | 2.5–2.8 s / 32–48 ms |

What it says: the kept sync saves the full sync and its time on the server (all of it with a server that takes a
while to put one together; a stand-in that answers at once shows no gain in time). The copy is drawn about 0.3 s
later (opening the encrypted copies; most of it is now read as the page starts, in the page itself). Running the
chat library after the first drawing moved its long task out of the way of the first drawing, but the time to live
is set by fetching and starting the library and its encryption (about 3 s of the 7 s), which the page still does.
The stand-in is not the real chat server: with the real one, a full sync of a household with a few months of chats
is larger and slower than this, so the gain there is expected to be larger, not measured.

## When the server does not answer

The first request is asked again until it is answered: after 10 s without an answer, 2 s after an error, and at once when
the app comes back to the screen or the phone comes online. A refusal (4xx) is not asked again. If a try failed, the page
starts over once it is answered, so a kept copy of an older build does not run on, unless it did so in the last two
minutes. A file under its build's name comes from the kept copy, if there is one, after 2.5 s. If the scripts are not in after 30 s on screen, the page looks for the server itself and starts over, twice at most (`gateway/html/app.html`).
A session renewal is waited for 12 s at most, as every request refused for an expired session waits on it.

## Not done

- After any change to the app's files, every file is fetched again, not only the changed ones.
- The Matrix library (`/ui/vendor/matrix/matrix.js`) is asked for by its plain address, so the browser asks
  whether it changed on each opening (one short answer; it does not hold up Home).
