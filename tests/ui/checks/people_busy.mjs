// People: a slow action shows it is under way (13 Dec, fresh install: inviting someone took seconds with no sign).
// The sheet's Invite and a person's page buttons turn busy (aria-busy, a spinner before the words) and wait; then go back.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const slow = (r) => setTimeout(() => r.fallback().catch(() => {}), 1500);
const spinner = (loc) => loc.evaluate((b) => getComputedStyle(b, '::before').content !== 'none' && getComputedStyle(b, '::before').animationName);

// 1. Add a person: Invite turns busy while the server makes them.
await page.route('**/api/v2/people', (r) => (r.request().method() === 'POST' ? slow(r) : r.fallback()));
await page.goto(`${BASE}/#/people`); await page.waitForTimeout(2000);
await page.locator('.people-add-btn').tap(); await page.waitForTimeout(400);
const form = page.locator('.people-add').first();
await form.locator('#np-name').fill('Ella Martin');
const invite = form.getByRole('button', { name: 'Invite' });
await invite.tap(); await page.waitForTimeout(300);
ok(await invite.getAttribute('aria-busy') === 'true' && await invite.isDisabled(), 'Invite: busy and disabled while they are added');
ok(await spinner(invite) === 'upd-spin', 'Invite: with the spinner Updates uses');
await page.screenshot({ path: `${OUT}/people-busy-invite-phone.png` });
await page.waitForTimeout(2000);
ok(await page.locator('.people-form').count() === 0 && /is invited/.test(await page.locator('.people-made').textContent()), 'then the sheet closes with the link');

// 2. A person's page: Make a new link turns busy, the section's other button waits, then both come back.
await page.route('**/api/v2/people/cleo/invite', (r) => slow(r));
await page.goto(`${BASE}/#/people/cleo`); await page.waitForTimeout(1500);
const sec = page.locator('section[aria-label="Invitation"]');
const renew = sec.getByRole('button', { name: 'Make a new link' });
await renew.tap(); await page.waitForTimeout(300);
ok(await renew.getAttribute('aria-busy') === 'true' && await renew.isDisabled(), 'person: the pressed button is busy');
ok(await sec.getByRole('button', { name: 'Cancel the invitation' }).isDisabled(), 'person: the section\'s other button waits');
ok(await spinner(renew) === 'upd-spin', 'person: with the same spinner');
await page.screenshot({ path: `${OUT}/people-busy-person-phone.png` });
await page.waitForTimeout(2200);
ok(await page.locator('[aria-busy="true"]').count() === 0, 'person: nothing left busy after');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
