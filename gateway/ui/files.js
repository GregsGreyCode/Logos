// Files (F47 phase 3, 30 Nov): the photos and documents people sent an agent, from its vault (gateway/vault_files.py).
// From the agent's view pill, beside Brain. Each file: a small picture or its kind, what it is, who sent it, when, its size;
// open it, download it, Pin it (a pinned file is never removed), Delete it (to the 30-day graveyard, with Undo). Kept files
// are removed 90 days after they were last sent unless pinned: the last 14 days say so. Deleted shows the graveyard with
// Restore. Search is the agent's own vault search (words and meaning). Only the agent's own person(s) can open this.
import { h, api, getJSON, icon, ICONS, loading, emptyState } from './util.js';
import { agentBar } from './agents-void.js';

const PIN = ['M9 3h6l-1 6 3.5 3.5h-11L10 9z', 'M12 12.5V21'];
const TABS = [['kept', 'Kept'], ['pinned', 'Pinned'], ['deleted', 'Deleted']];
const TAB_KEY = 'logos.files.tab';

function size(n) {
  if (n < 1024) return `${n} bytes`;
  return n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`;
}
const day = (ts) => new Date(ts * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', year: new Date(ts * 1000).getFullYear() === new Date().getFullYear() ? undefined : 'numeric' });
const days = (n) => (n <= 0 ? 'today' : n === 1 ? 'in 1 day' : `in ${n} days`);
const kindIcon = (f) => (f.kind === 'photo' ? ['M4 6h16v12H4z', 'M4 15l4-4 4 4 3-3 5 5', 'M15.5 9.5h.01'] : ICONS.file);
const kindWord = (f) => (f.kind === 'photo' ? 'Photo' : f.ext ? f.ext.toUpperCase() : 'File');

export async function filesView(root, name) {
  let alive = true, files = [], agents = [], tab = 'kept', query = '', results = null, how = '', searching = 0, undoTimer = null;
  try { tab = sessionStorage.getItem(TAB_KEY) || 'kept'; } catch (e) { /* private window */ }
  if (!TABS.some(([k]) => k === tab)) tab = 'kept';
  const base = `/api/v2/agents/${encodeURIComponent(name)}/files`;
  const page = h('div', { class: 'page files-page' });
  const view = h('div', { class: 'activity-view files-view' }, page);
  root.replaceChildren(view);
  page.append(h('h1', {}, 'Files'), loading('rows', 5));
  const thumbs = new Map();                   // id -> data: URL, across redraws
  const note = h('p', { class: 'files-note', role: 'status', 'aria-live': 'polite' });
  const listBox = h('div', { class: 'files-list-box' });
  const searchBox = h('input', { type: 'search', class: 'files-search', placeholder: 'Search files', 'aria-label': 'Search this agent\'s files',
    autocomplete: 'off', enterkeyhint: 'search' });
  const tabBar = h('div', { class: 'act-range files-tabs', role: 'group', 'aria-label': 'Which files' });

  try {
    [files, agents] = await Promise.all([getJSON(base).then((d) => d.files || []), getJSON('/api/v2/agents').then((d) => d.agents || []).catch(() => [])]);
  } catch (e) {
    if (!alive) return null;
    const mine = agents.find((a) => a.name === name);
    view.replaceChildren(...[mine ? agentBar(mine, 'files', agents) : null, h('div', { class: 'page files-page' }, h('h1', {}, 'Files'),
      h('div', { class: 'notice' }, e.status === 404 ? 'These files are not yours to see.' : 'Could not load the files just now.'))].filter(Boolean));
    return () => { alive = false; };
  }
  if (!alive) return null;
  const mine = agents.find((a) => a.name === name);
  const who = mine ? mine.display_name : 'this agent';

  const inTab = (f) => (tab === 'deleted' ? f.deleted : tab === 'pinned' ? !f.deleted && f.pinned : !f.deleted);
  const count = (k) => files.filter((f) => (k === 'deleted' ? f.deleted : k === 'pinned' ? !f.deleted && f.pinned : !f.deleted)).length;

  async function act(f, action) {
    const r = await api(`${base}/${f.id}/${action}`, { method: 'POST' }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { note.textContent = d.message || 'That did not work just now. Try again.'; return null; }
    const i = files.findIndex((x) => x.id === f.id);
    if (i >= 0 && d.file && d.file.id) files[i] = { ...d.file, thumb: f.thumb };
    return files[i];
  }
  async function del(f) {
    note.textContent = '';
    if (!await act(f, 'delete')) return;
    draw();
    clearTimeout(undoTimer);
    note.replaceChildren(`“${f.title}” moved to Deleted. `, h('button', { type: 'button', class: 'linkish', onclick: async () => {
      note.textContent = 'Putting it back…';
      const back = await act(files.find((x) => x.id === f.id) || f, 'restore');
      if (back) { note.textContent = ''; draw(); }
    } }, 'Undo'));
    undoTimer = setTimeout(() => note.replaceChildren(), 8000);
  }
  async function restore(f) {
    note.textContent = '';
    if (await act(f, 'restore')) { note.textContent = `“${f.title}” is back in Kept.`; draw(); }
  }
  async function pin(f, btn) {
    btn.disabled = true;
    const done = await act(f, f.pinned ? 'unpin' : 'pin');
    btn.disabled = false;
    if (done) { note.textContent = done.pinned ? `“${f.title}” is pinned: it is kept until you unpin it.` : `“${f.title}” is no longer pinned.`; draw(); }
  }

  function row(f, snippet) {
    const href = `${base}/${f.id}/content`;
    const pic = h('span', { class: `file-pic${f.thumb ? ' has-thumb' : ''}`, 'aria-hidden': 'true' });
    if (thumbs.has(f.id)) pic.append(h('img', { src: thumbs.get(f.id), alt: '', loading: 'lazy' }));
    else pic.append(icon(kindIcon(f)));
    const from = f.from && f.from.length ? `From ${f.from.join(', ')}` : '';
    const line = [from, day(f.sent_at), size(f.size), f.times > 1 ? `sent ${f.times} times` : ''].filter(Boolean).join(' · ');
    const flags = [];
    if (f.deleted) flags.push(h('span', { class: 'file-flag' }, `${f.why === 'expired' ? 'Over 90 days old' : 'Deleted'} · removed for good ${days(f.gone_in_days)}`));
    else if (f.pinned) flags.push(h('span', { class: 'file-flag pinned' }, 'Pinned'));
    else if (f.expires_in_days !== undefined) flags.push(h('span', { class: 'file-flag soon' }, `Expires ${days(f.expires_in_days)}`));
    const text = h('span', { class: 'file-text' },
      h('strong', { class: 'file-title' }, f.title),
      h('span', { class: 'file-line' }, h('span', { class: 'file-kind' }, kindWord(f)), ` · ${line}`),
      f.caption && f.caption !== f.title ? h('span', { class: 'file-caption' }, `“${f.caption}”`) : null,
      snippet ? h('span', { class: 'file-snippet' }, snippet) : null,
      ...flags);
    const open = h('a', { class: 'file-open', href, target: '_blank', rel: 'noopener', title: `Open ${f.name}` }, pic, text);
    const tools = f.deleted
      ? [h('button', { type: 'button', class: 'btn small quiet file-restore', onclick: () => restore(f) }, 'Restore')]
      : [h('a', { class: 'icon-btn file-dl', href: `${href}?download=1`, download: f.name, 'aria-label': `Download ${f.name}`, title: 'Download' }, icon(ICONS.update)),
        (() => { const b = h('button', { type: 'button', class: `icon-btn file-pin${f.pinned ? ' on' : ''}`, 'aria-pressed': String(!!f.pinned),
          'aria-label': f.pinned ? `Unpin ${f.title}` : `Pin ${f.title}`, title: f.pinned ? 'Unpin' : 'Pin: keep it until you unpin it' }, icon(PIN));
        b.addEventListener('click', () => pin(f, b)); return b; })(),
        h('button', { type: 'button', class: 'icon-btn file-del', 'aria-label': `Delete ${f.title}`, title: 'Delete', onclick: () => del(f) }, icon(ICONS.trash))];
    return h('li', { class: `file-row${f.deleted ? ' deleted' : ''}`, 'data-id': f.id }, open, h('span', { class: 'file-tools' }, ...tools));
  }

  function draw() {
    if (!alive) return;
    try { sessionStorage.setItem(TAB_KEY, tab); } catch (e) { /* fine */ }
    tabBar.replaceChildren(...TABS.map(([k, label]) => h('button', { type: 'button', class: `act-seg${k === tab ? ' on' : ''}`, 'aria-pressed': String(k === tab),
      onclick: () => { tab = k; draw(); } }, `${label} ${count(k) ? `(${count(k)})` : ''}`.trim())));
    let shown;
    const snippets = new Map();
    if (results) {
      const byId = new Map(files.map((f) => [f.id, f]));
      shown = results.map((r) => { snippets.set(r.id, r.snippet); return byId.get(r.id); }).filter((f) => f && inTab(f));
    } else shown = files.filter(inTab);
    let body;
    if (searching) body = loading('rows', 3);
    else if (!shown.length && results) body = emptyState({ icon: 'search', heading: 'No files match', text: `Nothing ${tab === 'deleted' ? 'deleted' : 'kept'} by ${who} matches “${query}”.` });
    else if (!shown.length) {
      body = tab === 'deleted' ? emptyState({ icon: 'trash', heading: 'Nothing deleted', text: 'Deleted files stay here for 30 days, then they are removed for good.' })
        : tab === 'pinned' ? emptyState({ icon: 'file', heading: 'Nothing pinned', text: 'Pin a file to keep it for as long as you like.' })
          : emptyState({ icon: 'file', heading: 'No files yet', text: `Photos and documents sent to ${who} appear here.` });
    } else body = h('ul', { class: 'files-list', 'aria-label': TABS.find(([k]) => k === tab)[1] }, ...shown.map((f) => row(f, snippets.get(f.id))));
    listBox.replaceChildren(...[results && how && shown.length ? h('p', { class: 'when files-how' }, `Searched by ${how}.`) : null, body].filter(Boolean));
    loadThumbs(shown);
  }

  async function loadThumbs(shown) {
    const want = shown.filter((f) => f.thumb && !thumbs.has(f.id)).map((f) => f.id);
    for (let i = 0; i < want.length && alive; i += 60) {
      const ids = want.slice(i, i + 60);
      const d = await getJSON(`${base}/thumbs?ids=${ids.join(',')}`).catch(() => ({ thumbs: {} }));
      for (const [id, b64] of Object.entries(d.thumbs || {})) {
        thumbs.set(id, `data:image/jpeg;base64,${b64}`);
        const pic = listBox.querySelector(`.file-row[data-id="${id}"] .file-pic`);
        if (pic) pic.replaceChildren(h('img', { src: thumbs.get(id), alt: '', loading: 'lazy' }));
      }
    }
  }

  let timer = null;
  async function runSearch() {
    query = searchBox.value.trim();
    if (query.length < 2) { results = null; how = ''; draw(); return; }
    const mineNo = ++searching;
    draw();
    const d = await getJSON(`${base}/search?q=${encodeURIComponent(query)}`).catch(() => null);
    if (!alive || mineNo !== searching) return;
    searching = 0;
    results = d ? d.results || [] : [];
    how = d && d.search ? (d.search.startsWith('words and meaning') ? 'words and meaning' : 'words') : '';
    if (!d) note.textContent = 'Could not search just now.';
    draw();
  }
  searchBox.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(runSearch, 300); });
  searchBox.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); clearTimeout(timer); runSearch(); } });

  const head = mine ? agentBar(mine, 'files', agents) : null;
  page.replaceChildren(
    h('h1', { class: `agents-title${head ? ' visually-hidden' : ''}` }, `${who}: files`),
    h('p', { class: 'when files-intro' }, `Photos and documents sent to ${who}. Each is kept for 90 days after it was last sent; pin one to keep it. Deleted files can be restored for 30 days.`),
    h('div', { class: 'files-controls' }, h('div', { class: 'search-box' }, searchBox), tabBar),
    note, listBox);
  view.replaceChildren(...[head, page].filter(Boolean));
  draw();
  return () => { alive = false; clearTimeout(timer); clearTimeout(undoTimer); };
}
