// Settings › Email, "Dates from email", when whoever manages Logos turned it off for the agent in Settings › Permissions
// (4 Dec): the lower of the two wins, so the switch stays as the person left it and a line beside it says where it was
// turned off. Without that, no line.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const MAIL = (lowered) => ({ agent: 'greg', outlook_ready: true, is_admin: false, signin: null,
  mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'someone@mail.example', exclude: [], health: { synced: new Date().toISOString(), error: null } }],
  calendar: { agent: 'greg', person: 'greg', value: true, default: false, locked: null, pending: false, lowered, apply: { state: 'idle' } } });

for (const [n, mob] of [['desktop', false], ['phone', true]]) {
  for (const lowered of [true, false]) {
    const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
    const page = await ctx.newPage();
    const errs = [];
    page.on('pageerror', (e) => errs.push(e.message));
    await page.route('**/api/v2/mail', (r) => r.fulfill({ json: MAIL(lowered) }));
    await page.goto(`${BASE}/#/settings/email`);
    await page.waitForSelector('.mail-calendar-group', { timeout: 10000 }).catch(() => {});
    await page.waitForTimeout(500);
    const note = (await page.locator('.mail-cal-note').innerText().catch(() => '')).trim();
    const on = await page.locator('#mail-calendar').isChecked().catch(() => null);
    if (lowered) {
      ok(/Turned off in Settings › Permissions/.test(note) && on === true, `${n}: the switch stays on and the line says it is turned off in Settings › Permissions ("${note.slice(0, 60)}")`);
      ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing sideways`);
      await page.locator('.mail-calendar-group').scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${OUT}/${mob ? '' : 'desk/'}email-dates-lowered${mob ? '-phone' : ''}.png` });
    } else ok(note === '' && on === true, `${n}: not lowered: no line ("${note}")`);
    ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
    await ctx.close();
  }
}
await browser.close();
