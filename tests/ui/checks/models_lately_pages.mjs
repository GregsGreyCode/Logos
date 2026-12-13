// The Models page, 9 Dec: "The model now" lists what ran lately three at a time; "Show more" gives all that was kept,
// ten to a page with older and newer (the shared pager, pager.js: centred under the list). And a block's fold button (top right, on hover) leaves the Local vs cloud
// card's period buttons alone ("the fold button on local vs cloud cuts into since nov 28").
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const now = Date.now() / 1000;
const recent = Array.from({ length: 23 }, (_, i) => ({ agent: 'gary', name: "Gary's agent", kind: 'message', seconds: 5 + i, ended: now - 60 * (i + 1), first_s: 1, waited_s: 0 }));
await page.route('**/api/v2/models/queue', (r) => r.fulfill({ json: { known: true, off: false, running: [], waiting: [], parked: [], parked_n: 0, recent, slots: 1 } }));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/models/live`); await page.waitForSelector('.mdq-recent .mdq-done');
const rows = () => page.locator('.mdq-recent .mdq-done').count();
ok(await rows() === 3 && await page.locator('.mdq-pages .pager').isHidden() && /Show 20 more/.test(await page.locator('.mdq-more').textContent()), 'Lately: three rows, "Show 20 more", no pages yet');
await page.locator('.mdq-more').click();
ok(await rows() === 10 && /1–10 of 23/.test(await page.locator('.mdq-pages .pager').textContent()) && await page.locator('.mdq-pages .pager button[aria-label="Newer"]').isDisabled(), 'Show more: the first ten, "1–10 of 23", Newer off');
await page.locator('.mdq-pages .pager button[aria-label="Older"]').click(); await page.locator('.mdq-pages .pager button[aria-label="Older"]').click();
ok(await rows() === 3 && /21–23 of 23/.test(await page.locator('.mdq-pages .pager').textContent()) && await page.locator('.mdq-pages .pager button[aria-label="Older"]').isDisabled(), 'Older twice: the last three, Older off');
await page.locator('.mdq-more').click();
ok(await rows() === 3 && await page.locator('.mdq-pages .pager').isHidden(), 'Show fewer: three again');
await page.goto('about:blank'); await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/models/manage`);   // (Local vs cloud is on Manage)
const sec = page.locator('section[aria-label="Local vs cloud"]'); await sec.waitFor();
await sec.scrollIntoViewIfNeeded(); await sec.hover(); await page.waitForTimeout(400);
const hit = await sec.evaluate((s) => { const hh = s.querySelector('.md-hh').getBoundingClientRect(), a = s.querySelector('.md-acts').getBoundingClientRect();
  return [...s.querySelectorAll('.cost-periods button')].every((b) => { const r = b.getBoundingClientRect(); return r.left >= a.left - 1 && r.right <= hh.right + 1 && r.height >= 36; }); });
ok(hit, 'Local vs cloud: the period buttons sit inside the panel header, at least 36 px tall');
// A phone (11 Dec, from a photo of it: the pager sat at the left under "Show fewer"): centred in the panel.
{ const phone = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  phone.on('pageerror', (e) => errs.push(e.message));
  await phone.route('**/api/v2/models/queue', (r) => r.fulfill({ json: { known: true, off: false, running: [], waiting: [], parked: [], parked_n: 0, recent: recent.slice(0, 12), slots: 1 } }));
  await phone.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/models/live`); await phone.waitForSelector('.mdq-recent .mdq-done');
  await phone.locator('.mdq-more').tap();
  const pg = phone.locator('.mdq-pages .pager');
  await pg.waitFor();
  const off = await pg.evaluate((p) => { const s = p.querySelector('.pager-status').getBoundingClientRect(), b = p.closest('.md-panel').getBoundingClientRect(); return Math.abs((s.left + s.right) / 2 - (b.left + b.right) / 2); });
  ok(/1–10 of 12/.test(await pg.textContent()) && off <= 2, `phone: "1–10 of 12" centred in the panel (${off.toFixed(1)} px off)`);
  await pg.scrollIntoViewIfNeeded(); await phone.waitForTimeout(3000);          // (over a refresh of the queue: the pager stays)
  ok(await pg.isVisible() && /1–10 of 12/.test(await pg.textContent()), 'phone: it stays through the queue being asked again');
  await phone.screenshot({ path: `${process.argv[2] || 'out'}/models-lately-pager-phone.png` });
  await pg.getByRole('button', { name: 'Older' }).tap(); await phone.waitForTimeout(300);
  ok(await phone.locator('.mdq-recent .mdq-done').count() === 2 && /11–12 of 12/.test(await pg.textContent()), 'phone: Older shows the last two');
  await phone.close(); }
ok(!errs.length, `no page errors ${errs.join(' | ')}`);
await browser.close();
