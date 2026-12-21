// Closed beside the chats column, the icon rail is a strip of its own: a hairline on its right edge, the column's heading a band
// as high as the logo's with the same line under it (one line from the menu across the column), and, in the looks that round a
// menu item to a circle, the screen you are on is a rounded square so it does not read as one more picture.
// The column's heading band is the same with the full menu ("Open"), so the column does not change as the menu opens.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/#/chat`); await page.waitForSelector('.rooms-rail .void-sec-head'); await page.waitForTimeout(800);
await page.mouse.move(1000, 500);
const read = () => page.evaluate(() => {
  const nav = document.querySelector('nav.nav'); const brand = nav.querySelector('.brand-row').getBoundingClientRect();
  const head = document.querySelector('.rooms-rail .void-sec-head'); const hb = head.getBoundingClientRect(); const col = document.querySelector('.rooms-rail').getBoundingClientRect();
  const cur = nav.querySelector('a[aria-current="page"]'); const cb = cur.getBoundingClientRect();
  const alpha = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return 0; const p = m[1].split(/[,/ ]+/).filter(Boolean); return p.length > 3 ? parseFloat(p[3]) : 1; };
  return { edge: alpha(getComputedStyle(nav).borderRightColor), brandBottom: brand.bottom, headBottom: hb.bottom, headLeft: hb.left, colLeft: col.left,
    headLine: parseFloat(getComputedStyle(head).borderBottomWidth), radius: parseFloat(getComputedStyle(cur).borderRadius), curH: cb.height,
    firstRow: document.querySelector('.rooms-rail .void-item').getBoundingClientRect().top };
});
const closed = await read();
ok(closed.edge > 0, `closed: the rail has a line on its right edge (alpha ${closed.edge})`);
ok(closed.headLine >= 1 && Math.abs(closed.headBottom - closed.brandBottom) <= 1, `the column's heading ends on the logo row's line (${closed.headBottom} / ${closed.brandBottom})`);
ok(Math.abs(closed.headLeft - closed.colLeft) <= 1, `the line starts at the column's edge (${closed.headLeft} / ${closed.colLeft})`);
ok(closed.firstRow >= closed.headBottom, `the first row is under the line (${closed.firstRow})`);
ok(closed.radius < closed.curH / 2 - 4, `the screen you are on is a rounded square, not a circle (radius ${closed.radius} of ${closed.curH} high)`);
await page.evaluate(() => document.documentElement.classList.remove('nav-icons')); await page.waitForTimeout(400);
const open = await read();
ok(Math.abs(open.headBottom - closed.headBottom) <= 1 && Math.abs(open.firstRow - closed.firstRow) <= 1, 'with the full menu the column is laid out the same');
ok(!errs.length, `no page errors (${errs.join('; ')})`);
await browser.close();
