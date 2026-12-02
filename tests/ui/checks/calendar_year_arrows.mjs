// Greg, 2 Dec: in the month picker (a click on the month's name) the ‹ and › that change the year sit the same distance
// from the year, on a desktop and on a phone; in Week the month's ‹ and › do the same around "November 2026".
// Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [n, vp, touch] of [['desktop', { width: 1440, height: 900 }, false], ['phone', { width: 412, height: 915 }, true]]) {
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  for (const [view, what] of [['month', 'year'], ['week', 'month']]) {
    await page.goto(`${BASE}/#/calendar/${view}/2026-11-30`); await page.waitForTimeout(1000);
    await page.locator('.cal-title-btn').click(); await page.waitForTimeout(250);
    // The gaps between the arrows' icons and the words themselves (not the head's box), so padding can't hide a slip.
    const g = await page.evaluate(() => {
      const bar = document.querySelector('.cal-jump-bar');
      const [a, b] = [...bar.querySelectorAll('.cal-step svg')].map((s) => s.getBoundingClientRect());
      const r = document.createRange(); r.selectNodeContents(bar.querySelector('.cal-jump-head'));
      const t = r.getBoundingClientRect();
      return { left: t.left - a.right, right: b.left - t.right, text: bar.querySelector('.cal-jump-head').textContent };
    });
    ok(g.left > 0 && Math.abs(g.left - g.right) <= 1,
      `${n}, ${view}: the arrows sit the same distance either side of the ${what} "${g.text}" (${g.left.toFixed(1)} / ${g.right.toFixed(1)} px)`);
    await page.keyboard.press('Escape');
  }
  await ctx.close();
}
await browser.close();
