// "Agents follow this group" (docs/matrix-chat.md): the group's ≡ panel has a switch, off to begin with, with words that are
// true in both states; the room's own power levels say who may change it (a household admin in the household's group, the
// maker of any other); a change is a quiet line in the timeline, also when someone else makes it. Phone and desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const GROUP = '#/chat/household/group/' + encodeURIComponent('!group:test');
const TYPE = 'org.logos.agents_follow';
const OFF = 'Agents see only messages that @ them or reply to them.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [tag, opts, menuSel] of [
  ['desktop', { viewport: { width: 1440, height: 900 } }, '.chat-head .side-reopen'],
  ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }, '.chat-head .conv-btn']]) {
  // init: what the fake room starts with (pl: its power levels, follow: whether its agents follow it).
  const open = async ({ pl = null, follow = null, panel = true } = {}) => {
    const ctx = await browser.newContext(opts);
    await ctx.addCookies([{ name: 'fake_hh_plain', value: '1', url: BASE }]);       // an ordinary group here: the household's chat has no Remove
    await ctx.addInitScript((i) => { try { localStorage.setItem('logos.side.wide', 'closed');
      if (i.pl) localStorage.setItem('fake.pl', JSON.stringify({ '!group:test': i.pl }));
      if (i.follow !== null) localStorage.setItem('fake.follow', JSON.stringify({ '!group:test': i.follow })); } catch (e) {} }, { pl, follow });
    const page = await ctx.newPage();
    const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.goto(`${BASE}/${GROUP}`); await page.waitForTimeout(2500);
    if (panel) { await page.locator(menuSel).click(); await page.waitForTimeout(700); }
    return { ctx, page, errs, side: page.locator('#chat-side') };
  };
  const state = (side) => side.locator('.group-follow').evaluate((el) => ({ on: el.querySelector('input').checked, disabled: el.querySelector('input').disabled,
    words: el.querySelector('.group-ask-note').textContent, why: !el.querySelector('.group-follow-why').hidden, label: el.querySelector('.conv-title').textContent }));
  const mine = (page) => page.evaluate(() => (window.__mx.state || []).filter((s) => s[1] === 'org.logos.agents_follow').map((s) => s[2]));
  const lines = (page) => page.locator('.log .mx-event').allInnerTexts();

  // 1. Off to begin with; a moderator (50) under the household agent (100), whose room asks 100 for settings and 50 for this.
  const hh = { users: { '@household-agent:test': 100, '@gary:test': 50 }, users_default: 0, kick: 50, state_default: 100, events: { [TYPE]: 50 } };
  let { ctx, page, errs, side } = await open({ pl: hh });
  let s = await state(side);
  ok(s.label === 'Agents follow this group' && !s.on && !s.disabled && !s.why, `${tag}: a household admin sees the switch, off, and may change it`);
  ok(s.words === OFF, `${tag}: off, the panel says agents see only what asks them (${s.words})`);
  ok(!(await lines(page)).some((t) => /Agents follow/.test(t)), `${tag}: no line in the chat before anything was changed`);
  await page.screenshot({ path: `${out}/group-follow-${tag}-off.png` });
  await side.locator('.group-follow .switch').click(); await page.waitForTimeout(600);
  s = await state(side);
  ok(JSON.stringify(await mine(page)) === '[{"follow":true}]', `${tag}: the switch sends the room's own state event, follow true`);
  ok(s.on && /since it was last asked/.test(s.words) && /acts only when asked/.test(s.words) && !/see only messages/.test(s.words), `${tag}: on, the words say what it reads and that it acts only when asked (${s.words})`);
  ok((await lines(page)).includes('Gary turned on “Agents follow this group”'), `${tag}: a quiet line in the chat says who turned it on`);
  await page.screenshot({ path: `${out}/group-follow-${tag}-on.png` });
  await side.locator('.group-follow .switch').click(); await page.waitForTimeout(600);
  s = await state(side);
  ok(!s.on && s.words === OFF && JSON.stringify(await mine(page)) === '[{"follow":true},{"follow":false}]', `${tag}: off again, the words as before`);
  ok((await lines(page)).filter((t) => /Agents follow/.test(t)).join('|') === 'Gary turned on “Agents follow this group”|Gary turned off “Agents follow this group”', `${tag}: both changes are lines, in order`);
  ok(!errs.length, `${tag}: no page errors (${errs.join('; ')})`);
  await ctx.close();

  // 2. Someone else turns it on: the panel and the chat follow.
  ({ ctx, page, errs, side } = await open({ pl: hh }));
  await page.evaluate(() => window.__mx.setFollow('!group:test', true, '@bela:test')); await page.waitForTimeout(500);
  s = await state(side);
  ok(s.on && (await lines(page)).includes('Béla turned on “Agents follow this group”'), `${tag}: another person's change shows in the panel and as a line`);
  await ctx.close();

  // The line in the chat on its own, the panel closed.
  ({ ctx, page, errs } = await open({ pl: hh, panel: false }));
  await page.evaluate(() => { window.__mx.setFollow('!group:test', true, '@gary:test'); window.__mx.setFollow('!group:test', false, '@bela:test'); }); await page.waitForTimeout(500);
  ok((await lines(page)).join('|').includes('Gary turned on “Agents follow this group”|Béla turned off “Agents follow this group”'), `${tag}: the lines sit in the chat with the panel closed`);
  await page.screenshot({ path: `${out}/group-follow-${tag}-timeline.png` });
  await ctx.close();

  // 3. A member with no power (0, the room asks 50 for settings, nothing for this): the switch shows the state and cannot be used.
  ({ ctx, page, errs, side } = await open({ pl: { users: { '@household-agent:test': 100 }, users_default: 0, kick: 50, state_default: 50 }, follow: true }));
  s = await state(side);
  ok(s.on && s.disabled && s.why && /\bchange the group/.test(await side.locator('.group-follow-why').innerText()), `${tag}: with no power the switch shows on, cannot be used, and says who can`);
  await page.screenshot({ path: `${out}/group-follow-${tag}-cannot.png` });
  ok(!(await page.evaluate(() => window.__mx.stateTries || 0)), `${tag}: nothing was sent`);
  await ctx.close();

  // 4. Household admin level 50 but the room asks 100 for it (before the household's rules carry the entry): cannot.
  ({ ctx, page, errs, side } = await open({ pl: { ...hh, events: {} } }));
  s = await state(side);
  ok(!s.on && s.disabled && s.why, `${tag}: the room's own rule decides: at 50 where it asks 100, no switch`);
  await ctx.close();

  // 5. The maker (100) of a group made from "+ New group": may; the server saying no is said plainly and the switch goes back.
  ({ ctx, page, errs, side } = await open({ pl: { users: { '@gary:test': 100 }, users_default: 0, kick: 50, state_default: 50 } }));
  await page.evaluate(() => { window.__mx.stateFails = true; });
  await side.locator('.group-follow .switch').click(); await page.waitForTimeout(600);
  s = await state(side);
  ok(!s.on && /you no longer have the power to change this group/.test(await side.locator('.group-note, .when[role=status]').first().innerText()), `${tag}: a refusal is said, and the switch is back off`);
  ok(!errs.length, `${tag}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
