// Settings as a list, like Element X (F45, 23 Nov).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });

// Phone: the list, then a row's own page with a way back.
let page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings`); await page.waitForTimeout(2500);
await page.screenshot({ path: `${OUT}/settings-phone.png`, fullPage: true });
const groups = await page.$$eval('.set-group-title', (els) => els.map((e) => e.textContent));
ok(JSON.stringify(groups) === JSON.stringify(['You', 'Connected', 'Voice and home', 'Agents', 'Logos']), `grouped, no Help group (4 Dec): ${groups.join(', ')}`);
// The Logos group (4 Dec, the household admin's): What's new and Tips first, then the admin pages.
const groupRows = (p, title) => p.$$eval('.set-index .set-group', (gs, t) => {
  const g = gs.find((x) => (x.querySelector('.set-group-title') || {}).textContent === t);
  return g ? [...g.querySelectorAll('a.set-row:not(.set-elsewhere) .set-name')].map((e) => e.textContent) : [];
}, title);
const LOGOS = ["What's new", 'Updates', 'Metrics', 'Model improvement', 'Health', 'Backups'];   // 11 Dec: Tips' rows are on What's new   // Health: logos doctor's checks (4 Dec)   // Backups (13 Dec)   // Model improvement (15 Dec)
const logosOrder = await groupRows(page, 'Logos');
ok(JSON.stringify(logosOrder) === JSON.stringify(LOGOS), `the Logos group in order, for an admin (${logosOrder.join(', ')})`);
ok(await page.locator('.set-profile', { hasText: 'Gary' }).count() === 1, 'your name and initial at the top');
const look = await page.locator('.set-row', { hasText: 'Appearance' }).locator('.set-value').textContent();
ok(/^(Glass|HUD|Warm) · (Dark|Light|Auto)$/.test(look), `each row says what it is set to (Appearance: ${look})`);
// The You group's order (4 Dec, the household admin's): Who can see what under Quick commands, above Tips.
const YOU = ['Appearance', 'Layout', 'Notifications', 'Sign-in'];   // Who can see what: once, at the foot of Your account (9 Dec)
//   // Sign-in always, since the app lock (5 Dec)
// (regrouped 4 Dec: Connected, Voice and home and Help took the rest)
const youOrder = await page.$$eval('.set-index .set-group', (gs) => {
  const you = gs.find((g) => (g.querySelector('.set-group-title') || {}).textContent === 'You');
  return you ? [...you.querySelectorAll('a.set-row .set-name')].map((e) => e.textContent) : [];
});
ok(JSON.stringify(youOrder) === JSON.stringify(YOU), `the You group in order (${youOrder.join(', ')})`);
ok(await page.locator('.set-row', { hasText: 'Updates' }).locator('.set-value').textContent() === 'Up to date', 'Updates: up to date');
ok(await page.locator('.set-row.set-danger', { hasText: 'Sign out' }).count() === 1, 'Sign out at the end, in red');
ok(/^Logos abc1234 · .*\b2026\b/.test(await page.locator('.set-version').textContent()), 'and under it, which Logos this is (its date in the browser\'s own way)');
ok(await page.locator('.set-row.set-elsewhere[href="#/people"]').isVisible(), 'Household, Models and the Advisor are reachable from here on a phone');
const fits = await page.$$eval('.set-row, .set-profile', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth));
ok(fits, 'every row fits the screen');
await page.locator('.set-row', { hasText: 'Notifications' }).tap(); await page.waitForTimeout(1200);
ok(page.url().endsWith('#/settings/notifications'), 'a row opens its page');
ok((await page.locator('#screen-name').textContent()) === 'Notifications', 'the top bar names it');
ok(await page.locator('.settings-body h2.label', { hasText: /^Notifications$/ }).count() === 0, 'and no second title under it');
await page.locator('.topbar .topbar-back').tap(); await page.waitForTimeout(1200);
ok(page.url().endsWith('#/settings') && await page.locator('.set-index').count() === 1, 'the back arrow in the top bar goes back to the list');
await page.close();

// Desktop: the list beside the page; the sidebar already has People and Models.
page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings`); await page.waitForTimeout(2500);
ok(await page.locator('.settings-layout .set-row[aria-current="page"]', { hasText: 'Appearance' }).count() === 1, 'desktop opens on Appearance, marked in the list');
ok(await page.locator('.settings-body section[aria-label="Look"]').count() === 1, 'with its page beside the list');
ok(!(await page.locator('.settings-layout .set-row', { hasText: 'Models' }).isVisible()), 'People and Models only in the sidebar');
await page.locator('.set-row', { hasText: "What's new" }).click(); await page.waitForTimeout(1000);
ok(await page.getByRole('button', { name: 'Show the tips again' }).count() === 0 && await page.locator('.setup-again').count() === 0 && await page.locator('.settings-body h2', { hasText: 'After updates' }).count() === 0, "What's new is the changes and its one switch: no tips, no heading over the switch");
await page.evaluate(() => { location.hash = '#/settings/account'; }); await page.waitForTimeout(1000);
ok(await page.getByRole('button', { name: 'Show the tips again' }).count() === 1 && await page.locator('.setup-again').count() === 1, 'Your account holds the tips and Set up again');
await page.evaluate(() => { location.hash = '#/settings/tips'; }); await page.waitForTimeout(1000);
ok(await page.locator('.setup-again').count() === 1, 'the old Tips address lands there');
await page.evaluate(() => { location.hash = '#/settings/whatsnew'; }); await page.waitForTimeout(1000);
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings/chat`); await page.waitForTimeout(1500);
ok(await page.locator('.settings-body section[aria-label="Look"]').count() === 1, 'an old link (#/settings/chat) still lands on Appearance');
await page.screenshot({ path: `${OUT}/settings-desktop.png` });
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await page.close();

// A member, phone and desktop: the Logos group still shows, with What's new and Tips only.
for (const [tag, vp] of [['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true }], ['desktop', { viewport: { width: 1440, height: 900 } }]]) {
  const ctx = await browser.newContext(vp);
  const p = await ctx.newPage(); const e = []; p.on('pageerror', (x) => e.push(x.message));
  await p.route('**/api/v2/me', async (r) => {
    const me = await (await r.fetch()).json();
    me.role = 'member'; me.admin_capabilities = []; me.household_capabilities = {};
    r.fulfill({ json: me });
  });
  await p.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings`); await p.waitForTimeout(2500);
  const gs = await p.$$eval('.set-index .set-group-title', (els) => els.map((x) => x.textContent));
  ok(gs.includes('Logos') && !gs.includes('Help'), `member, ${tag}: a Logos group, no Help (${gs.join(', ')})`);
  const rows = await groupRows(p, 'Logos');
  ok(JSON.stringify(rows) === JSON.stringify(["What's new"]), `member, ${tag}: Logos holds What's new (${rows.join(', ')})`);
  await p.screenshot({ path: `${OUT}/settings-member-${tag}.png`, fullPage: tag === 'phone' });
  ok(e.length === 0, `member, ${tag}: no page errors ${e.join('|')}`);
  await ctx.close();
}
await browser.close();
