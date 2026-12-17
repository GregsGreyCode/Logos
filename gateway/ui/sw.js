// Logos service worker (F37): shows phone notifications pushed by the dashboard (gateway/push.py)
// and opens the chat when one is tapped.
// It also keeps a copy of the app itself (the page, its code and pictures; never any data from /api or
// Matrix), so that with the server out of reach (Tailscale off, 23 Nov) the app still opens and
// says so, instead of the browser's own error page. The network always comes first: the copy is used
// only when the server does not answer, so the app never runs old code while the server is there.
// (What makes opening quick is not this copy but the browser's own: the app's files have their build's name in
// their address and are kept for good under it, so asking "the network" for one is answered on the spot.)
const SHELL = 'logos-shell-2';   // 2 (5 Dec): the files moved under their build's name; the copies kept at the plain addresses go
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k.startsWith('logos-shell-') && k !== SHELL) await caches.delete(k);
  await self.clients.claim();
})()));

// The page has two addresses: / and /calendar (the Calendar app's entry, 4 Dec), each kept as its own copy.
const PAGES = ['/', '/calendar'];
const isShell = (url) => url.origin === self.location.origin
  && (PAGES.includes(url.pathname) || url.pathname.startsWith('/ui/') || url.pathname.startsWith('/static/'));

const sameFile = (a, b) => {
  const tag = (r) => r.headers.get('ETag'), lm = (r) => `${r.headers.get('Last-Modified')}|${r.headers.get('Content-Length')}`;
  return tag(a) ? tag(a) === tag(b) : !!a.headers.get('Last-Modified') && lm(a) === lm(b);
};
// Keeping the copy must never cost the answer (5 Dec): on a phone with no room left the put fails, and that is all.
async function keepCopy(key, r, url) {
  const c = await caches.open(SHELL);
  const kept = await c.match(key);
  if (kept && (/^\/ui\/v\/[0-9a-f]+\//.test(url.pathname) || sameFile(kept, r))) return;
  await c.put(key, r);
  // The app's files are asked for under their build's name (/ui/v/<name>/…, gateway/shell_files.py). When a new
  // build's first script has arrived, the copies kept from earlier builds are no longer needed.
  const build = (url.pathname.match(/^\/ui\/v\/([0-9a-f]+)\/app\.js$/) || [])[1];
  if (build) {
    for (const k of await c.keys()) {
      const other = (new URL(k.url).pathname.match(/^\/ui\/v\/([0-9a-f]+)\//) || [])[1];
      if (other && other !== build) await c.delete(k);
    }
  }
}

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (!isShell(url)) return;
  const key = PAGES.includes(url.pathname) ? url.pathname : req;   // each page is one copy, whatever its #
  e.respondWith((async () => {
    // The answer goes to the page as soon as it comes; the copy is kept afterwards (17 Dec: each file waited for its
    // copy to be written first, the chat's 8 MB encryption module too, on every opening), and only when it changed: a
    // file under a build's name never does, any other one when its tag (or time and size) differs from the copy's.
    const net = fetch(req).then((r) => {
      if (r.ok && !r.redirected && r.type === 'basic') e.waitUntil(keepCopy(key, r.clone(), url).catch(() => {}));
      return r;
    });
    // The page itself: if the server is slow to answer at all (no route to it), use the copy after 4 s.
    const wait = req.mode === 'navigate' ? 4000 : 0;
    try {
      if (!wait) return await net;
      return await Promise.race([net, new Promise((_, no) => setTimeout(() => no(new Error('slow')), wait))]);
    } catch (err) {
      const kept = await caches.match(key);
      if (kept) { e.waitUntil(net.catch(() => {})); return kept; }
      return net;
    }
  })());
});

// ── phone notifications ────────────────────────────────────────────────────────────────────────────────
// No notification for a chat you are looking at (1 Dec: an agent answered while he was in that chat, and the
// notification appeared anyway and stayed until he closed the app). When a push arrives, each open Logos window that
// is on screen is asked (a MessageChannel, at most ASK_MS) whether it is showing that very chat (or, for a
// Notifications item, the Notifications screen) and has the focus (push.js answers). If one is, nothing is shown.
// Why skipping is safe with userVisibleOnly: Chrome (desktop and Android, an installed app included) asks for a
// notification only when none is shown AND no window of the site is visible in the foreground; with the window in
// front it accepts a push that shows nothing. (Showing one and closing it at once does not help: Chrome counts the
// notifications still open when the push is handled, so a closed one counts as none.) In the rare case it still
// wants one, Chrome itself shows "This site has been updated in the background" under the tag
// user_visible_auto_notification; the page closes that too when it clears a chat (push.js clearRoom).
// Every notification carries its chat as its tag, so a new one replaces the last from the same chat (no stack).
const ASK_MS = 450;
const tagOf = (m) => String((m && m.room) || 'logos');
// Pure: whether to show `m`, given what the windows on screen answered ({ showing: true|false } each, or null for
// a window that did not answer in time). Shown unless one says it is showing exactly that chat, in front.
function shouldShow(m, answers) {
  if (!m || m.clear) return false;
  return !(answers || []).some((a) => a && a.showing === true);
}
function ask(win, m) {
  return new Promise((done) => {
    let over = false, ch = null;
    const finish = (v) => { if (!over) { over = true; try { ch && ch.port1.close(); } catch (err) { /* closed */ } done(v); } };
    try {
      ch = new MessageChannel();
      ch.port1.onmessage = (ev) => finish(ev.data || null);
      win.postMessage({ type: 'logos-showing', room: (m && m.room) || '', link: (m && m.link) || '' }, [ch.port2]);
    } catch (err) { finish(null); }
    setTimeout(() => finish(null), ASK_MS);
  });
}
// A push that takes an alert back (14 Dec: a draft sent from the mail app is no longer "ready to send"):
// `clear` is the tag of the notification to close. Nothing is shown.
async function onClear(m) {
  const tag = String(m.clear || '');
  if (!tag) return false;
  for (const n of await self.registration.getNotifications({ tag }).catch(() => [])) n.close();
  return false;
}
async function onPush(m) {
  if (m && m.clear) return onClear(m);
  const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true }).catch(() => []);
  const front = wins.filter((w) => w.visibilityState === 'visible');
  // An open page is told too: the chat should be getting that message, and if it is not, it starts over (mx.js pushed).
  for (const w of front) { try { w.postMessage({ type: 'logos-push', room: m.room || '' }); } catch (err) { /* gone */ } }
  const answers = await Promise.all(front.map((w) => ask(w, m)));
  if (!shouldShow(m, answers)) return false;
  await self.registration.showNotification(m.title || 'Logos', {
    body: m.body || 'New message',
    tag: tagOf(m),
    renotify: true,
    icon: '/static/apple-touch-icon.png',
    // The small status-bar icon: Android draws it from the alpha of a one-colour image; without it Chrome
    // shows a plain bell (22 Nov).
    badge: '/static/badge-96.png',
    data: { link: m.link || '#/home', room: m.room || '' },
  });
  return true;
}
self.__logosPush = { shouldShow, tagOf, onPush, onClear };          // for the checks (tests/ui/checks/sw_push.mjs)

self.addEventListener('push', (e) => {
  let m = {};
  try { m = e.data ? e.data.json() : {}; } catch (err) { m = {}; }
  e.waitUntil(onPush(m));
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const link = (e.notification.data && e.notification.data.link) || '#/home';
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    // An open Logos is brought forward and told where to go (push.js 'logos-open': its hash, e.g. the chat at that
    // message, #/chat/room/<room>?event=<id>), not a second window: the one in front first, then any.
    const ours = wins.filter((w) => new URL(w.url).origin === self.location.origin);
    const open = ours.find((w) => w.focused) || ours.find((w) => w.visibilityState === 'visible') || ours[0];
    if (open) {
      await open.focus();
      open.postMessage({ type: 'logos-open', link, room: (e.notification.data && e.notification.data.room) || '' });
      return;
    }
    await self.clients.openWindow(`/${link}`);
  })());
});
