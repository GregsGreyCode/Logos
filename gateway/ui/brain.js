// Brain screen (phase 1 of the phone/desktop redesign, 4 Dec): the same parts on a phone and a desktop.
//   Browse: a search box, Pinned and Recent (yours, kept with your login), and the page tree (brain-tree.js):
//   folded, a folder's name steps into it (breadcrumb above, Back to come out), its arrow peeks inside.
//   Page: breadcrumb, title, sections that fold (a long page opens mostly folded) with an outline to jump, links
//   between pages that work ([[Page]] and relative .md links; a missing one dashed), "Linked from N pages", and the
//   "ask the agent" box. On a desktop the tree stays on the left; a phone shows one or the other (the address says which).
//   Edit (phase 2, 5 Dec; brain-edit.js): the same editor on a phone (the whole screen) and a desktop, saving as you
//   type, merging with changes made meanwhile; to-dos tick on the page itself; a new page goes in any folder.
//   Tabs (13 Dec, brain-tabs.js): on a desktop each page opened from the list is a tab (a link inside a page opens in the
//   same tab); each tab keeps its page, folds and editor alive while another is in front. Delete goes by the page's ⋯:
//   the page is kept in the brain's history, listed under Deleted for 30 days, with Restore.
// Addresses: #/brain/<agent> (the whole brain), #/brain/<agent>/<folder>/ (a folder), #/brain/<agent>/<path>.md (a page;
// on a desktop always the tab in front, changed in place with history.replaceState: no screen is drawn again).
import { h, api, getJSON, when, markdown, none, loading, icon, ICONS, noteTitle, focusIfKeyboard, sheet, ask } from './util.js';
import { agentBar } from './agents-void.js';
import { tip } from './setting.js';
import { keepDraft } from './drafts.js';
import { createRecorder } from './voice.js';
import { resolver, sections, itemsIn, folderOf } from './brain-links.js';
import { buildTree, brainTree, crumbs, folderName, pageTitle, ago, bi } from './brain-tree.js';
import { openEditor, readPageDraft, dropPageDraft, armTodos, todoLines, toggleTodo, showHistory } from './brain-edit.js';
import { tabStrip, readTabs, keepTabs, tabsBody, fromServer, victim, navFolded, keepNavFolded, MAX_TABS } from './brain-tabs.js';

const LONG_PAGE = 1800;            // characters of a page's body above which it opens mostly folded
const phone = () => window.matchMedia('(max-width: 599px)').matches;

// Kept between visits to the screen (each step into a folder is a new visit): the agents, and each brain's
// listing (asked again every time; the server answers 304 through the browser's cache when nothing changed).
// (tabs: the last tab list sent for each brain, ahead of what a shelf read may still say a moment later)
const memo = { agents: null, agentsAt: 0, index: new Map(), shelf: new Map(), lastPage: new Map(), tabs: new Map() };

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
  const tabsOn = !phone();           // pages as tabs: a desktop and a tablet; a phone shows one page at a time

  let index = memo.index.get(agent.name) || null;
  let shelf = memo.shelf.get(agent.name) || { pins: [], recent: [] };
  let tree = index ? buildTree(index) : null;
  let deleted = [];                  // the Deleted list (the last 30 days)
  const pinned = (path) => shelf.pins.includes(path);
  const treeUI = brainTree({ agent: agent.name, link, folderLink, pinned,
    go: (to) => { const d = interpret(to); if (tabsOn && d && d.folder !== undefined) stepInto(d.folder); else location.hash = to; } });
  let askVoice = null;               // the request box's recorder (askBox)
  const offs = [];                   // what to undo when the screen goes (open ⋯ menus)

  // What an address asks for: a page, or a folder ('' = the whole brain)
  function interpret(address) {
    const pre = `#/brain/${agent.name}`;
    if (!address || !address.startsWith(pre) || (address.length > pre.length && address[pre.length] !== '/')) return null;
    const edit = address.endsWith('?edit');
    const parts = address.slice(pre.length).replace(/\?edit$/, '').split('/').slice(1)
      .map((p) => { try { return decodeURIComponent(p); } catch (e) { return p; } });
    const r = parts.join('/');
    if (!r || r.endsWith('/')) return { folder: r.replace(/\/+$/, '') };
    if (/\.md$/i.test(r) || (index && index.pages.some((p) => p.path === r))) return { page: r, edit };
    if (tree && tree.get(r)) return { folder: r };
    return { page: r, edit };
  }
  let pagePath = null, at = '';
  const route = () => {
    if (!raw || raw.endsWith('/')) { at = raw.replace(/\/+$/, ''); pagePath = null; return; }
    if (/\.md$/i.test(raw) || (index && index.pages.some((p) => p.path === raw))) { pagePath = raw; at = folderOf(raw); return; }
    if (tree && tree.get(raw)) { at = raw; pagePath = null; return; }
    pagePath = raw; at = folderOf(raw);
  };
  route();

  // The open pages. Each tab keeps its own article (hidden while another is in front), so its place on the page, its
  // folds and an editor in it survive switching. A phone has one tab, as one page at a time, and no strip.
  //   { id, path, title, el, back: [paths came from], editor, data, loaded, used (when last in front), gone (deleted),
  //     backlinks (how many pages link here), seq (a newer draw makes an older one stop), scroll }
  let tabs = [], active = null, clock = 0, ids = 0, booted = false, acted = false, persistTimer = null, toastTimer = null;
  const wrap = h('div', { class: 'brain' });
  const nav = h('nav', { class: 'brain-nav', 'aria-label': 'Pages' });
  const pagesBox = h('div', { class: 'brain-pages' });
  const overviewEl = h('article', { class: 'doc bt-overview-page' });
  const toast = h('div', { class: 'bt-toast', role: 'status', 'aria-live': 'polite', hidden: true });
  const conflictsBox = h('div', { class: 'conflicts', hidden: true });
  const strip = tabsOn ? tabStrip({ onPick: (t) => { acted = true; activate(t); }, onClose: (t) => { acted = true; closeTab(t); }, onFold: () => foldNav() }) : null;
  const setMode = () => {
    wrap.classList.toggle('on-page', !!pagePath);
    wrap.classList.toggle('on-folder', !pagePath);
  };
  setMode();
  const titleFor = (path) => {
    const p = index && index.pages.find((x) => x.path === path);
    return p ? pageTitle(p) : noteTitle(path.replace(/^.*\//, '').replace(/\.md$/i, ''));
  };

  // ── the page list can fold to a slim strip (kept on this device) ─────────────────────────────────────────
  let folded = tabsOn && navFolded();
  function foldNav(on = !folded) {
    folded = on; keepNavFolded(on);
    wrap.classList.toggle('nav-folded', on);
    drawStrip();
  }
  wrap.classList.toggle('nav-folded', folded);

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

  // ── the left side (a phone's browse screen): search, Pinned, Recent, where you are, the tree, Deleted ───────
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

  // New page (phase 2): in the folder you are looking at (or any other), on a phone too. The editor opens on it.
  function newPageForm() {
    const title = h('input', { id: 'np-title', type: 'text', placeholder: 'Title', maxlength: '80' });
    const folder = h('select', { id: 'np-folder' });
    const note = h('div', { class: 'result when', role: 'status' });
    const fillFolders = (pick) => {
      const all = index ? index.folders : [];
      folder.replaceChildren(h('option', { value: '' }, 'The top of the brain'),
        ...all.map((f) => h('option', { value: f }, f.split('/').map((_, i, a) => folderName(a.slice(0, i + 1).join('/'))).join(' › '))));
      folder.value = all.includes(pick) ? pick : '';
      hint();
    };
    const hint = () => { note.textContent = /^(inbox|daily)(\/|$)/.test(folder.value) ? `${agent.display_name} writes in this folder too.` : ''; };
    folder.addEventListener('change', hint);
    const form = h('form', { class: 'new-page', hidden: true, onsubmit: async (e) => {
      e.preventDefault();
      if (!title.value.trim()) { note.textContent = 'Give the page a title.'; title.focus(); return; }
      const r = await api(`${base}/page`, { method: 'POST', body: { folder: folder.value, title: title.value } }).catch(() => null);
      const out = r ? await r.json().catch(() => ({})) : {};
      if (!r || !r.ok) { note.textContent = out.message || 'Could not create the page.'; return; }
      memo.index.delete(agent.name);
      if (!tabsOn) { location.hash = `${link(out.path)}?edit`; return; }
      form.hidden = true; opener.hidden = false; title.value = '';
      acted = true;
      await refreshIndex(true).catch(() => {});
      openTab(out.path, { edit: true });
    } },
    h('label', { for: 'np-title', class: 'field-label' }, 'New page title'), title,
    h('label', { for: 'np-folder', class: 'field-label' }, 'Goes in'), folder,
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn small-btn' }, 'Create'),
      h('button', { type: 'button', class: 'btn quiet small-btn', onclick: () => { form.hidden = true; opener.hidden = false; } }, 'Cancel')),
    note);
    const opener = h('button', { type: 'button', class: 'btn mx-new brain-new', onclick: () => form.openFor(pagePath ? folderOf(pagePath) : at) }, icon(ICONS.plus), ' New page');
    form.openFor = (f) => { fillFolders(f); form.hidden = false; opener.hidden = true; focusIfKeyboard(title); };
    return h('div', { class: 'bt-new' }, opener, form);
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

  // The Deleted list: the last 30 days, each with when and by whom, and Restore. A row opens the last version in a tab.
  const byWho = (who) => (who === 'agent' ? agent.display_name : who || 'someone');
  function deletedRows() {
    return deleted.map((d) => h('li', { class: 'bt-row k-page bt-deleted', 'data-deleted': d.path },
      h('span', { class: 'bt-gap', 'aria-hidden': 'true' }),
      h('a', { class: 'bt-go', href: link(d.path), title: d.path },
        h('span', { class: 'bt-kind', 'aria-hidden': 'true' }, bi('file')),
        h('span', { class: 'bt-label' }, h('span', { class: `bt-name${noteTitle(d.title).length > 14 ? ' long' : ''}` }, noteTitle(d.title)),
          h('span', { class: 'bt-meta' }, `${ago(d.when)} by ${byWho(d.who)}`))),
      h('button', { type: 'button', class: 'btn quiet small bt-restore', 'aria-label': `Restore ${noteTitle(d.title)}`, onclick: (e) => { e.currentTarget.disabled = true; restorePage(d); } }, 'Restore')));
  }
  async function loadDeleted() {
    try { deleted = (await getJSON(`${base}/deleted`)).pages || []; } catch (e) { return; }
    if (alive) drawNav();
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
      folderHead, ...(treeHead ? [treeHead] : []), treeUI.render(tree, at, pagePath || memo.lastPage.get(agent.name) || null),
      ...(deleted.length && (!at || !phone()) ? [sec('deleted', 'Deleted', deletedRows(), String(deleted.length), false)] : []));
    search.placeholder = `Search ${index.pages.length} page${index.pages.length === 1 ? '' : 's'}`;
    markOpen();
    const cur = browse.querySelector('.bt-list:not(.bt-shelf-list) .bt-row.current');
    if (cur && phone() && !pagePath) requestAnimationFrame(() => cur.scrollIntoView({ block: 'center' }));
    if (cur && !phone()) requestAnimationFrame(() => cur.scrollIntoView({ block: 'nearest' }));
  }
  // The rows of pages that have a tab open (the lit one is `current`, as the tree draws it)
  function markOpen() {
    if (!tabsOn) return;
    const open = new Set(tabs.map((t) => t.path));
    for (const a of nav.querySelectorAll('.bt-row.k-page > .bt-go[data-path]')) {
      a.parentElement.classList.toggle('has-tab', open.has(a.dataset.path));
      a.parentElement.classList.toggle('current', a.dataset.path === pagePath);
      if (a.dataset.path === pagePath) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    }
  }

  function drawConflicts() {
    // Two versions of a page (changed in two places while brains were synced to phones; both were kept)
    // (shown at the top of the brain only: Notifications has them too)
    const conflicts = (index && !pagePath && !at && index.conflicts) || [];
    conflictsBox.hidden = !conflicts.length;
    const why = tip('Two versions', 'It was changed in two places before they synced, so both versions were kept.');
    conflictsBox.replaceChildren(...(conflicts.length ? [
      h('strong', {}, conflicts.length === 1 ? 'A page has two versions' : `${conflicts.length} pages have two versions`, ' ', why.btn), why.more,
      h('p', { class: 'when' }, 'Keep what you want in the page, then ask the agent to delete the other copy.'),
      h('ul', {}, conflicts.map((c) => h('li', {}, h('a', { href: link(c.of) }, c.title), ': ', h('a', { href: link(c.path) }, 'the other copy')))),
    ] : []));
  }

  // ── a short message at the foot of the screen, with an action (Undo, Open) ──────────────────────────────
  function say(words, action = null, ms = 6000) {
    clearTimeout(toastTimer);
    toast.replaceChildren(words, ...(action ? [' ', h('button', { type: 'button', class: 'bt-toast-act', onclick: () => { toast.hidden = true; action.run(); } }, action.label)] : []));
    toast.hidden = false;
    toastTimer = setTimeout(() => { toast.hidden = true; }, ms);
  }

  // ── add or change by asking the agent ──────────────────────────────────
  // By voice too (5 Dec): the chat's recorder (voice.js). The words show under the box ("You said: …"), so you can
  // see what was heard, and go as the request; a typed draft in the box is left as it is.
  // One box on screen, in the tab in front (it moves with it; a new one is made, the typed words kept as a draft).
  function askBox(tab) {
    const page = tab ? tab.path : null;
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
        if (tab && tabs.includes(tab) && !tab.editor) await showPage(tab, true);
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
  // The box goes to the tab in front (and leaves the others, so its id is on the page once)
  function moveAsk(tab) {
    const old = tab.el.querySelector(':scope > .ask');
    const fresh = askBox(tab);
    if (old) old.replaceWith(fresh); else tab.el.append(fresh);
  }

  // ── the desktop's right side with no page open: this week's changes ─────────────────────────────────────
  async function showOverview() {
    overviewEl.replaceChildren(h('div', { class: 'doc-head' }, h('h1', {}, at ? folderName(at) : `${agent.display_name}: brain`)),
      askBox(null), h('div', { class: 'doc-body bt-overview' }, loading('rows', 4)));
    if (phone()) return;
    let d;
    try { d = await getJSON(`${base}/changes`); } catch (e) { d = { changes: [] }; }
    if (!alive || pagePath) return;
    const body = overviewEl.querySelector('.bt-overview');
    if (!body) return;
    body.replaceChildren(h('h2', { class: 'bt-caps' }, 'Changed this week'),
      ...(d.changes && d.changes.length ? d.changes.map((c) => h('a', { href: link(c.path), class: 'bt-hit' }, h('strong', {}, noteTitle(c.title)),
        h('span', { class: 'bt-where' }, when(c.when)), c.summary ? h('span', { class: 'bt-snip' }, c.summary) : null))
        : [none('Nothing changed this week.')]));
  }

  // ── tabs: open, bring to the front, close, keep ────────────────────────────────────────────────────────
  const drawStrip = () => { if (strip) strip.draw(tabs, active, folded); };
  // The address always names the page in front (changed in place: no screen is drawn again, an editor stays open)
  function syncAddress() {
    if (!tabsOn || !booted) return;
    const to = active ? `${link(active.path)}${active.editor ? '?edit' : ''}` : folderLink(at);
    try { history.replaceState(history.state, '', to); } catch (e) { /* no history */ }
  }
  // Kept on this device now and with the login a moment later (several changes in a row make one request; leaving the
  // screen or the page sends what is waiting at once)
  let waiting = null;
  function sendTabs() {
    clearTimeout(persistTimer); persistTimer = null;
    const body = waiting; waiting = null;
    if (!body) return;
    memo.tabs.set(agent.name, body);
    if (JSON.stringify(body) === JSON.stringify(shelf.tabs || tabsBody([], 0))) return;
    api(`${base}/tabs`, { method: 'PUT', body }).then(() => { shelf = { ...shelf, tabs: body.panes[0].length ? body : null }; memo.shelf.set(agent.name, shelf); }).catch(() => {});
  }
  function persist() {
    if (!tabsOn || !booted) return;
    const keep = tabs.filter((t) => !t.gone);
    const paths = keep.map((t) => t.path);
    keepTabs(agent.name, paths, Math.max(0, keep.indexOf(active)));
    waiting = tabsBody(paths, Math.max(0, keep.indexOf(active)));
    memo.tabs.set(agent.name, waiting);
    clearTimeout(persistTimer);
    persistTimer = setTimeout(sendTabs, 1000);
  }
  const leaving = () => sendTabs();
  window.addEventListener('pagehide', leaving);
  function makeTab(path) {
    const t = { id: ++ids, path, title: titleFor(path), back: [], editor: null, data: null, loaded: false, used: ++clock, gone: null, backlinks: null, seq: 0, scroll: 0 };
    t.el = h('article', { class: 'doc bt-page', hidden: true, 'data-path': path });
    return t;
  }
  // Bring a tab to the front (the page is drawn the first time it is)
  function activate(tab, { keepAt = false } = {}) {
    if (active && active !== tab) active.scroll = window.scrollY;
    const was = active;
    active = tab; tab.used = ++clock;
    for (const t of tabs) { t.el.hidden = t !== tab; if (t !== tab) t.el.querySelector(':scope > .ask')?.remove(); }
    overviewEl.remove();
    pagePath = tab.path;
    if (!keepAt) at = folderOf(tab.path);
    setMode();
    if (!tab.loaded) { markOpen(); showPage(tab); } else {
      moveAsk(tab);
      drawNav();
      if (was !== tab) requestAnimationFrame(() => window.scrollTo(0, tab.scroll || 0));
    }
    if (!keepAt) syncAddress();
    drawStrip(); persist();
  }
  // No page open: this week's changes
  function showNone() {
    active = null; pagePath = null; setMode();
    for (const t of tabs) t.el.hidden = true;
    pagesBox.append(overviewEl);
    drawConflicts(); showOverview(); drawNav(); syncAddress(); drawStrip(); persist();
  }
  // Open a page: in its tab if it has one, else in a new tab after the one in front (or, sameTab, in that one with a way back)
  function openTab(path, { background = false, sameTab = false, edit: wantEdit = false } = {}) {
    let t = tabs.find((x) => x.path === path);
    if (t) {
      if (t.gone) { t.gone = null; t.loaded = false; }
      if (!background) activate(t);
      if (wantEdit && t.loaded && t.data) edit(t, t.data);
      else if (wantEdit) t.wantEdit = true;
      return t;
    }
    if (!tabsOn) sameTab = true;
    if (sameTab && active && !active.editor) {
      retarget(active, path, tabsOn);
      if (wantEdit) active.wantEdit = true;
      return active;
    }
    if (tabs.length >= MAX_TABS) {
      const v = victim(tabs, active);
      if (!v) { say('Eight pages are open for editing: close one first.'); return null; }
      closeTab(v);
    }
    t = makeTab(path);
    if (background) t.used = Math.max(0, clock - 0.5);
    const i = active ? tabs.indexOf(active) + 1 : tabs.length;
    tabs.splice(i, 0, t);
    pagesBox.append(t.el);
    if (wantEdit) t.wantEdit = true;
    if (background) { drawStrip(); persist(); markOpen(); } else activate(t);
    return t;
  }
  // The same tab shows another page (a link inside a page); its ‹ goes back
  function retarget(tab, path, remember) {
    if (remember) tab.back.push(tab.path);
    tab.seq++;
    Object.assign(tab, { path, title: titleFor(path), data: null, loaded: false, gone: null, backlinks: null, wantEdit: false });
    tab.el.setAttribute('data-path', path);
    if (tab === active) { window.scrollTo(0, 0); activate(tab); } else { drawStrip(); persist(); }
  }
  function goBack(tab) {
    let to = null;
    while (tab.back.length && !to) { const p = tab.back.pop(); if (!tabs.some((t) => t !== tab && t.path === p)) to = p; }
    if (to) retarget(tab, to, false);
  }
  async function closeTab(tab) {
    if (tab.closing) return;
    tab.closing = true;
    if (tab.editor) { try { await tab.editor.leave(); } catch (e) { /* its words are kept on this device */ } }
    tab.seq++;
    const i = tabs.indexOf(tab);
    if (i < 0) return;
    tabs.splice(i, 1);
    tab.el.remove();
    if (active === tab) {
      const next = tabs[i] || tabs[i - 1] || null;
      active = null;
      if (next) activate(next); else showNone();
    } else { drawStrip(); persist(); markOpen(); }
    markOpen();
  }
  // The tabs as the login keeps them: opened (not drawn) now, the one in front drawn
  function restoreTabs(saved, front) {
    for (const t of tabs) t.el.remove();
    tabs = (saved ? saved.paths : []).map(makeTab);
    for (const t of tabs) pagesBox.append(t.el);
    if (front == null) return saved ? tabs[saved.active] || tabs[0] || null : null;
    let t = tabs.find((x) => x.path === front);
    if (!t) {
      t = makeTab(front);
      tabs.splice(Math.min(tabs.length, saved ? saved.active + 1 : 0), 0, t);
      pagesBox.append(t.el);
      while (tabs.length > MAX_TABS) { const v = tabs.find((x) => x !== t); v.el.remove(); tabs.splice(tabs.indexOf(v), 1); }
    }
    return t;
  }

  // Links and keys inside the Brain, on a desktop: nothing redraws the screen. From the list a link opens a tab; inside
  // a page it opens in the same tab (a tab being edited is not left: a new tab); Ctrl/⌘-click or middle-click opens a tab
  // behind; a folder steps the list in place.
  function stepInto(folder) {
    at = folder;
    drawNav();
    if (!active) { drawConflicts(); showOverview(); }
    try { history.replaceState(history.state, '', folderLink(folder)); } catch (e) { /* no history */ }
  }
  function followLink(e, background) {
    if (!tabsOn) return;
    const a = e.target.closest && e.target.closest('a[href^="#/brain/"]');
    if (!a || !wrap.contains(a)) return;
    const dest = interpret(a.getAttribute('href'));
    if (!dest) return;
    e.preventDefault();
    acted = true;
    if (dest.folder !== undefined) { if (!background) stepInto(dest.folder); return; }
    const inPage = active && a.closest('.bt-page') === active.el;
    openTab(dest.page, { background, sameTab: !!inPage && !background && !active.editor, edit: dest.edit });
  }
  wrap.addEventListener('click', (e) => { if (e.button === 0 && !e.defaultPrevented && !e.shiftKey && !e.altKey) followLink(e, e.ctrlKey || e.metaKey); });
  wrap.addEventListener('auxclick', (e) => { if (e.button === 1) followLink(e, true); });
  wrap.addEventListener('keydown', (e) => {
    if (e.altKey && e.key === 'ArrowLeft' && active && active.back.length && !/^(INPUT|TEXTAREA)$/.test((e.target.tagName || ''))) { e.preventDefault(); goBack(active); }
  });

  // ── read a page ────────────────────────────────────────────────────────
  function redrawPin() {
    const t = active;
    const old = t && t.head && t.head.querySelector('.bt-pin');
    if (old && t.data) old.replaceWith(pinButton(t.data.path, pageTitle(t.data)));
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

  // The page's ⋯: History, and Delete (not for a key page or a note about a Vault file: the reason is beside it)
  function pageMenu(tab, d) {
    const why = d.key ? 'A key page: it cannot be deleted' : d.path.startsWith('files/') ? 'Delete the file in Vault' : '';
    const btn = h('button', { type: 'button', class: 'icon-btn bt-more', 'aria-label': 'More: history, delete', title: 'More', 'aria-haspopup': 'menu', 'aria-expanded': 'false' }, '⋯');
    const item = (label, fn, off = '') => {
      const b = h('button', { type: 'button', class: 'bt-menu-item', role: 'menuitem', disabled: !!off, onclick: () => { shut(); fn(); } }, label);
      return off ? h('div', { class: 'bt-menu-row' }, b, h('span', { class: 'bt-menu-why' }, off)) : b;
    };
    const menu = h('div', { class: 'bt-menu', role: 'menu', hidden: true },
      item('History', () => showHistory({ agent, base, page: d, restore: (text) => {
        const ed = edit(tab, d);
        if (ed && ed.area) { ed.area.value = text; ed.area.dispatchEvent(new Event('input', { bubbles: true })); }
      } })),
      item('Delete', () => deletePage(tab, d), why));
    const outside = (e) => { if (!menu.contains(e.target) && e.target !== btn) shut(); };
    const keys = (e) => { if (e.key === 'Escape') { shut(); btn.focus(); } };
    function shut() { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); document.removeEventListener('click', outside, true); document.removeEventListener('keydown', keys, true); }
    btn.addEventListener('click', () => {
      if (!menu.hidden) { shut(); return; }
      menu.hidden = false; btn.setAttribute('aria-expanded', 'true');
      document.addEventListener('click', outside, true); document.addEventListener('keydown', keys, true);
      menu.querySelector('.bt-menu-item:not(:disabled)')?.focus();
    });
    offs.push(shut);
    return h('div', { class: 'bt-menu-wrap' }, btn, menu);
  }

  async function showPage(tab, keepAsk = false) {
    const path = tab.path;
    const mine = ++tab.seq;
    const live = () => alive && tabs.includes(tab) && tab.seq === mine;
    const ask = keepAsk ? tab.el.querySelector(':scope > .ask') : null;
    if (!keepAsk) tab.el.replaceChildren(loading());
    let d;
    try {
      d = await getJSON(`${base}/page?path=${encodeURIComponent(path)}`);
    } catch (e) {
      if (!live()) return;
      if (e.status === 404) {
        const gone = await findDeleted(path);
        if (!live()) return;
        if (gone) return showDeleted(tab, gone);
      }
      tab.loaded = true;
      tab.el.replaceChildren(crumbs(folderOf(path), folderLink, { lastIsLink: true }),
        h('div', { class: 'notice' }, e.status === 404 ? 'There is no page here: it may have been moved or deleted.' : 'Could not open this page.'));
      return;
    }
    if (!live()) return;
    tab.data = d; tab.loaded = true; tab.gone = null;
    tab.title = noteTitle(d.title);
    memo.lastPage.set(agent.name, d.path);
    getJSON(`${base}/shelf`).then((s) => { shelf = { ...s, tabs: shelf.tabs }; memo.shelf.set(agent.name, shelf); }).catch(() => {});
    const body = d.text.replace(/^# .*\n?/, '');
    const opts = { link: linkFor(d.path) };
    const { intro, parts, heads } = sections(body);
    // To-dos tick on the page: each part knows how many of the page's to-dos come before its first
    const todosBefore = [0];
    [intro, ...parts.map((x) => x.body)].forEach((t, i) => todosBefore.push(todosBefore[i] + todoLines(t).length));
    const tick = (k, words) => tickTodo(tab, d, k, words);
    const key = `${agent.name}:${d.path}`;
    const long = body.length > LONG_PAGE;
    const kept = foldsOf(key);
    const open = new Set(kept || (long ? [0] : parts.map((_, i) => i)));
    const save = () => keepFolds(key, [...open]);
    const foldEls = parts.map((s, n) => {
      const id = `sec-${tab.id}-${n}`;
      const holder = h('div', { class: 'fold-body', id, hidden: !open.has(n) });
      const count = h('span', { class: 'bt-count', hidden: open.has(n) }, String(itemsIn(s.body)));
      const btn = h('button', { type: 'button', class: 'fold-head', 'aria-expanded': String(open.has(n)), 'aria-controls': id },
        h('span', { class: `bt-chev-icon${open.has(n) ? ' open' : ''}`, 'aria-hidden': 'true' }, bi('chevron')),
        h('span', { class: 'fold-title' }, plainWords(s.title)), count);
      const fill = () => { if (!holder.childElementCount) { holder.replaceChildren(...(s.body.trim() ? markdown(s.body, opts) : [h('p', { class: 'when' }, 'Nothing under this heading yet.')])); armTodos(holder, todosBefore[n + 1], tick); } };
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
        target = [...tab.el.querySelectorAll('.doc-body h2, .doc-body h3, .doc-body h4')].find((el) => el.textContent.trim() === plainWords(x.title));
      }
      if (target) { target.scrollIntoView({ block: 'start', behavior: 'smooth' }); target.focus({ preventScroll: true }); }
    };
    const backlinks = h('section', { class: 'bt-backlinks', hidden: true, 'aria-label': 'Pages that link here' });
    const introEl = h('div', { class: 'doc-intro' }, ...(body.trim() ? markdown(intro, opts) : [h('p', { class: 'when' }, 'This page is empty.')]));
    armTodos(introEl, 0, tick);
    // The browser's own replaceChildren writes a missing part as the word "null" (11 Dec: it showed under "Changed …").
    const way = crumbs(folderOf(d.path), folderLink, { lastIsLink: true });
    tab.head = h('div', { class: 'doc-head' });
    tab.head.replaceChildren(...[tab.back.length
      ? h('div', { class: 'bt-pagebar' }, h('button', { type: 'button', class: 'icon-btn bt-tab-back', 'aria-label': `Back to ${titleFor(tab.back[tab.back.length - 1])}`,
        title: `Back to ${titleFor(tab.back[tab.back.length - 1])}`, onclick: () => goBack(tab) }, '‹'), way) : way,
      h('div', { class: 'doc-title-row' }, h('h1', {}, noteTitle(d.title)),
        h('div', { class: 'doc-tools' },
          heads && heads.length > 1 ? h('button', { type: 'button', class: 'icon-btn bt-outline', 'aria-label': 'Outline: jump to a section', title: 'Outline', onclick: () => outline(heads, openSection) }, bi('outline')) : null,
          pinButton(d.path, noteTitle(d.title)),
          h('button', { type: 'button', class: 'btn quiet small bt-edit', 'aria-label': 'Edit this page', onclick: () => edit(tab, d) }, icon(ICONS.pencil), h('span', { class: 'btn-words' }, ' Edit')),
          pageMenu(tab, d))),
      d.modified ? h('p', { class: 'doc-meta' }, icon(ICONS.clock), ` Changed ${ago(d.modified)}${d.last_by ? ` by ${d.last_by === 'agent' ? agent.display_name : d.last_by}` : ''}`) : null,
      draftNotice(tab, d)].filter(Boolean));
    tab.el.replaceChildren(tab.head,
      ask || (tab === active ? askBox(tab) : null),
      h('div', { class: 'doc-body' },
        introEl,
        ...foldEls.map((f) => f.el),
        parts.length > 1 ? h('div', { class: 'fold-foot' }, allBtn) : null,
        backlinks),
      // (No "Changed ." when the page has no date, 23 Nov.)
      h('div', { class: 'doc-foot when' }, d.modified ? `Changed ${when(d.modified)}. ` : '', h('span', { class: 'wide-only' }, `Your edits win: ${agent.display_name} keeps what you write.`)));
    drawStrip();
    if (tab === active) drawNav();
    if (tab.wantEdit) { tab.wantEdit = false; edit(tab, d); }
    // Linked from: the pages that link here (fetched after the page is on screen)
    getJSON(`${base}/backlinks?path=${encodeURIComponent(d.path)}`).then((bl) => {
      if (!live() || tab.path !== d.path) return;
      tab.backlinks = bl.links.length;
      if (!bl.links.length) return;
      const n = bl.links.length;
      let shown = n <= 5;
      const list = h('div', { class: 'bl-list', id: `bl-list-${tab.id}`, hidden: !shown }, ...bl.links.map((x) => h('a', { href: link(x.path), class: 'bl-link' },
        h('strong', {}, noteTitle(x.title)), x.context ? h('span', {}, x.context) : null)));
      const btn = h('button', { type: 'button', class: 'fold-head bl-head', 'aria-expanded': String(shown), 'aria-controls': `bl-list-${tab.id}` },
        h('span', { class: `bt-chev-icon${shown ? ' open' : ''}`, 'aria-hidden': 'true' }, bi('chevron')), bi('link'),
        h('span', {}, `Linked from ${n}${bl.more ? '+' : ''} page${n === 1 ? '' : 's'}`));
      btn.addEventListener('click', () => { shown = !shown; list.hidden = !shown; btn.setAttribute('aria-expanded', String(shown)); btn.querySelector('.bt-chev-icon').classList.toggle('open', shown); });
      backlinks.replaceChildren(h('h2', { class: 'bl-h' }, btn), list);
      backlinks.hidden = false;
    }).catch(() => {});
  }

  // ── delete, the Deleted list, restore ──────────────────────────────────────────────────────────────────
  async function findDeleted(path) {
    try { deleted = (await getJSON(`${base}/deleted`)).pages || []; } catch (e) { return null; }
    if (alive) drawNav();
    return deleted.find((x) => x.path === path) || null;
  }
  // A page deleted (here, or on another device whose tabs came with the login): its last version, greyed, with Restore
  async function showDeleted(tab, entry) {
    const mine = tab.seq;
    let was;
    try { was = await getJSON(`${base}/page?path=${encodeURIComponent(entry.path)}&rev=${entry.last_rev}`); } catch (e) { was = null; }
    if (!alive || !tabs.includes(tab) || tab.seq !== mine) return;
    tab.loaded = true; tab.gone = entry; tab.title = noteTitle(entry.title); tab.data = null;
    tab.head = h('div', { class: 'doc-head' }, crumbs(folderOf(entry.path), folderLink, { lastIsLink: true }),
      h('div', { class: 'doc-title-row' }, h('h1', {}, noteTitle(entry.title))));
    const restoreBtn = h('button', { type: 'button', class: 'btn small bt-restore-page', onclick: () => { restoreBtn.disabled = true; restorePage(entry, tab); } }, 'Restore');
    tab.el.replaceChildren(tab.head,
      h('div', { class: 'notice bt-gone', role: 'status' }, h('span', {}, `Deleted ${ago(entry.when)} by ${byWho(entry.who)}.`), restoreBtn),
      h('div', { class: 'doc-body bt-gone-body', 'aria-label': 'The page as it was' },
        ...(was ? markdown(was.text.replace(/^# .*\n?/, ''), { link: linkFor(entry.path) }) : [none('The last version could not be read.')])));
    drawStrip(); persist();
  }
  async function deletePage(tab, d) {
    const name = noteTitle(d.title);
    const n = tab.backlinks || 0;
    const lines = [n ? `${n} page${n === 1 ? ' links' : 's link'} to it: ${n === 1 ? 'its link' : 'their links'} will show as missing.` : '',
      'You can restore it from Deleted for 30 days.'].filter(Boolean);
    if (!await ask({ title: `Delete “${name}”?`, text: lines, yes: 'Delete', danger: true })) return;
    let force = false;
    for (let tries = 0; tries < 2; tries++) {
      const r = await api(`${base}/page?path=${encodeURIComponent(d.path)}${force ? '&force=1' : ''}`, { method: 'DELETE' }).catch(() => null);
      const out = r ? await r.json().catch(() => ({})) : {};
      if (r && r.status === 409 && out.error === 'being_edited') {
        if (!await ask({ title: `${out.who} has “${name}” open`, text: [`${out.who} has it open in the editor.`, 'Their last words stay on their device.'], yes: 'Delete anyway', danger: true })) return;
        force = true; continue;
      }
      if (!r || !r.ok) { say(out.message || 'Could not delete the page.'); return; }
      memo.index.delete(agent.name);
      acted = true;
      await closeTab(tab);
      say(`“${name}” deleted.`, { label: 'Undo', run: () => restorePage({ path: d.path, rev: out.rev, title: d.title }) }, 10000);
      refreshIndex(true).then((c) => { if (c && alive) drawNav(); }).catch(() => {});
      loadDeleted();
      return;
    }
  }
  async function restorePage(entry, tab = null) {
    const r = await api(`${base}/restore`, { method: 'POST', body: { path: entry.path, rev: entry.rev } }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (r && r.status === 409 && out.error === 'exists') {
      say(`A page called “${noteTitle(entry.title)}” is there again.`, { label: 'Open it', run: () => openTab(entry.path) });
      loadDeleted();
      return;
    }
    if (!r || !r.ok) { say(out.message || 'Could not restore the page.'); loadDeleted(); return; }
    memo.index.delete(agent.name);
    acted = true;
    await refreshIndex(true).catch(() => {});
    loadDeleted();
    say(`“${noteTitle(entry.title)}” is back.`);
    const t = tab && tabs.includes(tab) ? tab : null;
    if (t) { t.gone = null; t.loaded = false; if (t === active) activate(t); else drawStrip(); } else openTab(entry.path);
  }

  // ── edit a page by hand (phase 2: brain-edit.js) ───────────────────────────────────────────────────────────
  function edit(tab, d, draft = readPageDraft(agent.name, d.path)) {
    if (tab.editor) return tab.editor;
    if (draft && draft.text === d.text) { dropPageDraft(agent.name, d.path); draft = null; }
    if (tab === active) { pagePath = d.path; at = folderOf(d.path); setMode(); }
    tab.editor = openEditor({ agent, base, page: { ...d }, draft, mount: tab.el, linkFor, pages: () => (index ? index.pages : []),
      idSuffix: tabsOn ? `-${tab.id}` : '', ownLeave: tabsOn,
      onClose: async ({ kept }) => {
        tab.editor = null;
        if (!alive || tab.closing) return;
        drawStrip(); syncAddress();
        await refreshIndex(true).catch(() => {});
        if (alive && !tab.closing && tabs.includes(tab) && tab.path === d.path) await showPage(tab);
        if (kept && alive) tab.el.querySelector('.bt-draft')?.scrollIntoView({ block: 'nearest' });
      } });
    drawStrip(); syncAddress();
    return tab.editor;
  }

  // Words typed in the editor and not saved yet (a lost signal, a closed tab): offered back on the page.
  function draftNotice(tab, d) {
    const draft = readPageDraft(agent.name, d.path);
    if (!draft || draft.text === d.text) { if (draft) dropPageDraft(agent.name, d.path); return null; }
    const box = h('div', { class: 'notice bt-draft', role: 'status' },
      h('span', {}, `You have changes to this page not saved yet, from ${when(Math.round(draft.at / 1000))}.`),
      h('div', { class: 'row' },
        h('button', { type: 'button', class: 'btn small', onclick: () => edit(tab, d, draft) }, 'Keep editing'),
        h('button', { type: 'button', class: 'btn quiet small', onclick: () => { dropPageDraft(agent.name, d.path); box.remove(); } }, 'Discard')));
    return box;
  }

  // A to-do ticked on the page: that one line saved (merged with anything changed meanwhile, like any save).
  async function tickTodo(tab, d, k, words) {
    const t = toggleTodo(d.text, k, words);
    if (!t) { edit(tab, d); return false; }                    // not the line it looks like: let them do it in the editor
    let r, out;
    try {
      r = await api(`${base}/page`, { method: 'PUT', body: { path: d.path, text: t.text, base_text: d.text, base_version: d.version, editing: false } });
      out = await r.json().catch(() => ({}));
    } catch (e) { return false; }
    const here = () => alive && tabs.includes(tab) && tab.path === d.path;
    if (!r.ok) { if (here()) await showPage(tab, true); return false; }
    d.text = out.merged ? out.text : t.text; d.version = out.version;
    if (out.merged && here()) { await showPage(tab, true); return false; }
    return true;
  }

  // ── the listing: drawn from the copy kept since the last visit, then asked again ─────────────────────────
  async function refreshIndex(force = false) {
    if (force) memo.index.delete(agent.name);
    const d = await getJSON(base);
    if (!alive) return false;
    const changed = !index || d.version !== index.version;
    index = d; memo.index.set(agent.name, d); tree = buildTree(d);
    if (changed) {
      if (!booted) route();
      drawConflicts();
      let renamed = false;
      for (const t of tabs) { const n = t.gone ? t.title : titleFor(t.path); if (n !== t.title) { t.title = n; renamed = true; } }
      if (renamed) drawStrip();
    }
    return changed;
  }

  // Whose brain: the agent bar's switch. The title is for screen readers.
  const searchBox = h('div', { class: 'bt-search' }, h('span', { class: 'bt-search-icon', 'aria-hidden': 'true' }, icon(ICONS.search)), search, clear);
  // (a folded page list: three buttons in a slim strip)
  const slim = h('div', { class: 'bt-slim' },
    h('button', { type: 'button', class: 'icon-btn', 'aria-label': 'Show the page list', title: 'Show the page list', onclick: () => foldNav(false) }, '›'),
    h('button', { type: 'button', class: 'icon-btn', 'aria-label': 'Search the brain', title: 'Search', onclick: () => { foldNav(false); search.focus(); } }, icon(ICONS.search)),
    h('button', { type: 'button', class: 'icon-btn', 'aria-label': 'New page', title: 'New page', onclick: () => { foldNav(false); nav.querySelector('.brain-new')?.click(); } }, icon(ICONS.plus)));
  nav.append(...(tabsOn ? [slim] : []), searchBox, newPageForm(), results, browse);
  wrap.append(agentBar(agent, 'brain', agents), h('h1', { class: 'visually-hidden' }, `${agent.display_name}: brain`),
    conflictsBox, h('div', { class: 'brain-body' }, nav, h('div', { class: 'brain-col' }, ...(strip ? [strip.el] : []), pagesBox)), toast);
  root.replaceChildren(wrap);
  if (tabsOn) {                      // the strip from the copy kept on this device, before the login's own arrives
    const local = readTabs(agent.name);
    if (local) { restoreTabs(local); drawStrip(); }
  }
  drawNav();

  try {
    const shelfAsk = getJSON(`${base}/shelf`).then((s) => { shelf = s; memo.shelf.set(agent.name, s); }).catch(() => {});
    if (index) { drawConflicts(); refreshIndex().then((changed) => { if (changed && alive) drawNav(); }).catch(() => {}); } else await refreshIndex();
    await shelfAsk;
    if (!alive) return () => {};
    route(); setMode();
    const kept = tabsOn ? (acted ? null : fromServer(memo.tabs.get(agent.name) || shelf.tabs) || readTabs(agent.name)) : null;
    if (tabsOn && !acted) restoreTabs(kept, pagePath);
    booted = true;
    drawNav();
    if (pagePath && startEditing) history.replaceState(history.state, '', location.href.replace(/\?edit$/, ''));    // a reload shows the page
    if (!tabsOn) {
      if (pagePath) openTab(pagePath, { edit: startEditing });
      else showNone();
    } else if (pagePath) {
      const t = tabs.find((x) => x.path === pagePath) || openTab(pagePath);
      if (t) { if (startEditing) t.wantEdit = true; activate(t); }
    } else if (tabs.length) {
      const t = (kept && tabs[kept.active]) || tabs[0];
      activate(t, { keepAt: !!at });
    } else showNone();
    drawStrip();
    loadDeleted();
  } catch (e) {
    if (alive) overviewEl.replaceChildren(h('div', { class: 'notice' }, 'This brain could not be read.'));
    if (alive) { pagesBox.append(overviewEl); browse.replaceChildren(h('div', { class: 'notice' }, 'This brain could not be read.')); }
  }
  return () => {
    sendTabs();
    window.removeEventListener('pagehide', leaving);
    alive = false; clearTimeout(timer); clearTimeout(toastTimer);
    for (const off of offs) off();
    if (askVoice) askVoice.destroy();
    askVoice = null;
    for (const t of tabs) if (t.editor) t.editor.leave();
  };
}
