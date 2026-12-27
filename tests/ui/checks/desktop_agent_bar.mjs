// Desktop agent chat (23 Nov): the phone's header (‹ back, name switcher, Chat | Brain | Routines), a solid switcher
// that no bubble draws over, long messages that open by tapping them (no "Show all"), and Beta on People, Models, Advisor.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const b = await res.json(); b.prefs = { ...b.prefs, side_menu: 'open' }; r.fulfill({ response: res, json: b }); });   // these check the full menu (the rail is menu_rail.mjs)
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat`); await page.waitForTimeout(2500);
const href = await page.locator('.void-field .agent-mark[data-href]').first().getAttribute('data-href');
await page.evaluate((h) => { location.hash = h; }, href); await page.waitForTimeout(2500);
const back = page.locator('.chat-head .agent-back');
// 13 Dec: with the chats column on screen (from 1100 px) the column is the way to another chat: no ‹ (and no ▾); they are back where it is not.
ok(!(await back.isVisible()) && !(await page.locator('.chat-head .switch-caret').isVisible()), 'desktop: the chats column is there, so no ‹ and no ▾ in the chat header');
// The bar itself (the column hidden by the person, as it is under 1100 px): the rest of this check is about it.
await page.evaluate(() => localStorage.setItem('logos.rail', 'hidden')); await page.reload(); await page.waitForTimeout(2500);
await page.setViewportSize({ width: 1024, height: 800 }); await page.waitForTimeout(800);
const bb = await back.boundingBox();
ok(await back.isVisible() && bb.width >= 43.5 && bb.height >= 43.5, 'slim menu: a back button in the chat header, a 44 px target');
await page.setViewportSize({ width: 1440, height: 900 }); await page.waitForTimeout(800);
await page.locator('.chat-head .agent-menu > summary').click();
const items = await page.locator('.chat-head .agent-menu-list > .agent-tab').evaluateAll((els) => els.map((e) => e.firstChild.textContent));
// 5 Dec: then Mute this chat, last (its first child is the bell, so it reads as '' here).
ok(items.map((t) => t.replace(/[↗\s]+$/, '')).join('|') === 'Chat|Brain|Vault|Routines|Activity|Settings|', `desktop: the ⋯ menu opens to ${items.join(', ')}`);
ok(await page.locator('.chat-head .agent-menu-list > .agent-menu-mute').innerText() === 'Mute this chat', 'desktop: and Mute this chat, last');
ok((await page.locator('.chat-head .agent-menu-list a[href^="#/brain"]').count()) === 1, 'desktop: Brain opens the reader in Logos (no Obsidian app)');
await page.locator('.chat-head .agent-menu > summary').click();
// Chat and Chats are one control (30 Nov): no ≡ of its own; Chat in the pill shows or hides the list.
ok(await page.locator('.chat-head .side-reopen:visible, .chat-head .conv-btn:visible').count() === 0, 'desktop: no separate Chats button');
await page.locator('.chat-head .switch-btn').click(); await page.waitForTimeout(500);
const pop = await page.locator('.switch-pop:not([hidden])').boundingBox();
const covered = await page.evaluate(([x, y]) => !document.elementFromPoint(x, y)?.closest('.switch-pop'), [pop.x + pop.width - 12, pop.y + pop.height - 12]);
ok(!covered, 'desktop: the agent switcher is solid: no message bubble is drawn over it');
await page.keyboard.press('Escape'); await page.mouse.click(900, 600); await page.waitForTimeout(300);
ok(await page.getByText('Show all', { exact: true }).count() === 0, 'a long message has no "Show all" words');
// An agent's answer is laid out as a page and never folded (9 Dec: the page style is the only one now).
ok(await page.locator('.mx-turn.agent .msg.assistant:not(.person).foldable').count() === 0, 'a long answer from the agent is not folded');
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(1500);
// Beta in the menu: on the Manage heading (UI review, 28 Nov: not beside each of People, Models and Claude Advisor),
// and beside Email (9 Dec: the Email page is Beta, and it is not under Manage).
const betas = await page.$$eval('.nav-links .beta-tag', (els) => els.map((e) => { const a = e.closest('a');
  return a ? a.querySelector('.nav-label').textContent : `heading:${e.closest('.nav-group').querySelector('.nav-group-name').textContent}`; }));
ok(JSON.stringify(betas.sort()) === JSON.stringify(['Email', 'heading:Manage']) && await page.locator('.nav-group .beta-tag').isVisible() && await page.locator('.nav-links a[data-view="email"] .beta-tag').isVisible(),
  `Beta in the menu: on the Manage heading and beside Email, not beside People, Models or Claude Advisor (${betas})`);
await browser.close();
