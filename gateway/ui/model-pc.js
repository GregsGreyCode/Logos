// Models › Model PC (7 Dec): the models the model PC serves and their settings, kept in Logos
// (gateway/model_pc.py, docs/model-pc.md). The PC's watcher asks Logos every 10 seconds, writes llama-swap's
// config.yaml from this list and restarts llama-swap when it changed, so nothing is typed on the PC. For whoever
// manages Logos. Logos sends settings, never a command: the page says so where a model is changed.
import { h, api, getJSON, modelName, ask, formSheet } from './util.js';
import { tip, choice, toggle } from './setting.js';
import { panel } from './models-ui.js';

const PATH = '/api/v2/models/pc';
const THINKING = { default: 'the model\'s own', off: 'off', low: 'low', high: 'high', xhigh: 'extra high' };
const base = (p) => String(p || '').split(/[\\/]/).pop();
const gb = (n) => `${(Number(n || 0) / 2 ** 30).toFixed(1)} GB`;

// The explanations are behind an ⓘ, as on the Settings pages (7 Dec: the card and its sheets read as walls of text):
// the button, and the words it opens in place. What warns of a loss stays in view where it is said.
export const info = tip;

async function send(method, path, body) {
  const r = await api(path, { method, body }).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  return { ok: !!(r && r.ok), out, status: r ? r.status : 0 };
}

// The whole list goes with the revision it was read at (7 Dec review: a save from an older copy dropped a model a
// finished download had added). A list that changed meanwhile is refused with the list as it is now: v takes it,
// so saving again builds on that.
async function putModels(v, models, repaint) {
  const r = await send('PUT', PATH, { models, revision: v.revision });
  if (r.status === 409 && Array.isArray(r.out.models)) { v.models = r.out.models; v.revision = r.out.revision; repaint(); }
  return r;
}

// One sentence: is the PC there, and has it done what the list says.
export function pcStatus(v, now = Date.now() / 1000) {
  if (!v.linked) return { level: 'down', text: 'Not linked' };
  if (!v.seen_at) return { level: 'down', text: 'Linked; the PC has not called yet' };
  const s = Math.max(0, Math.round(now - v.seen_at));
  const ago = s < 90 ? `${s} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
  if (!v.heard) return { level: 'down', text: `Not heard from since ${ago}: the PC is off, or its watcher is not running` };
  if (v.game) return { level: 'paid', text: `${v.game} is running on the PC, so the model is off (heard ${ago})` };
  if (!v.applied) return { level: 'paid', text: `Applying the settings… (heard ${ago})` };
  return { level: 'up', text: `${v.running ? 'Running' : 'The model server is starting'} with these settings (heard ${ago})` };
}

// The PC's watcher is not the version Logos serves. A watcher from version 4 fetches the new one by itself within
// seconds; an older one, or one that could not, needs the setup line once more (gateway/model_pc.py _watcher_state).
export function watcherWords(v) {
  if (v.watcher_state === 'updating') return `The PC's watcher is updating itself (version ${v.watcher} to ${v.watcher_served}).`;
  if (v.watcher_state !== 'old') return '';
  const has = v.watcher ? `It is version ${v.watcher}; Logos serves version ${v.watcher_served}.` : `Logos serves version ${v.watcher_served}.`;
  return `The PC's watcher is old: run the setup command again (Set up again gives a new one). ${has}${v.watcher_error ? ` The PC said: ${v.watcher_error}` : ''}`;
}

// What tells apart two models made from one file, under the name: the thinking level when it is not the model's own,
// and more than one reply at a time. '' for most.
export function variantWords(m) {
  return [m.thinking && m.thinking !== 'default' ? `Thinking ${THINKING[m.thinking] || m.thinking}` : null,
    m.parallel > 1 ? `${m.parallel} replies at once` : null].filter(Boolean).join(' · ');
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
    // Why the list may be short, next to it (it was in the ⓘ).
    field('Model file', sel('model', [...keep(m.model, models), ...(m.model ? [] : [h('option', { value: '' }, 'Choose a file')]), ...models.map((f) => option(f, m.model))]),
      files.length ? null : 'The PC has not listed its files yet: only those in use are offered', true),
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
    'Logos sends these settings only; the PC builds the command itself, for model files that exist there.');
  formSheet({ title: isNew ? (copy ? `A copy of ${modelName(m.id)}` : 'Add a model') : modelName(m.id), cls: 'cost-sheet pc-sheet',
    focus: form.querySelector(isNew ? '[name="id"]' : '[name="window"]'), ready: isNew ? () => true : null,
    body: [form, h('p', { class: 'when pc-keep' }, 'Saving restarts the model server: a reply in progress is lost. ', about.btn), about.more],
    onSave: async () => {
      const one = read();
      if (isNew && v.models.some((x) => x.id === one.id)) return 'Another model already has that name.';
      if (!isNew && !v.models.some((x) => x.id === m.id)) return 'This model is no longer on the list.';
      const models = isNew ? [...v.models, one] : v.models.map((x) => (x.id === m.id ? one : x));
      const r = await putModels(v, models, repaint);
      if (!r.ok) return r.out.error || 'That did not save just now.';
      repaint();
      return true;
    } });
}

// Windows or Linux (11 Dec): the command differs, and so does where it is pasted. Each: the line kept in view, the
// name of the box the command shows in, and what its ⓘ says.
export const SYSTEMS = [{ value: 'windows', label: 'Windows' }, { value: 'linux', label: 'Linux' }];
export const PASTE = {
  windows: { keep: 'Paste the command in PowerShell on the PC, run as administrator. ', short: 'Paste it into PowerShell on the PC, opened as administrator.',
    box: 'The setup command, to paste into PowerShell on the PC, opened as administrator' },
  linux: { keep: 'Paste the command in a terminal on that computer, as its usual user. ', short: 'Paste it into a terminal on that computer, as its usual user.',
    box: 'The setup command, to paste into a terminal on the Linux computer' },
};

// The first model of a newly linked PC (11 Dec, gateway/model_pc.py first_offer): nothing is offered, or asked for,
// until the PC has said what it has; then the one that fits it best. When it does not say, the smallest. Returns null
// when this is not a first run (a model is there or asked for), else { state, model, words }: the words in view, and
// the model to offer with a Download button (none while waiting, or when nothing fits).
export const ALSO = ' Also download the model that fits this PC best';
export function firstOffer(v) {
  const f = v.first;
  if (!v.linked || !f) return null;
  const model = (v.catalogue || []).find((c) => c.id === f.id) || null;
  const named = model ? `${model.name} (${gb(model.size)})` : '';
  if (f.state === 'ready' && model && f.small && v.need) return { state: 'ready', model, words: `${named} fits this PC best, but its window is too small for these agents (${Math.round(v.need.window_min / 1000)}k needed).` };
  if (f.state === 'ready' && model) return { state: 'ready', model, words: `${named} fits this PC best.` };
  if (f.state === 'fallback' && model) return { state: 'fallback', model, words: `The PC has not said what it has. ${named} is the smallest.` };
  if (f.state === 'none') return { state: 'none', model: null, words: 'No suggested model fits this PC.' };
  if (!v.seen_at && !v.heard) return { state: 'waiting', model: null, words: '' };          // the PC has not called: its own line says so
  return { state: 'waiting', model: null, words: 'Waiting for the PC to say what it has…' };
}

function linkSheet(v, repaint) {
  // (a PC with no model yet: the first one is chosen once the PC has said what it has, never here)
  const also = !(v.models || []).length && !(v.downloads || []).length ? h('input', { type: 'checkbox', id: 'pc-also', checked: '' }) : null;
  const where = h('input', { type: 'url', name: 'where', value: location.origin, required: '' });
  const line = h('textarea', { class: 'pc-line', readonly: '', rows: 4, hidden: '', 'data-fs-ignore': '' });
  const about = {
    windows: info('setting up the PC', 'To open PowerShell as administrator: right-click Start, then Terminal (Admin) or Windows PowerShell (Admin).',
      'The command installs what runs the model (llama.cpp and llama-swap, where they are missing), starts the watcher, lets the local network reach the model through the firewall and links the PC.',
      'The command is shown once. On a PC that was set up before, paste the new one.'),
    linux: info('setting up a Linux computer', 'For Ubuntu, Debian, Fedora or Arch. Not as root: the model runs under the account that pastes the command.',
      'The command installs what runs the model (llama.cpp and llama-swap, where they are missing) in that account\'s home folder, starts the watcher by itself from then on and links the computer.',
      'Where a firewall is on, it asks for the password once, to let the local network reach the model.',
      'The command is shown once. On a computer that was set up before, paste the new one.'),
  };
  // The line in view, its ⓘ and the box's name follow the system chosen.
  let system = v.linked && v.os === 'linux' ? 'linux' : 'windows';
  const keep = h('p', { class: 'when pc-keep' }), more = h('div', { class: 'pc-about' });
  const paintSystem = () => {
    keep.replaceChildren(PASTE[system].keep, about[system].btn);
    more.replaceChildren(about[system].more);
    line.setAttribute('aria-label', PASTE[system].box);
  };
  const pick = choice({ name: 'pc-os', id: 'pc-os', label: 'System', options: SYSTEMS, value: system, onPick: (o) => { system = o; paintSystem(); } });
  paintSystem();
  const copy = h('button', { type: 'button', class: 'btn', hidden: '', onclick: async () => {
    line.focus(); line.select();
    try { await navigator.clipboard.writeText(line.value); copy.textContent = 'Copied'; } catch (e) { copy.textContent = 'Select it and copy'; }
  } }, 'Copy');
  // What the computer Logos runs on would manage, to help choose where the model goes.
  const hereLine = h('p', { class: 'when pc-here', 'data-fs-ignore': '', hidden: '' });
  if (!v.linked) hereView().then((here) => { const w = hereWords(here); if (w) { hereLine.textContent = `The computer Logos is on: ${w.words}`; hereLine.hidden = false; } });
  const sheet = formSheet({ title: v.linked ? 'Set up the model PC again' : 'Set up the model PC', save: 'Get setup command', cls: 'cost-sheet pc-sheet', ready: () => line.hidden,
    body: [hereLine, h('label', { class: 'pc-where' }, h('span', { class: 'when' }, 'The address the PC reaches Logos at'), where),
      // (not something typed that closing the sheet would lose: left out of its "discard what you typed?" question)
      h('div', { class: 'pc-where pc-system', 'data-fs-ignore': '' }, h('span', { class: 'when' }, 'System'), pick),
      keep, more,
      also ? h('label', { class: 'pc-also', for: 'pc-also' }, also, ALSO) : null,
      line, copy],
    onSave: async ({ msg }) => {
      if (v.linked && !await ask({ title: 'Get a new setup command?', yes: 'Get new command', danger: true,
        text: 'The PC stops answering until the new command is run on it.' })) return '';
      let url;
      try { url = new URL(where.value); } catch (e) { return 'That is not an address.'; }
      if (!/^https?:$/.test(url.protocol)) return 'An address starting with http:// or https:// is needed.';
      const r = await send('POST', `${PATH}/link`, { url: url.origin, os: system, first: !!(also && also.checked) });
      if (!r.ok || !r.out.line) return r.out.error || 'Could not get the setup command.';
      line.value = r.out.line;
      if (also) also.disabled = true;
      line.hidden = false; where.readOnly = true; copy.hidden = false;
      for (const el of sheet.panel.querySelectorAll('[data-choice="pc-os"]')) el.disabled = true;      // the command made is for that system
      // The command is made once: the button that made it goes (greyed out, it looked broken, 7 Dec) and Cancel becomes Done.
      sheet.save.hidden = true;
      const done = sheet.panel.querySelector('.fs-cancel'); if (done) done.textContent = 'Done';
      msg.textContent = 'Copy it now: it is not shown again.';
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
  if (d.state === 'paused') return `Paused while ${d.game || 'a game'} runs: ${(Number(d.got || 0) / 2 ** 30).toFixed(1)} of ${gb(d.size)}`;
  return `Downloading: ${(Number(d.got || 0) / 2 ** 30).toFixed(1)} of ${gb(d.size)} (${Math.floor(100 * d.got / Math.max(1, d.size))}%)`;
}

// ── Model cards (11 Dec, the owner: "the text under the model name is so rough to read. It would be better as top
// trumps cards"). One card for a model on the PC and for one on offer: the name, then the same facts in the same
// order and place, each a labelled figure, so any two compare at a glance. A fact that is not known keeps its place.
const tally = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n));
export const FACTS = [['fit', 'Fit'], ['size', 'Size'], ['window', 'Window'], ['photos', 'Sees photos'], ['speed', 'Speed here'],
  ['score', 'Tests here'], ['downloads', 'Downloads']];
const NONE = '—';
const figure = (n, unit) => [h('span', { class: 'pc-num' }, n), unit ? h('span', { class: 'pc-unit' }, ` ${unit}`) : null];
const quiet = (t) => h('span', { class: 'pc-quiet' }, t);

// How a model fits this PC, as Logos worked it out (gateway/model_fit.py): the words, and a tone for the mark.
const FIT_TONE = { gpu: 'good', like: 'good', split: 'mid', cpu: 'mid', larger: 'mid', large: 'bad', unknown: 'none' };
export function fitOf(fit) {
  const f = fit || { code: 'unknown', words: 'Not known yet' };
  return { code: f.code, words: f.no_room ? `${f.words} · no room on the PC's disk` : f.words, tone: f.no_room ? 'bad' : f.well ? 'good' : (FIT_TONE[f.code] || 'none') };
}

// What this household measured of each model (the testing ground's nights, the newest that tested it): the share of
// its checks passed and how fast it wrote.
export function measuredOf(tg) {
  const out = {};
  for (const r of (tg && tg.history) || []) {
    for (const [id, m] of Object.entries((r.verdict && r.verdict.models) || {})) {
      if (!out[id] && m && m.rate != null) out[id] = { rate: m.rate, tps: m.write_tps == null ? null : m.write_tps };
    }
  }
  return out;
}

// The seven facts of a model, each as what its cell shows. { fit, size, window, photos, here: {rate, tps}, downloads }
export function factCells(f) {
  const fit = fitOf(f.fit), here = f.here || null;
  return {
    fit: h('span', { class: `pc-fit pc-fit-${fit.tone}` }, fit.words),
    size: f.size ? figure((f.size / 2 ** 30).toFixed(1), 'GB') : NONE,
    window: f.window ? [...figure(`${Math.round(f.window / 1000)}k`, 'tokens'), f.window_mark === 'small' ? quiet(' · too small') : f.window_mark === 'tight' ? quiet(' · tight') : null] : NONE,
    photos: f.photos == null ? NONE : f.photos ? 'Yes' : 'No',
    speed: here && here.tps != null ? figure(String(Math.round(here.tps)), 'tokens/s') : quiet('Not measured'),
    score: here && here.rate != null ? figure(`${Math.round(here.rate * 100)}%`) : quiet('Not tested'),
    downloads: f.downloads == null ? NONE : figure(tally(f.downloads)),
  };
}

export function modelCard({ name, title = '', sub = '', facts, mark = '', details = null, actions = [], headActs = [], cls = '' }) {
  const cells = factCells(facts);
  return h('li', { class: `pc-card${cls ? ` ${cls}` : ''}`, 'data-fit': fitOf(facts.fit).code, 'data-window': facts.window_mark || null },
    h('div', { class: 'pc-card-top' }, h('div', { class: 'pc-card-head' }, h('strong', { class: 'pc-card-name', title: title || null }, name),
      sub ? h('span', { class: 'when pc-card-sub' }, sub) : null), headActs.length ? h('div', { class: 'pc-card-headacts' }, headActs) : null),
    h('dl', { class: 'pc-facts' }, FACTS.map(([key, label]) => h('div', { class: `pc-fact pc-fact-${key}`, 'data-fact': key },
      h('dt', {}, label), h('dd', {}, cells[key])))),
    mark ? h('p', { class: 'when pc-card-mark' }, mark) : null,
    details,
    actions.filter(Boolean).length ? h('div', { class: 'actions pc-card-acts' }, actions) : null);
}

// The computer Logos itself runs on (22 Dec), before any PC is linked: what it has and the model that would fit it,
// in one line (GET /api/v2/models/pc/here). null when Logos could not read it.
export const HERE_PASTE = 'Paste it into a terminal on this computer, as its usual user.';
export function hereWords(here) {
  if (!here || !here.known) return null;
  const has = hardwareChips({ gpus: here.hardware.gpus, memory: here.hardware.memory }).join(' · ');
  const m = here.model, f = here.first || {};
  if (f.state !== 'ready' || !m) return { has, model: null, words: `${has}. No suggested model fits it.` };
  const small = f.small ? ', but its window is too small for these agents' : '';
  return { has, model: m, words: `${has}. ${m.name} (${gb(m.size)}): ${String((m.fit || {}).words || '').toLowerCase()}${small}.` };
}
export const hereView = () => getJSON(`${PATH}/here`).catch(() => null);

// What the PC has, as its watcher read it: one line. '' until it has said.
const round = (bytes) => Math.round(bytes / 2 ** 30);
export function hardwareChips(hw) {
  if (!hw) return [];
  const cards = (hw.gpus || []).map((g) => (g.memory ? `${g.name} · ${round(g.memory)} GB graphics memory` : `${g.name} · graphics memory not known`));
  return [...(cards.length ? cards : ['No graphics card']), hw.memory ? `${round(hw.memory)} GB memory` : null,
    hw.disk_free != null ? `${round(hw.disk_free)} GB free` : null, hw.threads ? `${hw.threads} threads` : null].filter(Boolean);
}
export const hardwareWords = (hw) => hardwareChips(hw).join(' · ');

// The name a found file gets as a model (gateway/model_browse.py model_id), to find what was measured of it.
const foundId = (file) => `hf/${file.slice(0, -5).toLowerCase().replace(/[^a-z0-9._-]+/g, '-').replace(/^[-.]+|[-.]+$/g, '').slice(0, 70)}`;

// Download a model (11 Dec, the owner: "A search is not good enough"). The sheet opens on what Logos suggests for
// this PC, what fits best first; then ways to look without knowing a name: by what a model is for, the largest that
// fits, what is popular on huggingface.co now; and the search, last.
export const WAYS = [['suggested', 'Suggested'], ['everyday', 'Everyday'], ['photos', 'Sees photos'], ['small', 'Small and fast'],
  ['largest', 'Largest that fits'], ['popular', 'Popular now'], ['search', 'Search']];
const fits = (c) => ['gpu', 'split', 'cpu', 'like'].includes((c.fit || {}).code);
export function shelfFor(way, shelf) {
  if (way === 'suggested') return shelf;
  if (way === 'largest') {
    const well = (c) => (c.fit || {}).code === 'gpu' || !!(c.fit || {}).well;      // 11 Dec: with a mixture of experts that runs well split
    const whole = shelf.filter(well), part = shelf.filter((c) => !well(c) && ['split', 'cpu'].includes((c.fit || {}).code));
    return [...(whole.length ? whole : part)].sort((a, b) => b.size - a.size).slice(0, 3);
  }
  return shelf.filter((c) => (c.for || []).includes(way));
}

function downloadSheet(v, repaint, measured = {}) {
  const shelf = v.catalogue || [];
  const asking = new Set((v.downloads || []).map((d) => d.id));
  const popularity = {};                                   // project -> downloads, once huggingface.co has said
  const out = h('div', { class: 'pc-pick-out', 'aria-live': 'polite' });
  const say = (t) => h('p', { class: 'when', role: 'status' }, t);
  const put = (host, ...nodes) => host.replaceChildren(...nodes.filter((n) => n != null && n !== ''));
  const ask = (path, body, label, off = false) => h('button', { type: 'button', class: `btn${off ? ' ghost' : ''} pc-get`, 'aria-label': label, onclick: async (ev) => {
    ev.target.disabled = true;
    const r = await send('POST', path, body);
    ev.target.textContent = r.ok ? 'Asked' : (r.out.error || 'Could not ask');
    if (r.ok) repaint();
  } }, 'Download');
  const shelfCard = (c) => modelCard({ name: c.name, title: c.id, sub: [c.quant, c.repo].filter(Boolean).join(' · '),
    cls: (c.fit || {}).code === 'large' || c.window_mark === 'small' ? 'pc-card-off' : '',
    facts: { fit: c.fit, size: c.size, window: c.window, window_mark: c.window_mark, photos: c.sees_photos, here: measured[c.id], downloads: popularity[c.repo] },
    mark: c.window_mark === 'small' && v.need ? `Too small a window for these agents: they need ${Math.round(v.need.window_min / 1000)}k.` : c.have ? 'On the PC\'s list: only its files are fetched.' : '',
    actions: [asking.has(c.id) ? h('button', { type: 'button', class: 'btn', disabled: '' }, 'Asked') : ask(`${PATH}/download`, { id: c.id }, `Download ${c.name}`, (c.fit || {}).code === 'large')] });
  const cards = (list, label) => h('ul', { class: 'pc-cards', 'aria-label': label }, list);

  let way = 'suggested', token = 0, results = [], back = null;
  const rows = (list) => h('ul', { class: 'pc-models pc-find-results' }, list.map((r) => h('li', { class: 'pc-model' },
    h('button', { type: 'button', class: 'pc-find-open', onclick: () => open(r) },
      h('strong', {}, r.repo.split('/')[1]), h('span', { class: 'when' }, [r.repo.split('/')[0], `${tally(r.downloads)} downloads`, r.sees_photos ? 'sees photos' : ''].filter(Boolean).join(' · '))))));
  // One project: the two or three files worth having on this PC first, the rest folded.
  async function open(r) {
    const mine = ++token;
    out.replaceChildren(say('Reading its files…'));
    const d = await getJSON(`${PATH}/find?repo=${encodeURIComponent(r.repo)}`).catch(() => null);
    if (mine !== token) return;
    if (!d || d.error) return out.replaceChildren(say((d && d.error) || 'huggingface.co did not answer just now.'));
    const photos = (d.pictures || []).length > 0;
    const card = (m) => modelCard({ name: m.quant || m.file, sub: m.file, cls: `pc-card-file${(m.fit || {}).code === 'large' ? ' pc-card-off' : ''}`,
      facts: { fit: m.in_parts ? { code: 'unknown', words: 'In several files: cannot be fetched yet' } : m.fit, size: m.size + (d.picture_size || 0),
        window: d.window, photos, here: measured[foundId(m.file)], downloads: r.downloads },
      actions: [m.in_parts ? null : ask(`${PATH}/find`, { repo: r.repo, file: m.file }, `Download ${m.file}`, (m.fit || {}).code === 'large')] });
    const all = d.models || [], first = all.filter((m) => m.recommended).sort((x, y) => y.size - x.size), rest = all.filter((m) => !m.recommended);
    put(out,
      h('button', { type: 'button', class: 'linkish pc-find-back', onclick: () => (back ? back() : show(way)) }, '‹ Back'),
      h('h3', { class: 'pc-find-repo' }, r.repo),
      !all.length ? say('No model files here.') : null,
      first.length ? h('h4', { class: 'pc-pick-head' }, 'Recommended for this PC') : null,
      first.length ? cards(first.map(card), 'Recommended for this PC') : null,
      rest.length && first.length ? h('details', { class: 'pc-find-rest' }, h('summary', {}, `All the other files (${rest.length})`), cards(rest.map(card), 'Other files')) : null,
      rest.length && !first.length ? cards(rest.map(card), 'Files') : null);
  }
  // huggingface.co's own lists, under Logos's own picks.
  async function more(kind, host) {
    const mine = token;
    host.replaceChildren(say('Asking huggingface.co…'));
    const d = await getJSON(`${PATH}/find?browse=${kind}`).catch(() => null);
    if (mine !== token) return;
    if (!d || d.error) return host.replaceChildren(say((d && d.error) || 'huggingface.co did not answer just now.'));
    host.replaceChildren((d.results || []).length ? rows(d.results) : say('Nothing to show.'));
  }
  const box = h('input', { type: 'search', id: 'pc-find-q', placeholder: 'Search huggingface.co', autocomplete: 'off', 'aria-label': 'Search for a model' });
  const found = h('div', { class: 'pc-find-out' });
  async function search(fresh) {
    if (fresh) {
      const q = box.value.trim();
      if (!q) return;
      const mine = ++token;
      found.replaceChildren(say('Searching…'));
      const d = await getJSON(`${PATH}/find?q=${encodeURIComponent(q)}`).catch(() => null);
      if (mine !== token) return;
      if (!d || d.error) return found.replaceChildren(say((d && d.error) || 'huggingface.co did not answer just now.'));
      results = d.results || [];
    }
    put(found, results.length ? rows(results) : (box.value.trim() ? say('Nothing found.') : null));
  }
  // (not a form of its own inside the sheet's: Enter searches, and never closes the sheet)
  box.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); search(true); } });
  const finder = h('div', { class: 'pc-find', 'data-fs-ignore': '' },
    h('div', { class: 'pc-find-bar' }, box, h('button', { type: 'button', class: 'btn ghost pc-find-go', onclick: () => search(true) }, 'Search')), found);

  const tabs = h('div', { class: 'pc-ways', role: 'tablist', 'aria-label': 'Ways to choose' }, WAYS.map(([key, label]) =>
    h('button', { type: 'button', role: 'tab', class: 'pc-way', 'data-way': key, 'aria-selected': 'false', onclick: () => show(key) }, label)));
  function show(key) {
    way = key; token++; back = null;
    for (const t of tabs.children) t.setAttribute('aria-selected', String(t.dataset.way === key));
    if (key === 'search') { back = () => { out.replaceChildren(finder); search(false); }; out.replaceChildren(finder); search(false); box.focus(); return; }
    const mine = shelfFor(key, shelf);
    const none = key === 'largest' ? (v.hardware ? 'None of these fits this PC.' : 'Not known yet: the PC has not said what it has.') : '';
    const host = ['everyday', 'photos', 'small', 'popular'].includes(key) ? h('div', { class: 'pc-pick-more' }) : null;
    put(out,
      mine.length ? cards(mine.map(shelfCard), WAYS.find((w) => w[0] === key)[1]) : (none ? say(none) : null),
      host && mine.length ? h('h4', { class: 'pc-pick-head' }, 'More on huggingface.co') : null, host);
    if (host) more(key, host);
  }
  const aboutDl = info('downloading a model', 'The PC fetches the files from huggingface.co, and goes on where it stopped after a restart.',
    'Fit is worked out from sizes, not measured: the files, the window and 1 GB of working room, against the PC\'s graphics memory and memory.',
    'A suggested model is added with a window its graphics card has room for; one you find, with the settings of the first model on the PC. Change them after.',
    'The lists come from huggingface.co. Only the words you search for are sent there.',
    ...(v.need ? [`These agents need a window of at least ${Math.round(v.need.window_min / 1000)}k tokens: their fixed prompt alone is ${Math.round(v.need.fixed / 1000)}k.`] : []),
    'A download pauses while a game runs, and goes on 2 minutes after it closes.');
  const hw = hardwareWords(v.hardware);
  formSheet({ title: 'Download a model', save: 'Done', cls: 'cost-sheet pc-sheet pc-pick', ready: () => true,
    body: [h('p', { class: 'when pc-keep' }, 'Logos adds the model once the PC has it. ', aboutDl.btn), aboutDl.more,
      hw ? h('p', { class: 'when pc-hw', 'aria-label': 'What the PC has' }, hw) : null,
      tabs, out],
    onSave: async () => true });
  show('suggested');
  // How often each suggested project is downloaded: asked once, and the cards in view drawn again with it.
  getJSON(`${PATH}/find?shelf=1`).then((d) => {
    Object.assign(popularity, (d && d.downloads) || {});
    if (out.isConnected && way !== 'search' && !out.querySelector('.pc-find-repo') && Object.keys(popularity).length) {
      const list = out.querySelector('.pc-cards');
      if (list) list.replaceChildren(...shelfFor(way, shelf).map(shelfCard));
    }
  }).catch(() => {});
}

// A game's process name as the PC compares it (gateway/model_pc.py game_name): ".exe" off, letters, digits, space,
// . - _, at most 60. Returns { name } or { error }.
const GAME_NAME = /^[A-Za-z0-9][A-Za-z0-9 ._-]{0,59}$/;
export function checkGame(raw, v, list = 'games') {
  let name = String(raw || '').trim();
  if (/\.exe$/i.test(name)) name = name.slice(0, -4).trimEnd();
  if (!name) return { error: 'Type a process name first.' };
  if (!GAME_NAME.test(name)) return { error: 'A process name: letters, digits, spaces, . - _ only, at most 60.' };
  const has = (l) => (v[l] || []).some((n) => n.toLowerCase() === name.toLowerCase());
  if (has(list)) return { error: `${name} is on the list already.` };
  const other = list === 'games' ? 'not_games' : 'games';
  if (has(other)) return { error: `${name} is on the ${other === 'games' ? 'Pauses for' : 'Never pauses for'} list: remove it there first.` };
  if ((v[list] || []).length >= 50) return { error: 'At most 50 names.' };
  return { name };
}

const ago = (at, now = Date.now() / 1000) => {
  const s = Math.max(0, Math.round(now - at));
  return s < 90 ? 'just now' : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
};
const has = (list, n) => (list || []).some((x) => x.toLowerCase() === String(n).toLowerCase());

// Games the PC counted that nobody typed here (7 Dec, the owner: "how do I see the list of already accepted games?"):
// what Logos remembered of the PC's reports (gateway/model_pc.py _seen_games), found by folder, on neither list now.
export function folderGames(v) {
  return (v.seen_games || []).filter((g) => g.how === 'folder' && !has(v.games, g.name) && !has(v.not_games, g.name));
}

// What a running program is to the PC: a game by name, never one, a game by its folder (watcher 7 says, or it was
// seen counted), or nothing yet ('').
export function runningMark(v, n) {
  if (has(v.games, n)) return 'Pauses';
  if (has(v.not_games, n)) return 'Never pauses';
  if (has(v.running_games, n) || (v.game && v.game.toLowerCase() === n.toLowerCase()) || folderGames(v).some((g) => g.name.toLowerCase() === n.toLowerCase())) return v.os === 'linux' ? 'Pauses · Steam' : 'Pauses · games folder';
  return '';
}

// Games by process name (7 Dec): besides the programs in games folders, the PC counts these as games (the model and
// downloads stop while one runs) and never counts the "never a game" ones. 7 Dec (later): one list of what counts,
// typed or seen; Running now as a plain list with Look now in its own header.
function gamesPart(v, repaint) {
  // A Linux PC has no games folders: what it counts by itself is what Steam started there.
  const linux = v.os === 'linux';
  const msg = h('p', { class: 'when pc-game-msg', role: 'status' });
  const change = async (action, name, list) => {
    const r = await send('POST', `${PATH}/${action}`, { name, list });
    if (!r.ok) { msg.textContent = r.out.error || 'That did not save just now.'; return false; }
    repaint();
    return true;
  };
  const seen = folderGames(v);
  const input = h('input', { type: 'text', name: 'game', maxlength: 64, placeholder: 'Process name, e.g. javaw', autocapitalize: 'none',
    autocomplete: 'off', spellcheck: 'false', 'aria-label': 'Process name' });
  const which = h('select', { name: 'list', 'aria-label': 'Add as' }, h('option', { value: 'games' }, 'Pause for it'), h('option', { value: 'not_games' }, 'Never pause for it'));
  const form = h('form', { class: 'pc-add-game', onsubmit: async (e) => {
    e.preventDefault();
    const c = checkGame(input.value, v, which.value);
    if (c.error) { msg.textContent = c.error; input.focus(); return; }
    await change('add-game', c.name, which.value);
  } }, input, which, h('button', { type: 'submit', class: 'btn' }, 'Add'));
  const now = v.running_now || [];
  const when = h('span', { class: 'when' }, v.running_now_at ? `seen ${ago(v.running_now_at)}` : '');
  // Look now (7 Dec): asks the PC, then reads again until it has answered (about 20 s) and draws the list anew.
  const look = h('button', { type: 'button', class: 'btn ghost', onclick: async () => {
    look.disabled = true; when.textContent = 'Asking the PC…';
    const r = await send('POST', `${PATH}/look`);
    if (!r.ok) { msg.textContent = r.out.error || 'Could not ask.'; look.disabled = false; return; }
    for (let i = 0; i < 15; i++) {
      await new Promise((ok) => setTimeout(ok, 3000));
      if (!look.isConnected) return;
      const nv = await getJSON(PATH).catch(() => null);
      if (nv && nv.running_now_at && nv.running_now_at !== v.running_now_at) { repaint(); return; }
    }
    when.textContent = 'The PC has not answered yet';
    look.disabled = false;
  } }, 'Look now');
  const running = h('div', { class: 'pc-running' },
    h('div', { class: 'pc-head pc-running-head' }, h('div', { class: 'pc-running-t' }, h('h4', {}, 'Running on the PC now'), when), h('div', { class: 'pc-acts' }, look)),
    now.length ? h('div', { class: 'pc-chips', 'aria-label': 'Running now' }, now.map((n) => {
      const mark = runningMark(v, n), c = mark ? null : checkGame(n, v, 'games');
      return mark ? h('span', { class: 'pc-chip on' }, `${n} · `, h('span', { class: 'pc-mark' }, mark))
        : c.error ? h('span', { class: 'pc-chip' }, n)
          : h('button', { type: 'button', class: 'pc-chip pc-chip-add', 'aria-label': `Pause for ${n}`, onclick: () => change('add-game', c.name, 'games') }, n, h('span', { class: 'pc-chip-do' }, ' + Pause for this'));
    })) : h('p', { class: 'when' }, 'The PC has not said yet.'));
  const lines = ['While a game, or any program listed here, runs the model and downloads stop; they come back 2 minutes after it closes.',
    'Add any program that needs the graphics card, such as a photo or video editor.',
    linux ? 'Games started by Steam count without being listed: those the PC has counted show with when it last saw them.'
      : 'Programs run from a games folder (Steam, Epic, Xbox, GOG, EA, Riot) count without being listed: those the PC has counted show with when it last saw them.',
    linux ? 'A name is the program\'s name as the system monitor shows it. A Windows game keeps its Windows name, without .exe.'
      : 'A name is the process name Task Manager shows on its Details tab, with or without .exe.',
    linux ? 'Never pauses for: a program Steam starts that is not a game: type its name below and pick Never pause for it.'
      : 'Never pauses for: a program in a games folder that is not a game, such as a launcher: type its name below and pick Never pause for it.',
    'Running now: the largest programs with a window on the PC, by name only.',
    linux ? 'When the model stops for a program here, and when it comes back, the PC\'s desktop shows a short notice, where it has one.'
      : 'When the model stops for a program here, and when it comes back, the PC shows a short notice. It can also be turned off on the PC, in its notification settings.'];
  // Notices on the PC (watcher 9 / linux.3): the switch lives in Logos; the PC reads it with its next call.
  const sw = toggle({ id: 'pc-notice', label: 'Show a notice on the PC', checked: v.notify !== false, onChange: async (on) => {
    const r = await send('POST', `${PATH}/notify`, { on });
    if (!r.ok) { sw.input.checked = !on; msg.textContent = r.out.error || 'That did not save just now.'; return; }
    repaint();
  } });
  const any = (v.games || []).length || seen.length;
  // What is running right now: a name on the list that is running says so (13 Dec).
  const up = (n) => has(now, n);
  const rowsOf = (list) => (v[list] || []).map((n) => h('li', {},
    h('div', { class: 'pc-row-main' }, h('span', { class: 'pc-row-name' }, n), h('span', { class: 'when' }, 'added here')),
    up(n) ? h('span', { class: 'm-tag warn pc-running-tag' }, 'running') : null,
    h('button', { type: 'button', class: 'pc-link', 'aria-label': `Remove ${n}`, onclick: () => change('remove-game', n, list) }, 'Remove')));
  const folderRows = seen.map((g) => h('li', {},
    h('div', { class: 'pc-row-main' }, h('span', { class: 'pc-row-name' }, g.name), h('span', { class: 'when' }, `${linux ? 'found by the PC, started by Steam' : 'found by the PC in a games folder'} · seen ${ago(g.at)}`)),
    up(g.name) ? h('span', { class: 'm-tag warn pc-running-tag' }, 'running') : null));
  const body = [
    any ? h('h4', {}, 'Pauses for') : null,
    any ? h('ul', { class: 'pc-rows', 'aria-label': 'Pauses for' }, rowsOf('games'), folderRows)
      : h('p', { class: 'when' }, linux ? 'Nothing yet: games started by Steam count without being listed.' : 'Nothing yet: games in games folders count without being listed.'),
    (v.not_games || []).length ? h('div', { class: 'pc-never' }, h('h4', {}, 'Never pauses for'),
      h('ul', { class: 'pc-rows', 'aria-label': 'Never pauses for' }, rowsOf('not_games'))) : null,
    form, msg,
    v.notice_error ? h('p', { class: 'when pc-notice-error' }, `The PC could not show its last notice: ${v.notice_error}.`) : null,
    v.task_error ? h('p', { class: 'when pc-notice-error', title: v.task_error }, "The PC's watcher cannot fix its own task: run the setup line again in a PowerShell that is not administrator.") : null,
    running];
  return panel({ id: 'pause', title: 'Pause the model', cols: 5, why: lines,
    cls: 'm-pc m-pause pc-games', label: 'Pause the model',
    acts: [h('div', { class: 'pc-notice' }, h('span', { class: 'when pc-notice-l' }, 'Notice on the PC'), sw)], body });
}

// A "⋯" button opening a small menu (15 Dec): Escape and a click elsewhere close it, the arrow keys move, and the first item has the
// focus when it opens. The menu is fixed to the button's place so the table's own scroll box does not cut it off.
function rowMenu(label, items) {
  const btn = h('button', { type: 'button', class: 'btn ghost pc-more-btn', 'aria-haspopup': 'menu', 'aria-expanded': 'false', 'aria-label': label, title: 'More' }, '⋯');
  const list = h('div', { class: 'pc-more-list', role: 'menu', 'aria-label': label, hidden: true },
    items.map((i) => h('button', { type: 'button', role: 'menuitem', class: i.danger ? 'danger' : '', 'aria-label': i.label || null, onclick: () => { set(false); i.run(); } }, i.text)));
  const el = h('div', { class: 'pc-more' }, btn, list);
  const at = () => {        // below the button, or above it when the screen ends first
    const r = btn.getBoundingClientRect(), room = window.innerHeight - r.bottom, need = list.offsetHeight || 100;
    list.style.top = `${Math.round(room < need + 8 && r.top > need + 8 ? r.top - need - 4 : r.bottom + 4)}px`; list.style.right = `${Math.round(window.innerWidth - r.right)}px`;
  };
  const away = (e) => { if (!el.contains(e.target)) set(false); };
  const esc = (e) => { if (e.key === 'Escape' && !list.hidden) { e.stopPropagation(); set(false); btn.focus(); } };
  let top0 = 0;
  const far = () => { if (Math.abs(btn.getBoundingClientRect().top - top0) > 1) set(false); };        // closes once the page has moved from under it
  function set(on) {
    list.hidden = !on; btn.setAttribute('aria-expanded', String(on));
    const f = on ? 'addEventListener' : 'removeEventListener';
    document[f]('click', away); document[f]('keydown', esc, true); window[f]('scroll', far, true); window[f]('resize', far);
    if (on) { top0 = btn.getBoundingClientRect().top; at(); list.querySelector('button').focus({ preventScroll: true }); }
  }
  btn.addEventListener('click', (e) => { e.stopPropagation(); set(list.hidden); });
  list.addEventListener('keydown', (e) => {
    const b = [...list.querySelectorAll('button')], i = b.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); b[(i + 1) % b.length].focus({ preventScroll: true }); } else if (e.key === 'ArrowUp') { e.preventDefault(); b[(i - 1 + b.length) % b.length].focus({ preventScroll: true }); }
    else if (e.key === 'Tab') set(false);
  });
  return el;
}

// The Model PC row of Manage (13 Dec, the plan's chunk 4): a strip (is the PC there, what it has, Restart / Set up again) and "Models on
// the PC" as a table (a card each on a narrow panel: both are drawn, the panel's width decides which shows). A model's llama settings
// open as a row under it. Downloads are rows of their own, with Stop.
export function pcPanels(v, repaint, measured = {}) {
  const st = pcStatus(v);
  const status = h('p', { class: 'when pc-msg', role: 'status' });
  const facts = v.facts || {};
  const detailRows = (m) => [['Name on the model server', m.id], ['Model file', base(m.model)], ['Photo file', m.mmproj ? base(m.mmproj) : 'None'],
    ['Replies at once', String(m.parallel)], ['Thinking', THINKING[m.thinking] || m.thinking], ['Layers on the GPU', String(m.gpu_layers)],
    ['Experts kept on the CPU (layers)', m.n_cpu_moe == null ? 'None' : String(m.n_cpu_moe)], ['KV cache', String(m.kv_cache).toUpperCase()]]
    .map(([k, val]) => h('div', {}, h('dt', {}, k), h('dd', {}, val)));
  const detail = (m) => h('details', { class: 'pc-card-more' }, h('summary', {}, 'Details'), h('dl', { class: 'pc-detail' }, detailRows(m)));
  const remove = async (m) => {
    if (!await ask({ title: `Take ${modelName(m.id)} off the PC's list?`, yes: 'Remove', danger: true,
      text: 'Its files stay on the PC. The model server restarts, and an agent set to this model cannot answer until it is set to another.' })) return;
    const without = () => v.models.filter((x) => x.id !== m.id);
    let r = await putModels(v, without(), repaint);
    if (r.status === 409) r = await putModels(v, without(), repaint);     // on the list as it is now
    if (!r.ok) { status.textContent = r.out.error || 'Could not remove it.'; return; }
    repaint();
  };
  // Change stays in view; Copy and Remove are in a "⋯" menu (15 Dec, density: three buttons took a fifth of every row).
  const actions = (m) => [
    h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Change ${m.id}`, onclick: () => edit(v, m, repaint) }, 'Change'),
    rowMenu(`More about ${modelName(m.id)}`, [
      { text: 'Copy', label: `Copy ${m.id}`, run: () => edit(v, m, repaint, { copy: true }) },
      { text: 'Remove', label: `Remove ${m.id}`, run: () => remove(m), danger: true }])];
  const factsOf = (m) => ({ fit: (facts[m.id] || {}).fit, size: (facts[m.id] || {}).size, window: m.window, window_mark: (facts[m.id] || {}).window_mark, photos: !!m.mmproj, here: measured[m.id], downloads: null });
  const markOf = (m) => ((facts[m.id] || {}).window_mark === 'small' && v.need ? `Too small a window for these agents: they need ${Math.round(v.need.window_min / 1000)}k.` : '');
  const cards = v.models.map((m) => modelCard({ name: modelName(m.id), title: m.id, sub: variantWords(m), facts: factsOf(m), mark: markOf(m), details: detail(m), headActs: actions(m), cls: 'pc-card-mini' }));
  // the table: the same seven facts down the columns (Downloads is for the models on offer)
  const COLS = FACTS.filter(([k]) => k !== 'downloads');
  const tr = (m) => {
    const f = factsOf(m), cells = factCells(f), name = modelName(m.id);
    const more = h('tr', { class: 'pc-row-detail', hidden: true }, h('td', { colspan: COLS.length + 3 }, h('dl', { class: 'pc-detail' }, detailRows(m))));
    const chev = h('button', { type: 'button', class: 'pc-chev', 'aria-expanded': 'false', 'aria-label': `Details of ${name}`, onclick: () => {
      more.hidden = !more.hidden; chev.setAttribute('aria-expanded', String(!more.hidden));
    } }, h('span', { 'aria-hidden': 'true' }, '›'));
    const row = h('tr', { class: 'pc-row', 'data-fit': fitOf(f.fit).code, 'data-window': f.window_mark || null },
      h('td', { class: 'pc-c-chev' }, chev),
      h('td', { class: 'pc-c-name' }, h('b', { title: m.id }, name), variantWords(m) ? h('span', { class: 'when' }, variantWords(m)) : null,
        markOf(m) ? h('span', { class: 'm-tag warn', title: markOf(m) }, `Window too small: needs ${Math.round(v.need.window_min / 1000)}k`) : null),
      COLS.map(([key]) => h('td', { class: `pc-c-${key}${key === 'fit' ? '' : ' num'}`, 'data-fact': key }, cells[key])),
      h('td', { class: 'pc-c-acts' }, h('div', { class: 'pc-rowacts' }, actions(m))));
    return [row, more];
  };
  const table = v.models.length ? h('div', { class: 'table-box pc-table-box' }, h('table', { class: 'plain pc-table', 'aria-label': 'Models on the PC' },
    h('thead', {}, h('tr', {}, h('th', {}, h('span', { class: 'visually-hidden' }, 'Details')), h('th', {}, 'Model'),
      COLS.map(([k, label]) => h('th', { class: k === 'fit' ? '' : 'num' }, label)), h('th', {}, h('span', { class: 'visually-hidden' }, 'Actions')))),
    h('tbody', {}, v.models.flatMap(tr)))) : null;
  const downloads = (v.downloads || []).length ? h('ul', { class: 'pc-models pc-downloads' }, v.downloads.map((d) => h('li', { class: 'pc-model' },
    h('div', {}, h('strong', {}, d.name), h('div', { class: 'when' }, downloadWords(d)),
      d.state === 'downloading' || d.state === 'paused' ? h('progress', { max: d.size, value: d.got, 'aria-label': `${d.name}: downloaded so far` }) : null),
    h('div', { class: 'actions' }, h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Stop downloading ${d.name}`, onclick: async () => {
      await send('POST', `${PATH}/cancel-download`, { id: d.id }); repaint();
    } }, 'Stop'))))) : null;
  const aboutLines = ['The PC checks here every 10 seconds and applies what changed.',
    v.linked ? (v.models.length ? '' : 'Until a model is added here, the PC keeps using its own config.yaml.') : 'Until the PC is linked it uses its own config.yaml.',
    'Logos sends settings, never a command. Which model each agent uses is the agent\'s own setting.'].filter(Boolean);
  const restart = h('button', { type: 'button', class: 'btn ghost', onclick: async () => {
    if (!await ask({ title: 'Restart the model server?', text: 'On the PC, within about 10 seconds. A reply in progress is lost; the model loads again on the next message.', yes: 'Restart' })) return;
    restart.disabled = true;
    const r = await send('POST', `${PATH}/restart`);
    status.textContent = r.ok ? 'Asked: the PC restarts it within about 10 seconds.' : (r.out.error || 'Could not ask for a restart.');
    restart.disabled = false;
  } }, 'Restart the model server');
  const setup = h('button', { type: 'button', class: v.linked ? 'btn ghost' : 'btn', onclick: () => linkSheet(v, repaint) }, v.linked ? 'Set up again' : 'Set up the PC');
  // A newly linked PC: the page reads again by itself while it waits for the PC (to call, to say what it has, to be
  // asked for its first model), and draws the card anew when that changed.
  const first = firstOffer(v);
  const mark = (x) => `${(x.first || {}).state}|${(x.first || {}).id}|${(x.downloads || []).length}|${!!x.seen_at}`;
  const watching = first && first.state === 'waiting';
  const chips = hardwareChips(v.hardware);
  const strip = panel({ id: 'pc', title: 'Model PC', cols: 12, why: aboutLines, label: 'PC status', hh: 'pc-state', cls: 'm-pc',
    acts: [v.linked ? restart : null, setup],
    body: [h('div', { class: 'pc-strip' }, h('span', { class: `status ${st.level}` }, st.text),
      chips.length ? h('div', { class: 'pc-hw', 'aria-label': 'What the PC has' }, chips.map((c) => h('span', { class: 'm-tag' }, c))) : null),
      status,
      v.error ? h('div', { class: 'notice' }, `The PC left out: ${v.error}`) : null,
      v.watcher_state === 'old' ? h('div', { class: 'notice pc-watcher' }, watcherWords(v)) : null,
      v.watcher_state === 'updating' ? h('p', { class: 'when pc-watcher' }, watcherWords(v)) : null] });
  const count = v.models.length + (v.downloads || []).length;
  const models = panel({ id: 'pc-models', title: 'Models on the PC', cols: 12, hh: 'pc-models-head', cls: 'm-pc', label: 'Models on the PC',
    sub: v.models.length ? `${v.models.length} model${v.models.length === 1 ? '' : 's'}${(v.downloads || []).length ? ` · ${v.downloads.length} downloading` : ''}` : '',
    acts: v.linked ? [h('button', { type: 'button', class: 'btn', onclick: () => edit(v, {}, repaint) }, 'Add a model'),
      (v.catalogue || []).length ? h('button', { type: 'button', class: 'btn ghost', onclick: () => downloadSheet(v, repaint, measured) }, 'Download a model') : null] : [],
    body: [v.linked && !count && !(first && first.words) ? h('p', { class: 'when' }, 'No models here yet.') : null,
      first && first.words ? h('div', { class: 'pc-first', 'data-state': first.state, role: 'status' }, h('span', { class: 'when' }, first.words),
        first.model ? h('button', { type: 'button', class: 'btn pc-first-get', 'aria-label': `Download ${first.model.name}`, onclick: async (ev) => {
          ev.target.disabled = true;
          const r = await send('POST', `${PATH}/download`, { id: first.model.id });
          if (!r.ok) { status.textContent = r.out.error || 'Could not ask.'; ev.target.disabled = false; return; }
          repaint();
        } }, 'Download') : null) : null,
      table, cards.length ? h('ul', { class: 'pc-cards', 'aria-label': 'Models on the PC' }, cards) : null, downloads] });
  if (watching) {
    let tries = 0;
    const again = async () => {
      if (!strip.node.isConnected && tries) return;
      if (++tries > 200) return;
      const nv = strip.node.isConnected ? await getJSON(PATH).catch(() => null) : null;
      if (nv && mark(nv) !== mark(v)) { repaint(); return; }
      setTimeout(again, 4000);
    };
    setTimeout(again, 4000);
  }
  return [strip, models];
}

// Whether the PC's config is written from Logos (the Live page says where to change its settings); false for anyone who may not read it.
export async function pcLinked() {
  try { const v = await getJSON(PATH); return !!(v.linked && v.models.length); } catch (e) { return false; }
}

// The panels, or nothing: only whoever manages Logos may read it. { linked, panels: [strip, models], pause }
export async function modelPc(repaint) {
  let v;
  // (with what the testing ground measured of each model, for the cards: read here, as the card is)
  const tested = getJSON('/api/v2/models/testing-ground').catch(() => null);
  try { v = await getJSON(PATH); } catch (e) { return { linked: false, panels: [], pause: null }; }
  const measured = measuredOf(await tested);
  return { linked: !!(v.linked && v.models.length), panels: pcPanels(v, repaint, measured), pause: v.linked ? gamesPart(v, repaint) : null };
}
