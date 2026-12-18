// This browser as one of your encrypted Matrix devices (story M1). The Matrix files are Logos's own
// pinned copies (gateway/ui/vendor/matrix, story M0); the server is reached through the dashboard
// (/_matrix/..., gateway/matrix_proxy.py). The access token and the device's keys stay in this browser:
// the session in localStorage, the encryption keys in IndexedDB. The Matrix password is used once,
// to sign in, and for signing out other devices; it is never kept.
// The session is kept per dashboard account: a browser only ever uses the Matrix session of whoever
// is signed in to the dashboard (owner, from /api/v2/me), never one a previous person left behind.
import * as reach from './reach.js';
import { forgetWhere } from './cache.js';
import * as kept from './mx-store.js';
import { reloadWhenSafe, reloadFor, wouldLose, held, refreshSession } from './util.js';

const LEGACY = 'logos-mx-session';
let owner = null;
const key = () => `logos-mx-session:${owner}`;
let sdkP = null, client = null, secretKey = null, startP = null;
let storeNow = null;                        // the sealed store the running client keeps its sync in (mx-store.js), if any
let resumedFrom = null;                     // the sync token it went on from, kept from the last opening; null: a full sync
let caughtUpP = null, caughtUpDone = null;  // the first sync answered by the server (not the device's copy)

// Called once the dashboard knows who is signed in (app.js), before any screen uses Matrix.
export function bind(matrixId) {
  owner = matrixId || null;
  channel();                                // hears the other windows about the chat (who has it, below)
  try {
    const old = JSON.parse(localStorage.getItem(LEGACY) || 'null');
    if (old && owner && old.userId === owner && !localStorage.getItem(key())) localStorage.setItem(key(), JSON.stringify(old));
    if (old && (!owner || old.userId === owner)) localStorage.removeItem(LEGACY);
  } catch (e) { /* private window */ }
}

// The chat library, loaded once. A load that fails (the server restarting for an update, a phone between networks)
// is tried again, and is never kept as the answer: until 5 Dec one failed load left the chat saying "could not
// connect (Failed to fetch dynamically imported module)" until the whole page was loaded again. A browser may
// remember that an address failed, so a later try asks under another one; everything gets the library from here,
// so there is only ever one copy of it.
const SDK = '/ui/vendor/matrix/matrix.js';
let sdkTries = 0;
async function loadSdk() {
  for (let i = 0; ; i++) {
    try { return await import(sdkTries ? `${SDK}?again=${sdkTries}` : SDK); }
    catch (e) {
      sdkTries++;
      if (i >= 2) { sdkP = null; throw e; }
      await new Promise((r) => setTimeout(r, 1500 * (i + 1)));
    }
  }
}
export const sdk = () => (sdkP ||= loadSdk());
// The chat library and its encryption module, fetched ahead (17 Dec: on a phone about 1.2 s for the library and 2.5 s
// for the encryption, and only begun once a chat was on screen). For a page that opens on a chat in a browser that has
// a chat session kept: asked for as the app starts, before it knows who is signed in (the library is the same for
// everyone; nothing is started with it). Once only.
// 18 Dec: only fetched here (the library as a module preload, the encryption module's file into the browser's cache),
// not run: running the library is a long stretch of the main thread (about 0.4 s on a slowed phone), and it came just
// before the chat's first drawing. It runs once the screen is drawn (get, below).
let warmed = false;
const CRYPTO_WASM = '/ui/vendor/matrix/crypto/pkg/matrix_sdk_crypto_wasm_bg.wasm';
export function warm() {
  if (warmed) return;
  warmed = true;
  try { if (!Object.keys(localStorage).some((k) => k.startsWith(`${LEGACY}:`))) return; } catch (e) { return; }
  try {
    for (const href of [SDK, '/ui/vendor/matrix/crypto/index.mjs', '/ui/vendor/matrix/crypto/pkg/matrix_sdk_crypto_wasm_bg.js']) {
      document.head.append(Object.assign(document.createElement('link'), { rel: 'modulepreload', href }));
    }
    fetch(CRYPTO_WASM, { credentials: 'same-origin' }).then((r) => r.arrayBuffer()).catch(() => {});
  } catch (e) { /* loaded when needed */ }
}
// The first screen is on the page (a chat: its copy drawn; or at most DRAWN_WAIT_MS): the chat library may run now.
const DRAWN_WAIT_MS = 2500;
let drawnOk = null;
const drawnP = new Promise((ok) => { drawnOk = ok; setTimeout(ok, DRAWN_WAIT_MS); });
export function screenDrawn() { requestAnimationFrame(() => setTimeout(drawnOk, 0)); }
const base = () => location.origin;
// The Matrix library sends its requests without cookies; the pass-through needs the dashboard's
// session cookie (same origin only), alongside the Matrix token in the Authorization header.
// The chat's long poll (/sync, which the server holds open ~30 s until something happens) has its own time
// limit here (23 Nov: a phone moving between Wi-Fi and mobile data leaves that connection dead without
// an error, and the Matrix library waits up to ~110 s on it, while her message sat on "sending…"). A poll
// that has not answered 20 s after it should have is cut, and the library reconnects at once. Any network
// change, and an alert for a message the chat does not show, cut it too (dropSyncs).
const inflight = new Set();
const SYNC_URL = /\/_matrix\/client\/v3\/sync\?/;
export const SYNC_GRACE_MS = 20000;
export const fetchFn = (url, opts = {}) => {
  let o = opts, timer = null, ctl = null, fromKept = false;
  if (SYNC_URL.test(String(url))) {
    ctl = new AbortController();
    if (opts.signal) { if (opts.signal.aborted) ctl.abort(); else opts.signal.addEventListener('abort', () => ctl.abort(), { once: true }); }
    o = { ...opts, signal: ctl.signal };
    inflight.add(ctl); pollsAsked += 1;
    const f = String(url).match(/[?&]filter=([^&]+)/);           // kept for a restarted loop (restartSync)
    if (f && /[?&]since=/.test(String(url))) { try { lastFilter = decodeURIComponent(f[1]); } catch (e) { /* as it was */ } }
    const since = String(url).match(/[?&]since=([^&]+)/);
    if (since) { try { lastSince = decodeURIComponent(since[1]); } catch (e) { /* as it was */ } }
    fromKept = !!(since && resumedFrom && lastSince === resumedFrom);      // a poll going on from the copy kept on the device
    // Only a poll that goes on from an earlier sync (has `since`): the very first one on a new device
    // can be large and slow, and must not be cut.
    ctl.first = !since;
    if (since) {
      const wait = Number((String(url).match(/[?&]timeout=(\d+)/) || [])[1] || 0);
      // The first poll from the device's copy brings all that came while the app was closed: given as long as a first sync.
      timer = setTimeout(() => ctl.abort(), wait + (fromKept ? 120000 : SYNC_GRACE_MS));
    }
  }
  return fetch(url, { ...o, credentials: 'same-origin' }).then(
    (r) => { reach.ok(); if (fromKept && (r.status === 400 || r.status === 404)) staleToken(r.status); return renewed(r, url, o); },
    (e) => { if (!(o.signal && o.signal.aborted)) reach.lost(); throw e; })     // reach.js
    .finally(() => { if (ctl) { clearTimeout(timer); inflight.delete(ctl); } });
};
// The dashboard session ran out (its 15 minutes) while only the chat was asking: the pass-through answers 503 with
// X-Logos-Session: expired (gateway/matrix_proxy.py). The session is renewed and the request made once more (12 Dec:
// Start the conversation failed with "[503] Sign in to Logos again" though the person was signed in; a retry worked).
export async function renewed(r, url, o, again = (u, opts) => fetch(u, opts)) {
  if (r.status !== 503 || r.headers.get('X-Logos-Session') !== 'expired' || (o.signal && o.signal.aborted)) return r;
  if (!await refreshSession()) return r;
  return again(url, { ...o, credentials: 'same-origin' });
}
// (The first sync is left alone by all of it: the cut here, the kick, the restart and the stall watchdog below. On a
// connection that died it ends by the library's own time limit, and the library asks again.)
export function dropSyncs() { for (const c of [...inflight]) if (!c.first) c.abort(); }
const firstOut = () => [...inflight].some((c) => c.first);
for (const ev of ['online', 'offline']) window.addEventListener(ev, dropSyncs);
if (navigator.connection && navigator.connection.addEventListener) navigator.connection.addEventListener('change', dropSyncs);

export function saved() {
  if (!owner) return null;
  try {
    const s = JSON.parse(localStorage.getItem(key()) || 'null');
    return s && s.userId === owner ? s : null;
  } catch (e) { return null; }
}
function remember(s) {
  if (!owner || s.userId !== owner) throw new Error(`Signed in to Matrix as ${s.userId}, not ${owner}.`);
  try { localStorage.setItem(key(), JSON.stringify(s)); } catch (e) { /* private window */ }
}

async function make(s) {
  const m = await sdk();
  // Threads (conversations, M3) are grouped by the page from each message's thread mark, so they do
  // not depend on the library's thread mode or the server's thread API.
  const opts = { baseUrl: base(), fetchFn, userId: s.userId, accessToken: s.accessToken, deviceId: s.deviceId,
    cryptoCallbacks: { getSecretStorageKey: async ({ keys }) => (secretKey ? [Object.keys(keys)[0], secretKey] : null) } };
  // The sync kept from the last opening (18 Dec, mx-store.js), read while the encryption starts. Any failure: memory,
  // as before (the store's backend keeps nothing and hands back nothing once it has failed).
  const store = kept.makeStore(m, s.userId);
  const c = m.createClient(store ? { ...opts, store: store.store } : opts);
  const opened = store ? store.store.startup().then(() => {
    storeNow = store; resumedFrom = store.backend.resumed;
  }, () => { store.backend.dropped = true; store.backend.acc = new m.SyncAccumulator(); storeNow = null; resumedFrom = null; }) : null;
  await Promise.all([c.initRustCrypto({ useIndexedDB: true, cryptoDatabasePrefix: `logos-${s.userId}` }), opened]);
  return c;
}
// The chat drawn from the device's copy of its sync is not yet what the server says: a room made elsewhere since may not
// be in it. caughtUp() is the first sync the server answered (at most `ms`); fromCopy() whether the client began from a copy.
export const fromCopy = () => !!resumedFrom;
export function caughtUp(ms = 8000) {
  if (!resumedFrom) return Promise.resolve(true);
  return Promise.race([caughtUpP || Promise.resolve(true), new Promise((ok) => setTimeout(() => ok(false), ms))]);
}
// The server no longer takes the sync token kept from the last opening (it answers the first poll from it with an error,
// 18 Dec): the copy is dropped and the chat starts over, once nothing would be lost, with a full sync.
let staleSeen = false;
function staleToken(status) {
  if (staleSeen) return;
  staleSeen = true;
  note(`store-stale-${status}`);
  kept.drop(storeNow && storeNow.backend);
  reloadWhenSafe('chat-store-stale', () => true);
}
// The app going to the background: what the chat has is kept now, so the next opening goes on from here (the library
// keeps it by itself only every 5 minutes). At most every 30 s.
let savedAt = 0;
if (typeof document !== 'undefined') document.addEventListener('visibilitychange', () => {
  if (document.visibilityState !== 'hidden' || !client || !storeNow || Date.now() - savedAt < 30000) return;
  savedAt = Date.now();
  kept.saveNow(client.store);
});

// One window runs the chat (1 Dec). The installed app and a browser tab on one computer share this browser's
// encryption store; each running its own copy sent messages under the same key index, and the agent's library refused
// the later ones as replays ("Duplicate message index": two of a person's messages to their agent at 10:47 and 10:49 were never
// read), and one window's sync stuck while the other ran on. So the chat holds a browser lock (Web Locks, per Matrix
// user, as Element does): a second window does not start it, and says so with "Use here"; that takes the lock, the
// other window stops its chat and says so in turn, and this one starts over with the chat.
let elsewhereNow = false, lockHeld = !('locks' in navigator);
let starting = null;                        // the client being started, before it is `client` (stopped too if the lock goes)
const lockName = (s) => `logos-chat-${s.userId}`;
let queued = false;
const toldElsewhere = (s, wait = 0) => {
  window.dispatchEvent(new CustomEvent('logos:chat-elsewhere'));
  // When the other window closes, the chat comes back here by itself (once nothing typed would be lost). A window that
  // lost it to "Use here" waits first: the window that took it starts over to run it, letting go for that moment.
  if (queued || !s || !('locks' in navigator)) return;
  queued = true;
  setTimeout(() => navigator.locks.request(lockName(s), () => {
    queued = false; lockHeld = true;
    reloadWhenSafe('chat-back', () => true);
    return new Promise(() => {});
  }).catch(() => { queued = false; }), wait);
};
function holdLock(s, opts) {
  return new Promise((resolve) => {
    navigator.locks.request(lockName(s), opts, (lock) => {
      if (!lock) { resolve(false); return undefined; }
      resolve(true);
      tell();
      return new Promise(() => {});                              // held while this page lives
    }).catch(() => {                                             // taken by "Use here" in another window
      lockHeld = false; elsewhereNow = true;
      const c = client || starting; client = null; starting = null; startP = null;
      try { if (c) c.stopClient(); } catch (e) { /* stopped */ }
      post({ a: 'stopped' });                                    // the window that took it may start now
      resolve(false); toldElsewhere(s, 15000);
    });
  });
}
// Whether another window has the chat (this one then shows the bar, app.js).
export const elsewhere = () => elsewhereNow;
// "Use here": take the chat from the other window, then start over with it here.
export async function useHere(reload = () => reloadFor('use-here'), why = 'chat-use-here') {
  const s = saved();
  if (!s || !('locks' in navigator)) return reload();
  await holdLock(s, { steal: true });
  fetch(`/api/v2/me?resynced=${why}`, { credentials: 'same-origin' }).catch(() => {});
  reload();
}

// Which window has the chat, and whether it is on screen (2 Dec: "Chat is open in another window" came up in the
// window he was looking at, while the one with the chat sat behind it). The windows talk over a BroadcastChannel: the
// one with the chat answers "who has it?" with whether it is on screen and whether it is the installed app; it also says
// so whenever that changes. A window without the chat that comes to the screen (shown, or clicked into) takes the chat
// by itself when the one with it is hidden and is not sending anything; never when both are on screen (side by side:
// "Use here" decides), and not again within AUTO_GAP_MS of any window doing so (two windows cannot pass it back and
// forth). Taking it is "Use here": the lock is taken from the other window, which stops its chat at once (and says it
// has), and only then does this one start it: two windows never run the chat at once.
const standalone = () => {
  try { return matchMedia('(display-mode: standalone)').matches || matchMedia('(display-mode: window-controls-overlay)').matches || navigator.standalone === true; }
  catch (e) { return false; }
};
const AUTO_KEY = 'logos-chat-auto';
export const AUTO_GAP_MS = 10000;
let chan = null, holder = null;             // holder: what the window with the chat last said ({ visible, app, busy })
const waiters = new Set();
function channel() {
  if (chan || typeof BroadcastChannel === 'undefined') return chan;
  chan = new BroadcastChannel('logos-chat');
  chan.onmessage = (e) => {
    const d = e.data || {}, s = saved();
    if (!s || d.user !== s.userId) return;
    if (d.q === 'who') { if (runsHere()) tell(); return; }
    if (d.a === 'here' && !runsHere()) {
      holder = { visible: !!d.visible, app: !!d.app, busy: !!d.busy };
      window.dispatchEvent(new CustomEvent('logos:chat-holder'));
    }
    for (const w of [...waiters]) w(d);
  };
  return chan;
}
const runsHere = () => lockHeld && !elsewhereNow && 'locks' in navigator;
function post(msg) {
  const s = saved();
  if (s && channel()) { try { chan.postMessage({ ...msg, user: s.userId }); } catch (e) { /* closed */ } }
}
function tell() {
  if (!runsHere()) return;
  post({ a: 'here', visible: document.visibilityState === 'visible', app: standalone(), busy: held() });
}
// Wait up to `ms` for a message that `match` accepts; null if none came.
function hear(match, ms) {
  return new Promise((ok) => {
    const done = (v) => { waiters.delete(w); clearTimeout(t); ok(v); };
    const w = (d) => { if (match(d)) done(d); };
    const t = setTimeout(() => done(null), ms);
    waiters.add(w);
  });
}
async function askHolder() {
  if (!channel()) return null;
  const heard = hear((d) => d.a === 'here', 500);
  post({ q: 'who' });
  return (await heard) ? holder : null;
}
function mayTake(h) {
  if (!h || h.visible || h.busy || document.visibilityState !== 'visible' || !('locks' in navigator)) return false;
  try { if (Date.now() - Number(localStorage.getItem(AUTO_KEY) || 0) < AUTO_GAP_MS) return false; } catch (e) { return false; }
  return true;
}
const marked = () => { try { localStorage.setItem(AUTO_KEY, String(Date.now())); } catch (e) { /* private window */ } };
// Taken while starting (get, below): no reload needed, nothing has waited on the chat yet.
async function takeOver(s) {
  marked();
  const stopped = hear((d) => d.a === 'stopped', 1500);
  const got = await holdLock(s, { steal: true });
  await stopped;                                                 // its chat is stopped (or 1.5 s, if it did not say)
  if (got) fetch('/api/v2/me?resynced=chat-auto', { credentials: 'same-origin' }).catch(() => {});
  return got;
}
// Words for where the chat is (the bar in app.js, Home's Messages): the installed app or a browser tab, when known.
export function elsewhereWords() {
  if (!holder) return 'Chat is open in another window';
  if (holder.app) return standalone() ? 'Chat is open in another Logos app window' : 'Chat is open in the Logos app';
  return standalone() ? 'Chat is open in a browser tab' : 'Chat is open in another browser tab';
}
let looking = false;
async function cameBack() {
  if (document.visibilityState !== 'visible') { tell(); return; }
  tell();
  if (!elsewhereNow || looking || !saved()) return;
  looking = true;
  try {
    const h = await askHolder();
    if (mayTake(h) && !wouldLose()) { marked(); await useHere(() => reloadFor('chat-auto'), 'chat-auto'); }
  } finally { looking = false; }
}
if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', cameBack);
  window.addEventListener('focus', cameBack);
}

// The running client for this browser, started once; null when this browser is not connected. In a window where
// another one has the chat it waits (until "Use here" starts this page over), so screens show their loading state.
export async function get() {
  const s = saved();
  if (!s) return null;
  if (client) return client;
  if (elsewhereNow) return new Promise(() => {});
  startP ||= (async () => {
    if (!lockHeld) {
      lockHeld = await holdLock(s, { ifAvailable: true });
      // Another window has it: taken from it if it is hidden and this one is on screen (above); else wait.
      if (!lockHeld && document.visibilityState === 'visible' && mayTake(await askHolder())) lockHeld = await takeOver(s);
      if (!lockHeld) { elsewhereNow = true; startP = null; toldElsewhere(s); askHolder(); return new Promise(() => {}); }
      tell();                                                    // the others now know where the chat is
    }
    await drawnP;                                                // not before the first screen is drawn (warm, above)
    const m = await sdk();
    const c = await make(s);
    if (!lockHeld) return new Promise(() => {});                 // taken by another window meanwhile: not started
    starting = c;
    caughtUpP = new Promise((ok) => { caughtUpDone = ok; });
    const onFirst = (state, prev, data) => {
      if (['PREPARED', 'SYNCING'].includes(String(state)) && !(data && data.fromCache)) { c.off(m.ClientEvent.Sync, onFirst); caughtUpDone(true); }
    };
    c.on(m.ClientEvent.Sync, onFirst);
    await new Promise((ok) => { c.once(m.ClientEvent.Sync, () => ok()); c.startClient({ initialSyncLimit: 20 }); });
    if (starting !== c) return new Promise(() => {});            // taken meanwhile: stopped (holdLock), not kept
    starting = null;
    client = c;
    watch(c, m);
    return c;
  })().catch((e) => { startP = null; starting = null; throw e; });
  return startP;
}
// The client, or null if another window has the chat (Home's Messages, the bell's count: they do not wait for it).
export function ready() {
  if (elsewhereNow) return Promise.resolve(null);
  return new Promise((ok, no) => {
    const f = () => ok(null);
    window.addEventListener('logos:chat-elsewhere', f, { once: true });
    get().then(ok, no).finally(() => window.removeEventListener('logos:chat-elsewhere', f));
  });
}

// A sync that stopped by itself (23 Nov: after a dashboard restart the library caught up once, then
// never asked again, so a message stayed "sending…" and the reply never showed). While the app
// is on screen, a working sync finishes at least every 30 s.
// Recovered without reloading the page (1 Dec: on the phone a message only showed after restarting the app,
// though its alert came; the reload that should have fixed it waited, rightly, as the chat's box had the cursor).
// In steps, each only if the one before did not help:
//   kick:    the poll in flight may hang on a dead connection: cut it, and have the library try again at once;
//   restart: the library's sync loop itself has stopped or hangs: a fresh loop from where it was (its sync token),
//            the same client, its encryption and every screen's listeners kept;
//   reload:  the last resort, only once nothing is typed and no box has the cursor (util.js reloadWhenSafe).
// Stalled for 75 s: kick; 75 s later restart; 75 s later kick again; three times 75 s after the first kick (about five
// minutes in all; 30 Nov: it reloaded too often at two and a half) the reload, unless the server is out of
// reach (reach.js says so). Coming back to the app (on screen again, focus, online, back from the browser's cache),
// the server answering again, or a phone alert (pushed) kick it too: the phone may have frozen the page or dropped
// its connection meanwhile. Each recovery is logged, once a minute at most: /api/v2/me?resynced=<why>.
export const SYNC_STALL_MS = 75000;
export const STALL_RELOAD_AFTER = 3;        // stall periods after the first kick before the page may start over
export const PUSH_CHECK_MS = 4000;          // an alert: the chat has this long to get its message before a kick
export const PUSH_WAIT_MS = 15000;          // then this long before a restart, and this again before a reload
export const IDLE_LOOP_MS = 8000;          // no poll out and none asked for this long: the loop has stopped asking
const AWAY_MS = 10000;                      // back after this long hidden: kick anyway (the poll may be dead)
const STALE_MS = 35000;                     // no sync for this long (a working one answers within 30 s): stale
let news = Date.now();                      // when the chat last received anything at all
const roomNews = new Map();                 // and each room
let lastSync = Date.now();                  // when the library last finished a sync
let lastFilter = null;                      // the filter its polls use, for a restarted loop (fetchFn)
let lastSince = null;                       // and where the last poll asked from
let watched = null;                         // the client being watched
let lastKick = 0;
let pollsAsked = 0;                         // how many polls this page has started (fetchFn), to see a loop that asks no more
const noted = new Map();
function note(why) {
  const k = String(why).replace(/[^a-z-]/g, '');
  if (Date.now() - (noted.get(k) || 0) < 60000) return;
  noted.set(k, Date.now());
  fetch(`/api/v2/me?resynced=${k}`, { credentials: 'same-origin' }).catch(() => {});
}
const stale = () => Date.now() - lastSync >= STALE_MS;

// Kick: cut a poll in flight and ask the library to retry now. Its retry waits for the cut poll's error to reach
// it (asynchronously: asked at once, it found nothing to retry and waited its own 2–7 s), so it is asked again.
export function kick(why = 'kick') {
  const c = watched;
  if (!c || Date.now() - lastKick < 2000) return false;
  lastKick = Date.now();
  if (stale() || why === 'push' || why === 'stall') note(why);
  const polling = inflight.size > 0;
  dropSyncs();
  let waiting = false;
  const retry = () => { try { waiting = !!c.retryImmediately() || waiting; } catch (e) { /* restarted later if it stays stuck */ } };
  retry(); setTimeout(retry, 100); setTimeout(retry, 1000);
  // A loop stuck handling an answer (1 Dec: the laptop app stopped asking at 11:13 and every kick since did nothing)
  // has no poll to cut and is not waiting to retry, so a kick cannot reach it: if it still has not asked again 3 s
  // later, a fresh loop takes over at once, not after minutes of the window staying on screen.
  // The same when a poll was cut: its retry may be answered and the loop then stall handling that answer (1 Dec,
  // phone: a tapped alert opened the household chat, one catch-up poll came back and nothing more was asked for minutes,
  // so the new message never showed). Nothing in flight and no sync since the kick 5 s on: a fresh loop.
  const asked = pollsAsked, at = Date.now();
  setTimeout(() => {
    if (watched !== c || inflight.size || lastSync >= at) return;
    if (!polling && pollsAsked === asked && waiting) return;          // still waiting its own turn to retry
    restartSync(`${why}-wedged`, true);
  }, polling ? 5000 : 3000);
  return true;
}

// Restart: a new sync loop in place of one that stopped or hangs. matrix-js-sdk 45 (vendor/matrix, pinned) has no
// call for this short of stopClient, which stops the encryption too; so the loop is made as startClient makes it
// (the same SyncApi class, the client's options) and run on from the client's sync token (not a first sync). A loop
// that hung while handling an answer had already moved its token past it: the fresh one asks again from where the
// last poll asked (the library drops events it already has), so nothing in that answer is lost.
export function restartSync(why = 'restart', fromKick = false) {
  const c = watched, old = c && c.syncApi;
  if (firstOut()) return false;               // the first sync is still loading: nothing yet to go on from
  note(`${why}-restart`);
  const Sync = old && old.constructor;
  const kickInstead = () => { if (fromKick) return false; lastKick = 0; return kick(why); };
  if (!Sync || !c.clientRunning || typeof c.buildSyncApiOptions !== 'function' || (c.clientOpts && c.clientOpts.slidingSync)) return kickInstead();
  let fresh;
  try { fresh = new Sync(c, c.clientOpts || {}, c.buildSyncApiOptions()); } catch (e) { return kickInstead(); }
  try { old.stop(); } catch (e) { /* stopped already */ }
  try { if (lastSince && c.store && c.store.getSyncToken() !== lastSince) c.store.setSyncToken(lastSince); } catch (e) { /* its own token */ }
  c.syncApi = fresh;
  fresh.running = true;
  fresh.abortController = new AbortController();
  if (fresh.onOnline) window.addEventListener('online', fresh.onOnline, false);
  (async () => {
    let filter = lastFilter;
    if (!filter && typeof fresh.getFilter === 'function') filter = (await fresh.getFilter()).filterId;
    await fresh.doSync({ filter, hasSyncedBefore: true });
  })().catch(() => { /* the watchdog notices if it stays stuck */ });
  return true;
}

export function watch(c, m) {
  let visibleSince = Date.now(), hiddenAt = 0, nudged = 0, asked = 0, synced = false;
  watched = c; lastSync = Date.now();
  const OK = new Set(['PREPARED', 'SYNCING', 'CATCHUP']);
  // (A loop that was replaced may still say SYNCING once on its way out: only the running one counts.)
  c.on(m.ClientEvent.Sync, (state) => {
    if (OK.has(String(state)) && !(c.syncApi && c.syncApi.running === false)) { lastSync = Date.now(); nudged = 0; asked = 0; synced = true; }
  });
  // A loop that asks no more (9 Dec: back in the window the poll was cut, the catch-up poll was answered, and then
  // nothing was asked for a minute; a message sent from that window showed "thinking" while the answer, sent 9 s
  // later, never arrived, and the 75 s watchdog had not yet come round). A working loop always has a poll out, bar
  // the moment between two: none out and none asked for IDLE_LOOP_MS, a fresh loop takes over.
  let idleAt = 0, idlePolls = 0;
  setInterval(() => {
    if (watched !== c || !synced || !c.clientRunning || reach.isDown() || inflight.size || pollsAsked !== idlePolls) { idleAt = 0; idlePolls = pollsAsked; return; }
    if (!idleAt) { idleAt = Date.now(); return; }
    if (Date.now() - idleAt >= IDLE_LOOP_MS) { idleAt = 0; restartSync('idle', true); }
  }, 2000);
  if (m.RoomEvent && m.RoomEvent.Timeline) {
    c.on(m.RoomEvent.Timeline, (ev, room) => {
      news = Date.now();
      const id = (room && room.roomId) || (ev && ev.getRoomId && ev.getRoomId());
      if (id) roomNews.set(id, news);
    });
  }
  // Back to the app: kick at once after a while away, or when the sync has been quiet too long.
  const wake = (why, away = false) => {
    if (watched !== c || document.visibilityState !== 'visible') return;
    if (away || stale()) kick(why);
  };
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState !== 'visible') { hiddenAt = Date.now(); return; }
    visibleSince = Date.now();
    wake('visible', !!hiddenAt && Date.now() - hiddenAt >= AWAY_MS);
  });
  window.addEventListener('focus', () => wake('focus'));
  window.addEventListener('online', () => wake('online', true));
  window.addEventListener('pageshow', (e) => { if (e.persisted) wake('pageshow', true); });
  reach.onBack(() => wake('back', true));
  setInterval(() => {
    if (document.visibilityState !== 'visible' || reach.isDown() || watched !== c || firstOut()) return;
    const stalled = Date.now() - Math.max(lastSync, visibleSince);
    if (stalled < SYNC_STALL_MS) return;
    if (!nudged) { nudged = Date.now(); asked = 1; lastKick = 0; kick('stall'); return; }
    const since = Date.now() - nudged;
    // Put off while something is typed or a box has the cursor (util.js), and dropped if the sync recovers meanwhile.
    // (The device's copy of the sync is dropped first: an opening that went on from it and stalled starts clean.)
    if (since >= STALL_RELOAD_AFTER * SYNC_STALL_MS) { if (storeNow) kept.drop(storeNow.backend); reloadWhenSafe('chat-stall', () => Date.now() - lastSync >= SYNC_STALL_MS); return; }
    if (since >= asked * SYNC_STALL_MS) { asked += 1; if (asked === 2) restartSync('stall'); else { lastKick = 0; kick('stall'); } }
  }, 15000);
}

// A phone alert just arrived while this page is open (sw.js tells it, also when it shows no notification because
// that chat is on screen). The chat should be getting that very message (23 Nov: the alert came, the chat
// stayed on "sending…"): if neither it (that room's, or any message when the alert names no room) nor any sync at all
// has come through within 4 s, kick; still nothing 15 s later, restart the loop; 15 s after that, start over
// (once nothing would be lost).
// A tapped alert (sw.js 'logos-open'): the page was in the background, its poll likely dead, and the chat it opens
// should show that message now. Kick at once; no sync through within 4 s, start the loop over; then as pushed().
export function opened(room = '') {
  if (!watched) return;
  const at = Date.now();
  lastKick = 0; kick('open');
  const still = () => lastSync < at && !!watched && document.visibilityState === 'visible';
  setTimeout(() => {
    if (!still()) return;
    restartSync('open');
    setTimeout(() => { if (still()) reloadWhenSafe('chat-open', still); }, PUSH_WAIT_MS);
  }, PUSH_CHECK_MS);
}

export function pushed(room = '') {
  const at = Date.now();
  const came = () => lastSync >= at || (room ? (roomNews.get(room) || 0) >= at - PUSH_WAIT_MS : news >= at);
  const still = () => !came() && !!watched && document.visibilityState === 'visible';
  setTimeout(() => {
    if (!still()) return;
    lastKick = 0; kick('push');
    setTimeout(() => {
      if (!still()) return;
      restartSync('push');
      setTimeout(() => { if (still()) reloadWhenSafe('chat-push', () => !came()); }, PUSH_WAIT_MS);
    }, PUSH_WAIT_MS);
  }, PUSH_CHECK_MS);
}

// Chat encryption needs the browser's Web Crypto (crypto.subtle), which a browser gives only to a secure page: HTTPS,
// or localhost (12 Dec: over plain http the first set-up made the identity, then failed to store it under a recovery
// key, and the page still said "Connected and secure"). Nothing is set up, unlocked or re-keyed without it.
export const NEEDS_HTTPS = 'Chat encryption needs HTTPS or localhost.';
// What to do about it, in the same words on Settings › Chats & devices and on an agent's chat (13 Dec).
export const openHttps = (admin) => `Open Logos at its https address${admin ? ', or at localhost on the server' : ''}.`;
export const secure = () => !!(window.isSecureContext && globalThis.crypto && globalThis.crypto.subtle);
function needSecure() { if (!secure()) throw new RecoveryKeyError('insecure', NEEDS_HTTPS); }

// Step 1: sign in with the Matrix password (used once) and become a new device.
export async function connect(userId, password) {
  needSecure();
  const m = await sdk();
  const tmp = m.createClient({ baseUrl: base(), fetchFn });
  const r = await tmp.login('m.login.password', { identifier: { type: 'm.id.user', user: userId }, password,
    initial_device_display_name: `Logos (${browserName()})` });
  remember({ userId: r.user_id, deviceId: r.device_id, accessToken: r.access_token, at: Date.now() });
  return get();
}

// Step 2: the recovery key proves this browser is you (cross-signs it) and unlocks earlier messages.
export async function unlock(recoveryKey) {
  needSecure();
  const m = await sdk();
  const c = await get();
  secretKey = m.decodeRecoveryKey(recoveryKey.trim());
  try {
    const crypto = c.getCrypto();
    await crypto.bootstrapCrossSigning({});
    // Holding the keys is not enough: sign this browser with them, as Element does on "verify".
    await crypto.crossSignDevice(c.getDeviceId());
    let restored = null;
    try {
      await crypto.loadSessionBackupPrivateKeyFromSecretStorage();
      restored = await crypto.restoreKeyBackup();
    } catch (e) { restored = { error: e.message }; }
    // Nudge the library to re-read your identity and devices, so other screens see the new signature soon.
    crypto.getUserVerificationStatus(c.getUserId()).catch(() => {});
    return { verified: await isVerified(), restored };
  } finally {
    secretKey = null;                     // the key itself is not kept, only what it unlocked
  }
}

// First-time set-up (12 Dec). A brand-new chat account has no encryption identity (cross-signing keys) and no
// recovery key: the accounts before had theirs from Element, which the household no longer uses, so a clean install
// asked for a recovery key that did not exist. hasIdentity() asks the server; setUp() makes the identity here (signing
// this browser with it), a recovery key, secret storage locked with that key, and a backup of messages, as Element's
// "set up secure messages" does. The key is returned once, to be shown and saved; Logos does not keep it.
// Never run for an account that has an identity: a new one would leave every agent ignoring its devices.
export async function hasIdentity() {
  const c = await get();
  return c.getCrypto().userHasCrossSigningKeys(c.getUserId(), true);
}
// The server asks for the chat password once to publish a new identity (user-interactive auth); some servers do not.
export const passwordAuth = (userId, password) => async (makeRequest) => {
  try { return await makeRequest(null); }
  catch (e) {
    if (!(e && e.httpStatus === 401 && e.data && e.data.flows)) throw e;
    if (!password) throw new RecoveryKeyError('password_needed', 'Your chat password is needed to set up.');
    return makeRequest({ type: 'm.login.password', identifier: { type: 'm.id.user', user: userId }, password, session: e.data.session });
  }
};
// The set-up itself, on a crypto API (testable with a fake one); ``hold(key)`` as for rotateRecoveryKey.
export async function setUpIdentity(crypto, userId, password, { hold = () => {} } = {}) {
  if (await crypto.userHasCrossSigningKeys(userId, true)) {
    // Made here by a set-up that stopped before the recovery key was saved: this browser holds the keys, so it goes on.
    const s = await crypto.getCrossSigningStatus();
    const k = s.privateKeysCachedLocally || {};
    if (!(k.masterKey && k.selfSigningKey && k.userSigningKey) || s.privateKeysInSecretStorage) {
      throw new RecoveryKeyError('has_identity', 'Your chat account is set up already: unlock this device with your recovery key.');
    }
  } else await crypto.bootstrapCrossSigning({ authUploadDeviceSigningKeys: passwordAuth(userId, password) });
  const key = await crypto.createRecoveryKeyFromPassphrase();
  hold(key.privateKey);
  try {
    await crypto.bootstrapSecretStorage({ createSecretStorageKey: async () => key, setupNewSecretStorage: true, setupNewKeyBackup: true });
  } finally { hold(null); }
  const after = await crypto.getCrossSigningStatus();
  if (!after.privateKeysInSecretStorage) throw new RecoveryKeyError('not_stored', 'Your chat keys were made but not saved with the recovery key. Try again.');
  return { privateKey: key.privateKey, encoded: key.encodedPrivateKey };
}
export async function setUp(password) {
  needSecure();
  const c = await get();
  const out = await setUpIdentity(c.getCrypto(), c.getUserId(), password, { hold: (k) => { secretKey = k; } });
  c.getCrypto().getUserVerificationStatus(c.getUserId()).catch(() => {});
  return out;
}

// A new recovery key (4 Dec; before, only another Matrix app could make one). This browser must hold your
// cross-signing keys (it does once unlocked here); the new key then locks them, and the key to your earlier messages'
// backup, in your secret storage on the server in place of the old one, which stops working. Your identity and the
// devices you verified stay as they are, so nothing is uploaded that the server would ask your password for (UIA is
// only for new cross-signing keys, which this never makes: a reset would leave every agent ignoring your devices).
// Two steps, so nothing changes until the person has saved the key: newRecoveryKey() makes it here, useRecoveryKey()
// puts it in place.
export class RecoveryKeyError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}
// What this browser can do: { ok, code?, backup: 'none' | 'here' | 'missing' } ('missing': a backup is on the
// server but its key is not in this browser, so the new key could not open earlier messages without a fresh backup).
export async function recoveryCheck(crypto) {
  const s = await crypto.getCrossSigningStatus();
  const keys = s.privateKeysCachedLocally || {};
  if (!s.publicKeysOnDevice) return { ok: false, code: 'no_identity', backup: 'none' };
  if (!(keys.masterKey && keys.selfSigningKey && keys.userSigningKey)) return { ok: false, code: 'keys_missing', backup: 'none' };
  const info = await crypto.getKeyBackupInfo().catch(() => null);
  const here = info && info.version ? await crypto.getSessionBackupPrivateKey().catch(() => null) : null;
  return { ok: true, backup: !(info && info.version) ? 'none' : here ? 'here' : 'missing' };
}
// The rotation itself, on a crypto API (testable with a fake one). ``hold(key)`` lends the new private key to the
// client's getSecretStorageKey for the writes (null after). ``freshBackup``: start a new backup of messages (needed
// when the old backup's key is missing here; it holds what this browser can read).
export async function rotateRecoveryKey(crypto, key, { freshBackup = false, hold = () => {} } = {}) {
  const check = await recoveryCheck(crypto);
  if (!check.ok) throw new RecoveryKeyError(check.code, check.code === 'keys_missing'
    ? 'This device does not hold your chat keys. Unlock it with your current recovery key first, or make the new key on a device that has it.'
    : 'Your chat account has no encryption identity yet.');
  if (check.backup === 'missing' && !freshBackup) throw new RecoveryKeyError('backup_key_missing',
    'This device does not hold the key to your message backup, so a new recovery key could not open your earlier messages.');
  hold(key.privateKey);
  try {
    await crypto.bootstrapSecretStorage({ createSecretStorageKey: async () => key, setupNewSecretStorage: true,
      setupNewKeyBackup: freshBackup || check.backup === 'none' });
  } finally { hold(null); }
  const after = await crypto.getCrossSigningStatus();
  if (!after.privateKeysInSecretStorage) throw new RecoveryKeyError('not_stored', 'The new key was made but your chat keys were not saved with it. Your old recovery key may still be the one that works.');
  return { backup: freshBackup || check.backup === 'none' ? 'new' : 'kept' };
}
export async function recoveryKeyState() {
  needSecure();
  const c = await get();
  return recoveryCheck(c.getCrypto());
}
export async function newRecoveryKey() {
  needSecure();
  const c = await get();
  const k = await c.getCrypto().createRecoveryKeyFromPassphrase();
  return { privateKey: k.privateKey, encoded: k.encodedPrivateKey };
}
export async function useRecoveryKey(key, opts = {}) {
  needSecure();
  const c = await get();
  return rotateRecoveryKey(c.getCrypto(), key, { ...opts, hold: (k) => { secretKey = k; } });
}

// A first set-up that stopped half way (made the identity here, never stored it under a recovery key): this browser
// holds the keys, the server holds none. setUp() finishes it. Not "Connected and secure" until then.
export async function keyMissing() {
  const c = await get();
  if (!c) return false;
  const s = await c.getCrypto().getCrossSigningStatus();
  const k = s.privateKeysCachedLocally || {};
  return !!(s.publicKeysOnDevice && k.masterKey && k.selfSigningKey && k.userSigningKey && !s.privateKeysInSecretStorage);
}

// Verified: the server-confirmed status, or (sooner and just as sure) this browser holding your
// cross-signing keys, which only the right recovery key gives it, and having signed itself with them.
export async function isVerified() {
  const c = await get();
  if (!c) return false;
  const crypto = c.getCrypto();
  const v = await crypto.getDeviceVerificationStatus(c.getUserId(), c.getDeviceId());
  if (v && v.crossSigningVerified) return true;
  const s = await crypto.getCrossSigningStatus();
  return !!(s.publicKeysOnDevice && s.privateKeysCachedLocally.masterKey && s.privateKeysCachedLocally.selfSigningKey);
}

// Your devices: name, last seen, verified or not, and which one is this browser.
export async function devices() {
  const c = await get();
  const { devices: list } = await c.getDevices();
  const crypto = c.getCrypto();
  return Promise.all(list.map(async (d) => {
    const v = await crypto.getDeviceVerificationStatus(c.getUserId(), d.device_id);
    return { id: d.device_id, name: d.display_name || d.device_id, lastSeen: d.last_seen_ts || 0,
      verified: !!(v && v.crossSigningVerified), here: d.device_id === c.getDeviceId() };
  }));
}

// Sign out another device: the server asks for your Matrix password again.
export async function signOut(deviceId, password) {
  const c = await get();
  try {
    await c.deleteDevice(deviceId);
  } catch (e) {
    const flows = e.data && e.data.session;
    if (!flows) throw e;
    await c.deleteDevice(deviceId, { type: 'm.login.password', identifier: { type: 'm.id.user', user: c.getUserId() },
      password, session: e.data.session });
  }
}

// Disconnect this browser: sign this device out and forget its keys here.
export async function disconnect() {
  const s = saved();
  try { const c = elsewhereNow ? null : await get(); if (c) { c.stopClient(); await c.logout(true); } } catch (e) { /* signed out already */ }
  await wipe(s);
}

async function wipe(s) {
  client = null; startP = null;
  forgetWhere('chatlog');                   // the chats' copies kept for a quick opening (chat-mx.js) go with the chat
  forgetWhere('chat.open.'); forgetWhere('alert:');     // and where each chat opens, with the alerts noted for it (chat-open.js)
  await kept.drop(storeNow && storeNow.backend, { key: true });     // and the sync kept between openings (mx-store.js)
  storeNow = null; resumedFrom = null;

  try { localStorage.removeItem(key()); } catch (e) { /* private window */ }
  if (s && window.indexedDB && indexedDB.databases) {
    for (const db of await indexedDB.databases()) if (db.name && db.name.startsWith(`logos-${s.userId}`)) indexedDB.deleteDatabase(db.name);
  }
}

// Signing out of the dashboard with "Also disconnect chat on this device" ticked (4 Dec: it used to happen at every
// sign out, and a person signing back in on their own phone needed their chat password and recovery key again)
// signs this browser's Matrix device out too and forgets its keys, so the next person to use this browser cannot
// read or send as you. Done straight with the token (no
// sync first) and before the dashboard session ends, since the pass-through needs that session.
export function rest() {
  // Signing out of the dashboard but keeping chat connected on this device: stop syncing, keep the session and keys.
  if (client) { try { client.stopClient(); } catch (e) { /* stopped */ } }
  client = null; startP = null;
}

export async function forget() {
  const s = saved();
  if (!s) return;
  if (client) client.stopClient();
  await fetch('/_matrix/client/v3/logout', { method: 'POST', credentials: 'same-origin',
    headers: { Authorization: `Bearer ${s.accessToken}`, 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
  await wipe(s);
}

function browserName() {
  const ua = navigator.userAgent;
  const b = /Edg\//.test(ua) ? 'Edge' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : 'browser';
  const os = /Android/.test(ua) ? 'Android' : /iPhone|iPad/.test(ua) ? 'iPhone' : /Windows/.test(ua) ? 'Windows' : /Mac OS/.test(ua) ? 'Mac' : /Linux/.test(ua) ? 'Linux' : '';
  return os ? `${b} on ${os}` : b;
}

// What a message says now: the text of its newest edit by the same sender (Matrix m.replace), or null when it was
// never changed. An agent whose answers are written into the chat as they come (docs/streaming.md) sends its first
// words and then edits that message, so the message's own text is only how it began.
export function latestText(events, ev) {
  let text = null;
  for (const e of events) {
    const c = e.getContent(), rel = c['m.relates_to'] || e.getWireContent?.()?.['m.relates_to'];
    if (e.getType() === 'm.room.message' && rel?.rel_type === 'm.replace' && rel.event_id === ev.getId()
      && e.getSender() === ev.getSender() && typeof c['m.new_content']?.body === 'string') text = c['m.new_content'].body;
  }
  return text;
}
