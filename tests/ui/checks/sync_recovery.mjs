// A chat whose sync stalled gets its messages without a reload (1 Dec: on the phone a message only showed after
// restarting the app, though its alert came; the reload meant to fix it waited, as the chat's box had the cursor).
// The fake Matrix (fake-mx.js) with mx.js's real watchdog: a stuck sync is restarted while something is typed (the
// words and the cursor stay), an alert while the chat is open kicks the sync, and so does coming back to the app.
// The fake's loop keeps a poll out as the library's does (9 Dec: mx.js replaces a loop that has none for some seconds).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const DM = '!dm:test';

async function open() {
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const logged = []; page.on('request', (r) => { const m = r.url().match(/[?&](resynced|reloaded)=([a-z-]+)/); if (m) logged.push(`${m[1]}=${m[2]}`); });
  let loads = 0; page.on('load', () => { loads += 1; });
  await page.clock.install();
  await page.goto(`${base}/#/chat/gary`); await page.waitForTimeout(2500);
  await page.evaluate(() => { window.__unloads = 0; window.addEventListener('beforeunload', () => { window.__unloads += 1; }); });
  return { page, errs, logged, loads: () => loads };
}
const shows = (page, text) => page.locator('.log').innerText().then((t) => t.includes(text));
const mx = (page) => page.evaluate(() => ({ retries: window.__mx.retries, restarts: window.__mx.restarts }));

// 1. The sync's loop is stuck (only a fresh one helps) while a message is half typed, the cursor in the box.
let { page, errs, logged, loads } = await open();
const words = 'Half a message, keyboard up';
await page.fill('#chat-input', words); await page.locator('#chat-input').focus();
await page.evaluate(() => window.__mx.stall('dead'));
await page.evaluate((r) => window.__mx.serverSend(r, 'Your parcel arrived at the door'), DM);
await page.clock.runFor(10000); await page.waitForTimeout(200);
ok(!(await shows(page, 'Your parcel arrived')), 'stuck: the message has not reached the chat yet');
await page.clock.runFor(76000 + 15000); await page.waitForTimeout(300);
let s = await mx(page);
ok(s.retries >= 1 && s.restarts === 0 && !(await shows(page, 'Your parcel arrived')), `75 s without a sync: kicked (${s.retries} retries), still stuck`);
await page.clock.runFor(75000); await page.waitForTimeout(500);
s = await mx(page);
ok(s.restarts === 1, 'still stuck 75 s later: the sync loop is started afresh');
ok(await shows(page, 'Your parcel arrived'), 'and the message appears');
ok(await page.evaluate(() => window.__unloads) === 0 && loads() === 1, 'without a reload');
ok(await page.inputValue('#chat-input') === words, 'the half-typed words are still in the box');
ok(await page.evaluate(() => document.activeElement && document.activeElement.id === 'chat-input'), 'and the cursor is still there');
ok(logged.includes('resynced=stall') && logged.includes('resynced=stall-restart'), `the server is told why (${logged.join(', ')})`);
await page.screenshot({ path: `${process.argv[2]}/sync-recovered-typing.png` });
// and nothing more happens once it works again
await page.clock.runFor(10 * 60000); await page.waitForTimeout(300);
ok(await page.evaluate(() => window.__unloads) === 0 && (await mx(page)).restarts === 1, 'working again: no further restart or reload');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await page.close();

// 2. An alert while the chat is open (sw.js posts logos-push to the page, and shows no notification): a quick kick.
({ page, errs, logged } = await open());
await page.evaluate(() => window.__mx.stall('soft'));
await page.evaluate((r) => window.__mx.serverSend(r, 'The washing machine has finished'), DM);
const before = (await mx(page)).retries;
await page.evaluate((r) => navigator.serviceWorker.dispatchEvent(new MessageEvent('message', { data: { type: 'logos-push', room: r } })), DM);
await page.clock.runFor(3000); await page.waitForTimeout(200);
ok((await mx(page)).retries === before, 'an alert: the chat first has a moment to get the message itself');
await page.clock.runFor(2000); await page.waitForTimeout(400);
ok((await mx(page)).retries > before, 'it did not come: the sync is kicked');
ok(await shows(page, 'The washing machine has finished'), 'and the message appears');
ok(logged.includes('resynced=push'), `logged as resynced=push (${logged.join(', ')})`);
await page.evaluate((r) => window.__mx.serverSend(r, 'And the dryer too'), DM);
const r2 = (await mx(page)).retries;
await page.evaluate((r) => navigator.serviceWorker.dispatchEvent(new MessageEvent('message', { data: { type: 'logos-push', room: r } })), DM);
await page.clock.runFor(60000); await page.waitForTimeout(300);
ok((await mx(page)).retries === r2 && await page.evaluate(() => window.__unloads) === 0, 'an alert whose message is already there: nothing is done');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await page.close();

// 3. Back to the app after a while away: the sync is kicked at once (the phone may have frozen the page).
({ page, errs } = await open());
const setVis = (v) => page.evaluate((v) => { Object.defineProperty(document, 'visibilityState', { value: v, configurable: true });
  Object.defineProperty(document, 'hidden', { value: v === 'hidden', configurable: true }); document.dispatchEvent(new Event('visibilitychange')); }, v);
await setVis('hidden');
await page.evaluate(() => window.__mx.stall('soft'));
await page.evaluate((r) => window.__mx.serverSend(r, 'Dinner is at eight'), DM);
await page.clock.runFor(30000);
const r3 = (await mx(page)).retries;
await setVis('visible'); await page.clock.runFor(500); await page.waitForTimeout(300);
ok((await mx(page)).retries > r3, 'back on screen after 30 s: the sync is kicked at once');
ok(await shows(page, 'Dinner is at eight'), 'and what came meanwhile appears');
await setVis('hidden'); await page.clock.runFor(3000);
const r4 = (await mx(page)).retries;
await setVis('visible'); await page.clock.runFor(500); await page.waitForTimeout(200);
ok((await mx(page)).retries === r4, 'away only 3 s with a working sync: left alone');
// back from the browser's page cache, and the connection coming back, kick it too
await page.clock.runFor(3000);
await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))); await page.waitForTimeout(100);
ok((await mx(page)).retries > r4, 'back from the page cache (pageshow): kicked');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await page.close();

// 4. A loop that asks no more, with no poll out to cut (9 Dec: a reply never showed and the chat stayed on thinking):
// a fresh loop by itself within seconds, not after the 75 s of the watchdog. (With the real library: sync_restart_sdk.)
({ page, errs, logged } = await open());
await page.clock.runFor(25000); await page.waitForTimeout(200);          // it has synced, and a working loop is left alone
ok((await mx(page)).restarts === 0, 'a working loop, its poll out: left alone');
await page.evaluate(() => window.__mx.stall('quiet'));
await page.evaluate((r) => window.__mx.serverSend(r, 'The oven is hot'), DM);
await page.clock.runFor(5000); await page.waitForTimeout(200);
ok((await mx(page)).restarts === 0 && !(await shows(page, 'The oven is hot')), 'asks no more: given its few seconds');
await page.clock.runFor(8000); await page.waitForTimeout(400);
s = await mx(page);
ok(s.restarts === 1 && s.retries === 0 && await shows(page, 'The oven is hot'), 'then a fresh loop by itself, and the message appears');
ok(logged.includes('resynced=idle-restart') && await page.evaluate(() => window.__unloads) === 0, `logged as resynced=idle-restart, no reload (${logged.join(', ')})`);
await page.clock.runFor(5 * 60000); await page.waitForTimeout(200);
ok((await mx(page)).restarts === 1, 'working again: nothing more');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await page.close();
await browser.close();
