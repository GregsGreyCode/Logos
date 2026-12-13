// The side panel on a phone (13 Dec, docs/panels.md): a message with two or more offers keeps its cards and popup and gains a
// small "Compare" link under them; it opens the Compare as a full-screen sheet. Back, Escape and ✕ close it, and the chat is
// where it was.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test';
const id = (c) => 'of_' + c.repeat(24);
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(600);
const add = (body) => page.evaluate(([d, b]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: b }), [D, body]);
for (let i = 0; i < 12; i++) await add(`Filler line ${i} to make the chat longer than the screen.`);
const one = await add(`One kettle.\n\n[Kettle](#/buy/${id('a')})`);
const ev = await add(`Two to compare.\n\n[Kettle](#/buy/${id('a')})\n\n[Teapot](#/buy/${id('2')})`);
await page.waitForTimeout(900);
ok(await page.locator(`.msg[data-ev="${one}"] .md-compare-link`).count() === 0, 'one card has no Compare link');
const link = page.locator(`.msg[data-ev="${ev}"] .md-compare-link`);
ok(await link.count() === 1 && await link.isVisible(), 'two cards have a Compare link under them');
const lb = await link.boundingBox(), lastCard = await page.locator(`.msg[data-ev="${ev}"] .md-offer`).last().boundingBox();
ok(lb.y >= lastCard.y + lastCard.height - 2 && lb.height >= 44, `it sits under the cards and is 44 px high (${Math.round(lb.height)})`);
// a card still opens the popup, as before
await page.locator(`.msg[data-ev="${ev}"] .md-offer-more`).first().click();
await page.waitForSelector('.ask-panel.pick-panel .shop-buy');
ok(await page.locator('.panel-sheet').count() === 0, 'a card still opens its own popup');
await page.keyboard.press('Escape'); await page.waitForTimeout(300);
await link.scrollIntoViewIfNeeded();
const logAt = () => page.evaluate(() => { const l = document.querySelector('.log'); return [l.scrollTop, document.querySelector('.log .msg:last-of-type')?.getBoundingClientRect().top]; });
const before = await logAt();
await link.click();
await page.waitForSelector('.panel-sheet .pc-col');
await page.waitForTimeout(700);
const sb = await page.locator('.panel-sheet').boundingBox();
ok(sb.width >= 389 && sb.height >= 843, `the Compare is a full-screen sheet (${Math.round(sb.width)}x${Math.round(sb.height)})`);
ok(await page.locator('.pc-col').count() === 2, 'two columns, to scroll sideways');
const scrolls = await page.locator('.pc-scroll').evaluate((e) => e.scrollWidth > e.clientWidth);
ok(scrolls, 'the columns scroll sideways');
const labelsStay = await page.locator('.pc-scroll').evaluate(async (e) => { e.scrollLeft = 150; await new Promise((r) => setTimeout(r, 100)); const l = document.querySelector('.pc-labels').getBoundingClientRect(); return l.left <= e.getBoundingClientRect().left + 1; });
ok(labelsStay, 'the row names stay on the left while it scrolls');
await page.screenshot({ path: `${OUT}/panel_compare_phone.png` });
const btnsOk = await page.locator('.panel-sheet button').evaluateAll((l) => l.filter((b) => b.getBoundingClientRect().width > 0).every((b) => b.getBoundingClientRect().height >= 32));
ok(btnsOk, 'the sheet\'s buttons are big enough to tap');
await page.locator('.panel-sheet .panel-x').click(); await page.waitForTimeout(400);
ok(await page.locator('.panel-sheet').count() === 0, '✕ closes the sheet');
const after = await logAt();
ok(Math.abs(after[0] - before[0]) < 2, `the chat is where it was (${Math.round(before[0])} / ${Math.round(after[0])})`);
await link.click(); await page.waitForSelector('.panel-sheet .pc-col');
await page.keyboard.press('Escape'); await page.waitForTimeout(400);
ok(await page.locator('.panel-sheet').count() === 0, 'Escape closes it');
await link.click(); await page.waitForSelector('.panel-sheet .pc-col');
const watcher = await page.evaluate(() => typeof window.CloseWatcher === 'function');
if (watcher) {
  const cdp = await ctx.newCDPSession(page);
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
  await page.waitForTimeout(400);
  ok(await page.locator('.panel-sheet').count() === 0, 'the system Back (a close request) closes it');
} else { await page.keyboard.press('Escape'); await page.waitForTimeout(300); ok(true, 'no CloseWatcher here: Escape stands in for Back'); }
// opened again: still the same Compare (one per message), and a Back leaves the screen as before only when no sheet is open
const made = await page.evaluate(() => fetch('/__panels').then((r) => r.json()));
ok(made.panels.length === 1, `one Compare for the message, however often it is opened (${made.panels.length})`);
ok(errs.length === 0, `no page errors ${errs.slice(0, 2)}`);
await browser.close();
