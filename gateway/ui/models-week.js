// The Models page's "Fixed prompt size" block (Manage; 11 Dec, docs/model-metrics.md), fed by GET /api/v2/models/stats
// (gateway/model_stats.py). The rest of what this file drew on 9 Dec (how replies went, who used the model, windows, busy
// hours, tools, was it there, the GPU) is the Overview's charts now (models-dash.js).
import { h } from './util.js';
import { tip } from './setting.js';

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

const short = (tool) => String(tool).replace(/^mcp_+/, '').replace(/__+/g, ' · ').replace(/_/g, ' ');

function tiles(rows) {
  return h('dl', { class: 'facts m-stats' }, rows.map(([k, v, under, bar, hot]) => h('div', { class: 'm-stat' }, h('dt', {}, k),
    h('dd', {}, h('span', { class: 'm-val' }, v),
      bar != null ? h('span', { class: `m-bar${hot ? ' hot' : ''}`, 'aria-hidden': 'true' }, h('i', { style: `width:${Math.round(Math.min(1, Math.max(0, bar)) * 100)}%` })) : null,
      under ? h('span', { class: 'm-sub' }, under) : null))));
}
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

// The blocks, for the page. s: the answer of /api/v2/models/stats; names: agent → the name people know.
export function weekBlocks(s, names = {}) {
  if (!s) return [];
  const nameOf = (a) => names[a] || a;
  const since = new Date(s.since * 1000), young = (Date.now() / 1000 - s.since) < s.days * 86400;
  const scope = young ? `Since ${since.toLocaleDateString([], { day: 'numeric', month: 'short' })}` : `Last ${s.days} days`;
  const head = (title) => h('h2', { class: 'label' }, title);
  const sec = (label, title, ...kids) => h('section', { class: 'card mw', 'aria-label': label }, h('div', { class: 'mw-head' }, head(title), h('span', { class: 'when mw-scope' }, scope)), ...kids.flat().filter(Boolean));
  const out = [];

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
  return out;
}
