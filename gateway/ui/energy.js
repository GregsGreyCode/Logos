// F52 Energy budget (29 Nov: "we add too many people into our calendar because there is space but in reality
// we're low on energy"): a calendar that protects your energy. Settings › Calendar holds your own rules, off until you
// turn them on; the Calendar screen shows a load bar a week, days kept free striped, and a warning in the form before
// saving. Nothing is ever blocked: you decide. Everything goes through your own keys (gateway/home.py energy_call).
import { h, api, getJSON, loading, ask } from './util.js';
import { setRow, intro, group, actionRow, button, choice, toggle, blocks, slot } from './setting.js';
import { getPref, setPref } from './prefs.js';

const PATH = '/api/v2/me/energy';
// The rules, in the order and words people see them; `at` says which side of the number the rule is on.
export const RULE_WORDS = {
  week: { name: 'Outings a week', at: 'at most', unit: (n) => `${n} a week` },
  row: { name: 'Days out in a row', at: 'at most', unit: (n) => `${n} day${n === 1 ? '' : 's'}` },
  evenings: { name: 'Free weekday evenings', at: 'at least', unit: (n) => `${n} a week` },
  weekend: { name: 'Free days each weekend', at: 'at least', unit: (n) => (n === 2 ? 'the whole weekend' : `${n} day`) },
  quiet: { name: 'Quiet weekends', at: 'at least', unit: (n) => `${n} a month` },
  heavy: { name: 'A big event counts as', at: '', unit: (n) => `${n} outings`, hint: 'A wedding, a trip, a long day' },
  recovery: { name: 'Quiet days after a big event', at: '', unit: (n) => `${n} day${n === 1 ? '' : 's'}` },
  long: { name: 'Long time with friends counts as big', at: '', unit: (n) => `${n} hours+`, hint: 'Out or at yours: a whole evening' },
};
// What kind of plan an event is, as the form offers it (2 Dec: it is social energy, and each person says what
// each kind costs them, in Settings). The event keeps it: X-LOGOS-ENERGY. The older tags are still shown.
export const TAGS = [['friends_out', 'Friends, out'], ['friends_home', 'Friends at ours'], ['date', 'A date'],
  ['call', 'A call'], ['work', 'Work'], ['errand', 'Errand'], ['big', 'Big day']];
export const TAG_WORDS = { friends_out: 'Seeing friends or family, out', friends_home: 'Friends or family at ours', date: 'A date, the two of you', call: 'A call',
  work: 'Work', errand: 'An errand or appointment', big: 'A trip or big day', rest: 'A day kept free',
  home: 'Counts for nothing', light: 'A light outing (counts half)', normal: 'An outing', heavy: 'A big event' };
// What a kind may cost, in Settings.
const LEVEL_WORDS = [['none', 'Nothing'], ['light', 'Light (half)'], ['normal', 'An outing'], ['heavy', 'Big']];
const KIND_HINTS = { friends_out: 'Friends or family: dinner, drinks, a party out', friends_home: 'Friends or family over',
  date: 'The two of you: a dinner, an exhibition', call: 'A planned phone or video call',
  work: 'A work event or dinner', errand: 'A parcel, the dentist', big: 'A trip, a wedding, a weekend away' };

let settingsP = null;
export function energySettings(fresh = false) {
  if (fresh || !settingsP) settingsP = getJSON(PATH).catch(() => null);
  return settingsP;
}
export async function energySummary() {
  const d = await energySettings(true);
  if (!d || d.error) return '';
  return d.on ? (d.rules.week.on ? `on, ${d.rules.week.n} a week` : 'on') : 'off';
}

async function save(body) {
  const r = await api(PATH, { method: 'PUT', body }).catch(() => null);
  const d = r ? await r.json().catch(() => ({})) : {};
  if (!r || !r.ok || d.error) return { ok: false, message: d.message || 'That did not save just now.' };
  settingsP = Promise.resolve(d);
  kept.clear();                                // the months' loads were counted with the old rules
  return { ok: true, d };
}

// A change made away from Settings (the Calendar's own settings, 9 Dec): the same save.
export const saveEnergy = save;

const range = ([lo, hi]) => Array.from({ length: Math.max(0, hi - lo + 1) }, (_, i) => lo + i);

// Rows made once and used in more than one place (9 Dec): Settings › Calendar, the Calendar's own settings sheet and
// the first-run setup (onboarding.js). `put(payload, words)` is the caller's save (it says the words once kept).
// Turning the budget on asks two questions first.
export function energyQuestions(data, { put, cancel }) {
  const lim = data.limits || {};
  let week = data.rules.week.n, after = data.rules.recovery.on ? data.rules.recovery.n : 0;
  const start = button('Start', () => put({ settings: { on: true, rules: { week: { on: true, n: week },
    recovery: after ? { on: true, n: after } : { on: false } } } }, 'On. The calendar and your agent keep an eye on it now.'), { cls: 'en-start' });
  const stop = button('Not now', cancel, { cls: 'en-cancel' });
  return group('Two questions first', { cls: 'en-questions' },
    setRow({ title: 'Outings a week', short: 'Evenings or days out that feel right.', cls: 'en-q',
      more: 'Anything outside the house counts, a work evening too.',
      control: choice({ name: 'en-q-week', id: 'en-q-week', label: 'Outings a week', value: String(week), onPick: (v) => { week = Number(v); },
        options: range(lim.week || [1, 14]).map((n) => ({ value: String(n), label: `${n} a week` })) }) }),
    setRow({ title: 'After a big day', short: 'A wedding, a trip: what you need after.', cls: 'en-q',
      control: choice({ name: 'en-q-after', id: 'en-q-after', label: 'After a big day', value: String(after), onPick: (v) => { after = Number(v); },
        options: [[0, 'Fine next day'], [1, 'One quiet day'], [2, 'Two quiet days']].map(([v, label]) => ({ value: String(v), label })) }) }),
    setRow({ title: 'Turn it on', short: 'You can change everything after.', cls: 'en-q-go', control: h('span', { class: 'en-q-buttons' }, start, stop) }));
}
// The Monday question.
export function checkinRow({ id, checked, put, more = null }) {
  return setRow({ title: 'Weekly check-in', labelFor: id, short: 'Your agent asks on Mondays how last week felt.', more,
    control: toggle({ id, label: 'Weekly check-in', checked, onChange: (on) => put({ settings: { checkin: on } }, on ? 'Your agent asks on Mondays how last week felt.' : 'No Monday question.') }) });
}
// Each week's line on the Calendar's month: where it is drawn, and what it counts (prefs energy_bar, energy_bar_shows).
export const barAt = () => { const v = getPref('energy_bar', 'below'); return v === 'above' || v === 'off' ? v : 'below'; };
export const barShows = () => (getPref('energy_bar_shows', 'outings') === 'evenings' ? 'evenings' : 'outings');
export function barRows({ said, redraw = () => {} }) {
  return [setRow({ title: 'Energy bar', short: 'Each week’s line on the month.', cls: 'cal-set-bar',
    control: choice({ name: 'cal-set-bar', id: 'cal-set-bar', label: 'Energy bar', value: barAt(),
      onPick: (v) => { setPref('energy_bar', v); said.textContent = v === 'off' ? 'No bar on the month.' : `The bar is ${v} each week.`; redraw(); },
      options: [{ value: 'below', label: 'Below the week' }, { value: 'above', label: 'Above the week' }, { value: 'off', label: 'Hidden' }] }) }),
  setRow({ title: 'The bar counts', cls: 'cal-set-shows',
    control: choice({ name: 'cal-set-shows', id: 'cal-set-shows', label: 'The bar counts', value: barShows(),
      onPick: (v) => { setPref('energy_bar_shows', v); said.textContent = v === 'evenings' ? 'The bar counts free weekday evenings.' : 'The bar counts outings.'; redraw(); },
      options: [{ value: 'outings', label: 'Outings', short: 'Against your week’s budget' }, { value: 'evenings', label: 'Free evenings', short: 'Weekday evenings still free' }] }) })];
}

// Settings › Calendar: the energy budget (3 Dec: every Settings page one shape). Its one line with More; off, one
// row with Turn on (two questions first); on, each rule a row whose value is Off or its number, what each kind of plan
// costs you, the weekly check-in, and Turn off last.
export function energyPage(body) {
  let alive = true, data = null, asking = false;
  const msg = h('p', { class: 'when en-msg', role: 'status' });
  const box = slot(loading('rows', 3));
  body.replaceChildren(blocks({ cls: 'en-page', attrs: { 'aria-label': 'Energy budget' } },
    intro({ title: 'Energy budget', short: 'The calendar says when plans pile up.',
      more: ['When the calendar fills up, Logos says so: too many evenings out, too many days in a row, no quiet weekend left. Your agent says it too, and offers another date. Nothing is ever blocked: you decide.',
        'It is your social energy. Each event says what kind of plan it is, and counts what that kind costs you. Time with friends that runs long counts as big, at yours or out.',
        'Your own calendar counts for you, Household for everyone in it, Other for no one. Events added on a phone count as an outing until you say what they are: the event shows it as a guess.'] }),
    ...box.nodes, msg));

  async function put(payload, done) {
    msg.textContent = 'Saving…';
    const r = await save(payload);
    if (!alive) return false;
    if (!r.ok) { msg.textContent = r.message; return false; }
    data = r.d; msg.textContent = done || 'Saved.';
    asking = false;
    draw();
    return true;
  }

  // Off: one row, and Turn on asks two questions first ("a few questions when switched on").
  function offView() {
    return group('Energy budget', { cls: 'en-intro' },
      actionRow({ title: 'Energy budget', short: 'Off', label: 'Turn on', btnCls: 'en-on',
        onClick: () => { asking = true; draw(); } }));
  }
  const questions = () => energyQuestions(data, { put, cancel: () => { asking = false; draw(); } });
  // A rule: Off, or its number ("at most 3 a week").
  function ruleRow(k) {
    const r = data.rules[k], w = RULE_WORDS[k], lim = (data.limits || {})[k] || [0, 9];
    return setRow({ title: w.name, short: w.hint || (w.at ? `${w.at.charAt(0).toUpperCase()}${w.at.slice(1)}` : ''), cls: `en-rule${r.on ? '' : ' off'}`,
      attrs: { 'data-rule': k },
      control: choice({ name: `en-${k}`, id: `en-${k}`, label: w.name, value: r.on ? String(r.n) : 'off',
        onPick: (v) => (v === 'off' ? put({ settings: { rules: { [k]: { on: false } } } }, `${w.name}: off.`)
          : put({ settings: { rules: { [k]: r.on ? { n: Number(v) } : { on: true, n: Number(v) } } } }, `${w.name}: ${w.unit(Number(v))}.`)),
        options: [{ value: 'off', label: 'Off' }, ...range(lim).map((n) => ({ value: String(n), label: w.unit(n) }))] }) });
  }
  // What each kind of plan costs you (2 Dec: everyone has their own).
  function weightsGroup() {
    const wt = data.weights || {};
    return group('What each plan costs you', { cls: 'en-weights', note: 'Your own: someone else may feel these differently.' },
      ...TAGS.map(([k, words]) => setRow({ title: words, short: KIND_HINTS[k], cls: 'en-weight', attrs: { 'data-kind': k },
        control: choice({ name: `en-w-${k}`, id: `en-w-${k}`, label: `${words} costs`, value: wt[k] || 'normal',
          onPick: (v) => put({ settings: { weights: { [k]: v } } }, `${words}: ${(LEVEL_WORDS.find(([x]) => x === v) || [v, v])[1].toLowerCase()}.`),
          options: LEVEL_WORDS.map(([value, label]) => ({ value, label })) }) })));
  }
  function suggestionGroup() {
    const s = data.suggestion;
    if (!s || !s.rules) return '';
    const lines = Object.entries(s.rules).filter(([k]) => RULE_WORDS[k]).map(([k, v]) =>
      `${RULE_WORDS[k].name}: ${RULE_WORDS[k].unit(v.n ?? data.rules[k].n)}${v.on === false ? ' (off)' : ''}`);
    return group('Your agent suggests', { cls: 'en-suggest' },
      setRow({ title: lines.join(' · '), short: s.why ? `You said: ${s.why}` : '',
        control: h('span', { class: 'en-q-buttons' }, button('Use these', () => put({ suggestion: 'use' }, 'Your new numbers are in.')),
          button('No thanks', () => put({ suggestion: 'dismiss' }, 'Kept as they were.'))) }));
  }
  function onView() {
    const off = async () => {
      if (await ask({ title: 'Turn the energy budget off?', text: 'Your rules are kept for when you turn it on again.', yes: 'Turn off' })) {
        put({ settings: { on: false } }, 'Off. Your rules are kept.');
      }
    };
    return [
      suggestionGroup(),
      group('Your rules', { cls: 'en-rules' }, ...Object.keys(RULE_WORDS).map(ruleRow)),
      weightsGroup(),
      group('More', { cls: 'en-more' },
        checkinRow({ id: 'en-checkin', checked: !!data.checkin, put,
          more: 'Your agent asks on Mondays how last week felt, and may suggest new numbers. They change only if you say yes.' }),
        setRow({ title: 'Keep days free', short: 'On the Calendar: + then Keep free.', cls: 'en-rest-moved' }),
        actionRow({ title: 'Back to the usual numbers', short: 'Every rule and cost as they started.', label: 'Reset', btnCls: 'en-reset',
          onClick: () => put({ settings: { rules: data.defaults.rules, weights: data.defaults.weights } }, 'Back to the usual numbers.') }),
        actionRow({ title: 'Turn off', short: 'Your rules are kept.', label: 'Turn off', danger: true, btnCls: 'en-off', onClick: off })),
    ];
  }
  function draw() {
    if (!alive) return;
    if (!data || data.error) {
      box.fill(h('p', { class: 'none' }, data && data.error === 'no_calendar' ? 'There is no calendar for you yet.' : 'The energy budget could not be read just now.'));
      return;
    }
    box.fill(...(data.on ? onView() : [asking ? questions() : offView()]).filter(Boolean));
  }
  energySettings(true).then((d) => { data = d; draw(); });
  return () => { alive = false; };
}

// ── The Calendar screen ──────────────────────────────────────────────────────────────────────────────────────────

// The load of one month ({on, weeks, months, over}), by "YYYY-MM": { t, p (its promise), v (once it came) }. Fresh
// for five minutes, as the calendar's own months; a change (an event, Keep free, the budget's rules) forgets them all.
const kept = new Map();
const FRESH = 5 * 60000;
const ok = (d) => !!(d && !d.error);
export function energyMonth(month, fresh = false) {
  const k = kept.get(month);
  if (!fresh && k && Date.now() - k.t < FRESH) return k.p;
  const one = { t: Date.now(), v: undefined };
  one.p = getJSON(`/api/v2/calendar/energy?month=${month}`).catch(() => null).then((d) => { if (ok(d)) one.v = d; else if (kept.get(month) === one) kept.delete(month); return d; });
  kept.set(month, one);
  return one.p;
}
// What is kept for a month, at once (undefined when nothing is): the month's bars draw with the month itself.
export function energyKept(month) { const k = kept.get(month); return k ? k.v : undefined; }
// Six months either side of the one shown, kept ahead (2 Dec: the bars show at once when you page): only the
// months not fresh here, in one request (?from&to), each month kept as if asked alone. Asked again as you page.
const addMonths = (month, n) => { const [y, m] = month.split('-').map(Number); const d = new Date(y, m - 1 + n, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; };
export function energyAround(month, span = 6) {
  const want = [];
  for (let n = -span; n <= span; n++) {
    const m = addMonths(month, n), k = kept.get(m);
    if (!k || Date.now() - k.t >= FRESH) want.push(m);
  }
  if (!want.length) return Promise.resolve();
  const from = want[0], to = want[want.length - 1];
  const all = getJSON(`/api/v2/calendar/energy?from=${from}&to=${to}`).catch(() => null);
  const ones = [];
  for (let m = from; m <= to; m = addMonths(m, 1)) {
    const k = kept.get(m);
    if (k && Date.now() - k.t < FRESH) continue;            // fresh already (between two that were not)
    const one = { t: Date.now(), v: undefined };
    one.p = all.then((d) => {
      const v = d && d.by_month && d.by_month[m];
      if (ok(v)) { one.v = v; return v; }
      if (kept.get(m) === one) kept.delete(m);                // not answered: asked alone when shown
      return energyMonth(m);
    });
    kept.set(m, one); ones.push(one.p);
  }
  return Promise.all(ones).then(() => {});
}
export function forgetEnergy() { kept.clear(); settingsP = null; }

// A week's bar: how full it is against the budget; amber when over. "3 of 3", "4 of 3".
export function loadBar(w, { wide = false } = {}) {
  if (!w || w.budget == null) return null;
  const pct = Math.min(100, Math.round((w.outings / Math.max(1, w.budget)) * 100));
  const state = w.over ? 'over' : w.full ? 'full' : '';
  const words = `${w.said} of ${w.budget}`;
  const label = `Week of ${w.from}: ${w.said} outing${w.outings === 1 ? '' : 's'} of ${w.budget}${w.over ? ', over your budget' : w.full ? ', full' : ''}${w.guessed ? ` (${w.guessed} guessed)` : ''}`;
  return h('div', { class: `en-bar${state ? ` ${state}` : ''}${wide ? ' wide' : ''}`, role: 'img', 'aria-label': label, title: label, 'data-week': w.from },
    h('span', { class: 'en-track' }, h('span', { class: 'en-fill', style: `width:${pct}%` })),
    h('span', { class: 'en-words' }, wide ? `${w.over ? 'Over: ' : w.full ? 'Full: ' : 'This week: '}${words} outings` : words));
}

// The form's part: what kind of plan it is, and the warning before saving. Who goes is the calendar (2 Dec):
// your own is you, Household is everyone in it, Other is no one.
export function formPart({ e, check }) {
  const tag0 = e ? (e.energy_guessed ? '' : e.energy || '') : '';
  let tag = tag0;
  const name = 'en-tag';
  const known = TAGS.some(([v]) => v === tag0);
  const seg = h('div', { class: 'en-tags', role: 'radiogroup', 'aria-label': 'What kind of plan' },
    TAGS.map(([v, words]) => h('label', { class: 'en-tag' },
      h('input', { type: 'radio', name, value: v, checked: v === tag ? '' : null, onchange: () => { tag = v; changed(); } }), h('span', {}, words))));
  const guess = h('p', { class: 'when en-guess' }, e && e.energy_guessed ? 'Counted as an outing: a guess. Pick what it really is.'
    : tag0 && !known ? `Counted as: ${(TAG_WORDS[tag0] || tag0).toLowerCase()}. Pick what kind of plan it is.` : '');
  const warn = h('div', { class: 'en-warn', role: 'status', 'aria-live': 'polite', hidden: true });
  let timer = 0, asked = 0;
  function changed() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const mine = ++asked, got = await check({ energy: tag });
      if (mine !== asked) return;
      warn.hidden = !(got && got.warning);
      warn.replaceChildren(...(got && got.warning ? [h('strong', {}, 'Heads up: '), `${got.warning}.`, h('span', { class: 'when block' }, 'You can still save it. You decide.')] : []));
    }, 350);
  }
  return {
    el: h('div', { class: 'en-form' }, h('span', { class: 'field-label' }, 'What kind of plan?'), seg, guess),
    warn,
    changed,
    value: () => ({ energy: tag }),
    touched: () => tag !== tag0,
  };
}
