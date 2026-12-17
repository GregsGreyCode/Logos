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
  await page.addInitScript(() => { try { if (!sessionStorage.getItem('rail.init')) { sessionStorage.setItem('rail.init', '1'); localStorage.setItem('fake.groups', '20'); localStorage.setItem('fake.hhDm', '1'); } } catch (e) {} });
  await page.goto(`${BASE}#/chat`); await page.waitForTimeout(2500);
  // 1. Agents page: the column, by the menu, full height; the agents float to its right.
  const rail = await box(page, '#rooms-rail'), nav = await box(page, '.nav');
  ok(rail && await page.locator('#rooms-rail').isVisible() && near(rail.x, nav.x + nav.width) && near(rail.height, hgt), `${w}: #/chat: the chats column is by the menu, full height`);
  ok(await page.locator('.void-field').evaluate((e, r) => e.getBoundingClientRect().left >= r, rail.x + rail.width), `${w}: the floating agents are to its right`);
  ok(await page.locator('.chat.void > .void-groups').count() === 0, `${w}: the Agents page has no list of its own (one list, in the column)`);
  await page.screenshot({ path: `${out}/wide/rail-${w}-agents.png` });
  // 2. Into Gary's agent: the column is the same element, its row lit, the conversations under it.
  await page.evaluate(() => { document.getElementById('rooms-rail').dataset.t = 'x'; document.querySelector('#rooms-rail .void-groups').dataset.t = 'y'; });
  await page.locator('#rooms-rail a.void-group[data-kind="agent"]', { hasText: "Gary's agent" }).click();
  ok(await waitFor(page, () => !!document.querySelector('.rail-nest .conv-link')), `${w}: the conversations are under the agent's row`);
  ok(/#\/chat\/gary$/.test(page.url()), `${w}: URL is the agent's chat`);
  const kept = await page.evaluate(() => ({ a: document.getElementById('rooms-rail').dataset.t, l: document.querySelector('#rooms-rail .void-groups').dataset.t }));
  ok(kept.a === 'x' && kept.l === 'y', `${w}: the column and its list are the same elements (not drawn again)`);
  const lit = await page.evaluate(() => { const r = document.querySelector('#rooms-rail a.void-group[aria-current="page"]'); return r ? { agent: r.dataset.agent, next: r.closest('.void-item').nextElementSibling?.className || '' } : null; });
  ok(lit && lit.agent === 'gary' && /rail-nest/.test(lit.next), `${w}: its row is lit and the nest is right after it`);
  ok(await page.locator('.rail-nest .conv-link[aria-current="true"]', { hasText: 'Main conversation' }).count() === 1, `${w}: "Main conversation" is lit in the nest`);
  ok(await page.locator('#chat-side').evaluate((e) => !e.offsetParent || e.getBoundingClientRect().width === 0), `${w}: the chat's own list is not on screen as well`);
  // The two sections (13 Dec): Agents in the API's fixed order with a link heading, Groups below with + New group; no filter chips.
  const secs = await page.evaluate(() => [...document.querySelectorAll('#rooms-rail .void-sec')].map((x) => ({ sec: x.dataset.sec, head: x.querySelector('.void-sec-title')?.textContent, rows: [...x.querySelectorAll('a.void-group')].map((a) => a.dataset.agent || a.dataset.kind) })));
  ok(secs.length === 2 && secs[0].sec === 'agents' && secs[1].sec === 'groups' && secs[0].head === 'Agents' && secs[1].head === 'Groups', `${w}: sections Agents then Groups`);
  const apiOrder = await page.evaluate(async () => (await (await fetch('/api/v2/agents')).json()).agents.map((a) => a.name));
  ok(JSON.stringify(secs[0].rows) === JSON.stringify(apiOrder.filter((n) => secs[0].rows.includes(n))) && secs[0].rows.length >= 2, `${w}: agents are in their fixed order (${secs[0].rows})`);
  ok(await page.locator('#rooms-rail .void-filters, #rooms-rail .void-filters .chip').count() === 0 && await page.locator('#rooms-rail .void-sec[data-sec="groups"] .void-new').count() === 1 && await page.locator('#rooms-rail .void-sec[data-sec="agents"] .void-new').count() === 0, `${w}: no filter chips; + New group is in the Groups heading`);
  ok(await page.locator('#rooms-rail .void-sec[data-sec="groups"] > :nth-child(2).invite').count() === 1, `${w}: an invitation is first in Groups`);
  ok(await page.locator('#rooms-rail .void-sec[data-sec="agents"] a.void-group').count() === await page.locator('#rooms-rail .void-sec[data-sec="agents"] .void-group-last').count(), `${w}: agent rows have the group row's second line (the column shows each one's last message)`);
  const unreadBtn = page.locator('#rooms-rail .void-unread-toggle');
  ok(await unreadBtn.count() === 1 && await unreadBtn.getAttribute('aria-pressed') === 'false' && await page.evaluate(() => { const t = document.querySelector('#rooms-rail .void-unread-toggle'), b = t.getBoundingClientRect(); const at = (y) => document.elementFromPoint(b.left + b.width / 2, y) === t; return !at(b.top - 20) && !at(b.bottom + 20) && at(b.top - 5) && at(b.bottom + 5); }), `${w}: Unread is a 44 px target (a 30 px pill, its hit area reaches 7 px past it, on the Agents heading's line)`);
  const link = await page.evaluate(() => { const a = document.querySelector('#rooms-rail a.void-sec-link'); const r = a.getBoundingClientRect(); return { href: a.getAttribute('href'), h: r.height, cur: a.getAttribute('aria-current'), deco: getComputedStyle(a).textDecorationLine }; });
  ok(link.href === '#/chat' && link.h >= 43.5 && !link.cur, `${w}: the Agents heading links to the Agents page, 44 px (${link.h})`);
  // No top bar; ⋯ on the lit row; the account initial at the foot of the side menu; the agent's status as a dot.
  const head = await page.evaluate(() => { const e = document.querySelector('section.chat > .chat-head'); return { h: e.getBoundingClientRect().height, vis: [...e.querySelectorAll('.agent-back, .agent-bar-switch, .agent-menu, .chat-mute-slot')].filter((x) => x.offsetParent).length }; });
  ok(head.h < 1 && head.vis === 0, `${w}: no chat top bar while the column shows (${head.h}, ${head.vis} visible parts)`);
  const dots = await page.locator('#rooms-rail .rail-acts details.agent-menu > summary').boundingBox();
  const litRow = await box(page, '#rooms-rail a.void-group[aria-current="page"]');
  ok(dots && dots.width >= 43.5 && dots.height >= 43.5 && dots.x > litRow.x + litRow.width - 70 && dots.y >= litRow.y && dots.y + dots.height <= litRow.y + litRow.height + 1, `${w}: the ⋯ is on the lit row, 44 px`);
  ok(await page.locator('#rooms-rail .rail-acts .agent-tab-chats').count() === 1 && await page.locator('.chat-head .agent-menu').count() === 0, `${w}: the chat's menu (with Hide chats) moved to the row`);
  ok(await page.locator('#rooms-rail .rail-panel-btn:visible').count() === 0, `${w}: no side-panel button while the chat has no panel`);
  // 13 Dec: the menu opened from the row is whole and on top of the chat (it was cut at the column's edge, under the chat).
  await page.locator('#rooms-rail .rail-acts details.agent-menu > summary').click(); await page.waitForTimeout(250);
  const seen = await page.evaluate(() => {
    const l = document.querySelector('#rooms-rail .rail-acts .agent-menu-list'); if (!l) return 'no menu';
    const r = l.getBoundingClientRect(), bad = [];
    for (const [fx, fy] of [[0.15, 0.1], [0.85, 0.1], [0.15, 0.9], [0.85, 0.9], [0.5, 0.5]]) { const e = document.elementFromPoint(r.left + r.width * fx, r.top + r.height * fy); if (!e || !l.contains(e)) bad.push(`${fx},${fy}: ${e ? e.className : 'nothing'}`); }
    return bad.join('; ');
  });
  ok(seen === '', `${w}: the row's ⋯ menu is whole, above the chat${seen ? ` (${seen})` : ''}`);
  await page.evaluate(() => { document.querySelector('#rooms-rail .rail-acts details.agent-menu').open = false; }); await page.waitForTimeout(150);
  const av = await box(page, '#acct-btn-desk'); const navB = await box(page, '.nav');
  ok(av && av.x >= navB.x && av.x + av.width <= navB.x + navB.width && av.y + av.height > hgt - 70 && av.y > hgt / 2, `${w}: the account initial is at the foot of the side menu`);
  await page.locator('#acct-btn-desk').click(); await page.waitForTimeout(250);
  const sheetB = await box(page, '#acct-sheet');
  ok(sheetB && sheetB.x >= 0 && sheetB.y >= 0 && sheetB.y + sheetB.height <= av.y + 4 && await page.locator('#acct-sheet .logout-btn').isVisible(), `${w}: its menu opens above it and works`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(150);
  const st = page.locator('#rooms-rail a.void-group[data-agent="gary"] .void-status');
  ok(await st.count() === 1 && /Idle|Ready|Thinking|Waking|Waiting|Not running|Unplugged/.test(await st.getAttribute('aria-label')) && await st.getAttribute('title') === await st.getAttribute('aria-label'), `${w}: the agent's status is a dot with a label (${await st.getAttribute('aria-label')})`);
  const minH = await page.locator('.rail-nest .conv-link').evaluateAll((a) => Math.min(...a.map((x) => x.getBoundingClientRect().height)));
  ok(minH >= 43.5, `${w}: the conversations are 44 px high (${minH})`);
  const chatX = (await box(page, 'section.chat')).x;
  await page.screenshot({ path: `${out}/wide/rail-${w}-chat.png` });
  // 3. Ctrl+K opens the switcher still.
  await page.keyboard.press('Control+k'); await page.waitForTimeout(400);
  ok(await page.locator('.switch-pop:visible').count() === 1, `${w}: Ctrl+K opens the switcher`);
  ok(await page.locator('.switch-pop:visible .switch-all:visible').count() === 0, `${w}: the switcher has no "All agents and chats" while the column shows`);
  await page.screenshot({ path: `${out}/wide/rail-${w}-switcher.png` });
  const pp = await box(page, '.switch-pop'), cc = await box(page, 'section.chat');
  ok(pp.x >= cc.x && pp.x + pp.width <= cc.x + cc.width && pp.y >= 0 && pp.y + pp.height <= hgt, `${w}: the switcher's pop is inside the chat, in view`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  ok(await page.locator('.switch-pop:visible').count() === 0 && await page.evaluate(() => document.activeElement?.id === 'chat-input'), `${w}: Escape closes it and the message box has the focus`);
  // 4. A group: the column stays, the chat does not jump, no nest.
  await page.locator('#rooms-rail a.void-group[data-kind="group"]', { hasText: 'Household' }).first().click();
  ok(await waitFor(page, () => /group/.test(location.hash) && !!document.querySelector('#rooms-rail a.void-group[aria-current="page"][data-kind="group"]')), `${w}: the group's row is lit`);
  await page.waitForTimeout(1200);
  ok((await page.evaluate(() => document.getElementById('rooms-rail').dataset.t)) === 'x', `${w}: still the same column`);
  ok(await page.locator('.rail-nest').count() === 0 || !(await page.locator('.rail-nest').first().isVisible()), `${w}: a group has no conversations under it`);
  ok(await page.evaluate(() => document.querySelector('section.chat > .chat-head').getBoundingClientRect().height < 1), `${w}: a group has no top bar either`);
  ok(await page.locator('#rooms-rail a.void-group[aria-current="page"] .void-count').first().getAttribute('aria-label').then((t) => /^\d+ members$/.test(t)), `${w}: the group's row shows its member count`);
  await page.locator('#rooms-rail .rail-acts details.agent-menu > summary').click(); await page.waitForTimeout(200);
  const mem = page.locator('.rail-acts .agent-menu-members');
  ok(await mem.isVisible() && (await mem.boundingBox()).height >= 43.5 && await page.locator('.rail-acts .agent-tab-chats').count() === 1, `${w}: Members and Hide chats are in the group's ⋯ menu`);
  const popB = await box(page, '.rail-acts .agent-menu-list');
  ok(popB.x >= 0 && popB.x + popB.width <= w && popB.y + popB.height <= hgt, `${w}: the ⋯ menu is not cut off by the column`);
  await mem.click(); await page.waitForTimeout(500);
  ok(await page.locator('#chat-side').evaluate((e) => !e.classList.contains('tucked')), `${w}: Members opens the group's panel`);
  await page.locator('#rooms-rail .rail-acts details.agent-menu > summary').click(); await page.locator('.rail-acts .agent-menu-members').click(); await page.waitForTimeout(500);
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
  ok(await page.locator('.chat-head .mx-crumb:visible').count() === 0 && await page.locator('.chat-head h1').count() === 1 && await page.locator('#rooms-rail .rail-acts details.agent-menu').count() === 1, `${w}: a thread has no top bar: its heading is for screen readers, its ⋯ is on the agent's row`);
  await page.screenshot({ path: `${out}/wide/rail-${w}-thread.png` });
  // 6. Scroll place: the column scrolled down keeps its place when a row is clicked.
  await page.evaluate(() => { document.getElementById('rooms-rail').scrollTop = 300; });
  const before = await page.evaluate(() => document.getElementById('rooms-rail').scrollTop);
  await page.locator('#rooms-rail a.void-group[data-kind="group"]').nth(2).click({ force: true }); await page.waitForTimeout(1500);
  const after = await page.evaluate(() => document.getElementById('rooms-rail').scrollTop);
  ok(before > 100 && near(after, before, 2), `${w}: the column keeps its scroll place on a switch (${before} -> ${after})`);
  // 7. Hide chats: the column goes (and stays hidden on reload), Show brings it back.
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2200);
  const pill = page.locator('#rooms-rail .rail-acts details.agent-menu > summary').first();
  await pill.click(); await page.locator('.rail-acts .agent-tab-chats').click(); await page.waitForTimeout(500);
  ok(!(await page.locator('#rooms-rail').isVisible()), `${w}: Chat · Hide chats hides the column`);
  ok(await page.locator('.agent-back:visible').count() >= 1 && await page.locator('.switch-caret:visible').count() >= 1 && await page.locator('.chat-head .agent-menu:visible').count() === 1, `${w}: with the column hidden, the top bar is back: ‹, ▾ and the ⋯ menu`);
  await page.reload(); await page.waitForTimeout(2200);
  ok(!(await page.locator('#rooms-rail').isVisible()), `${w}: still hidden after a reload`);
  await page.locator('.chat-head .agent-menu > summary').first().click(); await page.locator('.chat-head .agent-tab-chats').click(); await page.waitForTimeout(600);   // Show chats, from the bar
  ok(await page.locator('#rooms-rail').isVisible() && await page.locator('.rail-nest .conv-link').count() > 0 && await page.locator('#rooms-rail .rail-acts details.agent-menu').count() === 1, `${w}: Show chats brings the column, the conversations and the ⋯ back`);
  // The Agents page: the heading is lit; a stale ?beside= is dropped and the first chat opens.
  await page.goto(`${BASE}#/chat`); await page.waitForTimeout(1500);
  ok(await page.locator('#rooms-rail a.void-sec-link[aria-current="page"]').count() === 1, `${w}: on the Agents page its heading is lit`);
  await page.goto(`${BASE}#/chat/gary?beside=household/group/%21group%3Atest`); await page.waitForTimeout(1800);
  ok(!/beside/.test(page.url()) && /#\/chat\/gary$/.test(page.url()) && await page.locator('section.chat').count() === 1, `${w}: a stale ?beside= link is stripped and opens the first chat (${page.url().split('#')[1]})`);
  await page.locator('#rooms-rail a.void-sec-link').click(); await page.waitForTimeout(600);
  ok(/#\/chat$/.test(page.url()), `${w}: the Agents heading goes to the Agents page`);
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
  await page.evaluate(() => { document.documentElement.classList.add('panel-tuck'); });   // what panel.js fit() does when a panel needs the room
  await page.waitForTimeout(500);
  ok(!(await page.locator('#rooms-rail').isVisible()) && await page.locator('.chat-head .agent-back:visible').count() >= 1 && await page.locator('.chat-head .switch-caret:visible').count() >= 1, '1280: tucked for a panel: no column; the top bar (‹, ▾, ⋯) is back');
  ok(await page.locator('.chat-head .agent-menu:visible').count() === 1 && await page.locator('#rooms-rail .rail-acts details').count() === 0, '1280: tucked: the ⋯ menu is in the bar again');
  ok(await page.locator('.rail-nest').count() === 0 || !(await page.locator('.rail-nest').first().isVisible()), '1280: tucked: the conversations are not left in the hidden column');
  await page.evaluate(() => { document.documentElement.classList.remove('panel-tuck'); }); await page.waitForTimeout(500);
  ok(await page.locator('#rooms-rail').isVisible() && await page.locator('.chat-head .agent-back:visible').count() === 0, '1280: the panel gone: the column is back and the bar is gone');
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
  await page.screenshot({ path: `${out}/wide/rail-phone-agents.png`, fullPage: true });
  ok(await page.locator('.void-sec[data-sec="agents"]').count() === 1 && await page.locator('.void-sec[data-sec="groups"]').count() === 1 && await page.locator('.void-tab').count() === 2 && await page.locator('.void-sec-link').count() === 0, '412: the phone list has the same two lists, as tabs (the Agents label is not a link on the Agents page itself)');
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2500);
  ok(!(await page.locator('#rooms-rail').isVisible()) && await page.locator('.mx-chips.phone-only').count() >= 1, '412: in a chat, no column; the chips strip');
  ok(errs.length === 0, `412: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
