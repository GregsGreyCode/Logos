// Notifications' one left edge (Greg, 2 Dec): every section heading, dot and title in the list starts on the same left
// edge. The Needs you line hangs in the gutter instead of pushing those rows right, and ⋯ no longer sits before "Today".
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mobile, tag] of [[1440, 900, false, 'desk'], [412, 915, true, 'phone']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${base}/#/noticeboard`); await page.waitForTimeout(2200);
  const box = (loc) => loc.boundingBox();
  const needsHead = await box(page.locator('section[aria-label="Needs you"] > h2.label'));
  const needsRow = page.locator('.feed.needs > .feed-item.fresh').first();
  const dayRow = page.locator('.feed-days section').first().locator('.feed-item.fresh').first();
  ok(needsHead && await needsRow.count() === 1 && await dayRow.count() === 1, `${tag}: a Needs you row and a first-day row, both new`);
  const [nd, dd] = [await box(needsRow.locator('.feed-dot')), await box(dayRow.locator('.feed-dot'))];
  ok(Math.abs(nd.x - dd.x) <= 2, `${tag}: Needs you's dot and the first day's dot share a left edge (${nd.x} vs ${dd.x})`);
  const today = await box(page.locator('.feed-days section').first().locator('h2.label'));
  ok(Math.abs(today.x - needsHead.x) <= 2, `${tag}: the first day's heading starts where Needs you's does (${today.x} vs ${needsHead.x})`);
  const heads = await page.locator('.notifications .nb-main h2.label').evaluateAll((els) => els.map((e) => e.getBoundingClientRect().x));
  ok(heads.length >= 3 && heads.every((x) => Math.abs(x - heads[0]) <= 2), `${tag}: every heading on one edge (${heads.join(', ')})`);
  ok(Math.abs(today.x - nd.x) <= 2, `${tag}: the dots start on the headings' edge (${nd.x} vs ${today.x})`);
  // The coloured line still marks Needs you, left of the dot rather than pushing it right.
  const line = await needsRow.evaluate((el) => { const s = getComputedStyle(el, '::before'); const r = el.getBoundingClientRect();
    return { bg: s.backgroundColor, w: parseFloat(s.width), left: r.x + parseFloat(s.left) }; });
  ok(line.w >= 2 && line.bg !== 'rgba(0, 0, 0, 0)' && line.left < nd.x - 4 && line.left >= 0, `${tag}: Needs you keeps its coloured line, in the gutter (${JSON.stringify(line)})`);
  ok(!(await page.locator('.feed-days section').first().locator('.feed').evaluate((el) => el.scrollWidth > el.clientWidth + 1)), `${tag}: nothing sideways-scrolls`);
  await page.screenshot({ path: `${process.argv[2]}/${mobile ? '' : 'desk/'}noticeboard-edge-${tag}.png` });
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
