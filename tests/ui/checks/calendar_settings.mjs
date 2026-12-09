// The calendar's own settings (9 Dec: "choose whether the energy bar was above the set week or below ... they really
// should be able to do it just from the calendar page itself"). A gear beside Add opens them: where each week's
// energy bar sits on the month (below, above, hidden), the budget's main numbers and the Monday check-in, and the way
// to all the energy settings. With the budget off: one row that leads to turning it on.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const pad = (n) => String(n).padStart(2, '0');
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const add = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const monday = (d) => add(d, -((d.getDay() + 6) % 7));
function weeksOf(month) {
  const [y, m] = month.split('-').map(Number), first = new Date(y, m - 1, 1), last = new Date(y, m, 0), out = [];
  for (let w = monday(first); w <= last; w = add(w, 7)) out.push({ from: iso(w), to: iso(add(w, 6)), outings: 2, said: '2', budget: 3, over: false, full: false, days_out: [], free_evenings: 3, guessed: 0, rest_days: [] });
  return out;
}
for (const [label, opts] of [['desktop', { viewport: { width: 1280, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const state = { on: true, puts: [], prefs: [], settings: { on: true, checkin: true, rules: { week: { on: true, n: 3 }, row: { on: true, n: 2 }, recovery: { on: false, n: 1 } },
    limits: { week: [1, 14], row: [1, 7], recovery: [1, 3] }, weights: {}, defaults: { rules: {}, weights: {} }, members: [] } };
  const one = (month) => (state.on ? { on: true, weeks: weeksOf(month), months: [], over: [], rules: { week: 3 } } : { on: false });
  const next = (m) => { const [y, mm] = m.split('-').map(Number); const d = new Date(y, mm, 1); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`; };
  await page.route('**/api/v2/calendar/energy?*', (r) => {
    const q = new URL(r.request().url()).searchParams;
    if (q.get('from')) { const by = {}; for (let m = q.get('from'); m <= q.get('to'); m = next(m)) by[m] = one(m); return r.fulfill({ json: { by_month: by } }); }
    r.fulfill({ json: one(q.get('month')) });
  });
  await page.route('**/api/v2/me/energy', (r) => {
    if (r.request().method() === 'PUT') { const b = JSON.parse(r.request().postData()); state.puts.push(b);
      for (const [k, v] of Object.entries((b.settings || {}).rules || {})) state.settings.rules[k] = { ...state.settings.rules[k], ...v };
      if ('checkin' in (b.settings || {})) state.settings.checkin = b.settings.checkin; }
    r.fulfill({ json: { ...state.settings, on: state.on } });
  });
  page.on('request', (q) => { if (q.method() === 'PUT' && /\/api\/v2\/me\/prefs|\/prefs$/.test(q.url())) { try { state.prefs.push(JSON.parse(q.postData())); } catch (e) { /* not json */ } } });
  await page.goto(BASE + '#/calendar'); await page.waitForSelector('.cal-day .en-strip');
  const where = () => page.locator('.cal-day .en-strip').first().evaluate((s) => { const c = s.parentElement.getBoundingClientRect(), r = s.getBoundingClientRect(); return Math.abs(r.bottom - c.bottom) < 3 ? 'below' : Math.abs(r.top - c.top) < 3 ? 'above' : 'other'; });
  ok(await where() === 'below', `${label}: the bar is below the week to begin with`);
  const gear = page.locator('.cal-set:visible, .cal-set-phone:visible');
  ok(await gear.count() === 1, `${label}: a settings gear on the calendar`);
  await press(gear);
  await page.waitForSelector('.cal-settings .cal-set-bar');
  ok(await page.locator('.cal-settings [data-rule]').count() === 3 && await page.locator('#cal-set-checkin').count() === 1 && /All energy settings/.test(await page.locator('.cal-settings').textContent()),
    `${label}: its sheet: the bar, three rules, the check-in, and the way to all of them`);
  const pick = async (id, value) => {
    if (await page.locator(`select#${id}`).count()) return page.locator(`#${id}`).selectOption(value);
    await press(page.locator(`#${id}-pick`)); await press(page.locator(`input[name="${id}-sheet"][value="${value}"]`).locator('xpath=..'));
    await page.waitForTimeout(300);
  };
  await pick('cal-set-bar', 'above');
  await page.waitForFunction(() => document.querySelector('.cal-day .en-strip.above'));
  ok(await where() === 'above', `${label}: "Above the week" moves the bar at once, behind the sheet`);
  await pick('cal-set-week', '5');
  await page.waitForFunction(() => /Outings a week: 5 a week/.test((document.querySelector('.cal-set-said') || {}).textContent || ''));
  ok(state.puts.length === 1 && state.puts[0].settings.rules.week.n === 5, `${label}: outings a week is changed from here (${JSON.stringify(state.puts[0])})`);
  await page.screenshot({ path: `${OUT}/calendar-settings-${label}.png` });
  await pick('cal-set-bar', 'off');
  await page.waitForFunction(() => !document.querySelector('.cal-day .en-strip'));
  ok(true, `${label}: "Hidden" takes the bar off the month`);
  ok(state.prefs.some((x) => x.energy_bar === 'above') && state.prefs.some((x) => x.energy_bar === 'off'), `${label}: the choice is kept with your login (${JSON.stringify(state.prefs)})`);
  await page.keyboard.press('Escape');
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  // The budget off: one row.
  state.on = false;
  await page.reload(); await page.waitForSelector('.cal-day'); await page.waitForTimeout(800);
  await press(gear); await page.waitForSelector('.cal-settings');
  ok(/Energy budget/.test(await page.locator('.cal-settings').textContent()) && await page.locator('.cal-set-bar').count() === 0, `${label}: with the budget off, one row that leads to it`);
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
