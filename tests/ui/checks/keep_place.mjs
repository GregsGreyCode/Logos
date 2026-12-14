// 3 Dec: a choice in Settings opened its sheet and the page jumped to the top ("this is not good right now").
// A pop-up leaves the page where it was, under it and after it; Back returns a screen to the place you left;
// a new screen starts at its top.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}#/settings/notifications`); await page.waitForTimeout(3000);
const kind = page.locator('.notify-kind', { hasText: 'Birthdays' });
const at = () => kind.evaluate((e) => Math.round(e.getBoundingClientRect().top));
// Scroll to the row itself (a fixed 1400 px overshoots now the page is shorter, 13 Dec), with room under it for the page to move.
await kind.evaluate((e) => window.scrollTo(0, window.scrollY + e.getBoundingClientRect().top - 300)); await page.waitForTimeout(300);
const y0 = await at();
await kind.locator('button').last().tap(); await page.waitForTimeout(600);
ok(y0 > 100 && y0 < 700 && await page.locator('[role=dialog]').count() > 0 && Math.abs(await at() - y0) <= 2, `phone: the sheet opens over the page where it was (Birthdays at ${y0}, now ${await at()})`);
ok(await page.evaluate(() => getComputedStyle(document.documentElement).overflowY) === 'hidden', 'phone: the page under the sheet is held still');
await page.locator('[role=dialog] label').filter({ hasText: 'Alert' }).first().tap(); await page.waitForTimeout(900);
ok(Math.abs(await at() - y0) <= 2 && !(await page.locator('[role=dialog]').first().isVisible().catch(() => false)), `phone: after choosing, still in the same place (${await at()})`);
await kind.locator('button').last().tap(); await page.waitForTimeout(500);
await page.locator('[role=dialog] label').filter({ hasText: 'Quiet' }).first().tap(); await page.waitForTimeout(700);

// Back to Settings and in again: Settings where it was; Notifications from its top when opened anew
await page.goto(`${BASE}#/settings`); await page.waitForTimeout(1500);
await page.evaluate(() => window.scrollTo(0, 500)); await page.waitForTimeout(300);
await page.locator('a[href="#/settings/notifications"]').first().evaluate((a) => a.click()); await page.waitForTimeout(1500);
ok(await page.evaluate(() => window.scrollY) === 0, `a new screen starts at its top (${await page.evaluate(() => window.scrollY)})`);
await page.locator('.topbar-back').first().tap(); await page.waitForTimeout(1500);
ok(Math.abs(await page.evaluate(() => window.scrollY) - 500) <= 2, `the back arrow returns Settings to where it was (${await page.evaluate(() => window.scrollY)})`);
await page.locator('a[href="#/settings/notifications"]').first().evaluate((a) => a.click()); await page.waitForTimeout(1500);
await page.evaluate(() => window.scrollTo(0, 800)); await page.waitForTimeout(300);
await page.goBack(); await page.waitForTimeout(1500);
ok(Math.abs(await page.evaluate(() => window.scrollY) - 500) <= 2, `the phone's Back too (${await page.evaluate(() => window.scrollY)})`);
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);

// Desktop: a dropdown change keeps the place
const d = await browser.newPage({ viewport: { width: 1440, height: 900 } });
await d.goto(`${BASE}#/settings/notifications`); await d.waitForTimeout(3000);
await d.evaluate(() => window.scrollTo(0, 900)); await d.waitForTimeout(300);
const sel = d.locator('.notify-kind', { hasText: 'Birthdays' }).locator('select');
await sel.selectOption({ label: 'Alert' }); await d.waitForTimeout(800);
ok(Math.abs(await d.evaluate(() => window.scrollY) - 900) <= 2, `desktop: changing a dropdown keeps the place (${await d.evaluate(() => window.scrollY)})`);
await browser.close();
