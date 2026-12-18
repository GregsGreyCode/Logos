// Show the last copy at once, then fresh (23 Nov: Home and Notifications do not change often).
// Each answer is kept on this device with the time it came; a screen draws the kept one straight away
// and asks again only when it is older than that screen's own limit (lights: always). Sign out clears
// all of it, so nothing stays behind on a shared computer.
//
// Kept encrypted (18 Dec, seal.js): in IndexedDB, each copy sealed with a key made in this browser that cannot be read
// out of it; the page holds them in memory, read once as it opens. Screens read the memory (peek), so reading stays
// instant; writing seals in the background. Whose they are is checked (owner) before any screen draws: another
// person's copies, and their key, are deleted first. Signing out deletes the key and every copy (wipe).
// The copies kept in plain localStorage until 18 Dec are deleted, not carried over.
import { getJSON } from './util.js';
import * as seal from './seal.js';

const LEGACY = 'logos.cache.';
const KEY = 'cache';
const mem = new Map();
const gen = new Map();                  // per copy: the latest write wins, a forget beats a write still sealing
let era = 0;                            // clearAll: writes begun before it are not stored
let keyReady;
let keyP = new Promise((ok) => { keyReady = ok; });
keyP.catch(() => {});

function dropLegacy() {
  try {
    for (const k of Object.keys(localStorage)) if (k.startsWith(LEGACY)) localStorage.removeItem(k);
    localStorage.removeItem('logos-home-last');
  } catch (e) { /* no storage */ }
}
// Read and opened as the page starts, alongside the page's first questions, into `opened` (not `mem`: nothing reaches a
// screen before owner() has checked whose they are, after the server has said who is signed in and that the session
// is not locked).
const found = (async () => {
  dropLegacy();
  if (!seal.can()) return null;
  try {
    // Read by the page itself as it started (app.html), else here.
    const early = await (globalThis.__logosEarly && globalThis.__logosEarly.sealed) || null;
    const [rec, entries] = early ? [early.rec, early.names.map((n, i) => [n, early.boxes[i]])]
      : await Promise.all([seal.get('keys', KEY), seal.all('copies')]);
    const opened = new Map();
    if (rec && rec.key) {
      await Promise.all(entries.map(async ([name, box]) => {
        try { const v = JSON.parse(await seal.unseal(rec.key, name, box)); if (v && typeof v.t === 'number') opened.set(name, v); }
        catch (e) { seal.drop('copies', name).catch(() => {}); }
      }));
    }
    return { rec, opened };
  } catch (e) { return null; }
})();

export function peek(key) {
  return mem.get(key) || null;
}

function write(key, v) {
  const g = (gen.get(key) || 0) + 1, e = era;
  gen.set(key, g);
  keyP.then(async (k) => {
    if (!k || gen.get(key) !== g || era !== e) return;
    const box = await seal.seal(k, key, JSON.stringify(v));
    if (gen.get(key) !== g || era !== e) return;
    await seal.put('copies', key, box);
  }).catch(() => { /* full, or no storage: memory only */ });
}
function unstore(keys) {
  for (const k of keys) gen.set(k, (gen.get(k) || 0) + 1);
  keyP.then(async (k) => { if (!k) return; for (const name of keys) await seal.drop('copies', name); }).catch(() => {});
}

export function keep(key, value) {
  const v = { t: Date.now(), v: value };
  mem.set(key, v);
  write(key, v);
}

export function forget(key) {
  mem.delete(key);
  unstore([key]);
}

// Every kept answer whose address starts with prefix (the Calendar after a change: each month and week it kept).
export function forgetWhere(prefix) {
  const here = [...mem.keys()].filter((k) => k.startsWith(prefix));
  for (const k of here) mem.delete(k);
  unstore(here);
  keyP.then(async (k) => { if (!k) return; const gone = (await seal.names('copies')).filter((n) => String(n).startsWith(prefix)); for (const n of gone) await seal.drop('copies', n); }).catch(() => {});
}

// `except`: a prefix, or a list of prefixes, of copies to leave (Home's pull-to-refresh leaves where each chat opens and the alerts
// noted for it: chat-open.js; they are not Home's).
export function clearAll(except = []) {
  const keepIf = [].concat(except || []);
  const left = (name) => keepIf.some((p) => String(name).startsWith(p));
  if (!keepIf.length) {
    mem.clear(); era += 1;
    keyP.then((k) => (k ? seal.clear('copies') : null)).catch(() => {});
    return;
  }
  const gone = [...mem.keys()].filter((k) => !left(k));
  for (const k of gone) mem.delete(k);
  unstore(gone);
  keyP.then(async (k) => { if (!k) return; for (const n of await seal.names('copies')) if (!left(n)) await seal.drop('copies', n); }).catch(() => {});
}

// Copies with this prefix as they are in the store now, for any that something else wrote since the page read them (the service
// worker notes chat alerts there, sw.js): the newer of the two is kept in memory.
export async function reload(prefix) {
  try {
    const k = await keyP;
    if (!k) return;
    for (const [name, box] of await seal.all('copies')) {
      if (!String(name).startsWith(prefix)) continue;
      try {
        const v = JSON.parse(await seal.unseal(k, name, box));
        if (v && typeof v.t === 'number' && (!mem.has(name) || mem.get(name).t < v.t)) mem.set(name, v);
      } catch (e) { /* not readable with this key: left */ }
    }
  } catch (e) { /* no storage */ }
}

// Signing out: the key and every copy (this browser's chat sync copy too, mx-store.js). Waited for before the page goes.
export async function wipe() {
  mem.clear(); era += 1;
  keyP = Promise.resolve(null);
  dropLegacy();
  await seal.wipe();
}

// draw(value, stale) with the kept copy (stale: true) if there is one, then with a fresh one when the kept
// copy is missing or older than maxAge ms. A failed fetch keeps what is shown; with nothing kept it draws
// the fallback. Answers that are errors are drawn but not kept.
export async function swr(url, maxAge, draw, fallback = { error: 'unavailable' }) {
  const kept = peek(url);
  if (kept) draw(kept.v, true);
  if (kept && Date.now() - kept.t < maxAge) return;
  let fresh;
  try { fresh = await getJSON(url); } catch (e) { if (!kept) draw(fallback, false); return; }
  if (fresh && !fresh.error) keep(url, fresh);
  draw(fresh, false);
}

// Whose copies these are, said once the server has said who is signed in, before any screen draws (app.js awaits it).
// Someone else signing in on this browser (a session that ran out, say) starts with none of the last person's: their
// copies and their key are deleted, and a new key is made. Waits at most OWNER_WAIT_MS for the browser's storage (a
// stuck IndexedDB must not hold the app up): past that the screens start without the copies.
const OWNER_WAIT_MS = 1500;
let ownerP = null;
export function owner(username) {
  ownerP ||= (async () => {
    const got = await found;
    if (!got) { keyReady(null); return; }
    try {
      const tag = await seal.ownerTag(username);
      let rec = got.rec && got.rec.owner === tag && got.rec.key ? got.rec : null;
      if (rec) { for (const [name, v] of got.opened) if (!mem.has(name)) mem.set(name, v); }
      else {
        mem.clear();
        await seal.clear('copies', 'sync');                    // another person's (or a lost key's): unreadable, deleted
        rec = await seal.makeKey(KEY, tag);
      }
      keyReady(rec.key);
    } catch (e) { keyReady(null); }
  })();
  return Promise.race([ownerP, new Promise((ok) => setTimeout(ok, OWNER_WAIT_MS))]);
}
