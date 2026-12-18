// The Agents page's chats list on the left (28 Nov): with the full side menu (1100 px and up) the list is a column on
// the left, at the same edge and width as the chats list pinned inside a chat from 1400 px, so going into a chat it does not
// move; the agents float to its right. Narrower (the slim menu) and on a phone: agents, then chats, under them, as before.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const near = (a, b) => Math.abs(a - b) <= 1;
const box = (page, s) => page.locator(s).first().boundingBox();

for (const [w, hgt] of [[1440, 900], [1920, 1080]]) {
  const page = await (await browser.newContext({ viewport: { width: w, height: hgt } })).newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}#/chat`); await page.waitForTimeout(2500);
  {
    // The stage the agents float in takes the window's room under the title, on any screen (not a share of its height).
    const f = await page.evaluate(() => { const r = document.querySelector('.void-field').getBoundingClientRect(); return [r.bottom, r.right, innerHeight, innerWidth]; });
    ok(Math.abs(f[2] - f[0] - 24) <= 2 && Math.abs(f[3] - f[1] - 40) <= 2, `${w}x${hgt}: the agents' stage reaches the window's edges (${f.map(Math.round)})`);
  }
  // From 1100 px the column is the app shell's (rail.js, 13 Dec): one element on every Agents screen, so going into a chat it
  // does not move, nor is it drawn again.
  const list = await box(page, '#rooms-rail'), field = await box(page, '.void-field'), nav = await box(page, '.nav');
  ok(near(list.x, nav.x + nav.width) && list.y < 2 && near(list.height, hgt), `${w}: the chats list is a full-height column at the left, by the menu (${Math.round(list.x)}, ${Math.round(list.width)} wide)`);
  ok(field.x >= list.x + list.width, `${w}: the agents float to its right`);
  await page.screenshot({ path: `${out}/wide/agents-list-left-${w}.png` });
  await page.evaluate(() => { document.getElementById('rooms-rail').dataset.t = 'x'; });
  // Into Gary's agent's chat from the list: the same column, in the same place.
  await page.locator('#rooms-rail a.void-group', { hasText: "Gary's agent" }).click(); await page.waitForTimeout(2500);
  ok(/#\/chat\/gary/.test(page.url()), `${w}: a row opens its chat (${page.url().split('#')[1]})`);
  const side = await box(page, '#rooms-rail');
  ok(side && near(side.x, list.x) && near(side.width, list.width) && await page.evaluate(() => document.getElementById('rooms-rail').dataset.t === 'x'),
    `${w}: it is the same column, same left edge and width (${side && Math.round(side.x)}/${Math.round(list.x)}, ${side && Math.round(side.width)}/${Math.round(list.width)}): it does not move`);
  await page.goBack(); await page.waitForTimeout(2000);
  const back = await box(page, '#rooms-rail');
  ok(near(back.x, list.x) && near(back.width, list.width), `${w}: back on Agents, the list is where it was`);
  ok(errs.length === 0, `${w}: no page errors ${errs.join('|')}`);
  await page.context().close();
}

// Between the phone and 1400 px: from 1100 (the full menu) the same left column; the slim menu (600-1099) stacks as before.
for (const [w, left] of [[1280, true], [1024, false], [700, false]]) {
  const page = await browser.newPage({ viewport: { width: w, height: 800 } });
  await page.goto(`${BASE}#/chat`); await page.waitForTimeout(2200);
  const list = await box(page, left ? '#rooms-rail' : '.void-groups'), field = await box(page, '.void-field');
  if (left) ok(field.x >= list.x + list.width && list.width >= 300 && list.width <= 0.4 * w, `${w}: the chats list on the left, 300 px or as wide as its names (${list.width})`);
  else ok(list.y >= field.y + field.height - 4, `${w}: the agents, then the chats under them`);
  await page.close();
}
const ph = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
await ph.goto(`${BASE}#/chat`); await ph.waitForTimeout(2200);
const list = await box(ph, '.void-groups'), field = await box(ph, '.void-field');
ok(list.y > field.y + 200 && list.x < 4 && list.width >= 400, 'phone: unchanged, the chats under the agents, across the screen');
await browser.close();
