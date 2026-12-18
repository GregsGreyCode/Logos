// Opening quickly and acting at once (17 Dec: the app took ~11 s to open on a phone with the AI computer off, and a light
// tapped on Home while Home was still loading lit up, went dark again, and lit only when the house had answered).
//  - a light tapped while Home is still loading (the top line running, Home's data not in) shows its new state at
//    once, its request goes out at once, and it is not turned back by Home's own loading;
//  - the house saying no turns it back, with the reason;
//  - the app's first questions are asked by the page itself (before its scripts are in);
//  - a chat opened again draws its last messages and agent list from this device's copy (gone at sign out);
//  - opening on a chat and on Home stays well inside a generous time (not a benchmark: tests/ui/measure/start.mjs).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
import { stored, plainIn } from '../device-store.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));

// The house: a POST switches and answers with every room; slow when asked. Home's own data slow when asked.
const HOUSE = { rooms: [{ room: 'Living Room', on: 2, of: 2, brightness: 70 }, { room: 'Kitchen', on: 0, of: 3, brightness: null }] };
let slowHome = 0, slowLights = 0, refuse = false; const posts = [];
await page.route('**/api/v2/home', async (route) => { if (slowHome) await new Promise((r) => setTimeout(r, slowHome)); return route.continue(); });
await page.route('**/api/v2/home/lights', async (route) => {
  const r = route.request();
  if (r.method() === 'POST') posts.push(Date.now());
  if (slowLights) await new Promise((ok2) => setTimeout(ok2, slowLights));
  if (r.method() === 'POST') {
    if (refuse) return route.fulfill({ status: 502, contentType: 'application/json', body: JSON.stringify({ error: 'house_unavailable', message: 'The house said no.' }) });
    const b = JSON.parse(r.postData() || '{}');
    for (const room of HOUSE.rooms) if ((b.targets || []).includes(room.room)) { room.on = b.on ? room.of : 0; room.brightness = b.on ? 100 : null; }
  }
  return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(HOUSE) });
});
const kitchen = () => page.locator('#view .home-light', { hasText: 'Kitchen' }).first();
const lit = () => kitchen().evaluate((el) => el.classList.contains('lit')).catch(() => null);

const t0 = Date.now();
await page.goto(`${BASE}/#/home`);
await page.waitForSelector('#view .home-light', { timeout: 15000 });
const homeIn = Date.now() - t0;
ok(homeIn < 8000, `Home's lights are in well inside 8 s (${homeIn} ms)`);
ok(await page.evaluate(() => !!window.__logosEarly), 'the page asks for its first data itself');
await page.waitForTimeout(1500);

// A chat, then back to Home with Home's data and the lights slow: tap the Kitchen at once.
await page.evaluate(() => { location.hash = '#/chat/gary'; });
await until(() => page.evaluate(() => !!document.querySelector('#view .log .msg')));
await page.waitForTimeout(2000);                               // the chat's copy is kept a moment after it is drawn
slowHome = 3000; slowLights = 1500;
await page.tap('.tabbar a[data-view="home"]');
await page.waitForSelector('#view .home-light', { timeout: 5000 });
const loading = await page.evaluate(() => !!document.querySelector('#view .home-widgets.stale') || document.querySelector('.top-progress')?.classList.contains('on'));
const n = posts.length;
await page.evaluate(() => { window.__tapAt = 0; document.addEventListener('pointerup', () => { window.__tapAt = Date.now(); }, { capture: true, once: true }); });
await kitchen().tap();
const tapAt = await page.evaluate(() => window.__tapAt);
ok(loading, 'Home was still loading when the light was tapped');
ok(await lit() === true, 'the light shows on at once');
await until(() => posts.length > n, 3000).catch(() => {});
ok(posts.length > n && posts[n] - tapAt < 800, `its request went out at once (${posts.length > n ? posts[n] - tapAt : 'none'} ms)`);
let flips = 0, last = true;
for (let i = 0; i < 45; i++) { const l = await lit(); if (l === false && last) flips += 1; if (l !== null) last = l; await page.waitForTimeout(100); }
ok(flips === 0 && last === true, `it stays on while Home finishes loading and the house answers (${flips} times shown off)`);

// The house says no: back to how it was (on), with the reason.
refuse = true; slowLights = 600;
await kitchen().tap();
ok(await lit() === false, 'a tap shows it off at once');
await until(() => page.evaluate(() => (document.querySelector('.home-lights-sec')?.textContent || '').includes('said no')), 6000);
ok(await lit() === true && await page.locator('.home-lights-sec', { hasText: 'The house said no.' }).count() > 0,
  'refused by the house: it goes back to how it was, and says why');
refuse = false; slowHome = 0; slowLights = 0;

// A chat opened again draws from this device's copy; sign out takes the copies away.
const kept = (await stored(page)).copies;
ok(kept.some((k) => k.includes('chatlog:gary:main')) && kept.includes('/api/v2/agents'), `the chat and the agent list are kept on this device (${kept.filter((k) => /chatlog|agents/.test(k))})`);
const readable = await plainIn(page, ['Your dentist moved to Thursday', 'Gary agent']);
ok(readable.length === 0, `sealed: no message or agent name can be read in them, nor in localStorage (${readable})`);
const p2 = await ctx.newPage();
await p2.route('**/api/v2/agents', async (route) => { await new Promise((r) => setTimeout(r, 9000)); return route.continue(); });
const s0 = Date.now();
await p2.goto(`${BASE}/#/chat/gary`);
await p2.waitForSelector('#view .log .msg', { timeout: 20000 });
const chatIn = Date.now() - s0;
ok(chatIn < 7000, `a chat opened again draws without waiting for the agent list (${chatIn} ms; the list takes 9 s)`);
await p2.close();
await page.evaluate(() => document.querySelector('.logout-btn').click()); await page.waitForTimeout(400);
await page.locator('.ask-layer button[type=submit], dialog[open] button[type=submit]').first().click().catch(() => {}); await page.waitForTimeout(800);
const chk = await ctx.newPage(); await chk.goto(`${BASE}/static/logo.svg`);
const left = await stored(chk);
ok(left.copies.length === 0 && left.keys.length === 0, `sign out deletes them and their key (${left.copies} / ${left.keys})`);
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
