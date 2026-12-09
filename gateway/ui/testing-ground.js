// Models › Testing ground (7 Dec, gateway/testing_ground.py, docs/model-testing-ground.md): once a week at night the
// agents' model is tested against candidates the model PC offers. When one meets the bar, an admin is asked to switch
// (propose, test, approve: nothing switches by itself). For whoever manages Logos.
import { h, api, getJSON, modelName, ask, formSheet } from './util.js';
import { tip, setRow, toggle } from './setting.js';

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

function nightRow(r) {
  const v = r.verdict || {};
  const files = Object.entries(r.results || {}).flatMap(([m, fs]) => fs.map((f, i) => [m, f, i]));
  return h('li', { class: 'pc-model tg-night' },
    h('div', {},
      h('strong', {}, when(r.started) || r.night),
      r.outcome === 'skipped' ? h('div', { class: 'when' }, `Skipped: ${r.reason || 'no run finished'}`) : null,
      ...[r.current, ...(r.candidates || [])].filter((m) => v.models && v.models[m]).map((m) => h('div', { class: 'when tg-score' }, modelLine(m, v.models[m]))),
      v.summary ? h('div', { class: 'tg-verdict' }, v.summary) : null,
      (r.notes || []).map((n) => h('div', { class: 'when' }, n)),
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
    h('h3', {}, p.title || `Switch the agents to ${modelName(p.candidate)}?`, ' ', about.btn), about.more,
    p.summary ? h('p', {}, p.summary) : null,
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

// The settings (9 Dec: "far more configuration possibilities"): who is tested, on which nights, which checks, and the
// bar a candidate has to meet. One sheet, in that order.
function settingsSheet(v, repaint, { turnOn = false } = {}) {
  const s = v.settings;
  const nights = s.nights && s.nights.length ? s.nights : [s.night];
  const picked = s.suites && s.suites.length ? s.suites : (v.suites_all || []);
  const box = (name, value, label, on, cls = 'tg-cand') => h('label', { class: cls },
    h('input', { type: 'checkbox', name, value, ...(on ? { checked: '' } : {}) }), ` ${label}`);
  const boxes = v.offered.map((id) => box('cand', id, modelName(id), s.candidates.includes(id)));
  const field = (label, el) => h('label', {}, h('span', { class: 'when' }, label), el);
  const number = (name, value, min, max, step) => h('input', { type: 'number', name, value, min, max, step, inputmode: 'decimal', required: '' });
  const form = h('div', { class: 'cost-form tg-form' },
    h('fieldset', { class: 'wide' }, h('legend', { class: 'when' }, 'Candidates'),
      boxes.length ? boxes : h('p', { class: 'when' }, 'The PC offers no other model yet: add one under Model PC.')),
    h('fieldset', { class: 'wide tg-nights' }, h('legend', { class: 'when' }, 'Nights'),
      h('div', { class: 'tg-picks' }, v.days.map((d, i) => box('night', i, d.slice(0, 3), nights.includes(i), 'tg-pick')))),
    field('Start', h('input', { type: 'time', name: 'start', value: s.start, required: '' })),
    field('No new run after', h('input', { type: 'time', name: 'end', value: s.end, required: '' })),
    field('Rounds', h('input', { type: 'number', name: 'rounds', value: s.rounds, min: 1, max: 4, inputmode: 'numeric' })),
    h('fieldset', { class: 'wide tg-suites' }, h('legend', { class: 'when' }, 'Checks'),
      h('div', { class: 'tg-picks' }, (v.suites_all || []).map((id) => box('suite', id, SUITE[id] || id, picked.includes(id), 'tg-pick')))),
    h('fieldset', { class: 'wide tg-bar' }, h('legend', { class: 'when' }, 'The bar: faster'),
      h('div', { class: 'tg-pair' }, field('As good as (% of its checks)', number('as_good', s.as_good, 50, 100, 1)),
        field('and faster by (times)', number('faster', s.faster, 1, 5, 0.1)))),
    h('fieldset', { class: 'wide tg-bar' }, h('legend', { class: 'when' }, 'The bar: better'),
      h('div', { class: 'tg-pair' }, field('Better by (points)', number('better_by', s.better_by, 1, 30, 1)),
        field('and at least this fast (times)', number('not_slower', s.not_slower, 0.2, 1, 0.1)))));
  const val = (n) => form.querySelector(`[name="${n}"]`).value;
  const all = (n) => [...form.querySelectorAll(`[name="${n}"]:checked`)].map((b) => b.value);
  formSheet({ title: 'Testing ground', cls: 'cost-sheet tg-sheet', ready: turnOn ? () => true : null, body: [form],
    onSave: async () => {
      const body = { on: turnOn || s.on, candidates: all('cand'), nights: all('night').map(Number), start: val('start'), end: val('end'),
        rounds: Number(val('rounds')), suites: all('suite'), as_good: Number(val('as_good')), faster: Number(val('faster')),
        better_by: Number(val('better_by')), not_slower: Number(val('not_slower')) };
      const r = await send('PUT', PATH, body);
      if (!r.ok) return r.out.error || 'That did not save just now.';
      repaint();
      return true;
    } });
}

export function testingGroundCard(v, repaint) {
  const s = v.settings;
  const status = h('p', { class: 'when', role: 'status' });
  const sw = toggle({ label: 'Test at night', checked: s.on, onChange: async (checked) => {
    if (checked && !s.candidates.length) { sw.input.checked = false; settingsSheet(v, repaint, { turnOn: true }); return; }
    const r = await send('PUT', PATH, { ...s, on: checked });
    if (!r.ok) { sw.input.checked = !checked; status.textContent = r.out.error || 'That did not save just now.'; return; }
    repaint();
  } });
  const about = tip('the testing ground', 'On the nights set, the agents\' model and each candidate answer the same checks in turn, on a test agent: the real agents are not touched.',
    'It waits until no agent is answering, skips the night when the AI computer is off or a game is running, and starts no new run after the end time.',
    `A candidate meets the bar when it passes at least ${num(s.as_good)}% as many checks and replies ${num(s.faster)} times as fast, or passes ${num(s.better_by)} points more of the checks and replies at least ${num(s.not_slower)} times as fast. A leak of something private rules it out.`,
    'When one does, an admin is asked to approve the switch. Nothing switches by itself.');
  // One night on its own (9 Dec): the next window, whatever the nights set, and with the nightly test off.
  const tonight = async (on) => {
    const r = await send('POST', `${PATH}/tonight`, { on });
    if (!r.ok) { status.textContent = r.out.error || 'That did not work just now.'; return; }
    repaint();
  };
  const p = v.proposal;
  const afterSwitch = v.switched && !s.candidates.length;
  return h('section', { 'aria-label': 'Testing ground' },
    h('div', { class: 'card m-tg' },
      h('p', { class: 'label' }, 'Testing ground'),
      h('div', { class: 'card-title' }, h('h2', {}, 'Is there a better model? ', about.btn),
        h('span', { class: `status ${s.on ? 'up' : 'down'}` }, v.running ? 'Testing now' : s.on ? 'On' : 'Off')),
      about.more,
      p ? proposalBlock(p, repaint, status) : null,
      afterSwitch && !(p && p.state === 'approved') ? h('p', { class: 'when' }, `The agents now use ${modelName(v.switched.to)}.`) : null,
      h('div', { class: 'st-list' },
        setRow({ title: 'Test at night', short: `${v.window} · ${s.rounds} round${s.rounds === 1 ? '' : 's'}`, control: sw }),
        setRow({ title: 'Candidates', short: s.candidates.length ? s.candidates.map(modelName).join(', ') : (afterSwitch ? 'Pick the next one, or leave it off' : 'None picked'),
          control: h('button', { type: 'button', class: 'btn ghost', onclick: () => settingsSheet(v, repaint) }, afterSwitch ? 'Pick the next' : 'Change') }),
        setRow({ title: 'Checks and the bar', short: `${checksWords(v)} · ${barWords(s)}`,
          control: h('button', { type: 'button', class: 'btn ghost tg-settings', onclick: () => settingsSheet(v, repaint) }, 'Settings') }),
        v.running ? null : setRow({ title: 'Test tonight', short: v.tonight ? `Set: starts ${s.start}, when no agent is answering` : `Once, from ${s.start}`,
          control: h('button', { type: 'button', class: 'btn ghost tg-tonight', ...(s.candidates.length ? {} : { disabled: '' }), onclick: () => tonight(!v.tonight) },
            v.tonight ? 'Cancel' : 'Test tonight') })),
      s.on && v.next ? h('p', { class: 'when tg-next' }, `Next: ${when(v.next)}, against ${modelName(v.current)}`) : null,
      v.history.length ? h('div', { class: 'tg-history' }, h('h3', {}, 'Last night'), h('ul', { class: 'pc-models' }, v.history.slice(0, 1).map(nightRow)),
        v.history.length > 1 ? h('details', { class: 'tg-earlier' }, h('summary', {}, `${v.history.length - 1} earlier night${v.history.length === 2 ? '' : 's'}`),
          h('ul', { class: 'pc-models' }, v.history.slice(1).map(nightRow))) : null)
        : h('p', { class: 'when' }, 'No night has run yet.'),
      status));
}

// The card, or nothing: only whoever manages Logos may read it.
export async function testingGround(repaint) {
  let v;
  try { v = await getJSON(PATH); } catch (e) { return null; }
  const node = testingGroundCard(v, repaint);
  if (node) node.dataset.summary = v.running ? 'Testing now' : v.tonight ? 'Testing tonight' : v.settings && v.settings.on ? `On: ${v.window}` : 'Off';
  return node;
}
