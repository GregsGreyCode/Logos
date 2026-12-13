// The old web chats in the Chats panel (10 Dec: "can archive chats be either collapsed by default or more usefully
// placed"): last in the panel, folded, with how many; not there at all when there are none.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
for (const [tag, old] of [['some', [{ chat_id: 'w1', title: 'Boiler quote', where: 'web', last_active: now - 86400 },
  { chat_id: 'w2', title: 'Train times', where: 'web', last_active: now - 3 * 86400 }, { chat_id: 'w3', title: 'Long ago', where: 'web', last_active: now - 90 * 86400 }]], ['none', []]]) {
  const page = await browser.newPage({ viewport: { width: 390, height: 800 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/agents/gary/conversations', (r) => r.fulfill({ json: { conversations: old } }));
  await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(2500);
  await page.locator('.mx-chips .mx-chip.panel').tap(); await page.waitForTimeout(500);
  const fold = page.locator('#chat-side .conv-archive');
  if (tag === 'none') ok(!(await fold.isVisible()) && !/web chats|Archive/.test(await page.locator('#chat-side').innerText()), 'none: nothing about old web chats in the panel');
  else {
    ok(await fold.isVisible() && !(await fold.evaluate((d) => d.open)) && (await fold.locator('summary').textContent()).replace(/\s+/g, ' ').trim() === 'Earlier chats, read only2', `some: folded, with how many of the last 30 days (${await fold.locator('summary').innerText()})`);
    ok(await fold.evaluate((d) => d === d.parentElement.lastElementChild), 'some: last in the panel');
    ok(!(await fold.locator('.conv-link').first().isVisible()), 'some: the chats themselves are not shown until it is opened');
    await fold.locator('summary').tap(); await page.waitForTimeout(300);
    ok(await fold.locator('.conv-link').count() === 2 && await fold.locator('.conv-link').first().isVisible(), 'some: a tap opens it');
    await page.screenshot({ path: `${process.argv[2]}/chat-old-web-chats.png` });
  }
  ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
