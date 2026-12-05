// Muting one chat (1 Dec; 5 Dec: from the ⋯ menu of an agent's chat, not a bell in its header): it offers For 1 hour / For 8 hours / Until tomorrow morning /
// Until I turn it back on / Only when I'm mentioned; a muted chat shows the struck-through bell in its header and in
// the Chats list; holding (right-clicking) the chat in the list offers Unmute. Kept with the login (chat_mutes).
// In a group, a message that names someone tells Logos whom (for their "only when mentioned").
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const puts = [], mentions = [];
await page.route('**/api/v2/me/prefs', (r) => { puts.push(r.request().postDataJSON()); r.fulfill({ json: {} }); });
await page.route('**/api/v2/push/mentions', (r) => { mentions.push(r.request().postDataJSON()); r.fulfill({ json: { kept: 1 } }); });
const lastMutes = () => [...puts].reverse().find((p) => 'chat_mutes' in p)?.chat_mutes;

await page.goto(`${base}/#/chat/gary`); await page.waitForTimeout(2500);
// 5 Dec: no bell in an agent's header until the chat is muted; muting is the last item of the ⋯ menu at its right end,
// which is three dots (no "Chat" word), a round 44 px target.
const bell = page.locator('.chat-head .chat-mute-btn').first();
const dots = page.locator('.chat-head .agent-menu > summary');
ok(await bell.isHidden(), 'an agent\'s chat: no bell in the header while it is not muted');
const d = await dots.evaluate((el) => { const r = el.getBoundingClientRect(); return { w: r.width, h: r.height, text: el.textContent.trim(), svg: !!el.querySelector('svg'), label: el.getAttribute('aria-label') }; });
ok(d.text === '' && d.svg && d.w >= 44 && d.h >= 44 && Math.abs(d.w - d.h) < 1 && d.label.startsWith('Chat: switch to'), `the menu button is three dots, round, 44 px, still named (${JSON.stringify(d)})`);
await dots.tap(); await page.waitForTimeout(300);
const muteItem = page.locator('.agent-menu-list .agent-menu-mute');
const names = await page.locator('.agent-menu-list [role="menuitem"]').allInnerTexts();
ok((await muteItem.innerText()).trim() === 'Mute this chat' && names.length === 7 && /Mute this chat/.test(names[6]) && /^Chat/.test(names[0]),
  `its menu: the views, then Mute this chat last (${names.map((n) => n.replace(/\s+/g, ' ').trim()).join(' / ')})`);
ok(await muteItem.evaluate((el) => parseFloat(getComputedStyle(el).borderTopWidth) >= 1 && el.getBoundingClientRect().height >= 44), 'under a thin line, a 44 px row');
await page.screenshot({ path: `${process.argv[2]}/chat-topbar-menu-phone.png` });
await muteItem.tap(); await page.waitForTimeout(300);
ok(!(await page.locator('.chat-head .agent-menu').getAttribute('open')), 'the ⋯ menu closes as the mute menu opens');
const items = await page.locator('.mute-menu [role="menuitem"]').allInnerTexts();
ok(['For 1 hour', 'For 8 hours', 'Until tomorrow morning', 'Until I turn it back on', 'Only when I\'m mentioned'].every((t) => items.includes(t)),
  `its menu: ${items.join(' / ')}`);
ok((await page.locator('.mute-menu').innerText()).includes('Settings › Notifications'), 'with the small print: requests still come through Notifications');
await page.screenshot({ path: `${process.argv[2]}/chat-mute-menu.png` });
await page.locator('.mute-item', { hasText: 'For 1 hour' }).tap(); await page.waitForTimeout(400);
const m1 = lastMutes() || {};
const until = m1['!dm:test']?.until || 0;
ok(m1['!dm:test']?.mode === 'all' && Math.abs(until - (Date.now() / 1000 + 3600)) < 120, 'For 1 hour: kept as an hour\'s mute of this chat');
ok(await bell.isVisible() && await bell.evaluate((b) => b.classList.contains('muted')) && (await bell.getAttribute('aria-label')).startsWith('Muted until'),
  `muted: the struck-through bell shows in the header: "${await bell.getAttribute('aria-label')}"`);
ok(await page.locator('.mute-pop').count() === 0, 'the menu closes');
const pair = await page.evaluate(() => { const b = document.querySelector('.chat-head .chat-mute-btn').getBoundingClientRect(), m = document.querySelector('.chat-head .agent-menu > summary').getBoundingClientRect();
  return { bw: b.width, bh: b.height, mw: m.width, mh: m.height, dy: Math.abs((b.top + b.bottom) / 2 - (m.top + m.bottom) / 2), gap: m.left - b.right }; });
ok(Math.abs(pair.bw - pair.mw) < 1 && Math.abs(pair.bh - pair.mh) < 1 && pair.dy <= 1 && pair.gap >= 4 && pair.gap <= 12, `bell and ⋯ are one size, on one line, a small gap apart (${JSON.stringify(pair)})`);
await page.screenshot({ path: `${process.argv[2]}/chat-topbar-muted-phone.png` });
await dots.tap(); await page.waitForTimeout(300);
ok(/^Muted until .*: change or unmute$/.test((await muteItem.innerText()).trim()), `the menu's item says how it is muted ("${(await muteItem.innerText()).trim()}")`);
await muteItem.tap(); await page.waitForTimeout(300);
ok(await page.locator('.mute-menu .mute-item', { hasText: 'Unmute' }).count() === 1, 'and opens Unmute');
await page.keyboard.press('Escape'); await page.waitForTimeout(200);
// Elsewhere the pill still names where you are, and has no mute item.
await page.goto(`${base}/#/brain/gary`); await page.waitForTimeout(2000);
const brainPill = page.locator('.agent-menu > summary').first();
ok(/Brain/.test(await brainPill.textContent()) && !(await brainPill.evaluate((el) => el.classList.contains('agent-menu-dots'))) && await page.locator('.agent-menu-mute').count() === 0,
  `in the Brain the pill says Brain, with no mute item ("${(await brainPill.textContent()).trim()}")`);

// In the Chats list: the mark, and a hold (right click) offers Unmute.
await page.goto(`${base}/#/chat`); await page.waitForTimeout(2500);
const row = page.locator('a.void-group[data-room="!dm:test"]');
ok(await row.locator('.chat-muted').count() === 1, 'the Chats list shows the struck-through bell on it');
ok(await page.locator('a.void-group[data-room="!group:test"] .chat-muted').count() === 0, 'and not on the others');
await row.click({ button: 'right' }); await page.waitForTimeout(300);
ok(await page.locator('.mute-menu .mute-item', { hasText: 'Unmute' }).count() === 1, 'holding it (right click) offers Unmute');
await page.screenshot({ path: `${process.argv[2]}/chat-mute-unmute.png` });
await page.locator('.mute-item', { hasText: 'Unmute' }).click(); await page.waitForTimeout(500);
ok(!(lastMutes() || {})['!dm:test'], 'Unmute: gone from the kept list');
ok(await row.locator('.chat-muted').count() === 0, 'and the mark goes');
ok(page.url().endsWith('#/chat'), 'holding the row did not open the chat');

// A group: only when mentioned.
await page.goto(`${base}/#/chat/household/group/${encodeURIComponent('!group:test')}`); await page.waitForTimeout(2500);
ok(await page.locator('.chat-head .chat-mute-btn').isHidden(), 'a group\'s header keeps its room: no bell until it is muted');
await page.locator('.group-mute').evaluate((b) => b.click()); await page.waitForTimeout(300);   // in the group's panel (≡)
await page.locator('.mute-item', { hasText: 'Only when I\'m mentioned' }).click(); await page.waitForTimeout(400);
ok(await page.locator('.chat-head .chat-mute-btn').isVisible(), 'muted: the struck-through bell shows in its header');
ok((lastMutes() || {})['!group:test']?.mode === 'mentions' && (lastMutes() || {})['!group:test']?.until === 0, 'a group: only when mentioned, until turned back on');
ok((await page.locator('.chat-mute-btn').first().getAttribute('aria-label')).startsWith('Only when you\'re mentioned'), 'its bell says so');
// A message naming Béla tells Logos whom it names (never the words).
await page.fill('#chat-input', 'Béla, can you take the bins out?'); await page.locator('.send-btn').click(); await page.waitForTimeout(600);
ok(mentions.length === 1 && JSON.stringify(mentions[0].users) === '["@bela:test"]' && !JSON.stringify(mentions[0]).includes('bins'),
  `the page tells Logos it names Béla (${JSON.stringify(mentions)})`);
await page.fill('#chat-input', 'Nothing for anyone in particular'); await page.locator('.send-btn').click(); await page.waitForTimeout(600);
ok(mentions.length === 1, 'a message naming no one: nothing told');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
