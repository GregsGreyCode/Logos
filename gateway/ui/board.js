// The arranging board (8 Dec): Home's desktop grid, taken out of home.js so another screen can use it (the Models page:
// "all of the model blocks need to be moveable by reusing the system of the home page for widgets"). The arithmetic is
// home-grid.js; this is the part that places the elements, drags, resizes, tidies and keeps each person's layout.
//
// freeGrid: the grid itself, as Home has had it since F49 (23 Nov). The caller owns the blocks, their edit bars and the
// phone's list; it says which element is which block and what to keep.
// arrangeable: a whole simple board for a screen whose blocks are only moved and resized (no sizes, nothing added or
// taken off): Edit / Done, Tidy up, Reset layout, a handle on each block, and Up / Down on a phone.
import * as G from './home-grid.js';
import { h, icon, ICONS } from './util.js';
import { getPref, setPref } from './prefs.js';

export const WIDE = '(min-width: 1100px)';            // the free grid from here up; under it, the ordered list
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

// board: the element whose children are the blocks, each with data-widget="<id>" (one with class "off" is not shown).
// elOf(id): its element; name(id): its name, for the resize corner's label. sizeOf(id): "compact" or "full" (a stretched
// height belongs to the size it was made at). contentHeight(id): always as tall as its content (width only).
// minPx(id, size): its smallest [width, height] in pixels. bottom(id): with no place yet it sits below everything, the
// whole width (Home's Ask). defaultCols(id): columns for one with no place yet; tidyTrack(): the track Tidy up packs to.
// prefs: {grid, width}: the pref keys the places and the board width they were arranged at are kept under.
// isEditing(): the resize corners show only then. onPersist(): after the places are kept (Home keeps its order too).
// The columns that fit within this many pixels (rounded down: a widest is never passed).
const colsIn = (px, width) => clamp(Math.floor((px + G.GAPX) / G.metrics(width || 1100).stepX + 1e-6), 1, G.COLS);
export function freeGrid({ board, elOf, name = (id) => id, sizeOf = () => 'full', contentHeight = () => false, minPx = G.minPx,
  bottom = () => false, defaultCols = () => G.defaultWidth(window.innerWidth), tidyTrack = () => G.defaultWidth(window.innerWidth),
  prefs = { grid: 'widget_grid', width: 'widget_grid_width' }, isEditing = () => false, onPersist = () => {}, tidyCols = null, tidyFits = false,
  maxPx = () => Infinity, tidyOpts = null, autoTidy = false, autoSettle = false }) {
  // autoTidy (9 Dec): a board nobody arranged is laid out by Tidy up's own rules for the width it has, and again at any
  // other width; nothing is saved, so it stays "not arranged". autoSettle (Home, whose widgets fill in one by one after
  // the page is drawn): also again as their heights change, until the same heights come round a second time.
  let inTidy = false; const settled = [];
  const minCols = (id, width) => G.colsFor(minPx(id, sizeOf(id))[0], width);
  // maxPx(id) (8 Dec, the owner: "some of them don't need to be this big"): the widest a block is ever made, by a drag,
  // Wider, Tidy up or an older saved place; never under its minimum.
  const maxCols = (id, width) => Math.max(minCols(id, width), Number.isFinite(maxPx(id)) ? colsIn(maxPx(id), width) : G.COLS);
  const minRows = (id) => Math.max(G.MIN_H, G.rowsFor(minPx(id, sizeOf(id))[1]));
  // A place made to respect its minimum: wider or taller if it is less (a fixed height only; 0 stays "as tall as its content").
  const atLeast = (c, id, width) => {
    const w = Math.min(Math.max(c.w, minCols(id, width)), maxCols(id, width));
    return { ...c, w, x: clamp(c.x, 0, G.COLS - w), h: c.h ? Math.max(c.h, minRows(id)) : 0 };
  };
  const mq = matchMedia(WIDE);
  let layout = { ...(getPref(prefs.grid, {}) || {}) };
  // What was arranged, and the board width it was arranged at. On a different width (a window made narrower or wider,
  // another screen) Home shows it tidied for that width, without saving (30 Nov: "the widgets don't dynamically
  // auto tidy up to new widths"); back at the width it was arranged at, it is exactly as arranged. Arranging at the
  // new width saves that.
  let saved = { ...layout }, savedAt = getPref(prefs.width, 0) || 0;
  const editExtra = new Map();      // id → px its edit bar adds while editing (a fixed-height widget only)
  // Ask with no place of its own yet (new, or put back) stays the whole width below everything, as the other widgets load
  // and grow, until it is moved, resized or tidied, which gives it one.
  const placedNow = new Set();
  const atBottom = (id) => bottom(id) && !saved[id] && !placedNow.has(id);
  const shown = (el) => !el.classList.contains('off') && getComputedStyle(el).display !== 'none';
  const widgets = () => [...board.children].filter((el) => el.dataset.widget && shown(el));
  const api = {
    on: () => mq.matches,
    off() {
      if (!board.classList.contains('free')) return;
      if (board.classList.contains('free')) board.classList.remove('free');
      for (const el of board.children) { el.style.gridColumn = ''; el.style.gridRow = ''; el.style.height = ''; el.style.overflow = ''; }
    },
    // Place every shown widget; `movingId` keeps the place it was given while the others make room.
    apply(movingId = null) {
      if (!mq.matches) return api.off();
      if (autoTidy && autoSettle && !inTidy && !movingId && !Object.keys(saved).length && !board.querySelector('.dragging, .resizing')) {
        const sig = widgets().map((el) => `${el.dataset.widget}:${G.rowsFor(el.getBoundingClientRect().height)}`).join() + `@${Math.round(board.getBoundingClientRect().width)}`;
        if (!settled.includes(sig)) { settled.push(sig); if (settled.length > 6) settled.shift(); return api.tidy(false); }
      }
      // Only when it is not there: adding it again still counts as a change of the class, and whoever watches the
      // class (Home's pack) would lay the board out again every frame, for ever (11 Dec: 660 times a second, idle).
      if (!board.classList.contains('free')) board.classList.add('free');
      const els = widgets();
      const width = board.getBoundingClientRect().width || 900;
      const items = els.map((el) => {
        const id = el.dataset.widget;
        // Never smaller than its own minimum for the size it is (a saved place from before, or Compact turned Full)
        const c = layout[id] && !(atBottom(id) && id !== movingId) ? atLeast(layout[id], id, width) : null;
        // A stretched height belongs to the size it was stretched at (`hs`, 30 Nov: Agents today kept an older, taller
        // height on load, a gap under it until switched to Full and back). One saved before `hs` existed counts only for Full.
        const keepH = c && c.h && !contentHeight(id) && (c.hs ? c.hs === sizeOf(id) : sizeOf(id) !== 'compact');
        // Ask with no place yet (new, or put back): the whole width, below everything, where the Ask bar used to be
        const bottom = !c && atBottom(id);
        const w = c ? c.w : bottom ? G.COLS : Math.max(defaultCols(id), minCols(id, width)), fixed = keepH ? c.h : 0;
        if (!fixed) el.style.height = '';
        // While editing, a fixed height grows by what its edit bar adds (2 Dec: at its smallest, Lights looked as if it
        // would scroll in Edit, yet fitted after Done), so the content shows as it will; the saved height stays the content's.
        const px = fixed ? G.pxFor(fixed) + (editExtra.get(id) || 0) : 0;
        return { id, x: c ? c.x : null, y: c ? c.y : 0, w, fixed, px, bottom, h: fixed ? G.rowsFor(px) : G.rowsFor(el.getBoundingClientRect().height) };
      });
      for (const it of G.compact(items, movingId)) {
        const src = items.find((i) => i.id === it.id), el = els.find((e) => e.dataset.widget === it.id);
        layout[it.id] = { x: it.x, y: it.y, w: it.w, h: src.fixed, ...(src.fixed ? { hs: sizeOf(it.id) } : {}) };
        el.style.gridColumn = `${it.x + 1} / span ${it.w}`;
        el.style.gridRow = `${it.y + 1} / span ${it.h}`;
        if (src.fixed) { el.style.height = `${src.px}px`; el.style.overflow = 'auto'; } else { el.style.overflow = ''; }
      }
      requestAnimationFrame(() => api.syncGrips());
    },
    // The resize corners live in a layer of their own above the board (not inside the widgets: a stretched widget scrolls
    // inside itself and would clip its own corner), each sitting on its widget's bottom-right corner.
    syncGrips() {
      const host = board.parentElement;
      let layer = host.querySelector(':scope > .grip-layer');
      if (!layer) { layer = h('div', { class: 'grip-layer' }); host.append(layer); }
      if (!isEditing() || !mq.matches) { layer.replaceChildren(); return; }
      const hr = host.getBoundingClientRect();
      const want = widgets();
      for (const g of [...layer.children]) if (!want.some((el) => el.dataset.widget === g.dataset.widget)) g.remove();
      for (const el of want) {
        const id = el.dataset.widget;
        let g = layer.querySelector(`[data-widget="${id}"]`);
        if (!g) {
          g = h('button', { type: 'button', class: 'widget-grip', 'data-widget': id, 'aria-label': `Resize ${name(id)}`,
            title: 'Drag to resize · double-click: fit its content (Alt+arrows with the handle)' });
          g.addEventListener('pointerdown', (e) => api.resize(elOf(id), e));
          g.addEventListener('dblclick', () => api.fit(elOf(id)));
          layer.append(g);
        }
        const r = el.getBoundingClientRect();
        g.style.left = `${r.right - hr.left - 10}px`; g.style.top = `${r.bottom - hr.top - 10}px`;
      }
    },
    // While a widget is moved or resized (24 Nov): a ghost outline where it will land, and guides where its edges line
    // up with another widget's (or the board's). In a layer of their own over the board, like the corners.
    guide(id) {
      const host = board.parentElement;
      let layer = host.querySelector(':scope > .guide-layer');
      if (!layer) { layer = h('div', { class: 'guide-layer', 'aria-hidden': 'true' }); host.append(layer); }
      if (!id) { layer.replaceChildren(); layer.hidden = true; return; }
      layer.hidden = false;
      const hr = host.getBoundingClientRect(), b = board.getBoundingClientRect(), m = G.metrics(b.width);
      const ox = b.left - hr.left, oy = b.top - hr.top;
      const el = elOf(id), prev = el.style.transform;
      el.style.transform = '';
      const slot = el.getBoundingClientRect();                     // where it lands: its place in the grid, before it is moved
      el.style.transform = prev;
      const items = widgets().map((w) => { const c = layout[w.dataset.widget]; return { id: w.dataset.widget, x: c.x, y: c.y, w: c.w, h: c.h || G.rowsFor(w.getBoundingClientRect().height) }; });
      const me = items.find((i) => i.id === id);
      const lines = G.guides(items, me);
      const colX = (e) => ox + (e === 0 ? 0 : e === G.COLS ? b.width : e * m.stepX - G.GAPX / 2);
      const span = Math.max(b.height, slot.bottom - b.top);
      const ghost = h('div', { class: 'grid-ghost', style: `left:${slot.left - hr.left}px;top:${slot.top - hr.top}px;width:${slot.width}px;height:${slot.height}px` });
      const cols = Array.from({ length: G.COLS }, (_, k) => h('div', { class: 'grid-col', style: `left:${ox + k * m.stepX}px;top:${oy}px;width:${m.col}px;height:${span}px` }));
      layer.replaceChildren(...cols, ghost,
        ...lines.cols.map((e) => h('div', { class: 'snap-guide v', 'data-col': String(e), style: `left:${colX(e) - 1}px;top:${oy}px;height:${span}px` })),
        ...lines.rows.map((r) => h('div', { class: 'snap-guide h', 'data-row': String(r), style: `top:${oy + r * G.ROWU - (r ? G.GAPV / 2 : 0) - 1}px;left:${ox}px;width:${b.width}px` })));
    },
    // Tidy up: everything packed neatly, the order kept (home-grid.js tidy).
    // Twice: the widths first (a widget as tall as its content is taller or shorter at its new width), then the places with
    // the heights they have now.
    tidy(keep = true) {
      const els = widgets(), width = board.getBoundingClientRect().width || 900, track = tidyTrack();
      if (keep) for (const el of els) placedNow.add(el.dataset.widget);
      // Packed (the Models page): always from the page's own order, so the same blocks land the same way every time.
      // Laid out by itself (not the person's Tidy up): what sits below everything with no place of its own (Home's Ask) stays there.
      const all = els.map((e) => e.dataset.widget).filter((id) => keep || !atBottom(id));
      const ids = (tidyOpts && tidyOpts.packed) || !keep ? all : G.readingOrder(layout, all);
      const items = () => ids.map((id) => {
        const c = layout[id] || { w: track, h: 0 };
        // tidyCols: the width that suits what the block shows (the Models page), not the width it happened to have
        return { id, w: tidyCols ? tidyCols(id, width) : keep ? c.w : Math.max(defaultCols(id), minCols(id, width)), min: minCols(id, width), h: c.h || G.rowsFor(elOf(id).getBoundingClientRect().height) };
      });
      const place = () => { for (const t of G.tidy(items(), track, tidyOpts || {})) layout[t.id] = { ...(layout[t.id] || { h: 0 }), x: t.x, y: t.y, w: t.w };
        inTidy = true; try { api.apply(); } finally { inTidy = false; } };
      if (tidyFits) for (const id of ids) if (layout[id]) layout[id] = { ...layout[id], h: 0 };      // every block as tall as what it shows
      place();
      requestAnimationFrame(() => { place(); if (keep) api.persist(); });
    },
    // The board changed width: as arranged, unless a widget would be under its minimum here; then tidied for this width.
    refit() {
      const width = Math.round(board.getBoundingClientRect().width);
      if (!mq.matches || !width || board.querySelector('.dragging, .resizing')) return;
      if (!savedAt) { savedAt = width; return; }                 // arranged before widths were kept: this is its width
      // As arranged (or, with nothing arranged, placed afresh: twice, the second time with the heights at this width)
      const asArranged = () => { layout = { ...saved }; api.apply(); };
      // Nothing arranged by hand (9 Dec): laid out for this width, every row filled, and again at any other width.
      if (autoTidy && !Object.keys(saved).length) { layout = {}; api.tidy(false); return; }
      // At another width the arrangement is kept as well (2 Dec: "on desktop I don't think my home ever stays the same"):
      // the 12 columns stretch with the board, so it is the same picture. Only when a widget would be squeezed under its
      // minimum at this width is it all tidied for this width instead (not saved).
      const squeezed = Object.entries(saved).some(([id, c]) => elOf(id) && c.w < minCols(id, width));
      if (Math.abs(width - savedAt) < 48 || !Object.keys(saved).length || !squeezed) { asArranged(); requestAnimationFrame(asArranged); return; }
      layout = { ...saved };
      api.tidy(false);
    },
    forget(id) { delete layout[id]; placedNow.delete(id); },
    // Edit starts or ends: each fixed-height widget's content height before its edit bar went in, then what the bar added.
    contentHeights: () => new Map(widgets().filter((el) => el.style.height).map((el) => [el.dataset.widget, el.scrollHeight])),
    editing(before) {
      editExtra.clear();
      if (before) for (const el of widgets()) { const b = before.get(el.dataset.widget); if (b !== undefined) editExtra.set(el.dataset.widget, Math.max(0, el.scrollHeight - b)); }
      if (mq.matches) api.apply();
    },
    reset() { layout = {}; saved = {}; placedNow.clear(); savedAt = Math.round(board.getBoundingClientRect().width); setPref(prefs.grid, {}).catch(() => {}); api.apply(); },
    layout: () => layout,
    arranged: () => Object.keys(saved).length > 0,
    persist() {
      const ids = widgets().map((e) => e.dataset.widget);
      saved = G.clean(layout, ids);
      savedAt = Math.round(board.getBoundingClientRect().width) || savedAt;
      setPref(prefs.grid, saved).catch(() => {});
      setPref(prefs.width, savedAt).catch(() => {});
      const order = G.readingOrder(layout, ids);                         // the phone's order follows what was arranged here
      if (order.join() !== ids.join()) for (const id of order) board.append(elOf(id));      // moved only when it changed: a moved element loses a double-click
      return onPersist();
    },
    move(el, e) {
      e.preventDefault();
      const id = el.dataset.widget, r0 = el.getBoundingClientRect(), grab = { x: e.clientX - r0.left, y: e.clientY - r0.top }, pid = e.pointerId;
      placedNow.add(id);
      el.classList.add('dragging');
      let last = e;
      const follow = () => {
        el.style.transform = '';
        const r = el.getBoundingClientRect();
        el.style.transform = `translate(${last.clientX - grab.x - r.left}px, ${last.clientY - grab.y - r.top}px)`;
      };
      const move = (ev) => {
        if (ev.pointerId !== pid) return;
        ev.preventDefault(); last = ev;
        const b = board.getBoundingClientRect(), m = G.metrics(b.width), c = layout[id];
        const at = G.cellAt(m, ev.clientX - grab.x - b.left, ev.clientY - grab.y - b.top, c.w);
        layout[id] = { ...c, x: at.x, y: at.y };
        api.apply(id); follow(); api.guide(id);
        if (ev.clientY < 90) window.scrollBy(0, -12); else if (ev.clientY > window.innerHeight - 160) window.scrollBy(0, 12);
      };
      const up = (ev) => {
        if (ev.pointerId !== pid) return;
        window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
        el.classList.remove('dragging'); el.style.transform = ''; api.guide(null);
        api.apply(); api.persist();
      };
      window.addEventListener('pointermove', move, { passive: false }); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
    },
    resize(el, e) {
      e.preventDefault(); e.stopPropagation();
      const id = el.dataset.widget, r0 = el.getBoundingClientRect(), pid = e.pointerId;
      placedNow.add(id);
      el.classList.add('resizing');
      const move = (ev) => {
        if (ev.pointerId !== pid) return;
        ev.preventDefault();
        const b = board.getBoundingClientRect(), m = G.metrics(b.width), c = layout[id];
        const w = Math.max(minCols(id, b.width), Math.min(G.COLS - c.x, maxCols(id, b.width), Math.round((ev.clientX - r0.left + G.GAPX) / m.stepX)));
        const h = contentHeight(id) ? 0 : Math.max(minRows(id), G.rowsFor(ev.clientY - r0.top - (editExtra.get(id) || 0)));
        layout[id] = { ...c, w, h, ...(h ? { hs: sizeOf(id) } : {}) };
        api.apply(id); api.guide(id);
      };
      const up = (ev) => {
        if (ev.pointerId !== pid) return;
        window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
        el.classList.remove('resizing'); api.guide(null); api.apply(); api.persist();
      };
      window.addEventListener('pointermove', move, { passive: false }); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
    },
    // A step wider or narrower (the buttons on a block's edit bar): never under its minimum, never off the board.
    widen(id, by) {
      const c = layout[id], width = board.getBoundingClientRect().width;
      if (!c) return;
      const w = clamp(c.w + by, minCols(id, width), maxCols(id, width));
      placedNow.add(id);
      layout[id] = { ...c, w, x: clamp(c.x, 0, G.COLS - w) };
      api.apply(id); api.persist();
    },
    fit(el) { const id = typeof el === 'string' ? el : el.dataset.widget, c = layout[id]; if (c) { layout[id] = { ...c, h: 0 }; api.apply(); api.persist(); } },
    // Keyboard: arrows move it a column or a row-step; with Alt they resize it.
    key(el, e) {
      const id = el.dataset.widget, c = layout[id];
      if (!c || !['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key)) return false;
      e.preventDefault();
      placedNow.add(id);
      const dx = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0, dy = e.key === 'ArrowDown' ? 4 : e.key === 'ArrowUp' ? -4 : 0;
      if (e.altKey && contentHeight(id)) layout[id] = { ...c, w: Math.max(minCols(id, board.getBoundingClientRect().width), Math.min(G.COLS - c.x, maxCols(id, board.getBoundingClientRect().width), c.w + dx)), h: 0 };
      else if (e.altKey) {
        const rows = c.h || G.rowsFor(el.getBoundingClientRect().height);
        layout[id] = { ...c, w: Math.max(minCols(id, board.getBoundingClientRect().width), Math.min(G.COLS - c.x, maxCols(id, board.getBoundingClientRect().width), c.w + dx)), h: dy ? Math.max(minRows(id), rows + dy) : c.h, ...(dy ? { hs: sizeOf(id) } : {}) };
      } else layout[id] = { ...c, x: Math.max(0, Math.min(G.COLS - c.w, c.x + dx)), y: Math.max(0, c.y + dy) };
      api.apply(id); api.persist();
      return true;
    },
  };
  mq.addEventListener('change', () => api.apply());
  let lastW = 0, refitT = 0;
  new ResizeObserver(() => {
    const w = Math.round(board.getBoundingClientRect().width);
    if (!w || w === lastW) return;
    lastW = w;
    clearTimeout(refitT); refitT = setTimeout(api.refit, 150);
  }).observe(board);
  return api;
}

// A whole board for a screen whose blocks are only moved and resized (8 Dec: the Models page). On a wide screen the free
// grid above; under it an ordered list with Up and Down. Each person's own: prefs {grid, width, order}.
//   const arr = arrangeable({ what: 'Models', prefs: {...}, minPx: (id) => [w, h] });
//   page.append(arr.tools, arr.extras, arr.node);     // Edit / Done (with Tidy up and Reset layout), what is hidden, and the board
//   arr.set([{ id, name, node, cols }]);             // again whenever the screen is drawn: the blocks that are there
// A block keeps its container between draws (its place, a drag under way, its edit bar); only what is inside is put
// in again. A block no longer given is taken off the board; a new one goes where the given order has it.
export function arrangeable({ what, prefs, minPx = () => [320, 120], fitPx = null, maxPx = () => Infinity, contentHeight = () => false }) {
  const board = h('div', { class: 'home-widgets arr-board' });
  const node = h('div', { class: 'arr-host' }, board);
  const blocks = new Map();                       // id → { el, name, cols, summary, row }
  let given = [];                                 // the ids as the screen gave them last: its own order (Reset layout)
  let editing = false;
  // 8 Dec ("tidy up makes panels that should be a couple of lines take up the whole screen"): with fitPx(id), the width
  // that suits what a block shows, a block starts at that width and Tidy up gives it that width (in quarters of the
  // board, never under its minimum) and its own height, so short blocks sit side by side.
  // 9 Dec ("when I open it wider it looks awful and has large wasted gaps"): the board is cut into as many equal
  // columns as fit blocks of a comfortable width (one to four), a block takes one or more of them, a short block goes in
  // the hole beside a tall one, and every row is filled to the board's edge. Until someone arranges the page by hand it
  // is laid out so by itself, at every width.
  const TRACK_PX = 460;
  const trackNow = () => { const n = Math.max(1, Math.min(4, Math.floor(((board.getBoundingClientRect().width || 1100) + G.GAPX) / (TRACK_PX + G.GAPX)))); return G.COLS / n; };
  const TRACK = fitPx ? 3 : 6;
  const fitCols = (id, width) => { const t = trackNow(); return Math.min(G.COLS, Math.max(Math.round(G.colsFor(fitPx(id), width) / t), Math.ceil(G.colsFor(minPx(id)[0], width) / t), 1) * t); };
  const grid = freeGrid({ board, elOf: (id) => blocks.get(id)?.el, name: (id) => blocks.get(id)?.name || id, minPx, maxPx, contentHeight,
    defaultCols: (id) => (fitPx ? fitCols(id, board.getBoundingClientRect().width || 1100) : blocks.get(id)?.cols || G.COLS), tidyTrack: () => (fitPx ? trackNow() : TRACK),
    tidyCols: fitPx ? fitCols : null, tidyFits: !!fitPx, tidyOpts: fitPx ? { packed: true, fill: true } : null, autoTidy: !!fitPx, prefs, isEditing: () => editing, onPersist: () => keepOrder() });
  // Folded to one line, and taken off the page (8 Dec): each person's own, kept with the login (prefs.folded, prefs.hidden).
  const listOf = (key) => (key ? [...(getPref(key, []) || [])] : []);
  // 8 Dec, later ("this should just be copied from home ... the page starts with only the words"): as on Home, a block
  // is on the page only once it was added. `shown` is what this person added (prefs.shown); the rest are offered in
  // the tray while arranging. `hidden` is asked like a set, so the rest of this file reads as it did.
  let folded = new Set(listOf(prefs.folded)), shown = new Set(listOf(prefs.shown));
  const hidden = { has: (id) => !shown.has(id), add: (id) => shown.delete(id), delete: (id) => shown.add(id) };
  const keep = (key, set) => { if (key) setPref(key, [...set]).catch(() => {}); };
  function show(b, id) {
    const isFolded = folded.has(id);
    b.el.classList.toggle('off', hidden.has(id));
    b.el.classList.toggle('arr-folded', isFolded);
    const inner = [...b.el.children].find((c) => !c.classList.contains('widget-bar') && c !== b.row && c !== b.quick);
    if (inner) inner.hidden = isFolded;
    b.row.hidden = !isFolded;
    b.quick.hidden = isFolded;
    b.quick.setAttribute('aria-label', `Fold to one line: ${b.name}`);
    // The mark that opens it is where the one that folds it was: the block's right-hand corner (11 Dec: "the collapse
    // button is on a different side to the one that opens").
    if (isFolded) b.row.replaceChildren(h('strong', {}, b.name),
      b.summary ? h('span', { class: 'arr-fold-sum' }, b.summary) : h('span', { class: 'arr-fold-sum' }), h('span', { class: 'arr-fold-open', 'aria-hidden': 'true' }, '⌄'));
    b.row.setAttribute('aria-label', `Show ${b.name}`);
  }
  function fold(id, v) {
    if (v) folded.add(id); else folded.delete(id);
    keep(prefs.folded, folded);
    const b = blocks.get(id);
    if (!b) return;
    const c = grid.layout()[id];
    if (c && c.h) grid.fit(id);                    // a stretched height is for the whole block: its own height again
    show(b, id);
    if (editing) decorate();
    grid.apply(); requestAnimationFrame(() => grid.apply());
  }
  function hide(id, v) {
    if (v) hidden.add(id); else hidden.delete(id);
    keep(prefs.shown, shown);
    const b = blocks.get(id);
    if (b) show(b, id);
    drawHidden();
    if (editing) decorate();
    grid.apply(); requestAnimationFrame(() => { grid.apply(); if (!v && b) b.el.scrollIntoView({ block: 'nearest' }); });
  }
  const orderNow = () => [...board.children].map((el) => el.dataset.widget);
  // What is on the page first, in its order; what was never added after it (9 Dec: with blocks not yet added, they
  // stood first in the kept order, so one added later would have jumped to the top of a phone's list).
  const keepOrder = () => { const all = orderNow(); return setPref(prefs.order, [...all.filter((id) => !hidden.has(id)), ...all.filter((id) => hidden.has(id))]).catch(() => {}); };
  // One place up or down the list; false at either end.
  function moveBy(el, by) {
    const sib = by < 0 ? el.previousElementSibling : el.nextElementSibling;
    if (!sib) return false;
    if (by < 0) sib.before(el); else sib.after(el);
    keepOrder();
    return true;
  }
  function decorate() {
    for (const [id, b] of blocks) {
      b.el.querySelector(':scope > .widget-bar')?.remove();
      if (!editing) continue;
      const free = grid.on();
      const handle = h('button', { type: 'button', class: 'widget-handle', 'aria-label': `Move ${b.name}`, title: 'Drag to move · arrows move it, Alt+arrows resize it' }, '⠿');
      handle.addEventListener('pointerdown', (e) => grid.move(b.el, e));
      handle.addEventListener('keydown', (e) => { if (grid.key(b.el, e)) handle.focus(); });
      const step = (up) => h('button', { type: 'button', class: 'widget-step', 'aria-label': `Move ${b.name} ${up ? 'up' : 'down'}`, title: up ? 'Move up' : 'Move down',
        onclick: (e) => { const btn = e.currentTarget; if (moveBy(b.el, up ? -1 : 1)) btn.focus(); } }, up ? '↑' : '↓');
      if (hidden.has(id)) continue;
      const act = (label, title, fn, cls = '') => h('button', { type: 'button', class: `arr-act${cls ? ` ${cls}` : ''}`, 'aria-label': `${title} ${b.name}`, title, onclick: fn }, label);
      const isFolded = folded.has(id);
      b.el.prepend(h('div', { class: `widget-bar arr-bar${free ? '' : ' arr-list'}` }, free ? handle : null, h('span', { class: 'widget-name' }, b.name),
        free ? null : h('span', { class: 'widget-steps' }, step(true), step(false)),
        h('span', { class: 'arr-acts' },
          free ? act('−', 'Narrower:', () => grid.widen(id, -TRACK), 'arr-narrow') : null,
          free ? act('+', 'Wider:', () => grid.widen(id, TRACK), 'arr-wide') : null,
          free && !contentHeight(id) ? act('Fit', 'Fit to its content:', () => grid.fit(id), 'arr-fit') : null,
          act(isFolded ? 'Unfold' : 'Fold', isFolded ? 'Show all of' : 'Fold to one line:', () => fold(id, !isFolded), 'arr-fold'),
          act('✕', 'Take off this page:', () => hide(id, true), 'arr-hide'))));
    }
  }
  const editBtn = h('button', { type: 'button', class: 'home-edit-link', onclick: () => setEditing(!editing) });
  const tidyTools = h('span', { class: 'home-grid-tools', hidden: true },
    h('button', { type: 'button', class: 'btn quiet small home-tidy', title: 'Pack everything neatly, in the same order', onclick: () => grid.tidy() }, 'Tidy up'),
    h('button', { type: 'button', class: 'linkish small home-reset', onclick: () => {
      given.forEach((id, i) => { const el = blocks.get(id)?.el; if (el && board.children[i] !== el) board.insertBefore(el, board.children[i] || null); });   // the screen's own order again
      folded = new Set(); keep(prefs.folded, folded);      // whole again (what is on the page stays, as on Home)
      for (const [id, b] of blocks) show(b, id);
      drawHidden(); decorate();
      grid.reset(); setPref(prefs.order, []).catch(() => {});
      requestAnimationFrame(() => (fitPx ? grid.tidy(false) : grid.apply()));
    } }, 'Reset layout'));
  // What was taken off the page, to put back: shown while arranging; otherwise only how many there are.
  const hiddenRow = h('div', { class: 'arr-hidden', hidden: true });
  const foldAll = h('button', { type: 'button', class: 'linkish small arr-fold-all', hidden: true });
  function drawHidden() {
    const off = [...blocks].filter(([id]) => hidden.has(id));
    // The tray, as Home's: what can be added, while arranging. With nothing on the page yet, the page says so.
    const none = blocks.size > 0 && off.length === blocks.size;
    hiddenRow.hidden = !(editing ? off.length : none);
    hiddenRow.classList.toggle('arr-empty', none && !editing);
    const addAll = () => { for (const [id] of off) shown.add(id); keep(prefs.shown, shown); for (const [id, b] of blocks) show(b, id);
      drawHidden(); if (editing) decorate(); grid.apply(); requestAnimationFrame(() => { grid.apply(); if (grid.on()) grid.tidy(); }); };
    hiddenRow.replaceChildren(...(editing
      ? [h('span', { class: 'label' }, 'Add'), ...off.map(([id, b]) => h('button', { type: 'button', class: 'btn quiet small arr-show', 'aria-label': `Add ${b.name}`, onclick: () => hide(id, false) }, `+ ${b.name}`)),
        off.length > 1 ? h('button', { type: 'button', class: 'linkish small arr-add-all', onclick: addAll }, 'Add all') : null]
      : [h('p', { class: 'when' }, `Nothing is on this page yet. Choose what ${what} shows: each block can be moved, resized, folded or taken off again.`),
        h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn arr-choose', onclick: () => setEditing(true) }, 'Choose blocks'),
          h('button', { type: 'button', class: 'btn quiet arr-add-all', onclick: addAll }, 'Add all'))]));
    const open = [...blocks.keys()].filter((id) => !hidden.has(id)), allFolded = open.length > 0 && open.every((id) => folded.has(id));
    foldAll.hidden = !editing || !open.length;
    foldAll.textContent = allFolded ? 'Unfold all' : 'Fold all';
    foldAll.onclick = () => { for (const id of open) { if (allFolded) folded.delete(id); else folded.add(id); const c = grid.layout()[id]; if (c && c.h) c.h = 0; show(blocks.get(id), id); }
      keep(prefs.folded, folded); drawHidden(); decorate(); grid.apply(); requestAnimationFrame(() => { grid.apply(); grid.persist(); }); };
  }
  const tools = h('div', { class: 'arr-tools' }, foldAll, tidyTools, editBtn);
  function setEditing(v) {
    editing = v;
    board.classList.toggle('editing', v);
    editBtn.replaceChildren(...(v ? ['Done'] : [icon(ICONS.pencil), h('span', { class: 'home-edit-words' }, 'Edit')]));
    editBtn.setAttribute('aria-label', v ? 'Done arranging' : `Edit ${what}`); editBtn.title = v ? 'Done' : `Arrange ${what}`;
    editBtn.classList.toggle('done', v);
    tidyTools.hidden = !v || !grid.on();
    const before = v && grid.on() ? grid.contentHeights() : null;
    drawHidden();
    decorate();
    if (grid.on()) grid.editing(before);
    requestAnimationFrame(() => requestAnimationFrame(() => grid.syncGrips()));
  }
  setEditing(false);
  // While arranging, the whole block picks up, not only its handle, as on Home (8 Dec: "I can't move the model board
  // widgets": the handle showed only under the pointer). A mouse after a few pixels, a finger after a short press without
  // moving; its own buttons stay buttons. The click that ends a drag presses nothing.
  board.addEventListener('pointerdown', (e) => {
    if (!editing || !grid.on() || e.button > 0 || e.target.closest('button, a, input, select, textarea, label')) return;
    const el = e.target.closest('.home-widget');
    if (!el || el.parentElement !== board || board.querySelector('.dragging, .resizing')) return;
    const touch = e.pointerType === 'touch', pid = e.pointerId, x0 = e.clientX, y0 = e.clientY;
    if (!touch) e.preventDefault();
    let timer = null;
    const off = () => { clearTimeout(timer); window.removeEventListener('pointermove', watch); window.removeEventListener('pointerup', off); window.removeEventListener('pointercancel', off); };
    const lift = (ev) => { off(); grid.move(el, ev); };
    function watch(ev) {
      if (ev.pointerId !== pid) return;
      const far = Math.hypot(ev.clientX - x0, ev.clientY - y0);
      if (touch) { if (far > 10) off(); } else if (far > 4) lift(ev);
    }
    window.addEventListener('pointermove', watch); window.addEventListener('pointerup', off); window.addEventListener('pointercancel', off);
    if (touch) timer = setTimeout(() => lift(e), 380);
  });
  const mq = matchMedia(WIDE);
  const onMode = () => { tidyTools.hidden = !editing || !grid.on(); if (editing) decorate(); grid.apply(); };
  mq.addEventListener('change', onMode);
  // A block's height changes with what it shows (a table folded open, figures arriving): the grid places them again.
  const sizes = new ResizeObserver(() => requestAnimationFrame(() => { if (!board.querySelector('.dragging, .resizing')) grid.apply(); }));
  return {
    node, tools, extras: hiddenRow,
    busy: () => !!board.querySelector('.dragging, .resizing'),
    set(list) {
      const now = list.filter((b) => b && b.node);
      const first = !blocks.size;
      given = now.map((b) => b.id);
      for (const [id, b] of [...blocks]) if (!given.includes(id)) { sizes.unobserve(b.el); b.el.remove(); blocks.delete(id); }
      now.forEach((g, i) => {
        let b = blocks.get(g.id);
        if (!b) {
          b = { el: h('div', { class: 'home-widget arr-block', 'data-widget': g.id }) };
          b.row = h('button', { type: 'button', class: 'arr-fold-row', hidden: true, onclick: () => fold(g.id, false) });
          // Folded without arranging (8 Dec, the owner: "if some can be folded why can they only be folded in edit
          // mode?"): a small fold in the block's corner, beside what it shows; the folded line opens it again.
          b.quick = h('button', { type: 'button', class: 'arr-quick-fold', title: 'Fold to one line', onclick: () => fold(g.id, true) }, '⌃');
          b.el.append(b.row, b.quick);
          blocks.set(g.id, b);
          // where the given order has it: after the nearest block before it that is on the board
          const prev = now.slice(0, i).reverse().map((p) => blocks.get(p.id)?.el).find((el) => el && el.parentElement === board);
          if (prev) prev.after(b.el); else board.prepend(b.el);
          sizes.observe(b.el);
        }
        b.name = g.name; b.cols = g.cols || G.COLS; b.summary = g.summary || '';
        const old = [...b.el.children].find((c) => !c.classList.contains('widget-bar') && c !== b.row && c !== b.quick);
        if (old !== g.node) { if (old) old.replaceWith(g.node); else b.el.append(g.node); }
        show(b, g.id);
      });
      if (first) {                                   // this person's order (a phone's list), then any block it does not name
        const order = getPref(prefs.order, []) || [];
        const rank = (el) => { const n = order.indexOf(el.dataset.widget); return n < 0 ? 1e6 : n; };
        const want = [...board.children].map((el, i) => [el, rank(el), i]).sort((a, b) => a[1] - b[1] || a[2] - b[2]).map((x) => x[0]);
        want.forEach((el, i) => { if (board.children[i] !== el) board.insertBefore(el, board.children[i] || null); });
      }
      drawHidden();
      if (editing) decorate();
      // Not arranged by hand: laid out to fill this width (the first time, and when a block comes or goes); afterwards
      // only placed again, so nothing jumps as figures change.
      const fresh = !!fitPx && grid.on() && !grid.arranged() && (first || now.some((g) => !grid.layout()[g.id]));
      if (fresh) { grid.apply(); grid.tidy(false); return; }
      grid.apply();
      requestAnimationFrame(() => grid.apply());      // twice: the second time with the heights at their widths
    },
    stop() { mq.removeEventListener('change', onMode); sizes.disconnect(); },
  };
}
