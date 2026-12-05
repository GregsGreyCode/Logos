import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/advisor`); await page.waitForTimeout(2000);
  ok(await page.locator('.card .actions select').evaluate((e) => getComputedStyle(e).appearance === 'none'), `${n}: the model picker is styled like the app's`);
  const log = await page.$$eval('.advisor-log > details', (els) => els.length > 1 ? els[1].getBoundingClientRect().top - els[0].getBoundingClientRect().bottom : 0);
  ok(log > 0 && log <= 12, `${n}: the log's entries sit close together (${Math.round(log)}px)`);
  const row = await page.locator('.budget-row', { hasText: 'Holiday' }).evaluate((e) => { const who = e.querySelector('.budget-who').getBoundingClientRect(); return who.width / e.getBoundingClientRect().width; });
  ok(row > (mob ? 0.8 : 0.4), `${n}: a budget's words keep the width (${Math.round(row * 100)}%)`);
  // Raise by $5, $10, $25 or another amount (4 Dec), each through the same budget call.
  const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
  await page.evaluate((b) => fetch(`${b}/__advisor_posts?reset=1`), base);
  const holiday = page.locator('.budget-row', { hasText: 'Holiday' });
  ok((await holiday.locator('.raise-pick > button').allTextContents()).join(' ') === '+$5 +$10 +$25 Other…', `${n}: raise offers $5, $10, $25 and another amount`);
  await holiday.locator('.raise-pick button', { hasText: '+$25' }).click(); await page.waitForTimeout(300);
  await holiday.locator('.raise-pick button', { hasText: 'Other…' }).click();
  const other = holiday.locator('input.raise-other');
  ok(await other.isVisible(), `${n}: Other… opens an amount box`);
  await other.fill('500'); await holiday.locator('.raise-form button[type=submit]').click(); await page.waitForTimeout(300);
  const said = (await page.locator('.page [role=status]').allTextContents()).join('|'); ok(said.includes('$1 to $200'), `${n}: an amount over the limit is refused with the limits (${said})`);
  await other.fill('40'); await holiday.locator('.raise-form button[type=submit]').click(); await page.waitForTimeout(400);
  const posts = await page.evaluate((b) => fetch(`${b}/__advisor_posts`).then((r) => r.json()), base);
  ok(JSON.stringify(posts) === JSON.stringify([['/api/v2/advisor-budget/bela/raise', { dollars: 25 }], ['/api/v2/advisor-budget/bela/raise', { dollars: 40 }]]),
    `${n}: $25 and $40 went to the budget call (${JSON.stringify(posts)})`);
  // Each change repaints the screen 1.2 s later (advisor.js budgetBox): measured mid-repaint, the button was detached
  // and boundingBox gave null (4 Dec, a busy machine). Measure once the repaints are done, and again if one lands.
  await page.waitForTimeout(1500);
  let btn = null;
  for (let i = 0; i < 5 && !btn; i++) { btn = await holiday.locator('.raise-pick button').first().boundingBox(); if (!btn) await page.waitForTimeout(200); }
  ok(btn && btn.x + btn.width <= w, `${n}: the raise buttons fit the screen (${btn ? Math.round(btn.x + btn.width) : 'not found'} of ${w}px)`);
  await page.screenshot({ path: `${process.argv[2] || 'out'}/advisor-raise-${n}.png` });
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
