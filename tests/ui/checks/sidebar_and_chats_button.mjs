import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [w, hgt] of [[1440, 900], [1024, 768]]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt } });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(2000);
  await page.mouse.wheel(0, 3000); await page.waitForTimeout(400);
  // (Sign out moved to the account menu at the top right, 30 Nov; the menu still stays put.)
  const nb = await page.locator('.nav').boundingBox();
  ok(nb && nb.y === 0 && Math.round(nb.height) === hgt, `${w}: the side menu as tall as the window after scrolling (y=${nb && Math.round(nb.y)})`);
  ok((await page.locator('.nav .logo').boundingBox()).y >= 0, `${w}: the menu did not scroll away`);
  await page.close();
}
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/greg`); await page.waitForTimeout(3000);
// Chat in the view pill shows or hides the chats (Greg, 30 Nov: one control; no icon of its own beside it).
const pill = page.locator('.chat-head .agent-menu > summary');
const viaPill = async () => { await pill.click(); await page.waitForTimeout(200); await page.locator('.chat-head .agent-tab-chats').click(); await page.waitForTimeout(600); };
ok(await page.locator('.chat-head .side-reopen').count() === 0, 'a chat: no separate chats icon in its header');
await pill.click(); await page.waitForTimeout(200);
const item = page.locator('.chat-head .agent-tab-chats');
ok(await item.isVisible() && (await item.getAttribute('aria-label')) === 'Chat: hide your chats' && (await item.getAttribute('aria-expanded')) === 'true', 'Chat in the pill says it hides the open list');
await page.screenshot({ path: process.argv[2] + '/desk/chat-pill-open.png', clip: { x: 700, y: 0, width: 740, height: 360 } });
await pill.click(); await page.waitForTimeout(200);
// From 1400 px the panel stays open on the left (Greg, 28 Nov): Chat hides it and brings it back.
ok(await page.locator('#chat-side').isVisible(), 'at 1440 the panel is open');
await viaPill();
ok(!(await page.locator('#chat-side').isVisible()), 'Chat hides it');
await viaPill();
ok(await page.locator('#chat-side').isVisible(), 'which opens the panel');
await page.screenshot({ path: process.argv[2] + '/desk/b2-chat.png' });
await browser.close();
