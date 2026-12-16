// The widths of the two columns on the left of a wide screen: the menu, and the chats list beside it (10 Dec).
// Each has a grip on its right edge (app.css .col-grip): drag it, or focus it and use the arrow keys; a double
// click puts the width back. Kept in this browser, not with the login: the right width depends on the screen.
import { h } from './util.js';
import { navFlowWidth } from './nav-rail.js';

const navWidth = navFlowWidth;       // the room the menu takes in the page: a rail's width while it opens over the page
const COLS = [
  { key: 'nav', prop: '--nav-w', label: 'Menu width', std: 216, css: 216, min: 168, max: 380, share: 0.3, from: () => 0 },
  { key: 'chats', prop: '--chats-w', label: 'Chats list width', std: 300, css: 300, min: 220, max: 560, share: 0.4, from: () => navFlowWidth(),
    cap: () => window.innerWidth - navWidth() - 520 },   // never so wide that the chat beside it drops under 520 px (13 Dec)
  // The side panel on the right (13 Dec, panel.js): measured from the right edge of the window; its standard width depends
  // on the kind of panel (setPanelDefault); never so wide that the chat beside it drops under 520 px.
  { key: 'panel', prop: '--panel-w', label: 'Panel width', std: 480, min: 360, max: 900, share: 0.45, edge: 'right', always: true,
    cap: () => window.innerWidth - navWidth() - 520 },
];
const STORE = (key) => `logos.col.${key}`;
const STEP = 16;
const root = document.documentElement;
const widths = {};

function kept(col) {
  try { const v = parseInt(localStorage.getItem(STORE(col.key)), 10); return Number.isFinite(v) ? v : null; } catch (e) { return null; }
}
function keep(col, px) {
  try { if (px === null) localStorage.removeItem(STORE(col.key)); else localStorage.setItem(STORE(col.key), String(px)); } catch (e) { /* private window */ }
}
// No wider than its share of the window, so a width chosen on a big screen still leaves the page room on a smaller one.
const top = (col) => Math.max(col.min, Math.min(col.max, Math.floor(window.innerWidth * col.share), col.cap ? col.cap() : Infinity));
const fit = (col, px) => Math.round(Math.max(col.min, Math.min(top(col), px)));
const now = (key) => widths[key];

function show(col, px) {
  widths[col.key] = fit(col, px);
  if (widths[col.key] === col.css && !col.always) root.style.removeProperty(col.prop);   // app.css :root's own width
  else root.style.setProperty(col.prop, `${widths[col.key]}px`);
  window.dispatchEvent(new Event('logos:colwidth'));
  if (col.grip) {
    col.grip.setAttribute('aria-valuenow', String(widths[col.key]));
    col.grip.setAttribute('aria-valuemax', String(top(col)));
  }
}

function grip(col) {
  const el = h('div', { class: `col-grip for-${col.key}`, role: 'separator', tabindex: '0', 'aria-orientation': 'vertical',
    'aria-label': col.label, 'aria-valuemin': String(col.min) });
  let dragging = false;
  el.addEventListener('pointerdown', (e) => {
    if (e.button) return;
    dragging = true; el.setPointerCapture(e.pointerId);
    el.classList.add('dragging'); document.body.classList.add('col-resizing'); e.preventDefault();
  });
  el.addEventListener('pointermove', (e) => { if (dragging) show(col, col.edge === 'right' ? window.innerWidth - e.clientX : e.clientX - col.from()); });
  const done = () => {
    if (!dragging) return;
    dragging = false; el.classList.remove('dragging'); document.body.classList.remove('col-resizing');
    keep(col, widths[col.key] === col.std ? null : widths[col.key]);
  };
  el.addEventListener('pointerup', done);
  el.addEventListener('pointercancel', done);
  el.addEventListener('dblclick', () => { show(col, col.std); keep(col, null); if (col.key === 'chats') fitChats(); });
  el.addEventListener('keydown', (e) => {
    const dir = col.edge === 'right' ? -1 : 1;      // a right-hand column grows when its edge moves left
    const by = e.key === 'ArrowLeft' ? -STEP * dir : e.key === 'ArrowRight' ? STEP * dir : 0;
    if (!by && e.key !== 'Home') return;
    e.preventDefault();
    show(col, by ? widths[col.key] + by : col.std);
    keep(col, widths[col.key] === col.std ? null : widths[col.key]);
    if (!by && col.key === 'chats') fitChats();
  });
  return el;
}

// The standard width for the kind of panel now open; a width chosen by dragging (kept) wins.
export function setPanelDefault(px) {
  const col = COLS.find((c) => c.key === 'panel');
  col.std = px; show(col, kept(col) ?? px);
}

// The chats list starts wide enough that no chat's name is cut short (13 Dec), as far as its share of the window allows;
// a width chosen by dragging wins. Names only: a last message's preview may still be cut.
const NAMES = '.side.chats-side .conv-title, .rooms-rail .void-group-name, .rooms-rail .conv-title, .chat.void > .void-groups .void-group-name';
function fitChats() {
  const col = COLS.find((c) => c.key === 'chats');
  if (kept(col) !== null) return;
  let more = 0;
  for (const el of document.querySelectorAll(NAMES)) if (el.offsetParent) more = Math.max(more, el.scrollWidth - el.clientWidth);
  const want = Math.max(300, widths.chats + (more ? more + 8 : 0));
  if (want !== col.std) { col.std = want; show(col, want); }
}
let fitting = 0;
const fitSoon = () => { if (!fitting) fitting = requestAnimationFrame(() => { fitting = 0; fitChats(); }); };

export function start() {
  for (const col of COLS) {
    col.grip = grip(col);
    document.body.append(col.grip);
    show(col, kept(col) ?? col.std);
  }
  window.addEventListener('resize', () => { for (const col of COLS) show(col, kept(col) ?? col.std); });
  new MutationObserver(fitSoon).observe(document.body, { childList: true, subtree: true });
}
