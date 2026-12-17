// Settings › Email, when whoever manages Logos lowered the agent in Settings › Permissions (4 Dec; the household admin: "whatever's more
// clear"): a person's own switch that is overruled shows OFF and greyed, with a line under it saying where it was turned
// off; the line is tied to the switch for a screen reader, and what the person chose is kept (it shows again once it is
// turned back on there). "Calendar events from email" and "Let it save drafts" both; not lowered: as the person left them, no line.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const MAIL = (lowered) => ({ agent: 'gary', outlook_ready: true, is_admin: false, signin: null, drafts_lowered: lowered,
  mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'someone@mail.example', exclude: [], drafts: true, can_draft: true, drafts_state: 'on',
    health: { synced: new Date().toISOString(), error: null } }],
  calendar: { agent: 'gary', person: 'gary', value: true, default: false, locked: null, pending: false, lowered, apply: { state: 'idle' } } });
// What a switch shows: checked, disabled, greyed, and the line it is described by.
const seen = (page, id) => page.evaluate((id) => {
  const el = document.getElementById(id); if (!el) return null;
  const sw = el.closest('.switch'), row = el.closest('.st-row');
  const note = row && row.querySelector(':scope > .st-overruled');
  const shown = !!note && !note.hidden && note.getBoundingClientRect().height > 0;
  return { on: el.checked, disabled: el.disabled, grey: !!sw && sw.classList.contains('overruled') && parseFloat(getComputedStyle(sw).opacity) < 0.6,
    note: shown ? note.textContent.trim() : '', tied: shown && (el.getAttribute('aria-describedby') || '').split(/\s+/).includes(note.id),
    inRow: shown && note.getBoundingClientRect().left >= row.getBoundingClientRect().left - 1 && note.getBoundingClientRect().right <= row.getBoundingClientRect().right + 1 };
}, id);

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
    for (const [id, what] of [['mail-calendar', 'Calendar events from email'], ['mail-drafts-aaaa0001', 'Save drafts']]) {
      // The drafts switch is in its mailbox's sheet.
      if (id !== 'mail-calendar') { await page.locator('.mail-card[data-box="aaaa0001"] .st-open').click(); await page.waitForSelector(`#${id}`, { state: 'attached', timeout: 5000 }).catch(() => {}); }
      const r = await seen(page, id);
      if (lowered) {
        ok(r && r.on === false && r.disabled && r.grey, `${n}: ${what}: the switch shows off and greyed (${JSON.stringify(r && { on: r.on, disabled: r.disabled, grey: r.grey })})`);
        ok(r && /Turned off in Settings › Permissions/.test(r.note) && /choice is kept/.test(r.note) && r.inRow, `${n}: ${what}: the line under it says where it was turned off ("${r && r.note.slice(0, 60)}")`);
        ok(r && r.tied, `${n}: ${what}: the line is tied to the switch for a screen reader`);
      } else ok(r && r.on === true && !r.disabled && !r.grey && r.note === '', `${n}: ${what}: not lowered: as the person left it, no line (${JSON.stringify(r)})`);
    }
    if (lowered) {
      // A tap changes nothing and sends nothing.
      let sent = 0; page.on('request', (q) => { if (q.method() !== 'GET' && /\/api\/v2\//.test(q.url())) sent += 1; });
      await page.locator('#mail-calendar').click({ force: true }).catch(() => {});
      await page.waitForTimeout(300);
      ok(sent === 0 && await page.locator('#mail-calendar').isChecked() === false, `${n}: a tap on the greyed switch changes nothing`);
      ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing sideways`);
      await page.locator('.mail-calendar-group').scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${OUT}/${mob ? '' : 'desk/'}email-dates-lowered${mob ? '-phone' : ''}.png` });
    }
    ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
    await ctx.close();
  }
}
await browser.close();
