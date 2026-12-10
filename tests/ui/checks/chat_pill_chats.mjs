// Chat and Chats are one button (30 Nov): in an agent's chat, Chat in the view pill shows or hides the Chats list
// (desktop: the side panel; phone: the panel from the bottom); no ≡ or "☰ Chats" of its own. From another view Chat opens the chat.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mobile, tag] of [[1024, 768, false, 'desk'], [412, 915, true, 'phone']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(3000);
  const tap = (l) => (mobile ? l.tap() : l.click());
  const pill = page.locator('.chat-head .agent-menu > summary');
  const item = page.locator('.chat-head .agent-tab-chats');
  const listShown = () => page.evaluate((m) => { const s = document.getElementById('chat-side');
    return m ? s.classList.contains('open') : !s.classList.contains('tucked') && getComputedStyle(s).display !== 'none' && s.getBoundingClientRect().width > 0; }, mobile);
  ok(await page.locator('.chat-head .side-reopen:visible, .chat-head .conv-btn:visible').count() === 0, `${tag}: no separate Chats button in the head`);
  ok(await page.locator('.mx-chips .mx-chip.panel:visible').count() === (mobile ? 1 : 0), `${tag}: ${mobile ? 'the ☰ at the start of the chats row (10 Dec)' : 'no chats row'}`);
  ok(!/\bnull\b/.test(await page.locator('.mx-chips').first().textContent().catch(() => '')), `${tag}: the chats row never says "null"`);
  const start = await listShown();
  await tap(pill); await page.waitForTimeout(250);
  ok(await item.isVisible() && (await item.getAttribute('aria-expanded')) === String(start) && (await item.getAttribute('aria-controls')) === 'chat-side',
    `${tag}: Chat in the pill, with ▾ and whether the list is open (${await item.getAttribute('aria-expanded')})`);
  ok((await item.locator('.agent-tab-hint').textContent()) === (start ? 'Hide chats' : 'Show chats'), `${tag}: it says what it will do`);
  await page.screenshot({ path: `${process.argv[2]}/${mobile ? '' : 'desk/'}chat-pill-${tag}.png` });
  await tap(item); await page.waitForTimeout(700);
  ok(await listShown() === !start, `${tag}: a tap ${start ? 'hides' : 'shows'} the Chats list`);
  ok(!(await page.locator('.chat-head .agent-menu').getAttribute('open')), `${tag}: and the pill closes`);
  if (mobile) {
    await page.screenshot({ path: `${process.argv[2]}/chat-pill-list-${tag}.png` });
    await page.keyboard.press('Escape'); await page.waitForTimeout(400);
    ok(!(await listShown()), `${tag}: Escape closes the list`);
  } else {
    await tap(pill); await page.waitForTimeout(250);
    ok((await item.getAttribute('aria-expanded')) === String(!start), `${tag}: the pill knows the list's new state`);
    await tap(item); await page.waitForTimeout(700);
    ok(await listShown() === start, `${tag}: tapped again, back as it was`);
  }
  // From another view, Chat opens the chat (a link, as before).
  await page.goto(BASE + '#/agents/gary/settings'); await page.waitForTimeout(1800);
  await tap(page.locator('.agent-menu > summary')); await page.waitForTimeout(250);
  const chatLink = page.locator('.agent-menu-list a.agent-tab', { hasText: 'Chat' });
  ok(await chatLink.getAttribute('href') === '#/chat/gary' && await page.locator('.agent-tab-chats').count() === 0, `${tag}: elsewhere Chat is the link to the chat`);
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
