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
    // The page itself: if the server is slow to answer at all (no route to it), use the copy after 4 s. A file under its
    // build's name is the same file whoever gives it: its copy after 2.5 s (a connection that died never answers).
    const wait = req.mode === 'navigate' ? 4000 : /^\/ui\/v\/[0-9a-f]+\//.test(url.pathname) ? 2500 : 0;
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
// A ringing timer's alert (18 Dec): a tap stops it from here, before any page opens. `stop` is where to say so and
// this ring's own word (gateway/timers_api.py handle_alert_stop); only a timers address of this site is ever called.
const STOP_MS = 3500;
const STOP_PATH = /^\/api\/v2\/timers\/[\w-]{1,80}\/stop-from-alert$/;
function stopOf(m) {
  const s = m && m.stop;
  return s && typeof s.path === 'string' && STOP_PATH.test(s.path) && typeof s.word === 'string' && s.word ? { path: s.path, word: s.word } : null;
}
async function stopFromAlert(stop) {
  try {
    // Within STOP_MS in all: a browser lets a tap open a window only for a few seconds, and that is the fallback.
    const stopAt = new AbortController();
    setTimeout(() => stopAt.abort(), STOP_MS);
    const say = () => fetch(stop.path, { method: 'POST', credentials: 'same-origin', signal: stopAt.signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ word: stop.word }) });
    let r = await say();
    // The short sign-in has run out (it lasts minutes; the page renews it as it goes): renewed here the same way, once.
    if (r.status === 401 && (await fetch('/auth/refresh', { method: 'POST', credentials: 'same-origin', signal: stopAt.signal })).ok) r = await say();
    return r.ok || r.status === 409;          // 409: stopped already (the speaker, another phone)
  } catch (err) { return false; }
}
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
  // One tag, or several in one push (looking at Notifications takes back all that are out).
  for (const tag of (Array.isArray(m.clear) ? m.clear : [m.clear]).map((t) => String(t || '')).filter(Boolean)) {
    for (const n of await self.registration.getNotifications({ tag }).catch(() => [])) n.close();
  }
  return false;
}
// This chat's latest alert: when, and which conversation it is in ("main", a thread's id, or none when not told), kept for the
// page to open the chat on it without waiting for the chat library (chat-open.js). Kept as the page keeps its other copies
// (cache.js, seal.js): sealed with the device's key in the same IndexedDB store, under the name `alert:<room>`; with no key there
// (nobody signed in here, or no sealed store) nothing is kept. Only chat rooms (their ids start with "!"; other alerts are
// tagged otherwise), the newest NOTED_ROOMS of them. Failure-safe: the page then goes by what it kept.
const NOTED_ROOMS = 50;
const idb = (r) => new Promise((ok, no) => { r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
function openStore() {            // the page's database as it is: never made here
  return new Promise((ok, no) => {
    const r = self.indexedDB.open('logos-device');
    r.onupgradeneeded = () => { r.transaction.abort(); };
    r.onsuccess = () => ok(r.result);
    r.onerror = () => no(r.error);
  });
}
const enc = new TextEncoder();
async function sealed(key, label, text) {
  const iv = self.crypto.getRandomValues(new Uint8Array(12));
  return { iv, data: await self.crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: enc.encode(label) }, key, enc.encode(text)) };
}
async function opened(key, label, box) {
  return new TextDecoder().decode(await self.crypto.subtle.decrypt({ name: 'AES-GCM', iv: box.iv, additionalData: enc.encode(label) }, key, box.data));
}
async function noteAlert(m, at) {
  let db = null;
  try {
    db = await openStore();
    const rec = await idb(db.transaction('keys').objectStore('keys').get('cache'));
    if (!rec || !rec.key) return;
    const name = `alert:${m.room}`;
    const box = await sealed(rec.key, name, JSON.stringify({ t: at, v: { at, conv: typeof m.conv === 'string' ? m.conv : null } }));
    const t = db.transaction('copies', 'readwrite');
    t.objectStore('copies').put(box, name);
    await new Promise((ok, no) => { t.oncomplete = ok; t.onerror = t.onabort = () => no(t.error); });
    const store = db.transaction('copies').objectStore('copies');
    const [names, boxes] = await Promise.all([idb(store.getAllKeys()), idb(store.getAll())]);
    const noted = names.map((n, k) => [n, boxes[k]]).filter(([n]) => String(n).startsWith('alert:'));
    if (noted.length > NOTED_ROOMS) {
      const ats = await Promise.all(noted.map(async ([n, b]) => { try { return [n, Number(JSON.parse(await opened(rec.key, n, b)).t) || 0]; } catch (err) { return [n, 0]; } }));
      const t2 = db.transaction('copies', 'readwrite');
      for (const [n] of ats.sort((a, b) => a[1] - b[1]).slice(0, noted.length - NOTED_ROOMS)) t2.objectStore('copies').delete(n);
      await new Promise((ok) => { t2.oncomplete = ok; t2.onerror = t2.onabort = ok; });
    }
    // Every window is told, on screen or not: its own copy in memory is what an opening reads.
    for (const w of await self.clients.matchAll({ type: 'window', includeUncontrolled: true }).catch(() => [])) {
      try { w.postMessage({ type: 'logos-alert', room: m.room, at, conv: typeof m.conv === 'string' ? m.conv : null }); } catch (err) { /* gone */ }
    }
  } catch (err) { /* nothing noted */ } finally { try { db && db.close(); } catch (err) { /* closed */ } }
}
async function onPush(m) {
  if (m && m.clear) return onClear(m);
  const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true }).catch(() => []);
  const front = wins.filter((w) => w.visibilityState === 'visible');
  // An open page is told too: the chat should be getting that message, and if it is not, it starts over (mx.js pushed).
  for (const w of front) { try { w.postMessage({ type: 'logos-push', room: m.room || '' }); } catch (err) { /* gone */ } }
  const answers = await Promise.all(front.map((w) => ask(w, m)));
  // Noted beside the notification, not before it; not for a chat the person is looking at (it is read as it comes: an alert held
  // until a streamed answer was finished would otherwise send the next opening to a conversation already read).
  const noted = m && typeof m.room === 'string' && m.room.startsWith('!') && !answers.some((a) => a && a.showing === true) ? noteAlert(m, Date.now()) : null;
  if (!shouldShow(m, answers)) { await noted; return false; }
  await self.registration.showNotification(m.title || 'Logos', {
    body: m.body || 'New message',
    tag: tagOf(m),
    renotify: true,
    icon: '/static/apple-touch-icon.png',
    // The small status-bar icon: Android draws it from the alpha of a one-colour image; without it Chrome
    // shows a plain bell (22 Nov).
    badge: '/static/badge-96.png',
    data: { link: m.link || '#/home', room: m.room || '', stop: stopOf(m) },
  });
  await noted;
  return true;
}
// The phone's subscription ended or was swapped (gateway/push.py: "gone"): a new one is made here and given to Logos under the
// same pushkey, so the Matrix account needs no change and no page has to be open. Run when the browser says it changed, and
// when it lets the worker look in (periodicsync, push.js lookIn). What the page kept (push.js forWorker) says which phone
// this is; one Logos does not know for whoever is signed in is left alone: turned off, or another person's.
const PUSH_KEPT = 'logos-push';
async function renewPush(given = null) {
  const c = await caches.open(PUSH_KEPT), box = await c.match('/push-kept');
  const kept = box && await box.json();
  if (!kept || !kept.pushkey) return 'off';
  const call = async (path, body) => {
    const say = () => fetch(path, { credentials: 'same-origin', ...(body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) });
    let r = await say();
    if (r.status === 401 && (await fetch('/auth/refresh', { method: 'POST', credentials: 'same-origin' })).ok) r = await say();
    if (!r.ok) throw new Error(`${path} ${r.status}`);
    return r.json();
  };
  const info = await call('/api/v2/push');
  const mine = (d) => d.pushkey === kept.pushkey;
  const gone = (info.gone || []).find(mine), known = (info.devices || []).some(mine);
  if (!gone && !known) return 'unknown';
  const pm = self.registration.pushManager;
  let sub = given || await pm.getSubscription();
  if (sub && gone && sub.endpoint === gone.endpoint) { await sub.unsubscribe().catch(() => {}); sub = null; }
  if (sub && known && sub.endpoint === kept.endpoint) return 'fine';
  if (!sub) {
    const raw = atob(info.public_key.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (info.public_key.length % 4)) % 4));
    sub = await pm.subscribe({ userVisibleOnly: true, applicationServerKey: Uint8Array.from(raw, (ch) => ch.charCodeAt(0)) });
  }
  await call('/api/v2/push/renew', { pushkey: kept.pushkey, subscription: sub.toJSON() });
  await c.put('/push-kept', new Response(JSON.stringify({ pushkey: kept.pushkey, endpoint: sub.endpoint })));
  return 'renewed';
}
self.addEventListener('pushsubscriptionchange', (e) => e.waitUntil(renewPush(e.newSubscription || null).catch(() => {})));
self.addEventListener('periodicsync', (e) => { if (e.tag === 'logos-push') e.waitUntil(renewPush().catch(() => {})); });

self.__logosPush = { renewPush, shouldShow, tagOf, onPush, onClear, noteAlert, stopOf, stopFromAlert };          // for the checks (tests/ui/checks/sw_push.mjs)

self.addEventListener('push', (e) => {
  let m = {};
  try { m = e.data ? e.data.json() : {}; } catch (err) { m = {}; }
  e.waitUntil(onPush(m));
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const link = (e.notification.data && e.notification.data.link) || '#/home';
  const stop = e.notification.data && e.notification.data.stop;
  e.waitUntil((async () => {
    // A ringing timer: the tap stops it, and that is all. Only when that could not be done (signed out, no network)
    // does Logos open on Notifications, where its Stop button is.
    if (stop && await stopFromAlert(stop)) return;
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
