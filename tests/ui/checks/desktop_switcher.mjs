import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(3000);
ok(await page.locator('summary', { hasText: 'View' }).count() === 0, 'no View button');
// Chats: Chat in the view pill shows or hides the list (30 Nov: one button, not Chat and a ≡ beside it). 13 Dec: from 1100 px
// the list is the column, and the pill (⋯) is on the chat's row in it while it shows; in the bar while it is hidden.
const rail = page.locator('#rooms-rail'), pill = () => page.locator('#rooms-rail .rail-acts .agent-menu > summary, .chat-head .agent-menu > summary').first();
const chats = () => page.locator('.rail-acts .agent-tab-chats, .chat-head .agent-tab-chats').first();
ok(await page.locator('.chat-head .side-reopen:visible').count() === 0, 'no separate Chats button');
await pill().click(); await page.waitForTimeout(200);
const pressed1 = await chats().getAttribute('aria-expanded');
await chats().click(); await page.waitForTimeout(700);
await pill().click(); await page.waitForTimeout(200);
const pressed2 = await chats().getAttribute('aria-expanded');
ok(pressed1 !== pressed2 && (pressed2 === 'true') === await rail.isVisible(), `Chat in the pill toggles the list (${pressed1} → ${pressed2})`);
await chats().click(); await page.waitForTimeout(700);
await pill().click(); await page.waitForTimeout(200);
ok((await chats().getAttribute('aria-expanded')) === pressed1, 'and toggles back');
await pill().click(); await page.waitForTimeout(200);
// The switcher is the bar's: with the column hidden the bar is there.
await page.evaluate(() => localStorage.setItem('logos.rail', 'hidden')); await page.reload(); await page.waitForTimeout(3000);
await page.screenshot({ path: process.argv[2] + '/switch-head.png', clip: { x: 0, y: 0, width: 1440, height: 120 } });
// switcher
await page.locator('.switch-btn').click(); await page.waitForTimeout(300);
const names = await page.$$eval('.chat-head .agent-bar .switch-item .switch-text strong', (els) => els.map((e) => e.textContent));
ok(names.length >= 2 && await page.locator('.chat-head .agent-bar .switch-item.on', { hasText: "Gary's agent" }).count() === 1, `the switcher lists the agents, yours ticked (${names})`);
await page.screenshot({ path: process.argv[2] + '/switch-open.png', clip: { x: 200, y: 0, width: 600, height: 360 } });
await page.keyboard.press('Escape'); await page.waitForTimeout(200);
ok(await page.locator('.chat-head .agent-bar .switch-pop').isHidden(), 'Escape closes it');
await page.keyboard.press('Control+k'); await page.waitForTimeout(200);
ok(await page.locator('.chat-head .agent-bar .switch-pop').isVisible(), 'Ctrl+K opens it');
await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter'); await page.waitForTimeout(1500);
ok(await page.evaluate(() => location.hash) !== '#/chat/gary', `arrows and Enter switch agent (${await page.evaluate(() => location.hash)})`);
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
