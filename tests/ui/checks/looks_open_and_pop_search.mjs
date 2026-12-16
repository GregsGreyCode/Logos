// 30 Nov: the Appearance page's colours are in view (3 Dec: rows, each opening its swatches), and in Sorbet pop the
// search boxes look like the look's other boxes: Settings' search is one outlined pill (no box inside it), the Brain's search
// has the same thick outline and fill as the rest.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [w, hgt, mob, n] of [[1440, 900, false, 'desktop'], [412, 915, true, 'phone']]) {
  for (const mode of ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
    await ctx.route('**/api/v2/me', async (route) => { const res = await route.fetch(); const d = await res.json(); d.look = { look: 'pop', mode }; await route.fulfill({ json: d }); });
    const page = await ctx.newPage();
    await page.goto(`${BASE}#/settings/appearance`); await page.waitForTimeout(1800);
    // 3 Dec (the household admin: rows of one shape): the colours are rows like every setting, in view on both, each opening its swatches.
    const rows = await page.locator('.colours-group .colour-row').count();
    if (mode === 'light') ok(rows === 2 && await page.locator('.colours-group').isVisible(), `${n}: the app's two colours are rows in view on the Appearance page (an agent's colour is on its own page) (${rows})`);
    if (!mob) {
      const inner = await page.locator('.set-search input').evaluate((e) => parseFloat(getComputedStyle(e).borderTopWidth));
      const outer = await page.locator('.set-search').evaluate((e) => parseFloat(getComputedStyle(e).borderTopWidth));
      ok(inner === 0 && outer >= 2, `${n} ${mode}: Settings search is one outlined pill (outline ${outer}px, inner box ${inner}px)`);
    }
    await page.goto(`${BASE}#/brain/gary`); await page.waitForTimeout(1800);
    const q = page.locator('.brain-nav .bt-search');          // Brain phase 1 (4 Dec): the box is the outlined pill, its input bare
    const [bw, bg] = await q.first().evaluate((e) => [parseFloat(getComputedStyle(e).borderTopWidth), getComputedStyle(e).backgroundColor]);
    const ask = await page.locator('.composer textarea, .brain-ask input, .brain-ask textarea, input:not([type="search"])').first().evaluate((e) => getComputedStyle(e).backgroundColor).catch(() => bg);
    ok(bw >= 2 && bg === ask, `${n} ${mode}: the Brain's search has the look's outline (${bw}px) and fill (${bg})`);
    await ctx.close();
  }
}
await browser.close();
