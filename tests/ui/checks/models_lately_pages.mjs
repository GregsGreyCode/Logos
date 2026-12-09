// The Models page, 9 Dec: "The model now" lists what ran lately three at a time; "Show more" gives all that was kept,
// ten to a page with older and newer. And a block's fold button (top right, on hover) leaves the Local vs cloud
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
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/models`); await page.waitForSelector('.mdq-recent .mdq-done');
const rows = () => page.locator('.mdq-recent .mdq-done').count();
ok(await rows() === 3 && await page.locator('.mdq-pager').isHidden() && /Show 20 more/.test(await page.locator('.mdq-more').textContent()), 'Lately: three rows, "Show 20 more", no pages yet');
await page.locator('.mdq-more').click();
ok(await rows() === 10 && /1–10 of 23/.test(await page.locator('.mdq-pager').textContent()) && await page.locator('.mdq-pager button[aria-label="Newer"]').isDisabled(), 'Show more: the first ten, "1–10 of 23", Newer off');
await page.locator('.mdq-pager button[aria-label="Older"]').click(); await page.locator('.mdq-pager button[aria-label="Older"]').click();
ok(await rows() === 3 && /21–23 of 23/.test(await page.locator('.mdq-pager').textContent()) && await page.locator('.mdq-pager button[aria-label="Older"]').isDisabled(), 'Older twice: the last three, Older off');
await page.locator('.mdq-more').click();
ok(await rows() === 3 && await page.locator('.mdq-pager').isHidden(), 'Show fewer: three again');
const sec = page.locator('section[aria-label="Local vs cloud"]');
await sec.scrollIntoViewIfNeeded(); await sec.hover(); await page.waitForTimeout(400);
const hit = await sec.evaluate((s) => { const f = s.closest('.arr-block').querySelector(':scope > .arr-quick-fold').getBoundingClientRect();
  return [...s.querySelectorAll('.cost-periods button')].some((b) => { const r = b.getBoundingClientRect(); return !(r.right <= f.left || r.left >= f.right || r.bottom <= f.top || r.top >= f.bottom); }); });
ok(!hit, 'Local vs cloud: the fold button does not touch the period buttons');
ok(!errs.length, `no page errors ${errs.join(' | ')}`);
await browser.close();
