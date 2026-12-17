// The household's group levels from the chat (4 Dec, chat-mx.js syncHouseholdLevels): a group a person made (room
// version 12, its creator outranks everyone, the household agent at 0) gets its household admins at 50 when its creator
// opens it, once, with a line in the group panel and the audit record (gateway: POST …/room-levels/applied). Someone
// without the power sends nothing (and asks nothing); a group already right sends nothing; a refusal is not retried.
// Phone and desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const GROUP = '#/chat/household/group/' + encodeURIComponent('!group:test');
const ROOM = '!group:test', G = '@gary:test', B = '@bela:test';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// The room a person made, as continuwuity's private_chat preset gives it in version 12 (creators not in "users").
const MADE = { users_default: 0, events_default: 0, state_default: 50, ban: 50, kick: 50, redact: 50, invite: 0,
  events: { 'm.room.name': 50, 'm.room.avatar': 50, 'm.room.power_levels': 100, 'm.reaction': 0 } };
const RIGHT = { ...MADE, users: { [B]: 50 }, ban: 100, redact: 100, state_default: 100,
  events: { 'm.room.name': 100, 'm.room.avatar': 100, 'm.room.power_levels': 100, 'm.reaction': 0, 'org.logos.agents_follow': 50 } };
const post = (p) => fetch(BASE + p, { method: 'POST' });
const server = async () => (await fetch(`${BASE}/__room_levels`)).json();

for (const [tag, opts, menuSel] of [
  ['desktop', { viewport: { width: 1440, height: 900 } }, '.chat-head .side-reopen'],
  ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }, '.chat-head .conv-btn']]) {
  const open = async (pl, maker, extra = {}) => {
    await post('/__room_levels_reset');
    const ctx = await browser.newContext(opts);
    await ctx.addInitScript(([p, m, x]) => { try {
      localStorage.setItem('logos.side.wide', 'closed');
      localStorage.setItem('fake.pl', JSON.stringify({ '!group:test': p }));
      localStorage.setItem('fake.create', JSON.stringify({ '!group:test': { sender: m, room_version: '12' } }));
      for (const [k, v] of Object.entries(x)) localStorage.setItem(k, v);
    } catch (e) {} }, [pl, maker, extra]);
    const page = await ctx.newPage();
    const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.goto(`${BASE}/${GROUP}`); await page.waitForTimeout(2500);
    return { ctx, page, errs };
  };
  const sent = (page) => page.evaluate(() => window.__mx.state || []);
  const panel = async (page) => { await page.locator(menuSel).click(); await page.waitForTimeout(700); return page.locator('#chat-side'); };

  // 1. You made the group: Béla (a household admin) goes to 50, the rules to what Logos keeps; once.
  {
    const { ctx, page, errs } = await open(MADE, G);
    const s = await sent(page);
    ok(s.length === 1 && s[0][0] === ROOM && s[0][1] === 'm.room.power_levels' && s[0][3] === '', `${tag}: the creator's chat sends the levels once (${s.length})`);
    const c = (s[0] || [])[2] || {};
    ok(JSON.stringify(c.users) === JSON.stringify({ [B]: 50 }), `${tag}: Béla at 50; you (the creator) and the agent not listed (${JSON.stringify(c.users)})`);
    ok(c.kick === 50 && c.invite === 0 && c.ban === 100 && c.redact === 100 && c.state_default === 100
      && c.events['m.room.name'] === 100 && c.events['m.reaction'] === 0 && c.events['m.room.power_levels'] === 100, `${tag}: remove at 50, the rest kept above`);
    ok(c.events['org.logos.agents_follow'] === 50, `${tag}: a household admin may change whether agents follow the group (the event's rule at 50)`);
    const srv = await server();
    ok(srv.applied.length === 1 && JSON.stringify(srv.applied[0].set) === JSON.stringify([B]) && srv.applied[0].unset.length === 0, `${tag}: the audit record is sent (${JSON.stringify(srv.applied)})`);
    const side = await panel(page);
    ok((await side.innerText()).includes('Household admins can now remove people here.'), `${tag}: says so in the group panel`);
    await page.screenshot({ path: `${out}/household-levels-${tag}.png` });
    // Opened again: all is right now, nothing more is sent.
    await page.goto(`${BASE}/#/chat`); await page.waitForTimeout(800);
    await page.goto(`${BASE}/${GROUP}`); await page.waitForTimeout(1500);
    ok((await sent(page)).length === 1 && (await server()).applied.length === 1, `${tag}: opened again, nothing more is sent`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 2. Béla made it and you are at 0: nothing sent, nothing even asked.
  {
    const { ctx, page, errs } = await open(MADE, B);
    ok((await sent(page)).length === 0 && (await server()).asked === 0, `${tag}: without the power, nothing is sent or asked`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 3. Already as Logos wants it: asked, nothing sent.
  {
    const { ctx, page, errs } = await open(RIGHT, G);
    const srv = await server();
    ok((await sent(page)).length === 0 && srv.asked === 1 && srv.applied.length === 0, `${tag}: already right, nothing is sent (${srv.asked} asked)`);
    ok(!(await (await panel(page)).innerText()).includes('can now remove'), `${tag}: and nothing is said`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 4. The server says no: no audit record, no line, not tried again on the next opening.
  {
    const { ctx, page, errs } = await open(MADE, G, { 'fake.stateFails': '1' });
    await page.goto(`${BASE}/#/chat`); await page.waitForTimeout(800);
    await page.goto(`${BASE}/${GROUP}`); await page.waitForTimeout(1500);
    const srv = await server();
    ok((await sent(page)).length === 0 && srv.applied.length === 0 && (await page.evaluate(() => window.__mx.stateTries)) === 1, `${tag}: refused: tried once, nothing recorded`);
    ok(srv.asked >= 1 && !(await (await panel(page)).innerText()).includes('can now remove'), `${tag}: refused: nothing said`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }
}
await browser.close();
