// Remove someone from a group (4 Dec): the group's ≡ panel has Remove beside each member you have the power to remove
// (the room's kick level, and below you), asks first, and takes an agent the room is set up for (the household agent
// in the household's group) out only with the box ticked. Nobody below the kick level sees Remove. Phone and desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const GROUP = '#/chat/household/group/' + encodeURIComponent('!group:test');
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const G = '@gary:test', B = '@bela:test', HH = '@household-agent:test';

for (const [tag, opts, menuSel] of [
  ['desktop', { viewport: { width: 1440, height: 900 } }, '.chat-head .side-reopen'],
  ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }, '.chat-head .conv-btn']]) {
  // pl: the room's power levels for this round (null: the fake's own, you a moderator under the household agent).
  const open = async (pl) => {
    const ctx = await browser.newContext(opts);
    await ctx.addCookies([{ name: 'fake_hh_plain', value: '1', url: BASE }]);       // an ordinary group here: the household's chat has no Remove
    await ctx.addInitScript((p) => { try { localStorage.setItem('logos.side.wide', 'closed'); if (p) localStorage.setItem('fake.pl', JSON.stringify({ '!group:test': p })); } catch (e) {} }, pl);
    const page = await ctx.newPage();
    const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.goto(`${BASE}/${GROUP}`); await page.waitForTimeout(2500);
    await page.locator(menuSel).click(); await page.waitForTimeout(700);
    return { ctx, page, errs, side: page.locator('#chat-side') };
  };
  const removable = (side) => side.locator('.group-member').evaluateAll((rows) => rows.filter((r) => r.querySelector('.group-remove'))
    .map((r) => r.querySelector('.conv-title').textContent));

  // 1. A moderator (50) under the household agent (100): Remove for Béla, not for the agent above, not for yourself.
  {
    const { ctx, page, errs, side } = await open(null);
    ok(JSON.stringify(await removable(side)) === JSON.stringify(['Béla']), `${tag}: Remove only beside whom you may remove (${await removable(side)})`);
    const btn = side.locator('.group-member', { hasText: 'Béla' }).locator('.group-remove');
    const b = await btn.boundingBox();
    ok(b && b.height >= 36 && b.x + b.width <= opts.viewport.width, `${tag}: Remove is a full-size button on the screen`);
    await page.screenshot({ path: `${out}/group-remove-${tag}-panel.png` });
    await btn.click(); await page.waitForTimeout(400);
    const dlg = page.locator('.ask-panel');
    ok(await dlg.isVisible() && /Remove Béla from this group\?/.test(await dlg.innerText()), `${tag}: Remove asks first`);
    await dlg.locator('.ask-no').click(); await page.waitForTimeout(300);
    ok(!(await page.evaluate(() => (window.__mx.kicked || []).length)), `${tag}: Cancel removes nobody`);
    await btn.click(); await page.waitForTimeout(400);
    await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(1200);
    ok(await page.evaluate(() => JSON.stringify(window.__mx.kicked || [])) === JSON.stringify([['!group:test', '@bela:test']]), `${tag}: yes removes Béla from the group`);
    ok((await side.innerText()).includes('Béla is removed from this group.') && !(await side.locator('.group-member', { hasText: 'Béla' }).count()),
      `${tag}: says so, and Béla leaves the list`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 2. You made the group (100), the household agent below you: the agent the room is set up for needs the box ticked.
  {
    const { ctx, page, errs, side } = await open({ users: { [G]: 100, [HH]: 50 }, kick: 50 });
    ok(JSON.stringify(await removable(side)) === JSON.stringify(['Béla', 'Household agent']), `${tag}: with more power, the agent can be removed too (${await removable(side)})`);
    const btn = side.locator('.group-member', { hasText: 'Household agent' }).locator('.group-remove');
    await btn.click(); await page.waitForTimeout(400);
    const dlg = page.locator('.ask-panel');
    ok(/Household agent's reminders and answers for everyone here come to this group/.test(await dlg.innerText()) && await dlg.locator('#ask-check').count() === 1, `${tag}: the agent's home room: says what it is for, with a box to tick`);
    await page.screenshot({ path: `${out}/group-remove-${tag}-needed.png` });
    await dlg.locator('button[type=submit]').click(); await page.waitForTimeout(500);
    ok(!(await page.evaluate(() => (window.__mx.kicked || []).length)) && /stays: tick the box/.test(await side.innerText()), `${tag}: Remove without the tick keeps the agent`);
    await btn.click(); await page.waitForTimeout(400);
    await page.locator('.ask-panel #ask-check').check();
    await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(1200);
    ok(await page.evaluate(() => JSON.stringify(window.__mx.kicked || [])) === JSON.stringify([['!group:test', '@household-agent:test']]), `${tag}: ticked, the agent is removed`);
    // The server saying no (power taken away meanwhile): said plainly, nobody removed.
    await page.evaluate(() => { window.__mx.kickFails = true; });
    await side.locator('.group-member', { hasText: 'Béla' }).locator('.group-remove').click(); await page.waitForTimeout(300);
    await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(600);
    ok(/no longer have the power/.test(await side.innerText()), `${tag}: a refusal from the server is said plainly`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 4. The household's group as Logos keeps it (gateway/household_room_power.py): you a household admin at 50, the
  //    household agent at 100, ban/redact/settings kept for the agent. Remove for the household's people, never for the
  //    agent; another household admin (also 50) cannot be removed either.
  {
    const kept = { users_default: 0, kick: 50, invite: 0, ban: 100, redact: 100, state_default: 100 };
    let { ctx, side, errs } = await open({ ...kept, users: { [HH]: 100, [G]: 50 } });
    ok(JSON.stringify(await removable(side)) === JSON.stringify(['Béla']), `${tag}: a household admin may remove a member, not the household agent (${await removable(side)})`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
    ({ ctx, side, errs } = await open({ ...kept, users: { [HH]: 100, [G]: 50, [B]: 50 } }));
    ok((await side.locator('.group-member').count()) === 3 && (await side.locator('.group-remove').count()) === 0, `${tag}: nor another household admin`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }

  // 3. Below the kick level: no Remove at all.
  {
    const { ctx, side, errs } = await open({ users: { [HH]: 100 }, kick: 50 });
    ok((await side.locator('.group-member').count()) === 3 && (await side.locator('.group-remove').count()) === 0, `${tag}: without the power to remove, no Remove`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }
}
await browser.close();
