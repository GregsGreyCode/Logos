// Agent answers as a page (9 Dec, a preview: "the big agent companies have stopped presenting it like a chat box ...
// more of a useful documentation style layout"). Off unless chosen (Settings › Appearance › Answers as a page): then
// an agent's answer has no bubble and the full reading width, headings, a wide table, code with Copy, and is never
// folded; your own message stays a bubble. Off: as it was.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const RICH = '# Boiler quotes\n\nThree came back. The short version: **the middle one**.\n\n## Compared\n\n| Firm | Price | Starts |\n|---|---|---|\n| North Heating | £2,400 | January |\n| Hill & Sons | £2,150 | February |\n| Warmly | £2,900 | next week |\n\n## What to send\n\n```\nHello, we would like to go ahead with the quote of 2 December.\n```\n\n> Hill & Sons need a deposit.\n\n' + Array.from({ length: 14 }, (_, i) => `${i + 1}. A further point about the work, number ${i + 1}.`).join('\n');
for (const [label, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn');
  await page.evaluate((body) => { window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Which boiler quote?' }, '@gary:test'); window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body }); }, RICH);
  await page.waitForTimeout(700);
  // Something said after it, so the long answer is no longer the fresh last word (which never folds).
  await page.evaluate(() => { const r = window.__mx; r.addEvent('!dm:test', { msgtype: 'm.text', body: 'Thanks' }, '@gary:test'); r.addEvent('!dm:test', { msgtype: 'm.text', body: 'Any time.' }); });
  await page.waitForTimeout(700);
  const rich = page.locator('.mx-turn.agent .msg.assistant', { hasText: 'Boiler quotes' });
  const look = () => rich.evaluate((el) => { const cs = getComputedStyle(el); return { w: el.getBoundingClientRect().width, border: cs.borderTopWidth, bg: cs.backgroundColor, folded: el.classList.contains('folded'), copy: el.querySelectorAll('.mx-copy').length, h1: parseFloat(getComputedStyle(el.querySelector('h2')).fontSize) }; });
  const before = await look();
  ok(before.folded && before.copy === 0 && before.border !== '0px', `${label}: off, an answer is a bubble as before (folded when long)`);
  await page.evaluate(() => { document.documentElement.dataset.chat = 'page'; });
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'One more thing.' }));   // drawn again
  await page.waitForTimeout(700);
  const after = await look();
  ok(!after.folded && after.border === '0px' && after.bg === 'rgba(0, 0, 0, 0)', `${label}: as a page, the answer has no bubble and is not folded`);
  ok(after.w > before.w && after.h1 >= 20, `${label}: it has the reading width (${Math.round(before.w)} → ${Math.round(after.w)} px) and real headings`);
  ok(after.copy === 1 && await rich.locator('.md-table table').evaluate((t) => t.getBoundingClientRect().width >= t.closest('.msg').getBoundingClientRect().width - 4), `${label}: code has Copy, the table is as wide as the answer`);
  const mine = await page.locator('.mx-turn.me .msg.user', { hasText: 'Which boiler quote?' }).evaluate((el) => ({ w: el.getBoundingClientRect().width, right: innerWidth - el.getBoundingClientRect().right }));
  ok(mine.w < after.w / 1.5, `${label}: your own message stays a small bubble`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  await page.screenshot({ path: `${OUT}/chat-page-${label}.png` });
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
// The switch, in Settings › Appearance.
{
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await page.goto(BASE + '#/settings/appearance'); await page.waitForSelector('#set-chat-page');
  ok(await page.evaluate(() => document.documentElement.dataset.chat) !== 'page', 'settings: off to begin with');
  await page.locator('#set-chat-page').evaluate((el) => (el.closest('label') || el).click());
  await page.waitForFunction(() => document.documentElement.dataset.chat === 'page');
  ok(true, 'settings: "Answers as a page" turns it on at once');
}
await browser.close();
