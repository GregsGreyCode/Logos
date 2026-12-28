// The service worker's push handling (1 Dec: a notification for the chat he was reading, which then stayed).
// sw.js runs here in Node with a stand-in `self`: windows on screen are asked whether they show that chat; one in
// front that does means no notification; otherwise it is shown, tagged by its chat so a newer one replaces it.
// Also, in a real browser, the page's answer (push.js showing) for the chat it shows and for another one.
import { readFileSync } from 'fs';
import vm from 'vm';
import { createRequire } from 'module';
import { fileURLToPath } from 'url';
const require = createRequire(import.meta.url);
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const src = readFileSync(fileURLToPath(new URL('../../../gateway/ui/sw.js', import.meta.url)), 'utf8');

function worker(wins, fetch = () => {}) {
  const shown = [], listeners = {}, opened = [];
  const self = {
    addEventListener: (t, f) => { listeners[t] = f; }, skipWaiting: () => {}, location: { origin: 'https://logos.test' },
    clients: { matchAll: async () => wins, claim: async () => {}, openWindow: async (u) => { opened.push(u); } },
    registration: { showNotification: async (title, o) => { shown.push({ title, ...o }); },
      getNotifications: async (q) => shown.filter((n) => !n.closed && (!q || !q.tag || n.tag === q.tag)).map((n) => ({ tag: n.tag, close: () => { n.closed = true; } })) },
  };
  vm.runInNewContext(src, { self, caches: {}, Response, fetch, AbortController, URL, MessageChannel, setTimeout, Promise, console, TextEncoder, TextDecoder });
  return { api: self.__logosPush, shown, opened, click: async (data) => { let p = null, closed = false;
    listeners.notificationclick({ notification: { data, close: () => { closed = true; } }, waitUntil: (x) => { p = x; } }); await p; return closed; } };
}
// A window: on screen or not, and what it answers (or never answers).
const win = (visibilityState, answer) => ({ visibilityState, got: [],
  postMessage(msg, ports) { this.got.push(msg); if (msg.type === 'logos-showing' && answer !== undefined && ports) ports[0].postMessage(answer); } });
const msg = { title: "Gary's agent", body: 'Done.', room: '!dm:test', link: '#/chat/room/!dm:test' };

{ const { api } = worker([]);
  ok(api.shouldShow(msg, []) === true, 'pure: no window on screen: shown');
  ok(api.shouldShow(msg, [{ showing: false }, null]) === true, 'pure: windows elsewhere or silent: shown');
  ok(api.shouldShow(msg, [{ showing: false }, { showing: true }]) === false, 'pure: one window showing that chat: not shown');
  ok(api.shouldShow({ clear: '!dm:test' }, []) === false, 'pure: a "clear" message shows nothing');
  ok(api.tagOf(msg) === '!dm:test' && api.tagOf({}) === 'logos', 'tagged by its chat');
}
{ const w = win('visible', { showing: true }); const { api, shown } = worker([w]);
  ok(await api.onPush(msg) === false && shown.length === 0, 'the chat is in front: no notification');
  ok(w.got.some((m) => m.type === 'logos-push'), 'and the page is still told a push came (its stall check)');
}
{ const { api, shown } = worker([win('visible', { showing: false })]);
  await api.onPush(msg);
  ok(shown.length === 1 && shown[0].tag === '!dm:test' && shown[0].renotify === true, 'another chat in front: shown, tagged by chat');
}
{ const w = win('hidden', { showing: true }); const { api, shown } = worker([w]);
  await api.onPush(msg);
  ok(shown.length === 1 && !w.got.length, 'a window not on screen is not asked: shown');
}
{ const { api, shown } = worker([win('visible')]);            // never answers (an old page)
  const t0 = Date.now(); await api.onPush(msg);
  ok(shown.length === 1 && Date.now() - t0 < 2000, `a window that does not answer: shown after a short wait (${Date.now() - t0} ms)`);
}

// A tapped agent reply opens the chat at that message (4 Dec): the link (gateway/push.py) carries its event id.
const jump = { ...msg, link: '#/chat/room/!dm:test?event=%24e2', event: '$e2' };
{ const { api, shown } = worker([]);
  await api.onPush(jump);
  ok(shown.length === 1 && shown[0].data.link === jump.link, `the notification keeps the link to the message (${shown[0] && shown[0].data.link})`);
}
{ const { opened, click } = worker([]);
  ok(await click({ link: jump.link, room: '!dm:test' }) === true && opened[0] === `/${jump.link}`, `no Logos open: tapping opens it at the message (${opened[0]})`);
}
{ const mk = (focused, visibilityState) => ({ url: 'https://logos.test/#/home', focused, visibilityState, got: [], focusCalls: 0,
    postMessage(m) { this.got.push(m); }, async focus() { this.focusCalls += 1; return this; } });
  const back = mk(false, 'hidden'), front = mk(true, 'visible');
  const { opened, click } = worker([back, front]);
  await click({ link: jump.link, room: '!dm:test' });
  ok(!opened.length && front.focusCalls === 1 && !back.focusCalls, 'Logos open: the window in front is brought forward, no second window');
  ok(front.got.length === 1 && front.got[0].type === 'logos-open' && front.got[0].link === jump.link, 'and told to go to the message (logos-open with its link)');
}

// 14 Dec: a push that takes a draft's alert back closes the notification with that tag, shows nothing, tells no page.
{ const w = win('visible', { showing: false }); const { api, shown } = worker([w]);
  await api.onPush({ title: 'A reply to Sam is ready to send', room: 'n-maildraft:k1', link: '#/settings/email/draft-k1' });
  await api.onPush({ title: 'Other', room: 'n-maildraft:k2', link: '#/settings/email/draft-k2' });
  const told = w.got.length;
  ok(await api.onPush({ clear: 'n-maildraft:k1' }) === false && shown.length === 2, 'clear: nothing new is shown');
  ok(shown[0].closed === true && !shown[1].closed, 'clear: only the notification with that tag is closed');
  ok(w.got.length === told, 'clear: no page is told a push came');
}

// The subscription ended or was swapped: the worker renews it by itself, with no page open.
async function renewing({ kept = { pushkey: 'k1', endpoint: 'https://push/old' }, has = 'https://push/old', devices = [], gone = [], signedOut = false, given = null }) {
  const said = [], store = new Map(kept ? [['/push-kept', JSON.stringify(kept)]] : []);
  const mk = (endpoint) => ({ endpoint, toJSON: () => ({ endpoint }), unsubscribe: async () => { sub = null; } });
  let sub = has ? mk(has) : null, inside = !signedOut;
  const json = (status, body) => ({ status, ok: status < 300, json: async () => body });
  const fetch = async (path, o = {}) => {
    if (path === '/auth/refresh') { inside = true; return json(200, {}); }
    if (!inside) return json(401, {});
    if (path === '/api/v2/push') return json(200, { public_key: 'BEl6', devices, gone });
    said.push([path, JSON.parse(o.body)]); return json(200, { ok: true });
  };
  const listeners = {};
  const self = { addEventListener: (t, f) => { listeners[t] = f; }, location: { origin: 'https://logos.test' }, clients: {},
    registration: { pushManager: { getSubscription: async () => sub, subscribe: async () => (sub = mk('https://push/fresh')) } } };
  const caches = { open: async () => ({ match: async (k) => (store.has(k) ? { json: async () => JSON.parse(store.get(k)) } : undefined), put: async (k, r) => { store.set(k, await r.text()); } }) };
  vm.runInNewContext(src, { self, caches, Response, fetch, atob, Uint8Array, URL, setTimeout, Promise, console, TextEncoder, TextDecoder });
  let p = null; listeners.pushsubscriptionchange({ newSubscription: given && mk(given), waitUntil: (x) => { p = x; } }); await p;
  return { said, kept: store.has('/push-kept') ? JSON.parse(store.get('/push-kept')) : null, endpoint: said[0] && said[0][1].subscription.endpoint };
}
{ const goneNow = [{ pushkey: 'k1', endpoint: 'https://push/old' }], there = [{ pushkey: 'k1' }];
  let r = await renewing({ gone: goneNow });
  ok(r.said.length === 1 && r.said[0][0] === '/api/v2/push/renew' && r.said[0][1].pushkey === 'k1' && r.endpoint === 'https://push/fresh', 'ended: a fresh subscription under the same pushkey, never the dead one');
  ok(r.kept.endpoint === 'https://push/fresh', 'and it is kept for the next time');
  r = await renewing({ gone: goneNow, has: null, signedOut: true });
  ok(r.endpoint === 'https://push/fresh', 'the short sign-in had run out: renewed, then done');
  r = await renewing({ devices: there, given: 'https://push/swapped' });
  ok(r.endpoint === 'https://push/swapped', 'swapped by the browser: the new one is handed in');
  ok((await renewing({ devices: there })).said.length === 0, 'all as it should be: nothing is done');
  ok((await renewing({})).said.length === 0, 'a phone Logos does not know is left alone');
  ok((await renewing({ kept: null, gone: goneNow })).said.length === 0, 'and one where alerts are off');
}

// The page's side, in a real browser: it answers yes only for the chat it shows, and only while it has the focus.
const { chromium } = require('playwright-core');
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(2500);
await page.bringToFront();
const ans = (room, link) => page.evaluate(async ([room, link]) => { const p = await import('/ui/push.js');
  // (headless Chrome may not report focus: stand in for a focused page)
  const had = document.hasFocus; document.hasFocus = () => true; try { return p.showing(room, link); } finally { document.hasFocus = had; } }, [room, link]);
ok(await ans('!dm:test', '') === true, 'page: showing its own chat says yes');
ok(await ans('!group:test', '') === false, 'page: another chat says no');
ok(await page.evaluate(async () => { const p = await import('/ui/push.js'); const had = document.hasFocus; document.hasFocus = () => false;
  try { return p.showing('!dm:test', ''); } finally { document.hasFocus = had; } }) === false, 'page: without the focus says no');
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(1500);
ok(await ans('!dm:test', '') === false, 'page: once the chat is left, no again');

// Each chat alert is noted for the page, sealed with the device's other copies (cache.js, seal.js): when, and which conversation it is
// in, the newest per room. sw.js runs here in the page, with a stand-in `self` over the real IndexedDB and Web Crypto.
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(2500);
const R = await page.evaluate(async (src) => {
  const seal = await import('/ui/seal.js');
  const read = async () => {
    const rec = await seal.get('keys', 'cache'); const got = {};
    for (const [name, box] of await seal.all('copies')) if (String(name).startsWith('alert:')) got[name] = JSON.parse(await seal.unseal(rec.key, name, box));
    return got;
  };
  const make = (wins, noIdb) => {
    const shown = [], told = [];
    const win = ([state, answer]) => ({ visibilityState: state, postMessage(m, ports) { if (m.type === 'logos-alert') told.push(m); if (m.type === 'logos-showing' && ports) ports[0].postMessage(answer); } });
    const self = { addEventListener() {}, skipWaiting() {}, location: { origin: location.origin }, crypto, indexedDB: noIdb ? undefined : indexedDB,
      clients: { matchAll: async () => wins.map(win), claim: async () => {}, openWindow: async () => {} },
      registration: { showNotification: async (t) => { shown.push(t); }, getNotifications: async () => [] } };
    new Function('self', 'caches', 'fetch', 'URL', 'MessageChannel', 'setTimeout', 'Promise', 'console', 'Response', 'TextEncoder', 'TextDecoder', src)(self, {}, () => {}, URL, MessageChannel, setTimeout, Promise, console, Response, TextEncoder, TextDecoder);
    return { api: self.__logosPush, shown, told };
  };
  const msg = { title: 'Gary agent', body: 'Done.', room: '!dm:test', link: '#/chat/room/!dm:test' };
  const out = {};
  await seal.clear('copies');
  let w = make([['hidden']]);
  await w.api.onPush({ ...msg, conv: '$root1' });
  out.first = (await read())['alert:!dm:test']; out.told = w.told.slice(); out.shown1 = w.shown.length;
  await w.api.onPush({ ...msg, conv: 'main' }); out.second = (await read())['alert:!dm:test'];
  await w.api.onPush(msg); out.third = (await read())['alert:!dm:test'];
  await w.api.onPush({ clear: '!dm:test' });
  await w.api.onPush({ title: 'Other', room: 'n-maildraft:k1', link: '#/settings/email/draft-k1' });
  await w.api.onPush({ title: 'Rename', room: 'rename-abc', link: '#/agents' });
  out.names = Object.keys(await read());
  await w.api.onPush({ ...msg, room: '!other:test', conv: '$secretthread99' });
  const raw = await seal.all('copies'); const bytes = (v) => { const u = v instanceof ArrayBuffer ? new Uint8Array(v) : new Uint8Array(v.buffer, v.byteOffset, v.byteLength); return String.fromCharCode(...u); };
  out.plain = raw.some(([n, b]) => bytes(b.data).includes('secretthread99') || bytes(b.data).includes('"conv"'));
  await seal.clear('copies');
  const on = make([['visible', { showing: true }]]);
  await on.api.onPush({ ...msg, conv: '$root1' }); out.showing = { shown: on.shown.length, kept: Object.keys(await read()).length, told: on.told.length };
  const off = make([['visible', { showing: false }]]);
  await off.api.onPush({ ...msg, conv: '$root1' }); out.elsewhere = { shown: off.shown.length, kept: Object.keys(await read()).length };
  await seal.clear('copies');
  const many = make([]);
  for (let i = 0; i < 53; i++) await many.api.onPush({ ...msg, room: `!r${i}:test`, conv: 'main' });
  const kept = Object.keys(await read()); out.many = { n: kept.length, oldest: kept.includes('alert:!r0:test'), newest: kept.includes('alert:!r52:test') };
  const broken = make([], true);
  await broken.api.onPush({ ...msg, conv: '$r' }); out.broken = broken.shown.length;
  await seal.clear('copies');
  return out;
}, src);
ok(R.first && R.first.v.conv === '$root1' && Math.abs(R.first.v.at - Date.now()) < 8000 && R.first.t === R.first.v.at, 'an alert in a conversation: noted with its id and time');
ok(R.told.length === 1 && R.told[0].conv === '$root1' && R.shown1 === 1, 'every window is told (also one not on screen), and the notification shown');
ok(R.second.v.conv === 'main' && R.third.v.conv === null, 'a newer one replaces it; one that names no conversation is noted as none');
ok(R.names.length === 1 && R.names[0] === 'alert:!dm:test', 'a "clear", and alerts that are not a chat room\'s (a tag, not a room id), note nothing');
ok(!R.plain, 'what is noted is sealed: the thread\'s id is not readable in the stored bytes');
ok(R.showing.shown === 0 && R.showing.kept === 0 && R.showing.told === 0, 'an alert for the chat on screen (read as it comes) is not noted');
ok(R.elsewhere.shown === 1 && R.elsewhere.kept === 1, 'shown, and noted beside it, for a chat that is not the one on screen');
ok(R.many.n === 50 && !R.many.oldest && R.many.newest, 'at most 50 rooms are noted, the oldest dropped');
// A browser with no sealed store yet (nobody has signed in here): the worker makes none and notes nothing.
const fresh = await browser.newContext(); const fp = await fresh.newPage();
await fp.goto(`http://127.0.0.1:${process.env.PORT || 8779}/ui/seal.js`);
const F = await fp.evaluate(async (src) => {
  const shown = [];
  const self = { addEventListener() {}, skipWaiting() {}, location: { origin: location.origin }, crypto, indexedDB,
    clients: { matchAll: async () => [], claim: async () => {}, openWindow: async () => {} },
    registration: { showNotification: async (t) => { shown.push(t); }, getNotifications: async () => [] } };
  new Function('self', 'caches', 'fetch', 'URL', 'MessageChannel', 'setTimeout', 'Promise', 'console', 'Response', 'TextEncoder', 'TextDecoder', src)(self, {}, () => {}, URL, MessageChannel, setTimeout, Promise, console, Response, TextEncoder, TextDecoder);
  await self.__logosPush.onPush({ title: 'Gary', body: 'Done.', room: '!dm:test', link: '#/chat/room/!dm:test', conv: '$r1' });
  return { shown: shown.length, made: (await indexedDB.databases()).some((d) => d.name === 'logos-device') };
}, src);
await fresh.close();
ok(F.shown === 1 && F.made === false, 'with no sealed store on the device: the notification is shown, no database is made and no note is kept');
ok(R.broken === 1, 'a note that cannot be kept (no sealed store) never holds back the notification');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();

// A ringing timer's alert (18 Dec): a tap stops it from the service worker; Logos opens only when that fails.
{ const calls = [];
  const net = (answers) => async (url, o) => { calls.push([url, o && o.body]); const st = answers.shift(); return { ok: st >= 200 && st < 300, status: st }; };
  const stop = { path: '/api/v2/timers/t1/stop-from-alert', word: 'w0rd' };
  const timer = { title: 'Tea timer', body: "Time's up. Tap to stop it.", room: 'timer-t1', link: '#/noticeboard', stop };
  { const { api, shown, opened, click } = worker([], net([200]));
    await api.onPush(timer);
    ok(JSON.stringify(shown[0].data.stop) === JSON.stringify(stop), 'a timer alert keeps where to stop it');
    ok(await click(shown[0].data) === true && opened.length === 0 && calls.length === 1 && calls[0][0] === stop.path && JSON.parse(calls[0][1]).word === 'w0rd',
      `a tap stops the timer and opens nothing (${JSON.stringify(calls)})`); }
  calls.length = 0;
  { const { opened, click } = worker([], net([401, 200, 200]));
    await click({ link: '#/noticeboard', room: 'timer-t1', stop });
    ok(calls.map((c) => c[0]).join(' ') === `${stop.path} /auth/refresh ${stop.path}` && opened.length === 0, `a sign-in that ran out is renewed, then it stops (${calls.map((c) => c[0]).join(' ')})`); }
  calls.length = 0;
  { const { opened, click } = worker([], net([409]));
    await click({ link: '#/noticeboard', room: 'timer-t1', stop });
    ok(opened.length === 0, 'stopped already elsewhere: nothing opens'); }
  { const { opened, click } = worker([], net([401, 401]));
    await click({ link: '#/noticeboard', room: 'timer-t1', stop });
    ok(opened.length === 1 && opened[0] === '/#/noticeboard', `it could not be stopped from here: Logos opens on Notifications (${opened})`); }
  { const { api } = worker([]);
    ok(api.stopOf({ stop: { path: 'https://elsewhere.example/x', word: 'w' } }) === null && api.stopOf({ stop: { path: '/api/v2/people/x', word: 'w' } }) === null
      && api.stopOf({ stop: { path: stop.path, word: '' } }) === null && api.stopOf({}) === null, 'only a timers address of this site, with its word, is ever called'); }
}

// Several alerts taken back in one push (18 Dec: looking at Notifications).
{ const { api, shown } = worker([]);
  await api.onPush({ title: 'A', room: 'homelab-1' }); await api.onPush({ title: 'B', room: 'timer-2' }); await api.onPush({ title: 'C', room: 'n-draft:3' });
  await api.onPush({ clear: ['homelab-1', 'n-draft:3'] });
  ok(shown.filter((n) => !n.closed).map((n) => n.tag).join() === 'timer-2', 'a clear with several tags closes each of them and nothing else');
}
