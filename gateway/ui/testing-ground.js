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

function settingsSheet(v, repaint, { turnOn = false } = {}) {
  const s = v.settings;
  const boxes = v.offered.map((id) => h('label', { class: 'tg-cand' },
    h('input', { type: 'checkbox', name: 'cand', value: id, ...(s.candidates.includes(id) ? { checked: '' } : {}) }), ` ${modelName(id)}`));
  const field = (label, el) => h('label', {}, h('span', { class: 'when' }, label), el);
  const form = h('div', { class: 'cost-form tg-form' },
    h('fieldset', { class: 'wide' }, h('legend', { class: 'when' }, 'Candidates'),
      boxes.length ? boxes : h('p', { class: 'when' }, 'The PC offers no other model yet: add one under Model PC.')),
    field('Night', h('select', { name: 'night' }, v.days.map((d, i) => h('option', { value: i, ...(i === s.night ? { selected: '' } : {}) }, `${d} night`)))),
    field('Start', h('input', { type: 'time', name: 'start', value: s.start, required: '' })),
    field('No new run after', h('input', { type: 'time', name: 'end', value: s.end, required: '' })),
    field('Rounds', h('input', { type: 'number', name: 'rounds', value: s.rounds, min: 1, max: 4, inputmode: 'numeric' })));
  const val = (n) => form.querySelector(`[name="${n}"]`).value;
  formSheet({ title: 'Testing ground', cls: 'cost-sheet tg-sheet', ready: turnOn ? () => true : null, body: [form],
    onSave: async () => {
      const body = { on: turnOn || s.on, candidates: [...form.querySelectorAll('[name="cand"]:checked')].map((b) => b.value),
        night: Number(val('night')), start: val('start'), end: val('end'), rounds: Number(val('rounds')) };
      const r = await send('PUT', PATH, body);
      if (!r.ok) return r.out.error || 'That did not save just now.';
      repaint();
      return true;
    } });
}

export function testingGroundCard(v, repaint) {
  const s = v.settings;
  const status = h('p', { class: 'when', role: 'status' });
  const sw = toggle({ label: 'Test weekly', checked: s.on, onChange: async (checked) => {
    if (checked && !s.candidates.length) { sw.input.checked = false; settingsSheet(v, repaint, { turnOn: true }); return; }
    const r = await send('PUT', PATH, { ...s, on: checked });
    if (!r.ok) { sw.input.checked = !checked; status.textContent = r.out.error || 'That did not save just now.'; return; }
    repaint();
  } });
  const about = tip('the testing ground', 'Once a week at night, the agents\' model and each candidate answer the same checks in turn, on a test agent: the real agents are not touched.',
    'It waits until no agent is answering, skips the night when the AI computer is off or a game is running, and starts no new run after the end time.',
    'A candidate meets the bar when it passes at least 95% as many checks and replies 1.5 times as fast, or passes clearly more checks and is not slower. A leak of something private rules it out.',
    'When one does, an admin is asked to approve the switch. Nothing switches by itself.');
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
        setRow({ title: 'Test weekly', short: `${v.window} · ${s.rounds} round${s.rounds === 1 ? '' : 's'}`, control: sw }),
        setRow({ title: 'Candidates', short: s.candidates.length ? s.candidates.map(modelName).join(', ') : (afterSwitch ? 'Pick the next one, or leave it off' : 'None picked'),
          control: h('button', { type: 'button', class: 'btn ghost', onclick: () => settingsSheet(v, repaint) }, afterSwitch ? 'Pick the next' : 'Change') })),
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
  if (node) node.dataset.summary = v.running ? 'Testing now' : v.settings && v.settings.on ? 'On: tests weekly at night' : 'Off';
  return node;
}
