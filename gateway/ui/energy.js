// F52 Energy budget (Greg, 29 Nov: "we add too many people into our calendar because there is space but in reality
// we're low on energy"): a calendar that protects your energy. Settings › Calendar holds your own rules, off until you
// turn them on; the Calendar screen shows a load bar a week, days kept free striped, and a warning in the form before
// saving. Nothing is ever blocked: you decide. Everything goes through your own keys (gateway/home.py energy_call).
import { h, api, getJSON, loading, ask } from './util.js';
import { setRow } from './setting.js';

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
  long: { name: 'Long time with friends counts as big', at: '', unit: (n) => `${n} hours or more`, hint: 'Out or at yours: a whole evening' },
};
// What kind of plan an event is, as the form offers it (Greg, 2 Dec: it is social energy, and each person says what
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

// A number with − and + (44 px each), its words beside: "3 a week".
function stepper(id, value, [lo, hi], words, onSet) {
  let n = value;
  const out = h('output', { class: 'en-num', id: `${id}-v`, 'aria-live': 'polite' }, words(n));
  const less = h('button', { type: 'button', class: 'btn quiet en-step', 'aria-label': 'Less' }, '−');
  const more = h('button', { type: 'button', class: 'btn quiet en-step', 'aria-label': 'More' }, '+');
  const sync = () => { out.textContent = words(n); less.disabled = n <= lo; more.disabled = n >= hi; };
  less.addEventListener('click', () => { if (n > lo) { n -= 1; sync(); onSet(n); } });
  more.addEventListener('click', () => { if (n < hi) { n += 1; sync(); onSet(n); } });
  sync();
  return h('span', { class: 'en-stepper', role: 'group', 'aria-label': id }, less, out, more);
}

// Settings › Calendar: the energy budget.
export function energyPage(body) {
  let alive = true, data = null;
  const msg = h('p', { class: 'when en-msg', role: 'status' });
  const box = h('div', { class: 'en-page' }, loading('rows', 3));
  body.replaceChildren(h('section', { 'aria-label': 'Energy budget' }, h('h2', { class: 'label' }, 'Energy budget'), box, msg));

  async function put(payload, done) {
    msg.textContent = 'Saving…';
    const r = await save(payload);
    if (!alive) return false;
    if (!r.ok) { msg.textContent = r.message; return false; }
    data = r.d; msg.textContent = done || 'Saved.';
    draw();
    return true;
  }

  // Off: what it does, and Turn on with two questions first (Greg: "a few questions when switched on").
  function offCard() {
    const go = h('button', { type: 'button', class: 'btn en-on' }, 'Turn on');
    const card = h('div', { class: 'card en-intro' },
      h('h3', {}, 'A calendar that protects your energy'),
      h('p', {}, 'When the calendar fills up, Logos says so: too many evenings out, too many days in a row, no quiet weekend left. Your agent says it too, and offers another date.'),
      h('p', { class: 'when' }, 'Nothing is ever blocked. You decide.'),
      h('div', { class: 'row' }, go));
    go.addEventListener('click', () => card.replaceWith(questions()));
    return card;
  }
  function questions() {
    const lim = data.limits || {};
    let week = data.rules.week.n, after = data.rules.recovery.on ? data.rules.recovery.n : 0;
    const afterOpts = [[0, 'I’m fine the next day'], [1, 'A quiet day after'], [2, 'Two quiet days after']];
    const radios = h('div', { class: 'en-choice', role: 'radiogroup', 'aria-label': 'After a big day' },
      afterOpts.map(([v, words]) => h('label', { class: 'en-radio' },
        h('input', { type: 'radio', name: 'en-after', value: String(v), checked: v === after ? '' : null, onchange: () => { after = v; } }), words)));
    const start = h('button', { type: 'button', class: 'btn' }, 'Start');
    const cancel = h('button', { type: 'button', class: 'btn quiet' }, 'Not now');
    const card = h('div', { class: 'card en-questions' },
      h('h3', {}, 'Two questions first'),
      h('div', { class: 'en-q' }, h('p', {}, 'How many evenings or days out a week feel right?'),
        h('p', { class: 'when' }, 'Anything outside the house counts, a work evening too.'),
        stepper('en-q-week', week, lim.week || [1, 14], (n) => `${n} a week`, (n) => { week = n; })),
      h('div', { class: 'en-q' }, h('p', {}, 'After a big day (a wedding, a trip), what do you need?'), radios),
      h('p', { class: 'when' }, 'You can change everything after, and each rule can be switched off.'),
      h('div', { class: 'row' }, start, cancel));
    start.addEventListener('click', () => put({ settings: { on: true, rules: { week: { on: true, n: week },
      recovery: after ? { on: true, n: after } : { on: false } } } }, 'On. The calendar and your agent keep an eye on it now.'));
    cancel.addEventListener('click', () => card.replaceWith(offCard()));
    return card;
  }
  function ruleRow(k) {
    const r = data.rules[k], w = RULE_WORDS[k], lim = (data.limits || {})[k] || [0, 9];
    const sw = h('input', { type: 'checkbox', id: `en-${k}`, checked: r.on ? '' : null, 'aria-label': w.name,
      onchange: (e) => put({ settings: { rules: { [k]: { on: e.target.checked } } } }, `${w.name}: ${e.target.checked ? 'on' : 'off'}.`) });
    return h('div', { class: `en-rule${r.on ? '' : ' off'}`, 'data-rule': k },
      h('label', { class: 'switch' }, sw, h('span', { class: 'switch-track', 'aria-hidden': 'true' })),
      h('span', { class: 'en-rule-name' }, h('strong', {}, w.name), w.at || w.hint ? h('span', { class: 'when block' }, w.at || w.hint) : ''),
      r.on ? stepper(`en-${k}-n`, r.n, lim, w.unit, (n) => put({ settings: { rules: { [k]: { n } } } }, `${w.name}: ${w.unit(n)}.`)) : '');
  }
  // What each kind of plan costs you (Greg, 2 Dec: everyone has their own).
  function weightsCard() {
    const w = data.weights || {};
    return h('div', { class: 'card en-weights', role: 'group', 'aria-label': 'What each plan costs you' },
      h('h3', { class: 'field-label' }, 'What each plan costs you'),
      h('p', { class: 'when' }, 'Your own: someone else in the house may feel these differently.'),
      TAGS.map(([k, words]) => {
        const sel = h('select', { id: `en-w-${k}`, 'aria-label': `${words} costs`,
          onchange: (e) => put({ settings: { weights: { [k]: e.target.value } } }, `${words}: ${e.target.selectedOptions[0].textContent.toLowerCase()}.`) },
          LEVEL_WORDS.map(([v, lw]) => h('option', { value: v, selected: w[k] === v ? '' : null }, lw)));
        return h('div', { class: 'en-rule en-weight', 'data-kind': k },
          h('span', { class: 'en-rule-name' }, h('strong', {}, words), h('span', { class: 'when block' }, KIND_HINTS[k])), sel);
      }));
  }
  function suggestionCard() {
    const s = data.suggestion;
    if (!s || !s.rules) return '';
    const lines = Object.entries(s.rules).filter(([k]) => RULE_WORDS[k]).map(([k, v]) =>
      h('li', {}, `${RULE_WORDS[k].name}: ${RULE_WORDS[k].unit(v.n ?? data.rules[k].n)}${v.on === false ? ' (off)' : ''}`));
    return h('div', { class: 'card en-suggest', role: 'group', 'aria-label': 'Your agent suggests' },
      h('h3', {}, 'Your agent suggests'),
      s.why ? h('p', { class: 'when' }, `You said: ${s.why}`) : '', h('ul', {}, lines),
      h('div', { class: 'row' },
        h('button', { type: 'button', class: 'btn', onclick: () => put({ suggestion: 'use' }, 'Your new numbers are in.') }, 'Use these'),
        h('button', { type: 'button', class: 'btn quiet', onclick: () => put({ suggestion: 'dismiss' }, 'Kept as they were.') }, 'No thanks')));
  }
  function onView() {
    const checkin = h('input', { type: 'checkbox', id: 'en-checkin', role: 'switch', checked: data.checkin ? '' : null, 'aria-label': 'Weekly check-in',
      onchange: (e) => put({ settings: { checkin: e.target.checked } }, e.target.checked ? 'Your agent asks on Mondays how last week felt.' : 'No Monday question.') });
    const off = h('button', { type: 'button', class: 'btn quiet en-off' }, 'Turn off');
    off.addEventListener('click', async () => {
      if (await ask({ title: 'Turn the energy budget off?', text: 'Your rules are kept for when you turn it on again.', yes: 'Turn off' })) {
        put({ settings: { on: false } }, 'Off. Your rules are kept.');
      }
    });
    const reset = h('button', { type: 'button', class: 'linkish small en-reset' }, 'Back to the usual numbers');
    reset.addEventListener('click', () => put({ settings: { rules: data.defaults.rules, weights: data.defaults.weights } }, 'Back to the usual numbers.'));
    return [
      suggestionCard(),
      h('p', { class: 'when en-lead' }, 'On. The calendar warns before you save, and your agent offers another date. Nothing is blocked.'),
      h('div', { class: 'card en-rules', role: 'group', 'aria-label': 'Your rules' }, Object.keys(RULE_WORDS).map(ruleRow), reset),
      weightsCard(),
      h('div', { class: 'card en-more' },
        setRow({ title: 'Weekly check-in', labelFor: 'en-checkin', short: 'Your agent asks on Mondays how last week felt.',
          more: 'Your agent asks on Mondays how last week felt, and may suggest new numbers. They change only if you say yes.',
          control: h('label', { class: 'switch' }, checkin, h('span', { class: 'switch-track', 'aria-hidden': 'true' })) }),
        h('p', { class: 'when en-rest-moved' }, 'To keep days free: on the Calendar, + then Keep free.')),
      h('details', { class: 'en-what' }, h('summary', {}, 'What counts'),
        h('p', {}, 'It is your social energy. Each event says what kind of plan it is, and counts what that kind costs you (above). Time with friends that runs long counts as big, at yours or out.'),
        h('p', {}, 'Your own calendar counts for you, Household for everyone in it, Other for no one. Events added on a phone count as an outing until you say what they are: the event shows it as a guess.')),
      h('div', { class: 'row' }, off)];
  }
  function draw() {
    if (!alive) return;
    if (!data || data.error) {
      box.replaceChildren(h('p', { class: 'none' }, data && data.error === 'no_calendar' ? 'There is no calendar for you yet.' : 'The energy budget could not be read just now.'));
      return;
    }
    box.replaceChildren(...(data.on ? onView() : [offCard()]).filter(Boolean));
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
// Six months either side of the one shown, kept ahead (Greg, 2 Dec: the bars show at once when you page): only the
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

// The form's part: what kind of plan it is, and the warning before saving. Who goes is the calendar (Greg, 2 Dec):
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
