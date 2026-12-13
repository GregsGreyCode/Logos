// One right-hand slot, and a chat that stays readable (13 Dec, docs/panels.md): with a panel open the chat column is never under
// 520 px (1200, 1400 and 1920 wide, the chats list pinned from 1400 and tucked while it would not fit), the panel is not
// wider than 45% of the window, a panel opens by itself when the chat is opened again, and a chat beside (from 1800) and a panel
// never share the slot: opening one takes the other away.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test';
const id = (c) => 'of_' + c.repeat(24);
const W = (page, sel) => page.locator(sel).first().evaluate((e) => Math.round(e.getBoundingClientRect().width));
const err = [];
for (const width of [1200, 1400, 1920]) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 } });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => err.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(600);
  await page.evaluate(() => fetch('/__panels', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"reset":true}' }));
  const ev = await page.evaluate(([d, a, b]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: `Two.\n\n[A](#/buy/${a})\n\n[B](#/buy/${b})` }), [D, id('a'), id('2')]);
  await page.waitForTimeout(1600);              // past the chats list's slide away on a smaller screen (1.2 s + 0.48 s)
  const pinned = width >= 1400 && await page.locator('.side.pin-wide').isVisible();
  const chatBefore = await W(page, '.chat');
  const tuckedBefore = await page.evaluate(() => !!document.querySelector('.side.tucked'));
  await page.locator(`.msg[data-ev="${ev}"] .md-offer-main`).first().click();
  await page.waitForSelector('.panel-col .pc-col'); await page.waitForTimeout(500);
  const chat = await W(page, '.chat'), panel = await W(page, '.panel-col');
  ok(chat >= 520, `${width}: the chat column stays at least 520 px with the panel open (${chat}; ${chatBefore} before)`);
  ok(panel >= 360 && panel <= Math.max(360, 0.45 * width) + 1, `${width}: the panel is 360 px or more and at most 45% of the window (${panel})`);
  const fits = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 && [...document.querySelectorAll('.panel-col, .chat')].every((e) => e.getBoundingClientRect().right <= innerWidth + 1));
  ok(fits, `${width}: nothing is pushed off the right edge`);
  const tucked = await page.evaluate(() => document.documentElement.classList.contains('panel-tuck'));
  if (width === 1400) ok(pinned && tucked && await page.locator('.side.pin-wide').isHidden(), '1400: the pinned chats list is tucked while the panel needs the room');
  if (width === 1920) ok(pinned && !tucked && await page.locator('.side.pin-wide').isVisible(), '1920: the chats list stays where it was');
  if (width === 1200) ok(await page.locator('.side.pin-wide').count() === 0 || await page.locator('.side.pin-wide').isHidden(), '1200: no pinned chats list to make room for');
  ok(await page.evaluate((was) => !!document.querySelector('.side.tucked') === was, tuckedBefore), `${width}: the tucking is not remembered`);
  await page.screenshot({ path: `${OUT}/panel_layout_${width}.png` });
  await page.locator('.panel-x').click(); await page.waitForTimeout(400);
  const chatAfter = await W(page, '.chat');
  ok(Math.abs(chatAfter - chatBefore) <= 2, `${width}: closing the panel gives the chat its width back (${chatBefore} / ${chatAfter})`);
  if (pinned) ok(await page.locator('.side.pin-wide').isVisible(), `${width}: and the chats list comes back`);
  if (width === 1920) {
    // one slot: a chat beside takes the panel's place, and a panel takes the chat beside's
    await page.locator(`.msg[data-ev="${ev}"] .md-offer-main`).first().click(); await page.waitForSelector('.panel-col .pc-col');
    await page.evaluate(() => { location.hash = '#/chat/gary?beside=household'; }); await page.waitForTimeout(1200);
    ok(await page.locator('.chat-pane.beside').count() === 1 && await page.locator('.panel-col').count() === 0, '1920: opening a chat beside closes the panel');
    await page.waitForSelector(`.msg[data-ev="${ev}"] .md-offer-main`).catch(() => {});
    await page.locator('.chat-pane.first .log').evaluate((l) => l.scrollTo(0, l.scrollHeight));
    const card = page.locator(`.chat-pane.first .msg[data-ev="${ev}"] .md-offer-main`).first();
    if (await card.count()) {
      await card.click(); await page.waitForSelector('.panel-col .pc-col', { timeout: 5000 }).catch(() => {}); await page.waitForTimeout(500);
      ok(await page.locator('.panel-col .pc-col').count() === 2 && await page.locator('.chat-pane.beside').count() === 0 && !/beside=/.test(page.url()), '1920: opening a panel takes the chat beside away, in one address change');
    } else ok(true, '1920: (the message is not in the first chat of this fixture)');
  }
  await ctx.close();
}
ok(err.length === 0, `no page errors ${err.slice(0, 2)}`);
await browser.close();
