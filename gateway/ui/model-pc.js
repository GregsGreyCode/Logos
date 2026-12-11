// Models › Model PC (7 Dec): the models the model PC serves and their settings, kept in Logos
// (gateway/model_pc.py, docs/model-pc.md). The PC's watcher asks Logos every 10 seconds, writes llama-swap's
// config.yaml from this list and restarts llama-swap when it changed, so nothing is typed on the PC. For whoever
// manages Logos. Logos sends settings, never a command: the page says so where a model is changed.
import { h, api, getJSON, modelName, ask, formSheet } from './util.js';
import { tip, choice } from './setting.js';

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

function linkSheet(v, repaint) {
  const first = (v.catalogue || []).find((c) => !c.have);
  const also = first ? h('input', { type: 'checkbox', id: 'pc-also', checked: '' }) : null;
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
  const sheet = formSheet({ title: v.linked ? 'Set up the model PC again' : 'Set up the model PC', save: 'Get setup command', cls: 'cost-sheet pc-sheet', ready: () => line.hidden,
    body: [h('label', { class: 'pc-where' }, h('span', { class: 'when' }, 'The address the PC reaches Logos at'), where),
      // (not something typed that closing the sheet would lose: left out of its "discard what you typed?" question)
      h('div', { class: 'pc-where pc-system', 'data-fs-ignore': '' }, h('span', { class: 'when' }, 'System'), pick),
      keep, more,
      also ? h('label', { class: 'pc-also', for: 'pc-also' }, also, ` Also download ${first.name} (${gb(first.size)}) and add it. ${first.note}`) : null,
      line, copy],
    onSave: async ({ msg }) => {
      if (v.linked && !await ask({ title: 'Get a new setup command?', yes: 'Get new command', danger: true,
        text: 'The PC stops answering until the new command is run on it.' })) return '';
      let url;
      try { url = new URL(where.value); } catch (e) { return 'That is not an address.'; }
      if (!/^https?:$/.test(url.protocol)) return 'An address starting with http:// or https:// is needed.';
      const r = await send('POST', `${PATH}/link`, { url: url.origin, os: system });
      if (!r.ok || !r.out.line) return r.out.error || 'Could not get the setup command.';
      line.value = r.out.line;
      if (also && also.checked) await send('POST', `${PATH}/download`, { id: first.id });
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

// Find a model on huggingface.co (11 Dec, gateway/model_browse.py): search, open a project, pick one of its files.
// Each file says its compression level and size, and how that compares with the models this PC runs now.
const tally = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n));
export function fitWords(size, here) {
  const top = Math.max(0, ...(here || []));
  if (!top) return '';
  if (size <= top * 1.05) return 'No larger than a model this PC runs now';
  return `${(size / top).toFixed(1)}x the largest model this PC runs now: it may not fit, or run slowly`;
}
function findBlock(repaint) {
  const box = h('input', { type: 'search', id: 'pc-find-q', placeholder: 'Search huggingface.co', autocomplete: 'off', 'aria-label': 'Search for a model' });
  const go = h('button', { type: 'submit', class: 'btn ghost pc-find-go' }, 'Search');
  const out = h('div', { class: 'pc-find-out', 'aria-live': 'polite' });
  const say = (t) => out.replaceChildren(h('p', { class: 'when', role: 'status' }, t));
  async function open(repo) {
    say('Reading its files…');
    const d = await getJSON(`${PATH}/find?repo=${encodeURIComponent(repo)}`).catch(() => null);
    if (!d || d.error) return say((d && d.error) || 'huggingface.co did not answer just now.');
    const back = h('button', { type: 'button', class: 'linkish pc-find-back', onclick: () => search() }, '‹ Results');
    const pic = (d.pictures || []).length;
    const rows = (d.models || []).map((m) => h('li', { class: 'pc-model pc-find-file' },
      h('div', {}, h('strong', {}, m.quant || m.file), h('div', { class: 'when' }, [gb(m.size), m.quant ? m.file : '', m.in_parts ? 'In several files: cannot be fetched yet' : fitWords(m.size, d.here)].filter(Boolean).join(' · '))),
      h('div', { class: 'actions' }, m.in_parts ? null : h('button', { type: 'button', class: 'btn pc-find-get', 'aria-label': `Download ${m.file}`, onclick: async (ev) => {
        ev.target.disabled = true;
        const r = await send('POST', `${PATH}/find`, { repo, file: m.file });
        ev.target.textContent = r.ok ? 'Asked' : (r.out.error || 'Could not ask');
        if (r.ok) repaint();
      } }, 'Download'))));
    out.replaceChildren(back, h('h3', { class: 'pc-find-repo' }, repo),
      h('p', { class: 'when' }, pic ? 'Sees photos: its picture part is fetched with it.' : 'Text only: this project has no picture part.'),
      rows.length ? h('ul', { class: 'pc-models' }, rows) : h('p', { class: 'when' }, 'No model files here.'));
  }
  let last = [];
  async function search(fresh) {
    if (fresh) {
      const q = box.value.trim();
      if (!q) return;
      say('Searching…');
      const d = await getJSON(`${PATH}/find?q=${encodeURIComponent(q)}`).catch(() => null);
      if (!d || d.error) return say((d && d.error) || 'huggingface.co did not answer just now.');
      last = d.results || [];
    }
    if (!last.length) return say('Nothing found.');
    out.replaceChildren(h('ul', { class: 'pc-models pc-find-results' }, last.map((r) => h('li', { class: 'pc-model' },
      h('button', { type: 'button', class: 'pc-find-open', onclick: () => open(r.repo) },
        h('strong', {}, r.repo.split('/')[1]), h('span', { class: 'when' }, [r.repo.split('/')[0], `${tally(r.downloads)} downloads`, r.sees_photos ? 'sees photos' : ''].filter(Boolean).join(' · ')))))));
  }
  return h('form', { class: 'pc-find', onsubmit: (e) => { e.preventDefault(); search(true); } },
    h('h3', {}, 'Find another'), h('div', { class: 'pc-find-bar' }, box, go), out);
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
  const aboutDl = info('downloading a model', 'The PC fetches the files from huggingface.co, and goes on where it stopped after a restart.',
    'One of the two listed is added with settings for a 16 GB graphics card; one you find, with the settings of the first model on the PC. Change them after.', 'A download pauses while a game runs, and goes on 2 minutes after it closes.');
  formSheet({ title: 'Download a model', save: 'Done', cls: 'cost-sheet pc-sheet', ready: () => true,
    body: [h('p', { class: 'when pc-keep' }, 'Logos adds the model once the PC has it. ', aboutDl.btn), aboutDl.more,
      h('ul', { class: 'pc-models' }, list), findBlock(repaint)],
    onSave: async () => true });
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
  // One list per kind, a row each (8 Dec, the owner: × beside some names and "Never pause" beside others, under one
  // heading, was not clear): the name, why it is there, and one thing to do.
  const typed = (list) => (v[list] || []).map((n) => h('li', {},
    h('div', { class: 'pc-row-main' }, h('span', { class: 'pc-row-name' }, n), h('span', { class: 'when' }, 'added here')),
    h('button', { type: 'button', class: 'pc-link', 'aria-label': `Remove ${n}`, onclick: () => change('remove-game', n, list) }, 'Remove')));
  const seen = folderGames(v);
  // Found by the PC (8 Dec, the owner, of "Never pause" beside a game: "it should, no?"): a game it pauses for by
  // itself says so and offers nothing; the rare one that is not a game goes on Never pauses for with the field below.
  const byFolder = seen.map((g) => h('li', {},
    h('div', { class: 'pc-row-main' }, h('span', { class: 'pc-row-name' }, g.name), h('span', { class: 'when' }, `${linux ? 'found by the PC, started by Steam' : 'found by the PC in a games folder'} · seen ${ago(g.at)}`))));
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
  const when = h('span', { class: 'when' }, v.running_now_at ? `Seen ${ago(v.running_now_at)}` : '');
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
    h('div', { class: 'pc-head pc-running-head' }, h('h4', {}, 'Running now'), when, h('div', { class: 'pc-acts' }, look)),
    now.length ? h('ul', { class: 'pc-rows', 'aria-label': 'Running now' }, now.map((n) => {
      const mark = runningMark(v, n), c = mark ? null : checkGame(n, v, 'games');
      return h('li', {}, h('span', { class: 'pc-row-name' }, n),
        mark ? h('span', { class: 'when pc-mark' }, mark)
          : c.error ? null : h('button', { type: 'button', class: 'pc-link', 'aria-label': `Pause for ${n}`, onclick: () => change('add-game', c.name, 'games') }, 'Pause for this'));
    })) : h('p', { class: 'when' }, 'The PC has not said yet.'));
  const about = info('games', 'While a game, or any program listed here, runs the model and downloads stop; they come back 2 minutes after it closes.',
    'Add any program that needs the graphics card, such as a photo or video editor.',
    linux ? 'Games started by Steam count without being listed: those the PC has counted show with when it last saw them.'
      : 'Programs run from a games folder (Steam, Epic, Xbox, GOG, EA, Riot) count without being listed: those the PC has counted show with when it last saw them.',
    linux ? 'A name is the program\'s name as the system monitor shows it. A Windows game keeps its Windows name, without .exe.'
      : 'A name is the process name Task Manager shows on its Details tab, with or without .exe.',
    linux ? 'Never pauses for: a program Steam starts that is not a game: type its name below and pick Never pause for it.'
      : 'Never pauses for: a program in a games folder that is not a game, such as a launcher: type its name below and pick Never pause for it.',
    'Running now: the largest programs with a window on the PC, by name only.');
  const any = (v.games || []).length || seen.length;
  return h('div', { class: 'pc-games' },
    h('h3', {}, 'Pause the model ', about.btn), about.more,
    h('h4', {}, 'Pauses for'),
    any ? h('ul', { class: 'pc-rows', 'aria-label': 'Pauses for' }, typed('games'), byFolder)
      : h('p', { class: 'when' }, linux ? 'Nothing yet: games started by Steam count without being listed.' : 'Nothing yet: games in games folders count without being listed.'),
    (v.not_games || []).length ? h('div', { class: 'pc-never' }, h('h4', {}, 'Never pauses for'),
      h('ul', { class: 'pc-rows', 'aria-label': 'Never pauses for' }, typed('not_games'))) : null,
    form, msg, running);
}

export function modelPcCard(v, repaint) {
  const st = pcStatus(v);
  const status = h('p', { class: 'when pc-msg', role: 'status' });
  const rows = v.models.map((m) => h('li', { class: 'pc-model' },
    h('div', {}, h('strong', { title: m.id }, modelName(m.id)), h('div', { class: 'when' }, modelWords(m)),
      h('div', { class: 'when pc-file', title: m.model }, base(m.model))),
    h('div', { class: 'actions' },
      h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Change ${m.id}`, onclick: () => edit(v, m, repaint) }, 'Change'),
      h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Copy ${m.id}`, onclick: () => edit(v, m, repaint, { copy: true }) }, 'Copy'),
      h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Remove ${m.id}`, onclick: async () => {
        if (!await ask({ title: `Take ${modelName(m.id)} off the PC's list?`, yes: 'Remove', danger: true,
          text: 'Its files stay on the PC. The model server restarts, and an agent set to this model cannot answer until it is set to another.' })) return;
        const without = () => v.models.filter((x) => x.id !== m.id);
        let r = await putModels(v, without(), repaint);
        if (r.status === 409) r = await putModels(v, without(), repaint);     // on the list as it is now
        if (!r.ok) { status.textContent = r.out.error || 'Could not remove it.'; return; }
        repaint();
      } }, 'Remove'))));
  const aboutCard = info('the model PC', 'The PC checks here every 10 seconds and applies what changed.',
    v.linked ? (v.models.length ? '' : 'Until a model is added here, the PC keeps using its own config.yaml.') : 'Until the PC is linked it uses its own config.yaml.',
    'Logos sends settings, never a command. Which model each agent uses is the agent\'s own setting.');
  const restart = h('button', { type: 'button', class: 'btn ghost', onclick: async () => {
    if (!await ask({ title: 'Restart the model server?', text: 'On the PC, within about 10 seconds. A reply in progress is lost; the model loads again on the next message.', yes: 'Restart' })) return;
    restart.disabled = true;
    const r = await send('POST', `${PATH}/restart`);
    status.textContent = r.ok ? 'Asked: the PC restarts it within about 10 seconds.' : (r.out.error || 'Could not ask for a restart.');
    restart.disabled = false;
  } }, 'Restart the model server');
  // 7 Dec (the owner: the buttons were "at different height", away from what they act on): each part has its own
  // header row with its buttons at the right. The PC itself: its state, Restart and Set up again. The models: Add and
  // Download. Games › Running now: Look now. Every .btn on the card is one height (app.css .m-pc .btn).
  const setup = h('button', { type: 'button', class: v.linked ? 'btn ghost' : 'btn', onclick: () => linkSheet(v, repaint) }, v.linked ? 'Set up again' : 'Set up the PC');
  return h('section', { 'aria-label': 'Model PC' },
    h('div', { class: 'card m-pc' },
      h('p', { class: 'label' }, 'Model PC'),
      h('div', { class: 'pc-head pc-state' }, h('span', { class: `status ${st.level}` }, st.text),
        h('div', { class: 'pc-acts' }, v.linked ? restart : null, setup)),
      status,
      v.error ? h('div', { class: 'notice' }, `The PC left out: ${v.error}`) : null,
      v.watcher_state === 'old' ? h('div', { class: 'notice pc-watcher' }, watcherWords(v)) : null,
      v.watcher_state === 'updating' ? h('p', { class: 'when pc-watcher' }, watcherWords(v)) : null,
      h('div', { class: 'card-title pc-head pc-models-head' }, h('h2', {}, 'Models on the PC ', aboutCard.btn),
        v.linked ? h('div', { class: 'pc-acts' },
          h('button', { type: 'button', class: 'btn', onclick: () => edit(v, {}, repaint) }, 'Add a model'),
          (v.catalogue || []).length ? h('button', { type: 'button', class: 'btn ghost', onclick: () => downloadSheet(v, repaint) }, 'Download a model') : null) : null),
      aboutCard.more,
      v.linked && !v.models.length ? h('p', { class: 'when' }, 'No models here yet.') : null,
      rows.length ? h('ul', { class: 'pc-models' }, rows) : null,
      (v.downloads || []).length ? h('ul', { class: 'pc-models pc-downloads' }, v.downloads.map((d) => h('li', { class: 'pc-model' },
        h('div', {}, h('strong', {}, d.name), h('div', { class: 'when' }, downloadWords(d)),
          d.state === 'downloading' || d.state === 'paused' ? h('progress', { max: d.size, value: d.got, 'aria-label': `${d.name}: downloaded so far` }) : null),
        h('div', { class: 'actions' }, h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Stop downloading ${d.name}`, onclick: async () => {
          await send('POST', `${PATH}/cancel-download`, { id: d.id }); repaint();
        } }, 'Stop'))))) : null,
      ));
}

// The card, or nothing: only whoever manages Logos may read it.
export async function modelPc(repaint) {
  let v;
  try { v = await getJSON(PATH); } catch (e) { return { linked: false, node: null }; }
  // 8 Dec: "Pause the model" is a block of its own on the Models page (moved, folded or hidden by itself).
  const st = pcStatus(v);
  return { linked: !!(v.linked && v.models.length), node: modelPcCard(v, repaint),
    pause: v.linked ? h('section', { 'aria-label': 'Pause the model' }, h('div', { class: 'card m-pc m-pause' }, gamesPart(v, repaint))) : null,
    summary: `${st.text}${v.models.length ? ` · ${v.models.length} model${v.models.length === 1 ? '' : 's'}` : ''}` };
}
