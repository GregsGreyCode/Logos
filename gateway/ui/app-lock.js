// The app lock (5 Dec, part 2 of passkeys): "Lock Logos on this device", opened with this device's fingerprint or
// face, or with your PIN code. Optional, off unless turned on (Settings › Sign-in, signin.js). The lock itself is the
// server's (gateway/auth/app_lock.py): a locked session is answered 423 to everything, so nothing of yours is
// fetched. This is the page's part: it tells the server the app is in use (and when it leaves the screen), and when
// the server says "locked" it puts up the lock screen (the fingerprint asked for at once, or the number pad) and
// lets the waiting requests go on when it is opened. What was on the page stays where it was, not drawn, so the
// place you were at (and anything half typed) is still there after.
//
// The PIN is typed on the pad here and checked by the server, never in the page; it is not kept anywhere on the device.
// "Use password instead" signs this session out and opens the sign-in page: a full sign-in.
import { h, csrf, refreshSession, loginPath, setLockGate } from './util.js';
import * as passkey from './passkey.js';

const PATH = '/auth/lock';
const BEAT = 25000;                       // ms between "still in use" while on screen
const AWAY = { always: 0, 5: 5 * 60, 15: 15 * 60, 60: 60 * 60 };     // seconds away before it asks, as the server counts
const DEVICE = 'logos.lock.device';       // this device's note of its lock (an id at the server; nothing secret)
export const skipAuto = passkey.skipAuto;      // the sign-in page: do not ask for the fingerprint by itself this once

// What the server last said of this session's lock.
const now = { mode: '', method: '', device: '', has_pin: false, pin_left: 5, passkeys: false };
let screen = null, gate = null, beat = null, hiddenAt = 0, leaving = false, busy = false;

const note = (v) => { try { if (v === undefined) return localStorage.getItem(DEVICE) || ''; if (v) localStorage.setItem(DEVICE, v); else localStorage.removeItem(DEVICE); } catch (e) { /* no storage */ } return ''; };
const send = (path, { method = 'POST', body } = {}) => fetch(path, { method, credentials: 'same-origin',
  headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf() }, body: body === undefined ? undefined : JSON.stringify(body) });
// One call; a session whose 15 minutes ran out (or from before sessions had names) is refreshed once, then asked again.
async function call(path, opts, again = true) {
  const r = await send(path, opts);
  if (!again || (r.status !== 409 && r.status !== 401)) return r;
  const d = await r.clone().json().catch(() => ({}));
  if (['refresh_first', 'token_expired', 'unauthenticated'].includes(d.error)) { await refreshSession(); return call(path, opts, false); }
  return r;
}

export const current = () => ({ ...now });
function adopt(d) {
  if (!d) return;
  for (const k of ['has_pin', 'pin_left', 'passkeys']) if (k in d) now[k] = d[k];
  if (typeof d.mode !== 'string') { if (d.method) now.method = d.method; return; }      // a "locked" answer: how it opens
  now.mode = d.mode; now.method = d.method || ''; now.device = d.device || '';
  if (now.device) note(now.device);
  clearInterval(beat); beat = null;
  if (now.mode) beat = setInterval(() => { if (document.visibilityState === 'visible' && !gate) seen(); }, BEAT);
}

// Still in use. The server's "locked" (a laptop that slept with the page open, say) puts the lock up.
async function seen() {
  const r = await send(`${PATH}/seen`, { body: {} }).catch(() => null);
  if (r && r.status === 423) locked(await r.json().catch(() => null));
}

// ── the lock screen ───────────────────────────────────────────────────────────────────────────────────────────
function cover() {
  if (screen) return screen;
  const body = h('div', { class: 'lock-body' });
  const pw = h('button', { type: 'button', class: 'lock-password' }, 'Use password instead');
  const el = h('div', { class: 'lock-screen', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'lock-title' },
    h('div', { class: 'lock-card' },
      h('img', { class: 'lock-logo', src: '/static/logo.svg', alt: '' }),
      h('h1', { id: 'lock-title', class: 'lock-title' }, 'Logos is locked'),
      body, pw));
  pw.addEventListener('click', usePassword);
  document.documentElement.classList.add('app-locked');
  document.body.append(el);
  screen = { el, body, view: '', off: null, ask: () => {} };
  return screen;
}
function uncover() {
  if (!screen) return;
  if (screen.off) screen.off();
  screen.el.remove(); screen = null;
  document.documentElement.classList.remove('app-locked');
}
function opened(d) {
  adopt(d);
  const done = gate && gate.done;
  gate = null; busy = false; hiddenAt = 0; uncover();
  if (done) done();
}

async function usePassword() {
  skipAuto();
  await send('/auth/logout').catch(() => {});
  location.href = loginPath() + location.hash;
}

// The fingerprint: ask the device and the server. The server's answer when unlocked; else a line ('' when the prompt was closed).
async function byFinger(extra = {}) {
  let r = await call(`${PATH}/begin`, { body: { passkey: passkey.here() } }).catch(() => null);
  if (!r) return 'Logos could not be reached. Try again.';
  const begun = await r.json().catch(() => ({}));
  if (!r.ok) return begun.message || 'That did not work just now.';
  let credential;
  try { credential = await passkey.get(begun.publicKey); } catch (e) { return ''; }
  r = await call(`${PATH}/finish`, { body: { handle: begun.handle, credential, ...extra } }, false).catch(() => null);
  const d = r ? await r.json().catch(() => ({})) : {};
  if (!r || !r.ok) return d.message || 'That did not work just now.';
  return d;
}
// The PIN: the server's answer when it was right; else { failed, message }.
async function byPin(pin, extra = {}) {
  const r = await call(`${PATH}/pin/unlock`, { body: { pin, ...extra } }).catch(() => null);
  const d = r ? await r.json().catch(() => ({})) : {};
  if (r && r.ok) return d;
  if (typeof d.pin_left === 'number') now.pin_left = d.pin_left;
  return { failed: true, message: d.message || (r ? 'That did not work just now.' : 'Logos could not be reached. Try again.') };
}

function fingerView() {
  const s = cover();
  if (s.off) s.off();
  s.view = 'finger';
  const msg = h('p', { class: 'lock-msg', role: 'status' });
  const btn = h('button', { type: 'button', class: 'btn lock-unlock' }, 'Unlock with fingerprint or face');
  const usePin = now.has_pin && now.pin_left > 0 ? h('button', { type: 'button', class: 'lock-other lock-use-pin' }, 'Use PIN instead') : null;
  s.body.replaceChildren(h('p', { class: 'lock-short when' }, 'Your fingerprint or face opens it.'), btn, msg, usePin || '');
  s.ask = async () => {
    if (busy || !gate) return;
    busy = true; btn.disabled = true; msg.textContent = 'Waiting for your fingerprint or face';
    const out = await byFinger();
    busy = false;
    if (out && typeof out === 'object') { opened(out); return; }
    if (!screen || screen.view !== 'finger') return;
    btn.disabled = false; btn.textContent = 'Try again';
    msg.textContent = out || 'Nothing was used. Try again, or use your password.';
    btn.focus({ preventScroll: true });
  };
  btn.addEventListener('click', () => { if (gate) s.ask(); else locked(); });
  if (usePin) usePin.addEventListener('click', () => { pinView(); if (!gate) locked(); });
  btn.focus({ preventScroll: true });
}

// The number pad: large keys, the digits shown as dots, digits typed on a keyboard taken too. No text field, so
// nothing offers to fill it in or to save it.
function pinView() {
  const s = cover();
  if (s.off) s.off();
  s.view = 'pin';
  let typed = '', sending = false;
  const dots = h('div', { class: 'lock-dots', role: 'img', 'aria-label': 'No digits typed' });
  const msg = h('p', { class: 'lock-msg', role: 'status' });
  const ok = h('button', { type: 'button', class: 'btn lock-unlock lock-pin-ok', disabled: '' }, 'Unlock');
  const key = (label, act, cls = '', name = label) => h('button', { type: 'button', class: `lock-key${cls}`, 'aria-label': name, onclick: act }, label);
  const paint = () => {
    dots.replaceChildren(...Array.from({ length: Math.max(4, typed.length) }, (_, i) => h('span', { class: `lock-dot${i < typed.length ? ' on' : ''}` })));
    dots.setAttribute('aria-label', typed.length ? `${typed.length} digit${typed.length === 1 ? '' : 's'} typed` : 'No digits typed');
    ok.disabled = sending || typed.length < 4 || now.pin_left <= 0;
    pad.classList.toggle('out', now.pin_left <= 0);
  };
  const add = (d) => { if (sending || now.pin_left <= 0 || typed.length >= 8) return; typed += d; msg.textContent = ''; paint(); };
  const back = () => { if (sending) return; typed = typed.slice(0, -1); paint(); };
  const submit = async () => {
    if (sending || typed.length < 4) return;
    if (!gate) locked();
    sending = true; paint();
    const out = await byPin(typed);
    sending = false; typed = '';
    if (!out.failed) { opened(out); return; }
    if (!screen || screen.view !== 'pin') return;
    msg.textContent = out.message;
    paint();
  };
  const pad = h('div', { class: 'lock-pad', role: 'group', 'aria-label': 'PIN code' },
    ...['1', '2', '3', '4', '5', '6', '7', '8', '9'].map((d) => key(d, () => add(d))),
    key('⌫', back, ' lock-key-back', 'Delete the last digit'), key('0', () => add('0')), h('span', { 'aria-hidden': 'true' }));
  ok.addEventListener('click', submit);
  const onKey = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (/^[0-9]$/.test(e.key)) { e.preventDefault(); add(e.key); } else if (e.key === 'Backspace') { e.preventDefault(); back(); } else if (e.key === 'Enter' && typed.length >= 4 && document.activeElement !== ok) { e.preventDefault(); submit(); }
  };
  document.addEventListener('keydown', onKey, true);
  s.off = () => { document.removeEventListener('keydown', onKey, true); s.off = null; };
  s.ask = () => {};
  const toFinger = now.method === 'finger' ? h('button', { type: 'button', class: 'lock-other lock-use-finger' }, 'Use fingerprint or face instead') : null;
  if (toFinger) toFinger.addEventListener('click', () => { if (sending) return; fingerView(); screen.ask(); });
  s.body.replaceChildren(h('p', { class: 'lock-short when' }, 'Type your PIN code.'), dots, msg, pad, ok, toFinger || '');
  if (now.pin_left <= 0) msg.textContent = 'Too many wrong PIN codes. Use your password instead.';
  paint();
}
const show = () => { if (now.method === 'pin') pinView(); else fingerView(); };

// The server said "locked": the lock screen, and (a fingerprint lock) the fingerprint asked for at once when the app
// is on screen, else as soon as it is. One promise for everyone waiting.
export function locked(info = null) {
  adopt(info);
  if (gate) return gate.promise;
  let done;
  const promise = new Promise((res) => { done = res; });
  gate = { promise, done };
  if (!screen || !screen.view) show();
  if (screen.view === 'finger' && document.visibilityState === 'visible') screen.ask();
  return promise;
}
setLockGate(locked);

// ── leaving the screen and coming back ───────────────────────────────────────────────────────────────────────
addEventListener('pagehide', () => { leaving = true; });
addEventListener('pageshow', () => { leaving = false; });
document.addEventListener('visibilitychange', async () => {
  if (document.visibilityState === 'hidden') {
    if (!now.mode || leaving) return;      // a reload or a link away is not "put down": the next page says for itself
    hiddenAt = Date.now();
    if (now.mode === 'always') {
      if (!screen) show();                 // at once, so the app switcher's picture of Logos shows nothing
      try { navigator.sendBeacon(`${PATH}/seen`, new Blob([JSON.stringify({ hidden: true })], { type: 'application/json' })); } catch (e) { /* the server notices the silence */ }
    }
    return;
  }
  if (gate) { if (!busy && screen && screen.view === 'finger') screen.ask(); return; }
  if (!now.mode) return;
  // Back on screen. Past the time (as this page counts it): covered until the server has said.
  if (!screen && hiddenAt && (Date.now() - hiddenAt) / 1000 >= (AWAY[now.mode] || 0)) show();
  const r = await call(PATH, { method: 'GET' }).catch(() => null);
  const d = r && r.ok ? await r.json().catch(() => null) : null;
  if (!d) { if (screen) locked(); return; }     // could not ask: what is covered stays covered, with the way to unlock
  if (d.locked) { locked(d); return; }
  adopt(d); uncover(); hiddenAt = 0;
  if (now.mode) seen();
});

// ── once the app has started (app.js) ────────────────────────────────────────────────────────────────────────
// What this session's lock is; and after a password sign-in on a device that is locked, say which device this is,
// so its lock applies to this session too. Never in the way of the app.
export async function start() {
  try {
    let r = await call(PATH, { method: 'GET' });
    let d = r.ok ? await r.json() : null;
    if (!d || typeof d.mode !== 'string') return;
    const mine = note(), here = passkey.here();
    if (!d.device && (mine || here)) {
      r = await call(`${PATH}/device`, { body: { device: mine, passkey: here } });
      if (r.ok) { d = await r.json(); if (!d.known) note(null); }
    }
    adopt(d);
    if (now.mode) seen();
  } catch (e) { /* the server keeps the lock either way */ }
}

// ── Settings › Sign-in (signin.js) ───────────────────────────────────────────────────────────────────────────
// What the server says now (for the page as it opens).
export async function load() {
  const r = await call(PATH, { method: 'GET' });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  adopt(await r.json());
  return current();
}
// Turn it on, or change how it opens: with the fingerprint (asked for now, so it is known to work) or with the PIN
// given. True, or a line to show.
export async function turnOn(mode, method, pin = '') {
  if (method === 'pin') {
    const out = await byPin(pin, { mode });
    if (out.failed) return out.message;
    adopt(out); return true;
  }
  const out = await byFinger({ mode });
  if (out && typeof out === 'object') { adopt(out); return true; }
  return out || 'Nothing changed: the fingerprint prompt was closed.';
}
// Change the time, or '' to turn it off. True, or a line to show.
export async function setMode(mode) {
  const r = await call(PATH, { method: 'PUT', body: { mode } }).catch(() => null);
  const d = r ? await r.json().catch(() => ({})) : {};
  if (!r || !r.ok) return d.message || 'That did not save just now.';
  adopt(d);
  if (!now.mode) note(null);
  return true;
}
// Set or change the PIN, or remove it (pin ''). `password` when it was not typed lately. True, a line to show, or
// { password: true } when the server wants the password first.
export async function savePin(pin, password = '') {
  const r = await call(`${PATH}/pin`, { method: pin ? 'PUT' : 'DELETE', body: { ...(pin ? { pin } : {}), ...(password ? { password } : {}) } }).catch(() => null);
  const d = r ? await r.json().catch(() => ({})) : {};
  if (r && r.ok) { adopt(d); if (!now.mode) note(null); return true; }
  if (d.error === 'password_needed') return { password: true };
  return d.message || 'That did not save just now.';
}
