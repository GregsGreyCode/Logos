// Settings › Quick commands, when Settings › Permissions turned quick commands off for every agent of the household
// that has the lights (4 Dec): the household's own switch shows OFF and greyed, with a line under it saying where it
// was turned off, tied to the switch; what was chosen is kept. Not overruled: as it was left, no line. Phone and desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [n, mob] of [['desktop', false], ['phone', true]]) {
  for (const lowered of [true, false]) {
    const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
    const page = await ctx.newPage();
    const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.route(/\/api\/v2\/quick-commands(\?.*)?$/, async (route) => {
      if (route.request().method() !== 'GET') return route.continue();
      const r = await route.fetch(); const d = await r.json();
      await route.fulfill({ response: r, json: { ...d, enabled: true, house: true, lowered } });
    });
    await page.goto(`${BASE}/#/settings/quick`); await page.waitForSelector('#qc-on', { timeout: 10000 }).catch(() => {});
    await page.waitForTimeout(900);
    const r = await page.evaluate(() => {
      const el = document.getElementById('qc-on'); if (!el) return null;
      const sw = el.closest('.switch'), row = el.closest('.st-row');
      const note = row && row.querySelector(':scope > .st-overruled');
      const shown = !!note && !note.hidden && note.getBoundingClientRect().height > 0;
      return { on: el.checked, disabled: el.disabled, grey: !!sw && sw.classList.contains('overruled'), note: shown ? note.textContent.trim() : '',
        tied: shown && (el.getAttribute('aria-describedby') || '').split(/\s+/).includes(note.id) };
    });
    if (lowered) {
      ok(r && r.on === false && r.disabled && r.grey, `${n}: the switch shows off and greyed (${JSON.stringify(r && { on: r.on, disabled: r.disabled, grey: r.grey })})`);
      ok(r && /Turned off in Settings › Permissions/.test(r.note) && /kept/.test(r.note) && r.tied, `${n}: the line under it says where, tied to the switch ("${r && r.note.slice(0, 60)}")`);
      ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing sideways`);
      await page.screenshot({ path: `${OUT}/${mob ? '' : 'desk/'}quick-commands-overruled${mob ? '-phone' : ''}.png` });
    } else ok(r && r.on === true && !r.disabled && !r.grey && r.note === '', `${n}: not overruled: on as it was left, no line (${JSON.stringify(r)})`);
    ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
    await ctx.close();
  }
}
await browser.close();
