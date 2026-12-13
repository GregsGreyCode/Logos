// The Brain's page tree (Brain phase 1, 4 Dec), the same on a phone and a desktop: folded by default, a folder's
// name steps into it (the tree re-roots there, with a breadcrumb above and Back to come out), its arrow peeks inside
// without leaving (one level: never more than two indents however deep the brain is), and a big folder groups itself
// (daily notes by month, the newest month open; any other folder its newest 10 and "Show all", then A to Z). Only
// open folders and groups are drawn. A list of links and buttons with aria-expanded; on a desktop the arrow keys move
// through it (Right peeks in, Left folds or goes up).
import { h, icon, ICONS, noteTitle } from './util.js';
import { folderOf } from './brain-links.js';

export const BI = {
  ...ICONS,
  folder: ['M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z'],
  outline: ['M4 6h16', 'M8 12h12', 'M8 18h12'],
  link: ['M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1', 'M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1'],
};
export const bi = (n) => icon(BI[n]);

const TOP = ['projects', 'people', 'topics', 'daily', 'inbox', 'files'];
const NAMES = { projects: 'Projects', people: 'People', topics: 'Topics', daily: 'Daily notes', inbox: 'Inbox', files: 'Files' };
const HINTS = { inbox: 'the agent files these nightly', files: 'notes on photos and documents' };
const DATED = /^\d{4}-\d{2}-\d{2}/;
export const BIG = 30;                 // more pages than this in one folder: it groups itself
const NEWEST = 10;

export const folderName = (path) => {
  if (!path) return 'Brain';
  const last = path.slice(path.lastIndexOf('/') + 1);
  return !path.includes('/') && NAMES[last] ? NAMES[last] : last;
};
const stem = (path) => path.slice(path.lastIndexOf('/') + 1).replace(/\.md$/i, '');
export const pageTitle = (p) => noteTitle(p.title);

// "2 h ago", "yesterday", "3 days ago", "4 Dec"
export function ago(ts) {
  if (!ts) return '';
  const s = Date.now() / 1000 - ts;
  if (s < 90) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 2 * 86400) return 'yesterday';
  if (s < 7 * 86400) return `${Math.floor(s / 86400)} days ago`;
  return new Date(ts * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', year: s > 300 * 86400 ? 'numeric' : undefined });
}

// The listing as a tree: { root, get(path) }; each folder { path, name, folders, pages, count (all pages inside),
// newest, dated (its pages are dated notes) }.
export function buildTree(index) {
  const nodes = new Map();
  const node = (path) => {
    if (!nodes.has(path)) {
      const n = { path, name: folderName(path), folders: [], pages: [], count: 0, newest: 0, dated: false };
      nodes.set(path, n);
      if (path) node(folderOf(path)).folders.push(n);
    }
    return nodes.get(path);
  };
  node('');
  for (const f of index.folders || []) node(f);
  for (const p of index.pages || []) node(p.folder || '').pages.push(p);
  const byName = (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true });
  const topFirst = (a, b) => {
    const ia = a.path.includes('/') ? -1 : TOP.indexOf(a.path), ib = b.path.includes('/') ? -1 : TOP.indexOf(b.path);
    if (ia >= 0 || ib >= 0) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    return byName(a, b);
  };
  const finish = (n) => {
    let count = n.pages.length, newest = 0;
    for (const p of n.pages) newest = Math.max(newest, p.modified || 0);
    for (const f of n.folders) { finish(f); count += f.count; newest = Math.max(newest, f.newest); }
    n.count = count; n.newest = newest;
    n.folders.sort(topFirst);
    n.dated = n.pages.length > 0 && n.pages.filter((p) => DATED.test(stem(p.path))).length >= n.pages.length * 0.8;
    n.pages.sort(n.dated ? (a, b) => (stem(a.path) < stem(b.path) ? 1 : -1)
      : (a, b) => pageTitle(a).localeCompare(pageTitle(b), undefined, { sensitivity: 'base', numeric: true }));
  };
  finish(node(''));
  return { root: nodes.get(''), get: (path) => nodes.get(path) || null, size: (index.pages || []).length };
}

const countWords = (f) => `${f.count} page${f.count === 1 ? '' : 's'}`;
const PEEKS = 'logos.brain.peeks.';
const keepSet = (key) => {
  let s;
  try { s = new Set(JSON.parse(localStorage.getItem(key) || '[]')); } catch (e) { s = new Set(); }
  const save = () => { try { localStorage.setItem(key, JSON.stringify([...s].slice(-200))); } catch (e) { /* memory only */ } };
  return { has: (k) => s.has(k), toggle: (k, on = !s.has(k)) => { if (on) s.add(k); else s.delete(k); save(); return on; }, clear: () => { s.clear(); save(); } };
};

// One tree for one agent's brain. `link(path)` and `folderLink(path)` make the addresses; `pinned(path)` says
// whether a page or folder ("x/") is pinned. Peeks and open groups are remembered on this device.
// `go(address)`: how a key press moves to a folder (the Brain screen steps in place on a desktop); else the address changes.
export function brainTree({ agent, link, folderLink, pinned = () => false, go: step = (to) => { location.hash = to; } }) {
  const peeks = keepSet(`${PEEKS}${agent}`);
  const groups = keepSet(`logos.brain.groups.${agent}`);
  const showAll = new Set();
  let ids = 0;
  let redraw = () => {};

  const pinMark = (path) => (pinned(path) ? h('span', { class: 'bt-pinmark', title: 'Pinned' }, bi('pin'), h('span', { class: 'sr' }, ' (pinned)')) : null);

  function pageRow(p, level, current) {
    const here = p.path === current;
    return h('li', { class: `bt-row k-page${here ? ' current' : ''}`, style: `--lvl:${level}` },
      h('span', { class: 'bt-gap', 'aria-hidden': 'true' }),
      h('a', { class: 'bt-go', href: link(p.path), 'aria-current': here ? 'page' : null, 'data-path': p.path },
        h('span', { class: 'bt-kind', 'aria-hidden': 'true' }, bi('file')),
        h('span', { class: 'bt-label' }, h('span', { class: `bt-name${pageTitle(p).length > 14 ? ' long' : ''}` }, pageTitle(p)),
          p.modified ? h('span', { class: 'bt-meta' }, `changed ${ago(p.modified)}`) : null),
        pinMark(p.path)));
  }

  function folderRow(f, level, current, peekable) {
    const open = peekable && peeks.has(f.path);
    const id = `bt-${++ids}`;
    const hint = f.path === 'daily' && f.newest ? `newest ${ago(f.newest)}` : (!f.path.includes('/') && HINTS[f.path]) || '';
    const row = h('li', { class: `bt-row k-folder${open ? ' open' : ''}`, style: `--lvl:${level}` },
      peekable ? h('button', { type: 'button', class: `bt-chev${open ? ' open' : ''}`, 'aria-expanded': String(open), 'aria-controls': id,
        'aria-label': `${open ? 'Fold' : 'Peek into'} ${f.name}, ${countWords(f)}`, title: open ? 'Fold' : 'Peek inside',
        onclick: () => { peeks.toggle(f.path); redraw(f.path); } }, bi('chevron'))
        : h('span', { class: 'bt-gap', 'aria-hidden': 'true' }),
      h('a', { class: 'bt-go', href: folderLink(f.path), 'data-folder': f.path, 'aria-label': `${f.name}, ${countWords(f)}${pinned(`${f.path}/`) ? ', pinned' : ''}` },
        h('span', { class: 'bt-kind', 'aria-hidden': 'true' }, bi('folder')),
        h('span', { class: 'bt-label' }, h('span', { class: `bt-name${f.name.length > 14 ? ' long' : ''}` }, f.name),
          h('span', { class: 'bt-under' }, countWords(f)), hint ? h('span', { class: 'bt-meta' }, hint) : null),
        pinMark(`${f.path}/`),
        h('span', { class: 'bt-count', 'aria-hidden': 'true' }, String(f.count)),
        h('span', { class: 'bt-enter', 'aria-hidden': 'true' }, '›')));
    if (open) {
      // A peek: one level, the folder's own folders as rows that step in (no further peeking), then its pages
      const kids = [...f.folders.map((x) => folderRow(x, level + 1, current, false))];
      const pages = f.pages.length > BIG ? (f.dated ? f.pages : [...f.pages].sort((a, b) => (b.modified || 0) - (a.modified || 0))).slice(0, NEWEST) : f.pages;
      kids.push(...pages.map((p) => pageRow(p, level + 1, current)));
      if (f.pages.length > pages.length) {
        kids.push(h('li', { class: 'bt-row k-more', style: `--lvl:${level + 1}` }, h('span', { class: 'bt-gap', 'aria-hidden': 'true' }),
          h('a', { class: 'bt-go bt-more-link', href: folderLink(f.path) }, `Show all ${f.pages.length} in ${f.name}`)));
      }
      if (!kids.length) kids.push(h('li', { class: 'bt-row k-empty', style: `--lvl:${level + 1}` }, h('span', { class: 'bt-gap' }), h('span', { class: 'bt-none' }, 'Nothing in it yet')));
      row.append(h('ul', { class: 'bt-sub', id, role: 'group', 'aria-label': f.name }, ...kids));
    }
    return row;
  }

  function group(folder, key, label, pages, current, startOpen) {
    const k = `${folder.path}|${key}`;
    const open = groups.has(k) ? true : groups.has(`!${k}`) ? false : startOpen;
    const id = `bt-${++ids}`;
    return h('li', { class: `bt-group${open ? ' open' : ''}` },
      h('button', { type: 'button', class: 'bt-group-head', 'aria-expanded': String(open), 'aria-controls': id,
        onclick: () => { groups.toggle(k, !open); groups.toggle(`!${k}`, open); redraw(); } },
      h('span', { class: `bt-chev-icon${open ? ' open' : ''}`, 'aria-hidden': 'true' }, bi('chevron')),
      h('span', { class: 'bt-group-name' }, label), h('span', { class: 'bt-count' }, String(pages.length))),
      open ? h('ul', { class: 'bt-sub', id, role: 'group', 'aria-label': label }, ...pages.map((p) => pageRow(p, 0, current))) : null);
  }

  // A big folder's pages: by month (dated notes) or newest 10 + Show all (A to Z groups)
  function bigPages(f, current) {
    if (f.dated) {
      const months = new Map();
      for (const p of f.pages) { const m = stem(p.path).slice(0, 7); if (!months.has(m)) months.set(m, []); months.get(m).push(p); }
      const holding = current && folderOf(current) === f.path ? stem(current).slice(0, 7) : null;
      return [...months].map(([m, pages], i) => group(f, m,
        new Date(`${m}-15T12:00:00`).toLocaleDateString([], { month: 'long', year: 'numeric' }), pages, current, i === 0 || m === holding));
    }
    if (!showAll.has(f.path)) {
      const newest = [...f.pages].sort((a, b) => (b.modified || 0) - (a.modified || 0)).slice(0, NEWEST);
      return [h('li', { class: 'bt-caption' }, 'Newest 10'), ...newest.map((p) => pageRow(p, 0, current)),
        h('li', { class: 'bt-row k-more' }, h('span', { class: 'bt-gap', 'aria-hidden': 'true' }),
          h('button', { type: 'button', class: 'bt-go bt-more-link', onclick: () => { showAll.add(f.path); redraw(); } },
            `Show all ${f.pages.length}, A to Z`))];
    }
    const letters = new Map();
    for (const p of f.pages) {
      const c = pageTitle(p).trim().charAt(0).toUpperCase();
      const k = /[A-Z]/.test(c.normalize('NFD').charAt(0)) ? c.normalize('NFD').charAt(0) : '#';
      if (!letters.has(k)) letters.set(k, []);
      letters.get(k).push(p);
    }
    const holding = current && folderOf(current) === f.path ? (f.pages.find((p) => p.path === current) || null) : null;
    return [...letters].map(([k, pages]) => group(f, `az-${k}`, k === '#' ? '0-9 and others' : k, pages, current, !!holding && pages.includes(holding)));
  }

  // The tree re-rooted at folder `at` (a path, '' for the whole brain), with `current` (a page) highlighted.
  function render(tree, at, current) {
    ids = 0;
    const f = tree.get(at) || tree.root;
    const list = h('ul', { class: 'bt-list', 'aria-label': f.path ? `In ${f.name}` : 'All pages' });
    const fill = (focusFolder) => {
      const rows = [...f.folders.map((x) => folderRow(x, 0, current, true))];
      rows.push(...(f.pages.length > BIG ? bigPages(f, current) : f.pages.map((p) => pageRow(p, 0, current))));
      if (!rows.length) rows.push(h('li', { class: 'bt-empty' }, f.path ? 'This folder is empty.' : 'This brain has no pages yet.'));
      list.replaceChildren(...rows);
      if (focusFolder != null) list.querySelector(`.bt-go[data-folder="${CSS.escape(focusFolder)}"]`)?.closest('li')?.querySelector('.bt-chev')?.focus();
    };
    redraw = fill;
    fill();
    list.addEventListener('keydown', (e) => keys(e, list, at));
    return list;
  }

  // Desktop keys: Up and Down move between rows, Right peeks into a folder (or goes into what it shows), Left folds
  // it again (or, at the top of a re-rooted tree, goes up a folder), Home and End jump.
  function keys(e, list, at) {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    const items = [...list.querySelectorAll('.bt-go, .bt-group-head')].filter((el) => el.offsetParent !== null);
    const row = e.target.closest('li');
    const go = row && (row.querySelector(':scope > .bt-go, :scope > .bt-group-head') || e.target);
    const i = items.indexOf(go);
    const move = (j) => { if (items[j]) { e.preventDefault(); items[j].focus(); } };
    if (e.key === 'ArrowDown') move(i < 0 ? 0 : Math.min(items.length - 1, i + 1));
    else if (e.key === 'ArrowUp') move(i < 0 ? 0 : Math.max(0, i - 1));
    else if (e.key === 'Home') move(0);
    else if (e.key === 'End') move(items.length - 1);
    else if (e.key === 'ArrowRight' && row) {
      const chev = row.querySelector(':scope > .bt-chev');
      if (chev && chev.getAttribute('aria-expanded') === 'false') { e.preventDefault(); chev.click(); list.querySelector(`.bt-go[data-folder="${CSS.escape(go.dataset.folder || '')}"]`)?.focus(); }
      else if (row.classList.contains('bt-group') && go.getAttribute('aria-expanded') === 'false') { e.preventDefault(); go.click(); }
      else move(i + 1);
    } else if (e.key === 'ArrowLeft' && row) {
      const chev = row.querySelector(':scope > .bt-chev');
      const parent = row.parentElement.closest('li.k-folder, li.bt-group');
      if (chev && chev.getAttribute('aria-expanded') === 'true') { e.preventDefault(); const p = go.dataset.folder; chev.click(); list.querySelector(`.bt-go[data-folder="${CSS.escape(p)}"]`)?.focus(); }
      else if (row.classList.contains('bt-group') && go.getAttribute('aria-expanded') === 'true') { e.preventDefault(); go.click(); }
      else if (parent) { e.preventDefault(); parent.querySelector(':scope > .bt-go, :scope > .bt-group-head')?.focus(); }
      else if (at) { e.preventDefault(); step(folderLink(folderOf(at))); }
    }
  }

  return { render, rowFor: (p, current) => pageRow(p, 0, current), folderRowFor: (f, current) => folderRow(f, 0, current, false),
    collapseAll: () => { peeks.clear(); groups.clear(); redraw(); } };
}

// Where you are: Brain › Projects › House (each a link but the last, unless `lastIsLink`).
export function crumbs(path, folderLink, { lastIsLink = false } = {}) {
  const parts = path ? path.split('/') : [];
  const all = [['', 'Brain'], ...parts.map((_, i) => { const p = parts.slice(0, i + 1).join('/'); return [p, folderName(p)]; })];
  return h('nav', { class: 'bt-crumbs', 'aria-label': 'Where you are' }, h('ol', {},
    ...all.map(([p, name], i) => h('li', {}, i === all.length - 1 && !lastIsLink
      ? h('span', { 'aria-current': 'location' }, name)
      : h('a', { href: folderLink(p) }, name)))));
}
