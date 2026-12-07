// Quick commands have one off switch (7 Dec): the agent's Quick commands cell in Settings › Permissions. The
// household's own switch (Settings › Quick commands, shown greyed when Permissions overruled it, 4 Dec) is gone with
// that page: #/settings/quick goes to Routines and no switch is drawn anywhere, while the Permissions cell is still
// there, for each agent with the lights, and can be turned off (checks/permissions_edit.mjs turns it off and back;
// tests/unit/test_fast_home.py: off there, nothing is done at once). Phone and desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [n, mob] of [['desktop', false], ['phone', true]]) {
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/settings/quick`); await page.waitForTimeout(1500);
  ok(page.url().endsWith('#/agents?section=said') && await page.locator('#qc-on, .qc-switch').count() === 0, `${n}: no household switch: #/settings/quick goes to Routines (${page.url().split('#')[1]})`);
  ok(await page.locator('.rc-page').count() === 1 && !/Quick commands are (on|off)/.test(await page.locator('body').innerText()), `${n}: and nothing says they are on or off for the household`);
  await page.goto(`${BASE}/#/settings/permissions`); await page.waitForSelector('.perm-fold[data-fold="lights"], [data-ability="lights.quick"]', { timeout: 10000 }).catch(() => {});
  const fold = page.locator('.perm-fold[data-fold="lights"]');
  if (await fold.count() && await fold.getAttribute('aria-expanded') !== 'true') { await fold.first().click(); await page.waitForTimeout(300); }
  const cells = page.locator('[data-ability="lights.quick"]');
  ok(await cells.count() > 0 && /Quick commands/.test(await page.locator('body').innerText()), `${n}: Settings › Permissions still has the Quick commands cell (${await cells.count()})`);
  const api = await (await fetch(`${BASE}/api/v2/permissions`)).json();
  ok(JSON.stringify(api).includes('"lights.quick"'), `${n}: and the permissions answer has it`);
  await page.screenshot({ path: `${OUT}/${mob ? '' : 'desk/'}quick-commands-one-switch${mob ? '-phone' : ''}.png` });
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}
await browser.close();
