// The Brain's open pages as tabs (13 Dec, phase 1), on a desktop and a tablet (600 px and wider; a phone shows one page
// at a time, as before). This file is the strip across the top of the page column and the small rules around it; the
// pages themselves, and what opening, closing and navigating do, are in brain.js.
//   One rule to learn: from the list, a new tab; inside a page, the same tab (a link or crumb; Ctrl/⌘ or middle-click
//   makes a new tab in the background). At most eight tabs; the ninth closes the one used longest ago that is not being
//   edited. The open tabs are kept with the login (brain_tabs) and, for the first draw, on this device.
import { h } from './util.js';
import { bi } from './brain-tree.js';

export const MAX_TABS = 8;

// The tabs kept on this device: the instant copy for the first draw, before the login's own arrives.
const mem = (agent) => `logos.brain.tabs.${agent}`;
export function readTabs(agent) {
  try {
    const e = JSON.parse(localStorage.getItem(mem(agent)) || 'null');
    const pane = e && Array.isArray(e.panes) && Array.isArray(e.panes[0]) ? e.panes[0].filter((p) => typeof p === 'string').slice(0, MAX_TABS) : [];
    return pane.length ? { paths: pane, active: Math.max(0, Math.min(pane.length - 1, +(e.active || [])[0] || 0)) } : null;
  } catch (e) { return null; }
}
export function keepTabs(agent, paths, active) {
  try { localStorage.setItem(mem(agent), JSON.stringify({ panes: [paths], active: [active], focus: 0 })); } catch (e) { /* memory only */ }
}
// What the login keeps (brain_api.tabs_ok) from the same lists.
export const tabsBody = (paths, active) => ({ panes: [paths.slice(0, MAX_TABS)], active: [paths.length ? Math.max(0, active) : 0], focus: 0 });
export const fromServer = (t) => (t && Array.isArray(t.panes) && Array.isArray(t.panes[0]) && t.panes[0].length
  ? { paths: t.panes[0].slice(0, MAX_TABS), active: Math.max(0, Math.min(t.panes[0].length - 1, +(t.active || [])[0] || 0)) } : null);

// The tab to close for a new one: the one used longest ago, never one being edited (null: all are).
export function victim(tabs, spare = null) {
  const free = tabs.filter((t) => t !== spare && !t.editor);
  return free.length ? free.reduce((a, b) => (a.used <= b.used ? a : b)) : null;
}

const FOLD = 'logos.brain.nav';
export const navFolded = () => { try { return localStorage.getItem(FOLD) === 'folded'; } catch (e) { return false; } };
export const keepNavFolded = (on) => { try { localStorage.setItem(FOLD, on ? 'folded' : 'open'); } catch (e) { /* fine */ } };

// The strip: the fold button, then a tablist of tabs, each a button (the page) and a ×.
//   onPick(tab), onClose(tab), onFold(): what the buttons do. draw(tabs, active, folded) redraws it.
export function tabStrip({ onPick, onClose, onFold }) {
  const fold = h('button', { type: 'button', class: 'icon-btn bt-fold', onclick: onFold }, '‹');
  const list = h('div', { class: 'bt-tabs', role: 'tablist', 'aria-label': 'Open pages' });
  const el = h('div', { class: 'bt-strip' }, fold, list);
  list.addEventListener('keydown', (e) => {
    const btns = [...list.querySelectorAll('.bt-tab-main')];
    const i = btns.indexOf(document.activeElement);
    if (i < 0) return;
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault();
      btns[(i + (e.key === 'ArrowRight' ? 1 : btns.length - 1)) % btns.length].focus();
    } else if (e.key === 'Delete') {
      e.preventDefault();
      const t = list.children[i] && list.children[i].tab;
      if (t) { onClose(t); requestAnimationFrame(() => (list.querySelectorAll('.bt-tab-main')[Math.min(i, btns.length - 2)] || fold).focus()); }
    }
  });
  function draw(tabs, active, folded) {
    fold.textContent = folded ? '›' : '‹';
    fold.title = folded ? 'Show the page list' : 'Fold the page list';
    fold.setAttribute('aria-label', folded ? 'Show the page list' : 'Fold the page list');
    fold.setAttribute('aria-expanded', String(!folded));
    list.replaceChildren(...tabs.map((t) => {
      const on = t === active;
      const main = h('button', { type: 'button', class: 'bt-tab-main', role: 'tab', 'aria-selected': String(on), tabindex: on ? '0' : '-1',
        title: t.path, onclick: () => onPick(t) },
      t.editor ? h('span', { class: 'bt-tab-edit', title: 'Editing', 'aria-hidden': 'true' }, bi('pencil')) : null,
      t.editor ? h('span', { class: 'sr' }, 'Editing: ') : null,
      h('span', { class: 'bt-tab-title' }, t.title || t.path.replace(/^.*\//, '').replace(/\.md$/i, '')));
      const x = h('button', { type: 'button', class: 'bt-tab-x', 'aria-label': `Close ${t.title || t.path}`, title: 'Close', onclick: () => onClose(t) }, '✕');
      const box = h('div', { class: `bt-tab${on ? ' on' : ''}${t.gone ? ' gone' : ''}`, role: 'presentation' }, main, x);
      box.tab = t;
      box.addEventListener('auxclick', (e) => { if (e.button === 1) { e.preventDefault(); onClose(t); } });
      box.addEventListener('mousedown', (e) => { if (e.button === 1) e.preventDefault(); });
      return box;
    }));
    // (the strip scrolls sideways when the tabs do not fit; the lit one is brought into view without moving the page)
    const cur = list.querySelector('.bt-tab.on');
    if (cur) {
      if (cur.offsetLeft < list.scrollLeft) list.scrollLeft = cur.offsetLeft;
      else if (cur.offsetLeft + cur.offsetWidth > list.scrollLeft + list.clientWidth) list.scrollLeft = cur.offsetLeft + cur.offsetWidth - list.clientWidth;
    }
  }
  return { el, draw, fold };
}
