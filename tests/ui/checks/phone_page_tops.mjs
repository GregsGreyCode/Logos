// Greg, 1 Dec: on a phone Lists (and Notifications) started lower than the other pages. The first thing under the top
// bar sits at the same height on every page.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const firstTop = () => page.evaluate(() => {
  const pg = document.querySelector('.page'); if (!pg) return null;
  const kids = [...pg.children].filter((k) => { const r = k.getBoundingClientRect(); return r.height > 0 && getComputedStyle(k).position !== 'absolute'; });
  return kids.length ? Math.round(kids[0].getBoundingClientRect().top) : null;
});
const tops = {};
for (const hash of ['#/settings', '#/lists', '#/noticeboard']) {
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/${hash}`); await page.waitForTimeout(1800);
  tops[hash] = await firstTop();
}
const ref = tops['#/settings'];
for (const hash of ['#/lists', '#/noticeboard']) ok(tops[hash] !== null && Math.abs(tops[hash] - ref) <= 4, `phone: ${hash} starts where Settings does (${tops[hash]} vs ${ref} px)`);
await browser.close();
