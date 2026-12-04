// Settings › Health (4 Dec; gateway/health.py, gateway/ui/health.js): logos doctor's checks in plain words, for whoever
// manages Logos: a row a check with its mark, when they were last checked, Check now (refused again within a minute),
// and the phone alert switch (Quiet until switched on), at a phone and a desktop size.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const puts = [];
  page.on('request', (r) => { if (r.method() === 'PUT' && r.url().includes('/me/prefs')) puts.push(r.postData() || ''); });
  await page.goto(`${BASE}/api/v2/health?reset=1`);

  // The Settings list: Health under Logos, with what it says now
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const link = page.locator('.set-row[href="#/settings/health"]');
  ok(await link.count() === 1, `${n}: Settings lists Health`);
  ok(/1 failing/.test(await link.innerText()), `${n}: its row says "1 failing" (${(await link.innerText()).replace(/\n/g, ' | ')})`);

  await page.goto(`${BASE}/#/settings/health`); await page.waitForTimeout(1800);
  const checks = page.locator('section.health-checks');
  const text = await checks.innerText();
  ok(/Backups/.test(text) && /Last one 3 h ago/.test(text), `${n}: "Backups: Last one 3 h ago"`);
  ok(/Model server/.test(text) && /Answering/.test(text), `${n}: "Model server: Answering"`);
  ok(/91% used: getting full/.test(text), `${n}: "Disk: 91% used: getting full"`);
  ok(/household: not running/.test(text), `${n}: the agent that fails is named`);
  ok(/Last checked/.test(text) && /\(scheduled\)/.test(text), `${n}: when they were last checked, and by the schedule`);
  const statuses = await page.locator('.health-row').evaluateAll((els) => els.map((e) => e.dataset.status));
  ok(statuses[0] === 'ok' && statuses.includes('fail') && statuses.includes('warn') && statuses.includes('skip'), `${n}: ok, warn, fail and skip marks (${statuses})`);
  ok(await page.locator('.health-row-fail .health-mark[aria-label="Failing"]').count() === 1, `${n}: the failing mark has a word for screen readers`);
  ok(/run logos doctor on the server/.test(await page.locator('.health-row-fail').innerText()), `${n}: a failing row says where the details are`);
  const box = await checks.boundingBox();
  ok(box && box.width <= w, `${n}: it fits the screen (${box && Math.round(box.width)})`);
  await page.screenshot({ path: `${OUT}/settings-health-${n}.png`, fullPage: !mob });

  // Check now: runs, then waits a minute
  const btn = page.locator('.health-run-btn');
  ok(await btn.isEnabled(), `${n}: Check now can be pressed`);
  await btn.click(); await page.waitForTimeout(3500);
  ok(/Last checked at|Last checked \d/.test(await checks.innerText()) && !/\(scheduled\)/.test(await checks.innerText()), `${n}: after Check now: checked just now, by you`);
  ok(await btn.isDisabled() && /again in \d+ s/.test(await page.locator('.health-run').innerText()), `${n}: Check now waits a minute after`);

  // The alert switch: Quiet until switched on
  const sw = page.locator('#health-alerts');
  ok(!(await sw.isChecked()), `${n}: "Tell me when something fails" is off to begin with`);
  await page.locator('.health-alerts-row .st-control').click(); await page.waitForTimeout(600);
  ok(puts.some((p) => /"notify_levels":\{[^}]*"health":"alert"/.test(p)), `${n}: switching it on saves the Logos health alert`);
  await page.locator('.health-alerts-row').scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/settings-health-after-${n}.png`, fullPage: !mob });
  ok(await page.locator('.health-row').count() === statuses.length, `${n}: the checks are still there after`);
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
