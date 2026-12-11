// A Matrix sync that stopped by itself is noticed (23 Nov: after a dashboard restart Gary's phone
// caught up once and never synced again). The real mx.js watchdog, with a stand-in client and clock.
// Recovered in steps (1 Dec): a kick (cut the poll, retry now), then a fresh sync loop, and a reload only as the
// last resort, and never while something is typed.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });

async function setup(typed = '') {
  const page = await browser.newPage({ viewport: { width: 412, height: 915 } });
  await page.clock.install();
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(500);
  await page.evaluate(async (typed) => {
    // '?real': past the import map, which hands the screens the fake Matrix client. A second copy (?watchdog), so the
    // fake client's own watchdog (fake-mx.js) is not the one being checked.
    const mx = await import('/ui/mx.js?real&watchdog');
    window.__w = { retries: [], restarts: 0, reloads: 0, handlers: [] };
    class Sync { constructor() { this.running = false; } stop() { this.running = false; } async doSync() { this.running = true; window.__w.restarts += 1; } }
    // As the library's loop, the stand-in has a poll out once it has synced, asked through mx.js's own fetchFn and kept
    // in this page (it hangs until the next sync answers it or a kick cuts it), and a retry asks again: mx.js takes a
    // loop with no poll out for some seconds for one that stopped asking, and replaces it (9 Dec; sync_restart_sdk).
    const POLL = '/_matrix/client/v3/sync?stand-in=1&timeout=86400000&since=s1', pageFetch = window.fetch.bind(window);
    let answer = null, out = false;
    window.fetch = (url, o = {}) => (String(url) !== POLL ? pageFetch(url, o) : new Promise((res, rej) => { answer = () => res(new Response('{}'));
      if (o.signal) o.signal.addEventListener('abort', () => rej(new DOMException('cut', 'AbortError')), { once: true }); }));
    const poll = () => { if (out) return; out = true; mx.fetchFn(POLL).then(() => { out = false; }, () => { out = false; }); };
    const c = { on: (ev, f) => window.__w.handlers.push([ev, f]), retryImmediately: () => { window.__w.retries.push(Date.now()); poll(); return true; },   // waiting to retry (a stuck loop that is not: sync_restart_sdk)
      clientRunning: true, clientOpts: {}, buildSyncApiOptions: () => ({}), syncApi: Object.assign(new Sync(), { running: true }) };
    window.__sync = async (state) => { if (out && answer) { answer(); await new Promise((r) => setTimeout(r, 0)); }
      window.__w.handlers.filter(([ev]) => ev === 'sync').forEach(([, f]) => f(state)); poll(); };
    window.__timeline = (room) => window.__w.handlers.filter(([ev]) => ev === 'timeline').forEach(([, f]) => f({ getRoomId: () => room }, { roomId: room }));
    window.__pushed = (room) => mx.pushed(room);
    window.__opened = (room) => mx.opened(room);
    if (typed) document.body.append(Object.assign(document.createElement('textarea'), { value: typed }));
    mx.watch(c, { ClientEvent: { Sync: 'sync' }, RoomEvent: { Timeline: 'timeline' } });
  }, typed);
  // a reload, stood in for: the page must not actually go away mid-check
  await page.evaluate(() => { window.addEventListener('beforeunload', () => { window.__w.reloads += 1; }); });
  return page;
}
// Kicks: retries asked in one go (a kick asks at once, after 0.1 s and after 1 s) count once.
const w = (page) => page.evaluate(() => {
  const k = window.__w.retries.filter((t, i, a) => i === 0 || t - a[i - 1] > 1500).length;
  return { kicks: k, restarts: window.__w.restarts };
});
// Waits for the page to load again (a real reload, which takes a while on a busy machine; a fixed
// pause after the clock jump was flaky under load). Start it before the step that should reload.
const reloaded = (page) => page.waitForEvent('load', { timeout: 20000 }).then(() => true, () => false);

let page = await setup();
for (let i = 0; i < 6; i++) { await page.clock.runFor(15000); await page.evaluate(() => window.__sync('SYNCING')); }
ok((await w(page)).kicks === 0, 'a sync that keeps finishing is left alone');
await page.clock.runFor(76000 + 15000);
ok((await w(page)).kicks === 1, 'stalled for 75 s: kicked (its poll cut, the library asked to retry now)');
await page.evaluate(() => window.__sync('SYNCING'));
await page.clock.runFor(60000);
ok((await w(page)).kicks === 1 && (await w(page)).restarts === 0, 'and once it syncs again nothing more is done');
await page.close();

page = await setup();
let loads = 0; page.on('load', () => { loads += 1; });
await page.clock.runFor(75000 * 2 + 30000);
let s = await w(page);
ok(s.kicks === 1 && s.restarts === 1 && loads === 0, `still stuck 75 s after the kick: a fresh sync loop, no reload (${JSON.stringify(s)})`);
await page.clock.runFor(75000);
s = await w(page);
ok(s.kicks === 2 && s.restarts === 1 && loads === 0, 'still stuck: kicked again, still no reload');
let reload = reloaded(page);
await page.clock.runFor(75000 + 30000);
ok(await reload, 'stuck about five minutes in all: the page reloads, as the last resort');
await page.close();

page = await setup('half a message');
await page.clock.runFor(75000 * 5 + 45000);
s = await w(page);
ok(s.restarts === 1 && s.kicks >= 2 && page.url().includes('#/home'), 'still stuck while typing: kicked and restarted, but no reload that would lose it');
await page.close();

// An alert arrives for a message the chat does not show (23 Nov): kick after 4 s, a fresh loop 15 s later,
// a reload 15 s after that.
page = await setup();
await page.evaluate(() => window.__pushed('!dm:test'));
await page.clock.runFor(3500);
ok((await w(page)).kicks === 0, 'an alert, and the chat has a few seconds to show it');
await page.clock.runFor(1500);
ok((await w(page)).kicks === 1, 'nothing came: kicked');
await page.clock.runFor(15000);
ok((await w(page)).restarts === 1, 'still nothing 15 s later: a fresh sync loop');
reload = reloaded(page);
await page.clock.runFor(16000);
ok(await reload, 'still nothing: the page starts over');
await page.close();

page = await setup();
loads = 0; page.on('load', () => { loads += 1; });
await page.evaluate(() => window.__pushed('!dm:test'));
await page.clock.runFor(2000);
await page.evaluate(() => window.__timeline('!dm:test'));           // the message arrived in time
await page.clock.runFor(60000); await page.waitForTimeout(500);
ok((await w(page)).kicks === 0 && loads === 0, 'the message arrives in time: nothing is done');
await page.close();

page = await setup();
await page.clock.runFor(1000);
await page.evaluate(() => window.__timeline('!dm:test'));           // it came just before the alert
await page.evaluate(() => window.__pushed('!dm:test'));
await page.clock.runFor(60000); await page.waitForTimeout(500);
ok((await w(page)).kicks === 0, 'its message was already there when the alert came: nothing is done');
await page.close();

page = await setup();
await page.evaluate(() => window.__pushed('!dm:test'));
await page.clock.runFor(2000);
await page.evaluate(() => window.__sync('SYNCING'));                 // the sync is alive (the message is on its way)
await page.clock.runFor(60000);
ok((await w(page)).kicks === 0, 'a sync finishes after the alert: it is alive, nothing is done');
await page.close();

page = await setup('half a message');
await page.evaluate(() => window.__pushed('!dm:test'));
await page.clock.runFor(60000);
s = await w(page);
ok(s.kicks === 1 && s.restarts === 1 && page.url().includes('#/home'), 'stuck while typing: kicked and restarted, but no reload that would lose it');
await page.close();
// A tapped alert opens its chat (1 Dec: the household chat opened without the new message): kick at once, a
// fresh loop if no sync comes through within 4 s; a sync that does come through is left alone.
page = await setup();
await page.clock.runFor(20000);
await page.evaluate(() => window.__opened('!group:test'));
await page.clock.runFor(500);
ok((await w(page)).kicks === 1 && (await w(page)).restarts === 0, 'an alert tapped: kicked at once');
await page.clock.runFor(4000);
ok((await w(page)).restarts === 1, 'no sync through 4 s later: a fresh sync loop');
await page.close();

page = await setup();
await page.clock.runFor(20000);
await page.evaluate(() => window.__opened('!group:test'));
await page.clock.runFor(1000);
await page.evaluate(() => window.__sync('SYNCING'));
await page.clock.runFor(30000);
ok((await w(page)).kicks === 1 && (await w(page)).restarts === 0, 'an alert tapped and the sync catches up: nothing more');
await page.close();
await browser.close();
