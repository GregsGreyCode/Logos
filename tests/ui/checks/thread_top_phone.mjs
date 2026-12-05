// A side conversation's top is the main conversation's on a phone too (5 Dec: "Daily question" had a bell at the right
// where Main has ⋯). The ⋯ menu at the right end, Mute this chat in it, no bell until the chat is muted.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.route('**/api/v2/me/prefs', (r) => r.fulfill({ json: {} }));
const top = async () => page.evaluate(() => {
  const vis = (el) => !!el && el.getBoundingClientRect().width > 0 && getComputedStyle(el).visibility !== 'hidden';
  const dots = [...document.querySelectorAll('.chat-head .agent-menu > summary')].find(vis);
  const r = dots?.getBoundingClientRect();
  return { bell: [...document.querySelectorAll('.chat-head .chat-mute-btn')].some(vis), dots: !!dots,
    right: r ? Math.round(innerWidth - r.right) : null, top: r ? Math.round(r.top) : null, size: r ? Math.round(r.width) : null };
});
await page.goto(`${base}/#/chat/gary`); await page.waitForTimeout(2500);
const main = await top();
await page.goto(`${base}/#/chat/gary/thread/new`); await page.waitForTimeout(2500);
const side = await top();
ok(main.dots && !main.bell, `main conversation: ⋯, no bell (${JSON.stringify(main)})`);
ok(side.dots && !side.bell, `side conversation: ⋯ too, no bell (${JSON.stringify(side)})`);
ok(side.right === main.right && side.size === main.size && Math.abs(side.top - main.top) <= 12, `the ⋯ is in the same place and size in both (${JSON.stringify([main, side])})`);
await page.screenshot({ path: `${process.argv[2]}/thread-top-phone.png` });
await page.locator('.chat-head .agent-menu > summary').first().tap(); await page.waitForTimeout(300);
const mute = page.locator('.agent-menu-list .agent-menu-mute').first();
ok(await mute.isVisible(), 'Mute this chat is in its menu');
await mute.tap(); await page.waitForTimeout(300);
await page.locator('.mute-item', { hasText: 'For 1 hour' }).tap(); await page.waitForTimeout(500);
ok((await top()).bell, 'muted: the struck-through bell shows, as in the main conversation');
ok(await page.locator('.mx-chip.panel').isVisible(), 'the ☰ Chats chip is still there');
ok(errs.length === 0, `no page errors (${errs.join(' | ')})`);
await browser.close();
