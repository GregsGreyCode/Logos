// F52 Energy budget (Greg, 29 Nov): Settings › Calendar turns it on with two questions and shows each rule with its
// switch and number; the Calendar screen shows a load strip under each week of the month (amber when over), a bar over
// the week, days kept free striped, what an event takes in the form with a warning before saving, who goes for a
// household event, and a one-tap fix for a phone event's guess. Phone (360 px) and desktop; five looks, light and dark.
// The fake answers as for Alex in a household with Sam. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const pad = (n) => String(n).padStart(2, '0');
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const add = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const monday = (d) => add(d, -((d.getDay() + 6) % 7));

const RULES = { week: { on: true, n: 3 }, row: { on: true, n: 2 }, evenings: { on: true, n: 2 }, weekend: { on: true, n: 1 },
  quiet: { on: true, n: 1 }, heavy: { on: true, n: 2 }, recovery: { on: false, n: 1 } };
const LIMITS = { week: [1, 14], row: [1, 7], evenings: [0, 5], weekend: [1, 2], quiet: [1, 4], heavy: [1, 4], recovery: [1, 3] };
function weeksOf(month) {               // "YYYY-MM": its weeks, this week over (4 of 3), the next full (3 of 3)
  const [y, m] = month.split('-').map(Number), first = new Date(y, m - 1, 1), last = new Date(y, m, 0);
  const thisWeek = iso(monday(new Date())), out = [];
  for (let w = monday(first); w <= last; w = add(w, 7)) {
    const k = iso(w), n = k === thisWeek ? 4 : k === iso(add(monday(new Date()), 7)) ? 3 : 1;
    out.push({ from: k, to: iso(add(w, 6)), outings: n, said: String(n), budget: 3, over: n > 3, full: n >= 3, days_out: [], free_evenings: 3, guessed: n > 1 ? 1 : 0, rest_days: [] });
  }
  return out;
}

async function setUp(page, state) {
  await page.route('**/api/v2/calendar?*', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    const t = d.today, sat = iso(add(monday(new Date(`${t}T12:00:00`)), 12));
    d.can_change = ['personal', 'household', 'other'];
    d.events = [...(d.events || []),
      { id: 'personal/book-club.ics', calendar: 'personal', title: 'Book club', start: `${t} 19:00`, end: `${t} 21:00`, energy: 'normal', energy_guessed: true },
      { id: 'personal/rest.ics', calendar: 'personal', title: 'Rest days', start: sat, end: iso(add(new Date(`${sat}T12:00:00`), 2)), all_day: true, energy: 'rest' }];
    r.fulfill({ json: d });
  });
  await page.route('**/api/v2/calendar/energy?*', (r) => {
    const month = new URL(r.request().url()).searchParams.get('month');
    r.fulfill({ json: state.on ? { on: true, weeks: weeksOf(month), months: [], over: ['4 this week, your budget is 3'], rules: { week: 3 } } : { on: false } });
  });
  await page.route('**/api/v2/calendar/energy/check', (r) => {
    const b = JSON.parse(r.request().postData() || '{}'); state.checks.push(b);
    r.fulfill({ json: b.energy === 'home' ? { warning: '', fine: true } : { warning: '3 days out in a row, Thu–Sat; 4 this week, your budget is 3', fine: false } });
  });
  for (const a of ['add', 'update']) {
    await page.route(`**/api/v2/calendar/${a}`, (r) => { state.sent.push([a, JSON.parse(r.request().postData() || '{}')]);
      r.fulfill({ json: { ok: true, energy_warning: '4 this week, your budget is 3' } }); });
  }
  await page.route('**/api/v2/me/energy', (r) => {
    if (r.request().method() === 'PUT') {
      const b = JSON.parse(r.request().postData() || '{}'); state.puts.push(b);
      if (b.settings) {
        if ('on' in b.settings) state.on = b.settings.on;
        for (const [k, v] of Object.entries(b.settings.rules || {})) state.rules[k] = { ...state.rules[k], ...v };
      }
    }
    r.fulfill({ json: { on: state.on, checkin: false, rules: state.rules, defaults: { on: false, checkin: false, rules: RULES }, limits: LIMITS,
      suggestion: state.suggest ? { rules: { week: { n: 2 } }, why: 'Last week felt too full' } : null,
      members: [{ key: 'alex', name: 'Alex' }, { key: 'sam', name: 'Sam' }], person: 'alex' } });
  });
}

for (const [n, vp, touch] of [['phone', { width: 360, height: 780 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const state = { on: false, rules: JSON.parse(JSON.stringify(RULES)), sent: [], puts: [], checks: [], suggest: false };
  await setUp(page, state);
  const tap = (loc) => (touch ? loc.tap() : loc.click());
  const wide = async () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

  // 1. Settings › Calendar: off, a clear Turn on card; two questions; then the rules.
  await page.goto(`${BASE}/#/settings/calendar`); await page.waitForLoadState('networkidle'); await page.waitForTimeout(600);
  ok(await page.isVisible('.en-intro .en-on'), `${n}: Settings › Calendar starts off, with a Turn on card`);
  await tap(page.locator('.en-intro .en-on')); await page.waitForTimeout(200);
  ok(await page.isVisible('.en-questions'), `${n}: Turn on asks two questions first`);
  await tap(page.locator('.en-questions .en-step[aria-label="Less"]').first()); await page.waitForTimeout(100);
  await tap(page.locator('.en-radio', { hasText: 'A quiet day after' })); await page.waitForTimeout(100);
  await page.screenshot({ path: `${OUT}/energy-${n}-questions.png` });     // (a full-page one redraws Settings on a desktop)
  await tap(page.locator('.en-questions .btn', { hasText: 'Start' })); await page.waitForTimeout(500);
  const p0 = state.puts.at(-1) || {};
  ok(p0.settings && p0.settings.on === true && p0.settings.rules.week.n === 2 && p0.settings.rules.recovery.on === true && p0.settings.rules.recovery.n === 1,
    `${n}: Start saves on, 2 outings a week and a quiet day after (${JSON.stringify(p0)})`);
  ok(await page.locator('.en-rule[data-rule]').count() === 7, `${n}: seven rules, each with its switch`);
  const steps = await page.locator('.en-rules .en-step').evaluateAll((els) => els.map((e) => [e.getBoundingClientRect().width, e.getBoundingClientRect().height]));
  ok(steps.length >= 10 && steps.every(([w, h]) => w >= 44 && h >= 44), `${n}: every − and + is at least 44 px (${steps.length})`);
  await tap(page.locator('.en-rule[data-rule="row"] .switch')); await page.waitForTimeout(300);
  ok(JSON.stringify(state.puts.at(-1)) === JSON.stringify({ settings: { rules: { row: { on: false } } } }), `${n}: a rule switches off on its own`);
  ok(await wide() <= 0, `${n}: Settings › Calendar fits the width`);
  await page.screenshot({ path: `${OUT}/energy-${n}-settings.png`, fullPage: true });
  state.suggest = true;
  await page.goto(`${BASE}/#/settings`); await page.goto(`${BASE}/#/settings/calendar`); await page.waitForTimeout(1000);
  ok(await page.isVisible('.en-suggest'), `${n}: an agent's suggestion waits for a yes`);
  await tap(page.locator('.en-suggest .btn', { hasText: 'Use these' })); await page.waitForTimeout(300);
  ok((state.puts.at(-1) || {}).suggestion === 'use', `${n}: Use these says yes to it`);
  state.suggest = false;

  // 2. The month: a strip under each week, amber where over; the rest day striped.
  await page.goto(`${BASE}/#/calendar/month/${iso(new Date())}`); await page.waitForTimeout(1500);
  const strips = await page.locator('.cal-day .en-strip').count();
  ok(strips >= 28 && strips % 7 === 0, `${n}: every day of the month carries its week's strip (${strips})`);
  const todayCell = page.locator(`.cal-day[data-day="${iso(new Date())}"]`);
  ok(await todayCell.locator('.en-strip.over').count() === 1, `${n}: this week's strip is amber: over`);
  ok(await page.locator('.cal-day.rest').count() >= 2, `${n}: the days kept free are striped`);
  const sunday = page.locator(`.cal-day[data-day="${iso(add(monday(new Date()), 6))}"] .en-strip[role="img"]`);
  ok(/4 of 3 outings, over your budget/.test(await sunday.getAttribute('aria-label') || ''), `${n}: the week's strip says its load in words`);
  ok(await wide() <= 0, `${n}: the month fits the width`);
  await page.screenshot({ path: `${OUT}/energy-${n}-month.png`, fullPage: false });

  // 3. The form: what it takes, the warning before saving, Big sent, the warning after.
  if (touch) { await tap(todayCell); await page.waitForTimeout(400); ok(/This week: 4 of 3 outings, over your budget/.test(await page.locator('.cal-day-popup').innerText()), `${n}: the day pop-up says the week's load`); await tap(page.locator('.cal-day-popup .cal-side-add')); }
  else { ok(/This week: 4 of 3 outings/.test(await page.locator('.cal-side').innerText()), `${n}: the day beside the month says the week's load`); await page.locator('.cal-side .cal-side-add').click(); }
  await page.waitForTimeout(400);
  const tags = await page.locator('.en-tag span').evaluateAll((els) => els.map((e) => [e.textContent, e.getBoundingClientRect().height]));
  ok(tags.map((t) => t[0]).join(',') === 'Not out,Light,Out,Big' && tags.every((t) => t[1] >= 44), `${n}: the form asks what it takes: ${tags.map((t) => t[0]).join(', ')}`);
  await page.fill('#cal-f-title', 'Party'); await page.fill('#cal-f-from', '20:00'); await page.locator('#cal-f-from').dispatchEvent('change');
  await page.waitForTimeout(700);
  ok(await page.isVisible('.en-warn') && /Heads up: 3 days out in a row, Thu–Sat/.test(await page.locator('.en-warn').innerText()), `${n}: a warning shows before saving`);
  await page.screenshot({ path: `${OUT}/energy-${n}-form.png`, fullPage: false });
  await tap(page.locator('.en-tag', { hasText: 'Not out' })); await page.waitForTimeout(700);
  ok(await page.locator('.en-warn').isHidden(), `${n}: not out of the house: no warning`);
  await tap(page.locator('.en-tag', { hasText: 'Big' })); await page.waitForTimeout(600);
  ok(state.checks.at(-1).energy === 'heavy', `${n}: the check follows what it takes`);
  await page.selectOption('#cal-f-cal', 'household'); await page.waitForTimeout(300);
  ok(await page.isVisible('.en-who') && (await page.locator('.en-who-one').count()) === 2, `${n}: a household event asks who goes`);
  await tap(page.locator('.en-who-one', { hasText: 'Sam' })); await page.waitForTimeout(100);
  await page.locator('.cal-form button[type=submit]').click(); await page.waitForTimeout(600);
  const [a1, p1] = state.sent.at(-1) || [];
  ok(a1 === 'add' && p1.energy === 'heavy' && JSON.stringify(p1.who) === '["alex"]', `${n}: saved as big, Alex going (${JSON.stringify(p1)})`);
  ok(/Heads up: 4 this week, your budget is 3/.test(await page.locator('.cal-note').innerText()), `${n}: the warning is said after saving too`);

  // 4. A phone event's guess: one tap says what it really is.
  await page.goto(`${BASE}/#/calendar/day/${iso(new Date())}`); await page.waitForTimeout(1200);
  await tap(page.locator('.cal-event', { hasText: 'Book club' }).first()); await page.waitForTimeout(400);
  ok(/An outing \(a guess\)/.test(await page.locator('.cal-panel .cal-facts').innerText()), `${n}: a phone event's energy shows as a guess`);
  await tap(page.locator('.en-fix .btn', { hasText: 'Light' })); await page.waitForTimeout(500);
  ok(JSON.stringify(state.sent.at(-1)) === JSON.stringify(['update', { id: 'personal/book-club.ics', energy: 'light' }]), `${n}: one tap fixes it`);

  // 5. The week: a bar over it.
  await page.goto(`${BASE}/#/calendar/week/${iso(new Date())}`); await page.waitForTimeout(1200);
  ok(/Over: 4 of 3 outings/.test(await page.locator('.en-bar.wide').innerText()), `${n}: the week has its bar, amber: over`);
  ok(await wide() <= 0, `${n}: the week fits the width`);
  await page.screenshot({ path: `${OUT}/energy-${n}-week.png`, fullPage: false });

  // 6. Five looks, light and dark: the over strip stands out from the track, the form's warning reads.
  if (!touch) {
    await page.goto(`${BASE}/#/calendar/month/${iso(new Date())}`); await page.waitForTimeout(1200);
    for (const look of ['glass', 'hud', 'warm', 'paper', 'pop']) for (const theme of look === 'hud' ? ['dark'] : ['light', 'dark']) {
      await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.theme = t; d.dataset.mode = t; }, [look, theme]);
      await page.waitForTimeout(150);
      const c = await page.evaluate(() => { const f = document.querySelector('.en-strip.over .en-strip-fill'), t = document.querySelector('.en-strip:not(.over) .en-strip-fill');
        return [getComputedStyle(f).backgroundColor, t ? getComputedStyle(t).backgroundColor : '']; });
      ok(c[0] && c[0] !== c[1] && c[0] !== 'rgba(0, 0, 0, 0)', `${look} ${theme}: an over week is a colour of its own (${c[0]})`);
      if (look === 'pop' || look === 'glass') await page.screenshot({ path: `${OUT}/energy-desktop-month-${look}-${theme}.png` });
    }
  }
  ok(errs.length === 0, `${n}: no page errors ${errs.slice(0, 2).join('; ')}`);
  await ctx.close();
}
await browser.close();
