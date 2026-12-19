// Models › Testing ground (7 Dec, gateway/testing_ground.py, docs/model-testing-ground.md): once a week at night the
// agents' model is tested against candidates the model PC offers. When one meets the bar, an admin is asked to switch
// (propose, test, approve: nothing switches by itself). For whoever manages Logos.
import { h, api, getJSON, modelName, ask, formSheet, clockTime } from './util.js';
import { tip, setRow, toggle, choice } from './setting.js';
import { panel } from './models-ui.js';

const PATH = '/api/v2/models/testing-ground';
const DAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const pct = (v) => (v == null ? '–' : `${Math.round(v * 100)}%`);

async function send(method, path, body) {
  const r = await api(path, { method, body }).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  return { ok: !!(r && r.ok), out };
}

// "Mon 7 Dec, 01:00" from "2026-12-07T01:00" (local time, the same in every browser language).
export function when(iso) {
  const m = /^(\d{4})-(\d\d)-(\d\d)T(\d\d:\d\d)/.exec(iso || '');
  if (!m) return '';
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return `${DAY[d.getDay()]} ${d.getDate()} ${MONTH[d.getMonth()]}, ${m[4]}`;
}

// One model's line in a night: "Qwen 3.6 35B A3B: 91% · 65 tokens/s · 12 s a reply".
export function modelLine(id, m) {
  if (!m) return `${modelName(id)}: no result`;
  const bits = [pct(m.rate), m.write_tps != null ? `${Math.round(m.write_tps)} tokens/s` : null,
    m.s_task != null ? `${m.s_task} s a reply` : null].filter(Boolean);
  const p = m.plumbing || {};
  if (p.raw_tool_calls) bits.push(`tool calls not understood: ${p.raw_tool_calls}`);
  if (p.timeouts) bits.push(`timeouts: ${p.timeouts}`);
  return `${modelName(id)}: ${bits.join(' · ')}`;
}

// What became of a model that was not compared (11 Dec, gateway/testing_ground.py sentence): skipped at screening,
// dropped early, out of time, or not reached, with why. null for one that was compared.
const mins = (s) => { const n = Math.max(1, Math.round(s / 60)); return n < 90 ? `${n} min` : `${Math.floor(n / 60)} h ${n % 60} min`; };
export function outcomeOf(o) {
  if (!o) return null;
  const after = o.after_s ? ` after ${mins(o.after_s)}` : '';
  if (o.outcome === 'skipped') return { word: 'Skipped at screening', tone: 'bad', say: o.why || '' };
  if (o.outcome === 'stopped') return { word: `Dropped${after}`, tone: 'bad', say: o.why || '' };
  if (o.outcome === 'disturbed') return { word: 'Disturbed: needs a clean run', tone: 'warn', say: o.why || '' };
  if (o.outcome === 'out_of_time') return { word: `Ran out of time${after}`, tone: 'quiet', say: '' };
  if (o.outcome === 'not_reached') return { word: 'Not reached', tone: 'quiet', say: '' };
  if (o.outcome === 'ran') return { word: 'Nothing to compare it with', tone: 'quiet', say: '' };
  return null;
}
const outcomeLine = (id, o) => { const st = outcomeOf(o); return st ? `${modelName(id)}: ${st.word.replace(/^./, (c) => c.toLowerCase())}${st.say ? `: ${st.say}` : ''}` : ''; };

// Where each model stands (11 Dec, the owner: "a lot of improvement in terms of clarity and informing the user of
// choice"): from the last night that ran, whose verdict counts every earlier run of the same models too. One line per
// model: a word for the answer, its share of the checks with the range its runs covered, and its speed.
const MIN_RUNS = 3;                                     // gateway/testing_ground.py MIN_RUNS
// After two runs of each (gateway/testing_ground.py EARLY_RUNS) the answer is given when it is clear: the verdict's
// "early" is "below", "above" or "close" (a third run is needed); after ONE run it can be "too_slow" (clear on speed).
const points = (v) => Math.round(Math.abs(v) * 100);
export function standingOf(id, v) {
  const m = (v.models || {})[id], c = (v.candidates || {})[id], base = (v.models || {})[v.current];
  if (!m || m.rate == null) return { word: 'No result', tone: 'quiet', say: 'Its runs did not finish.' };
  if (id === v.current) return { word: 'In use', tone: 'quiet', say: '' };
  const diff = base && base.rate != null ? m.rate - base.rate : null;
  const speed = c && c.speedup != null ? c.speedup : null;
  const fast = speed == null ? '' : speed >= 1.05 ? `replies ${speed.toFixed(1)}x as fast` : speed <= 0.95 ? `replies ${(1 / speed).toFixed(1)}x slower` : 'the same speed';
  const ruled = ((c && c.why) || []).filter((w) => /^ruled out: /.test(w)).map((w) => w.slice(11));
  const runs = Math.min(m.runs || 0, (base && base.runs) || 0);
  if (ruled.length) return { word: 'Ruled out', tone: 'bad', say: ruled.join('; ') };
  if (c && c.meets) return { word: c.better ? 'Better' : 'Faster, as good', tone: 'good', say: [diff ? `${points(diff)} points ${diff > 0 ? 'more' : 'fewer'} of the checks` : '', fast, c.early === 'above' ? `clear after ${runs} runs` : ''].filter(Boolean).join(', ') };
  if (c && c.early === 'too_slow') return { word: 'Too slow', tone: 'bad', say: [fast, `clear after ${runs} run${runs === 1 ? '' : 's'}`].filter(Boolean).join(', ') };
  if ((m.plumbing || {}).raw_tool_calls) return { word: 'Cannot be judged yet', tone: 'warn',
    say: `The model server did not understand ${m.plumbing.raw_tool_calls} of its tool calls${m.rate_understood != null ? ` (without them ${pct(m.rate_understood)})` : ''}: that is the server's fault, to fix first.` };
  if (c && c.early === 'below') return { word: 'Below the bar', tone: 'bad', say: [diff < 0 ? `${points(diff)} points fewer of the checks` : '', fast, `clear after ${runs} runs`].filter(Boolean).join(', ') };
  if (c && c.early === 'close') return { word: 'Too early to say', tone: 'quiet', say: [`Close after ${runs} runs: a third run is needed`, diff ? `${points(diff)} points ${diff > 0 ? 'more' : 'fewer'} of the checks` : '', fast].filter(Boolean).join(', ') };
  if ((c && c.few_runs) || runs < MIN_RUNS) return { word: 'Too early to say', tone: 'quiet', say: `${m.runs || 0} of ${MIN_RUNS} clean runs (${modelName(v.current)}: ${(base && base.runs) || 0} of ${MIN_RUNS}). ${MIN_RUNS - runs} more night${MIN_RUNS - runs === 1 ? '' : 's'} at one round.` };
  if ((c && c.within_noise) || !diff) return { word: 'No real difference', tone: 'quiet', say: [diff ? `${points(diff)} points ${diff > 0 ? 'more' : 'fewer'}, less than its own runs differ (${points(c.noise)} points)` : 'The same share of the checks', fast].filter(Boolean).join(', ') };
  if (diff < 0) return { word: 'Worse', tone: 'bad', say: [`${points(diff)} points fewer of the checks`, fast].filter(Boolean).join(', ') };
  return { word: 'Better, not by enough', tone: 'quiet', say: [`${points(diff)} points more of the checks`, fast].filter(Boolean).join(', ') };
}

// Across nights (16 Dec, gateway/testing_ground.py across_nights): each candidate against the current model over the
// comparable nights, one difference a night. Its word leads a candidate's row; the night's own answer is behind the ⓘ.
// A warning of the night (ruled out, cannot be judged) keeps its place, with the answer across nights added.
const ACROSS = {
  better: (n) => ({ word: `Better across ${n} nights`, tone: 'good' }),
  worse: (n) => ({ word: `Worse across ${n} nights`, tone: 'bad' }),
  same: () => ({ word: 'No difference yet', tone: 'quiet' }),
  early: () => ({ word: 'Too early to say', tone: 'quiet' }),
  small: () => ({ word: 'Better, not by enough', tone: 'quiet' }),
  held: () => ({ word: 'Better, but held back', tone: 'warn' }),
};
export function acrossOf(a, night) {
  if (!a || !a.nights || !ACROSS[a.verdict]) return night;
  const st = ACROSS[a.verdict](a.nights);
  const words = [`Across nights: ${a.words}`, a.detail].filter(Boolean).join('; ');
  if (night && (night.tone === 'bad' || night.tone === 'warn') && st.tone !== 'warn' && st.tone !== 'bad') {
    return { ...night, say: [night.say, words].filter(Boolean).join('. ') };
  }
  const last = night && night.word !== 'In use' ? `Last night: ${night.word}${night.say ? `: ${night.say}` : ''}` : '';
  return { ...st, say: (st.tone === 'warn' ? [(a.held || []).join('; '), words, last] : [words, last]).filter(Boolean).join('. ') };
}

// A model's runs on one scale shared by every model: a band from its lowest run to its highest, a mark at the share
// over all of them. Bands that overlap are models the checks cannot tell apart.
function rangeStrip(m, lo) {
  const at = (x) => `${Math.max(0, Math.min(100, ((x * 100 - lo) / (100 - lo)) * 100)).toFixed(1)}%`;
  const each = m.run_rates && m.run_rates.length ? m.run_rates : [m.rate];
  const a = Math.min(...each), b = Math.max(...each);
  return h('div', { class: 'tg-strip', 'aria-hidden': 'true' },
    h('span', { class: 'tg-band', style: `left:${at(a)};width:calc(${at(b)} - ${at(a)})` }),
    h('span', { class: 'tg-mark', style: `left:${at(m.rate)}` }));
}

// A row of "So far" (13 Dec): the name, the strip of its runs and its share; under them the verdict as a tag and its speed, and the
// sentence behind an ⓘ. What is a warning (cannot be judged yet, ruled out, dropped) stays in view as a second tag.
function standRow(id, st, { m = null, lo = 50, speed = '' } = {}) {
  const say = st.say ? tip(st.word, st.say) : null, warn = st.say && (st.tone === 'warn' || st.tone === 'bad');
  const runs = m && m.rate != null ? (m.run_rates || []) : [];
  const range = runs.length > 1 ? `${runs.length} runs, ${pct(Math.min(...runs))} to ${pct(Math.max(...runs))}` : m && m.rate != null ? `${m.runs || 1} run${(m.runs || 1) === 1 ? '' : 's'}` : '';
  return h('li', { class: `tg-stand tg-${st.tone}` },
    h('strong', { class: 'tg-name' }, modelName(id)), m && m.rate != null ? rangeStrip(m, lo) : h('span', { class: 'tg-strip tg-none', 'aria-hidden': 'true' }),
    h('span', { class: 'tg-pct' }, m && m.rate != null ? pct(m.rate) : ''),
    h('div', { class: 'tg-line2' }, h('span', { class: 'tg-word' }, st.word), ...(m && m.rate != null ? [h('span', { class: 'when tg-facts' }, [range, speed].filter(Boolean).join(' · '))] : []),
      ...(say && !warn ? [say.btn] : [])),
    warn ? h('div', { class: 'tg-say tg-warnline' }, st.say) : null, say && !warn ? say.more : null);
}

function standing(v) {
  const r = (v.history || []).find((x) => x.outcome === 'ran' && x.verdict && x.verdict.models && Object.values(x.verdict.models).some((m) => m.rate != null));
  // A candidate with no result yet: what the last night made of it (skipped at screening, dropped, not reached).
  const last = ((v.history || [])[0] || {}).models || {};
  const plain = (id) => standRow(id, acrossOf((v.across || {})[id], outcomeOf(last[id]) || { word: 'Not tested yet', tone: 'quiet', say: '' }));
  const vd = r ? { ...r.verdict, current: r.current } : { models: {} };
  const ids = r ? [r.current, ...(r.candidates || [])].filter((id) => vd.models[id]) : [];
  const rates = ids.flatMap((id) => [vd.models[id].rate, ...(vd.models[id].run_rates || [])]).filter((x) => x != null);
  const title = h('h4', { class: 'tg-so-far' }, 'So far', h('span', { class: 'when' }, ' · share of the checks passed, each run'));
  if (!rates.length) {
    const told = (v.settings.candidates || []).filter((id) => outcomeOf(last[id]));
    return told.length ? h('div', { class: 'tg-standing' }, title, h('ul', { class: 'tg-stands' }, told.map(plain))) : null;
  }
  const lo = Math.min(50, Math.floor(Math.min(...rates) * 10) * 10);
  const untested = (v.settings.candidates || []).filter((id) => !vd.models[id]);
  const row = (id) => {
    const m = vd.models[id];
    const st = id === vd.current ? standingOf(id, vd) : acrossOf((v.across || {})[id], standingOf(id, vd));
    return standRow(id, st, { m, lo, speed: m.s_task != null ? `${m.s_task} s a reply` : '' });
  };
  return h('div', { class: 'tg-standing' }, title,
    h('ul', { class: 'tg-stands' }, ids.map(row), untested.map(plain)),
    h('div', { class: 'tg-scale when', 'aria-hidden': 'true' }, h('span', {}, `${lo}%`), h('span', {}, '100%')));
}

function nightRow(r) {
  const v = r.verdict || {};
  const files = Object.entries(r.results || {}).flatMap(([m, fs]) => fs.map((f, i) => [m, f, i]));
  const order = [r.current, ...(r.candidates || [])];
  // each model that was not compared, and why, in the order they were to run
  const told = order.map((m) => outcomeLine(m, (r.models || {})[m])).filter(Boolean);
  // the night's own words name models by their ids: said here by their names (the longest id first)
  const ids = order.filter(Boolean).sort((a, b) => b.length - a.length);
  const plain = (text) => ids.reduce((t, id) => t.split(id).join(modelName(id)), String(text || ''));
  return h('li', { class: 'pc-model tg-night' },
    h('div', {},
      h('strong', {}, when(r.started) || r.night),
      r.outcome === 'skipped' ? h('div', { class: 'when' }, told.length ? 'No comparison' : `Skipped: ${r.reason || 'no run finished'}`) : null,
      ...order.filter((m) => v.models && v.models[m] && v.models[m].rate != null).map((m) => h('div', { class: 'when tg-score' }, modelLine(m, v.models[m]))),
      v.said || v.summary ? h('div', { class: 'tg-verdict' }, plain(v.said || v.summary)) : null,
      told.map((line) => h('div', { class: 'when tg-outcome' }, line)),
      r.alone ? h('div', { class: 'when tg-alone' }, 'On its own: the agents waited') : null,
      (r.notes || []).map((n) => h('div', { class: 'when' }, plain(n))),
      (r.builds || []).length ? h('div', { class: 'when' }, `llama.cpp ${r.builds.join(', ')}${r.build_changed ? ' (new this week)' : ''}`) : null,
      files.length ? h('div', { class: 'when tg-files' }, 'Results: ', files.map(([m, f, i], n) => [n ? ', ' : '',
        h('a', { href: `${PATH}/results/${encodeURIComponent(f)}`, target: '_blank', rel: 'noopener' }, `${modelName(m)} ${i + 1}`)]).flat()) : null));
}

function list(title, rows) {
  if (!rows || !rows.length) return null;
  return h('div', { class: 'tg-list' }, h('h3', {}, title), h('ul', {}, rows.map((e) => h('li', { title: e.where || '' }, e.what))));
}

function pcWords(s) {
  if (!s) return 'Not on the PC\'s list in Logos: check its settings there first.';
  return [`${Number(s.window || 0).toLocaleString('en-GB')}-token window`, s.parallel === 1 ? 'one reply at a time' : `${s.parallel} slots`,
    `thinking: ${s.thinking}`, s.n_cpu_moe == null ? null : `experts of ${s.n_cpu_moe} layers on the CPU`,
    `KV cache ${String(s.kv_cache || '').toUpperCase()}`, s.mmproj ? 'sees photos' : 'no photos'].filter(Boolean).join(' · ');
}

function proposalBlock(p, repaint, status) {
  const c = p.changes || {};
  if (p.state === 'approved') {
    const agents = Object.entries(p.agents || {});
    return h('div', { class: 'tg-proposal tg-done' },
      h('h3', {}, `The agents now use ${modelName(p.candidate)}`),
      agents.length ? h('ul', { class: 'tg-agents' }, agents.map(([n, s]) => h('li', { class: 'when' }, `${n}: ${s}`))) : null,
      list('No longer needed: can be taken out, tested first', c.no_longer_needed));
  }
  const decide = async (action) => {
    if (action === 'approve' && !await ask({ title: `Switch the agents to ${modelName(p.candidate)}?`, yes: 'Switch',
      text: 'Each agent restarts when it is idle: about a minute without replies each.' })) return;
    const r = await send('POST', `${PATH}/proposal/${action}`);
    if (!r.ok) { status.textContent = r.out.error || 'That did not work just now.'; return; }
    repaint();
  };
  const about = tip('the switch', 'Approving points every agent at the new model, as their own override, and restarts them one at a time.',
    'Declining keeps the current model; the candidate is tested again next week.',
    'What is no longer needed stays until someone takes it out: each is its own change, tested like any other.');
  return h('div', { class: 'tg-proposal notice' },
    h('h3', {}, `Switch the agents to ${modelName(p.candidate)}?`, ' ', about.btn), about.more,
    p.summary ? h('p', {}, [p.candidate, p.current].filter(Boolean).reduce((t, id) => t.split(id).join(modelName(id)), String(p.summary))) : null,
    h('div', { class: 'tg-list' }, h('h3', {}, 'What changes'), h('ul', {},
      h('li', {}, `The agents' model: ${modelName(c.agents_model?.from || p.current)} to ${modelName(c.agents_model?.to || p.candidate)}`),
      h('li', {}, `On the PC: ${pcWords(c.pc_settings)}`))),
    list('Needed for the new model', c.needed),
    list('No longer needed', c.no_longer_needed),
    list('To measure again', c.measure_again),
    h('div', { class: 'actions' },
      h('button', { type: 'button', class: 'btn', onclick: () => decide('approve') }, 'Approve'),
      h('button', { type: 'button', class: 'btn ghost', onclick: () => decide('decline') }, 'Decline')));
}

// The checks by their plain names (scripts/logos-eval SUITES).
const SUITE = { writes: 'Writing to the brain', brain: 'Finding things in the brain', noticeboard: 'Noticeboard', judgement: 'Judgement',
  about_me: 'What it knows of its person', mail: 'Email', speed: 'Speed', filing: 'Filing', long_chat: 'Long chats',
  nightly_tidy: 'Nightly tidy', group_chat: 'Group chat' };
const num = (v) => String(Number(v));
// "as good (95%) and 1.5x as fast, or 3 points better"
export const barWords = (s) => `as good (${num(s.as_good)}%) and ${num(s.faster)}x as fast, or ${num(s.better_by)} point${Number(s.better_by) === 1 ? '' : 's'} better`;
export const checksWords = (v) => { const n = (v.settings.suites || []).length, all = (v.suites_all || []).length; return !n || n === all ? `All ${all} checks` : `${n} of ${all} checks`; };

// The nights set, as the backend keeps them (0 = Monday, the order of its DAYS).
const nightsOf = (s) => (s.nights && s.nights.length ? s.nights : [s.night]);
const SHORT_DAY = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
// At night, who has the model (11 Dec): the same two answers as Test now.
const atNightRow = (alone, onPick) => setRow({ title: 'At night', control: choice({ name: 'tg-at-night', label: 'At night', value: alone ? 'wait' : 'first',
  options: [{ value: 'wait', label: 'Agents wait', short: 'The test has the model to itself' }, { value: 'first', label: 'Agents first', short: 'An agent that needs the model goes first' }],
  onPick: (x) => onPick(x === 'wait') }),
  more: ['Agents wait: nobody is using the agents at night, so the test has the model to itself until the end. Their scheduled jobs are run again afterwards.',
    'Agents first: an agent that needs the model goes first, and the test waits.'].map((t) => h('p', {}, t)) });
export const nightLine = (s) => `${s.start} to ${s.end} · ${s.rounds} round${s.rounds === 1 ? '' : 's'} · ${s.alone === false ? 'agents first' : 'agents wait'}`;

// The settings (9 Dec: "far more configuration possibilities"): who is tested, on which nights, which checks, and the
// bar a candidate has to meet. One sheet, in that order.
function settingsSheet(v, repaint, { turnOn = false } = {}) {
  const s = v.settings;
  const picked = s.suites && s.suites.length ? s.suites : (v.suites_all || []);
  const box = (name, value, label, on, cls = 'tg-cand') => h('label', { class: cls },
    h('input', { type: 'checkbox', name, value, ...(on ? { checked: '' } : {}) }), ` ${label}`);
  // The candidates are tested in the order they stand here: those picked first, in their order, each with "Earlier".
  const inOrder = [...s.candidates.filter((id) => v.offered.includes(id)), ...v.offered.filter((id) => !s.candidates.includes(id))];
  const boxes = inOrder.map((id) => {
    const row = h('div', { class: 'tg-cand-row' }, box('cand', id, modelName(id), s.candidates.includes(id)),
      h('button', { type: 'button', class: 'btn quiet small tg-earlier-btn', 'aria-label': `Test ${modelName(id)} earlier`, onclick: () => {
        const prev = row.previousElementSibling;
        if (!prev || !prev.classList.contains('tg-cand-row')) return;
        row.parentElement.insertBefore(row, prev);
        row.querySelector('button').focus();
        row.dispatchEvent(new Event('input', { bubbles: true }));          // the sheet looks again: Save is on
      } }, 'Earlier'));
    return row;
  });
  const order = tip('the order', 'The candidates are tested in this order, the first one first. One that fails its first short test is skipped, and the night goes on to the next.');
  const field = (label, el) => h('label', {}, h('span', { class: 'when' }, label), el);
  // The times take two decimals (0.67): a value off the field's steps makes the browser hold the whole sheet's save back.
  const number = (name, value, min, max, step) => h('input', { type: 'number', name, value, min, max, step, inputmode: 'decimal', required: '' });
  const form = h('div', { class: 'cost-form tg-form' },
    h('fieldset', { class: 'wide tg-cands' }, h('legend', { class: 'when' }, 'Candidates, in order ', order.btn), order.more,
      boxes.length ? boxes : h('p', { class: 'when' }, 'The PC offers no other model yet: add one under Model PC.')),
    field('Start', h('input', { type: 'time', name: 'start', value: s.start, required: '' })),
    field('End', h('input', { type: 'time', name: 'end', value: s.end, required: '' })),
    field('Rounds', h('input', { type: 'number', name: 'rounds', value: s.rounds, min: 1, max: 4, inputmode: 'numeric' })),
    h('div', { class: 'wide tg-at-night st-list' }, atNightRow(s.alone !== false, (x) => { agents.alone = x; })),
    h('fieldset', { class: 'wide tg-suites' }, h('legend', { class: 'when' }, 'Checks'),
      h('div', { class: 'tg-picks' }, (v.suites_all || []).map((id) => box('suite', id, SUITE[id] || id, picked.includes(id), 'tg-pick')))),
    h('fieldset', { class: 'wide tg-bar' }, h('legend', { class: 'when' }, 'The bar: faster'),
      h('div', { class: 'tg-pair' }, field('As good as (% of its checks)', number('as_good', s.as_good, 50, 100, 1)),
        field('and faster by (times)', number('faster', s.faster, 1, 5, 0.01)))),
    h('fieldset', { class: 'wide tg-bar' }, h('legend', { class: 'when' }, 'The bar: better'),
      h('div', { class: 'tg-pair' }, field('Better by (points)', number('better_by', s.better_by, 1, 30, 1)),
        field('and at least this fast (times)', number('not_slower', s.not_slower, 0.2, 1, 0.01)))));
  const agents = { alone: s.alone !== false };
  const val = (n) => form.querySelector(`[name="${n}"]`).value;
  const all = (n) => [...form.querySelectorAll(`[name="${n}"]:checked`)].map((b) => b.value);
  const stand = () => [...form.querySelectorAll('[name="cand"]')].map((b) => b.value).join('|');
  const stood = stand();
  formSheet({ title: 'Testing ground', cls: 'cost-sheet tg-sheet', ready: turnOn ? () => true : null, body: [form], changed: () => stand() !== stood,
    onSave: async () => {
      const body = { on: turnOn || s.on, candidates: all('cand'), nights: nightsOf(s), alone: agents.alone, start: val('start'), end: val('end'),
        rounds: Number(val('rounds')), suites: all('suite'), as_good: Number(val('as_good')), faster: Number(val('faster')),
        better_by: Number(val('better_by')), not_slower: Number(val('not_slower')) };
      const r = await send('PUT', PATH, body);
      if (!r.ok) return r.out.error || 'That did not save just now.';
      repaint();
      return true;
    } });
}

// "Test now" (11 Dec): once, from now, for the time chosen. "Agents wait": the test has the model to itself until the
// end (the model guard holds the household's requests; gateway/model_guard.py Hold), so its runs are undisturbed.
// "Agents first": as at night, an agent that needs the model goes first.
const HOURS = [['2', '2 hours'], ['4', '4 hours'], ['8', '8 hours'], ['until', 'Until a time']];
function nowSheet(v, repaint) {
  const pick = { hours: '4', agents: 'wait' };
  const at = new Date(Date.now() + 4 * 3600 * 1000);
  const until = h('input', { type: 'time', name: 'until', 'aria-label': 'Until', value: `${String(at.getHours()).padStart(2, '0')}:00`, required: '' });
  const untilRow = setRow({ title: 'Until', control: until, cls: 'tg-until' });
  untilRow.hidden = true;
  const form = h('div', { class: 'st-list tg-now' },
    setRow({ title: 'For', control: choice({ name: 'tg-hours', label: 'For', value: pick.hours, options: HOURS.map(([value, label]) => ({ value, label })),
      onPick: (x) => { pick.hours = x; untilRow.hidden = x !== 'until'; } }) }),
    untilRow,
    setRow({ title: 'Agents', control: choice({ name: 'tg-agents', label: 'Agents', value: pick.agents,
      options: [{ value: 'wait', label: 'Agents wait', short: 'The test has the model to itself' }, { value: 'first', label: 'Agents first', short: 'As at night' }],
      onPick: (x) => { pick.agents = x; } }),
      more: ['Agents wait: the test has the model to itself until the end. Messages are answered when it ends, and the house speaker says so.',
        'Agents first: an agent that needs the model goes first, as at night, and the test waits.'].map((t) => h('p', {}, t)) }));
  formSheet({ title: 'Test now', save: 'Start', cls: 'cost-sheet tg-now-sheet', ready: () => pick.hours !== 'until' || !!until.value, body: [form],
    onSave: async () => {
      const r = await send('POST', `${PATH}/now`, { ...(pick.hours === 'until' ? { until: until.value } : { hours: Number(pick.hours) }), alone: pick.agents === 'wait' });
      if (!r.ok) return r.out.error || 'That did not start just now.';
      repaint();
      return true;
    } });
}

// What the running night is at (11 Dec): which model, which check, for how long, and the signs so far.
const SIGN = { timeouts: 'timeouts', dropped: 'dropped', raw_tool_calls: 'tool calls not understood', cut: 'replies cut short', gave_way: 'gave way to the household' };
export function liveWords(l) {
  if (!l) return '';
  const signs = Object.entries(l.signs || {}).filter(([k, n]) => n && SIGN[k]).map(([k, n]) => `${SIGN[k]} ${n}`);
  const what = l.phase === 'waiting' ? 'waiting for the agents to finish' : l.phase === 'screening' ? `first short test · ${mins(l.seconds || 0)}`
    : `${l.suite ? SUITE[l.suite] || l.suite : 'starting'} · ${mins(l.seconds || 0)}`;
  return [modelName(l.model), what, l.run && l.runs ? `run ${l.run} of ${l.runs}` : '', ...signs].filter(Boolean).join(' · ');
}

export function testingGroundCard(v, repaint) {
  const s = v.settings;
  const status = h('p', { class: 'when', role: 'status' });
  // The row keeps its own state (settings as last saved, and as shown): a day or the switch is shown at once and saved
  // at once, in place, so the page keeps its place and the focus stays on the button just pressed.
  let confirmed = { ...s }, pending = 0, chain = Promise.resolve();
  const cur = () => v.settings;
  const pill = h('span', { class: 'status' });
  const next = h('p', { class: 'when tg-next' });
  const days = h('div', { class: 'tg-days', role: 'group', 'aria-label': 'Nights' });
  const dayBtns = SHORT_DAY.map((d, i) => h('button', { type: 'button', class: 'tg-day', 'aria-pressed': 'false', 'aria-label': v.days[i],
    onclick: () => tapDay(i) }, d));
  days.append(...dayBtns);
  let sw, row;
  const draw = () => {
    const c = cur(), on = nightsOf(c);
    dayBtns.forEach((b, i) => b.setAttribute('aria-pressed', String(on.includes(i))));
    days.classList.toggle('off', !c.on);
    sw.input.checked = !!c.on;
    const short = row && row.querySelector('.st-short');
    if (short) short.textContent = nightLine(c);
    pill.className = `status ${c.on ? 'up' : 'down'}`;
    pill.textContent = v.running ? 'Testing now' : c.on ? 'On' : 'Off';
    next.textContent = c.on && v.next ? `Next: ${when(v.next)}, against ${modelName(v.current)}` : '';
    next.hidden = !next.textContent;
  };
  const save = (change) => {
    v.settings = { ...cur(), ...change };
    draw();
    status.textContent = '';
    pending++;
    chain = chain.then(async () => {
      const r = await send('PUT', PATH, { ...cur() });
      pending--;
      if (!r.ok) { v.settings = { ...confirmed }; status.textContent = r.out.error || 'That did not save just now.'; draw(); return; }
      confirmed = { ...r.out.settings };
      if (!pending) { Object.assign(v, r.out); draw(); }
    });
    return chain;
  };
  // A day tapped: that night is set or unset. The last one cannot be unset: the switch goes off, the day is kept.
  // Tapped while the switch is off, it comes on with that day set (when a candidate is picked to test).
  const tapDay = (i) => {
    const c = cur(), set = nightsOf(c), has = set.includes(i);
    if (has && c.on && set.length === 1) return save({ on: false });
    if (has && !c.on) return c.candidates.length ? save({ on: true }) : settingsSheet(v, repaint, { turnOn: true });
    const nights = (has ? set.filter((n) => n !== i) : [...set, i]).sort((a, b) => a - b);
    return save({ nights, ...(c.on || !c.candidates.length ? {} : { on: true }) });
  };
  sw = toggle({ label: 'Test at night', checked: s.on, onChange: async (checked) => {
    if (checked && !cur().candidates.length) { sw.input.checked = false; settingsSheet(v, repaint, { turnOn: true }); return; }
    save({ on: checked });
  } });
  const about = { lines: ['On the nights set, the agents\' model and each candidate answer the same checks in turn, on a test agent: the real agents are not touched.',
    'It waits until no agent is answering, skips the night when the AI computer is off or a game is running, and is over by the end time. An agent that needs the model during the test goes first.',
    'Each candidate has a first short test: it must load, answer, call a tool, and not be far slower than the model in use. One that fails is skipped. A run is also stopped early when it is clearly failing or far too slow, so one model cannot take the night.',
    `A candidate meets the bar when it passes at least ${num(s.as_good)}% as many checks and replies ${num(s.faster)} times as fast, or passes ${num(s.better_by)} points more of the checks and replies at least ${num(s.not_slower)} times as fast. A leak of something private rules it out.`,
    'When one does, an admin is asked to approve the switch. Nothing switches by itself.',
    'Test now runs it once at any hour, for the time you choose. With Agents wait the test has the model to itself: messages are answered when it ends.',
    `A difference smaller than a model's own runs differ among themselves counts as none, and no switch is proposed on fewer than ${MIN_RUNS} runs of each, or 2 when the answer is clear. Runs of earlier nights count too, while the AI computer's software is the same.`] };
  // One night on its own (9 Dec): the next window, whatever the nights set, and with the nightly test off.
  const tonight = async (on) => {
    const r = await send('POST', `${PATH}/tonight`, { on });
    if (!r.ok) { status.textContent = r.out.error || 'That did not work just now.'; return; }
    repaint();
  };
  // The running test ended cleanly: its record kept, the test agent taken down, the model given back to the agents.
  const stop = async () => {
    if (!await ask({ title: 'Stop the test?', yes: 'Stop' })) return;
    const r = await send('POST', `${PATH}/stop`);
    if (!r.ok) { status.textContent = r.out.error || 'That did not work just now.'; return; }
    repaint();
  };
  const liveShort = [v.alone_until ? `Agents wait until ${clockTime(v.alone_until)}` : '', v.stopping ? 'Stopping' : liveWords(v.live)].filter(Boolean).join(' · ');
  const p = v.proposal;
  const afterSwitch = v.switched && !s.candidates.length;
  row = setRow({ title: 'Test at night', short: nightLine(s), control: sw, after: [days], cls: 'tg-night-row' });
  draw();
  const tonightBtn = v.running ? null : h('button', { type: 'button', class: 'btn ghost tg-tonight', ...(s.candidates.length ? {} : { disabled: '' }),
    title: v.tonight ? `Set: starts ${s.start}, when no agent is answering` : `Once, from ${s.start}`, onclick: () => tonight(!v.tonight) }, v.tonight ? 'Cancel' : 'Test tonight');
  const nowBtn = v.running ? null : h('button', { type: 'button', class: 'btn ghost tg-now-btn', ...(s.candidates.length ? {} : { disabled: '' }), onclick: () => nowSheet(v, repaint) }, 'Test now');
  const earlier = v.history.length ? h('details', { class: 'tg-history tg-earlier' },
    h('summary', {}, h('span', { class: 'st-title' }, 'Earlier nights'), h('span', { class: 'when' }, `${v.history.length} night${v.history.length === 1 ? '' : 's'} · last ${when(v.history[0].started) || v.history[0].night}`),
      h('span', { class: 'btn ghost tg-show' }, 'Show')),
    h('ul', { class: 'pc-models' }, v.history.map(nightRow)))
    : h('p', { class: 'when' }, 'No night has run yet.');
  const side = h('div', { class: 'st-list tg-rows' },
    v.running && (v.live || v.alone_until || v.stopping) ? setRow({ title: 'Testing now', short: liveShort, cls: 'tg-live',
      control: v.stopping ? null : h('button', { type: 'button', class: 'btn ghost tg-stop', onclick: stop }, 'Stop') }) : null,
    row,
    setRow({ title: 'Candidates', short: s.candidates.length ? s.candidates.map(modelName).join(', ') : (afterSwitch ? 'Pick the next one, or leave it off' : 'None picked'),
      control: h('button', { type: 'button', class: 'btn ghost', onclick: () => settingsSheet(v, repaint) }, afterSwitch ? 'Pick the next' : 'Change') }),
    setRow({ title: 'Checks and the bar', short: `${checksWords(v)} · ${barWords(s)}`,
      control: h('button', { type: 'button', class: 'btn ghost tg-settings', onclick: () => settingsSheet(v, repaint) }, 'Settings') }));
  const lead = [p ? proposalBlock(p, repaint, status) : null,
    afterSwitch && !(p && p.state === 'approved') ? h('p', { class: 'when' }, `The agents now use ${modelName(v.switched.to)}.`) : null];
  const sofar = standing(v);
  return panel({ id: 'ground', title: 'Testing ground', cols: 7, sub: 'Is there a better model?', label: 'Testing ground', cls: 'm-tg', why: about.lines,
    acts: [pill, tonightBtn, nowBtn],
    body: [...lead, h('div', { class: `tg-grid${sofar ? '' : ' tg-solo'}` }, sofar, h('div', { class: 'tg-side' }, side, next, earlier)), status] });
}

// The card, or nothing: only whoever manages Logos may read it.
export async function testingGround(repaint) {
  let v;
  try { v = await getJSON(PATH); } catch (e) { return null; }
  return testingGroundCard(v, repaint);
}
