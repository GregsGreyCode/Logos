// The chat kept between openings, and sending at once (18 Dec), with the real Matrix library against a stand-in chat
// server (tests/ui/mx-standin.mjs):
//  - the first opening syncs in full; the chat's sync is then kept on the device, sealed (no message readable in it);
//  - opened again, the chat goes on from where it was: no full sync, and what was said meanwhile comes;
//  - messages sent while the chat is still connecting wait, shown as waiting, and go once it is connected: in order,
//    each once;
//  - a sync token the server no longer takes: the copy is dropped and the chat starts over with a full sync;
//  - signing out deletes the copy and its key.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
import { stored, plainIn } from '../device-store.mjs';
import { standin, realChat, DM, AGENT } from '../mx-standin.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, serviceWorkers: 'block' });
const hs = standin({ rooms: 3, events: 25 });
await hs.route(ctx);
const errs = [];
const live = (page, words) => until(() => page.evaluate((w) => {
  const l = document.querySelector('#view .log');
  return !!(l && !l.classList.contains('mx-kept') && l.querySelector('.msg') && l.textContent.includes(w));
}, words), 30000);
async function open(words, setup = null) {
  const page = await ctx.newPage(); page.on('pageerror', (e) => errs.push(e.message));
  await realChat(page);
  if (setup) await setup(page);
  await page.goto(`${BASE}/#/chat/gary`);
  return { page, live: await live(page, words) };
}
const hide = (page) => page.evaluate(() => { Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true }); document.dispatchEvent(new Event('visibilitychange')); });

// First opening: a full sync, then kept, sealed.
let { page, live: in1 } = await open('The last thing said');
ok(in1 && hs.syncs.length > 0 && hs.syncs[0].since === null, `first opening: the chat is in, from a full sync (${hs.syncs.map((x) => x.since)})`);
await page.waitForTimeout(1500);
const meanwhile = hs.say(DM, AGENT, 'Said while the app was open');
ok(await live(page, 'Said while the app was open'), 'a new message comes while open');
const headAtHide = hs.head();
await hide(page);
const kept = await until(async () => { const s = await stored(page); return s.sync.includes('sync') && s.keys.includes('sync') && s; }, 8000);
ok(!!kept, 'the chat\'s sync is kept on the device when the app goes to the background');
const readable = await plainIn(page, ['The last thing said', 'Said while the app was open', 'Something said in this chat', 'Household Group']);
ok(readable.length === 0, `sealed: nothing in it can be read as it is (${readable})`);
await page.close();

// Opened again: goes on from there.
hs.syncs.length = 0;
hs.say(DM, AGENT, 'Said while the app was closed');
({ page, live: in1 } = await open('Said while the app was closed'));
ok(in1, 'opened again: the chat is in, with what was said while it was closed');
ok(hs.syncs.length > 0 && hs.syncs.every((x) => x.since), `no full sync (${hs.syncs.map((x) => x.since)})`);
ok(Number(String(hs.syncs[0]?.since).slice(1)) >= headAtHide - 1, `it went on from where it was when the app went to the background (${hs.syncs[0]?.since}, ${meanwhile.event_id})`);
ok(await page.evaluate(() => document.querySelector('#view .log').textContent.includes('Said while the app was open')), 'and what it had before is there');
await page.close();

// Sent while the chat is still connecting: waits, in order, then goes once.
let release;
const held = new Promise((r) => { release = r; });
({ page } = await open('The last thing said', (p) => p.route('**/ui/vendor/matrix/matrix.js*', async (r) => { await held; return r.continue(); })));
await page.waitForSelector('#view .log.mx-kept .msg', { timeout: 15000 });
const sent0 = hs.sent.length;
for (const t of ['First while connecting', 'Second while connecting']) {
  await page.fill('#chat-input', t);
  await page.locator('.send-btn').click();
}
await page.waitForTimeout(300);
const waiting = await page.evaluate(() => [...document.querySelectorAll('.mx-queue .mx-queued')].map((el) => el.textContent));
ok(waiting.length === 2 && waiting[0].includes('First') && waiting[1].includes('Second') && waiting.every((t) => t.includes('Waiting to send')),
  `both shown as waiting, in order (${waiting.join(' | ')})`);
ok(await page.inputValue('#chat-input') === '' && hs.sent.length === sent0, 'the box is free, and nothing has gone yet');
const copy = await stored(page);
ok(copy.copies.some((k) => k.startsWith('chatqueue:')) && !(await plainIn(page, ['First while connecting'])).length, 'they are kept, sealed, until sent');
release();
await until(() => hs.sent.length >= sent0 + 2, 30000);
await page.waitForTimeout(3000);
const went = hs.sent.slice(sent0).map((x) => x.body);
ok(went.length === 2 && went[0] === 'First while connecting' && went[1] === 'Second while connecting', `once connected they go, in order, each once (${went.join(' | ')})`);
ok(await page.evaluate(() => document.querySelector('.mx-queue').hidden), 'and leave the waiting list');
ok(!(await stored(page)).copies.some((k) => k.startsWith('chatqueue:')), 'and the kept list');
await page.close();

// A token the server no longer takes: dropped, and a full sync.
hs.syncs.length = 0; hs.failOnce = true;
({ page, live: in1 } = await open('Said while the app was closed'));
await until(() => hs.syncs.some((x) => x.since === null), 20000);
ok(hs.syncs.some((x) => x.refused) && hs.syncs.some((x) => x.since === null), `a refused token: the chat starts over with a full sync (${hs.syncs.map((x) => (x.refused ? `${x.since}✗` : x.since))})`);
ok(await live(page, 'Said while the app was closed'), 'and is in again');

// Signing out deletes it.
await page.evaluate(() => document.querySelector('.logout-btn').click()); await page.waitForTimeout(400);
await page.locator('.ask-layer button[type=submit], dialog[open] button[type=submit]').first().click().catch(() => {}); await page.waitForTimeout(1200);
const chk = await ctx.newPage(); await chk.goto(`${BASE}/static/logo.svg`);
const after = await stored(chk);
ok(after.sync.length === 0 && !after.keys.includes('sync'), `sign out deletes the chat's copy and its key (${after.sync} / ${after.keys})`);
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await browser.close();
