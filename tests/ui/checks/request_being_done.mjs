// 1 Dec: a shared change or reminder accepted on the dashboard stays open until the agent answers. After a reload the
// card says it is being done (no Accept to tap a second time), and an Accept the server refuses (409) says why.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
const base_req = { from: 'sam', to: 'household', from_name: "Sam's agent", to_name: 'Household agent', kind: 'shared_change',
  urgent: false, status: 'open', to_mine: true, from_mine: false, expires_at: now + 80000 };
const busy = { ...base_req, id: 51, ts: now - 900, text: "Add 'Dinner with the neighbours' on Saturday 19:00 to the household calendar.",
  being_done: { since: now - 120, words: 'started 2 minutes ago' } };
const fresh = { ...base_req, id: 52, ts: now - 600, text: "Add 'Window cleaner' on Monday 9:00 to the household calendar." };

for (const [w, hgt, mobile, tag] of [[412, 915, true, 'phone'], [1440, 900, false, 'desk']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push((e.stack || e.message).split('\n').slice(0, 2).join(' < ')));
  let refused = false;
  const second = () => (refused ? { ...fresh, being_done: { since: now - 60, words: 'started 1 minute ago' } } : fresh);
  await page.route(/\/api\/v2\/noticeboard(\?.*)?$/, (r) => r.fulfill({ json: { waiting: [busy, second()], log: [busy, second()] } }));
  await page.route('**/api/v2/noticeboard/*/answer', (r) => {
    refused = true;
    r.fulfill({ status: 409, json: { error: 'being_done', being_done: { since: now - 60, words: 'started 1 minute ago' },
      message: 'Already being done — started 1 minute ago. Household agent will answer when it is done.' } });
  });
  await page.goto(`${base}/#/noticeboard`); await page.waitForTimeout(2500);
  const cards = page.locator('.req');
  ok(await cards.count() >= 2, `${tag}: both requests are shown (${await cards.count()})`);
  const one = cards.filter({ hasText: 'Dinner with the neighbours' }).first();
  if (await one.locator('.req-toggle').getAttribute('aria-expanded') === 'false') { await one.locator('.req-toggle').click(); await page.waitForTimeout(200); }
  const said = await one.locator('.req-body').textContent();
  ok(said.includes('Being done… Household agent started 2 minutes ago'), `${tag}: the accepted one says it is being done (${said.trim()})`);
  ok(await one.locator('.req-body button').count() === 0, `${tag}: and has no buttons to tap again`);
  await one.screenshot({ path: `${process.argv[2]}/request-being-done-${tag}.png` });

  const two = cards.filter({ hasText: 'Window cleaner' }).first();
  if (await two.locator('.req-toggle').getAttribute('aria-expanded') === 'false') { await two.locator('.req-toggle').click(); await page.waitForTimeout(200); }
  await two.getByRole('button', { name: 'Accept and make the change' }).click(); await page.waitForTimeout(1500);
  const after = cards.filter({ hasText: 'Window cleaner' }).first();
  if (await after.locator('.req-toggle').getAttribute('aria-expanded') === 'false') { await after.locator('.req-toggle').click(); await page.waitForTimeout(200); }
  const now2 = await after.locator('.req-body').textContent();
  ok(now2.includes('Being done… Household agent started 1 minute ago'), `${tag}: a refused Accept turns into "Being done" (${now2.trim()})`);
  ok(await after.locator('.req-body button').count() === 0, `${tag}: with no buttons left`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${tag}: no sideways scroll`);
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
