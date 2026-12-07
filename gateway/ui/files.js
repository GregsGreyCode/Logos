// Vault (F47 phase 3, 30 Nov; called Files until 4 Dec): the photos and documents people sent an agent, from its vault
// (gateway/vault_files.py). From the agent's view pill, beside Brain; #/agents/<agent>/vault (#/…/files still works).
// Each file: a small picture or its kind, what it is, who sent it, when, its size; open it, download it, Pin it (a pinned
// file is never removed), Delete it (to the 30-day graveyard, with Undo). Kept files are removed 90 days after they were
// last sent unless pinned: the last 14 days say so. Deleted shows the graveyard with Restore. Search is the agent's own
// vault search (words and meaning). Only the agent's own person(s) can open this.
// The overview by type (4 Dec: "sort items by type of extension and separate them out so searching is easier"): All
// types, then Documents, Spreadsheets, Images… (the server's `type` of each file) with how many and their size, in the
// list you are on and within a search; one picked shows only those, with a chip per extension (PDF 12 · DOCX 4).
// Sort by newest, oldest, name or size. A phone: the chips scroll sideways above the list; a wide screen: the types are
// a list at the side and the files a table (name, type, size, sent).
import { h, api, getJSON, icon, ICONS, loading, emptyState } from './util.js';
import { agentBar } from './agents-void.js';
import { tip } from './setting.js';

const PIN = ['M9 3h6l-1 6 3.5 3.5h-11L10 9z', 'M12 12.5V21'];
const TABS = [['kept', 'Kept'], ['pinned', 'Pinned'], ['deleted', 'Deleted']];
const TAB_KEY = 'logos.files.tab';
const VIEW_KEY = 'logos.vault.view';         // { type, ext, sort } for this tab's session
// The groups' names, in order, until the listing says (it always does: `type_names`).
const TYPE_NAMES = [['documents', 'Documents'], ['spreadsheets', 'Spreadsheets'], ['presentations', 'Presentations'],
  ['images', 'Images'], ['audio', 'Audio'], ['video', 'Video'], ['archives', 'Archives'], ['code', 'Code and data'], ['other', 'Other']];
const SORTS = [['best', 'Best match'], ['new', 'Newest'], ['old', 'Oldest'], ['name', 'Name'], ['size', 'Largest']];

function size(n) {
  if (n < 1024) return `${n} bytes`;
  return n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`;
}
const day = (ts) => new Date(ts * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', year: new Date(ts * 1000).getFullYear() === new Date().getFullYear() ? undefined : 'numeric' });
const days = (n) => (n <= 0 ? 'today' : n === 1 ? 'in 1 day' : `in ${n} days`);
const kindIcon = (f) => (f.kind === 'photo' ? ['M4 6h16v12H4z', 'M4 15l4-4 4 4 3-3 5 5', 'M15.5 9.5h.01'] : ICONS.file);
const kindWord = (f) => (f.kind === 'photo' ? 'Photo' : f.ext ? f.ext.toUpperCase() : 'File');
const extWord = (e) => (e ? e.toUpperCase() : 'No extension');
const plural = (n) => `${n} ${n === 1 ? 'file' : 'files'}`;

export async function filesView(root, name) {
  let alive = true, files = [], agents = [], tab = 'kept', query = '', results = null, how = '', words = [], searching = false, undoTimer = null;
  let typeNames = TYPE_NAMES, type = 'all', ext = null, sort = 'new';
  try { tab = sessionStorage.getItem(TAB_KEY) || 'kept'; } catch (e) { /* private window */ }
  try { ({ type = 'all', ext = null, sort = 'new' } = JSON.parse(sessionStorage.getItem(VIEW_KEY) || '{}')); } catch (e) { /* fine */ }
  if (!TABS.some(([k]) => k === tab)) tab = 'kept';
  if (!SORTS.some(([k]) => k === sort) || sort === 'best') sort = 'new';
  const base = `/api/v2/agents/${encodeURIComponent(name)}/files`;
  const page = h('div', { class: 'page files-page' });
  const view = h('div', { class: 'activity-view files-view' }, page);
  root.replaceChildren(view);
  page.append(h('h1', {}, 'Vault'), loading('rows', 5));
  const thumbs = new Map();                   // id -> data: URL, across redraws
  const note = h('p', { class: 'files-note', role: 'status', 'aria-live': 'polite' });
  const listBox = h('div', { class: 'files-list-box' });
  const searchBox = h('input', { type: 'search', class: 'files-search', placeholder: 'Search the vault', 'aria-label': 'Search this agent\'s vault',
    autocomplete: 'off', enterkeyhint: 'search' });
  const tabBar = h('div', { class: 'act-range files-tabs', role: 'group', 'aria-label': 'Which files' });
  const typeBar = h('div', { class: 'vault-types', role: 'group', 'aria-label': 'File types' });
  const extBar = h('div', { class: 'vault-exts', role: 'group', 'aria-label': 'Extensions' });
  const summary = h('p', { class: 'when vault-summary', 'aria-live': 'polite' });
  const sortPick = h('select', { class: 'vault-sort', 'aria-label': 'Sort files' });
  sortPick.addEventListener('change', () => { sort = sortPick.value; draw(); });

  try {
    let listed;
    [listed, agents] = await Promise.all([getJSON(base), getJSON('/api/v2/agents').then((d) => d.agents || []).catch(() => [])]);
    files = listed.files || [];
    if (Array.isArray(listed.type_names) && listed.type_names.length) typeNames = listed.type_names;
  } catch (e) {
    if (!alive) return null;
    const mine = agents.find((a) => a.name === name);
    view.replaceChildren(...[mine ? agentBar(mine, 'files', agents) : null, h('div', { class: 'page files-page' }, h('h1', {}, 'Vault'),
      h('div', { class: 'notice' }, e.status === 404 ? 'This vault is not yours to see.' : 'Could not open the vault just now.'))].filter(Boolean));
    return () => { alive = false; };
  }
  if (!alive) return null;
  const mine = agents.find((a) => a.name === name);
  const who = mine ? mine.display_name : 'this agent';
  document.title = `${who}: Vault · Logos`;
  const label = (k) => (typeNames.find(([t]) => t === k) || [k, 'Other'])[1];
  const typeOf = (f) => (typeNames.some(([t]) => t === f.type) ? f.type : 'other');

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

  function row(f, hit) {
    const href = `${base}/${f.id}/content`;
    const pic = h('span', { class: `file-pic${f.thumb ? ' has-thumb' : ''}`, 'aria-hidden': 'true' });
    if (thumbs.has(f.id)) pic.append(h('img', { src: thumbs.get(f.id), alt: '', loading: 'lazy' }));
    else pic.append(icon(kindIcon(f)));
    const from = f.from && f.from.length ? `From ${f.from.join(', ')}` : '';
    const again = f.times > 1 ? `sent ${f.times} times` : '';
    const line = [size(f.size), day(f.sent_at), from, again].filter(Boolean).join(' · ');    // the size first: a phone cuts the end
    const flags = [];
    if (f.deleted) flags.push(h('span', { class: 'file-flag' }, `${f.why === 'expired' ? 'Over 90 days old' : 'Deleted'} · removed for good ${days(f.gone_in_days)}`));
    else if (f.pinned) flags.push(h('span', { class: 'file-flag pinned' }, 'Pinned'));
    else if (f.expires_in_days !== undefined) flags.push(h('span', { class: 'file-flag soon' }, `Expires ${days(f.expires_in_days)}`));
    const text = h('span', { class: 'file-text' },
      h('strong', { class: 'file-title' }, f.title),
      // A phone (and a narrow window): everything on one line. A wide screen: who sent it here, the rest in columns.
      h('span', { class: 'file-line' }, h('span', { class: 'file-kind' }, kindWord(f)), ` · ${line}`),
      from || again ? h('span', { class: 'file-by' }, [from, again].filter(Boolean).join(' · ')) : null,
      f.caption && f.caption !== f.title && !(hit && (hit.why || []).some((w) => w.where === 'sent_with')) ? h('span', { class: 'file-caption' }, `“${f.caption}”`) : null,
      hit ? whyList(hit) : null,
      ...flags);
    const open = h('a', { class: 'file-open', href, target: '_blank', rel: 'noopener', title: `Open ${f.name}` }, pic, text,
      h('span', { class: 'file-col file-col-type' }, kindWord(f)),
      h('span', { class: 'file-col file-col-size' }, size(f.size)),
      h('span', { class: 'file-col file-col-date' }, day(f.sent_at)));
    const tools = f.deleted
      ? [h('button', { type: 'button', class: 'btn small quiet file-restore', onclick: () => restore(f) }, 'Restore')]
      : [h('a', { class: 'icon-btn file-dl', href: `${href}?download=1`, download: f.name, 'aria-label': `Download ${f.name}`, title: 'Download' }, icon(ICONS.update)),
        (() => { const b = h('button', { type: 'button', class: `icon-btn file-pin${f.pinned ? ' on' : ''}`, 'aria-pressed': String(!!f.pinned),
          'aria-label': f.pinned ? `Unpin ${f.title}` : `Pin ${f.title}`, title: f.pinned ? 'Unpin' : 'Pin: keep it until you unpin it' }, icon(PIN));
        b.addEventListener('click', () => pin(f, b)); return b; })(),
        h('button', { type: 'button', class: 'icon-btn file-del', 'aria-label': `Delete ${f.title}`, title: 'Delete', onclick: () => del(f) }, icon(ICONS.trash))];
    return h('li', { class: `file-row${f.deleted ? ' deleted' : ''}`, 'data-id': f.id, 'data-type': typeOf(f) }, open, h('span', { class: 'file-tools' }, ...tools));
  }

  // The files of this list (and of the search, while there is one), before the type is picked: what the overview counts.
  // Why a search found a file (4 Dec), from what the server sends (`why`): where the words were, the matched words
  // marked. Never more of the file than the search's own snippet.
  const escaped = (w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  function marked(text) {
    if (!words.length || !text) return [text];
    const re = new RegExp(`(${words.map(escaped).join('|')})`, 'gi');
    return text.split(re).map((part, i) => (i % 2 ? h('mark', { class: 'file-hit' }, part) : part)).filter((x) => x !== '');
  }
  const WHY = { name: 'Name', sent_with: 'Sent with', from: 'From', note: 'In the note', meaning: 'Similar meaning' };
  function whyList(hit) {
    const why = hit.why && hit.why.length ? hit.why : hit.snippet ? [{ where: hit.matched === 'meaning' ? 'meaning' : 'note', text: hit.snippet }] : [];
    if (!why.length) return null;
    return h('span', { class: 'file-why' }, h('span', { class: 'visually-hidden' }, 'Found by: '), ...why.map((w) => h('span', { class: `file-why-item why-${w.where}` },
      h('span', { class: 'file-why-where' }, WHY[w.where] || 'Found'),
      w.text ? h('span', { class: 'file-why-text' }, ': ', ...(w.where === 'sent_with' ? ['“', ...marked(w.text), '”'] : w.where === 'meaning' ? [w.text] : marked(w.text))) : null)));
  }
  // How it searched, above the results, from the server's `search` ("words and meaning", "words only (…)").
  function howLine() {
    const off = /unavailable/.test(how) ? 'meaning search is unavailable right now' : 'meaning search is off';
    const t = tip('How files are searched', 'What a file says is searched through its note, written within about ten minutes of it arriving. Until then a file is found by its name, the message it came with and who sent it.');
    return h('div', { class: 'when files-how' },
      h('p', {}, how.startsWith('words and meaning') ? 'Searched by words and meaning.' : `Searched by words only: ${off}.`, ' ', t.btn), t.more);
  }

  function pool(snippets) {
    if (!results) return files.filter(inTab);
    const byId = new Map(files.map((f) => [f.id, f]));
    return results.map((r) => { snippets.set(r.id, r); return byId.get(r.id); }).filter((f) => f && inTab(f));
  }
  function groups(list) {
    const got = new Map();
    for (const f of list) {
      const k = typeOf(f);
      const g = got.get(k) || { count: 0, bytes: 0, exts: new Map() };
      g.count += 1; g.bytes += f.size || 0;
      g.exts.set(f.ext || '', (g.exts.get(f.ext || '') || 0) + 1);
      got.set(k, g);
    }
    return got;
  }
  function sorted(list) {
    const by = sort === 'best' && !results ? 'new' : sort;
    if (by === 'best') return list;                      // the search's own order: best first
    const out = [...list];
    if (by === 'new') out.sort((a, b) => b.sent_at - a.sent_at || a.id.localeCompare(b.id));
    else if (by === 'old') out.sort((a, b) => a.sent_at - b.sent_at || a.id.localeCompare(b.id));
    else if (by === 'name') out.sort((a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: 'base', numeric: true }));
    else if (by === 'size') out.sort((a, b) => (b.size || 0) - (a.size || 0) || a.id.localeCompare(b.id));
    return out;
  }
  const chip = (cls, on, onclick, words, meta, aria) => h('button', { type: 'button', class: `${cls}${on ? ' on' : ''}`, 'aria-pressed': String(on), 'aria-label': aria, onclick },
    h('span', { class: 'vault-chip-name' }, words), meta !== null ? h('span', { class: 'vault-chip-meta' }, meta) : null);

  function draw() {
    if (!alive) return;
    try { sessionStorage.setItem(TAB_KEY, tab); sessionStorage.setItem(VIEW_KEY, JSON.stringify({ type, ext, sort: sort === 'best' ? 'new' : sort })); } catch (e) { /* fine */ }
    tabBar.replaceChildren(...TABS.map(([k, label]) => h('button', { type: 'button', class: `act-seg${k === tab ? ' on' : ''}`, 'aria-pressed': String(k === tab),
      onclick: () => { tab = k; draw(); } }, `${label} ${count(k) ? `(${count(k)})` : ''}`.trim())));
    const snippets = new Map();
    const all = pool(snippets);
    const byType = groups(all);
    const total = all.reduce((n, f) => n + (f.size || 0), 0);
    // The overview: All types, then each type there is (the one picked stays, at 0, so the way back is there).
    const shownTypes = typeNames.filter(([k]) => byType.has(k) || k === type);
    if (type !== 'all' && !typeNames.some(([k]) => k === type)) { type = 'all'; ext = null; }
    typeBar.replaceChildren(
      chip('vault-type', type === 'all', () => { type = 'all'; ext = null; draw(); }, 'All types', `${all.length} · ${size(total)}`,
        `All types: ${plural(all.length)}, ${size(total)}`),
      ...shownTypes.map(([k, words]) => {
        const g = byType.get(k) || { count: 0, bytes: 0 };
        return chip('vault-type', type === k, () => { type = k; ext = null; draw(); }, words, `${g.count} · ${size(g.bytes)}`,
          `${words}: ${plural(g.count)}, ${size(g.bytes)}`);
      }));
    const exts = type !== 'all' && byType.has(type) ? [...byType.get(type).exts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])) : [];
    if (ext !== null && !exts.some(([e]) => e === ext)) ext = null;
    extBar.hidden = exts.length < 2;            // one extension only: its chip would say what the type already says
    extBar.replaceChildren(...(exts.length < 2 ? [] : [
      chip('vault-ext', ext === null, () => { ext = null; draw(); }, `All ${label(type).toLowerCase()}`, null, `All ${label(type).toLowerCase()}`),
      ...exts.map(([e, n]) => chip('vault-ext', ext === e, () => { ext = e; draw(); }, extWord(e), String(n), `${extWord(e)}: ${plural(n)}`))]));
    sortPick.replaceChildren(...SORTS.filter(([k]) => k !== 'best' || results).map(([k, words]) => h('option', { value: k, selected: k === sort }, words)));
    sortPick.value = sort === 'best' && !results ? 'new' : sort;

    const shown = sorted(all.filter((f) => (type === 'all' || typeOf(f) === type) && (ext === null || (f.ext || '') === ext)));
    const where = type === 'all' ? '' : ext !== null ? ` ${extWord(ext)}` : ` ${label(type).toLowerCase()}`;
    summary.textContent = shown.length ? `${plural(shown.length)} · ${size(shown.reduce((n, f) => n + (f.size || 0), 0))}` : '';
    let body;
    if (searching) body = loading('rows', 3);
    else if (!shown.length && results) body = emptyState({ icon: 'search', heading: 'No files match', text: `Nothing${where} ${tab === 'deleted' ? 'deleted' : 'kept'} by ${who} matches “${query}”.` });
    else if (!shown.length && type !== 'all') body = emptyState({ icon: 'file', heading: `No${where} here`, text: 'Pick All types to see every file in this list.' });
    else if (!shown.length) {
      body = tab === 'deleted' ? emptyState({ icon: 'trash', heading: 'Nothing deleted', text: 'Deleted files stay here for 30 days, then they are removed for good.' })
        : tab === 'pinned' ? emptyState({ icon: 'file', heading: 'Nothing pinned', text: 'Pin a file to keep it for as long as you like.' })
          : emptyState({ icon: 'file', heading: 'No files yet', text: `Photos and documents sent to ${who} appear here.` });
    } else {
      // A wide screen's column heads, which sort too (a phone has the Sort menu only).
      const head = (k, words, cls) => h('button', { type: 'button', class: `files-head-btn ${cls}${sort === k ? ' on' : ''}`, 'aria-pressed': String(sort === k),
        onclick: () => { sort = k === 'new' && sort === 'new' ? 'old' : k; draw(); } }, words, sort === k || (k === 'new' && sort === 'old') ? h('span', { 'aria-hidden': 'true' }, k === 'new' && sort === 'old' ? ' ↑' : ' ↓') : null);
      body = [h('div', { class: 'files-head', role: 'group', 'aria-label': 'Sort by' },
        head('name', 'Name', 'files-head-name'), h('span', { class: 'files-head-btn files-head-type' }, 'Type'),     // the overview picks types
        head('size', 'Size', 'files-head-size'), head('new', 'Sent', 'files-head-date')),
      h('ul', { class: 'files-list', 'aria-label': `${TABS.find(([k]) => k === tab)[1]}${type === 'all' ? '' : `: ${label(type)}`}` }, ...shown.map((f) => row(f, snippets.get(f.id))))];
    }
    listBox.replaceChildren(...[results && how && shown.length ? howLine() : null, ...[].concat(body)].filter(Boolean));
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

  // seq numbers the searches; one cleared or overtaken is ignored when it answers (7 Dec review: clearing the box
  // during a slow search showed its results under an empty box).
  let timer = null, seq = 0;
  async function runSearch() {
    query = searchBox.value.trim();
    const mineNo = ++seq;
    if (query.length < 2) { searching = false; results = null; how = ''; words = []; if (sort === 'best') sort = 'new'; draw(); return; }
    searching = true;
    draw();
    const d = await getJSON(`${base}/search?q=${encodeURIComponent(query)}`).catch(() => null);
    if (!alive || mineNo !== seq) return;
    searching = false;
    if (!results && sort === 'new') sort = 'best';      // a new search: best first, until another order is picked
    results = d ? d.results || [] : [];
    how = d && d.search ? d.search : '';
    words = d && Array.isArray(d.words) ? d.words.filter((w) => typeof w === 'string' && w) : [];
    if (!d) note.textContent = 'Could not search just now.';
    draw();
  }
  searchBox.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(runSearch, 300); });
  searchBox.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); clearTimeout(timer); runSearch(); } });

  const head = mine ? agentBar(mine, 'files', agents) : null;
  page.replaceChildren(
    h('h1', { class: `agents-title${head ? ' visually-hidden' : ''}` }, `${who}: Vault`),
    h('p', { class: 'when files-intro' }, 'Kept 90 days unless pinned. Deleted ones can be restored for 30 days.'),
    h('div', { class: 'files-controls' }, h('div', { class: 'search-box' }, searchBox), tabBar),
    h('div', { class: 'vault-body' },
      typeBar,
      h('div', { class: 'vault-main' },
        extBar,
        h('div', { class: 'vault-bar' }, summary, h('label', { class: 'vault-sort-label' }, h('span', { class: 'when' }, 'Sort'), sortPick)),
        note, listBox)));
  view.replaceChildren(...[head, page].filter(Boolean));
  draw();
  return () => { alive = false; clearTimeout(timer); clearTimeout(undoTimer); };
}
