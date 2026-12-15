// Settings › Model improvement (15 Dec, gateway/model_improvement.py, docs/model-improvement.md): one optional feature,
// off on every install, like Metrics. On, a stronger model reviews each finished test night and proposes model fixes
// (shown on Models › Manage › Model fixes, each with Approve or Reject), and the next test night proves each approved
// one with and without it. The only choice here is the reviewer: Claude Code on another machine, or a paid model from
// this server (then its model and monthly limit, the key being in models.env). How to set each up is behind the ⓘ.
// For whoever manages the models.
import { h, api, getJSON, loading, emptyState, clockTime } from './util.js';
import { group, setRow, toggle, choice, slot, intro } from './setting.js';
import { holdPlace } from './models.js';

const PATH = '/api/v2/models/improvement';
const BACKENDS = [
  { value: 'claude-code', label: 'Claude Code', short: 'On another machine that has it' },
  { value: 'api', label: 'Paid model', short: 'From this server, with an API key' },
];
const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const when = (ts) => { const d = new Date(ts * 1000); return `${d.getDate()} ${MONTH[d.getMonth()]} ${clockTime(ts)}`; };

export function backendWord(b) { return (BACKENDS.find((x) => x.value === b) || { label: b }).label; }

export async function improvementSummary(v) {
  const d = await getJSON(PATH);
  return v(d.on ? `On · ${backendWord(d.backend)}` : 'Off');
}

const SETUP = {
  'claude-code': [
    'On a machine that is always on and has the Claude Code CLI signed in, with ssh to this server: scripts/logos-model-review install-timer --host user@this-server.',
    'Every 15 minutes it asks this server for a finished test night that has no review, and only then runs the review. The CLI gets no tools: it reads the night and answers.',
    'Its log is on that machine: ~/.local/state/logos/model-review.log.',
  ],
  api: [
    'Put the provider\'s key in models.env, in Logos\' settings folder on this server (ANTHROPIC_API_KEY=…, readable by its owner only).',
    'This server runs the review itself once a test night has finished. The agents still never use a paid model.',
  ],
};

export function improvementPage() {
  const box = slot(loading());
  const msg = h('p', { class: 'when', role: 'status' });
  const top = intro({ title: 'Model improvement', short: 'A stronger model reviews each test night and proposes model fixes.',
    more: ['The fixes it proposes wait on Models › Manage › Model fixes for Approve or Reject. The next test night runs the model with and without each approved fix, and keeps it only if it clearly helps.',
      'It can only propose the fixes Logos applies from settings (sampling, presence penalty, thinking levels, the loop watch, the cost of a picture, healing tool calls). Anything else goes on the backlog as something to build.'] });
  const put = async (body) => {
    const r = await api(PATH, { method: 'PUT', body }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { msg.textContent = out.error || 'That did not save just now.'; return null; }
    msg.textContent = '';
    return out;
  };
  function rows(d) {
    const sw = toggle({ label: 'Model improvement', checked: d.on, onChange: async (on) => {
      const got = await put({ on });
      if (!got) { sw.input.checked = !on; return; }
      draw(got, true);
    } });
    const out = [setRow({ title: 'Model improvement', short: d.on ? 'On' : 'Off',
      keep: d.on ? ['Test results leave this server for the reviewer: never a chat, a brain or mail.'] : [], control: sw, cls: 'mi-switch' })];
    if (!d.on) return out;
    const pick = choice({ name: 'mi-backend', label: 'Reviewer', options: BACKENDS, value: d.backend, onPick: async (b) => {
      const got = await put({ backend: b });
      if (got) draw(got, true); else if (pick.setValue) pick.setValue(d.backend);
    } });
    out.push(setRow({ title: 'Reviewer', short: (BACKENDS.find((x) => x.value === d.backend) || {}).short || '',
      more: SETUP[d.backend] || [], control: pick, cls: 'mi-backend' }));
    if (d.backend === 'api') {
      const model = h('input', { type: 'text', class: 'st-input mi-model', value: d.api_model, 'aria-label': 'Paid model', spellcheck: 'false', autocomplete: 'off' });
      model.addEventListener('change', async () => { const got = await put({ api_model: model.value.trim() }); if (got) draw(got, true); else model.value = d.api_model; });
      out.push(setRow({ title: 'Model', short: 'provider/model', more: ['Anthropic, OpenAI or OpenRouter, written provider/model, e.g. anthropic/claude-sonnet-5-5.'], control: model, cls: 'mi-model-row' }));
      const cap = h('input', { type: 'number', class: 'st-input mi-cap', min: '0', max: '100', step: '1', value: String(d.api_monthly_usd), 'aria-label': 'Monthly limit in dollars' });
      cap.addEventListener('change', async () => { const got = await put({ api_monthly_usd: Number(cap.value) }); if (got) draw(got, true); else cap.value = String(d.api_monthly_usd); });
      out.push(setRow({ title: 'Monthly limit', short: `$${Number(d.api_spent_usd || 0).toFixed(2)} spent this month`, keep: ['A review that could go past it is not sent.'], control: cap, cls: 'mi-cap-row' }));
      out.push(setRow({ title: 'Key', short: d.api_key ? 'In models.env' : 'Missing', keep: d.api_key ? [] : ['No review runs until the key is in models.env.'],
        more: SETUP.api, cls: `mi-key${d.api_key ? '' : ' mi-missing'}` }));
    }
    out.push(setRow({ title: 'Last review', short: d.last_review ? `${when(d.last_review.at)} · ${backendWord(d.last_review.backend)}` : 'None yet', cls: 'mi-last' }));
    return out;
  }
  function draw(d, keepPlace) {
    const fill = () => box.fill(group('', { label: 'Model improvement', after: msg }, ...rows(d)));
    const root = msg.closest('.st-blocks');
    if (keepPlace && root) holdPlace(root, fill); else fill();
  }
  getJSON(PATH).then((d) => draw(d, false))
    .catch(() => box.fill(emptyState({ icon: 'lock', heading: 'Only whoever manages the models can set this', action: { admin: true } })));
  return [top, ...box.nodes];
}

