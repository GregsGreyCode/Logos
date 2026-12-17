// F52 Energy budget (29 Nov): Settings › Energy budget turns it on with two questions and shows each rule with its
// switch and number; the Calendar screen shows a load strip under each week of the month (amber when over; kept six
// months either side, so paging draws them at once: 2 Dec), the week's load in a day's card, days kept free striped, what kind of plan an event is in the form with a warning before saving, (no who goes since 2 Dec) for a
// household event, and a one-tap fix for a phone event's guess. Phone (360 px) and desktop; five looks, light and dark.
// The fake answers as for Alex in a household with Sam. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
// Narrow the new looks with ONLY_LOOKS=blueprint,clay (the old five always run).
const ONLY = process.env.ONLY_LOOKS ? process.env.ONLY_LOOKS.split(',') : null;
const keepLook = (l) => !ONLY || ['glass', 'hud', 'warm', 'paper', 'pop'].includes(l) || ONLY.includes(l);
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const pad = (n) => String(n).padStart(2, '0');
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const add = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const monday = (d) => add(d, -((d.getDay() + 6) % 7));

const RULES = { week: { on: true, n: 3 }, row: { on: true, n: 2 }, evenings: { on: true, n: 2 }, weekend: { on: true, n: 1 },
  quiet: { on: true, n: 1 }, heavy: { on: true, n: 2 }, recovery: { on: false, n: 1 }, long: { on: true, n: 4 } };
const LIMITS = { week: [1, 14], row: [1, 7], evenings: [0, 5], weekend: [1, 2], quiet: [1, 4], heavy: [1, 4], recovery: [1, 3], long: [2, 10] };
const WEIGHTS = { friends_out: 'normal', friends_home: 'normal', date: 'light', call: 'normal', work: 'normal', errand: 'none', big: 'heavy' };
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
  const one = (month) => (state.on ? { on: true, weeks: weeksOf(month), months: [], over: ['4 this week, your budget is 3'], rules: { week: 3 } } : { on: false });
  const next = (m) => { const [y, mm] = m.split('-').map(Number); const d = new Date(y, mm, 1); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`; };
  await page.route('**/api/v2/calendar/energy?*', (r) => {
    const q = new URL(r.request().url()).searchParams;
    if (q.get('from')) {                    // the months either side, in one request: { by_month }
      const by = {};
      for (let m = q.get('from'); m <= q.get('to'); m = next(m)) by[m] = one(m);
      return r.fulfill({ json: { by_month: by } });
    }
    r.fulfill({ json: one(q.get('month')) });
  });
  await page.route('**/api/v2/calendar/energy/check', (r) => {
    const b = JSON.parse(r.request().postData() || '{}'); state.checks.push(b);
    r.fulfill({ json: b.energy === 'errand' ? { warning: '', fine: true } : { warning: '3 days out in a row, Thu–Sat; 4 this week, your budget is 3', fine: false } });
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
        Object.assign(state.weights, b.settings.weights || {});
      }
    }
    r.fulfill({ json: { on: state.on, checkin: false, rules: state.rules, weights: state.weights, defaults: { on: false, checkin: false, rules: RULES, weights: WEIGHTS }, limits: LIMITS,
      suggestion: state.suggest ? { rules: { week: { n: 2 } }, why: 'Last week felt too full' } : null,
      members: [{ key: 'alex', name: 'Alex' }, { key: 'sam', name: 'Sam' }], person: 'alex' } });
  });
}

for (const [n, vp, touch] of [['phone', { width: 360, height: 780 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const state = { on: false, rules: JSON.parse(JSON.stringify(RULES)), weights: { ...WEIGHTS }, sent: [], puts: [], checks: [], suggest: false };
  await setUp(page, state);
  const tap = (loc) => (touch ? loc.tap() : loc.click());
  const wide = async () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

  // A choice (setting.js): a dropdown on a desktop (#id), the value that opens a sheet of options on a phone (#id-pick).
  const pick = async (id, value) => {
    if (!touch) { await page.selectOption(`#${id}`, value); return; }
    await tap(page.locator(`#${id}-pick`)); await page.waitForTimeout(250);
    await tap(page.locator('.ask-layer .st-option').filter({ has: page.locator(`input[value="${value}"]`) }));
    await page.locator('.ask-layer').waitFor({ state: 'detached', timeout: 2000 }).catch(() => {});
    await page.waitForTimeout(100);
  };
  const valueOf = async (id) => (touch ? page.getAttribute(`#${id}-pick`, 'data-value') : page.inputValue(`#${id}`));

  // 1. Settings › Energy budget (3 Dec: one row shape): off, one row with Turn on; two questions; then the rules.
  await page.goto(`${BASE}/#/settings/calendar`); await page.waitForLoadState('networkidle'); await page.waitForTimeout(600);
  ok(await page.isVisible('.en-intro .en-on'), `${n}: Settings › Energy budget starts off, with a Turn on row`);
  await tap(page.locator('.en-intro .en-on')); await page.waitForTimeout(200);
  ok(await page.isVisible('.en-questions'), `${n}: Turn on asks two questions first`);
  await pick('en-q-week', '2');
  await pick('en-q-after', '1');
  await page.screenshot({ path: `${OUT}/energy-${n}-questions.png` });     // (a full-page one redraws Settings on a desktop)
  await tap(page.locator('.en-questions .st-btn', { hasText: 'Start' })); await page.waitForTimeout(500);
  const p0 = state.puts.at(-1) || {};
  ok(p0.settings && p0.settings.on === true && p0.settings.rules.week.n === 2 && p0.settings.rules.recovery.on === true && p0.settings.rules.recovery.n === 1,
    `${n}: Start saves on, 2 outings a week and a quiet day after (${JSON.stringify(p0)})`);
  ok(await page.locator('.en-rule[data-rule]').count() === 8, `${n}: eight rules, each a row with its value`);
  ok(await valueOf('en-week') === '2' && await valueOf('en-recovery') === '1', `${n}: each rule shows its number`);
  // 2 Dec: what each kind of plan costs is each person's own.
  ok(await page.locator('.en-weight').count() === 7 && await valueOf('en-w-errand') === 'none', `${n}: seven kinds of plan, an errand costs nothing`);
  await pick('en-w-call', 'light'); await page.waitForTimeout(300);
  ok(JSON.stringify(state.puts.at(-1)) === JSON.stringify({ settings: { weights: { call: 'light' } } }), `${n}: a call made light is saved as theirs`);
  if (touch) {
    const sizes = await page.locator('.en-rules .st-pick').evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().height)));
    ok(sizes.length === 8 && sizes.every((x) => x >= 44), `${n}: every rule's value is at least 44 px tall to tap (${sizes.join(', ')})`);
  }
  await pick('en-row', 'off'); await page.waitForTimeout(300);
  ok(JSON.stringify(state.puts.at(-1)) === JSON.stringify({ settings: { rules: { row: { on: false } } } }), `${n}: a rule switches off on its own`);
  await pick('en-row', '3'); await page.waitForTimeout(300);
  ok(JSON.stringify(state.puts.at(-1)) === JSON.stringify({ settings: { rules: { row: { on: true, n: 3 } } } }), `${n}: a number for a rule that is off turns it on`);
  await pick('en-week', '4'); await page.waitForTimeout(300);
  ok(JSON.stringify(state.puts.at(-1)) === JSON.stringify({ settings: { rules: { week: { n: 4 } } } }), `${n}: a new number is saved alone`);
  ok(await page.locator('.settings-body .en-step, .settings-body .en-radio').count() === 0, `${n}: no − and + or pills left in Settings`);
  ok(await wide() <= 0, `${n}: Settings › Energy budget fits the width`);
  await page.screenshot({ path: `${OUT}/energy-${n}-settings.png`, fullPage: true });
  state.suggest = true;
  await page.goto(`${BASE}/#/settings`); await page.goto(`${BASE}/#/settings/calendar`); await page.waitForTimeout(1000);
  ok(await page.isVisible('.en-suggest'), `${n}: an agent's suggestion waits for a yes`);
  await tap(page.locator('.en-suggest .st-btn', { hasText: 'Use these' })); await page.waitForTimeout(300);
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
  await tap(todayCell.locator('.cal-num')); await page.waitForTimeout(400);
  ok(/This week: 4 of 3 outings, over your budget/.test(await page.locator('.cal-day-popup').innerText()), `${n}: the day's card says the week's load`);
  await tap(page.locator('.cal-day-popup .cal-card-add'));
  await page.waitForTimeout(400);
  const tags = await page.locator('.en-tag span').evaluateAll((els) => els.map((e) => [e.textContent, e.getBoundingClientRect().height]));
  ok(tags.map((t) => t[0]).join(',') === 'Friends, out,Friends at ours,A date,A call,Work,Errand,Big day' && tags.every((t) => t[1] >= 44), `${n}: the form asks what kind of plan: ${tags.map((t) => t[0]).join(', ')}`);
  ok(/What kind of plan\?/.test(await page.locator('.en-form').innerText()), `${n}: it asks "What kind of plan?"`);
  await page.fill('#cal-f-title', 'Party'); await page.fill('#cal-f-from', '20:00'); await page.locator('#cal-f-from').dispatchEvent('change');
  await page.waitForTimeout(700);
  ok(await page.isVisible('.en-warn') && /Heads up: 3 days out in a row, Thu–Sat/.test(await page.locator('.en-warn').innerText()), `${n}: a warning shows before saving`);
  await page.screenshot({ path: `${OUT}/energy-${n}-form.png`, fullPage: false });
  await tap(page.locator('.en-tag', { hasText: 'Errand' })); await page.waitForTimeout(700);
  ok(await page.locator('.en-warn').isHidden(), `${n}: an errand: no warning`);
  await tap(page.locator('.en-tag', { hasText: 'Big day' })); await page.waitForTimeout(600);
  ok(state.checks.at(-1).energy === 'big' && !('who' in state.checks.at(-1)), `${n}: the check follows the kind, no "who"`);
  await page.selectOption('#cal-f-cal', 'other'); await page.waitForTimeout(300);
  ok(!(await page.isVisible('.en-form')), `${n}: Other: no "What kind of plan?" (2 Dec: it never counts)`);
  await page.selectOption('#cal-f-cal', 'household'); await page.waitForTimeout(300);
  ok(await page.locator('.en-who').count() === 0, `${n}: no "who goes": Household is everyone in it (2 Dec)`);
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(600);
  const [a1, p1] = state.sent.at(-1) || [];
  ok(a1 === 'add' && p1.energy === 'big' && !('who' in p1), `${n}: saved as a big day, no "who" (${JSON.stringify(p1)})`);
  ok(/Heads up: 4 this week, your budget is 3/.test(await page.locator('.cal-note').innerText()), `${n}: the warning is said after saving too`);

  // 3b. Keep days free from a day's card (2 Dec; from the + screen: 2 Dec): the form's third kind, days
  // only, in your own calendar.
  const rests = [];
  await page.route('**/api/v2/calendar/energy/rest', (r) => { rests.push(JSON.parse(r.request().postData() || '{}')); r.fulfill({ json: { kept_free: {} } }); });
  await tap(todayCell.locator('.cal-num')); await page.waitForTimeout(400);
  await tap(page.locator('.cal-day-popup .cal-card-free'));
  await page.waitForTimeout(300);
  ok(await page.locator('.cal-kind-btn[data-kind=rest].on').count() === 1, `${n}: the card's Keep free opens the form on Keep free`);
  ok(/Keep days free/.test(await page.locator('.cal-panel h2').last().innerText()) && !(await page.isVisible('#cal-f-from'))
    && !(await page.isVisible('#cal-f-cal')) && !(await page.isVisible('#cal-f-where')) && !(await page.isVisible('.en-form'))
    && await page.isVisible('#cal-f-enddate'), `${n}: Keep free: its first and last day only`);
  const d0 = await page.inputValue('#cal-f-date');
  await page.fill('#cal-f-enddate', iso(add(new Date(d0 + 'T12:00'), 1)));
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(500);
  ok(rests.length === 1 && rests[0].start === d0 && rests[0].end > d0, `${n}: sent as days kept free (${JSON.stringify(rests[0])})`);
  ok(/Kept free/.test(await page.locator('.cal-note').innerText()), `${n}: and said`);

  // 4. A phone event's guess: one tap says what it really is.
  await page.goto(`${BASE}/#/calendar/day/${iso(new Date())}`); await page.waitForTimeout(1200);
  await tap(page.locator('.cal-day-popup .cal-event', { hasText: 'Book club' }).first()); await page.waitForTimeout(400);
  ok(/An outing \(a guess\)/.test(await page.locator('.cal-panel .cal-facts').innerText()), `${n}: a phone event's energy shows as a guess`);
  await tap(page.locator('.en-fix .btn', { hasText: 'Friends, out' })); await page.waitForTimeout(500);
  ok(JSON.stringify(state.sent.at(-1)) === JSON.stringify(['update', { id: 'personal/book-club.ics', energy: 'friends_out' }]), `${n}: one tap fixes it`);

  // 5. Kept six months either side (2 Dec): once the Calendar has settled, the next month and the one six back
  // show their strips at once, with no request for their events or their load and no placeholder.
  const asked = [];
  const onReq = (r) => { const u = new URL(r.url()); if (u.pathname === '/api/v2/calendar' || u.pathname === '/api/v2/calendar/energy') asked.push(u); };
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(300);
  await page.goto(`${BASE}/#/calendar/month/${iso(new Date())}`); await page.waitForTimeout(2500);
  page.on('request', onReq);
  const ym = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
  const forMonth = (m) => asked.filter((u) => { const q = u.searchParams;
    if (u.pathname.endsWith('/energy')) return q.get('month') === m || (q.get('from') && q.get('from') <= m && m <= q.get('to'));
    return q.get('start') <= `${m}-15` && `${m}-15` <= q.get('end'); });
  const atOnce = () => page.evaluate(() => ({ strips: document.querySelectorAll('.cal-month .cal-day .en-strip').length, wait: !!document.querySelector('.cal-wait'),
    title: document.querySelector('.cal-title').textContent }));
  const now0 = new Date(), m1 = new Date(now0.getFullYear(), now0.getMonth() + 1, 1), m6 = new Date(now0.getFullYear(), now0.getMonth() - 6, 1);
  await tap(page.locator('.cal-nav .cal-step[data-step="1"]'));
  const s1 = await atOnce();
  await page.waitForTimeout(400);
  ok(s1.strips >= 28 && !s1.wait && forMonth(ym(m1)).length === 0, `${n}: the next month (${s1.title}) draws with its strips at once, nothing asked for it (${s1.strips}; ${forMonth(ym(m1)).map(String).join(' ')})`);
  await tap(page.locator('.cal-title-btn')); await page.waitForTimeout(200);
  if (m6.getFullYear() < m1.getFullYear()) await tap(page.locator('.cal-jump [aria-label="Previous year"]'));
  await tap(page.locator('.cal-jump .cal-jump-cell', { hasText: new RegExp(`^${m6.toLocaleDateString([], { month: 'short' })}`) }));
  const s6 = await atOnce();
  await page.waitForTimeout(400);
  ok(s6.strips >= 28 && !s6.wait && forMonth(ym(m6)).length === 0, `${n}: six months back (${s6.title}) too, from the month picker (${s6.strips}; ${forMonth(ym(m6)).map(String).join(' ')})`);
  page.off('request', onReq);

  // 6. Five looks, light and dark: the over strip stands out from the track, the form's warning reads.
  if (!touch) {
    await page.goto(`${BASE}/#/calendar/month/${iso(new Date())}`); await page.waitForTimeout(1200);
    for (const look of ['glass', 'hud', 'warm', 'paper', 'pop', 'blueprint', 'broadsheet', 'clay', 'contrast', 'amber'].filter(keepLook)) for (const theme of ({ hud: ['dark'], blueprint: ['dark'], amber: ['dark'], broadsheet: ['light'] })[look] || ['light', 'dark']) {
      await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.theme = t; d.dataset.mode = t; }, [look, theme]);
      await page.waitForTimeout(150);
      const c = await page.evaluate(() => { const f = document.querySelector('.en-strip.over .en-strip-fill'), t = document.querySelector('.en-strip:not(.over) .en-strip-fill');
        return [getComputedStyle(f).backgroundColor, t ? getComputedStyle(t).backgroundColor : '']; });
      ok(c[0] && c[0] !== c[1] && c[0] !== 'rgba(0, 0, 0, 0)', `${look} ${theme}: an over week is a colour of its own (${c[0]})`);
      if (look === 'pop' || look === 'glass') await page.screenshot({ path: `${OUT}/energy-desktop-month-${look}-${theme}.png` });
    }
  }
  ok(errs.length === 0, `${n}: no page errors ${errs.slice(0, 2).join('; ')}`);
  await page.unrouteAll({ behavior: 'ignoreErrors' });     // (the months fetched ahead may still be coming)
  await ctx.close();
}
await browser.close();
