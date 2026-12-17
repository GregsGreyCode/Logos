// Settings › Switches and plugs: the page lists what Logos may switch (none to begin with), each with Remove; Add
// opens everything Home Assistant has to pick from. A change is saved at once; the row in Settings says how many; and in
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
  ok(/None allowed/.test(await row.locator('.set-value').textContent()), `${n}: it says none is allowed`);
  await page.goto(`${BASE}/#/settings/switches`); await page.waitForSelector('.sw-add', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(600);
  const rows = page.locator('.sw-row');
  const text = () => page.locator('.st-blocks').innerText();
  ok(await rows.count() === 0 && /Logos may switch nothing yet/.test(await text()), `${n}: none allowed to begin with: the page lists nothing, and says so`);
  ok(await page.locator('.sw-key, .sw-save, .sw-row .switch').count() === 0 && !/Turned on here means/.test(await text()), `${n}: no key line, no toggles, no Save row`);
  ok((await page.locator('.st-intro').innerText()).split('\n').filter(Boolean).length <= 1 || /^Allow only what is safe/.test(await page.locator('.st-intro').innerText()), `${n}: one line at the top`);
  // Add: everything Home Assistant has, by room, to tick
  await tap(page.locator('.sw-add-btn')); await page.waitForSelector('.sw-sheet');
  const addSheet = page.locator('.sw-sheet');
  ok(await addSheet.locator('.sw-pick').count() === 4, `${n}: Add offers each switch and plug (${await addSheet.locator('.sw-pick').count()})`);
  const heads = await addSheet.locator('.sw-pick-room .st-h').allTextContents();
  ok(heads.join('|') === 'Living room|Office|No room', `${n}: by room, those in no room last (${heads.join('|')})`);
  const plug = addSheet.locator('.sw-pick[data-id="switch.example_plug"]');
  ok(/Example plug/.test(await plug.textContent()) && /off now/.test(await plug.textContent()) && /on now/.test(await addSheet.locator('.sw-pick[data-id="switch.example_lamp_plug"]').textContent()),
    `${n}: each says its name and whether it is on`);
  ok(!/switch\.example/.test(await addSheet.innerText()), `${n}: names only, no entity ids`);
  ok(await addSheet.locator('.fs-save').isDisabled(), `${n}: Add waits for a tick`);
  await tap(plug.locator('input')); await tap(addSheet.locator('.sw-pick[data-id="switch.example_fan_plug"] input'));
  ok(puts.length === 0, `${n}: nothing is saved until Add`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}switches-add-${n}.png` });
  await tap(addSheet.locator('.fs-save')); await page.waitForTimeout(800);
  ok(puts.length === 1 && JSON.stringify(puts[0].switches) === JSON.stringify(['switch.example_fan_plug', 'switch.example_plug']), `${n}: Add sends the list once (${JSON.stringify(puts)})`);
  ok(/Logos may switch the 2 added/.test(await page.locator('.sw-msg').textContent()) && await page.locator('.sw-sheet').count() === 0, `${n}: it says what was added, and the sheet closes`);
  ok(await rows.count() === 2 && /Living room · off now/.test(await page.locator('.sw-row[data-id="switch.example_plug"]').textContent()), `${n}: the page lists the two it may switch, each with its room and state`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing sideways`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}switches-pick-${n}.png`, fullPage: phone });
  await tap(page.locator('.sw-add-btn')); await page.waitForSelector('.sw-sheet');
  ok(await page.locator('.sw-sheet .sw-pick').count() === 2, `${n}: Add now offers only the other two`);
  await tap(page.locator('.sw-sheet .fs-cancel')); await page.waitForTimeout(300);
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1500);
  ok(/2 allowed/.test(await page.locator('a.set-row[href="#/settings/switches"] .set-value').textContent()), `${n}: the Settings row now says 2 allowed`);
  // Removing one, and one that is gone from Home Assistant.
  await resetTicks(['switch.example_plug', 'switch.example_gone']);
  await page.goto(`${BASE}/#/settings/switches`); await page.waitForSelector('.sw-row', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(400);
  const gone = page.locator('.sw-row[data-id="switch.example_gone"]');
  ok(await gone.count() === 1 && /No longer in Home Assistant/.test(await gone.textContent()), `${n}: one allowed before and gone since says so`);
  await tap(gone.locator('button.st-btn')); await page.waitForTimeout(800);
  ok(JSON.stringify(puts[puts.length - 1].switches) === JSON.stringify(['switch.example_plug']) && await gone.count() === 0, `${n}: Remove saves at once, and it is gone from the page`);
  ok(/may no longer switch/.test(await page.locator('.sw-msg').textContent()) && await rows.count() === 1, `${n}: one left`);

  // ── nothing ticked: the cell says so, and the level stays ──
  await resetTicks([]);
  await fetch(`${BASE}/api/v2/permissions`, { method: 'PUT', body: JSON.stringify({ household: 'household', changes: [{ agent: 'gary', cell: 'devices.vacuum', level: 'none' }] }) });
  await page.goto(`${BASE}/#/settings/permissions`); await page.waitForSelector('.perm-overview', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(500);
  const chipOf = () => page.locator('tr[data-area="devices"] .perm-chip[data-agent="gary"]');
  ok(await chipOf().getAttribute('data-level') === 'none' && /No access/.test(await chipOf().innerText()),
    `${n}: with nothing ticked the overview's chip does not claim the cell's level (${await chipOf().getAttribute('data-level')})`);
  if (phone) await page.screenshot({ path: `${OUT}/two-overview-${n}.png` });
  await page.goto(`${BASE}/#/settings/permissions/devices`); await page.waitForSelector('.perm-area-table', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(400);
  const nsel = '.perm-cell[data-agent="gary"][data-ability="devices.switches"]';
  const ncell = page.locator(nsel).first();
  ok(/^Nothing chosen/.test((await ncell.innerText()).trim()) && !/Act and tell/.test(await ncell.innerText()), `${n}: the chip reads "Nothing chosen" in place of the level (${(await ncell.innerText()).replace(/\s+/g, ' ')})`);
  ok(await ncell.evaluate((e) => e.classList.contains('perm-none') && !e.classList.contains('perm-tell')), `${n}: in the No access style, not a level's blue`);
  ok(/Nothing chosen; level Act and tell/.test(await ncell.getAttribute('title') || '') && /Nothing chosen; level Act and tell/.test(await ncell.getAttribute('aria-label') || ''), `${n}: its title and label say both`);
  await page.screenshot({ path: `${OUT}/two-area-${n}.png` });
  await tap(ncell); await page.waitForTimeout(350);
  const nsheet = page.locator('.perm-edit-sheet');
  ok(await nsheet.locator('.st-option[data-level="tell"] input').isChecked(), `${n}: the sheet still shows the level held (Act and tell)`);
  ok(/No switch or plug is chosen yet/.test(await nsheet.innerText()) && await nsheet.locator('.perm-switches-link a, .perm-switches-link [href="#/settings/switches"]').count() >= 1, `${n}: one line says nothing is chosen, with the link beside it`);
  await page.screenshot({ path: `${OUT}/two-sheet-${n}.png` });
  await tap(nsheet.locator('.fs-cancel')); await page.waitForTimeout(300);
  await resetTicks(['switch.example_plug']);
  await page.reload(); await page.waitForSelector('.perm-area-table', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(500);
  ok(/Act and tell/.test(await page.locator(nsel).first().innerText()) && !/Nothing chosen/.test(await page.locator(nsel).first().innerText()), `${n}: once one is ticked the chip reads the level again`);
  await page.goto(`${BASE}/#/settings/permissions`); await page.waitForSelector('.perm-overview', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(400);
  ok(await chipOf().getAttribute('data-level') === 'tell', `${n}: and the overview's chip follows`);
  await resetPerms();

  // ── the Permissions cell ──
  await page.goto(`${BASE}/#/settings/permissions`); await page.waitForSelector('.perm-table', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(400);
  ok(await page.locator('tr[data-area="devices"] .perm-lock').count() === 0, `${n}: Switches & devices has no lock (it can change)`);
  await page.goto(`${BASE}/#/settings/permissions/devices`); await page.waitForSelector('.perm-area-table', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(400);
  const sel = '.perm-cell[data-agent="gary"][data-ability="devices.switches"]';
  const cell = page.locator(sel).first();
  ok(await cell.evaluate((e) => e.classList.contains('perm-can')), `${n}: the Switches and plugs cell can be changed`);
  ok(/Switches and plugs/.test(await page.locator('.perm-area-table[data-area="devices"]').innerText().catch(() => ''))
    && !(await page.locator('body').innerText()).includes('Switches and fans'), `${n}: named Switches and plugs, no more "and fans"`);
  const never = page.locator('.perm-cell[data-agent="gary"][data-ability="devices.never"]').first();
  ok(!(await never.evaluate((e) => e.classList.contains('perm-can'))), `${n}: locks, alarms and heating stay fixed`);
  await tap(cell); await page.waitForTimeout(350);
  const sheet = page.locator('.perm-edit-sheet');
  const levels = await sheet.locator('.st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  ok(JSON.stringify(levels.slice().sort()) === JSON.stringify(['none', 'read', 'tell']), `${n}: Act and tell, Read or No access (${levels})`);
  ok(/cannot switch any/.test(await sheet.locator('.st-option[data-level="read"]').innerText())
    && /Settings › Switches and plugs/.test(await sheet.locator('.st-option[data-level="tell"]').innerText()), `${n}: the levels are said in plain words, and where the list is`);
  ok(/house service/.test(await sheet.locator('.perm-applies').textContent()) && /Settings › Switches and plugs/.test(await sheet.locator('.perm-applies').textContent()),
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
// Every look on a 360 px phone: the allowed row and Add show, nothing spills sideways.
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
    ok(await page.locator('.sw-add-btn').isVisible() && await page.locator('.sw-row').count() === 1, `${t}: the allowed row, and Add`);
    const fit = await page.locator('.sw-row').evaluateAll((els) => els.every((e) => {
      const r = e.getBoundingClientRect(), sw = e.querySelector('button.st-btn').getBoundingClientRect(), s = e.querySelector('.st-short');
      return sw.right <= r.right + 1 && sw.left >= 0 && s && s.getBoundingClientRect().right <= sw.left + 1;
    }));
    ok(fit, `${t}: each row's line stays beside its Remove, inside the row`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1) && !errs.length, `${t}: nothing sideways, no page errors`);
    await page.screenshot({ path: `${OUT}/switches-look-${look}-${theme}.png`, fullPage: true });
    await ctx.close();
  }
}
await resetTicks(); await resetPerms();
await browser.close();
