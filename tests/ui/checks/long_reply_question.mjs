import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(2500);
const long = 'Here is the rota for Flat 4.\n\n' + Array.from({ length: 16 }, (_, i) => `- **${i + 1} July 2026**: Food waste and recycling`).join('\n')
  + '\n\nShall I add these to the Household calendar, or to yours only?';
await page.evaluate((body) => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body }, '@gary-agent:test'), long);
await page.waitForTimeout(800);
const last = page.locator('.mx-turn.agent').last();
ok(!(await last.locator('.msg').evaluate((e) => e.classList.contains('folded'))), 'the newest long reply is shown whole while it waits on you');
ok((await last.innerText()).includes('Shall I add these'), 'its question is on screen');
await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Household' }, '@gary:test'));
await page.waitForTimeout(800);
// Answers are laid out as a page and never folded (9 Dec: the page style became the only one), so the long reply
// stays whole after you answer and its question is still there to read, in place.
const folded = page.locator('.mx-turn.agent', { hasText: 'Here is the rota' });
ok(await folded.locator('.msg.folded').count() === 0, 'once you have answered, it stays whole (answers are a page)');
ok((await folded.innerText()).includes('Shall I add these to the Household calendar, or to yours only?'), 'and its question is still there');
await folded.screenshot({ path: process.argv[2] + '/asks.png' });
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
