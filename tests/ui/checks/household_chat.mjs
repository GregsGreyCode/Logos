// The household's chat is a fixed thing (docs/matrix-chat.md, "The household's chat"): listed first among Groups under the
// household's name (the room itself still says "Household Group"), its panel (≡) has no Invite someone, no Remove and no
// Leave group (another group keeps all three), and where a person made the room that person's chat sends the right
// invitations, removals and name once; nothing when it is already right, when the household agent has the power, or when
// this person has none. Phone and desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const ROOM = '!group:test', G = '@gary:test', B = '@bela:test', HH = '@household-agent:test', ZED = '@zed:test', CLEO = '@cleo:test';
const GROUP = '#/chat/household/group/' + encodeURIComponent(ROOM);
const CREW = '#/chat/household/group/' + encodeURIComponent('!crew:test');
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const post = (p, body) => fetch(BASE + p, { method: 'POST', body: JSON.stringify(body || {}) });
const server = async () => (await fetch(`${BASE}/__room_levels`)).json();
// A room a person made (version 12, Gary its maker, the agent at the default 0), its levels already as Logos wants them.
const RIGHT = { users_default: 0, events_default: 0, state_default: 100, ban: 100, kick: 50, redact: 100, invite: 0, users: { [B]: 50 },
  events: { 'm.room.name': 100, 'm.room.avatar': 100, 'm.room.power_levels': 100, 'm.reaction': 0, 'org.logos.agents_follow': 50 } };
const MEMBERS = [{ id: G, name: 'Gary', membership: 'join' }, { id: HH, name: 'Household agent', membership: 'join' },
  { id: B, name: 'Béla', membership: 'leave', sender: B, was: 'join' }, { id: ZED, name: 'Zed', membership: 'join' }];

for (const [tag, opts, menuSel] of [
  ['desktop', { viewport: { width: 1440, height: 900 } }, '.chat-head .side-reopen'],
  ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }, '.chat-head .conv-btn']]) {
  const open = async (hash, store = {}, want = null) => {
    await post('/__room_levels_reset');
    if (want) await post('/__room_want', want);
    const ctx = await browser.newContext(opts);
    await ctx.addInitScript((s) => { try { localStorage.setItem('logos.side.wide', 'closed'); localStorage.setItem('fake.crew', '1');
      for (const [k, v] of Object.entries(s)) localStorage.setItem(k, typeof v === 'string' ? v : JSON.stringify(v)); } catch (e) {} }, store);
    const page = await ctx.newPage();
    const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.goto(`${BASE}/${hash}`); await page.waitForTimeout(2500);
    return { ctx, page, errs };
  };
  const panel = async (page) => { await page.locator(menuSel).click(); await page.waitForTimeout(700); return page.locator('#chat-side'); };
  const mx = (page) => page.evaluate(() => ({ invited: window.__mx.invited || [], kicked: window.__mx.kicked || [], reasons: window.__mx.kickReasons || [],
    names: (window.__mx.state || []).filter((s) => s[1] === 'm.room.name') }));

  // 1. The list: the household's chat first, named as the household.
  {
    const { ctx, page, errs } = await open('#/chat');
    if (tag === 'phone') { await page.locator('.void-tab-groups').tap(); await page.waitForTimeout(500); }
    const names = await page.locator('.void-group[data-kind=group] .void-group-name').allInnerTexts();
    ok(names[0] === 'Home' && names.includes('Holiday crew') && !names.includes('Household Group'), `${tag}: the household's chat is listed first, as the household (${names})`);
    await page.screenshot({ path: `${out}/household-chat-${tag}-list.png` });
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 2. Its panel: no Invite, no Remove, no Leave; Notifications and Agents follow stay; the title is the household's.
  {
    const { ctx, page, errs } = await open(GROUP);
    const side = await panel(page);
    const head = await page.locator('.chat-head').innerText();
    ok(/Home/.test(head) && !/Household Group/.test(head), `${tag}: the header says Home (${head.replace(/\s+/g, ' ').slice(0, 60)})`);
    ok(!(await side.getByText('Invite someone').count()) && !(await side.locator('.group-remove').count()) && !(await side.locator('.group-leave').count()),
      `${tag}: no Invite someone, Remove or Leave group in the household's chat`);
    ok(await side.locator('.group-mute').count() === 1 && /Notifications for this chat/.test(await side.locator('.group-mute').innerText()), `${tag}: Notifications stay`);
    ok(/Agents follow this chat/.test(await side.innerText()) && !/follow this group/.test(await side.innerText()), `${tag}: Agents follow this chat stays, in the chat's words`);
    await page.screenshot({ path: `${out}/household-chat-${tag}-panel.png` });
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 3. Another group keeps all three.
  {
    const { ctx, page, errs } = await open(CREW);
    const side = await panel(page);
    ok(await side.getByText('Invite someone').count() === 1 && await side.locator('.group-remove').count() >= 1 && await side.locator('.group-leave').count() === 1,
      `${tag}: another group still has Invite someone, Remove and Leave group`);
    await page.screenshot({ path: `${out}/household-chat-${tag}-other-panel.png` });
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 4. The room's maker opens it: Béla (left by hand after joining) and Cleo are invited, Zed taken out, the room named; once.
  const made = { 'fake.pl': { [ROOM]: RIGHT }, 'fake.create': { [ROOM]: { sender: G, room_version: '12' } }, 'fake.members': { [ROOM]: MEMBERS } };
  {
    const { ctx, page, errs } = await open(GROUP, made, { name: 'Home', members: [G, B, CLEO], complete: true });
    const s = await mx(page);
    ok(JSON.stringify(s.invited.map((x) => x[1]).sort()) === JSON.stringify([B, CLEO]), `${tag}: Béla and Cleo are invited (${JSON.stringify(s.invited)})`);
    ok(JSON.stringify(s.kicked) === JSON.stringify([[ROOM, ZED]]) && s.reasons[0] === 'Not in this household', `${tag}: Zed is taken out with a plain reason (${JSON.stringify(s.kicked)} ${s.reasons})`);
    ok(s.names.length === 1 && s.names[0][2].name === 'Home', `${tag}: the room is named Home`);
    const srv = await server();
    const a = srv.applied[0] || {};
    ok(srv.applied.length === 1 && a.invited.length === 2 && JSON.stringify(a.removed) === JSON.stringify([ZED]) && a.renamed === true, `${tag}: the audit record is sent (${JSON.stringify(srv.applied)})`);
    ok(!(await mx(page)).kicked.some((k) => k[1] === HH), `${tag}: the agent is never taken out`);
    await page.goto(`${BASE}/#/chat`); await page.waitForTimeout(600);
    await page.goto(`${BASE}/${GROUP}`); await page.waitForTimeout(1500);
    const again = await mx(page);
    ok(again.invited.length === 2 && again.kicked.length === 1 && (await server()).applied.length === 1, `${tag}: opened again in the same session, nothing more is sent`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 5. Already right: nothing sent.
  {
    const right = [{ id: G, name: 'Gary', membership: 'join' }, { id: HH, name: 'Household agent', membership: 'join' }, { id: B, name: 'Béla', membership: 'invite', sender: HH }];
    const { ctx, page, errs } = await open(GROUP, { ...made, 'fake.members': { [ROOM]: right } }, { name: 'Household Group', members: [G, B], complete: true });
    const s = await mx(page);
    ok(!s.invited.length && !s.kicked.length && !s.names.length && (await server()).applied.length === 0, `${tag}: already right (a pending invitation is not sent again), nothing is sent`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 6. Not the maker, no power: nothing sent or asked. The household agent has the power: nothing sent either.
  {
    const W = { name: 'Home', members: [G, B, CLEO], complete: true };
    let r = await open(GROUP, { ...made, 'fake.create': { [ROOM]: { sender: B, room_version: '12' } } }, W);
    let s = await mx(r.page);
    ok(!s.invited.length && !s.kicked.length && !s.names.length && (await server()).asked === 0, `${tag}: without the power, nothing is sent or asked`);
    await r.ctx.close();
    r = await open(GROUP, { 'fake.members': { [ROOM]: MEMBERS } }, W);            // the fake's own levels: agent 100, you 50
    s = await mx(r.page);
    ok(!s.invited.length && !s.kicked.length && !s.names.length, `${tag}: where the household agent has the power, the chat sends nothing`);
    await r.ctx.close();
  }

  // 8. Invited to the household's chat itself: the invitation is named as the household, never by the room's old name or an account.
  {
    const { ctx, page } = await open('#/chat', { 'fake.hhInvite': '1' });
    if (tag === 'phone') { await page.locator('.void-tab-groups').tap(); await page.waitForTimeout(500); }
    const names = await page.locator('.void-group.invite .void-group-name').allInnerTexts();
    ok(names.includes('Home') && !names.includes('Household Group') && !/household-agent/.test(names.join('|')), `${tag}: an invitation to the household's chat is named Home (${names.join(' | ')})`);
    await ctx.close();
  }

  // 7. Someone has no chat ID (complete false): invitations and the name still go, nobody is taken out.
  {
    const { ctx, page } = await open(GROUP, made, { name: 'Home', members: [G, B, CLEO], complete: false });
    const s = await mx(page);
    ok(s.invited.length === 2 && !s.kicked.length && s.names.length === 1, `${tag}: with someone missing from the list, nobody is taken out`);
    await ctx.close();
  }
}
await post('/__room_levels_reset');       // what this file asked of the server is not left for the next check file on it
await browser.close();
