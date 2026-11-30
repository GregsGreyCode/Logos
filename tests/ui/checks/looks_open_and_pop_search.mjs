// Greg, 30 Nov: on a desktop the Look page's colours are open already (a phone keeps them folded), and in Sorbet pop the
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
    await page.goto(`${BASE}#/settings/look`); await page.waitForTimeout(1800);
    const det = page.locator('details.colours-more').first();
    const open = (await det.count()) ? await det.evaluate((e) => e.open) : null;
    if (mode === 'light') ok(mob ? open !== true : open === true, `${n}: the colours are ${mob ? 'not opened for you' : 'open'} on the Look page`);
    if (!mob) {
      const inner = await page.locator('.set-search input').evaluate((e) => parseFloat(getComputedStyle(e).borderTopWidth));
      const outer = await page.locator('.set-search').evaluate((e) => parseFloat(getComputedStyle(e).borderTopWidth));
      ok(inner === 0 && outer >= 2, `${n} ${mode}: Settings search is one outlined pill (outline ${outer}px, inner box ${inner}px)`);
    }
    await page.goto(`${BASE}#/brain/greg`); await page.waitForTimeout(1800);
    const q = page.locator(mob ? '.brain-phone-search' : '.tree-top input[type="search"]');
    const [bw, bg] = await q.first().evaluate((e) => [parseFloat(getComputedStyle(e).borderTopWidth), getComputedStyle(e).backgroundColor]);
    const ask = await page.locator('.composer textarea, .brain-ask input, .brain-ask textarea, input:not([type="search"])').first().evaluate((e) => getComputedStyle(e).backgroundColor).catch(() => bg);
    ok(bw >= 2 && bg === ask, `${n} ${mode}: the Brain's search has the look's outline (${bw}px) and fill (${bg})`);
    await ctx.close();
  }
}
await browser.close();
