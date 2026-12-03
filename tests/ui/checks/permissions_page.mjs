// Settings › Permissions (3 Dec, stage 1): what each agent may read and do, read only, from /api/v2/permissions (serve.py
// draws it with the real derivation, gateway/permissions.py). Desktop (1440, 1920): one grid per area, agents across,
// each cell a level; locked cells show a lock; a cell opens its details beside the page. Phone (412): one agent at a
// time, picked at the top, its abilities as rows; a row opens the same details in a sheet.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const LEVELS = ['No access', 'Read', 'Suggest', 'Act and tell', 'Act'];
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, h] of [[1440, 900], [1920, 1080]]) {
  const page = await browser.newPage({ viewport: { width: w, height: h } });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/settings/permissions`);
  await page.waitForSelector('.perm-grid', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(600);
  ok(await page.locator('.set-index .set-permissions[aria-current="page"]').count() === 1, `${w}: Permissions in the Agents group of the list, marked`);
  const grids = await page.locator('.perm-grid').count();
  ok(grids >= 12, `${w}: a grid per area (${grids})`);
  const heads = await page.$$eval('.perm-area .st-h', (els) => els.map((e) => e.textContent));
  ok(['Email', 'Calendar', 'Lights & scenes', 'Lists', 'Brain', 'Timers', 'Speaker', 'Websites', 'Skills', 'Agent-to-agent', 'Home network', 'Model & compute']
    .every((a) => heads.includes(a)), `${w}: the areas (${heads.join(', ')})`);
  const cols = await page.$$eval('.perm-grid', (gs) => [...gs[0].querySelectorAll('thead th.perm-agent')].map((e) => e.textContent.trim()));
  ok(cols.join('|') === "Greg's agent|Household agent|Béré's agent", `${w}: the agents across, yours first (${cols.join(', ')})`);
  const words = await page.$$eval('.perm-cell .perm-level-name', (els) => [...new Set(els.map((e) => e.textContent))]);
  ok(words.length >= 4 && words.every((x) => LEVELS.includes(x)), `${w}: every cell one level of the scale (${words.join(', ')})`);
  const cell = (agent, ability) => page.locator(`.perm-cell[data-agent="${agent}"][data-ability="${ability}"]`);
  ok((await cell('greg', 'email.read').innerText()).startsWith('Read') && (await cell('household', 'email.read').innerText()).startsWith('No access'),
    `${w}: mail read by the person's own agent, not by the household's`);
  ok(/in chat only/.test(await cell('greg', 'email.draft').innerText()), `${w}: drafts say "in chat only"`);
  ok(await cell('greg', 'email.send').locator('.perm-lock').count() === 1 && await cell('household', 'web.search').locator('.perm-lock').count() === 1,
    `${w}: fixed rules show a lock`);
  // The details beside the page.
  await cell('household', 'web.search').click();
  await page.waitForTimeout(300);
  const panel = page.locator('.st-panel .perm-details');
  ok(await panel.count() === 1, `${w}: a cell opens its details in the side panel`);
  const text = (await panel.innerText().catch(() => '')).replace(/\s+/g, ' ');
  ok(/Why it is fixed: .*household agent never/i.test(text), `${w}: with the lock's reason`);
  ok(/Enforced by .*web reader/.test(text) && /Set by/.test(text) && /Not changeable here yet/.test(text), `${w}: where it is enforced, where it comes from, not changeable yet`);
  ok(/Household agent: Websites · Search and read the web/.test(await page.locator('.st-panel .st-panel-title').innerText()), `${w}: the panel names the agent and the ability`);
  ok(await cell('household', 'web.search').evaluate((e) => e.classList.contains('perm-current')), `${w}: the cell shown is marked`);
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
ok(/3 agents/.test(await page.locator('.set-index .set-permissions .set-value').innerText().catch(() => '')), 'phone: the list row says how many agents');
await page.locator('.set-index .set-permissions').tap();
await page.waitForSelector('.perm-row', { timeout: 10000 }).catch(() => {});
await page.waitForTimeout(500);
ok((await page.locator('#screen-name').textContent()) === 'Permissions', 'phone: the top bar names the page');
ok(await page.locator('.perm-grid').count() === 0, 'phone: no grid');
const picker = page.locator('.st-pick[data-choice="perm_agent"]');
ok(await picker.count() === 1 && /Greg's agent/.test(await picker.innerText()), 'phone: an agent picker, on your own agent first');
const row = (ability) => page.locator(`.perm-value[data-ability="${ability}"]`);
ok(/Read/.test(await row('email.read').innerText()), 'phone: its abilities as rows with their level');
ok(await row('email.send').locator('.perm-lock').count() === 1, 'phone: fixed rules show a lock');
await page.screenshot({ path: `${OUT}/permissions-phone.png`, fullPage: true });
await page.screenshot({ path: `${OUT}/permissions-phone-top.png` });
await picker.tap();
await page.waitForTimeout(400);
await page.locator('.st-option', { hasText: 'Household agent' }).tap();
await page.waitForTimeout(500);
ok(/Household agent/.test(await page.locator('.st-pick[data-choice="perm_agent"]').innerText()), 'phone: picking another agent shows it');
ok(/No access/.test(await row('email.read').innerText()) && await row('web.search').locator('.perm-lock').count() === 1, "phone: with that agent's levels");
await row('web.search').tap();
await page.waitForTimeout(500);
const sheet = page.locator('.pick-panel .perm-details');
ok(await sheet.count() === 1, 'phone: a row opens its details in a sheet');
const st = (await sheet.innerText().catch(() => '')).replace(/\s+/g, ' ');
ok(/Why it is fixed/.test(st) && /Enforced by/.test(st) && /Not changeable here yet/.test(st), 'phone: the sheet has the reason, where it is enforced and that it is not changeable yet');
await page.screenshot({ path: `${OUT}/permissions-phone-sheet.png` });
const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
ok(wide <= 0, `phone: no sideways scrolling (${wide})`);
ok(errs.length === 0, `phone: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
await browser.close();
