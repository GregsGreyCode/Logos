// The chats column (13 Dec, rail.js): from 1100 px every Agents screen has the same list on its left, kept across switches
// (not drawn again, scroll place kept), the open chat's row lit, an agent's conversations under its row. Phone and the slim
// menu are as they were. (Chunks A-C of the desktop Agents plan; the header's ‹ and ▾ going away is chunk D.)
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const GROUP = '#/chat/household/group/%21group%3Atest';
const box = (page, s) => page.locator(s).first().boundingBox();
const near = (a, b, d = 1) => Math.abs(a - b) <= d;
const waitFor = (page, fn, arg) => page.waitForFunction(fn, arg, { timeout: 6000 }).then(() => true).catch(() => false);

for (const [w, hgt] of [[1280, 800], [1440, 900], [1920, 1080]]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.addInitScript(() => { try { if (!sessionStorage.getItem('rail.init')) { sessionStorage.setItem('rail.init', '1'); localStorage.setItem('fake.groups', '20'); } } catch (e) {} });
  await page.goto(`${BASE}#/chat`); await page.waitForTimeout(2500);
  // 1. Agents page: the column, by the menu, full height; the agents float to its right.
  const rail = await box(page, '#rooms-rail'), nav = await box(page, '.nav');
  ok(rail && await page.locator('#rooms-rail').isVisible() && near(rail.x, nav.x + nav.width) && near(rail.height, hgt), `${w}: #/chat: the chats column is by the menu, full height`);
  ok(await page.locator('.void-field').evaluate((e, r) => e.getBoundingClientRect().left >= r, rail.x + rail.width), `${w}: the floating agents are to its right`);
  ok(await page.locator('.chat.void > .void-groups').count() === 0, `${w}: the Agents page has no list of its own (one list, in the column)`);
  // 2. Into Gary's agent: the column is the same element, its row lit, the conversations under it.
  await page.evaluate(() => { document.getElementById('rooms-rail').dataset.t = 'x'; document.querySelector('#rooms-rail .void-groups').dataset.t = 'y'; });
  await page.locator('#rooms-rail a.void-group[data-kind="agent"]', { hasText: "Gary's agent" }).click();
  ok(await waitFor(page, () => !!document.querySelector('.rail-nest .conv-link')), `${w}: the conversations are under the agent's row`);
  ok(/#\/chat\/gary$/.test(page.url()), `${w}: URL is the agent's chat`);
  const kept = await page.evaluate(() => ({ a: document.getElementById('rooms-rail').dataset.t, l: document.querySelector('#rooms-rail .void-groups').dataset.t }));
  ok(kept.a === 'x' && kept.l === 'y', `${w}: the column and its list are the same elements (not drawn again)`);
  const lit = await page.evaluate(() => { const r = document.querySelector('#rooms-rail a.void-group[aria-current="page"]'); return r ? { agent: r.dataset.agent, next: r.nextElementSibling?.className || '' } : null; });
  ok(lit && lit.agent === 'gary' && /rail-nest/.test(lit.next), `${w}: its row is lit and the nest is right after it`);
  ok(await page.locator('.rail-nest .conv-link[aria-current="true"]', { hasText: 'Main conversation' }).count() === 1, `${w}: "Main conversation" is lit in the nest`);
  ok(await page.locator('#chat-side').evaluate((e) => !e.offsetParent || e.getBoundingClientRect().width === 0), `${w}: the chat's own list is not on screen as well`);
  ok(await page.locator('.chat-head .agent-back:visible').count() === 0 && await page.locator('.chat-head .switch-caret:visible').count() === 0, `${w}: no ‹ and no ▾ while the column shows`);
  const bb = await page.locator('.chat-head .agent-bar-switch').boundingBox();
  ok(bb && bb.height >= 43.5, `${w}: the name is still a 44 px target`);
  const minH = await page.locator('.rail-nest .conv-link').evaluateAll((a) => Math.min(...a.map((x) => x.getBoundingClientRect().height)));
  ok(minH >= 43.5, `${w}: the conversations are 44 px high (${minH})`);
  const chatX = (await box(page, 'section.chat')).x;
  await page.screenshot({ path: `${out}/wide/rail-${w}-chat.png` });
  // 3. Ctrl+K opens the switcher still.
  await page.keyboard.press('Control+k'); await page.waitForTimeout(400);
  ok(await page.locator('.switch-pop:visible').count() === 1, `${w}: Ctrl+K opens the switcher`);
  ok(await page.locator('.switch-pop:visible .switch-all:visible').count() === 0, `${w}: the switcher has no "All agents and chats" while the column shows`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  await page.locator('.chat-head .agent-bar-switch').click(); await page.waitForTimeout(300);
  ok(await page.locator('.switch-pop:visible').count() === 1, `${w}: a click on the name opens the switcher`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  // 4. A group: the column stays, the chat does not jump, no nest.
  await page.locator('#rooms-rail a.void-group[data-kind="group"]', { hasText: 'Household' }).first().click();
  ok(await waitFor(page, () => /group/.test(location.hash) && !!document.querySelector('#rooms-rail a.void-group[aria-current="page"][data-kind="group"]')), `${w}: the group's row is lit`);
  await page.waitForTimeout(1200);
  ok((await page.evaluate(() => document.getElementById('rooms-rail').dataset.t)) === 'x', `${w}: still the same column`);
  ok(await page.locator('.rail-nest').count() === 0 || !(await page.locator('.rail-nest').first().isVisible()), `${w}: a group has no conversations under it`);
  ok(await page.locator('.chat-head .group-bar .agent-back:visible, .chat-head .switch-caret:visible').count() === 0, `${w}: a group's header has no ‹ and no ▾ either`);
  const mem = page.locator('.chat-head .side-reopen');
  ok(await mem.count() === 1 && await mem.getAttribute('aria-label') === 'Members' && (await mem.textContent()).includes('Members') && (await mem.boundingBox()).height >= 43.5, `${w}: the group's button says Members (people icon, 44 px)`);
  ok(near((await box(page, 'section.chat')).x, chatX, 2), `${w}: the chat did not shift sideways (${Math.round(chatX)} -> ${Math.round((await box(page, 'section.chat')).x)})`);
  await page.screenshot({ path: `${out}/wide/rail-${w}-group.png` });
  // 5. Back to Gary, a thread from the nest: both lit, the nest element kept across the switch.
  await page.evaluate(() => { window.__mx.addThread('!dm:test', 'Dentist next week', 'Booked.'); });
  await page.locator('#rooms-rail a.void-group[data-kind="agent"]', { hasText: "Gary's agent" }).click();
  await waitFor(page, () => !!document.querySelector('.rail-nest .conv-link[href*="/thread/"]'));
  await page.evaluate(() => { document.querySelector('.rail-nest').dataset.t = 'n'; });
  await page.locator('.rail-nest .conv-link', { hasText: 'Dentist' }).click();
  ok(await waitFor(page, () => /thread/.test(location.hash) && document.querySelector('.rail-nest .conv-link[aria-current="true"]')?.textContent.includes('Dentist')), `${w}: the thread's row is lit in the nest`);
  await page.waitForTimeout(100);
  ok(await page.evaluate(() => document.querySelector('.rail-nest')?.dataset.t === 'n' && document.querySelector('#rooms-rail a.void-group[aria-current="page"]')?.dataset.agent === 'gary'), `${w}: the agent's row is still lit and the nest is the same element`);
  ok(await page.locator('.chat-head .mx-crumb-rest:visible').count() === 0 && await page.locator('.chat-head .mx-crumb-agent:visible').count() === 1, `${w}: a thread's crumb keeps the agent's name, not "Main conversation ›"`);
  await page.screenshot({ path: `${out}/wide/rail-${w}-thread.png` });
  // 6. Scroll place: the column scrolled down keeps its place when a row is clicked.
  await page.evaluate(() => { document.getElementById('rooms-rail').scrollTop = 300; });
  const before = await page.evaluate(() => document.getElementById('rooms-rail').scrollTop);
  await page.locator('#rooms-rail a.void-group[data-kind="group"]').nth(2).click({ force: true }); await page.waitForTimeout(1500);
  const after = await page.evaluate(() => document.getElementById('rooms-rail').scrollTop);
  ok(before > 100 && near(after, before, 2), `${w}: the column keeps its scroll place on a switch (${before} -> ${after})`);
  // 7. Hide chats: the column goes (and stays hidden on reload), Show brings it back.
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2200);
  const pill = page.locator('.chat-head .agent-menu > summary').first();
  await pill.click(); await page.locator('.chat-head .agent-tab-chats').click(); await page.waitForTimeout(500);
  ok(!(await page.locator('#rooms-rail').isVisible()), `${w}: Chat · Hide chats hides the column`);
  ok(await page.locator('.agent-back:visible').count() >= 1 && await page.locator('.switch-caret:visible').count() >= 1, `${w}: with the column hidden, ‹ and ▾ are there`);
  await page.reload(); await page.waitForTimeout(2200);
  ok(!(await page.locator('#rooms-rail').isVisible()), `${w}: still hidden after a reload`);
  await page.locator('.chat-head .agent-menu > summary').first().click(); await page.locator('.chat-head .agent-tab-chats').click(); await page.waitForTimeout(600);
  ok(await page.locator('#rooms-rail').isVisible() && await page.locator('.rail-nest .conv-link').count() > 0, `${w}: Show chats brings the column and the conversations back`);
  // Leaving Agents takes it away; a screen elsewhere is not changed.
  await page.goto(`${BASE}#/lists`); await page.waitForTimeout(1200);
  ok(!(await page.locator('#rooms-rail').isVisible()) && await page.locator('.rail-nest').count() === 0, `${w}: no column on other screens`);
  ok(errs.length === 0, `${w}: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// A side panel needs the room: the column is tucked and ‹ and ▾ are back; the chat's own list is reachable (Chat · Show chats).
{
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2500);
  ok(await page.locator('#rooms-rail').isVisible(), '1280: column shown to begin with');
  await page.locator('.chat-head .agent-menu > summary').first().click();
  await page.evaluate(() => { document.documentElement.classList.add('panel-tuck'); });   // what panel.js fit() does when a panel needs the room
  await page.waitForTimeout(500);
  ok(!(await page.locator('#rooms-rail').isVisible()) && await page.locator('.chat-head .agent-back:visible').count() >= 1 && await page.locator('.chat-head .switch-caret:visible').count() >= 1, '1280: tucked for a panel: no column; ‹ and ▾ are back');
  ok(await page.locator('.rail-nest').count() === 0 || !(await page.locator('.rail-nest').first().isVisible()), '1280: tucked: the conversations are not left in the hidden column');
  await page.evaluate(() => { document.querySelector('.chat-head .agent-menu')?.removeAttribute('open'); });
  await page.evaluate(() => { document.documentElement.classList.remove('panel-tuck'); }); await page.waitForTimeout(500);
  ok(await page.locator('#rooms-rail').isVisible() && await page.locator('.chat-head .agent-back:visible').count() === 0, '1280: the panel gone: the column and the bare header are back');
  await page.context().close();
}
// Under 1100 px: no column; the slim menu's Agents page stacks agents, then chats (as before).
{
  const page = await (await browser.newContext({ viewport: { width: 1024, height: 768 } })).newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}#/chat`); await page.waitForTimeout(2200);
  ok(!(await page.locator('#rooms-rail').isVisible()), '1024: no chats column');
  ok(await page.locator('.chat.void > .void-groups').count() === 1, '1024: the Agents page has its own list');
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2500);
  ok(!(await page.locator('#rooms-rail').isVisible()) && await page.locator('.agent-back:visible').count() >= 1 && await page.locator('.switch-caret:visible').count() >= 1, '1024: in a chat, no column; ‹ and ▾ are there');
  ok(errs.length === 0, `1024: no page errors ${errs.join('|')}`);
  await page.context().close();
}
// A phone: as before.
{
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}#/chat`); await page.waitForTimeout(2200);
  ok(!(await page.locator('#rooms-rail').isVisible()) && await page.locator('.chat.void > .void-groups').count() === 1, '412: no column; the Agents page has its list');
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2500);
  ok(!(await page.locator('#rooms-rail').isVisible()) && await page.locator('.mx-chips.phone-only').count() >= 1, '412: in a chat, no column; the chips strip');
  ok(errs.length === 0, `412: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
