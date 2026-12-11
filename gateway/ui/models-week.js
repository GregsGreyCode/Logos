// The Models page's week (9 Dec; gateway/model_stats.py, GET /api/v2/models/stats): what people who run agents at home
// watch and the page did not show. Eight blocks of the page's board, each one question:
//   week     How replies went: the wait for the first word, the slow replies, what failed
//   usage    Who used the model: by agent, and by what asked (people, the speaker, scheduled work, sub-agents)
//   context  How full each window got
//   prompt   Fixed prompt size: what every request carries before any conversation, and the window that needs
//   busy     When it was busy: the wait by hour of the day
//   tools    Tools: steps per answer, which are used, which fail
//   there    Was the model there: time lost to games and to being off, and loading
//   gpu      The GPU over the last day
// Charts (one series each, so no legend; one axis each, so memory, heat and power are three small charts): thin marks
// in the page's own series colour, the figures in the text colour, a tooltip on hover or focus, and the same numbers
// as a table under "Show as a table".
import { h } from './util.js';
import { tip } from './setting.js';

const NS = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs = {}, ...kids) => { const el = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v); el.append(...kids); return el; };
const count = (n) => Number(n || 0).toLocaleString();
// A length of time in the unit that reads best: "0.8 s", "42 s", "3 min", "2 h 10 min".
export function span(s) {
  if (s == null) return '—';
  if (s < 10) return `${Number(s).toFixed(1)} s`;
  if (s < 90) return `${Math.round(s)} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  const hours = Math.floor(s / 3600), mins = Math.round((s % 3600) / 60);
  return mins ? `${hours} h ${mins} min` : `${hours} h`;
}
const WHO = { person: 'People’s messages', speaker: 'The house speaker', scheduled: 'Scheduled work', sub: 'Sub-agents' };
const short = (tool) => String(tool).replace(/^mcp_+/, '').replace(/__+/g, ' · ').replace(/_/g, ' ');

function tiles(rows) {
  return h('dl', { class: 'facts m-stats' }, rows.map(([k, v, under, bar, hot]) => h('div', { class: 'm-stat' }, h('dt', {}, k),
    h('dd', {}, h('span', { class: 'm-val' }, v),
      bar != null ? h('span', { class: `m-bar${hot ? ' hot' : ''}`, 'aria-hidden': 'true' }, h('i', { style: `width:${Math.round(Math.min(1, Math.max(0, bar)) * 100)}%` })) : null,
      under ? h('span', { class: 'm-sub' }, under) : null))));
}
const head = (title) => h('h2', { class: 'label' }, title);
const none = (text) => h('p', { class: 'when mw-none' }, text);
// A row with a share bar: a name, its figure, and how much of the whole it is.
function shares(rows) {
  const top = Math.max(...rows.map((r) => r.value), 0) || 1;
  return h('ul', { class: 'mw-shares' }, rows.map((r) => h('li', {}, h('span', { class: 'mw-share-name' }, r.name),
    h('span', { class: 'mw-share-fig' }, r.figure), h('span', { class: `m-bar${r.hot ? ' hot' : ''}`, 'aria-hidden': 'true' }, h('i', { style: `width:${Math.round((r.value / top) * 100)}%` })),
    r.under ? h('span', { class: 'when mw-share-under' }, r.under) : null)));
}
function asTable(cols, rows) {
  const table = h('div', { class: 'table-box', hidden: true }, h('table', { class: 'plain' },
    h('thead', {}, h('tr', {}, cols.map((c, i) => h('th', { class: i ? 'num' : '' }, c)))),
    h('tbody', {}, rows.map((r) => h('tr', {}, r.map((c, i) => h('td', { class: i ? 'num' : '' }, c)))))));
  const toggle = h('button', { type: 'button', class: 'linkish small', 'aria-expanded': 'false', onclick: () => {
    table.hidden = !table.hidden; toggle.setAttribute('aria-expanded', String(!table.hidden));
    toggle.textContent = table.hidden ? 'Show as a table' : 'Hide the table';
  } }, 'Show as a table');
  return [toggle, table];
}
function steps(max) {
  if (max <= 0) return { top: 1, ticks: [0, 1] };
  const raw = max / 3, pow = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * pow).find((s) => s >= raw);
  const ticks = []; for (let v = 0; v < max + step - 1e-9 && ticks.length < 5; v += step) ticks.push(Math.round(v * 100) / 100);
  return { top: ticks[ticks.length - 1], ticks };
}
// Columns, one value each (the hours of a day). points: [{x: label, v, tip: [lines]}]; every `every`-th label is drawn.
export function bars(points, { label, fmt = count, every = 3 }) {
  const W = 520, H = 170, L = 40, R = 6, T = 10, B = 22;
  const { top, ticks } = steps(Math.max(...points.map((p) => p.v), 0));
  const slot = (W - L - R) / points.length, bar = Math.min(18, Math.max(3, slot - 3));
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const tip = h('div', { class: 'chart-tip', role: 'status', hidden: true });
  const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': label, class: 'chart' });
  for (const t of ticks) root.append(svg('line', { x1: L, x2: W - R, y1: y(t), y2: y(t), class: t === 0 ? 'axis' : 'grid' }), svg('text', { x: L - 6, y: y(t) + 4, 'text-anchor': 'end', class: 'tick' }, fmt(t)));
  points.forEach((p, i) => {
    const cx = L + slot * i + slot / 2;
    if (i % every === 0) root.append(svg('text', { x: cx, y: H - 6, 'text-anchor': 'middle', class: 'tick' }, p.x));
    if (p.v > 0) {
      const height = Math.max(1, y(0) - y(p.v)), r = Math.min(4, height), x = cx - bar / 2, yb = y(0), yt = yb - height;
      root.append(svg('path', { class: 'mark s1', d: `M${x},${yb} V${yt + r} Q${x},${yt} ${x + r},${yt} H${x + bar - r} Q${x + bar},${yt} ${x + bar},${yt + r} V${yb} Z` }));
    }
    const hit = svg('rect', { x: L + slot * i, y: T, width: slot, height: H - T - B, class: 'hit', tabindex: 0, 'aria-label': `${p.x}: ${p.tip.join(', ')}` });
    const show = () => { tip.replaceChildren(h('strong', {}, p.x), ...p.tip.map((t) => h('span', {}, t))); tip.hidden = false; tip.style.left = `${Math.min(86, Math.max(14, (cx / W) * 100))}%`; };
    const hide = () => { tip.hidden = true; };
    hit.addEventListener('pointerenter', show); hit.addEventListener('pointerleave', hide); hit.addEventListener('focus', show); hit.addEventListener('blur', hide);
    root.append(hit);
  });
  return h('div', { class: 'chart-box' }, h('div', { class: 'chart-wrap' }, root, tip));
}
// A line over time, one series. points: [{t: ms, v}]; the newest value is named at its end.
export function line(points, { label, fmt = count, floor = 0, ceil = null }) {
  const W = 420, H = 150, L = 48, R = 58, T = 12, B = 24;
  const lo = floor, { top, ticks } = steps((ceil ?? Math.max(...points.map((p) => p.v), 0)) - lo);
  const t0 = points[0].t, t1 = Math.max(points[points.length - 1].t, t0 + 1);
  const x = (t) => L + (W - L - R) * ((t - t0) / (t1 - t0)), y = (v) => T + (H - T - B) * (1 - (v - lo) / top);
  const tip = h('div', { class: 'chart-tip', role: 'status', hidden: true });
  const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': label, class: 'chart' });
  for (const t of ticks) root.append(svg('line', { x1: L, x2: W - R, y1: y(lo + t), y2: y(lo + t), class: t === 0 ? 'axis' : 'grid' }), svg('text', { x: L - 6, y: y(lo + t) + 4, 'text-anchor': 'end', class: 'tick' }, fmt(lo + t)));
  const clock = (ms) => new Date(ms).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  for (const [ms, anchor] of [[t0, 'start'], [t1, 'end']]) root.append(svg('text', { x: x(ms), y: H - 6, 'text-anchor': anchor, class: 'tick' }, clock(ms)));
  // A gap of more than fifteen minutes (the PC was off) breaks the line: nothing is drawn across what was not measured.
  let d = '';
  points.forEach((p, i) => { d += `${i && p.t - points[i - 1].t <= 900000 ? 'L' : 'M'}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)} `; });
  const last = points[points.length - 1];
  const cross = svg('line', { y1: T, y2: H - B, class: 'mw-cross', visibility: 'hidden' }), dot = svg('circle', { r: 4, class: 'mw-dot', visibility: 'hidden' });
  root.append(svg('path', { d, class: 'mw-line' }), svg('circle', { cx: x(last.t), cy: y(last.v), r: 4, class: 'mw-dot' }),
    svg('text', { x: x(last.t) + 7, y: y(last.v) + 4, class: 'mw-end' }, fmt(last.v)), cross, dot);
  const at = (clientX) => { const b = root.getBoundingClientRect(), px = ((clientX - b.left) / b.width) * W;
    let best = points[0]; for (const p of points) if (Math.abs(x(p.t) - px) < Math.abs(x(best.t) - px)) best = p; return best; };
  const show = (p) => { cross.setAttribute('x1', x(p.t)); cross.setAttribute('x2', x(p.t)); cross.setAttribute('visibility', 'visible');
    dot.setAttribute('cx', x(p.t)); dot.setAttribute('cy', y(p.v)); dot.setAttribute('visibility', 'visible');
    tip.replaceChildren(h('strong', {}, clock(p.t)), h('span', {}, fmt(p.v))); tip.hidden = false; tip.style.left = `${Math.min(86, Math.max(14, (x(p.t) / W) * 100))}%`; };
  const hide = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); };
  const hit = svg('rect', { x: L, y: T, width: W - L - R, height: H - T - B, class: 'hit', tabindex: 0, 'aria-label': `${label}: now ${fmt(last.v)}` });
  let k = points.length - 1;
  hit.addEventListener('pointermove', (e) => show(at(e.clientX))); hit.addEventListener('pointerleave', hide);
  hit.addEventListener('focus', () => show(points[k])); hit.addEventListener('blur', hide);
  hit.addEventListener('keydown', (e) => { if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { k = Math.max(0, Math.min(points.length - 1, k + (e.key === 'ArrowLeft' ? -1 : 1))); show(points[k]); e.preventDefault(); } });
  root.append(hit);
  return h('div', { class: 'chart-box' }, h('div', { class: 'chart-wrap' }, root, tip));
}

// The blocks, for the page's board. s: the answer of /api/v2/models/stats; names: agent → the name people know.
export function weekBlocks(s, names = {}) {
  if (!s) return [];
  const nameOf = (a) => names[a] || a;
  const since = new Date(s.since * 1000), young = (Date.now() / 1000 - s.since) < s.days * 86400;
  const scope = young ? `Since ${since.toLocaleDateString([], { day: 'numeric', month: 'short' })}` : `Last ${s.days} days`;
  const sec = (label, title, ...kids) => h('section', { class: 'card mw', 'aria-label': label }, h('div', { class: 'mw-head' }, head(title), h('span', { class: 'when mw-scope' }, scope)), ...kids.flat().filter(Boolean));
  const out = [];

  // ── How replies went ──
  const f = s.failures, F = s.first, W = s.first_with_wait, R = s.reply;
  const parts = [[f.model_off, 'the model was off'], [f.model_busy, 'the model was busy or being tested'], [f.dropped, 'the connection dropped'], [f.loop_cut, 'thinking went in circles'], [f.cut, 'ran out of room'], [f.error, 'the model server refused']]
    .filter(([n]) => n).map(([n, why]) => `${count(n)} ${why}`);
  out.push({ id: 'week', name: 'How replies went', summary: F.n ? `First word in ${span(F.median)}, ${count(f.total)} failed` : 'No replies yet',
    node: sec('How replies went', 'How replies went', !s.requests ? none('No requests yet.') : [tiles([
      ['First word', span(F.median), F.n ? `slowest 1 in 20: ${span(F.p95)} · worst ${span(F.worst)}` : 'none yet'],
      ['With the wait in line', span(W.median), W.n ? `slowest 1 in 20: ${span(W.p95)} · worst ${span(W.worst)}` : ''],
      ['Whole reply', span(R.median), R.n ? `slowest 1 in 20: ${span(R.p95)} · worst ${span(R.worst)}` : ''],
      ['Failed', count(f.total), `of ${count(s.requests)} requests${f.stopped ? ` · ${count(f.stopped)} stopped by someone` : ''}`, s.requests ? f.total / s.requests : 0, f.total > 0]]),
    parts.length ? h('p', { class: 'when mw-why' }, parts.join(' · ')) : null]) });

  // ── Who used the model ──
  const busy = s.who.reduce((n, w) => n + w.busy_s, 0) || 1;
  const row = (name, r) => ({ name, value: r.busy_s, figure: span(r.busy_s), under: `${count(r.requests)} requests · ${count(r.prompt + r.completion)} tokens · ${Math.round((r.busy_s / busy) * 100)} %` });
  out.push({ id: 'usage', name: 'Who used the model', summary: s.agents.length ? `${nameOf(s.agents[0].agent)} most` : 'Nothing yet',
    node: sec('Who used the model', 'Who used the model', !s.who.length ? none('No replies yet.') : [
      s.agents.length ? h('h3', { class: 'mw-sub' }, 'By agent') : null, s.agents.length ? shares(s.agents.map((a) => row(nameOf(a.agent), a))) : null,
      h('h3', { class: 'mw-sub' }, 'By what asked'), shares(s.who.map((w) => row(WHO[w.who] || w.who, w)))]) });

  // ── How full each window got ──
  out.push({ id: 'context', name: 'How full each window got', summary: s.context.length ? `${s.context.reduce((n, c) => n + c.near, 0)} near the limit` : 'Nothing yet',
    node: sec('How full each window got', 'How full each window got', !s.context.length ? none('No replies yet.')
      : shares(s.context.map((c) => { const share = c.window ? c.largest / c.window : 0;
        return { name: nameOf(c.agent), value: c.window ? share : 0, hot: share >= 0.85, figure: c.window ? `${Math.round(share * 100)} %` : count(c.largest),
          under: `largest ${count(c.largest)}${c.window ? ` of ${count(c.window)}` : ''} tokens · usually ${count(c.median)} · now ${count(c.last)}${c.near ? ` · ${count(c.near)} near the limit` : ''}` }; }))) });
  const ctx = out[out.length - 1].node.querySelector('.mw-shares'); if (ctx) ctx.classList.add('mw-full');

  // ── Fixed prompt size (11 Dec; docs/model-metrics.md) ──
  const pr = s.prompt || { agents: [], need: null }, need = pr.need, k = (n) => `${Math.round(n / 1000)}k`;
  const PARTS = { tools: 'tool descriptions', rules: 'rules', skills: 'skills', memory: 'memory', persona: 'personality', other: 'other' };
  const inView = pr.agents.filter((a) => a.fixed);
  let promptNode;
  if (!inView.length || !need) promptNode = sec('Fixed prompt size', 'Fixed prompt size', none('Nothing measured yet.'));
  else {
    const rl = need.rules, t = tip('the fixed prompt',
      'Tokens sent with every request before any conversation: instructions, memory, skills and tool descriptions.',
      'Measured from the newest request that started a conversation, and split by size, so the parts are approximate.',
      `Minimum window: the largest fixed prompt, ${k(rl.turn)} for a short exchange and ${k(rl.reply)} for the reply, and never under ${k(rl.least + rl.reply)}.`,
      `Older messages are summarised once a conversation passes ${Math.round(rl.compress_at * 100)} % of its window, or ${k(rl.least)}.`);
    const parts = (a) => Object.entries(a.parts || {}).filter(([, n]) => n > 0).sort((x, y) => y[1] - x[1]).map(([p, n]) => `${count(n)} ${PARTS[p] || p}`);
    const under = (a) => [...parts(a), a.talk && a.talk.median != null ? `conversation usually ${count(a.talk.median)}` : null,
      a.room != null ? `${count(a.room)} before summarising` : null, a.mark === 'tight' ? 'tight' : null, a.mark === 'small' ? 'too small' : null,
      a.estimated ? 'estimated from its files' : !a.clean ? 'about' : null, a.short ? `speaker's short prompt ${count(a.short)}` : null].filter(Boolean).join(' · ');
    const largest = new Map();
    for (const a of inView) for (const x of (a.tools || {}).largest || []) largest.set(x.tool, Math.max(largest.get(x.tool) || 0, x.tokens));
    const top = [...largest].sort((x, y) => y[1] - x[1]).slice(0, 8);
    const names2 = inView.map((a) => nameOf(a.agent));
    const rows = Object.keys(PARTS).map((p) => [PARTS[p][0].toUpperCase() + PARTS[p].slice(1), ...inView.map((a) => count((a.parts || {})[p] || 0))]);
    rows.push(['Conversation (usual)', ...inView.map((a) => (a.talk ? count(a.talk.median) : '—'))], ['Fixed in all', ...inView.map((a) => count(a.fixed))]);
    promptNode = h('section', { class: 'card mw', 'aria-label': 'Fixed prompt size' }, h('div', { class: 'mw-head' }, h('h2', { class: 'label' }, 'Fixed prompt size ', t.btn),
      h('span', { class: 'when mw-scope' }, scope)), t.more,
      tiles([['Minimum window', `${k(need.window_min)} tokens`, `comfortable from ${k(need.window_comfortable)}`],
        ['Largest fixed prompt', count(need.fixed), need.agent ? nameOf(need.agent) : '']]),
      shares(inView.map((a) => ({ name: nameOf(a.agent), figure: count(a.fixed), value: a.context ? a.fixed / a.context : 0, hot: a.mark === 'small', under: under(a) }))),
      top.length ? h('h3', { class: 'mw-sub' }, 'Largest tool descriptions') : null,
      top.length ? shares(top.map(([name, n]) => ({ name: short(name), figure: count(n), value: n }))) : null,
      ...asTable(['Part', ...names2], rows));
  }
  out.push({ id: 'prompt', name: 'Fixed prompt size', summary: need ? `Needs a ${k(need.window_min)} window` : 'Nothing yet', node: promptNode });

  // ── When it was busy ──
  const anyWait = s.hours.some((x) => x.requests);
  out.push({ id: 'busy', name: 'When it was busy', summary: anyWait ? `Busiest at ${String([...s.hours].sort((a, b) => b.requests - a.requests)[0].hour).padStart(2, '0')}:00` : 'Nothing yet',
    node: sec('When it was busy', 'When it was busy', !anyWait ? none('No replies yet.') : [
      h('h3', { class: 'mw-sub' }, 'Requests by hour of the day'),
      bars(s.hours.map((x) => ({ x: `${String(x.hour).padStart(2, '0')}:00`, v: x.requests, tip: [`${count(x.requests)} requests`, `waited ${span(x.wait)} on average`, `longest wait ${span(x.worst)}`] })), { label: 'Requests by hour of the day' }),
      ...asTable(['Day', 'Requests', 'Waited in line', 'Average wait', 'Slowest 1 in 20'], [...s.daily].reverse().map((d) => [new Date(`${d.day}T12:00:00`).toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' }), count(d.requests), count(d.waited), span(d.wait), span(d.p95)]))]) });

  // ── Tools ──
  const t = s.tools;
  out.push({ id: 'tools', name: 'Tools', summary: t.known ? `${count(t.used)} calls, ${count(t.failed)} failed` : 'Counted from now on',
    node: sec('Tools', 'Tools', !t.known ? none('Counted from 9 December: nothing yet.') : [tiles([
      ['Steps per answer', t.per_answer == null ? '—' : String(t.per_answer), `${count(t.steps)} tool steps for ${count(t.answers)} answers`],
      ['Tool results', count(t.used), t.used ? `${count(t.failed)} reported a failure` : '', t.used ? t.failed / t.used : 0, t.failed > 0]]),
    // Each tool as a row with its share of the calls, not a table: a phone stacks a table's cells one under another.
    t.top.length ? shares(t.top.map((x) => ({ name: short(x.tool), value: x.used, figure: count(x.used), hot: x.failed > 0, under: x.failed ? `${count(x.failed)} reported a failure` : '' }))) : null]) });

  // ── Was the model there ──
  const a = s.availability, l = s.loads;
  out.push({ id: 'there', name: 'Was the model there', summary: a.up == null ? 'Nothing yet' : `${a.up} % of the time`,
    node: sec('Was the model there', 'Was the model there', a.up == null ? none('Nothing measured yet.') : tiles([
      ['There', `${a.up} %`, `of ${span(a.watched_s)} watched`, a.up / 100],
      ['Lost to games', span(a.game_s), a.game_s ? `${Math.round((a.game_s / a.watched_s) * 100)} % of the time` : 'none'],
      ['Off otherwise', span(a.off_s), a.off_s ? `${Math.round((a.off_s / a.watched_s) * 100)} % of the time` : 'none'],
      ['Loaded', `${count(l.n)} time${l.n === 1 ? '' : 's'}`, l.n ? `usually ${span(l.median_s)} · ${span(l.total_s)} in all` : 'not once']])) });

  // ── The GPU over the last day ──
  const g = s.gpu.map((p) => ({ t: p[0] * 1000, used: p[1], total: p[2], temp: p[3], watts: p[4] }));
  out.push({ id: 'gpu', name: 'GPU, last 24 hours', summary: g.length ? `${g[g.length - 1].used.toFixed(1)} GB, ${Math.round(g[g.length - 1].temp)} °C` : 'Nothing yet',
    node: h('section', { class: 'card mw', 'aria-label': 'GPU, last 24 hours' }, h('div', { class: 'mw-head' }, head('GPU, last 24 hours')),
      g.length < 2 ? none('Not measured yet: it fills in as the model PC is seen.') : h('div', { class: 'mw-multiples' },
        h('div', {}, h('h3', { class: 'mw-sub' }, 'Memory'), line(g.map((p) => ({ t: p.t, v: p.used })), { label: 'GPU memory used', fmt: (v) => `${Number(v).toFixed(v % 1 ? 1 : 0)} GB`, ceil: Math.max(...g.map((p) => p.total)) })),
        h('div', {}, h('h3', { class: 'mw-sub' }, 'Temperature'), line(g.map((p) => ({ t: p.t, v: p.temp })), { label: 'GPU temperature', fmt: (v) => `${Math.round(v)} °C` })),
        h('div', {}, h('h3', { class: 'mw-sub' }, 'Power'), line(g.map((p) => ({ t: p.t, v: p.watts })), { label: 'GPU power', fmt: (v) => `${Math.round(v)} W` })))) });
  return out;
}
