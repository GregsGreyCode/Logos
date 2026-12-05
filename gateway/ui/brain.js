// Brain screen (phase 1 of the phone/desktop redesign, 4 Dec): the same parts on a phone and a desktop.
//   Browse: a search box, Pinned and Recent (yours, kept with your login), and the page tree (brain-tree.js):
//   folded, a folder's name steps into it (breadcrumb above, Back to come out), its arrow peeks inside.
//   Page: breadcrumb, title, sections that fold (a long page opens mostly folded) with an outline to jump, links
//   between pages that work ([[Page]] and relative .md links; a missing one dashed), "Linked from N pages", and the
//   "ask the agent" box. On a desktop the tree stays on the left and Edit works as before; a phone shows one or the
//   other (the address says which) and does not edit yet.
// Addresses: #/brain/<agent> (the whole brain), #/brain/<agent>/<folder>/ (a folder), #/brain/<agent>/<path>.md (a page).
import { h, api, getJSON, when, markdown, none, loading, icon, ICONS, noteTitle, focusIfKeyboard, discardChanges, sheet } from './util.js';
import { agentBar } from './agents-void.js';
import { keepDraft } from './drafts.js';
import { createRecorder } from './voice.js';
import { resolver, sections, itemsIn, folderOf } from './brain-links.js';
import { buildTree, brainTree, crumbs, folderName, pageTitle, ago, bi } from './brain-tree.js';

const NEW_IN = [['projects', 'Projects'], ['people', 'People'], ['topics', 'Topics']];
const LONG_PAGE = 1800;            // characters of a page's body above which it opens mostly folded
const phone = () => window.matchMedia('(max-width: 599px)').matches;

// Kept between visits to the screen (each step into a folder is a new visit): the agents, and each brain's
// listing (asked again every time; the server answers 304 through the browser's cache when nothing changed).
const memo = { agents: null, agentsAt: 0, index: new Map(), shelf: new Map(), lastPage: new Map() };

// Read the reply text out of the /chat event stream.
async function askAgent(agent, message, onText) {
  const r = await api('/chat', { method: 'POST', body: {
    agent_id: agent.id, session_id: `brain-${Math.random().toString(36).slice(2, 10)}`, message } });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).message || `HTTP ${r.status}`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = '', text = '', failed = null;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    const lines = buf.split('\n');
    buf = lines.pop();
    for (const line of lines) {
      if (!line.startsWith('data:')) continue;
      let d;
      try { d = JSON.parse(line.slice(5)); } catch (e) { continue; }
      if (d.type === 'token') text += d.content;
      else if (d.type === 'message') text = d.content;
      else if (d.type === 'error') failed = d.error_title || d.content || 'Something went wrong';
      onText(text.trim());
    }
  }
  if (failed) throw new Error(failed);
  return text.trim();
}

async function agentsList() {
  if (memo.agents && Date.now() - memo.agentsAt < 60000) return memo.agents;
  const list = (await getJSON('/api/v2/agents')).agents;
  memo.agents = list; memo.agentsAt = Date.now();
  return list;
}

// Which sections of a page are open, per page, on this device.
const FOLDS = 'logos.brain.folds';
function foldsOf(key) {
  try { return (JSON.parse(localStorage.getItem(FOLDS) || '{}'))[key] || null; } catch (e) { return null; }
}
function keepFolds(key, open) {
  try {
    const all = JSON.parse(localStorage.getItem(FOLDS) || '{}');
    delete all[key];
    all[key] = open;
    const keys = Object.keys(all);
    for (const k of keys.slice(0, Math.max(0, keys.length - 150))) delete all[k];
    localStorage.setItem(FOLDS, JSON.stringify(all));
  } catch (e) { /* memory only */ }
}

const plainWords = (s) => String(s).replace(/!?\[\[([^\]|]+)\|([^\]]+)\]\]/g, '$2').replace(/!?\[\[([^\]]+)\]\]/g, '$1')
  .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/[*_`~]/g, '').trim();
const fold = (s) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

export async function brainView(root, [agentArg, ...pathParts]) {
  let alive = true;
  let agents = [];
  try { agents = await agentsList(); } catch (e) { /* shown below */ }
  if (!agents.length) {
    root.replaceChildren(h('div', { class: 'empty' }, h('h1', {}, 'No brain to show'), h('p', {}, 'No agent is set up for your account.')));
    return () => {};
  }
  const agent = agents.find((a) => a.name === agentArg) || agents[0];
  const startEditing = location.hash.endsWith('?edit');
  let raw = pathParts.map((p) => { try { return decodeURIComponent(p); } catch (e) { return p; } }).join('/').replace(/\?edit$/, '');
  const base = `/api/v2/agents/${agent.name}/brain`;
  const enc = (path) => path.split('/').map(encodeURIComponent).join('/');
  const link = (path) => `#/brain/${agent.name}/${enc(path)}`;
  const folderLink = (path) => (path ? `#/brain/${agent.name}/${enc(path)}/` : `#/brain/${agent.name}`);

  let index = memo.index.get(agent.name) || null;
  let shelf = memo.shelf.get(agent.name) || { pins: [], recent: [] };
  let tree = index ? buildTree(index) : null;
  const pinned = (path) => shelf.pins.includes(path);
  const treeUI = brainTree({ agent: agent.name, link, folderLink, pinned });
  let askVoice = null;               // the request box's recorder (askBox)

  // What the address asks for: a page, or a folder ('' = the whole brain)
  let pagePath = null, at = '';
  const route = () => {
    if (!raw || raw.endsWith('/')) { at = raw.replace(/\/+$/, ''); pagePath = null; return; }
    if (/\.md$/i.test(raw) || (index && index.pages.some((p) => p.path === raw))) { pagePath = raw; at = folderOf(raw); return; }
    if (tree && tree.get(raw)) { at = raw; pagePath = null; return; }
    pagePath = raw; at = folderOf(raw);
  };
  route();

  const wrap = h('div', { class: 'brain' });
  const nav = h('nav', { class: 'brain-nav', 'aria-label': 'Pages' });
  const article = h('article', { class: 'doc' });
  const conflictsBox = h('div', { class: 'conflicts', hidden: true });
  const setMode = () => {
    wrap.classList.toggle('on-page', !!pagePath);
    wrap.classList.toggle('on-folder', !pagePath);
  };
  setMode();

  // ── search: page names at once (from the listing), then words inside pages (from the server) ─────────────
  let timer = null;
  const search = h('input', { type: 'search', class: 'bt-search-input', 'aria-label': 'Search the brain', autocomplete: 'off',
    placeholder: index ? `Search ${index.pages.length} page${index.pages.length === 1 ? '' : 's'}` : 'Search the brain' });
  const clear = h('button', { type: 'button', class: 'search-clear', 'aria-label': 'Clear the search', title: 'Clear', hidden: true,
    onclick: () => { search.value = ''; endSearch(); search.focus(); } }, '✕');
  const results = h('div', { class: 'bt-results', hidden: true, 'aria-live': 'polite' });
  const browse = h('div', { class: 'bt-browse' });
  function endSearch() { clearTimeout(timer); clear.hidden = true; results.hidden = true; browse.hidden = false; nav.classList.remove('is-searching'); }
  const where = (p) => (p.folder ? p.folder.split('/').map((_, i, a) => folderName(a.slice(0, i + 1).join('/'))).join(' › ') : 'Brain');
  const marked = (text, q) => {
    const i = fold(text).indexOf(fold(q));
    return i < 0 ? [text] : [text.slice(0, i), h('mark', {}, text.slice(i, i + q.length)), text.slice(i + q.length)];
  };
  const hit = (p, snippet, q) => h('a', { href: link(p.path), class: 'bt-hit' }, h('strong', {}, pageTitle(p)),
    h('span', { class: 'bt-where' }, where(p)), snippet ? h('span', { class: 'bt-snip' }, ...marked(snippet, q)) : null);
  search.addEventListener('input', () => {
    clearTimeout(timer);
    const q = search.value.trim();
    clear.hidden = !search.value;
    if (q.length < 2) { endSearch(); clear.hidden = !search.value; return; }
    const fq = fold(q);
    const named = (index ? index.pages : []).filter((p) => fold(pageTitle(p)).includes(fq) || fold(p.path).includes(fq)).slice(0, 8);
    const draw = (found, pending) => {
      results.replaceChildren(
        ...(named.length ? [h('h2', { class: 'bt-caps' }, 'Pages called'), ...named.map((p) => hit(p, '', q))] : []),
        h('h2', { class: 'bt-caps' }, pending ? 'Looking inside pages…' : found.length ? `Found in ${found.length} page${found.length === 1 ? '' : 's'}` : named.length ? 'No other page mentions it' : `Nothing found for “${q}”`),
        ...found.map((x) => hit(x, x.snippet, q)));
    };
    draw([], true);
    results.hidden = false; browse.hidden = true; nav.classList.add('is-searching');
    timer = setTimeout(async () => {
      try {
        const { hits } = await getJSON(`${base}/search?q=${encodeURIComponent(q)}`);
        if (!alive || search.value.trim() !== q) return;
        const shown = new Set(named.map((p) => p.path));
        draw(hits.filter((x) => !shown.has(x.path)), false);
      } catch (e) { if (alive) draw([], false); }
    }, 250);
  });

  // ── the left side (a phone's browse screen): search, Pinned, Recent, where you are, the tree ──────────────
  const sec = (key, title, rows, hint, startOpen) => {
    const k = `logos.brain.shelf.${key}`;
    let open;
    try { open = localStorage.getItem(k) == null ? startOpen : localStorage.getItem(k) === '1'; } catch (e) { open = startOpen; }
    const body = h('ul', { class: 'bt-list bt-shelf-list', id: `bt-shelf-${key}`, hidden: !open }, ...rows);
    const btn = h('button', { type: 'button', class: 'bt-sec-head', 'aria-expanded': String(open), 'aria-controls': `bt-shelf-${key}` },
      h('span', { class: `bt-chev-icon${open ? ' open' : ''}`, 'aria-hidden': 'true' }, bi('chevron')), h('span', { class: 'bt-caps' }, title),
      hint ? h('span', { class: 'bt-sec-hint', hidden: open }, hint) : null);
    btn.addEventListener('click', () => {
      open = !open; body.hidden = !open; btn.setAttribute('aria-expanded', String(open));
      btn.querySelector('.bt-chev-icon').classList.toggle('open', open);
      const hn = btn.querySelector('.bt-sec-hint'); if (hn) hn.hidden = open;
      try { localStorage.setItem(k, open ? '1' : '0'); } catch (e) { /* fine */ }
    });
    return h('section', { class: `bt-sec bt-${key}` }, btn, body);
  };

  function shelfRows(paths) {
    return paths.map((p) => {
      if (p.endsWith('/')) { const f = tree && tree.get(p.slice(0, -1)); return f ? treeUI.folderRowFor(f, pagePath) : null; }
      const page = index && index.pages.find((x) => x.path === p);
      return page ? treeUI.rowFor(page, pagePath) : null;
    }).filter(Boolean);
  }

  function newPageForm() {
    const title = h('input', { id: 'np-title', type: 'text', placeholder: 'Title', maxlength: '80' });
    const folder = h('select', { id: 'np-folder' }, NEW_IN.map(([v, l]) => h('option', { value: v }, l)));
    const note = h('div', { class: 'result when' });
    const form = h('form', { class: 'new-page', hidden: true, onsubmit: async (e) => {
      e.preventDefault();
      if (!title.value.trim()) { note.textContent = 'Give the page a title.'; title.focus(); return; }
      const r = await api(`${base}/page`, { method: 'POST', body: { folder: folder.value, title: title.value } });
      const out = await r.json().catch(() => ({}));
      if (!r.ok) { note.textContent = out.message || 'Could not create the page.'; return; }
      memo.index.delete(agent.name);
      location.hash = `${link(out.path)}?edit`;
    } },
    h('label', { for: 'np-title', class: 'field-label' }, 'New page title'), title,
    h('label', { for: 'np-folder', class: 'field-label' }, 'Goes under'), folder,
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn small-btn' }, 'Create'),
      h('button', { type: 'button', class: 'btn quiet small-btn', onclick: () => { form.hidden = true; opener.hidden = false; } }, 'Cancel')),
    note);
    const here = () => { const top = (pagePath || at).split('/')[0]; return NEW_IN.some(([f]) => f === top) ? top : NEW_IN[0][0]; };
    // Desktop only until phone editing comes (phase 2): a phone has no editor yet.
    const opener = h('button', { type: 'button', class: 'btn mx-new brain-new wide-only', onclick: () => form.openFor(here()) }, icon(ICONS.plus), ' New page');
    form.openFor = (f) => { folder.value = f; form.hidden = false; opener.hidden = true; focusIfKeyboard(title); };
    return h('div', { class: 'wide-only bt-new' }, opener, form);
  }

  function pinButton(path, label) {
    const on = pinned(path);
    return h('button', { type: 'button', class: `icon-btn bt-pin${on ? ' on' : ''}`, 'aria-pressed': String(on),
      'aria-label': on ? `Unpin ${label}` : `Pin ${label} to the top`, title: on ? 'Unpin' : 'Pin to the top',
      onclick: async (e) => {
        const btn = e.currentTarget; btn.disabled = true;
        const r = await api(`${base}/pins`, { method: 'PUT', body: { path, pinned: !on } }).catch(() => null);
        btn.disabled = false;
        if (!r || !r.ok) return;
        shelf = { ...shelf, pins: (await r.json()).pins };
        memo.shelf.set(agent.name, shelf);
        drawNav(); if (pagePath) redrawPin(); else drawFolderHead();
      } }, bi('pin'));
  }
  const folderHead = h('div', { class: 'bt-folder' });
  function drawFolderHead() {
    if (!at) { folderHead.replaceChildren(); return; }
    const f = tree && tree.get(at);
    const pages = f ? f.pages.length : 0, folders = f ? f.folders.length : 0;
    folderHead.replaceChildren(
      h('div', { class: 'bt-folder-nav' },
        h('a', { class: 'icon-btn bt-up', href: folderLink(folderOf(at)), 'aria-label': `Up to ${folderName(folderOf(at))}`, title: `Up to ${folderName(folderOf(at))}` }, icon(ICONS.back)),
        crumbs(at, folderLink)),
      h('div', { class: 'bt-folder-title' }, h('h1', {}, folderName(at)),
        h('span', { class: 'bt-count' }, [pages ? `${pages} page${pages === 1 ? '' : 's'}` : '', folders ? `${folders} folder${folders === 1 ? '' : 's'}` : ''].filter(Boolean).join(' · ') || 'empty'),
        pinButton(`${at}/`, folderName(at))));
  }

  function drawNav() {
    if (!tree) { browse.replaceChildren(loading('rows', 6)); return; }
    // The shelf: always on a desktop; on a phone only at the top of the brain
    const showShelf = !at || !phone();
    const pins = showShelf ? shelfRows(shelf.pins) : [];
    const recents = showShelf ? shelfRows(shelf.recent.filter((p) => !shelf.pins.includes(p)).slice(0, 8)) : [];
    const hint = shelf.recent.map((p) => (index.pages.find((x) => x.path === p) || null)).filter(Boolean).slice(0, 3).map(pageTitle).join(' · ');
    drawFolderHead();
    const treeHead = !at ? h('div', { class: 'bt-tree-head' }, h('h2', { class: 'bt-caps' }, 'All pages'),
      h('button', { type: 'button', class: 'bt-text-btn', onclick: () => treeUI.collapseAll() }, 'Fold all')) : null;
    browse.replaceChildren(
      ...(pins.length ? [sec('pinned', 'Pinned', pins, '', true)] : []),
      ...(recents.length ? [sec('recent', 'Recent', recents, hint, false)] : []),
      // Back from a page to its folder: the page you came from stays highlighted
      folderHead, ...(treeHead ? [treeHead] : []), treeUI.render(tree, at, pagePath || memo.lastPage.get(agent.name) || null));
    search.placeholder = `Search ${index.pages.length} page${index.pages.length === 1 ? '' : 's'}`;
    const cur = browse.querySelector('.bt-list:not(.bt-shelf-list) .bt-row.current');
    if (cur && phone() && !pagePath) requestAnimationFrame(() => cur.scrollIntoView({ block: 'center' }));
    if (cur && !phone()) requestAnimationFrame(() => cur.scrollIntoView({ block: 'nearest' }));
  }

  function drawConflicts() {
    // Two versions of a page (changed in two places before Syncthing synced them; it keeps both)
    // (shown at the top of the brain only: Notifications has them too)
    const conflicts = (index && !pagePath && !at && index.conflicts) || [];
    conflictsBox.hidden = !conflicts.length;
    conflictsBox.replaceChildren(...(conflicts.length ? [
      h('strong', {}, conflicts.length === 1 ? 'A page has two versions' : `${conflicts.length} pages have two versions`),
      h('p', { class: 'when' }, 'It was changed in two places before they synced, so both versions were kept. Open both, keep what you want in the page, then ask the agent to delete the other copy.'),
      h('ul', {}, conflicts.map((c) => h('li', {}, h('a', { href: link(c.of) }, c.title), ': ', h('a', { href: link(c.path) }, 'the other copy')))),
    ] : []));
  }

  // ── add or change by asking the agent ──────────────────────────────────
  // By voice too (5 Dec): the chat's recorder (voice.js). The words show under the box ("You said: …"), so you can
  // see what was heard, and go as the request; a typed draft in the box is left as it is.
  function askBox(page) {
    const id = 'ask-brain';
    const input = h('textarea', { id, rows: '1', placeholder: `Ask ${agent.display_name} to add or change something…`, title: 'For example: the table is booked for 7:30' });
    const heard = h('p', { class: 'ask-heard', hidden: true });
    const out = h('div', { class: 'result' });
    const go = h('button', { type: 'submit', class: 'btn ask-go', 'aria-label': 'Add to brain', title: 'Add to brain' }, h('span', { class: 'btn-words' }, 'Add to brain'), icon(ICONS.send));
    input.addEventListener('input', () => { input.style.height = 'auto'; input.style.height = `${Math.min(input.scrollHeight + 2, 160)}px`; });
    const kept = keepDraft(input, `brain:${agent.name}`);       // kept as it is typed (drafts.js)
    const file = async (text, spoken = false) => {
      go.disabled = true;
      out.textContent = `${agent.display_name} is filing it…`;
      const where = page ? `I am looking at the brain page "${page}". Put it there if it belongs there, otherwise wherever it fits. ` : '';
      try {
        const reply = await askAgent(agent,
          `Please file this in my brain now. ${where}Then tell me in one or two lines exactly which page you changed and what you wrote. Do not ask me questions.\n\n${text}`,
          (t) => { if (t) out.replaceChildren(...markdown(t)); });
        out.replaceChildren(...markdown(reply || 'Done.'));
        if (!spoken) { input.value = ''; kept.clear(); }
        await refreshIndex(true);
        if (page) await showPage(page, true);
      } catch (err) {
        out.textContent = `Could not do that: ${err.message}`;
      }
      go.disabled = false;
    };
    if (askVoice) askVoice.destroy();                          // one box on screen, one recorder
    const voice = askVoice = createRecorder({ agent: agent.name, kind: 'brain',
      say: (t) => { out.replaceChildren(typeof t === 'string' ? document.createTextNode(t) : t); },
      onBusy: (b) => { go.disabled = b; },
      onWords: (text) => {
        heard.replaceChildren(h('span', { class: 'ask-heard-label' }, 'You said: '), `“${text}”`);
        heard.hidden = false;
        return file(text, true);
      } });
    voice.mic.hidden = !agent.voice;                           // an agent without voice has no microphone
    const form = h('form', { class: 'ask', onsubmit: (e) => {
      e.preventDefault();
      const text = input.value.trim();
      if (!text || go.disabled) return;
      heard.hidden = true;
      file(text);
    } },
    h('label', { for: id, class: 'sr' }, `Tell ${agent.display_name} what to add or change`),
    h('div', { class: 'ask-row' }, input, voice.mic, go), voice.bar, heard, out);
    voice.resume();
    return form;
  }

  // ── the desktop's right side with no page open: this week's changes ─────────────────────────────────────
  async function showOverview() {
    article.replaceChildren(h('div', { class: 'doc-head' }, h('h1', {}, at ? folderName(at) : `${agent.display_name}: brain`)),
      askBox(null), h('div', { class: 'doc-body bt-overview' }, loading('rows', 4)));
    if (phone()) return;
    let d;
    try { d = await getJSON(`${base}/changes`); } catch (e) { d = { changes: [] }; }
    if (!alive || pagePath) return;
    const body = article.querySelector('.bt-overview');
    if (!body) return;
    body.replaceChildren(h('h2', { class: 'bt-caps' }, 'Changed this week'),
      ...(d.changes && d.changes.length ? d.changes.map((c) => h('a', { href: link(c.path), class: 'bt-hit' }, h('strong', {}, noteTitle(c.title)),
        h('span', { class: 'bt-where' }, when(c.when)), c.summary ? h('span', { class: 'bt-snip' }, c.summary) : null))
        : [none('Nothing changed this week.')]),
      h('p', { class: 'when bt-hint' }, 'Pick a page on the left. A folder’s name opens it; the arrow beside it shows what is inside without leaving.'));
  }

  // ── read a page ────────────────────────────────────────────────────────
  let pageData = null;
  const head = h('div', { class: 'doc-head' });
  function redrawPin() {
    const old = head.querySelector('.bt-pin');
    if (old && pageData) old.replaceWith(pinButton(pageData.path, pageTitle(pageData)));
  }

  function linkFor(src) {
    const resolve = resolver(index ? index.pages : []);
    return (kind, target, words) => {
      const to = resolve(kind, target, src);
      if (to) return h('a', { href: link(to), class: 'wikilink' }, words);
      return h('span', { class: 'wikilink missing', title: 'No page with this name yet' }, words, h('span', { class: 'sr' }, ' (no page yet)'));
    };
  }

  function outline(heads, openSection) {
    const list = heads.map((x) => h('button', { type: 'button', class: `outline-item lvl-${Math.min(x.level, 4)}`, onclick: () => { close(); openSection(x); } }, plainWords(x.title)));
    const close = sheet({ title: 'Outline', body: list.length ? h('div', { class: 'outline-list' }, ...list) : none('This page has no headings.') });
  }

  async function showPage(path, keepAsk = false) {
    pagePath = path; at = folderOf(path); setMode();
    const ask = keepAsk ? article.querySelector('.ask') : null;
    if (!keepAsk) article.replaceChildren(loading());
    let d;
    try {
      d = await getJSON(`${base}/page?path=${encodeURIComponent(path)}`);
    } catch (e) {
      if (!alive) return;
      article.replaceChildren(crumbs(folderOf(path), folderLink, { lastIsLink: true }),
        h('div', { class: 'notice' }, e.status === 404 ? 'There is no page here: it may have been moved or deleted.' : 'Could not open this page.'));
      return;
    }
    if (!alive) return;
    pageData = d;
    memo.lastPage.set(agent.name, d.path);
    getJSON(`${base}/shelf`).then((s) => { shelf = s; memo.shelf.set(agent.name, s); }).catch(() => {});
    const body = d.text.replace(/^# .*\n?/, '');
    const opts = { link: linkFor(d.path) };
    const { intro, parts, heads } = sections(body);
    const key = `${agent.name}:${d.path}`;
    const long = body.length > LONG_PAGE;
    const kept = foldsOf(key);
    const open = new Set(kept || (long ? [0] : parts.map((_, i) => i)));
    const save = () => keepFolds(key, [...open]);
    const foldEls = parts.map((s, n) => {
      const id = `sec-${n}`;
      const holder = h('div', { class: 'fold-body', id, hidden: !open.has(n) });
      const count = h('span', { class: 'bt-count', hidden: open.has(n) }, String(itemsIn(s.body)));
      const btn = h('button', { type: 'button', class: 'fold-head', 'aria-expanded': String(open.has(n)), 'aria-controls': id },
        h('span', { class: `bt-chev-icon${open.has(n) ? ' open' : ''}`, 'aria-hidden': 'true' }, bi('chevron')),
        h('span', { class: 'fold-title' }, plainWords(s.title)), count);
      const fill = () => { if (!holder.childElementCount) holder.replaceChildren(...(s.body.trim() ? markdown(s.body, opts) : [h('p', { class: 'when' }, 'Nothing under this heading yet.')])); };
      const set = (on) => {
        if (on) { open.add(n); fill(); } else open.delete(n);
        holder.hidden = !on; count.hidden = on; btn.setAttribute('aria-expanded', String(on));
        btn.querySelector('.bt-chev-icon').classList.toggle('open', on);
      };
      if (open.has(n)) fill();
      btn.addEventListener('click', () => { set(!open.has(n)); save(); syncAll(); });
      return { el: h('section', { class: 'fold' }, h('h2', { class: 'fold-h' }, btn), holder), set, btn, title: s.title };
    });
    const allBtn = h('button', { type: 'button', class: 'bt-text-btn fold-all' });
    const syncAll = () => { allBtn.textContent = open.size === parts.length ? 'Fold all sections' : 'Open all sections'; };
    allBtn.addEventListener('click', () => { const on = open.size !== parts.length; foldEls.forEach((f) => f.set(on)); save(); syncAll(); });
    syncAll();
    const openSection = (x) => {
      const n = foldEls.findIndex((f) => f.title === x.title && x.level === parts[0].level);
      let target = null;
      if (n >= 0) { foldEls[n].set(true); save(); syncAll(); target = foldEls[n].btn; } else {
        // a smaller heading: open the section it is in, then find it there
        const i = heads.indexOf(x);
        const owner = [...heads.slice(0, i)].reverse().find((y) => y.level === parts[0].level);
        const k = owner ? foldEls.findIndex((f) => f.title === owner.title) : -1;
        if (k >= 0) { foldEls[k].set(true); save(); syncAll(); }
        target = [...article.querySelectorAll('.doc-body h2, .doc-body h3, .doc-body h4')].find((el) => el.textContent.trim() === plainWords(x.title));
      }
      if (target) { target.scrollIntoView({ block: 'start', behavior: 'smooth' }); target.focus({ preventScroll: true }); }
    };
    const backlinks = h('section', { class: 'bt-backlinks', hidden: true, 'aria-label': 'Pages that link here' });
    head.replaceChildren(crumbs(folderOf(d.path), folderLink, { lastIsLink: true }),
      h('div', { class: 'doc-title-row' }, h('h1', {}, noteTitle(d.title)),
        h('div', { class: 'doc-tools' },
          heads && heads.length > 1 ? h('button', { type: 'button', class: 'icon-btn bt-outline', 'aria-label': 'Outline: jump to a section', title: 'Outline', onclick: () => outline(heads, openSection) }, bi('outline')) : null,
          pinButton(d.path, noteTitle(d.title)),
          h('button', { type: 'button', class: 'btn quiet small wide-only', onclick: () => edit(d) }, icon(ICONS.pencil), ' Edit'))),
      d.modified ? h('p', { class: 'doc-meta' }, icon(ICONS.clock), ` Changed ${ago(d.modified)}`) : null);
    article.replaceChildren(head,
      ask || askBox(d.path),
      h('div', { class: 'doc-body' },
        ...(body.trim() ? markdown(intro, opts) : [h('p', { class: 'when' }, 'This page is empty.')]),
        ...foldEls.map((f) => f.el),
        parts.length > 1 ? h('div', { class: 'fold-foot' }, allBtn) : null,
        backlinks),
      // (No "Changed ." when the page has no date, 23 Nov.)
      h('div', { class: 'doc-foot when' }, d.modified ? `Changed ${when(d.modified)}. ` : '', h('span', { class: 'wide-only' }, `Your edits win: ${agent.display_name} keeps what you write.`)));
    drawNav();
    // Linked from: the pages that link here (fetched after the page is on screen)
    getJSON(`${base}/backlinks?path=${encodeURIComponent(d.path)}`).then((bl) => {
      if (!alive || pagePath !== d.path || !bl.links.length) return;
      const n = bl.links.length;
      let shown = n <= 5;
      const list = h('div', { class: 'bl-list', id: 'bl-list', hidden: !shown }, ...bl.links.map((x) => h('a', { href: link(x.path), class: 'bl-link' },
        h('strong', {}, noteTitle(x.title)), x.context ? h('span', {}, x.context) : null)));
      const btn = h('button', { type: 'button', class: 'fold-head bl-head', 'aria-expanded': String(shown), 'aria-controls': 'bl-list' },
        h('span', { class: `bt-chev-icon${shown ? ' open' : ''}`, 'aria-hidden': 'true' }, bi('chevron')), bi('link'),
        h('span', {}, `Linked from ${n}${bl.more ? '+' : ''} page${n === 1 ? '' : 's'}`));
      btn.addEventListener('click', () => { shown = !shown; list.hidden = !shown; btn.setAttribute('aria-expanded', String(shown)); btn.querySelector('.bt-chev-icon').classList.toggle('open', shown); });
      backlinks.replaceChildren(h('h2', { class: 'bl-h' }, btn), list);
      backlinks.hidden = false;
    }).catch(() => {});
  }

  // ── edit a page by hand (desktop; unchanged until phase 2) ─────────────
  function edit(d) {
    const area = h('textarea', { id: 'page-text', class: 'editor', spellcheck: 'true' });
    area.value = d.text;
    const preview = h('div', { class: 'preview', 'aria-label': 'Preview' });
    const note = h('div', { class: 'result when' });
    // Save greyed until the text changed, Cancel asks before changes are lost, the bar with both stays in view on a
    // phone (3 Dec: "users need to be able to see that there is a save button").
    let saveBtn = null;
    const changed = () => area.value !== d.text;
    const paint = () => {
      preview.replaceChildren(...markdown(area.value, { link: linkFor(d.path) }));
      if (saveBtn && !saveBtn.dataset.busy) saveBtn.disabled = !changed();
    };
    area.addEventListener('input', paint);
    paint();
    let beforeTidy = null;

    // Wrap or prefix the selected lines, the way a formatting button would.
    const selection = () => [area.selectionStart, area.selectionEnd];
    const replace = (start, end, text, selStart = start, selEnd = start + text.length) => {
      area.setRangeText(text, start, end, 'preserve');
      area.setSelectionRange(selStart, selEnd);
      area.focus();
      paint();
    };
    const wrapIn = (mark) => () => {
      const [s, e] = selection();
      const picked = area.value.slice(s, e) || 'text';
      replace(s, e, `${mark}${picked}${mark}`, s + mark.length, s + mark.length + picked.length);
    };
    const prefix = (mark) => () => {
      const [s, e] = selection();
      const from = area.value.lastIndexOf('\n', s - 1) + 1;
      const to = area.value.indexOf('\n', e) === -1 ? area.value.length : area.value.indexOf('\n', e);
      const lines = area.value.slice(from, to).split('\n')
        .map((l) => (l.trim() ? mark + l.replace(/^(#{1,6}\s+|[-*]\s+(\[[ x]\]\s+)?)/, '') : l));
      replace(from, to, lines.join('\n'));
    };
    const tool = (label, title, fn) => h('button', { type: 'button', class: 'tool', title, 'aria-label': title, onclick: fn }, label);

    const undo = h('button', { type: 'button', class: 'tool', hidden: true, onclick: () => {
      if (beforeTidy == null) return;
      area.value = beforeTidy; beforeTidy = null; undo.hidden = true; note.textContent = 'Tidy-up undone.'; paint();
    } }, 'Undo tidy');
    const tidy = h('button', { type: 'button', class: 'tool accent', title: 'Let the model fix headings, lists and spacing. It may not change what the notes say.' }, 'Tidy formatting');
    tidy.addEventListener('click', async () => {
      let [s, e] = selection();
      if (s === e) { s = 0; e = area.value.length; }
      const part = area.value.slice(s, e);
      tidy.disabled = true;
      note.textContent = s === 0 && e === area.value.length ? 'Tidying the whole page…' : 'Tidying the selected text…';
      const r = await api(`${base}/reformat`, { method: 'POST', body: { text: part } });
      const out = await r.json().catch(() => ({}));
      tidy.disabled = false;
      if (!r.ok) { note.textContent = out.message || 'Could not tidy that.'; return; }
      beforeTidy = area.value;
      replace(s, e, out.text);
      undo.hidden = false;
      note.textContent = 'Tidied. Check it reads right, then Save. Nothing is saved until you do.';
    });

    const save = h('button', { type: 'button', class: 'btn fs-save', disabled: '' }, 'Save');
    saveBtn = save;
    save.addEventListener('click', async () => {
      if (!changed()) return;
      save.disabled = true; save.dataset.busy = '1';
      note.textContent = 'Saving…';
      const r = await api(`${base}/page`, { method: 'PUT', body: { path: d.path, text: area.value, modified: d.modified } });
      const out = await r.json().catch(() => ({}));
      delete save.dataset.busy;
      if (!r.ok) {
        save.disabled = false;
        note.textContent = out.message || 'Could not save.';
        return;
      }
      await refreshIndex(true);
      showPage(d.path);
    });

    const cancel = h('button', { type: 'button', class: 'btn quiet small fs-cancel', onclick: async () => {
      if (changed() && !await discardChanges()) return;
      showPage(d.path);
    } }, 'Cancel');
    save.classList.add('small');
    article.replaceChildren(
      h('div', { class: 'doc-head editing' }, h('h1', {}, noteTitle(d.title)), h('span', { class: 'doc-state' }, 'Editing'),
        h('div', { class: 'doc-actions' }, cancel, save)),
      h('div', { class: 'toolbar', role: 'toolbar', 'aria-label': 'Formatting' },
        h('div', { class: 'seg', role: 'group', 'aria-label': 'Format the selection' },
          tool('B', 'Bold', wrapIn('**')), tool('H', 'Heading', prefix('## ')), tool('List', 'Bullet list', prefix('- ')),
          tool('To-do', 'To-do item', prefix('- [ ] ')), tool('Code', 'Code', wrapIn('`'))), tidy, undo),
      h('div', { class: 'edit-split' },
        h('div', {}, h('label', { for: 'page-text', class: 'label' }, 'Markdown'), area),
        h('div', {}, h('div', { class: 'label' }, 'How it will look'), preview)),
      note,
      h('p', { class: 'when' }, 'Select text and press a button to format it. "Tidy formatting" works on the selection, or the whole page if nothing is selected. If the agent changes this page while you edit, your save is refused so nothing is lost.'));
    area.focus();
  }

  // ── the listing: drawn from the copy kept since the last visit, then asked again ─────────────────────────
  async function refreshIndex(force = false) {
    if (force) memo.index.delete(agent.name);
    const d = await getJSON(base);
    if (!alive) return false;
    const changed = !index || d.version !== index.version;
    index = d; memo.index.set(agent.name, d); tree = buildTree(d);
    if (changed) { route(); drawConflicts(); }
    return changed;
  }

  // Whose brain: the agent bar's switch. The title is for screen readers.
  const searchBox = h('div', { class: 'bt-search' }, h('span', { class: 'bt-search-icon', 'aria-hidden': 'true' }, icon(ICONS.search)), search, clear);
  nav.append(searchBox, newPageForm(), results, browse);
  wrap.append(agentBar(agent, 'brain', agents), h('h1', { class: 'visually-hidden' }, `${agent.display_name}: brain`),
    conflictsBox, h('div', { class: 'brain-body' }, nav, article));
  root.replaceChildren(wrap);
  drawNav();

  try {
    const shelfAsk = getJSON(`${base}/shelf`).then((s) => { shelf = s; memo.shelf.set(agent.name, s); }).catch(() => {});
    if (index) { drawConflicts(); refreshIndex().then((changed) => { if (changed && alive) drawNav(); }).catch(() => {}); } else await refreshIndex();
    await shelfAsk;
    if (!alive) return () => {};
    route(); setMode(); drawNav();
    if (pagePath && startEditing) {
      const d = await getJSON(`${base}/page?path=${encodeURIComponent(pagePath)}`);
      if (alive) { pageData = d; edit(d); }
    } else if (pagePath) await showPage(pagePath);
    else showOverview();
  } catch (e) {
    if (alive) article.replaceChildren(h('div', { class: 'notice' }, 'This brain could not be read.'));
    if (alive) browse.replaceChildren(h('div', { class: 'notice' }, 'This brain could not be read.'));
  }
  return () => { alive = false; clearTimeout(timer); if (askVoice) askVoice.destroy(); askVoice = null; };
}
