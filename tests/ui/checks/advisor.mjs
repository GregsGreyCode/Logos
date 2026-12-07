import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/advisor`); await page.waitForTimeout(2000);
  ok(await page.locator('.card .actions select').first().evaluate((e) => getComputedStyle(e).appearance === 'none'), `${n}: the model picker is styled like the app's`);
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
  // Ask Claude yourself (7 Dec): your own question, sent by you; no lines about nothing waiting.
  const words = await page.locator('.advisor-page').innerText();
  ok(!/Nothing is waiting|wait here for your yes/.test(words), `${n}: no line about nothing waiting, no lead-in`);
  await page.evaluate((b) => fetch(`${b}/__advisor_posts?reset=1`), base);
  await page.locator('.adv-ask button[type=submit]').click(); await page.waitForTimeout(200);
  ok(/whole question/.test(await page.locator('.adv-ask [role=status]').innerText()), `${n}: an empty question is not sent`);
  ok(await page.locator('.adv-ask select').inputValue() === 'haiku', `${n}: Haiku is chosen to start with`);
  await page.locator('#adv-ask').fill('What is a fair price for servicing a gas boiler?');
  await page.locator('.adv-ask select').selectOption('haiku');
  ok(await page.locator('.adv-web:not(.adv-both)').isHidden(), `${n}: Haiku has no web search to offer`);
  await page.locator('.adv-ask select').selectOption('sonnet'); await page.locator('#adv-web').check();
  await page.locator('.adv-ask button[type=submit]').click(); await page.waitForTimeout(600);
  const asked = await page.evaluate((b) => fetch(`${b}/__advisor_posts`).then((r) => r.json()), base);
  ok(JSON.stringify(asked) === JSON.stringify([['/api/v2/advisor/ask', { question: 'What is a fair price for servicing a gas boiler?', model: 'sonnet', search: true }]]),
    `${n}: the question, the model and the search went to the ask call (${JSON.stringify(asked)})`);
  ok(await page.locator('#adv-ask').inputValue() === '', `${n}: the box is empty again once sent`);
  // Compare (7 Dec): Claude alone is the usual way; an answered question has a button that asks the local model too.
  ok(await page.locator('#adv-both').count() === 0 && await page.locator('.adv-two').count() === 0, `${n}: asking is Claude only; no comparison until asked for`);
  await page.evaluate((b) => fetch(`${b}/__advisor_posts?reset=1`), base);
  const entry = page.locator('.adv-entry.adv-answered').first();
  await entry.locator('summary').click(); await page.waitForTimeout(200);
  await entry.locator('.adv-compare-btn').click(); await page.waitForTimeout(900);
  const two = (await page.evaluate((b) => fetch(`${b}/__advisor_posts`).then((r) => r.json()), base)).map((x) => x[0]).join();
  ok(two === '/api/v2/advisor/local', `${n}: Compare asks the local model, and Claude is not asked again (${two})`);
  const shown = page.locator('.adv-entry.adv-answered').first();
  ok(await shown.evaluate((e) => e.open) && /yearly service/.test(await shown.locator('.adv-one-local').innerText()) && /Model-A · 12 s · free/.test(await shown.locator('.adv-one-local h3').innerText()),
    `${n}: the entry stays open with the local model's answer, how long it took, and that it was free`);
  const c1 = await shown.locator('.adv-one-claude').boundingBox(), c2 = await shown.locator('.adv-one-local').boundingBox();
  ok(mob ? c2.y > c1.y : c2.x > c1.x + c1.width - 1 && Math.abs(c1.y - c2.y) <= 1, `${n}: the two answers are ${mob ? 'one under the other' : 'side by side'}`);
  await page.screenshot({ path: `${process.argv[2] || 'out'}/advisor-two-${n}.png`, fullPage: true });
  const side = await page.locator('.adv-budget').boundingBox(), ask = await page.locator('.adv-ask').boundingBox();
  ok(mob ? side.y > ask.y : side.x > ask.x + ask.width - 1, `${n}: the budget is ${mob ? 'under' : 'beside'} the question box`);
  await page.screenshot({ path: `${process.argv[2] || 'out'}/advisor-ask-${n}.png`, fullPage: true });
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
