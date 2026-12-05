// Settings › Permissions › Switches & devices › Robot vacuum (4 Dec): on a machine with a robot set up, the cell of
// an agent given `vacuum` can be lowered (Act and tell, Read, No access), in plain words; an agent not given it has
// No access and nothing to lower; the never-list beside it stays fixed. Phone and desktop. Made-up names. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const resetPerms = () => fetch(`${BASE}/api/v2/permissions`, { method: 'PUT', body: JSON.stringify({ reset: true }) });

const grid = await (await fetch(`${BASE}/api/v2/permissions`)).json();
const ability = grid.areas.find((a) => a.id === 'devices').abilities.find((ab) => ab.id === 'devices.vacuum');
ok(ability && ability.name === 'Robot vacuum', 'the grid has a Robot vacuum row under Switches & devices');
ok(ability.cells.gary.level === 'tell' && ability.cells.household.level === 'tell' && ability.cells.bela.level === 'none',
  `given by the definition: gary and the household agent, not bela (${ability.cells.gary.level}, ${ability.cells.household.level}, ${ability.cells.bela.level})`);
ok(!JSON.stringify(ability).includes('example_robot'), 'the robot\'s Home Assistant id is nowhere in what the page gets');

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  await resetPerms();
  const ctx = await browser.newContext(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const puts = [];
  page.on('request', (r) => { if (r.method() === 'PUT' && r.url().endsWith('/api/v2/permissions')) puts.push(JSON.parse(r.postData())); });
  await page.goto(`${BASE}/#/settings/permissions`); await page.waitForSelector('.perm-fold', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(400);
  const fold = page.locator('.perm-fold[data-fold="devices"]');
  if (await fold.getAttribute('aria-expanded') !== 'true') { await tap(fold); await page.waitForTimeout(250); }
  ok((await page.locator('body').innerText()).includes('Robot vacuum'), `${n}: the row is named Robot vacuum`);
  const cell = page.locator(phone ? '.perm-value[data-ability="devices.vacuum"]' : '.perm-cell[data-agent="gary"][data-ability="devices.vacuum"]').first();
  ok(await cell.evaluate((e) => e.classList.contains('perm-can')), `${n}: the Robot vacuum cell can be changed`);
  const never = page.locator(phone ? '.perm-value[data-ability="devices.never"]' : '.perm-cell[data-agent="gary"][data-ability="devices.never"]').first();
  ok(!(await never.evaluate((e) => e.classList.contains('perm-can'))), `${n}: locks, alarms and heating stay fixed`);
  if (!phone) {
    const bela = page.locator('.perm-cell[data-agent="bela"][data-ability="devices.vacuum"]').first();
    ok(!(await bela.evaluate((e) => e.classList.contains('perm-can'))), `${n}: an agent not given the robot has nothing to lower`);
  }
  await tap(cell); await page.waitForTimeout(350);
  if (!phone) { await page.locator('.st-panel .perm-change').click(); await page.waitForTimeout(300); }
  const sheet = page.locator('.perm-edit-sheet');
  const levels = await sheet.locator('.st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  ok(JSON.stringify(levels.slice().sort()) === JSON.stringify(['none', 'read', 'tell']), `${n}: Act and tell, Read or No access (${levels})`);
  ok(/cannot start, stop or send it anywhere/.test(await sheet.locator('.st-option[data-level="read"]').innerText())
    && /Sends the robot vacuum to rooms/.test(await sheet.locator('.st-option[data-level="tell"]').innerText())
    && /cannot see or start/.test(await sheet.locator('.st-option[data-level="none"]').innerText()), `${n}: the levels are said in plain words`);
  ok(/house service/.test(await sheet.locator('.perm-applies').innerText()), `${n}: it says the house service restarts`);
  await tap(sheet.locator('.st-option[data-level="read"]')); await page.waitForTimeout(150);
  const sv = await sheet.locator('.fs-save').boundingBox();
  ok(sv && sv.y >= 0 && sv.y + sv.height <= (phone ? 844 : 900), `${n}: Save is in view`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}vacuum-permission-${n}.png` });
  await tap(sheet.locator('.fs-save')); await page.waitForTimeout(700);
  const put = ((puts[puts.length - 1] || {}).changes || [])[0];
  ok(put && put.agent === 'gary' && put.cell === 'devices.vacuum' && put.level === 'read', `${n}: saved as Read for that agent (${JSON.stringify(put)})`);
  const after = await (await fetch(`${BASE}/api/v2/permissions`)).json();
  const now = after.areas.find((a) => a.id === 'devices').abilities.find((ab) => ab.id === 'devices.vacuum').cells;
  ok(now.gary.level === 'read' && now.household.level === 'tell', `${n}: in force for that agent only (${now.gary.level}, ${now.household.level})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing sideways`);
  ok(!errs.length, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await resetPerms();
await browser.close();
