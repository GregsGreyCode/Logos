// Models › Manage, tightened (15 Dec): nothing cut off by its pill or box, and the page short. Three agents on the local model (the fixture's),
// then the same page with long model, agent and program names. At 1440, 760 and 390: no sideways scroll; "Who answers" lines read in full;
// no pill wider than its card or holding cut text; Model fixes rows are one line at 1440; Copy and Remove sit in a ⋯ menu a keyboard opens.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const LONG_ID = 'unsloth/Qwen4-32B-A4B-Instruct-2512-pp-UD-Q4_K_XL-long-name-model';

// Text cut by ellipsis or a clip, and pills past their card, inside the Manage page.
const cuts = (page) => page.evaluate(() => {
  const out = [], root = document.querySelector('.md-manage');
  for (const e of root.querySelectorAll('*')) {
    const r = e.getBoundingClientRect(); if (!r.width || !r.height) continue;
    const cs = getComputedStyle(e);
    if (e.closest('[hidden]') || e.closest('.visually-hidden') || cs.display === 'inline' || cs.display === 'contents') continue;
    const clipped = (cs.overflowX !== 'visible' || cs.textOverflow === 'ellipsis') && e.scrollWidth > e.clientWidth + 1;
    if (clipped && !e.matches('.table-box, .pc-table-box, .vz-tbl-scroll, .st-list') && !e.closest('.pc-table-box, .vz-tbl-scroll, svg')) out.push(`cut: ${e.className} "${(e.textContent || '').trim().slice(0, 40)}"`);
    if (e.matches('.m-tag, .tg-word, .pc-chip, .vz-stack-tag, .pc-hw span, .mf-tag')) {
      const card = e.closest('.md-panel'), c = card && card.getBoundingClientRect();
      if (c && (r.right > c.right - 1 || r.left < c.left)) out.push(`pill past its card: ${e.className} "${e.textContent.trim().slice(0, 40)}"`);
    }
  }
  return out;
});

for (const stress of [false, true]) for (const [w, hgt, mob, n] of [[1440, 900, false, 'desk'], [760, 900, false, 'fold'], [390, 844, true, 'phone']]) {
  const tag = `${stress ? 'long names, ' : ''}${n}`;
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob, locale: 'en-US' });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  if (stress) {
    await page.route('**/api/v2/models', async (r) => { const j = await (await r.fetch()).json();
      j.agents = j.agents.map((a, i) => ({ ...a, display_name: ['Gary the long-named household agent', "Béla's extraordinarily named agent", 'Household agent'][i],
        current: { ...a.current, model: 'Qwen4 32B A4B (pp)' } })); r.fulfill({ json: j }); });
    await page.route('**/api/v2/models/pc', async (r) => { if (r.request().method() !== 'GET') return r.continue(); const j = await (await r.fetch()).json();
      j.models = j.models.map((m, i) => ({ ...m, id: i ? `${LONG_ID}-low` : LONG_ID }));
      j.games = ['ExampleCraft-Win64-Shipping-With-A-Very-Long-Program-Name', ...j.games]; j.running_now = ['ExampleCraft-Win64-Shipping-With-A-Very-Long-Program-Name', ...j.running_now];
      r.fulfill({ json: j }); });
    await page.route('**/api/v2/models/profiles', async (r) => { if (r.request().method() !== 'GET') return r.continue(); const j = await (await r.fetch()).json();
      j.profiles = j.profiles.map((p) => ({ ...p, name: `${p.name} (a profile with a long name)` })); r.fulfill({ json: j }); });
  }
  await page.goto(`${BASE}/#/models/manage`);
  await page.waitForSelector('.md-manage'); await page.waitForTimeout(1500);

  const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  ok(m.sw <= m.cw, `${tag}: no sideways scroll (${m.sw} of ${m.cw})`);
  const bad = await cuts(page);
  ok(!bad.length, `${tag}: no text cut by its box or pill, no pill past its card${bad.length ? ` (${[...new Set(bad)].slice(0, 6).join('; ')})` : ''}`);
  if (!stress) {
    // Who answers: three agents, the model line in full, no pill per agent
    const cells = page.locator('.m-agent');
    ok(await cells.count() === 3, `${tag}: Who answers has its three agents`);
    const lines = await page.$$eval('.m-agent-last', (els) => els.map((e) => ({ clipped: e.scrollWidth > e.clientWidth + 1 || getComputedStyle(e).textOverflow === 'ellipsis', words: e.textContent })));
    ok(lines.length === 3 && lines.every((l) => !l.clipped && /Qwen 3\.6 35B A3B · (\d+ minutes|\d+ hours) ago/.test(l.words)), `${tag}: the line under each agent's name is whole (${lines[0].words})`);
    ok(await page.locator('.m-agent .m-tag').count() === 0 && await page.locator('.m-agent [role="img"][aria-label="Local model"]').count() === 3, `${tag}: on the local model it is a dot with the words, not a pill each`);
  }
  if (!stress && n === 'desk') {
    // Model fixes: a row is one line
    const rows = await page.$$eval('[aria-label="Model fixes"] .mf-list > .st-row', (els) => els.map((e) => e.getBoundingClientRect().height));
    ok(rows.length >= 10 && rows.every((x) => x < 48), `${tag}: every fix is one line (${Math.max(...rows)} px tallest of ${rows.length})`);
    const pause = await page.evaluate(() => { const p = document.querySelector('[data-panel="pause"]').getBoundingClientRect(), g = document.querySelector('[data-panel="ground"]').getBoundingClientRect(); return [p.height, g.height]; });
    ok(pause[0] < pause[1] - 60, `${tag}: Pause the model is not stretched to the Testing ground (${Math.round(pause[0])} against ${Math.round(pause[1])})`);
  }
  if (!stress) {
    // The ⋯ menu: Copy and Remove are not buttons in the row; the keyboard opens it, moves in it and Escape closes it
    const more = page.locator(`${mob || w < 860 ? '.pc-cards' : '.pc-table'} .pc-more-btn`).first();
    ok(await page.locator('.m-pc .pc-more-btn:visible').count() >= 2, `${tag}: each model has a ⋯`);
    ok(await page.locator('.pc-rowacts > .btn, .pc-card-headacts > .btn').filter({ hasText: /^(Copy|Remove)$/ }).count() === 0, `${tag}: Copy and Remove are not on the row`);
    await more.focus(); await page.keyboard.press('Enter'); await page.waitForTimeout(150);
    const menu = more.locator('xpath=following-sibling::div');
    ok(await menu.isVisible() && await more.getAttribute('aria-expanded') === 'true', `${tag}: Enter opens the menu`);
    ok(/^Copy$/.test(await page.evaluate(() => document.activeElement.textContent)), `${tag}: the first item has the focus`);
    await page.keyboard.press('ArrowDown');
    ok(/^Remove$/.test(await page.evaluate(() => document.activeElement.textContent)), `${tag}: the arrow key moves to Remove`);
    await page.keyboard.press('Escape'); await page.waitForTimeout(100);
    ok(!(await menu.isVisible()) && await page.evaluate(() => document.activeElement.classList.contains('pc-more-btn')), `${tag}: Escape closes it and gives the focus back`);
    if (mob) { const bb = await more.boundingBox(); ok(bb.height >= 40 && bb.width >= 36, `${tag}: the ⋯ is 40 px to tap (${Math.round(bb.width)}x${Math.round(bb.height)})`); }
  }
  const h = await page.evaluate(() => document.querySelector('.md-manage').getBoundingClientRect().height);
  console.log(`INFO ${tag}: Manage is ${Math.round(h)} px tall`);
  await page.screenshot({ path: `${OUT}/manage-${stress ? 'long-' : ''}${n}.png`, fullPage: true });
  ok(!errs.length, `${tag}: no page errors (${errs})`);
  await ctx.close();
}
await browser.close();
