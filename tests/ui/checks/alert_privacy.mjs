// Settings › Notifications › What an alert shows (Greg, 23 Nov): who wrote it, or nothing. Privacy: the line in view always says
// what the lock screen shows for the choice made (2 Dec); on a phone the choice opens a sheet.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const puts = []; page.on('request', (r) => { if (r.method() === 'PUT' && r.url().includes('/me/prefs')) puts.push(r.postData()); });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings/notifications`); await page.waitForTimeout(2000);
// 3 Dec: one row in the "This phone" group, not its own section.
const sec = page.locator('.notify-privacy');
ok(await sec.isVisible() && /What an alert shows/.test(await sec.innerText()), 'Phone alerts has "What an alert shows"');
ok(await sec.locator('.st-pick').getAttribute('data-value') === 'who' && /who wrote/.test(await sec.locator('.st-short').innerText()), 'who wrote it, by default, and the lock screen line says so');
await sec.locator('.st-pick').tap(); await page.waitForTimeout(300);
await page.locator('.pick-panel .st-option', { hasText: 'Nothing' }).tap(); await page.waitForTimeout(400);
ok(puts.some((p) => p === '{"alerts":"private"}'), `choosing Nothing saves it with your login (${puts.at(-1)})`);
ok(/only “Logos · New message”/.test(await sec.locator('.st-short').innerText()), 'and the line in view says what the lock screen shows now');
await sec.locator('.st-info').tap(); await page.waitForTimeout(200);
ok((await sec.innerText()).includes('no name or group'), 'its ⓘ says what each choice means');
await sec.screenshot({ path: process.argv[2] + '/alert-privacy.png' });
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
