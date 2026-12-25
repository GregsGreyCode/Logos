// The Models page's "Fixed prompt size" and "Largest tool descriptions" panels (Manage; 11 Dec, docs/models-page.md), fed by GET /api/v2/models/stats
// (gateway/model_stats.py). The rest of what this file drew on 9 Dec (how replies went, who used the model, windows, busy
// hours, tools, was it there, the GPU) is the Overview's charts now (models-dash.js).
import { h } from './util.js';
import { statTile, statStrip, stackBars, rankedBars, tableView } from './charts.js';
import { panel } from './models-ui.js';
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
const PARTS = [{ key: 'tools', name: 'Tool descriptions', cls: 'cat-1' }, { key: 'rules', name: 'Rules', cls: 'cat-2' }, { key: 'skills', name: 'Skills', cls: 'cat-3' },
  { key: 'memory', name: 'Memory', cls: 'cat-4' }, { key: 'other', name: 'Personality and other', cls: 'muted' }];
const PART_WORDS = { tools: 'tool descriptions', rules: 'rules', skills: 'skills', memory: 'memory', persona: 'personality', other: 'other' };

// "Memory and brain": what each agent keeps between conversations. One bar per agent, as long as its built-in memory's
// limit (characters, sent with every request: the Memory part of the bar above), cut into the list of its brain's pages
// and its own notes; beside it how many notes, and how many pages its brain has (read only when it looks).
const KEEP_PARTS = [{ key: 'index', name: 'List of brain pages', cls: 'cat-4' }, { key: 'own', name: 'Its own notes', cls: 'cat-2' }];
export function keepsPanel(keeps, nameOf) {
  const rows = (keeps || []).map((k) => ({ name: nameOf(k.agent), whole: k.limit, segs: { index: k.index, own: k.own },
    text: `${count(k.total)} of ${count(k.limit)}`,
    note: [`${count(k.notes)} note${k.notes === 1 ? '' : 's'}`, k.pages != null ? `brain: ${count(k.pages)} page${k.pages === 1 ? '' : 's'}` : null].filter(Boolean).join(' · '),
    tag: k.free < 500 ? { text: 'full', tone: 'warn' } : null }));
  if (!rows.length) return null;
  const bars = stackBars({ label: 'Memory and brain', parts: KEEP_PARTS, rows, wholeName: 'limit', fmt: count });
  return panel({ id: 'keeps', title: 'Memory and brain', cols: 12, sub: 'characters', acts: [tableView(bars)], body: [bars.node],
    why: ['Built-in memory: sent with every request. It holds a list of the agent\'s brain pages and the notes the agent saved itself.',
      'The list never takes more than its share, which leaves room for new notes. The notes are tidied every night.',
      'Brain: the agent\'s pages, with no limit. A page is read only when the agent looks it up.'] });
}

// The panels, for Manage (13 Dec, the plan's chunk 6): "Fixed prompt size" as one stacked bar per agent, the length of its window, and
// "Largest tool descriptions" as ranked bars. s: the answer of /api/v2/models/stats; names: agent → the name people know.
export function weekBlocks(s, names = {}) {
  if (!s) return [];
  const nameOf = (a) => names[a] || a;
  const keeps = keepsPanel(s.keeps, nameOf);
  const since = new Date(s.since * 1000), young = (Date.now() / 1000 - s.since) < s.days * 86400;
  const scope = young ? `since ${since.toLocaleDateString([], { day: 'numeric', month: 'short' })}` : `last ${s.days} days`;
  const pr = s.prompt || { agents: [], need: null }, need = pr.need, k = (n) => `${Math.round(n / 1000)}k`;
  const inView = pr.agents.filter((a) => a.fixed);
  if (!inView.length || !need) return [panel({ id: 'prompt', title: 'Fixed prompt size', cols: 12, sub: scope, body: [h('p', { class: 'when mw-none' }, 'Nothing measured yet.')] }), keeps].filter(Boolean);
  const rl = need.rules;
  const why = ['Tokens sent with every request before any conversation: instructions, memory, skills and tool descriptions.',
    'Measured from the newest request that started a conversation, and split by size, so the parts are approximate.',
    `Minimum window: the largest fixed prompt, ${k(rl.turn)} for a short exchange and ${k(rl.reply)} for the reply, and never under ${k(rl.least + rl.reply)}.`,
    `Older messages are summarised once a conversation passes ${Math.round(rl.compress_at * 100)} % of its window, or ${k(rl.least)}.`];
  const rows = inView.map((a) => {
    const p = a.parts || {}, whole = a.context || a.fixed;
    const tag = a.mark === 'small' ? { text: 'too small', tone: 'bad' } : a.mark === 'tight' ? { text: 'tight', tone: 'warn' } : null;
    const note = [a.estimated ? 'estimated from its files' : !a.clean ? 'about' : null, a.short ? `speaker's short prompt ${count(a.short)}` : null].filter(Boolean).join(' · ');
    return { name: nameOf(a.agent), whole, segs: { tools: p.tools || 0, rules: p.rules || 0, skills: p.skills || 0, memory: p.memory || 0, other: (p.persona || 0) + (p.other || 0) },
      talk: a.talk && a.talk.median != null ? a.talk.median : 0, cut: a.room != null ? a.fixed + a.room : 0,
      text: `${count(a.fixed)} of ${k(whole)}`, note, tag };
  });
  const bars = stackBars({ label: 'Fixed prompt size', parts: PARTS, rows, fmt: count });
  // The table twin keeps the parts down the side and the agents across.
  const names2 = inView.map((a) => nameOf(a.agent));
  bars.tableData = () => ({ head: ['Part', ...names2], rows: [...Object.keys(PART_WORDS).map((p) => [PART_WORDS[p][0].toUpperCase() + PART_WORDS[p].slice(1), ...inView.map((a) => count((a.parts || {})[p] || 0))]),
    ['Conversation (usual)', ...inView.map((a) => (a.talk ? count(a.talk.median) : '—'))], ['Fixed in all', ...inView.map((a) => count(a.fixed))]] });
  const tiles = statStrip([statTile({ label: 'Minimum window', value: k(need.window_min), unit: 'tokens', delta: `comfortable from ${k(need.window_comfortable)}` }),
    statTile({ label: 'Largest fixed prompt', value: count(need.fixed), delta: need.agent ? nameOf(need.agent) : null })]);
  tiles.classList.add('mw-pair');
  const largest = new Map();
  for (const a of inView) for (const x of (a.tools || {}).largest || []) largest.set(x.tool, Math.max(largest.get(x.tool) || 0, x.tokens));
  const top = [...largest].sort((x, y) => y[1] - x[1]).slice(0, 8);
  const rank = rankedBars({ label: 'Largest tool descriptions', rows: top.map(([name, n]) => ({ name: short(name), value: n })), fmt: count });
  // 15 Dec (density): the tools' ranking sits in the same panel, beside the bars on a wide screen and under them otherwise, not as a card of its own.
  const tip2 = tip('Largest tool descriptions', 'Tokens each tool description adds to every request: the first to trim.');
  const toolsBlock = h('section', { class: 'mw-tools', 'aria-label': 'Largest tool descriptions', 'data-panel': 'tools' },
    h('div', { class: 'md-hh' }, h('div', { class: 'md-ht' }, h('h4', {}, 'Largest tool descriptions')), h('div', { class: 'md-acts' }, tip2.btn, ...(top.length ? [tableView(rank)] : []))), tip2.more, rank.node);
  const fixed = panel({ id: 'prompt', title: 'Fixed prompt size', cols: 12, sub: scope, why, acts: [tableView(bars)], body: [tiles, h('div', { class: 'mw-two' }, bars.node, toolsBlock)] });
  return [fixed, keeps].filter(Boolean);
}
