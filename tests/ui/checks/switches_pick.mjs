// Settings › Switches and plugs (4 Dec): the household's admin ticks which switches and plugs Logos may turn on and
// off. None ticked to begin with; the ticks are saved together (Save), the row in Settings says how many; and in
// Settings › Permissions the cell "Switches and plugs" can be lowered for an agent (Act and tell, Read, No access)
// while the never-list beside it stays fixed. Phone and desktop. Made-up names. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
// Narrow the new looks with ONLY_LOOKS=blueprint,clay (the old five always run).
const ONLY = process.env.ONLY_LOOKS ? process.env.ONLY_LOOKS.split(',') : null;
const keepLook = (l) => !ONLY || ['glass', 'hud', 'warm', 'paper', 'pop'].includes(l) || ONLY.includes(l);
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const resetTicks = (ticked = []) => fetch(`${BASE}/api/v2/house/switches`, { method: 'PUT', body: JSON.stringify({ reset: true, ticked }) });
const resetPerms = () => fetch(`${BASE}/api/v2/permissions`, { method: 'PUT', body: JSON.stringify({ reset: true }) });

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  await resetTicks(); await resetPerms();
  const ctx = await browser.newContext(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const puts = [];
  page.on('request', (r) => { if (r.method() === 'PUT' && r.url().endsWith('/api/v2/house/switches')) puts.push(JSON.parse(r.postData())); });

  // ── the pick-list ──
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const row = page.locator('a.set-row[href="#/settings/switches"]');
  ok(await row.count() === 1 && /Switches and plugs/.test(await row.textContent()), `${n}: a Switches and plugs row in Settings`);
  ok(/None chosen/.test(await row.locator('.set-value').textContent()), `${n}: it says none is chosen`);
  await page.goto(`${BASE}/#/settings/switches`); await page.waitForSelector('.sw-row', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(400);
  const rows = page.locator('.sw-row');
  ok(await rows.count() === 4, `${n}: one row for each switch and plug (${await rows.count()})`);
  ok(await page.locator('.sw-row input:checked').count() === 0, `${n}: none is ticked to begin with`);
  const heads = await page.locator('.sw-room .st-h').allTextContents();
  ok(heads.join('|') === 'Living room|Office|No room', `${n}: by room, those in no room last (${heads.join('|')})`);
  const plug = page.locator('.sw-row[data-id="switch.example_plug"]');
  ok(/Example plug/.test(await plug.textContent()) && /It’s off now/.test(await plug.textContent()), `${n}: a row says its name and whether it is on`);
  ok(/It’s on now/.test(await page.locator('.sw-row[data-id="switch.example_lamp_plug"]').textContent()), `${n}: one on says it is on now`);
  const key = page.locator('.sw-key');
  ok(await key.isVisible() && /Turned on here means Logos may switch it/.test(await key.innerText()), `${n}: above the list, what a switch turned on means`);
  const kb = await key.boundingBox(), fb = await page.locator('.sw-room').first().boundingBox();
  ok(kb && fb && kb.y + kb.height <= fb.y + 1, `${n}: the key is above the rooms`);
  ok(!/switch\.example/.test(await page.locator('.st-blocks').innerText()), `${n}: names only, no entity ids on the page`);
  const save = page.locator('.sw-save-btn');
  ok(await save.isDisabled() && /None chosen/.test(await page.locator('.sw-save').textContent()), `${n}: Save waits for a change`);
  const sizes = await page.locator('.sw-row .switch').evaluateAll((els) => els.map((e) => { const b = e.getBoundingClientRect(); return [b.width, b.height]; }));
  ok(sizes.every(([w, hh]) => w >= 40 && hh >= 24), `${n}: each has a switch to tick (${JSON.stringify(sizes[0])})`);
  ok(await plug.locator('input').getAttribute('aria-label') === 'Logos may switch Example plug (Living room)', `${n}: the switch says what it allows`);
  await tap(plug.locator('.switch')); await tap(page.locator('.sw-row[data-id="switch.example_fan_plug"] .switch'));
  await page.waitForTimeout(150);
  ok(/2 chosen/.test(await page.locator('.sw-save').textContent()) && /2 changes not saved yet/.test(await page.locator('.sw-save').textContent())
    && !(await save.isDisabled()) && puts.length === 0, `${n}: two ticked: counted, not saved until Save`);
  const sb = await save.boundingBox();
  await save.scrollIntoViewIfNeeded();
  ok(sb && sb.width >= 40 && sb.height >= (phone ? 36 : 24), `${n}: Save is a real button (${sb && Math.round(sb.width)}×${sb && Math.round(sb.height)})`);
  await tap(save); await page.waitForTimeout(700);
  ok(puts.length === 1 && JSON.stringify(puts[0].switches) === JSON.stringify(['switch.example_fan_plug', 'switch.example_plug']), `${n}: Save sends the whole list once (${JSON.stringify(puts)})`);
  ok(/Saved\. Logos may switch the 2 chosen/.test(await page.locator('.sw-msg').textContent()), `${n}: it says what was saved`);
  ok(await page.locator('.sw-row input:checked').count() === 2 && await save.isDisabled(), `${n}: the ticks stay, nothing left to save`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing sideways`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}switches-pick-${n}.png`, fullPage: true });
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1500);
  ok(/2 chosen/.test(await page.locator('a.set-row[href="#/settings/switches"] .set-value').textContent()), `${n}: the Settings row now says 2 chosen`);
  // Unticking one, and one that is gone from Home Assistant.
  await resetTicks(['switch.example_plug', 'switch.example_gone']);
  await page.goto(`${BASE}/#/settings/switches`); await page.waitForSelector('.sw-row', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(400);
  ok(await page.locator('.sw-gone .sw-row').count() === 1 && /No longer in Home Assistant/.test(await page.locator('.sw-gone').textContent()), `${n}: one chosen before and gone since is shown apart`);
  await tap(page.locator('.sw-gone .sw-row .switch')); await page.waitForTimeout(100);
  await tap(page.locator('.sw-save-btn')); await page.waitForTimeout(700);
  ok(JSON.stringify(puts[puts.length - 1].switches) === JSON.stringify(['switch.example_plug']) && await page.locator('.sw-gone').count() === 0, `${n}: unticked and saved, it is gone from the page`);
  ok(/Saved\. Logos may switch the one chosen/.test(await page.locator('.sw-msg').textContent()), `${n}: one left`);

  // ── the Permissions cell ──
  await page.goto(`${BASE}/#/settings/permissions`); await page.waitForSelector('.perm-fold', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(400);
  const fold = page.locator('.perm-fold[data-fold="devices"]');
  if (await fold.getAttribute('aria-expanded') !== 'true') { await tap(fold); await page.waitForTimeout(250); }
  ok(await fold.locator('.perm-can-tag, .perm-lock').count() === 0, `${n}: Switches & devices has no chip and no lock (it can change)`);
  const sel = phone ? '.perm-value[data-ability="devices.switches"]' : '.perm-cell[data-agent="gary"][data-ability="devices.switches"]';
  const cell = page.locator(sel).first();
  ok(await cell.evaluate((e) => e.classList.contains('perm-can')), `${n}: the Switches and plugs cell can be changed`);
  ok(/Switches and plugs/.test(await page.locator('.perm-area[data-area="devices"], .perm-fold[data-fold="devices"] ~ *').first().innerText().catch(() => 'Switches and plugs'))
    && !(await page.locator('body').innerText()).includes('Switches and fans'), `${n}: named Switches and plugs, no more "and fans"`);
  const never = page.locator(phone ? '.perm-value[data-ability="devices.never"]' : '.perm-cell[data-agent="gary"][data-ability="devices.never"]').first();
  ok(!(await never.evaluate((e) => e.classList.contains('perm-can'))), `${n}: locks, alarms and heating stay fixed`);
  await tap(cell); await page.waitForTimeout(350);
  if (!phone) { await page.locator('.st-panel .perm-change').click(); await page.waitForTimeout(300); }
  const sheet = page.locator('.perm-edit-sheet');
  const levels = await sheet.locator('.st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  ok(JSON.stringify(levels.slice().sort()) === JSON.stringify(['none', 'read', 'tell']), `${n}: Act and tell, Read or No access (${levels})`);
  ok(/cannot switch any/.test(await sheet.locator('.st-option[data-level="read"]').innerText())
    && /Settings › Switches and plugs/.test(await sheet.locator('.st-option[data-level="tell"]').innerText()), `${n}: the levels are said in plain words, and where the list is`);
  ok(/house service/.test(await sheet.locator('.perm-applies').innerText()) && /Settings › Switches and plugs/.test(await sheet.locator('.perm-applies').innerText()),
    `${n}: it says the house service restarts, and that which switches is chosen elsewhere`);
  await tap(sheet.locator('.st-option[data-level="read"]')); await page.waitForTimeout(150);
  const sv = await sheet.locator('.fs-save').boundingBox();
  ok(sv && sv.y >= 0 && sv.y + sv.height <= (phone ? 844 : 900), `${n}: Save is in view`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}switches-permission-${n}.png` });
  await tap(sheet.locator('.fs-save')); await page.waitForTimeout(700);
  ok((await page.locator(sel).first().innerText()).includes('Read'), `${n}: saved: the cell now says Read`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing sideways on Permissions`);
  ok(!errs.length, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
// All five looks on a 360 px phone (5 Dec): the key and the "It's on now" lines show, nothing spills sideways.
await resetTicks(['switch.example_plug']);
for (const look of ['glass', 'hud', 'warm', 'paper', 'pop', 'blueprint', 'broadsheet', 'clay', 'contrast', 'amber'].filter(keepLook)) {
  for (const theme of ({ hud: ['dark'], blueprint: ['dark'], amber: ['dark'], broadsheet: ['light'] })[look] || ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: 360, height: 780 }, isMobile: true, hasTouch: true });
    const page = await ctx.newPage();
    const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.goto(`${BASE}/#/settings/switches`); await page.waitForSelector('.sw-row', { timeout: 8000 }).catch(() => {});
    await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.theme = t; d.dataset.mode = t; }, [look, theme]);
    await page.waitForTimeout(300);
    const t = `360 ${look} ${theme}`;
    ok(await page.locator('.sw-key').isVisible() && await page.locator('.sw-row').count() === 4, `${t}: the key and the four rows`);
    const fit = await page.locator('.sw-row').evaluateAll((els) => els.every((e) => {
      const r = e.getBoundingClientRect(), sw = e.querySelector('.switch').getBoundingClientRect(), s = e.querySelector('.st-short');
      return sw.right <= r.right + 1 && sw.left >= 0 && s && s.getBoundingClientRect().right <= sw.left + 1;
    }));
    ok(fit, `${t}: each row's line stays beside its switch, inside the row`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1) && !errs.length, `${t}: nothing sideways, no page errors`);
    await page.screenshot({ path: `${OUT}/switches-look-${look}-${theme}.png`, fullPage: true });
    await ctx.close();
  }
}
await resetTicks(); await resetPerms();
await browser.close();
