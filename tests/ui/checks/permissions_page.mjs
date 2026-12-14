// Settings › Permissions (3 Dec): what each agent may read and do, and how strongly each rule holds (a mark per cell, a key, a filter), read only, from /api/v2/permissions (serve.py
// draws it with the real derivation, gateway/permissions.py). Desktop (1440, 1920): one grid per area, agents across,
// each cell a level; locked cells show a lock; a cell opens its details beside the page. Phone (412): one agent at a
// time, picked at the top, its abilities as rows; a row opens the same details in a sheet.
// 4 Dec: each area is a header that opens and closes (a button with aria-expanded, all closed at first, remembered on
// the device), its summary per agent; the filter opens the areas with matching cells and closes the rest.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const LEVELS = ['No access', 'Read', 'Suggest', 'Act and tell', 'Act'];
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// Every area opened, one header at a time (each click draws the page again).
async function openAll(page) {
  for (let i = 0; i < 20; i++) {
    const closed = page.locator('.perm-fold[aria-expanded="false"]');
    if (!(await closed.count())) return;
    await closed.first().click();
    await page.waitForTimeout(60);
  }
}
const openIds = (page) => page.$$eval('.perm-fold[aria-expanded="true"]', (els) => els.map((e) => e.dataset.fold));

for (const [w, h] of [[1440, 900], [1920, 1080]]) {
  const page = await browser.newPage({ viewport: { width: w, height: h } });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/settings/permissions`);
  await page.waitForSelector('.perm-fold', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(600);
  ok(await page.locator('.set-index .set-permissions[aria-current="page"]').count() === 1, `${w}: Permissions in the Agents group of the list, marked`);
  const folds = await page.locator('.perm-fold').count();
  ok(folds >= 12 && await page.locator('.perm-fold[aria-expanded="false"]').count() === folds && await page.locator('.perm-grid').count() === 0,
    `${w}: every area a header, all closed at first (${folds})`);
  const calSum = await page.locator('.perm-fold[data-fold="calendar"] .perm-sum').innerText();
  ok(/Gary's: Act and tell/.test(calSum) && /Household: Act and tell/.test(calSum) && /\d+ told to the AI/.test(calSum), `${w}: a closed area sums up each agent's highest level and the told cells (${calSum})`);
  ok(await page.locator('.perm-fold[data-fold="calendar"]').evaluate((b) => b.tagName === 'BUTTON' && b.getAttribute('aria-controls') === 'perm-area-calendar'),
    `${w}: the header is a real button that controls its area`);
  if (w === 1440) await page.screenshot({ path: `${OUT}/permissions-${w}-closed.png` });
  // The keyboard: Enter opens, Space closes.
  await page.locator('.perm-fold[data-fold="email"]').focus();
  await page.keyboard.press('Enter');
  await page.waitForTimeout(200);
  ok(await page.locator('.perm-fold[data-fold="email"]').getAttribute('aria-expanded') === 'true' && await page.locator('#perm-area-email .perm-grid').count() === 1,
    `${w}: Enter on a header opens its area`);
  ok(await page.evaluate(() => document.activeElement && document.activeElement.dataset.fold) === 'email', `${w}: the focus stays on the header`);
  await page.keyboard.press('Space');
  await page.waitForTimeout(200);
  ok(await page.locator('.perm-fold[data-fold="email"]').getAttribute('aria-expanded') === 'false', `${w}: Space closes it again`);
  // Remembered on the device.
  await page.locator('.perm-fold[data-fold="web"]').click();
  await page.reload();
  await page.waitForSelector('.perm-fold', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(500);
  ok((await openIds(page)).join() === 'web', `${w}: an open area stays open after a reload (${await openIds(page)})`);
  await openAll(page);
  const grids = await page.locator('.perm-grid').count();
  ok(grids >= 12, `${w}: a grid per area, every header opened (${grids})`);
  const heads = await page.$$eval('.perm-area .perm-fold .st-title', (els) => els.map((e) => e.textContent));
  ok(['Email', 'Calendar', 'Lights & scenes', 'Lists', 'Brain', 'Timers', 'Speaker', 'Websites', 'Skills', 'Agent-to-agent', 'Home network', 'Model & compute']
    .every((a) => heads.includes(a)), `${w}: the areas (${heads.join(', ')})`);
  const cols = await page.$$eval('.perm-grid', (gs) => [...gs[0].querySelectorAll('thead th.perm-agent')].map((e) => e.textContent.trim()));
  ok(cols.join('|') === "Gary's agent|Household agent|Béla's agent", `${w}: the agents across, yours first (${cols.join(', ')})`);
  const words = await page.$$eval('.perm-cell .perm-level-name', (els) => [...new Set(els.map((e) => e.textContent))]);
  ok(words.length >= 4 && words.every((x) => LEVELS.includes(x)), `${w}: every cell one level of the scale (${words.join(', ')})`);
  const cell = (agent, ability) => page.locator(`.perm-cell[data-agent="${agent}"][data-ability="${ability}"]`);
  ok((await cell('gary', 'email.read').innerText()).startsWith('Read') && (await cell('household', 'email.read').innerText()).startsWith('No access'),
    `${w}: mail read by the person's own agent, not by the household's`);
  ok(/in chat only/.test(await cell('gary', 'email.draft').innerText()), `${w}: drafts say "in chat only"`);
  ok((await cell('gary', 'email.send').innerText()).startsWith('Suggest'), `${w}: Send is Suggest (E3 step 2: the agent prepares, its person presses Send)`);
  ok(await cell('gary', 'email.delete').locator('.perm-str-locked').count() === 1 && await cell('household', 'web.search').locator('.perm-str-locked').count() === 1,
    `${w}: what the sandbox makes impossible shows a lock`);
  // How strongly it holds: a mark in every cell, named in its label and tooltip; a key.
  const allCells = await page.locator('.perm-cell').count();
  const marked = await page.locator('.perm-cell .perm-str').count();
  ok(allCells > 40 && marked === allCells, `${w}: every cell has a strength mark (${marked} of ${allCells})`);
  const lbl = await cell('gary', 'calendar.own_write').getAttribute('aria-label');
  ok(/Told/.test(lbl) && await cell('gary', 'calendar.own_write').locator('.perm-str-told').count() === 1, `${w}: the mark is in the cell's words too (${lbl})`);
  ok(/Told: Only an instruction/.test(await cell('gary', 'calendar.own_write').locator('.perm-str').getAttribute('title')), `${w}: with a tooltip`);
  const legend = (await page.locator('.perm-key .perm-legend').innerText()).replace(/\s+/g, ' ');
  ok(['Locked', 'Checked', 'Setting', 'Told'].every((x) => legend.includes(x)), `${w}: a key to the marks`);
  ok(await page.locator('.perm-key .perm-legend').isHidden() && !/sandbox|token/i.test(legend), `${w}: the key is behind the heading's ⓘ, in plain words (13 Dec)`);
  await page.locator('.perm-key .st-info').click();
  ok(await page.locator('.perm-key .perm-legend').isVisible(), `${w}: ⓘ opens the key`);
  ok(await page.locator('.perm-can-tag').count() === 0 && await page.locator('.perm-filters .perm-filter-n').count() === 0, `${w}: no "can change" chip, no counts on the filter tabs`);
  // The filter: only the cells told to the AI.
  const rowsAll = await page.locator('.perm-grid tbody tr').count();
  await page.locator('.perm-filters [data-filter="told"]').click();
  await page.waitForTimeout(300);
  const rowsTold = await page.locator('.perm-grid tbody tr').count();
  const brightTold = await page.$$eval('.perm-cell:not(.perm-dim)', (els) => [...new Set(els.map((e) => e.dataset.strength))]);
  ok(rowsTold > 0 && rowsTold < rowsAll && brightTold.join() === 'told', `${w}: "Only told to the AI" narrows the grid (${rowsAll} -> ${rowsTold} rows; ${brightTold})`);
  const toldOpen = await openIds(page);
  ok(toldOpen.includes('calendar') && !toldOpen.includes('email'), `${w}: the filter opens the areas with such cells, closes the rest (${toldOpen})`);
  // Home network (7 Dec): a film request needs no approval, so that it is only for what a person asked rests on what the agent is told.
  ok(toldOpen.includes('network'), `${w}: Jellyseerr and Docmost is among them (${toldOpen})`);
  ok(await page.locator('.perm-filters [data-filter="told"]').getAttribute('aria-selected') === 'true', `${w}: the chip says it is on`);
  if (w === 1440) await page.screenshot({ path: `${OUT}/permissions-${w}-told.png` });
  await page.locator('.perm-filters [data-filter="setting"]').click();
  await page.waitForTimeout(300);
  const brightSet = await page.$$eval('.perm-cell:not(.perm-dim)', (els) => [...new Set(els.map((e) => e.dataset.strength))]);
  ok(brightSet.join() === 'setting', `${w}: "Setting only" too (${brightSet})`);
  await page.locator('.perm-filters [data-filter="all"]').click();
  await page.waitForTimeout(300);
  await openAll(page);
  ok(await page.locator('.perm-grid tbody tr').count() === rowsAll, `${w}: All shows every row again`);
  // The details beside the page.
  await cell('household', 'web.search').click();
  await page.waitForTimeout(300);
  const panel = page.locator('.st-panel .perm-details');
  ok(await panel.count() === 1, `${w}: a cell opens its details in the side panel`);
  const text = (await panel.innerText().catch(() => '')).replace(/\s+/g, ' ');
  ok(/Why it is fixed: .*household agent never/i.test(text), `${w}: with the lock's reason`);
  ok(/Enforced by .*web reader/.test(text) && /Set by/.test(text) && /Not changeable here/.test(text), `${w}: where it is enforced, where it comes from, not changeable here`);
  ok(/How strongly it holds/.test(text) && /Locked/.test(text), `${w}: and how strongly it holds`);
  ok(/Household agent: Websites · Search and read the web/.test(await page.locator('.st-panel .st-panel-title').innerText()), `${w}: the panel names the agent and the ability`);
  ok(await cell('household', 'web.search').evaluate((e) => e.classList.contains('perm-current')), `${w}: the cell shown is marked`);
  // A cell with a Checked part and a Told part lists both.
  await cell('gary', 'calendar.household_write').click();
  await page.waitForTimeout(300);
  const parts = await page.$$eval('.st-panel .perm-part', (els) => els.map((e) => e.querySelector('.perm-str').dataset.strength));
  ok(parts.includes('checked') && parts.includes('told'), `${w}: each part with its own strength (${parts})`);
  ok(/their OK/.test(await page.locator('.st-panel .perm-details').innerText()), `${w}: another person's event needs their OK`);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  ok(wide <= 0, `${w}: no sideways scrolling (${wide})`);
  if (w === 1920) {
    const lefts = await page.$$eval('.perm-area', (els) => [...new Set(els.map((e) => Math.round(e.getBoundingClientRect().left)))]);
    ok(lefts.length >= 2, `${w}: the areas flow into columns (${lefts.length})`);
  }
  // The whole page: the window made as tall as the page (a full-page capture draws the fixed layout wrongly).
  const tall = await page.evaluate(() => Math.max(...[...document.querySelectorAll('.settings-body, .settings-layout, body')].map((e) => e.scrollHeight)));
  await page.setViewportSize({ width: w, height: Math.min(8000, Math.max(h, tall + 120)) });
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${OUT}/permissions-${w}.png` });
  ok(errs.length === 0, `${w}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}

// Phone: one agent at a time.
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/#/settings`);
await page.waitForSelector('.set-index .set-permissions', { timeout: 10000 }).catch(() => {});
await page.waitForFunction(() => /agents/.test((document.querySelector(".set-index .set-permissions .set-value") || {}).textContent || ""), null, { timeout: 5000 }).catch(() => {});
ok(/3 agents/.test(await page.locator('.set-index .set-permissions .set-value').innerText().catch(() => '')), 'phone: the list row says how many agents');
await page.locator('.set-index .set-permissions').tap();
await page.waitForSelector('.perm-fold', { timeout: 10000 }).catch(() => {});
await page.waitForTimeout(500);
ok(await page.locator('.perm-row').count() === 0 && await page.locator('.perm-fold[aria-expanded="false"]').count() >= 12, 'phone: every area closed at first');
ok(/^Act and tell · \d+ told to the AI$/.test(await page.locator('.perm-fold[data-fold="calendar"] .perm-sum').innerText()), "phone: the summary is the agent's own");
await page.screenshot({ path: `${OUT}/permissions-phone-closed.png` });
await openAll(page);
ok((await page.locator('#screen-name').textContent()) === 'Permissions', 'phone: the top bar names the page');
ok(await page.locator('.perm-grid').count() === 0, 'phone: no grid');
const seg = page.locator('.perm-seg .perm-seg-btn');
ok(await seg.count() === 3, `phone: an agent switch, one button per agent (${await seg.count()})`);
ok(/Gary's agent/.test(await page.locator('.perm-seg [aria-selected="true"]').innerText()), 'phone: on your own agent first');
// 4 Dec: on a phone, opening an area lower down jumped the page somewhere else. The tapped header stays put.
{
  const folds = page.locator('.perm-fold');
  for (const i of [0, 1, 2]) { await folds.nth(i).tap(); await page.waitForTimeout(150); }   // a long page above
  const low = folds.nth((await folds.count()) - 5);                  // with areas below it, so the page can stay put
  if ((await low.getAttribute('aria-expanded')) === 'true') { await low.tap(); await page.waitForTimeout(200); }
  await low.evaluate((el) => el.scrollIntoView({ block: 'center' })); await page.waitForTimeout(800);   // the top bar settles first
  const y0 = (await low.boundingBox()).y;
  await low.tap(); await page.waitForTimeout(300);
  const y1 = (await page.locator(`.perm-fold[data-fold="${await low.getAttribute('data-fold')}"]`).boundingBox()).y;
  ok(Math.abs(y1 - y0) < 3, `phone: an area opened lower down stays where it was tapped (${Math.round(y0)} -> ${Math.round(y1)})`);
  await page.locator(`.perm-fold[data-fold="${await low.getAttribute('data-fold')}"]`).tap(); await page.waitForTimeout(300);
  const y2 = (await page.locator(`.perm-fold[data-fold="${await low.getAttribute('data-fold')}"]`).boundingBox()).y;
  ok(Math.abs(y2 - y0) < 3, `phone: and closing it too (${Math.round(y0)} -> ${Math.round(y2)})`);
  for (const i of [2, 1, 0]) { await folds.nth(i).tap(); await page.waitForTimeout(150); }
}
const row = (ability) => page.locator(`.perm-value[data-ability="${ability}"]`);
ok(/Read/.test(await row('email.read').innerText()), 'phone: its abilities as rows with their level');
ok(await row('email.read').count() === 1, 'phone: one agent at a time (one row per ability)');
ok(await row('email.delete').locator('.perm-str-locked').count() === 1, 'phone: what is impossible shows a lock');
const pRows = await page.locator('.perm-value').count(), pMarks = await page.locator('.perm-value .perm-str').count();
ok(pRows > 20 && pRows === pMarks, `phone: every row has a strength mark (${pMarks} of ${pRows})`);
await page.screenshot({ path: `${OUT}/permissions-phone.png`, fullPage: true });
await page.screenshot({ path: `${OUT}/permissions-phone-top.png` });
await page.locator('.perm-filters [data-filter="told"]').tap();
await page.waitForTimeout(400);
ok(!(await openIds(page)).includes('email'), 'phone: the filter closes the areas without such cells');
const toldRows = await page.$$eval('.perm-value', (els) => [...new Set(els.map((e) => e.dataset.strength))]);
const nTold = await page.locator('.perm-value').count();
ok(nTold > 0 && nTold < pRows && toldRows.join() === 'told', `phone: "Only told to the AI" narrows the rows (${pRows} -> ${nTold})`);
await page.screenshot({ path: `${OUT}/permissions-phone-told.png`, fullPage: true });
await page.locator('.perm-filters [data-filter="all"]').tap();
await page.waitForTimeout(400);
await openAll(page);
await page.locator('.perm-seg .perm-seg-btn[data-agent="household"]').tap();
await page.waitForTimeout(500);
ok(/Household agent/.test(await page.locator('.perm-seg [aria-selected="true"]').innerText()), 'phone: switching agent shows it');
ok(/No access/.test(await row('email.read').innerText()) && await row('web.search').locator('.perm-str-locked').count() === 1, "phone: with that agent's levels");
await row('web.search').tap();
await page.waitForTimeout(500);
const sheet = page.locator('.pick-panel .perm-details');
ok(await sheet.count() === 1, 'phone: a row opens its details in a sheet');
const st = (await sheet.innerText().catch(() => '')).replace(/\s+/g, ' ');
ok(/Why it is fixed/.test(st) && /Enforced by/.test(st) && /Not changeable here/.test(st), 'phone: the sheet has the reason, where it is enforced and that it is not changeable here');
ok(/How strongly it holds/.test(st), 'phone: and how strongly it holds');
await page.screenshot({ path: `${OUT}/permissions-phone-sheet.png` });
const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
ok(wide <= 0, `phone: no sideways scrolling (${wide})`);
ok(errs.length === 0, `phone: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
await browser.close();
