// Phone notifications (F37), this browser's side. Turning them on: permission, a Web Push
// subscription with Logos's key, the subscription handed to Logos (which keeps it under a random
// pushkey), and that pushkey registered with your Matrix account as an HTTP pusher whose gateway is
// the dashboard. Matrix then tells Logos about each message that should notify you, and Logos pushes
// to this phone who wrote (never what). See gateway/push.py and docs/push.md.
import { api, getJSON } from './util.js';
import * as mx from './mx.js';

const KEY = 'logos.push.pushkey';
const EP = 'logos.push.endpoint';            // the subscription Logos was given, to notice when Chrome swaps it
const saved = () => { try { return localStorage.getItem(KEY) || ''; } catch (e) { return ''; } };
const savedEndpoint = () => { try { return localStorage.getItem(EP) || ''; } catch (e) { return ''; } };
// The service worker cannot read localStorage: what it needs to renew the subscription with no page open (sw.js
// renewPush) is kept for it in a cache of its own.
const forWorker = async (rec) => {
  try {
    const c = await caches.open('logos-push');
    if (rec) await c.put('/push-kept', new Response(JSON.stringify(rec))); else await c.delete('/push-kept');
  } catch (e) { /* then only an open page renews it */ }
};
// Android Chrome lets an installed app's worker look in now and then: the only chance when Chrome says nothing of a swap.
async function lookIn(reg, on = true) {
  try {
    if (!reg || !reg.periodicSync) return;
    if (!on) { await reg.periodicSync.unregister('logos-push'); return; }
    if ((await navigator.permissions.query({ name: 'periodic-background-sync' })).state === 'granted') await reg.periodicSync.register('logos-push', { minInterval: 6 * 3600e3 });
  } catch (e) { /* not in this browser */ }
}
const keep = (v, endpoint = '') => {
  try {
    if (v) { localStorage.setItem(KEY, v); localStorage.setItem(EP, endpoint); } else { localStorage.removeItem(KEY); localStorage.removeItem(EP); }
  } catch (e) { /* kept server side */ }
};

export const supported = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window && window.isSecureContext;

const fromB64u = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (s.length % 4)) % 4)), (c) => c.charCodeAt(0));

export async function worker() {
  return navigator.serviceWorker.register('/sw.js', { scope: '/' });
}

// The name the device shows under in Settings and in the Matrix account's pushers.
function deviceName() {
  const ua = navigator.userAgent;
  const model = (ua.match(/Android [\d.]+; ([^;)]+)/) || [])[1];
  return `Logos on ${model ? model.trim() : /Android/.test(ua) ? 'Android' : 'this browser'}`;
}

// 'on' (this browser gets them), 'off', 'blocked' (permission refused), or 'unsupported'.
export async function status() {
  if (!supported()) return 'unsupported';
  if (Notification.permission === 'denied') return 'blocked';
  const reg = await navigator.serviceWorker.getRegistration('/');
  const sub = reg && await reg.pushManager.getSubscription();
  if (!sub || !saved()) return 'off';
  const info = await getJSON('/api/v2/push').catch(() => null);
  return info && (info.devices || []).some((d) => d.pushkey === saved()) ? 'on' : 'off';
}

export async function turnOn() {
  if (!supported()) throw new Error('This browser cannot show notifications. Use Chrome, from the app on your home screen.');
  const perm = await Notification.requestPermission();
  if (perm !== 'granted') throw new Error('Notifications are blocked for this site. Allow them in the browser settings, then try again.');
  const info = await getJSON('/api/v2/push');
  const reg = await worker();
  await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  if (sub) await sub.unsubscribe().catch(() => {});                // a fresh one, with this server's key
  try {
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: fromB64u(info.public_key) });
  } catch (e) {
    throw new Error(`This phone could not sign up for notifications (${e.message}). Try again from the Logos icon on your home screen.`);
  }
  return register(sub, info, reg);
}

// Hand a subscription to Logos and register it with the Matrix account; the old one goes.
async function register(sub, info, reg) {
  const device = deviceName();
  const r = await api('/api/v2/push/subscribe', { method: 'POST', body: { subscription: sub.toJSON(), device } });
  const { pushkey } = await r.json();
  if (!r.ok || !pushkey) throw new Error('Logos could not keep this phone\'s subscription.');
  const c = await mx.get();
  const old = saved();
  if (old && old !== pushkey) {
    await c.setPusher({ pushkey: old, app_id: info.app_id, kind: null }).catch(() => {});
    await api('/api/v2/push/unsubscribe', { method: 'POST', body: { pushkey: old } }).catch(() => {});
  }
  await c.setPusher({ kind: 'http', app_id: info.app_id, pushkey, app_display_name: 'Logos', device_display_name: device,
    lang: navigator.language || 'en', data: { url: info.gateway_url }, append: true });
  keep(pushkey, sub.endpoint);
  await forWorker({ pushkey, endpoint: sub.endpoint });
  await lookIn(reg);
  return pushkey;
}

// Alerts that stopped by themselves (23 Nov: both phones). Chrome sometimes swaps a phone's push
// subscription for a new one; the old one then answers "gone", Logos forgets it, and nothing told
// Logos about the new one. Each time the app opens (at most once an hour), a phone that had alerts
// turned on checks that Logos still has its current subscription, and quietly signs up again if not.
// A phone where they were turned off, or whose permission was taken away, is left alone.
let lastHeal = 0;
export async function heal() {
  if (!supported() || !saved() || Notification.permission !== 'granted' || !mx.saved()) return 'skip';
  if (Date.now() - lastHeal < 3600e3) return 'skip';
  lastHeal = Date.now();
  try { return await healNow(); } catch (e) { lastHeal = Date.now() - 3540e3; throw e; }      // not done: again in a minute
}
async function healNow() {
  const info = await getJSON('/api/v2/push');
  const reg = await worker();
  await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  const known = (info.devices || []).some((d) => d.pushkey === saved());
  if (sub && known && sub.endpoint === savedEndpoint()) {
    await forWorker({ pushkey: saved(), endpoint: sub.endpoint }); await lookIn(reg);
    return 'fine';
  }
  // Chrome may still hold the subscription that ended: handed in again, it would end again at the next alert.
  if (sub && (info.gone || []).some((d) => d.endpoint === sub.endpoint)) { await sub.unsubscribe().catch(() => {}); sub = null; }
  if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: fromB64u(info.public_key) });
  await register(sub, info, reg);
  return 'renewed';
}

export async function turnOff() {
  const pushkey = saved();
  const info = await getJSON('/api/v2/push').catch(() => ({ app_id: 'logos.web' }));
  if (pushkey) {
    const c = await mx.get().catch(() => null);
    if (c) await c.setPusher({ pushkey, app_id: info.app_id, kind: null }).catch(() => {});
    await api('/api/v2/push/unsubscribe', { method: 'POST', body: { pushkey } }).catch(() => {});
  }
  const reg = supported() && await navigator.serviceWorker.getRegistration('/');
  const sub = reg && await reg.pushManager.getSubscription();
  if (sub) await sub.unsubscribe().catch(() => {});
  keep('');
  await forWorker(null); await lookIn(reg, false);
}

export async function test() {
  const r = await api('/api/v2/push/test', { method: 'POST', body: { pushkey: saved() } });
  const d = await r.json().catch(() => ({}));
  return !!d.sent;
}

// Opening a chat takes its notification away (Logos sends no push when a chat is read); so does coming back to it.
// Chrome's own "updated in the background" notice (sw.js), if it ever showed one, goes too.
const AUTO_TAG = 'user_visible_auto_notification';
export async function clearRoom(roomId) {
  if (!supported() || !roomId) return;
  try {
    const reg = await navigator.serviceWorker.getRegistration('/');
    if (!reg) return;
    for (const tag of [roomId, AUTO_TAG]) for (const n of await reg.getNotifications({ tag })) n.close();
  } catch (e) { /* nothing to clear */ }
}
// Opening Notifications takes away the phone notifications that lead there (requests, network, renames, …).
export async function clearLinked(prefix) {
  if (!supported()) return;
  try {
    const reg = await navigator.serviceWorker.getRegistration('/');
    for (const n of (reg ? await reg.getNotifications() : [])) {
      const link = String((n.data && n.data.link) || '');
      if (link.startsWith(prefix) || n.tag === AUTO_TAG) n.close();
    }
  } catch (e) { /* nothing to clear */ }
}

// And any other screen takes away those that lead to it (22 Dec, notify.js visited).
export async function clearAt(leads) {
  if (!supported()) return;
  try {
    const reg = await navigator.serviceWorker.getRegistration('/');
    for (const n of (reg ? await reg.getNotifications() : [])) if (leads(String((n.data && n.data.link) || ''))) n.close();
  } catch (e) { /* nothing to clear */ }
}

// The chats on screen now (chat-mx.js adds each one it shows), for the service worker's question "are you showing
// this chat?" (sw.js): yes only while this page is on screen and has the focus. And Notifications for its own items.
const viewing = new Map();                    // room id -> how many panes show it
export function viewingRoom(roomId) {
  if (!roomId) return () => {};
  viewing.set(roomId, (viewing.get(roomId) || 0) + 1);
  return () => { const n = (viewing.get(roomId) || 1) - 1; if (n > 0) viewing.set(roomId, n); else viewing.delete(roomId); };
}
export function showing(room, link) {
  if (document.visibilityState !== 'visible' || !document.hasFocus()) return false;
  if (room && viewing.has(room)) return true;
  return !!link && String(link).startsWith('#/noticeboard') && location.hash.startsWith('#/noticeboard');
}

// A tapped notification while the app is open: go to its chat.
export function listen() {
  if (!('serviceWorker' in navigator)) return;
  navigator.serviceWorker.addEventListener('message', (e) => {
    if (e.data && e.data.type === 'logos-open' && typeof e.data.link === 'string' && e.data.link.startsWith('#/')) {
      location.hash = e.data.link;
      mx.opened(typeof e.data.room === 'string' ? e.data.room : '');   // mx.js: catch up now, start over if it does not
    }
    if (e.data && e.data.type === 'logos-push') mx.pushed(typeof e.data.room === 'string' ? e.data.room : '');   // mx.js: the chat gets it, or is kicked
    if (e.data && e.data.type === 'logos-showing' && e.ports && e.ports[0]) e.ports[0].postMessage({ showing: showing(e.data.room, e.data.link) });
  });
}
