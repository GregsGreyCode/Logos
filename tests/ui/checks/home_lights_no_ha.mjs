// 12 Dec (a clean install with no Home Assistant): Home showed "LIGHTS All off · No agent here can work the lights".
// With no Home Assistant the card says so, and offers no All off.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const base = `http://127.0.0.1:${process.env.PORT || 8779}/#/home`;
for (const [label, viewport, mobile] of [['phone', { width: 412, height: 915 }, true], ['desktop', { width: 1400, height: 900 }, false]]) {
  for (const [error, words, allOff] of [['no_ha', 'Home Assistant is not set up.', false], ['no_house', 'No agent here can work the lights.', true]]) {
    const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile });
    const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.route('**/api/v2/home/lights', (route) => route.request().method() === 'GET'
      ? route.fulfill({ contentType: 'application/json', body: JSON.stringify({ error }) }) : route.continue());
    await page.goto(base); await page.waitForTimeout(2200);
    const sec = page.locator('.home-lights-sec');
    ok((await sec.locator('.home-lights').textContent()).trim() === words, `${label}, ${error}: the card says "${words}"`);
    ok(await sec.getByRole('button', { name: 'All off' }).isVisible() === allOff, `${label}, ${error}: All off ${allOff ? 'shown' : 'not offered'}`);
    ok(!errs.length, `${label}, ${error}: no page errors ${errs.join(' | ')}`);
    await ctx.close();
  }
}
await browser.close();
