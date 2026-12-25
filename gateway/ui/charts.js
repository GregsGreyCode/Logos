// Charts for the Models dashboard (13 Dec; spec: "Charts module"): plain SVG and HTML, no library. Every chart takes
// its width from the box it sits in (ResizeObserver, real pixels, no viewBox scaling), so text stays 11 px.
//
//   timeSync({ start, end, step, onHover, fmtTime })  one shared time axis (epoch seconds; bucket i starts at
//                                                    start + i * step) and one crosshair + ONE tooltip for every chart on it
//   timeChart(sync, { label, kind, series, fmt, ceil, refLines, height, yMax, legend, bridge }) -> chart
//                                                    bridge: lines join across empty points, but not across off, game or loading
//   bandStrip(sync, spans, events, { label })         availability strip; also washes the bands behind every time chart
//   sparkline(values, { last, label })                -> <svg>
//   statTile({ label, value, unit, sub, delta, spark, meter, status, tone }) / statStrip(tiles)
//   heatmap({ label, days, data, fmt })               day x hour grid
//   rankedBars({ label, rows, fmt })                  names and bars in HTML
//   stackBars({ label, parts, rows, legend })         one stacked bar per row, the length of its whole (an agent's window)
//   tableView(chart)                                  -> the "Table" toggle button for a panel header
//
// Every chart is { node, update(data, ...), loading(on), tableData(), destroy() }. Names, labels and reasons that come
// from the server are untrusted: they are only ever set as text (textContent), never as markup.
import { h } from './util.js';

const NS = 'http://www.w3.org/2000/svg';
const S = (tag, attrs = {}, ...kids) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null && v !== false) e.setAttribute(k, v);
  for (const c of kids) if (c != null) e.append(c.nodeType ? c : document.createTextNode(c));
  return e;
};
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const pad = (n) => String(n).padStart(2, '0');
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const r1 = (n) => Math.round(n * 10) / 10;
let uidN = 0;
const uid = (p) => `${p}${++uidN}`;
const phone = () => window.matchMedia('(max-width: 700px)').matches;
const touchy = () => window.matchMedia('(hover: none)').matches;

// ---- words and numbers -------------------------------------------------------------------------------------------
export function fmtNum(v) {
  if (!isNum(v)) return '–';
  const a = Math.abs(v);
  if (a >= 1e6) return `${r1(v / 1e6)}M`;
  if (a >= 1e4) return `${Math.round(v / 1e3)}k`;
  if (a >= 1e3) return `${r1(v / 1e3)}k`;
  return String(a >= 100 ? Math.round(v) : r1(v));
}
const clock = (t) => { const d = new Date(t * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const dayWord = (t) => new Date(t * 1000).toLocaleDateString([], { weekday: 'short', day: 'numeric' });
const BAND_WORDS = { ready: 'Ready', loading: 'Loading', game: 'Game', off: 'AI computer off', test: 'Test night' };
const EVENT_WORDS = { load: 'Model load', deploy: 'Update', test: 'Test run' };
const EVENT_KINDS = ['load', 'test', 'deploy'];
// An event's glyph, its top at (x, y): ▼ a model load, ■ a test run, ◆ an update.
const glyphD = (k, x, y) => (k === 'deploy' ? `M${x},${y}l3.5,3.5l-3.5,3.5l-3.5,-3.5z` : k === 'test' ? `M${x - 3},${y}h6v6h-6z` : `M${x},${y + 6.5}l3.5,-6.5h-7z`);
const EVENT_NEAR_PX = 10;

// Round y limits: 0, half, top read as plain numbers.
function niceMax(v) {
  if (!(v > 0)) return 1;
  const e = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 2, 4, 5, 6, 8, 10]) if (m * e >= v * 1.04) return m * e;
  return 10 * e;
}
const TICK_STEPS = [60, 300, 600, 900, 1800, 3600, 7200, 10800, 14400, 21600, 43200, 86400, 172800, 604800];
function timeTicks(start, end, maxN) {
  const span = end - start;
  const st = TICK_STEPS.find((s) => span / s <= maxN) || 604800;
  const off = -new Date(start * 1000).getTimezoneOffset() * 60;
  const out = [];
  for (let t = Math.ceil((start + off) / st) * st - off; t <= end; t += st) out.push(t);
  return { ticks: out, st };
}

// Pattern and hatch fills for the contrast look and forced colours (colour is never the only thing that tells series
// apart there). One hidden svg for the whole page; charts refer to its ids.
function defs() {
  if (document.getElementById('vz-defs')) return;
  const pat = (id, body) => S('pattern', { id, width: 6, height: 6, patternUnits: 'userSpaceOnUse' }, ...body);
  const svg = S('svg', { id: 'vz-defs', width: 0, height: 0, 'aria-hidden': 'true', focusable: 'false', style: 'position:absolute' },
    S('defs', {},
      pat('vz-pat-1', [S('rect', { width: 6, height: 6, class: 'vz-pf' })]),
      pat('vz-pat-2', [S('rect', { width: 6, height: 6, class: 'vz-pb' }), S('path', { d: 'M-1,1 L1,-1 M0,6 L6,0 M5,7 L7,5', class: 'vz-pm' })]),
      pat('vz-pat-3', [S('rect', { width: 6, height: 6, class: 'vz-pb' }), S('circle', { cx: 3, cy: 3, r: 1.2, class: 'vz-pd' })]),
      pat('vz-pat-4', [S('rect', { width: 6, height: 6, class: 'vz-pb' }), S('path', { d: 'M0,3 H6 M3,0 V6', class: 'vz-pm' })]),
      pat('vz-hatch', [S('path', { d: 'M-1,7 L7,-1 M-1,1 L1,-1 M5,7 L7,5', class: 'vz-hm' })])));
  document.body.append(svg);
}

// ---- the one tooltip ---------------------------------------------------------------------------------------------
let tipEl = null;
function tipNode() {
  if (!tipEl) { tipEl = h('div', { class: 'vz-tip', 'aria-hidden': 'true', hidden: true }); document.body.append(tipEl); }
  return tipEl;
}
function tipShow(content, clientX, anchor, pinned) {
  const t = tipNode();
  t.replaceChildren(content);
  t.classList.toggle('vz-pinned', !!pinned);
  t.hidden = false; t.style.visibility = 'hidden'; t.style.left = '0px'; t.style.top = '0px';
  const w = t.offsetWidth, hh = t.offsetHeight, vw = document.documentElement.clientWidth;
  let left = clientX + 14;
  if (left + w > vw - 8) left = clientX - w - 14;
  left = clamp(left, 8, Math.max(8, vw - w - 8));
  const top = clamp(anchor.top + 4, 8, Math.max(8, innerHeight - hh - 8));
  t.style.left = `${Math.round(left)}px`; t.style.top = `${Math.round(top)}px`; t.style.visibility = '';
}
function tipHide() { if (tipEl) tipEl.hidden = true; }
const row = (name, text, cls, shape) => h('div', { class: 'vz-tip-r' },
  h('span', { class: 'vz-tip-n' }, cls ? swatch(cls, shape) : null, h('span', {}, name)), h('b', {}, text));
function swatch(cls, shape = 'box') {
  const s = S('svg', { class: 'vz-sw', width: 12, height: 10, 'aria-hidden': 'true' });
  if (shape === 'line') s.append(S('path', { d: 'M0,5 H12', class: `vz-line vz-c-${cls}` }));
  else s.append(S('rect', { x: 0, y: 1, width: 12, height: 8, rx: 2, class: `vz-fill vz-col vz-c-${cls} vz-k-${cls}` }));
  return s;
}

// ---- the shared time axis ----------------------------------------------------------------------------------------
export function timeSync({ start, end, step, onHover = null, fmtTime = null } = {}) {
  defs();
  const s = {
    start, end, step, L: 30, charts: new Set(), bands: [], events: [], cursor: null, pinned: false, by: '', hot: null,
    n: () => Math.max(1, Math.round((s.end - s.start) / s.step)),
    time: (i) => s.start + i * s.step,
    x: (t, L, pw) => L + ((t - s.start) / (s.end - s.start)) * pw,
    stamp(t) { return fmtTime ? fmtTime(t) : ((s.end - s.start) > 36 * 3600 ? `${dayWord(t)} ${clock(t)}` : clock(t)); },
    register(c) { s.charts.add(c); },
    unregister(c) { s.charts.delete(c); },
    annotate({ bands = s.bands, events = s.events } = {}) { s.bands = bands || []; s.events = events || []; for (const c of s.charts) c.draw(); },
    setRange({ start: a, end: b, step: st }) { s.start = a; s.end = b; s.step = st; s.cursor = null; s.pinned = false; tipHide(); for (const c of s.charts) c.draw(); },
    // The left margin is the widest any chart needs, so the same time is the same x on every chart.
    needL(L) { if (L > s.L) { s.L = L; for (const c of s.charts) c.draw(true); } },
    set(i, o = {}) {
      if (i == null) {
        if (s.cursor == null && !s.pinned) return;
        s.cursor = null; s.pinned = false; s.by = ''; s.hot = null;
        for (const c of s.charts) c.setCursor(null);
        tipHide(); if (onHover) onHover(null, null);
        return;
      }
      s.cursor = clamp(i, 0, s.n() - 1); s.by = o.by || s.by;
      const src = o.chart || [...s.charts][0];
      const r = src.plot.getBoundingClientRect();
      const x = o.clientX != null ? o.clientX : r.left + src.xAt(s.cursor);
      // The event nearest the pointer, if it is within a few pixels (13 Dec: events are not drawn across the charts
      // until the pointer is near one; then that one alone is, on every chart, and the reading names it).
      const g = src.geo ? src.geo() : null;
      s.hot = null;
      if (g && g.pw > 0) {
        const perPx = (s.end - s.start) / g.pw, t = s.start + (x - r.left - g.L) * perPx;
        const tol = Math.max(EVENT_NEAR_PX * perPx, s.step / 2);
        let best = tol;
        for (const ev of s.events) { const d = Math.abs(ev.t - t); if (ev.t >= s.start && ev.t <= s.end && d <= best) { best = d; s.hot = ev; } }
      }
      for (const c of s.charts) c.setCursor(s.cursor);
      tipShow(tipContent(s.cursor), x, r, s.pinned);
      if (onHover) onHover(s.cursor, s.time(s.cursor));
    },
    destroy() { for (const c of [...s.charts]) c.destroy(); tipHide(); },
  };
  function tipContent(i) {
    const t0 = s.time(i), mid = t0 + s.step / 2;
    const band = s.bands.find((b) => b[0] <= mid && mid < b[1]);
    const box = h('div', {}, h('div', { class: 'vz-tip-t' }, h('span', {}, s.stamp(t0)), band ? h('span', { class: 'vz-chip' }, BAND_WORDS[band[2]] || String(band[2])) : null));
    if (s.hot) {
      const ev = s.hot;
      box.append(h('div', { class: 'vz-tip-ev' }, S('svg', { class: 'vz-sw', width: 10, height: 10, 'aria-hidden': 'true' }, S('path', { d: glyphD(ev.k, 5, 1.5), class: `vz-glyph vz-ev-${ev.k}` })),
        h('span', {}, `${ev.k === 'test' && ev.label ? `Test run: ${ev.label}` : ev.label || EVENT_WORDS[ev.k] || 'Event'} · ${clock(ev.t)}`)));
    }
    for (const c of s.charts) {
      const g = c.at && c.at(i);
      if (!g) continue;
      const grp = h('div', { class: 'vz-tip-g' });
      if (g.title && g.rows.length !== 1) grp.append(h('div', { class: 'vz-tip-h' }, g.title));
      for (const r of g.rows) grp.append(row(g.rows.length === 1 && g.title ? g.title : r.name, r.text, r.cls, r.shape));
      box.append(grp);
    }
    return box;
  }
  return s;
}

// Pointer, touch and keyboard for a chart on a sync. `geom()` says where the plot's columns are inside `plot`.
let docWired = false;
function wireCursor(sync, chart, plot, geom) {
  if (!docWired) {
    docWired = true;
    document.addEventListener('pointerdown', (e) => {
      if (e.target.closest && e.target.closest('.vz-plot')) return;
      for (const sy of syncs) if (sy.pinned) sy.set(null);
    });
  }
  syncs.add(sync);
  const idxAt = (ev) => {
    const r = plot.getBoundingClientRect(); const { L, pw } = geom();
    const x = ev.clientX - r.left - L;
    if (x < -2 || x > pw + 2) return null;
    return clamp(Math.floor((x / pw) * sync.n()), 0, sync.n() - 1);
  };
  let down = null;
  plot.addEventListener('pointermove', (ev) => {
    if (ev.pointerType === 'touch') {
      if (!down) return;
      if (Math.abs(ev.clientX - down.x) > 6 || Math.abs(ev.clientY - down.y) > 6) down.moved = true;
      if (down.moved) { const i = idxAt(ev); if (i != null) sync.set(i, { chart, clientX: ev.clientX, by: 'touch' }); }
      return;
    }
    if (sync.pinned) return;
    const i = idxAt(ev);
    if (i == null) sync.set(null); else sync.set(i, { chart, clientX: ev.clientX, by: 'mouse' });
  });
  plot.addEventListener('pointerleave', (ev) => { if (ev.pointerType === 'mouse' && !sync.pinned) sync.set(null); });
  plot.addEventListener('pointerdown', (ev) => { down = { x: ev.clientX, y: ev.clientY, moved: false }; });
  plot.addEventListener('pointercancel', () => { down = null; if (!sync.pinned) sync.set(null); });
  plot.addEventListener('pointerup', (ev) => {
    const d = down; down = null;
    if (!d) return;
    if (!d.moved) { // a tap or a click pins the reading; again at the same place lets it go
      const i = idxAt(ev);
      if (i == null) return;
      if (sync.pinned && sync.cursor === i) { sync.pinned = false; if (ev.pointerType === 'touch') sync.set(null); else sync.set(i, { chart, clientX: ev.clientX, by: 'mouse' }); }
      else { sync.pinned = true; sync.set(i, { chart, clientX: ev.clientX, by: ev.pointerType }); }
    } else if (ev.pointerType === 'touch' && !sync.pinned) sync.set(null);
  });
  plot.addEventListener('keydown', (ev) => {
    const n = sync.n(); const k = ev.key; let i = sync.cursor;
    if (k === 'ArrowLeft') i = i == null ? n - 1 : Math.max(0, i - 1);
    else if (k === 'ArrowRight') i = i == null ? 0 : Math.min(n - 1, i + 1);
    else if (k === 'Home') i = 0;
    else if (k === 'End') i = n - 1;
    else if (k === 'Escape') { sync.set(null); return; }
    else return;
    ev.preventDefault();
    sync.set(i, { chart, by: 'key' });
  });
  plot.addEventListener('blur', () => { if (sync.by === 'key' && !sync.pinned) sync.set(null); });
}
const syncs = new Set();

// Width in real pixels, redrawn when it changes.
function watchWidth(el, draw) {
  let w = 0, raf = 0;
  const ro = new ResizeObserver(() => {
    const nw = Math.round(el.clientWidth);
    if (nw === w) return;
    w = nw; cancelAnimationFrame(raf); raf = requestAnimationFrame(() => draw());
  });
  ro.observe(el);
  return () => { ro.disconnect(); cancelAnimationFrame(raf); };
}

// A panel's body and its table twin, shared by every chart kind.
function shell(cls, label) {
  const body = h('div', { class: 'vz-body' });
  const table = h('div', { class: 'vz-table', hidden: true });
  const node = h('div', { class: `vz ${cls}`, 'data-label': label || '' }, body, table);
  return { node, body, table };
}

// ---- time charts -------------------------------------------------------------------------------------------------
export function timeChart(sync, opts) {
  defs();
  const o = { kind: 'line', fmt: fmtNum, legend: true, ...opts };
  const { node, body, table } = shell(`vz-chart vz-kind-${o.kind}`, o.label);
  const plot = h('div', { class: 'vz-plot', tabindex: '0', role: 'img' });
  const svg = S('svg', { class: 'vz-svg', 'aria-hidden': 'true' });
  plot.append(svg);
  let series = (o.series || []).map((s) => ({ ...s }));
  let ceil = o.ceil || null, refs = o.refLines || [];
  let geo = { L: sync.L, pw: 100, T: 8, ph: 100, W: 0, n: 1 };
  let isLoading = false, cursorG = null, stop = null;
  const legendEl = o.legend && series.length > 1 ? h('div', { class: 'vz-legend' }, ...series.map((s) => h('span', {}, swatch(s.cls || 'muted', o.kind === 'line' || o.kind === 'area' ? 'line' : 'box'), s.name))) : null;
  body.append(...(legendEl ? [legendEl] : []), plot);

  const dots = () => series.filter((s) => s.as === 'dot');
  const bars = () => series.filter((s) => s.as !== 'dot');
  const val = (s, i) => { const v = s.values && s.values[i]; return isNum(v) ? v : null; };
  function stackTotals(n) { const t = []; for (let i = 0; i < n; i++) { let a = 0, any = false; for (const s of bars()) { const v = val(s, i); if (v != null) { a += v; any = true; } } t.push(any ? a : null); } return t; }
  const stacked = () => o.kind === 'stack' || o.kind === 'columns';

  function summary() {
    const parts = bars().map((s) => {
      const v = (s.values || []).filter(isNum);
      if (!v.length) return `${s.name}: no data`;
      return `${s.name}: now ${o.fmt(v[v.length - 1])}, from ${o.fmt(Math.min(...v))} to ${o.fmt(Math.max(...v))}`;
    });
    return `${o.label}. ${parts.join('. ')}`;
  }

  function draw(fromSync) {
    const W = Math.round(plot.clientWidth);
    if (!W) return;
    const n = sync.n(), H = o.height || (phone() ? 140 : 120), B = 20, T = 8, R = 8;
    const ph = H - T;
    const tot = stacked() ? stackTotals(n) : null;
    let dmax = 0;
    if (tot) { for (const v of tot) if (v != null && v > dmax) dmax = v; }
    else for (const s of bars()) for (let i = 0; i < n; i++) { const v = val(s, i); if (v != null && v > dmax) dmax = v; }
    for (const s of dots()) for (let i = 0; i < n; i++) { const v = val(s, i); if (v) dmax = Math.max(dmax, (tot && tot[i] || 0) + 1); }
    for (const r of refs) if (isNum(r.value)) dmax = Math.max(dmax, r.value);
    let ymax = o.yMax || niceMax(dmax);
    if (!o.yMax && ceil && isNum(ceil.value) && dmax <= ceil.value) ymax = ceil.value;
    const ticks = [0, ymax / 2, ymax];
    const labs = ticks.map((v) => o.fmt(v));
    const need = Math.max(...labs.map((t) => t.length)) * 6.4 + 12;
    if (!fromSync) sync.needL(Math.ceil(need));
    const L = sync.L, pw = Math.max(10, W - L - R);
    geo = { L, pw, T, ph, W, n, H, ymax };
    const x = (t) => sync.x(t, L, pw);
    const slot = pw / n, cx = (i) => L + (i + 0.5) * slot;
    const y = (v) => T + ph - (clamp(v, 0, ymax) / ymax) * ph;
    svg.setAttribute('width', W); svg.setAttribute('height', H + B);
    svg.replaceChildren();
    // bands under everything
    const gB = S('g', { class: 'vz-bands' }); svg.append(gB);
    for (const b of sync.bands) {
      const kind = b[2]; if (kind !== 'off' && kind !== 'game' && kind !== 'test') continue;
      const a = clamp(x(b[0]), L, L + pw), z = clamp(x(b[1]), L, L + pw);
      if (z - a < 0.5) continue;
      gB.append(S('rect', { x: r1(a), y: T, width: r1(z - a), height: ph, class: `vz-band vz-band-${kind}` }));
      if (kind === 'game') gB.append(S('rect', { x: r1(a), y: T, width: r1(z - a), height: ph, class: 'vz-hatchfill', fill: 'url(#vz-hatch)' }));
    }
    // grid, y labels
    const gG = S('g', { class: 'vz-grid' }); svg.append(gG);
    ticks.forEach((v, k) => {
      gG.append(S('line', { x1: L, x2: L + pw, y1: r1(y(v)) + 0.5, y2: r1(y(v)) + 0.5, class: k === 0 ? 'vz-axis' : 'vz-gridline' }));
      gG.append(S('text', { x: L - 6, y: r1(y(v)) + 4, 'text-anchor': 'end', class: 'vz-tick' }, labs[k]));
    });
    // x labels
    const tk = timeTicks(sync.start, sync.end, Math.max(2, Math.floor(pw / 62)));
    for (const t of tk.ticks) {
      const lab = tk.st >= 86400 ? dayWord(t) : clock(t);
      const w = lab.length * 6.2, lx = clamp(x(t) - w / 2, 0, W - w - 1);
      gG.append(S('text', { x: r1(lx), y: H + B - 5, class: 'vz-tick' }, lab));
    }
    const gD = S('g', { class: 'vz-data' }); svg.append(gD);
    const line = (pts, cls) => S('path', { d: pts.map((p, k) => `${k ? 'L' : 'M'}${r1(p[0])},${r1(p[1])}`).join(''), class: `vz-line vz-c-${cls}` });
    // A gap (a null point) ends a line, unless the chart has `bridge`: then the line is carried across empty points, but not
    // across a stretch the model was off, away for a game or loading (a lone point between two of them is a small dot).
    const away = (a, b) => { const t0 = sync.time(a) + sync.step / 2, t1 = sync.time(b) + sync.step / 2; return sync.bands.some((k) => (k[2] === 'off' || k[2] === 'game' || k[2] === 'loading') && k[1] > t0 && k[0] < t1); };
    const segs = (fn) => {
      const out = []; let cur = [], gapFrom = -1;
      for (let i = 0; i < n; i++) {
        const p = fn(i);
        if (p == null) { if (gapFrom < 0 && cur.length) gapFrom = i - 1; continue; }
        if (gapFrom >= 0 && !(o.bridge && !away(gapFrom, i))) { out.push(cur); cur = []; }
        gapFrom = -1; cur.push(p);
      }
      if (cur.length) out.push(cur);
      return out;
    };
    if (o.kind === 'line' || o.kind === 'area') {
      for (const s of bars()) {
        const cls = s.cls || 'muted';
        for (const sg of segs((i) => { const v = val(s, i); return v == null ? null : [cx(i), y(v)]; })) {
          if (sg.length === 1) { gD.append(S('circle', { cx: r1(sg[0][0]), cy: r1(sg[0][1]), r: 2.5, class: `vz-dot vz-c-${cls}` })); continue; }
          if (o.kind === 'area') gD.append(S('path', { d: `M${r1(sg[0][0])},${r1(y(0))}${sg.map((p) => `L${r1(p[0])},${r1(p[1])}`).join('')}L${r1(sg[sg.length - 1][0])},${r1(y(0))}Z`, class: `vz-wash vz-c-${cls}` }));
          gD.append(line(sg, cls));
        }
      }
    } else if (o.kind === 'stack') {
      const cum = bars().map(() => new Array(n).fill(null));
      for (let i = 0; i < n; i++) { if (tot[i] == null) continue; let a = 0; bars().forEach((s, k) => { a += val(s, i) || 0; cum[k][i] = a; }); }
      for (let k = bars().length - 1; k >= 0; k--) {
        const s = bars()[k], cls = s.cls || 'muted';
        for (const sg of segs((i) => (cum[k][i] == null ? null : i)).filter((q) => q.length > 1)) {
          const top = sg.map((i) => [cx(i), y(cum[k][i])]), bot = sg.map((i) => [cx(i), y(k ? cum[k - 1][i] : 0)]).reverse();
          gD.append(S('path', { d: `M${top.map((p) => `${r1(p[0])},${r1(p[1])}`).join('L')}L${bot.map((p) => `${r1(p[0])},${r1(p[1])}`).join('L')}Z`, class: `vz-fill vz-stackfill vz-c-${cls} vz-k-${cls}` }));
          gD.append(line(top, cls));
        }
      }
    } else if (o.kind === 'columns') {
      const bw = Math.max(1, Math.min(24, slot - 2));
      for (let i = 0; i < n; i++) {
        let acc = 0; const live = bars().filter((s) => val(s, i)); const last = live[live.length - 1];
        for (const s of live) {
          const v = val(s, i), hgt = (v / ymax) * ph, top = T + ph - ((acc + v) / ymax) * ph;
          const hh = Math.max(1, hgt - (acc > 0 ? 2 : 0)), x0 = cx(i) - bw / 2, rr = Math.min(4, bw / 2, hh);
          const d = s === last ? `M${r1(x0)},${r1(top + hh)}V${r1(top + rr)}Q${r1(x0)},${r1(top)} ${r1(x0 + rr)},${r1(top)}H${r1(x0 + bw - rr)}Q${r1(x0 + bw)},${r1(top)} ${r1(x0 + bw)},${r1(top + rr)}V${r1(top + hh)}Z`
            : `M${r1(x0)},${r1(top + hh)}V${r1(top)}H${r1(x0 + bw)}V${r1(top + hh)}Z`;
          gD.append(S('path', { d, class: `vz-fill vz-col vz-c-${s.cls || 'muted'} vz-k-${s.cls || 'muted'}` }));
          acc += v;
        }
      }
    }
    for (const s of dots()) for (let i = 0; i < n; i++) {
      if (!val(s, i)) continue;
      gD.append(S('path', { d: `M${r1(cx(i))},${r1(y((tot && tot[i]) || 0) - 9)}l-3.5,-4.5h7z`, class: `vz-fail vz-c-${s.cls || 'bad'}` }));
    }
    // reference lines and the ceiling
    const gR = S('g', { class: 'vz-refs' }); svg.append(gR);
    const refLine = (r, cls) => {
      if (!isNum(r.value)) return;
      const yy = r1(y(r.value)) + 0.5;
      gR.append(S('line', { x1: L, x2: L + pw, y1: yy, y2: yy, class: cls }));
      if (r.label) gR.append(S('text', { x: cls === 'vz-ceil' ? L + 4 : L + pw - 2, y: Math.max(T + 10, yy + (cls === 'vz-ceil' ? 12 : -4)), 'text-anchor': cls === 'vz-ceil' ? 'start' : 'end', class: 'vz-note' }, r.label));
    };
    if (ceil) refLine(ceil, 'vz-ceil');
    for (const r of refs) refLine(r, 'vz-ref');
    // events: a short tick under the time axis; the one near the pointer is drawn through the plot (setCursor)
    const gE = S('g', { class: 'vz-events' }); svg.append(gE);
    for (const ev of sync.events) {
      if (ev.t < sync.start || ev.t > sync.end) continue;
      const ex = r1(x(ev.t)) + 0.5;
      gE.append(S('line', { x1: ex, x2: ex, y1: T + ph + 1, y2: T + ph + 5, class: `vz-ev-tick vz-ev-${ev.k}` }));
    }
    const none = !bars().some((s) => (s.values || []).some(isNum));
    if (none) svg.append(S('text', { x: L + pw / 2, y: T + ph / 2 + 4, 'text-anchor': 'middle', class: 'vz-note' }, 'No data'));
    cursorG = S('g', { class: 'vz-cursor', hidden: true }); svg.append(cursorG);
    plot.setAttribute('aria-label', summary());
    plot.style.setProperty('--vz-h', `${H + B}px`);
    chart.setCursor(sync.cursor);
  }

  function setCursor(i) {
    if (!cursorG) return;
    cursorG.replaceChildren();
    if (i == null) { cursorG.setAttribute('hidden', ''); plot.classList.remove('vz-has-cursor'); return; }
    cursorG.removeAttribute('hidden'); plot.classList.add('vz-has-cursor');
    const { L, pw, T, ph, n } = geo; const ex = r1(L + (i + 0.5) * (pw / n)) + 0.5;
    const hot = sync.hot;
    if (hot) {
      const hx = r1(sync.x(hot.t, L, pw)) + 0.5;
      cursorG.append(S('line', { x1: hx, x2: hx, y1: T, y2: T + ph + 5, class: `vz-ev vz-ev-${hot.k}` }));
      cursorG.append(S('path', { d: glyphD(hot.k, hx, T), class: `vz-glyph vz-ev-${hot.k}` }));
    }
    cursorG.append(S('line', { x1: ex, x2: ex, y1: T, y2: T + ph, class: 'vz-cross' }));
    if (o.kind === 'line' || o.kind === 'area') for (const s of bars()) {
      const v = val(s, i); if (v == null) continue;
      const cyy = r1(T + ph - (clamp(v, 0, geo.ymax) / geo.ymax) * ph);
      cursorG.append(S('circle', { cx: ex, cy: cyy, r: 3.5, class: `vz-cdot vz-c-${s.cls || 'muted'}` }));
    }
  }

  const chart = {
    node, plot,
    draw,
    setCursor,
    geo: () => geo,
    xAt: (i) => geo.L + (i + 0.5) * (geo.pw / geo.n),
    at(i) {
      const rows = [];
      if (!bars().some((s) => val(s, i) != null)) return { title: o.label, rows: [{ name: o.label, text: 'no data', cls: null }] };
      for (const s of bars()) rows.push({ name: s.name, text: val(s, i) == null ? 'no data' : (s.fmt || o.fmt)(val(s, i)), cls: s.cls || 'muted', shape: o.kind === 'line' || o.kind === 'area' ? 'line' : 'box' });
      for (const s of dots()) if (val(s, i)) rows.push({ name: s.name, text: String(val(s, i)), cls: s.cls || 'bad', shape: 'box' });
      if (stacked() && bars().length > 1) { const t = stackTotals(sync.n())[i]; rows.push({ name: 'Total', text: t == null ? 'no data' : o.fmt(t), cls: null }); }
      return { title: o.label, rows };
    },
    update(data) {
      if (data == null) { chart.loading(true); return; }
      if (data.series) {
        const list = Array.isArray(data.series) ? data.series : Object.entries(data.series).map(([key, values]) => ({ key, values }));
        for (const d of list) { const s = series.find((q) => q.key === d.key); if (s) s.values = d.values; }
      }
      if ('ceil' in data) ceil = data.ceil; if ('refLines' in data) refs = data.refLines || [];
      isLoading = false; node.classList.remove('vz-loading'); node.removeAttribute('aria-busy');
      draw(); if (!table.hidden) fillTable();
    },
    loading(on) { isLoading = !!on; node.classList.toggle('vz-loading', isLoading); if (isLoading) node.setAttribute('aria-busy', 'true'); else node.removeAttribute('aria-busy'); },
    tableData() {
      const n = sync.n(); const head = ['Time', ...series.map((s) => s.name)]; const rows = [];
      for (let i = 0; i < n; i++) {
        if (!series.some((s) => val(s, i) != null)) continue;
        rows.push([sync.stamp(sync.time(i)), ...series.map((s) => (val(s, i) == null ? '–' : (s.fmt || o.fmt)(val(s, i))))]);
      }
      return { head, rows };
    },
    destroy() { if (stop) stop(); sync.unregister(chart); node.remove(); },
  };
  function fillTable() { buildTable(table, chart.tableData(), o.label); }
  chart.fillTable = fillTable;
  wireCursor(sync, chart, plot, () => geo);
  sync.register(chart);
  stop = watchWidth(plot, () => chart.draw());
  requestAnimationFrame(() => chart.draw());
  return chart;
}

function buildTable(box, { head, rows }, label) {
  const t = h('table', { class: 'vz-tbl', 'aria-label': label || 'Data' },
    h('thead', {}, h('tr', {}, ...head.map((c) => h('th', { scope: 'col' }, c)))),
    h('tbody', {}, ...rows.map((r) => h('tr', {}, ...r.map((c, k) => h(k ? 'td' : 'th', k ? {} : { scope: 'row' }, String(c)))))));
  box.replaceChildren(h('div', { class: 'vz-tbl-scroll', tabindex: '0', role: 'region', 'aria-label': `${label || 'Data'} as a table` }, t));
}

// The "Table" button for a panel header: swaps the chart for its numbers and back.
export function tableView(chart) {
  const btn = h('button', { type: 'button', class: 'vz-tbtn', 'aria-pressed': 'false' }, 'Table');
  btn.addEventListener('click', () => {
    const on = btn.getAttribute('aria-pressed') !== 'true';
    btn.setAttribute('aria-pressed', String(on));
    const body = chart.node.querySelector(':scope > .vz-body'), table = chart.node.querySelector(':scope > .vz-table');
    if (on) buildTable(table, chart.tableData(), chart.node.dataset.label);
    table.hidden = !on; body.hidden = on;
    if (!on && chart.draw) chart.draw();
  });
  return btn;
}

// ---- availability strip ------------------------------------------------------------------------------------------
export function bandStrip(sync, spans = [], events = [], { label = 'Availability' } = {}) {
  defs();
  const { node, body, table } = shell('vz-bandstrip', label);
  const legend = h('div', { class: 'vz-legend' });
  const plot = h('div', { class: 'vz-plot vz-strip-plot', tabindex: '0', role: 'img' });
  const svg = S('svg', { class: 'vz-svg', 'aria-hidden': 'true' });
  plot.append(svg); body.append(legend, plot);
  let sp = spans, ev = events, cursorG = null, geo = { L: 0, pw: 100, n: 1 }, stop = null;
  const KINDS = ['ready', 'loading', 'game', 'off', 'test'];
  // Spans are [t0, t1, kind]; whatever they do not cover (up to now) is ready.
  function filled() {
    const out = []; let at = sync.start;
    for (const b of [...sp].sort((a, z) => a[0] - z[0])) {
      if (b[0] > at) out.push([at, b[0], 'ready']);
      out.push([Math.max(b[0], sync.start), Math.min(b[1], sync.end), b[2]]); at = Math.max(at, b[1]);
    }
    if (at < sync.end) out.push([at, sync.end, 'ready']);
    return out.filter((b) => b[1] > b[0]);
  }
  function draw() {
    const W = Math.round(plot.clientWidth); if (!W) return;
    const evIn = ev.filter((e) => e.t >= sync.start && e.t <= sync.end);
    const G = evIn.length ? 10 : 0, H = 14, B = 20, pw = W, L = 0, n = sync.n();   // G: room above the strip for the events' glyphs
    geo = { L, pw, n, G };
    svg.setAttribute('width', W); svg.setAttribute('height', G + H + B); svg.replaceChildren();
    const x = (t) => sync.x(t, L, pw), all = filled(), used = new Set();
    const g = S('g', { class: 'vz-spans', transform: `translate(0 ${G})` }); svg.append(g);
    for (const b of all) {
      const a = x(b[0]), z = x(b[1]); used.add(b[2]);
      g.append(S('rect', { x: r1(a), y: 0, width: Math.max(1, r1(z - a)), height: H, rx: 2, class: `vz-span vz-span-${b[2]}` }));
      if (b[2] === 'game') g.append(S('rect', { x: r1(a), y: 0, width: Math.max(1, r1(z - a)), height: H, rx: 2, class: 'vz-hatchfill', fill: 'url(#vz-hatch)' }));
    }
    for (const e of evIn) {
      const ex = r1(x(e.t)); g.append(S('rect', { x: ex - 1, y: -1, width: 2, height: H + 2, class: `vz-ev-strip vz-ev-${e.k}` }));
      g.append(S('path', { d: glyphD(e.k, ex, -G), class: `vz-glyph vz-ev-${e.k}` }));
    }
    const tk = timeTicks(sync.start, sync.end, Math.max(2, Math.floor(pw / 62)));
    for (const t of tk.ticks) {
      const lab = tk.st >= 86400 ? dayWord(t) : clock(t), w = lab.length * 6.2, lx = clamp(x(t) - w / 2, 0, W - w - 1);
      svg.append(S('text', { x: r1(lx), y: G + H + B - 5, class: 'vz-tick' }, lab));
    }
    cursorG = S('g', { class: 'vz-cursor', hidden: true, transform: `translate(0 ${G})` }); svg.append(cursorG);
    legend.replaceChildren(...KINDS.filter((k) => used.has(k)).map((k) => h('span', {}, S('svg', { class: 'vz-sw', width: 12, height: 10, 'aria-hidden': 'true' }, S('rect', { y: 1, width: 12, height: 8, rx: 2, class: `vz-span vz-span-${k}` })), BAND_WORDS[k])),
      ...EVENT_KINDS.filter((k) => evIn.some((e) => e.k === k)).map((k) => h('span', { class: 'vz-key-ev' }, S('svg', { class: 'vz-sw', width: 10, height: 10, 'aria-hidden': 'true' }, S('path', { d: glyphD(k, 5, 1.5), class: `vz-glyph vz-ev-${k}` })), EVENT_WORDS[k])));
    const total = all.reduce((a, b) => a + b[1] - b[0], 0) || 1;
    const share = (k) => Math.round((all.filter((b) => b[2] === k).reduce((a, b) => a + b[1] - b[0], 0) / total) * 100);
    plot.setAttribute('aria-label', `${label}: ready ${share('ready')}% of the time, off ${share('off')}%, game ${share('game')}%`);
    chart.setCursor(sync.cursor);
  }
  const chart = {
    node, plot, draw: () => draw(),
    setCursor(i) {
      if (!cursorG) return; cursorG.replaceChildren();
      if (i == null) { cursorG.setAttribute('hidden', ''); return; }
      cursorG.removeAttribute('hidden');
      const ex = r1(geo.L + (i + 0.5) * (geo.pw / geo.n)) + 0.5;
      cursorG.append(S('line', { x1: ex, x2: ex, y1: -2, y2: 16, class: 'vz-cross' }));
    },
    geo: () => geo,
    xAt: (i) => geo.L + (i + 0.5) * (geo.pw / geo.n),
    at: () => null,
    update(data) {
      if (data == null) { chart.loading(true); return; }
      if (data.spans) sp = data.spans; if (data.events) ev = data.events;
      sync.annotate({ bands: sp, events: ev }); chart.loading(false); draw();
    },
    loading(on) { node.classList.toggle('vz-loading', !!on); if (on) node.setAttribute('aria-busy', 'true'); else node.removeAttribute('aria-busy'); },
    tableData() {
      return { head: ['From', 'To', 'State'], rows: filled().map((b) => [sync.stamp(b[0]), sync.stamp(b[1]), BAND_WORDS[b[2]] || String(b[2])]) };
    },
    destroy() { if (stop) stop(); sync.unregister(chart); node.remove(); },
  };
  void table;
  wireCursor(sync, chart, plot, () => geo);
  sync.register(chart);
  sync.annotate({ bands: sp, events: ev });
  stop = watchWidth(plot, () => draw());
  requestAnimationFrame(draw);
  return chart;
}

// ---- sparkline, stat tiles ---------------------------------------------------------------------------------------
export function sparkline(values, { last = true, label = '', bridge = false } = {}) {
  const v = (values || []).map((x) => (isNum(x) ? x : null));
  const w = 96, hh = 22, ok = v.filter((x) => x != null);
  const svg = S('svg', { class: 'vz-spark', width: '100%', height: hh, viewBox: `0 0 ${w} ${hh}`, preserveAspectRatio: 'none', role: 'img',
    'aria-label': label || (ok.length ? `Trend, from ${fmtNum(ok[0])} to ${fmtNum(ok[ok.length - 1])}` : 'No data') });
  if (!ok.length) return svg;
  const mn = Math.min(...ok), mx = Math.max(...ok), span = mx - mn || 1;
  const pt = (x, i) => [2 + (i / Math.max(1, v.length - 1)) * (w - 4), hh - 3 - ((x - mn) / span) * (hh - 7)];
  let d = '', pen = false, lastPt = null;
  v.forEach((x, i) => { if (x == null) { if (!bridge) pen = false; return; } const p = pt(x, i); d += `${pen ? 'L' : 'M'}${r1(p[0])},${r1(p[1])}`; pen = true; lastPt = p; });
  svg.append(S('path', { d, class: 'vz-spark-line', 'vector-effect': 'non-scaling-stroke' }));
  // the newest point as a zero-length round-capped stroke: a dot that does not stretch with the box
  if (last && lastPt) svg.append(S('path', { d: `M${r1(lastPt[0])},${r1(lastPt[1])}h0.01`, class: 'vz-spark-last', 'vector-effect': 'non-scaling-stroke' }));
  return svg;
}

const ARROWS = { up: '↑', down: '↓', flat: '↔' };
function deltaNode(d) {
  if (d == null) return h('div', { class: 'vz-d' });
  if (typeof d === 'string') return h('div', { class: 'vz-d' }, d);
  let { now, prev, goodUp = null, suffix = '', abs = false, unit = '' } = d;
  let dir = d.dir, text = d.text;
  if (text == null) {
    const ch = (now ?? 0) - (prev ?? 0);
    const small = !isNum(prev) || (abs ? Math.abs(ch) < 0.5 : Math.abs(ch) <= Math.abs(prev) * 0.005);
    dir = small ? 'flat' : ch > 0 ? 'up' : 'down';
    const amt = abs ? `${fmtNum(Math.abs(r1(ch)))}${unit}` : `${Math.round((Math.abs(ch) / (Math.abs(prev) || 1)) * 100)}%`;
    text = dir === 'flat' ? `same as ${suffix.replace(/^vs\s+/, '')}` : `${amt} ${suffix}`;
  }
  const good = dir === 'flat' || goodUp == null ? null : (dir === 'up') === !!goodUp;
  const el = h('div', { class: `vz-d${good === true ? ' vz-good' : good === false ? ' vz-worse' : ''}` },
    h('span', { 'aria-hidden': 'true' }, `${ARROWS[dir] || ''} `), h('span', { class: 'visually-hidden' }, dir === 'flat' ? '' : good === true ? 'Better: ' : good === false ? 'Worse: ' : dir === 'up' ? 'Up: ' : 'Down: '), text);
  return el;
}

export function statTile(opts) {
  const node = h('div', { class: 'vz-stat' });
  function draw(o) {
    const bad = o.tone === 'bad';
    const val = h('div', { class: `vz-v${bad ? ' vz-bad' : ''}` });
    if (o.status) val.append(h('span', { class: `vz-state vz-state-${o.status.kind}`, 'aria-hidden': 'true' }), h('span', {}, o.status.text));
    else val.append(...[h('span', { class: 'vz-num' }, String(o.value ?? '–')), o.unit ? h('small', {}, ` ${o.unit}`) : null, bad ? h('span', { class: 'vz-x', 'aria-hidden': 'true' }, '✕') : null].filter(Boolean));
    let tail = null;
    if (o.meter != null) tail = h('div', { class: 'vz-meter', role: 'img', 'aria-label': `${Math.round(o.meter * 100)}% in use` }, h('i', { style: `width:${clamp(o.meter, 0, 1) * 100}%` }));
    else if (o.spark && o.spark.nodeType) tail = o.spark;
    else if (o.spark) tail = sparkline(o.spark);
    node.replaceChildren(...[h('div', { class: 'vz-l' }, o.label), val, o.sub ? h('div', { class: 'vz-sub' }, o.sub) : null, deltaNode(o.delta), tail].filter(Boolean));
  }
  draw(opts);
  return { node, update: (o) => draw({ ...opts, ...o }) };
}
export function statStrip(tiles) { return h('div', { class: 'vz-strip', role: 'group' }, ...tiles.map((t) => t.node)); }

// ---- heatmap: day x hour -----------------------------------------------------------------------------------------
export function heatmap({ label = 'Busy hours', days = [], data = [], fmt = (n) => `${n} requests`, valueIndex = 2 } = {}) {
  const { node, body, table } = shell('vz-heat', label);
  const plot = h('div', { class: 'vz-plot vz-heat-plot', tabindex: '0', role: 'img' });
  const svg = S('svg', { class: 'vz-svg', 'aria-hidden': 'true' });
  plot.append(svg); body.append(plot);
  let dd = days, cells = data, cur = null, geo = null, stop = null;
  const grid = () => { const m = new Map(); for (const c of cells) m.set(`${c[0]}:${c[1]}`, c); return m; };
  function draw() {
    const W = Math.round(plot.clientWidth); if (!W || !dd.length) return;
    const Lw = Math.min(64, Math.max(...dd.map((d) => String(d).length)) * 6.2 + 10), B = 18, gap = 2;
    const cw = Math.max(4, (W - Lw) / 24), chh = Math.min(22, Math.max(14, cw * 0.8)), H = dd.length * chh + B;
    geo = { Lw, cw, chh };
    svg.setAttribute('width', W); svg.setAttribute('height', H); svg.replaceChildren();
    const g = grid(); let mx = 0; for (const c of cells) mx = Math.max(mx, c[valueIndex] || 0);
    dd.forEach((d, r) => {
      svg.append(S('text', { x: Lw - 6, y: r * chh + chh / 2 + 4, 'text-anchor': 'end', class: 'vz-tick' }, String(d)));
      for (let k = 0; k < 24; k++) {
        const c = g.get(`${r}:${k}`), v = c ? c[valueIndex] || 0 : 0, lvl = v ? Math.min(4, Math.ceil((v / (mx || 1)) * 4)) : 0;
        svg.append(S('rect', { x: r1(Lw + k * cw + gap / 2), y: r * chh + gap / 2, width: Math.max(1, r1(cw - gap)), height: r1(chh - gap), rx: 2, class: `vz-cell vz-lv-${lvl}${cur && cur[0] === r && cur[1] === k ? ' vz-cell-on' : ''}`, 'data-r': r, 'data-k': k }));
      }
    });
    for (let k = 0; k < 24; k += 6) svg.append(S('text', { x: r1(Lw + k * cw), y: H - 4, class: 'vz-tick' }, `${pad(k)}:00`));
    plot.setAttribute('aria-label', `${label}: busiest ${(() => { let b = null; for (const c of cells) if (!b || c[valueIndex] > b[valueIndex]) b = c; return b ? `${dd[b[0]]} ${pad(b[1])}:00, ${fmt(b[valueIndex])}` : 'none'; })()}`);
  }
  function show(r, k, clientX) {
    cur = [r, k]; draw();
    const c = grid().get(`${r}:${k}`), rect = plot.getBoundingClientRect();
    const box = h('div', {}, h('div', { class: 'vz-tip-t' }, h('span', {}, `${dd[r]} ${pad(k)}:00`)), row('Requests', c ? fmt(c[valueIndex]) : 'no data'));
    if (c && isNum(c[3])) box.append(row('Wait', `${fmtNum(c[3])} s`));
    tipShow(box, clientX != null ? clientX : rect.left + geo.Lw + (k + 0.5) * geo.cw, { top: rect.top + r * geo.chh }, false);
  }
  const off = () => { cur = null; tipHide(); draw(); };
  plot.addEventListener('pointermove', (ev) => { if (!geo) return; const r0 = plot.getBoundingClientRect(); const k = Math.floor((ev.clientX - r0.left - geo.Lw) / geo.cw), r = Math.floor((ev.clientY - r0.top) / geo.chh); if (k >= 0 && k < 24 && r >= 0 && r < dd.length) show(r, k, ev.clientX); else off(); });
  plot.addEventListener('pointerleave', off);
  plot.addEventListener('keydown', (ev) => {
    const d = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] }[ev.key];
    if (ev.key === 'Escape') { off(); return; } if (!d) return; ev.preventDefault();
    const [r, k] = cur || [dd.length - 1, 12]; show(clamp(r + d[0], 0, dd.length - 1), clamp(k + d[1], 0, 23));
  });
  plot.addEventListener('blur', off);
  const chart = {
    node, plot, draw,
    update(d) { if (d == null) { chart.loading(true); return; } if (d.days) dd = d.days; if (d.data) cells = d.data; chart.loading(false); draw(); if (!table.hidden) buildTable(table, chart.tableData(), label); },
    loading(on) { node.classList.toggle('vz-loading', !!on); },
    tableData() { return { head: ['Day', 'Hour', 'Requests'], rows: [...cells].sort((a, b) => a[0] - b[0] || a[1] - b[1]).filter((c) => c[valueIndex]).map((c) => [dd[c[0]], `${pad(c[1])}:00`, fmt(c[valueIndex])]) }; },
    destroy() { if (stop) stop(); node.remove(); },
  };
  stop = watchWidth(plot, draw); requestAnimationFrame(draw);
  return chart;
}

// ---- ranked bars -------------------------------------------------------------------------------------------------
export function rankedBars({ label = 'Ranked', rows = [], fmt = fmtNum, cls = 'cat-1' } = {}) {
  const { node, body, table } = shell('vz-rank', label);
  const list = h('div', { class: 'vz-rank-list', role: 'list', 'aria-label': label });
  body.append(list);
  let rs = rows;
  function draw() {
    const mx = Math.max(1, ...rs.map((r) => r.value || 0));
    list.replaceChildren(...rs.map((r) => h('div', { class: 'vz-rank-r', role: 'listitem' },
      h('span', { class: 'vz-rank-n', title: r.name }, r.name),
      h('span', { class: 'vz-rank-tr' }, h('i', { class: `vz-fill vz-col vz-c-${r.cls || cls} vz-k-${r.cls || cls}`, style: `width:${clamp(((r.value || 0) / mx) * 100, r.value ? 2 : 0, 100)}%` })),
      h('span', { class: 'vz-rank-x' }, r.text != null ? r.text : fmt(r.value)))));
    if (!rs.length) list.append(h('div', { class: 'vz-note-line' }, 'Nothing yet'));
  }
  const chart = {
    node, draw,
    update(d) { if (d == null) { chart.loading(true); return; } rs = Array.isArray(d) ? d : d.rows || rs; chart.loading(false); draw(); if (!table.hidden) buildTable(table, chart.tableData(), label); },
    loading(on) { node.classList.toggle('vz-loading', !!on); },
    tableData() { return { head: ['Name', 'Value'], rows: rs.map((r) => [r.name, r.text != null ? r.text : fmt(r.value)]) }; },
    destroy() { node.remove(); },
  };
  draw();
  return chart;
}

// ---- stacked bars ------------------------------------------------------------------------------------------------
// One bar per row, as long as the row's whole (13 Dec: an agent's window), cut into parts. parts: [{ key, name, cls }] (the legend,
// once). rows: [{ name, whole, segs: { key: value }, talk (hatched: what the conversation usually is), cut (a dashed mark),
// text (the figure at the right), tag: { text, tone } }]. Each bar says its parts in words (role="img"), the legend names them.
// wholeName: what a row's whole is, in the bar's words and the table's last column ("window", "limit").
export function stackBars({ label = 'Stacked', parts = [], rows = [], talkName = 'Conversation, usually', cutName = 'summarised from here', wholeName = 'window', fmt = fmtNum } = {}) {
  const { node, body, table } = shell('vz-stack', label);
  const list = h('div', { class: 'vz-stack-list', role: 'list', 'aria-label': label });
  const legend = h('div', { class: 'vz-stack-leg' });
  body.append(list, legend);
  let rs = rows;
  const pct = (v, whole) => `${clamp((v / whole) * 100, 0, 100)}%`;
  function draw() {
    list.replaceChildren(...rs.map((r) => {
      const whole = r.whole || 1;
      const segs = parts.filter((p) => (r.segs || {})[p.key] > 0);
      const words = `${r.name}: ${segs.map((p) => `${fmt(r.segs[p.key])} ${p.name.toLowerCase()}`).join(', ') || 'nothing'}${r.talk ? `, usually ${fmt(r.talk)} of conversation` : ''}, of a ${fmt(whole)} ${wholeName}`;
      const bar = h('div', { class: 'vz-stack-bar', role: 'img', 'aria-label': words },
        ...segs.map((p) => h('i', { class: `vz-seg vz-c-${p.cls}`, style: `width:${pct(r.segs[p.key], whole)}`, title: `${p.name}: ${fmt(r.segs[p.key])}` })),
        r.talk ? h('i', { class: 'vz-seg vz-talk', style: `width:${pct(Math.min(r.talk, whole - segs.reduce((a, p) => a + r.segs[p.key], 0)), whole)}`, title: `${talkName}: ${fmt(r.talk)}` }) : null,
        r.cut ? h('span', { class: 'vz-stack-cut', style: `left:${pct(r.cut, whole)}`, title: cutName }) : null);
      return h('div', { class: 'vz-stack-r', role: 'listitem' }, h('span', { class: 'vz-stack-n', title: r.name }, r.name), bar,
        h('span', { class: 'vz-stack-x' }, h('span', {}, r.text || ''), r.tag ? h('span', { class: `vz-stack-tag ${r.tag.tone || ''}` }, r.tag.text) : null,
          r.note ? h('span', { class: 'vz-stack-note' }, r.note) : null));
    }));
    if (!rs.length) list.append(h('div', { class: 'vz-note-line' }, 'Nothing yet'));
    legend.replaceChildren(...parts.map((p) => h('span', {}, h('i', { class: `vz-stk-sw vz-c-${p.cls}` }), p.name)),
      ...(rs.some((r) => r.talk) ? [h('span', {}, h('i', { class: 'vz-stk-sw vz-talk' }), talkName)] : []),
      ...(rs.some((r) => r.cut) ? [h('span', {}, h('i', { class: 'vz-stk-cut' }), cutName)] : []));
  }
  const chart = {
    node, draw,
    update(d) { if (d == null) { chart.loading(true); return; } rs = Array.isArray(d) ? d : d.rows || rs; chart.loading(false); draw(); if (!table.hidden) buildTable(table, chart.tableData(), label); },
    loading(on) { node.classList.toggle('vz-loading', !!on); },
    tableData() {
      const talks = rs.some((r) => r.talk);
      return { head: ['Agent', ...parts.map((p) => p.name), ...(talks || wholeName === 'window' ? [talkName] : []), wholeName[0].toUpperCase() + wholeName.slice(1)],
        rows: rs.map((r) => [r.name, ...parts.map((p) => fmt((r.segs || {})[p.key] || 0)), ...(talks || wholeName === 'window' ? [r.talk ? fmt(r.talk) : '—'] : []), fmt(r.whole || 0)]) };
    },
    destroy() { node.remove(); },
  };
  draw();
  return chart;
}
