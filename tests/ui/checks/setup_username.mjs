// 12 Dec (clean install): the setup page made a username from the name and never said it, so the admin could not
// sign in. The page shows it as the name is typed, made as gateway/auth username_from_name makes it.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [label, viewport, mobile] of [['phone', { width: 412, height: 915 }, true], ['desktop', { width: 1400, height: 900 }, false]]) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/setup`); await page.waitForSelector('#setup-name', { timeout: 10000 });
  const shown = page.locator('[data-testid="setup-username"]').first();
  ok(!await shown.isVisible(), `${label}: no username before a name is typed`);
  for (const [name, email, want] of [['Alex Admin', '', 'alex-admin'], ['Zoë O\'Brien', '', 'zoe-o-brien'], ['  ', 'robin@example.org', '']]) {
    await page.fill('#setup-name', name); await page.fill('#setup-email', email); await page.waitForTimeout(150);
    if (want) ok((await shown.textContent()).replace(/\s+/g, ' ').trim() === `Username: ${want}`, `${label}: "${name}" shows Username: ${want}`);
    else ok(!await shown.isVisible(), `${label}: a blank name shows no username`);
  }
  await page.fill('#setup-name', 'Alex Admin');
  await page.screenshot({ path: `${OUT}/setup-username-${label}.png` });
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
