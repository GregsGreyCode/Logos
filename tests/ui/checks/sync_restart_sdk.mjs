// mx.js restartSync against the real matrix-js-sdk (vendor/matrix; 1 Dec): it makes a fresh sync loop from the
// library's own parts, so this checks those parts are still there and behave. A client (no encryption) on a stand-in
// server: its loop is wedged handling an answer; restartSync starts a fresh one, which asks again from where the last
// poll asked (not a first sync), gets the messages, and syncs on; the same client, so the screens' listeners hear it.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 } });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));

const ROOM = '!r:test', ME = '@me:test', BOT = '@bot:test';
let n = 0;
const msg = (body) => ({ type: 'm.room.message', event_id: `$m${++n}`, sender: BOT, origin_server_ts: Date.now(), content: { msgtype: 'm.text', body } });
const state = [
  { type: 'm.room.create', state_key: '', event_id: '$c', sender: ME, origin_server_ts: 1, content: { creator: ME, room_version: '10' } },
  { type: 'm.room.member', state_key: ME, event_id: '$j1', sender: ME, origin_server_ts: 2, content: { membership: 'join' } },
  { type: 'm.room.member', state_key: BOT, event_id: '$j2', sender: BOT, origin_server_ts: 3, content: { membership: 'join' } }];
const join = (events) => ({ rooms: { join: { [ROOM]: { timeline: { events, limited: false, prev_batch: 'p' }, state: { events: [] } } } } });
// The server: answers by `since`; 'news' once, a message.
const syncs = [];
let mode = 'ok', next = 1;
const answers = new Map();      // since → answer, so asking again from the same place gets the same messages
await page.route('**/_matrix/**', async (route) => {
  const url = new URL(route.request().url()), p = url.pathname;
  if (p.endsWith('/versions')) return route.fulfill({ json: { versions: ['v1.11'], unstable_features: {} } });
  if (p.includes('/filter')) return route.fulfill({ json: { filter_id: 'f1' } });
  if (p.includes('/pushrules')) return route.fulfill({ json: { global: { override: [], content: [], room: [], sender: [], underride: [] } } });
  if (p.endsWith('/sync')) {
    const since = url.searchParams.get('since') || '';
    syncs.push({ since, filter: url.searchParams.get('filter') || '' });
    if (!since) return route.fulfill({ json: { next_batch: 's1', ...{ rooms: { join: { [ROOM]: { timeline: { events: [msg('first')], limited: false, prev_batch: 'p' }, state: { events: state } } } } } } });
    if (answers.has(since)) return route.fulfill({ json: answers.get(since) });
    await new Promise((ok) => setTimeout(ok, 200));                // a quiet poll ends after a while
    const body = mode === 'news' ? { next_batch: `s${++next}`, ...join([msg('lost in the hang')]) } : { next_batch: `s${++next}` };
    if (mode === 'news') { answers.set(since, body); mode = 'ok'; }
    try { return await route.fulfill({ json: body }); } catch (e) { return undefined; }   // the page gave up on it
  }
  return route.fulfill({ json: {} });
});

await page.goto(`${base}/#/home`); await page.waitForTimeout(800);
await page.evaluate(async () => {
  const sdk = await import('/ui/vendor/matrix/matrix.js');
  const mx = await import('/ui/mx.js?real&sdk');
  const c = sdk.createClient({ baseUrl: location.origin, fetchFn: mx.fetchFn, userId: '@me:test', accessToken: 't', deviceId: 'D' });
  window.__t = { c, sdk, mx, states: [], bodies: [] };
  c.on(sdk.ClientEvent.Sync, (s) => window.__t.states.push(s));
  c.on(sdk.RoomEvent.Timeline, (ev) => { if (ev.getType() === 'm.room.message') window.__t.bodies.push(ev.getContent().body); });
  mx.watch(c, sdk);
  await new Promise((ok) => { c.once(sdk.ClientEvent.Sync, () => ok()); c.startClient({ initialSyncLimit: 20, pollTimeout: 500 }); });
});
await page.waitForTimeout(1500);
let t = await page.evaluate(() => ({ states: window.__t.states.slice(-3), bodies: window.__t.bodies, token: window.__t.c.store.getSyncToken() }));
ok(t.bodies.includes('first') && t.states.includes('SYNCING'), `the client syncs (${t.states.join(',')})`);

// A kick while a poll is out (the usual case): the poll is cut and the same loop asks again; no fresh loop.
await page.evaluate(() => { window.__t.before = window.__t.c.syncApi; window.__t.mx.kick('focus'); });
await page.waitForTimeout(4500);
t = await page.evaluate(() => ({ same: window.__t.c.syncApi === window.__t.before, syncing: window.__t.c.getSyncState() }));
ok(t.same && t.syncing === 'SYNCING', `a kick with a poll out keeps the same loop, which syncs on (${t.syncing})`);

// Wedge the loop: it handles the next answer forever (the token has already moved past it, as the library does).
await page.evaluate(() => { const s = window.__t.c.syncApi; window.__t.old = s; const real = s.processSyncResponse.bind(s);
  s.processSyncResponse = (st, data) => (data.rooms ? new Promise(() => {}) : real(st, data)); });
mode = 'news';
await page.waitForTimeout(1500);
const wedgedAt = syncs.length;
t = await page.evaluate(() => ({ bodies: window.__t.bodies, token: window.__t.c.store.getSyncToken() }));
ok(!t.bodies.includes('lost in the hang') && syncs.length === wedgedAt, `wedged: the message is not shown and no more polls (token ${t.token})`);
const asked = syncs[syncs.length - 1].since;

// (1 Dec: the laptop app's loop stuck like this, and each kick on coming back to the window did nothing.)
// A kick finds no poll to cut and nothing waiting to retry: 3 s on, a fresh loop takes over by itself.
await page.evaluate(() => window.__t.mx.kick('focus'));
await page.waitForTimeout(1500);
ok(await page.evaluate(() => window.__t.c.syncApi === window.__t.old), '(not at once: a loop between two polls gets its 3 s)');
await page.waitForTimeout(3000);
t = await page.evaluate(() => ({ bodies: window.__t.bodies, states: window.__t.states.slice(-2), fresh: window.__t.c.syncApi !== window.__t.old,
  oldRunning: window.__t.old.running, syncing: window.__t.c.getSyncState() }));
const after = syncs.slice(wedgedAt);
ok(t.fresh && t.oldRunning === false, 'the kick restarted it: the client has a fresh sync loop, the old one stopped');
ok(after.length >= 1 && after.every((s) => s.since) && after[0].since === asked, `it asks from where the last poll asked (${asked}), not a first sync (${after.map((s) => s.since).join(',')})`);
ok(after.every((s) => s.filter === syncs[1].filter), 'with the same filter');
ok(t.bodies.filter((b) => b === 'lost in the hang').length === 1, `the message from the wedged answer reaches the client's listeners, once (${t.bodies.join(' | ')})`);
ok(t.syncing === 'SYNCING' && after.length >= 2, `and it syncs on (${t.syncing}, ${after.length} polls)`);
const room = await page.evaluate(() => window.__t.c.getRoom('!r:test').getLiveTimeline().getEvents().map((e) => e.getContent().body).filter(Boolean));
ok(JSON.stringify(room) === JSON.stringify(['first', 'lost in the hang']), `the room's timeline: ${room.join(' | ')}`);

// 9 Dec: a loop that stops asking with nobody kicking it (the window stayed on screen): a fresh loop by itself, within
// seconds, not after the 75 s watchdog.
await page.evaluate(() => { const s = window.__t.c.syncApi; window.__t.old2 = s; const real = s.processSyncResponse.bind(s);
  s.processSyncResponse = (st, data) => (data.rooms ? new Promise(() => {}) : real(st, data)); });
mode = 'news';
await page.waitForTimeout(5000);
ok(await page.evaluate(() => window.__t.c.syncApi === window.__t.old2), '(a quiet loop is given its few seconds)');
// (Up to about 14 s from the hang: the watcher looks every 2 s and wants 8 s with nothing asked. A fixed 8 s more here
// was sometimes a second short, so it is waited for.)
await until(() => page.evaluate(() => window.__t.c.syncApi !== window.__t.old2 && window.__t.bodies.filter((b) => b === 'lost in the hang').length === 2), 20000);
t = await page.evaluate(() => ({ fresh: window.__t.c.syncApi !== window.__t.old2, n: window.__t.bodies.filter((b) => b === 'lost in the hang').length, syncing: window.__t.c.getSyncState() }));
ok(t.fresh && t.n === 2 && t.syncing === 'SYNCING', `a loop that asks no more is replaced by itself, and its message arrives (${t.n}, ${t.syncing})`);
await page.evaluate(() => window.__t.c.stopClient());
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
