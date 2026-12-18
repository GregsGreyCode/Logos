// Models › Manage › Model fixes, its first panel (it was a Settings page until 16 Dec: its proposals are on this page,
// so its switch is too; gateway/model_improvement.py, docs/model-improvement.md): one optional feature, off on every install. On, a stronger model reviews each finished test night and proposes model fixes
// (shown on Models › Manage › Model fixes, each with Approve or Reject), and the next test night proves each approved
// one with and without it. The only choice here is the reviewer: Claude Code on another machine, or a paid model from
// this server (then its model, its monthly limit and its key, which is saved from here and never shown again). Claude
// Code's row says when that machine last asked for work; the last review says what it proposed and links to Model
// fixes. How to set each up is behind the ⓘ.
// For whoever manages the models.
import { h, api, getJSON, loading, emptyState, clockTime } from './util.js';
import { group, setRow, toggle, choice, slot } from './setting.js';

const PATH = '/api/v2/models/improvement';
const BACKENDS = [
  { value: 'claude-code', label: 'Claude Code', short: 'On another machine that has it' },
  { value: 'api', label: 'Paid model', short: 'From this server, with an API key' },
];
const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const STALE = 45 * 60;        // the reviewer asks every 15 minutes: three missed and it is said in view
const count = (n, one) => `${n} ${one}${n === 1 ? '' : 'es'}`;
function seenWords(ts) {
  if (!ts) return { short: 'On another machine that has it', keep: ['It has not asked for a night to review yet.'] };
  const ago = Math.max(0, Date.now() / 1000 - ts);
  if (ago > STALE) return { short: 'On another machine that has it', keep: [`Not seen since ${when(ts)}.`] };
  const m = Math.round(ago / 60);
  return { short: m < 1 ? 'Asked for work just now' : `Asked for work ${m} min ago`, keep: [] };
}
function when(ts) { const d = new Date(ts * 1000); return `${d.getDate()} ${MONTH[d.getMonth()]} ${clockTime(ts)}`; }

export function backendWord(b) { return (BACKENDS.find((x) => x.value === b) || { label: b }).label; }

const SETUP = {
  'claude-code': [
    'On a machine that is always on and has the Claude Code CLI signed in, with ssh to this server: scripts/logos-model-review install-timer --host user@this-server.',
    'Every 15 minutes it asks this server for a finished test night that has no review, and only then runs the review. The CLI gets no tools: it reads the night and answers.',
    'Its log is on that machine: ~/.local/state/logos/model-review.log.',
  ],
  api: [
    'The provider\'s key is saved in models.env, in Logos\' settings folder on this server, readable by its owner only. It is never shown again.',
    'This server runs the review itself once a test night has finished. The agents still never use a paid model.',
  ],
};

const ABOUT = ['The fixes it proposes show under each model here, as Proposed, for Approve or Reject. The next test night runs the model with and without each approved fix, and keeps it only if it clearly helps.',
  'It can only propose the fixes Logos applies from settings (sampling, presence penalty, thinking levels, the loop watch, the cost of a picture, healing tool calls). Anything else goes on the backlog as something to build.'];

// The panel's rows. `onChange`: called once the switch or the reviewer is saved (the page draws its proposals again).
export function improvementRows({ onChange = null } = {}) {
  const box = slot(loading());
  const msg = h('p', { class: 'when', role: 'status' });
  const put = async (body) => {
    const r = await api(PATH, { method: 'PUT', body }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { msg.textContent = out.error || 'That did not save just now.'; return null; }
    msg.textContent = '';
    return out;
  };
  function rows(d) {
    const sw = toggle({ label: 'Review each test night', checked: d.on, onChange: async (on) => {
      const got = await put({ on });
      if (!got) { sw.input.checked = !on; return; }
      draw(got, true);
      if (onChange) onChange();
    } });
    const out = [setRow({ title: 'Review each test night', short: 'A stronger model reviews each test night and proposes model fixes.', more: ABOUT,
      keep: d.on ? ['Test results leave this server for the reviewer: never a chat, a brain or mail.'] : [], control: sw, cls: 'mi-switch' })];
    if (!d.on) return out;
    const pick = choice({ name: 'mi-backend', label: 'Reviewer', options: BACKENDS, value: d.backend, onPick: async (b) => {
      const got = await put({ backend: b });
      if (got) draw(got, true); else if (pick.setValue) pick.setValue(d.backend);
    } });
    const seen = d.backend === 'claude-code' ? seenWords(d.reviewer_seen) : { short: (BACKENDS.find((x) => x.value === d.backend) || {}).short || '', keep: [] };
    out.push(setRow({ title: 'Reviewer', short: seen.short, keep: seen.keep,
      more: SETUP[d.backend] || [], control: pick, cls: `mi-backend${seen.keep.length ? ' mi-missing' : ''}` }));
    if (d.backend === 'api') {
      const model = h('input', { type: 'text', class: 'st-input mi-model', value: d.api_model, 'aria-label': 'Paid model', spellcheck: 'false', autocomplete: 'off' });
      model.addEventListener('change', async () => { const got = await put({ api_model: model.value.trim() }); if (got) draw(got, true); else model.value = d.api_model; });
      out.push(setRow({ title: 'Model', short: 'provider/model', more: ['Anthropic, OpenAI or OpenRouter, written provider/model, e.g. anthropic/claude-sonnet-5-5.'], control: model, cls: 'mi-model-row' }));
      const cap = h('input', { type: 'number', class: 'st-input mi-cap', min: '0', max: '100', step: '1', value: String(d.api_monthly_usd), 'aria-label': 'Monthly limit in dollars' });
      cap.addEventListener('change', async () => { const got = await put({ api_monthly_usd: Number(cap.value) }); if (got) draw(got, true); else cap.value = String(d.api_monthly_usd); });
      out.push(setRow({ title: 'Monthly limit', short: `$${Number(d.api_spent_usd || 0).toFixed(2)} spent this month`, keep: ['A review that could go past it is not sent.'], control: cap, cls: 'mi-cap-row' }));
      const key = h('input', { type: 'password', class: 'st-input mi-key-input', 'aria-label': 'Key', autocomplete: 'off', spellcheck: 'false',
        placeholder: d.api_key ? 'Replace the key' : 'Paste the key' });
      key.addEventListener('change', async () => {
        if (!key.value.trim()) return;
        const got = await put({ api_key: key.value.trim() });
        if (got) draw(got, true);
      });
      out.push(setRow({ title: 'Key', short: d.api_key ? 'Saved' : 'Missing', keep: d.api_key ? [] : ['No review runs until a key is saved.'],
        more: SETUP.api, control: key, cls: `mi-key${d.api_key ? '' : ' mi-missing'}` }));
    }
    const lr = d.last_review;
    const found = lr ? [lr.proposed ? `${count(lr.proposed, 'fix')} proposed` : 'nothing proposed', lr.needs_building ? `${lr.needs_building} to build` : ''].filter(Boolean).join(', ') : '';
    out.push(setRow({ title: 'Last review', short: lr ? `${when(lr.at)} · ${found}` : 'None yet', cls: 'mi-last' }));
    // 17 Dec: a PC setting the review suggests (n_cpu_moe and the like): the exact change, made by hand on Models ›
    // Model PC or not at all; Logos never makes it.
    // 18 Dec: a candidate's PC setting that the agents' model has by now: never made by Logos, only suggested.
    for (const s of [...((lr && lr.pc_suggestions) || []), ...(d.config_suggestions || [])]) {
      out.push(setRow({ title: `Suggested: ${s.setting} ${s.value} for ${s.model}`,
        short: `Now ${s.now == null ? 'none' : s.now} · change it on Models › Model PC`,
        more: [s.title, s.evidence].filter(Boolean), cls: 'mi-pc-suggest' }));
    }
    return out;
  }
  function draw(d) {
    box.fill(group('', { label: 'Model improvement', after: msg }, ...rows(d)));
  }
  getJSON(PATH).then((d) => draw(d, false))
    .catch(() => box.fill(emptyState({ icon: 'lock', heading: 'Only whoever manages the models can set this', action: { admin: true } })));
  return box.nodes;
}

