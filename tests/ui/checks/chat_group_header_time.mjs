// In a group the time of a run of someone else's messages sits beside the name (12 Dec), not under the last message;
// your own messages keep their time under; a chat with one agent keeps the time under too. Day changes are a line.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const G = '!group:test';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}#/chat/household/group/${encodeURIComponent(G)}`); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(1500);
const turn = (t) => page.locator('.mx-turn', { hasText: t }).last();
const pasta = turn('Shall we do pasta tonight?'), bread = turn('And buy bread on the way'), mine = turn('Yes!');
ok(await pasta.locator('.mx-head .mx-sender').innerText() === 'Béla' && /\d/.test(await pasta.locator('.mx-head .when').innerText()), 'the run starts with the name and the time beside it');
ok(await bread.locator('.mx-head').count() === 0, 'the second message of the run has no header');
ok(await pasta.locator('.mx-meta').count() === 0 && await bread.locator('.mx-meta').count() === 0, 'no time under the run');
ok(await mine.locator('.mx-meta').count() === 1 && /\d/.test(await mine.locator('.mx-meta').innerText()), 'your own message keeps its time under it');
// a one-to-one chat keeps the time under
await page.goto(`${BASE}#/chat/gary`); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(1200);
const dm = turn('dentist moved');
ok(await dm.locator('.mx-head').count() === 0 && await dm.locator('.mx-meta').count() === 1, 'one agent: the time stays under the message');
// a day change is a line
await page.goto(`${BASE}#/chat/household/group/${encodeURIComponent(G)}`); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(1200);
await page.evaluate(() => window.__mx.addEvent('!group:test', { msgtype: 'm.text', body: 'From three days back' }, '@bela:test', 3 * 24 * 60));
await page.waitForTimeout(500);
const days = await page.locator('.log .mx-event.day').allInnerTexts();
ok(days.length >= 1, `the day changes: a line (${days.join(' | ')})`);
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
