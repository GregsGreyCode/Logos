// People in a phone's account panel (5 Dec): shown to whoever may open People (people_view: whoever manages Logos,
// and a household admin for their own household), as the desktop side menu already did; not to a plain member.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ME = { username: 'ann', display_name: 'Ann', role: 'user', admins: ['Alex'], admin_capabilities: [], prefs: {}, version: { commit: 'abc1234' } };
const WHO = {
  'a household admin': [{ ...ME, logos_admin: false, household_admin: [{ id: 'household', name: 'Household' }],
    household_capabilities: { household: ['updates', 'permissions_edit', 'people_view'] } }, true],
  'a member': [{ ...ME, logos_admin: false, household_admin: [], household_capabilities: {} }, false],
  'whoever manages Logos': [null, true],
};

for (const [who, [me, shown]] of Object.entries(WHO)) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  if (me) await page.route('**/api/v2/me', (r) => r.fulfill({ json: me }));
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1800);
  await page.locator('#acct-btn').click(); await page.waitForTimeout(400);
  const row = page.locator('#acct-sheet .sheet-row[data-view="people"]');
  ok((await row.isVisible()) === shown, `${who}: People ${shown ? 'is' : 'is not'} in the account panel`);
  if (shown) {
    await row.evaluate((r) => r.click()); await page.waitForTimeout(800);   // a first-visit tip may sit over it
    ok((await page.evaluate(() => location.hash)).startsWith('#/people'), `${who}: it opens People`);
  }
  // Changing the bottom bar in Settings draws the panel again: still the same.
  await page.evaluate(() => window.dispatchEvent(new Event('logos:phone-tabs')));
  ok((await row.count()) === 1 && (await row.evaluate((r) => !r.hidden)) === shown, `${who}: the same after the bar is drawn again`);
  ok(errs.length === 0, `${who}: no page errors ${errs.join(' | ')}`);
  await page.close();
}
await browser.close();
