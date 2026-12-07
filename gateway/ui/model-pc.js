// Models › Model PC (7 Dec): the models the model PC serves and their settings, kept in Logos
// (gateway/model_pc.py, docs/model-pc.md). The PC's watcher asks Logos every 10 seconds, writes llama-swap's
// config.yaml from this list and restarts llama-swap when it changed, so nothing is typed on the PC. For whoever
// manages Logos. Logos sends settings, never a command: the page says so where a model is changed.
import { h, api, getJSON, modelName, ask, formSheet } from './util.js';
import { tip } from './setting.js';

const PATH = '/api/v2/models/pc';
const count = (n) => Number(n || 0).toLocaleString();
const THINKING = { default: 'the model\'s own', off: 'off', low: 'low', high: 'high', xhigh: 'extra high' };
const base = (p) => String(p || '').split(/[\\/]/).pop();
const gb = (n) => `${(Number(n || 0) / 2 ** 30).toFixed(1)} GB`;

// The explanations are behind an ⓘ, as on the Settings pages (7 Dec: the card and its sheets read as walls of text):
// the button, and the words it opens in place. What warns of a loss stays in view where it is said.
export const info = tip;

async function send(method, path, body) {
  const r = await api(path, { method, body }).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  return { ok: !!(r && r.ok), out };
}

// One sentence: is the PC there, and has it done what the list says.
export function pcStatus(v, now = Date.now() / 1000) {
  if (!v.linked) return { level: 'down', text: 'Not linked' };
  if (!v.seen_at) return { level: 'down', text: 'Linked; the PC has not called yet' };
  const s = Math.max(0, Math.round(now - v.seen_at));
  const ago = s < 90 ? `${s} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
  if (!v.heard) return { level: 'down', text: `Not heard from since ${ago}: the PC is off, or its watcher is not running` };
  if (v.game) return { level: 'paid', text: `A game is running on the PC, so the model is off (heard ${ago})` };
  if (!v.applied) return { level: 'paid', text: `Applying the settings… (heard ${ago})` };
  return { level: 'up', text: `${v.running ? 'Running' : 'The model server is starting'} with these settings (heard ${ago})` };
}

// The PC's watcher is not the version Logos serves. A watcher from version 4 fetches the new one by itself within
// seconds; an older one, or one that could not, needs the setup line once more (gateway/model_pc.py _watcher_state).
export function watcherWords(v) {
  if (v.watcher_state === 'updating') return `The PC's watcher is updating itself (version ${v.watcher} to ${v.watcher_served}).`;
  if (v.watcher_state !== 'old') return '';
  const has = v.watcher ? `It is version ${v.watcher}; Logos serves version ${v.watcher_served}.` : `Logos serves version ${v.watcher_served}.`;
  return `The PC's watcher is old: run the setup line again (Link again makes a new one). ${has}${v.watcher_error ? ` The PC said: ${v.watcher_error}` : ''}`;
}

export function modelWords(m) {
  return [`${count(m.window)}-token window`, m.parallel === 1 ? 'one reply at a time' : `${m.parallel} slots`,
    `thinking: ${THINKING[m.thinking] || m.thinking}`,
    m.n_cpu_moe == null ? null : `experts of ${m.n_cpu_moe} layers on the CPU`, `KV cache ${String(m.kv_cache).toUpperCase()}`,
    m.mmproj ? 'sees photos' : 'no photos'].filter(Boolean).join(' · ');
}

function modelForm(v, m, taken) {
  const files = v.files || [];
  const isProj = (f) => /mmproj/i.test(base(f.path));
  const option = (f, cur) => h('option', { value: f.path, ...(f.path === cur ? { selected: '' } : {}) }, `${base(f.path)} (${gb(f.size)})`);
  // A file the PC did not list (not found in its usual folders, or the PC is off) is kept as it is.
  const keep = (cur, list) => (cur && !list.some((f) => f.path === cur) ? [h('option', { value: cur, selected: '' }, base(cur))] : []);
  const models = files.filter((f) => !isProj(f)), projs = files.filter(isProj);
  const field = (label, el, note, wide = false) => h('label', wide ? { class: 'wide' } : {}, h('span', { class: 'when' }, label), el, note ? h('span', { class: 'when' }, note) : null);
  const sel = (name, opts) => h('select', { name }, opts);
  const num = (name, value, min, max, extra = {}) => h('input', { type: 'number', name, value: value ?? '', min, max, inputmode: 'numeric', ...extra });
  const form = h('div', { class: 'cost-form pc-form' },
    field('Name on the model server', h('input', { type: 'text', name: 'id', value: m.id || '', maxlength: 80, required: '', autocapitalize: 'none',
      spellcheck: 'false', placeholder: 'qwen/model-name', ...(m.id && !taken ? { readonly: '' } : {}) }), 'What an agent\'s model setting names', true),
    field('Model file', sel('model', [...keep(m.model, models), ...(m.model ? [] : [h('option', { value: '' }, 'Choose a file')]), ...models.map((f) => option(f, m.model))]), null, true),
    field('File that lets it see photos', sel('mmproj', [h('option', { value: '' }, 'None'), ...keep(m.mmproj, projs), ...projs.map((f) => option(f, m.mmproj))]), null, true),
    field('Window (tokens)', num('window', m.window ?? 135168, 2048, 1048576, { step: 1024 })),
    field('Replies at once', num('parallel', m.parallel ?? 1, 1, 8)),
    field('Thinking', sel('thinking', (v.choices?.thinking || Object.keys(THINKING)).map((t) =>
      h('option', { value: t, ...(t === (m.thinking || 'default') ? { selected: '' } : {}) }, THINKING[t] || t)))),
    field('Layers on the GPU', num('gpu_layers', m.gpu_layers ?? 99, 0, 999)),
    field('Experts kept on the CPU (layers)', num('n_cpu_moe', m.n_cpu_moe, 0, 999, { placeholder: 'none' }), 'Empty for a model that is not a mixture of experts'),
    field('KV cache', sel('kv_cache', (v.choices?.kv_cache || ['q8_0', 'q4_0', 'f16']).map((k) =>
      h('option', { value: k, ...(k === (m.kv_cache || 'q8_0') ? { selected: '' } : {}) }, k.toUpperCase())))));
  const val = (n) => form.querySelector(`[name="${n}"]`).value;
  const read = () => ({ id: val('id').trim(), model: val('model'), mmproj: val('mmproj'), window: Number(val('window')),
    parallel: Number(val('parallel')), thinking: val('thinking'), gpu_layers: Number(val('gpu_layers')),
    n_cpu_moe: val('n_cpu_moe') === '' ? null : Number(val('n_cpu_moe')), kv_cache: val('kv_cache') });
  return { form, read };
}

function edit(v, m, repaint, { copy = false } = {}) {
  const start = copy ? { ...m, id: `${m.id}-copy` } : m;
  const isNew = copy || !m.id;
  const { form, read } = modelForm(v, start, isNew);
  const about = info('changing a model', 'The PC restarts the model server within about 10 seconds of saving.',
    'Logos sends these settings only; the PC builds the command itself, for model files that exist there.',
    (v.files || []).length ? '' : 'The PC has not listed its model files yet, so only the files already in use can be chosen.');
  formSheet({ title: isNew ? (copy ? `A copy of ${modelName(m.id)}` : 'Add a model') : modelName(m.id), cls: 'cost-sheet pc-sheet',
    focus: form.querySelector(isNew ? '[name="id"]' : '[name="window"]'), ready: isNew ? () => true : null,
    body: [form, h('p', { class: 'when pc-keep' }, 'Saving restarts the model server: a reply in progress is lost. ', about.btn), about.more],
    onSave: async () => {
      const one = read();
      if (isNew && v.models.some((x) => x.id === one.id)) return 'Another model already has that name.';
      const models = isNew ? [...v.models, one] : v.models.map((x) => (x.id === m.id ? one : x));
      const r = await send('PUT', PATH, { models });
      if (!r.ok) return r.out.error || 'That did not save just now.';
      repaint();
      return true;
    } });
}

function linkSheet(v, repaint) {
  const first = (v.catalogue || []).find((c) => !c.have);
  const also = first ? h('input', { type: 'checkbox', id: 'pc-also', checked: '' }) : null;
  const where = h('input', { type: 'url', name: 'where', value: location.origin, required: '' });
  const line = h('textarea', { class: 'pc-line', readonly: '', rows: 4, hidden: '', 'aria-label': 'The line to paste into PowerShell on the PC, opened as administrator', 'data-fs-ignore': '' });
  const aboutLink = info('linking the PC', 'To open PowerShell as administrator: right-click Start, then Terminal (Admin) or Windows PowerShell (Admin).',
    'The line installs what runs the model (llama.cpp and llama-swap, where they are missing), starts the watcher, lets the local network reach the model through the firewall and links the PC.',
    'The line is shown once. On a PC that was linked before, paste the new line.');
  const copy = h('button', { type: 'button', class: 'btn', hidden: '', onclick: async () => {
    line.focus(); line.select();
    try { await navigator.clipboard.writeText(line.value); copy.textContent = 'Copied'; } catch (e) { copy.textContent = 'Select it and copy'; }
  } }, 'Copy the line');
  const sheet = formSheet({ title: 'Link the model PC', save: 'Make the line', cls: 'cost-sheet pc-sheet', ready: () => line.hidden,
    body: [h('label', { class: 'pc-where' }, h('span', { class: 'when' }, 'The address the PC reaches Logos at'), where),
      h('p', { class: 'when pc-keep' }, 'Makes one line to paste into PowerShell, opened as administrator, on the PC. A PC linked before stops being linked. ', aboutLink.btn), aboutLink.more,
      also ? h('label', { class: 'pc-also', for: 'pc-also' }, also, ` Also download ${first.name} (${gb(first.size)}) and add it. ${first.note}`) : null,
      line, copy],
    onSave: async ({ msg }) => {
      let url;
      try { url = new URL(where.value); } catch (e) { return 'That is not an address.'; }
      if (!/^https?:$/.test(url.protocol)) return 'An address starting with http:// or https:// is needed.';
      const r = await send('POST', `${PATH}/link`, { url: url.origin });
      if (!r.ok || !r.out.line) return r.out.error || 'Could not make the line.';
      line.value = r.out.line;
      if (also && also.checked) await send('POST', `${PATH}/download`, { id: first.id });
      if (also) also.disabled = true;
      line.hidden = false; where.readOnly = true; copy.hidden = false;
      // The line is made once: the button that made it goes (greyed out, it looked broken, 7 Dec) and Cancel becomes Done.
      sheet.save.hidden = true;
      const done = sheet.panel.querySelector('.fs-cancel'); if (done) done.textContent = 'Done';
      msg.textContent = 'Copy this line now: it is not shown again. Paste it into PowerShell opened as administrator on the PC, which shows here within 10 seconds of it finishing.';
      line.focus(); line.select();
      repaint();
      return null;
    } });
}

// "12.3 of 36.9 GB", or what is in the way.
export function downloadWords(d) {
  const problem = { 'no room': 'the PC\'s disk has no room for it', 'wrong size': 'the file is not the size expected', refused: 'the PC refused it (its watcher is older than this Logos?)' }[d.state];
  if (problem) return `Not downloading: ${problem}`;
  if (d.state === 'asked') return 'Asked: the PC starts within about 10 seconds';
  return `Downloading: ${(Number(d.got || 0) / 2 ** 30).toFixed(1)} of ${gb(d.size)} (${Math.floor(100 * d.got / Math.max(1, d.size))}%)`;
}

function downloadSheet(v, repaint) {
  const list = (v.catalogue || []).map((c) => h('li', { class: 'pc-model' },
    h('div', {}, h('strong', {}, c.name), h('div', { class: 'when' }, `${gb(c.size)} · ${c.note}`),
      c.have ? h('div', { class: 'when' }, 'Already on the list: its settings are kept, only the files are fetched.') : null),
    h('div', { class: 'actions' }, h('button', { type: 'button', class: 'btn', 'aria-label': `Download ${c.name}`, onclick: async (ev) => {
      ev.target.disabled = true;
      const r = await send('POST', `${PATH}/download`, { id: c.id });
      ev.target.textContent = r.ok ? 'Asked' : (r.out.error || 'Could not ask');
      if (r.ok) repaint();
    } }, 'Download'))));
  const aboutDl = info('downloading a model', 'The PC fetches the files from huggingface.co into C:\\llama\\models and goes on where it stopped after a restart.',
    'The model is added with settings for a 16 GB graphics card; change them after.', 'A download carries on while a game runs.');
  formSheet({ title: 'Download a model', save: 'Done', cls: 'cost-sheet pc-sheet', ready: () => true,
    body: [h('p', { class: 'when pc-keep' }, 'The PC downloads it in the background; Logos adds the model when it is there. ', aboutDl.btn), aboutDl.more,
      h('ul', { class: 'pc-models' }, list)],
    onSave: async () => true });
}

export function modelPcCard(v, repaint) {
  const st = pcStatus(v);
  const status = h('p', { class: 'when', role: 'status' });
  const rows = v.models.map((m) => h('li', { class: 'pc-model' },
    h('div', {}, h('strong', { title: m.id }, modelName(m.id)), h('div', { class: 'when' }, modelWords(m)),
      h('div', { class: 'when pc-file', title: m.model }, base(m.model))),
    h('div', { class: 'actions' },
      h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Change ${m.id}`, onclick: () => edit(v, m, repaint) }, 'Change'),
      h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Copy ${m.id}`, onclick: () => edit(v, m, repaint, { copy: true }) }, 'Copy'),
      h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Remove ${m.id}`, onclick: async () => {
        if (!await ask({ title: `Take ${modelName(m.id)} off the PC's list?`, yes: 'Remove', danger: true,
          text: 'Its files stay on the PC. The model server restarts, and an agent set to this model cannot answer until it is set to another.' })) return;
        const r = await send('PUT', PATH, { models: v.models.filter((x) => x.id !== m.id) });
        if (!r.ok) { status.textContent = r.out.error || 'Could not remove it.'; return; }
        repaint();
      } }, 'Remove'))));
  const aboutCard = info('the model PC', 'The models the AI computer serves, and their settings, are kept here. The PC asks Logos every 10 seconds and applies what changed; nothing is typed on the PC.',
    v.linked ? (v.models.length ? '' : 'Until a model is added here, the PC keeps using its own config.yaml.') : 'Until the PC is linked it uses its own config.yaml.',
    'Logos sends settings, never a command. Which model each agent uses is the agent\'s own setting.');
  const restart = h('button', { type: 'button', class: 'btn', onclick: async () => {
    if (!await ask({ title: 'Restart the model server?', text: 'On the PC, within about 10 seconds. A reply in progress is lost; the model loads again on the next message.', yes: 'Restart' })) return;
    restart.disabled = true;
    const r = await send('POST', `${PATH}/restart`);
    status.textContent = r.ok ? 'Asked: the PC restarts it within about 10 seconds.' : (r.out.error || 'Could not ask for a restart.');
    restart.disabled = false;
  } }, 'Restart the model server');
  return h('section', { 'aria-label': 'Model PC' },
    h('div', { class: 'card m-pc' },
      h('p', { class: 'label' }, 'Model PC'),
      h('div', { class: 'card-title' }, h('h2', {}, 'Models on the PC ', aboutCard.btn), h('span', { class: `status ${st.level}` }, st.text)),
      aboutCard.more,
      v.error ? h('div', { class: 'notice' }, `The PC left out: ${v.error}`) : null,
      v.watcher_state === 'old' ? h('div', { class: 'notice pc-watcher' }, watcherWords(v)) : null,
      v.watcher_state === 'updating' ? h('p', { class: 'when pc-watcher' }, watcherWords(v)) : null,
      v.linked && !v.models.length ? h('p', { class: 'when' }, 'No models here yet.') : null,
      rows.length ? h('ul', { class: 'pc-models' }, rows) : null,
      (v.downloads || []).length ? h('ul', { class: 'pc-models pc-downloads' }, v.downloads.map((d) => h('li', { class: 'pc-model' },
        h('div', {}, h('strong', {}, d.name), h('div', { class: 'when' }, downloadWords(d)),
          d.state === 'downloading' ? h('progress', { max: d.size, value: d.got, 'aria-label': `${d.name}: downloaded so far` }) : null),
        h('div', { class: 'actions' }, h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Stop downloading ${d.name}`, onclick: async () => {
          await send('POST', `${PATH}/cancel-download`, { id: d.id }); repaint();
        } }, 'Stop'))))) : null,
      h('div', { class: 'actions' },
        v.linked ? h('button', { type: 'button', class: 'btn', onclick: () => edit(v, {}, repaint) }, 'Add a model') : null,
        v.linked && (v.catalogue || []).length ? h('button', { type: 'button', class: 'btn ghost', onclick: () => downloadSheet(v, repaint) }, 'Download a model') : null,
        v.linked ? restart : null,
        h('button', { type: 'button', class: v.linked ? 'btn ghost' : 'btn', onclick: () => linkSheet(v, repaint) }, v.linked ? 'Link again' : 'Link the PC'),
        status)));
}

// The card, or nothing: only whoever manages Logos may read it.
export async function modelPc(repaint) {
  let v;
  try { v = await getJSON(PATH); } catch (e) { return { linked: false, node: null }; }
  return { linked: !!(v.linked && v.models.length), node: modelPcCard(v, repaint) };
}
