// S6.6 Activity (30 Nov): an agent's runs, newest first, grouped by day: when each started, how long it
// took, what kind of run it was (a chat reply, a scheduled job by its name, a noticeboard check, the house speaker),
// how it ended, and how many tools it used. Times, kinds and outcomes only: never what was said, asked or looked up
// (the household admin sees every agent's, so it must never show a conversation). gateway/run_timeline.py.
// Your own runs open to the tools they used (in words) and, for a chat, its chat. Quick checks that did not need the AI (every few minutes) are counted per day.
//
// The dashboard (30 Nov: "better ways of separating, filtering and understanding activity"): for Today, 7 or
// 30 days, tiles (runs, failure rate, typical and slowest time, waiting for the AI, the AI computer
// off) each against the period before; charts (runs by day and kind, failures, the busy hours, how long
// runs take); filters (kind, outcome, job, only problems) that apply to all of it and stay in the link
// (#/agents/<name>/activity?range=7&kind=chat,job&outcome=failed&job=…&problems=1). Older days come from the
// gateway's own copy (gateway/activity_history.py), so a month opens quickly.
//
// 20 Dec ("improve the metrics"): the tiles are in three groups. Chat answers: how long a chat reply takes (the typical
// one and the slow one in ten) and how long before its first word. Runs: as before, the slowest named. The model: this
// agent's own waiting (it counted every agent's), how fast the model wrote for it, the tokens read and written and how
// full its window got (gateway/agent_use.py, `use` in the timeline's answer). With them a chart of chat answer times
// and a table of the scheduled jobs: how often each ran, failed or was missed, its usual time and its last run.
//
// What failed and why (7 Dec, gateway/failure_digest.py): a card above the list of runs (folded to one line, 9 Dec) with, for yesterday, today or
// the last 7 days, what was not done or not answered, grouped by its fixed reason and counted against the period
// before, for every agent this person may see (whoever manages Logos: all of them). A line opens the rows behind
// it: this page for that agent, filtered to that kind and reason (&why=…).
//
// Just done (7 Dec, from Settings › Quick commands, which is no longer a page): on your own agents' Activity, the last
// few quick commands done for your household, with Undo while it can be (quick-commands.js justDone). Hidden when none.
import { h, getJSON, none, loading, reveal } from './util.js';
import { agentBar } from './agents-void.js';
import { justDone } from './quick-commands.js';
import { secs, KIND } from './model-queue.js';
import { tip, foldMore } from './setting.js';
import { pager, pageOf, clampPage, dayPages } from './pager.js';

const RUNS_PAGE = 20;                    // runs to a page of the list (pager.js); a phone's is half (13 Dec)
const runsPage = () => (window.matchMedia('(max-width: 599px)').matches ? 10 : RUNS_PAGE);

// The agent at a glance (7 Dec): disk, vault, brain, routines on and off (gateway/agent_figures.py). Its own line, filled
// when it answers (the numbers can take a few seconds the first time), and kept across redraws of the page.
export function bytesWords(n) {
  if (!(n > 0)) return '0 MB';
  const units = [['GB', 1e9], ['MB', 1e6], ['kB', 1e3]];
  for (const [u, s] of units) if (n >= s) return `${(n / s).toFixed(n / s < 10 ? 1 : 0)} ${u}`;
  return `${n} B`;
}
export function glanceWords(f) {
  const parts = [];
  if (f.home_bytes != null) parts.push(`${bytesWords(f.home_bytes)} on disk`);
  if (f.vault_files != null) parts.push(`${f.vault_files.toLocaleString()} file${f.vault_files === 1 ? '' : 's'} in its vault (${bytesWords(f.vault_bytes)})`);
  if (f.brain_pages != null) parts.push(`${f.brain_pages.toLocaleString()} brain page${f.brain_pages === 1 ? '' : 's'} (${bytesWords(f.brain_bytes)})`);
  const r = f.routines || {};
  const kinds = Object.values(r);
  if (kinds.length) {
    const on = kinds.reduce((n, k) => n + (k.on || 0), 0), off = kinds.reduce((n, k) => n + (k.off || 0), 0);
    parts.push(`${on} routine${on === 1 ? '' : 's'} on${off ? `, ${off} off` : ''}`);
  }
  if (f.prompt) parts.push(`${f.prompt.fixed.toLocaleString()} tokens of fixed prompt`);
  return parts;
}
// One figure as a block (9 Dec: "reduce the Today 66 runs ... agent 319mb on disk to proper blocks for information
// instead of bare text"): the number large, what it counts under it.
const fig = (value, label, cls = '', onclick = null) => h(onclick ? 'button' : 'div', { class: `act-fig${cls ? ` ${cls}` : ''}`, ...(onclick ? { type: 'button', onclick } : {}) },
  h('strong', { class: 'act-fig-n' }, value), h('span', { class: 'act-fig-l' }, label));
function glanceFigs(f) {
  const out = [];
  if (f.home_bytes != null) out.push(fig(bytesWords(f.home_bytes), 'on disk'));
  if (f.vault_files != null) out.push(fig(f.vault_files.toLocaleString(), `file${f.vault_files === 1 ? '' : 's'} in its vault (${bytesWords(f.vault_bytes)})`));
  if (f.brain_pages != null) out.push(fig(f.brain_pages.toLocaleString(), `brain page${f.brain_pages === 1 ? '' : 's'} (${bytesWords(f.brain_bytes)})`));
  const kinds = Object.values(f.routines || {});
  if (kinds.length) {
    const on = kinds.reduce((n, k) => n + (k.on || 0), 0), off = kinds.reduce((n, k) => n + (k.off || 0), 0);
    out.push(fig(String(on), `routine${on === 1 ? '' : 's'} on${off ? `, ${off} off` : ''}`));
  }
  // What its sandbox uses of this machine now, and its restarts (20 Dec: gateway/container_stats.py).
  if (f.now) {
    const near = f.now.limit && f.now.memory >= 0.85 * f.now.limit;
    out.push(fig(bytesWords(f.now.memory), f.now.limit ? `of ${bytesWords(f.now.limit)} memory${near ? ': nearly full' : ''}` : 'of memory', near ? 'bad' : ''));
    const pct = f.now.cpu * 100;
    out.push(fig(`${pct > 0 && pct < 10 ? pct.toFixed(1) : Math.round(pct)}%`, 'of a core now'));
  }
  if (f.restarts) out.push(fig(String(f.restarts.all), `restart${f.restarts.all === 1 ? '' : 's'} in 30 days${f.restarts.crashes ? ` (${f.restarts.crashes} crash${f.restarts.crashes === 1 ? '' : 'es'})` : ''}`));
  if (f.prompt) out.push(fig(`${Math.round(f.prompt.fixed / 1000)}k`, 'tokens before every request'));
  return out;
}
export function glanceRow(name) {
  const el = h('section', { class: 'act-figs act-glance', 'aria-label': 'This agent' });
  el.hidden = true;
  const refresh = () => getJSON(`/api/v2/agents/${encodeURIComponent(name)}/figures`).then((f) => {
    const figs = glanceFigs(f || {});
    el.hidden = !figs.length;
    // The fixed prompt (11 Dec): what every request carries before any conversation, and the window that needs.
    const t = f && f.prompt ? tip('the fixed prompt', 'Sent with every request before any conversation: its instructions, memory, skills and tool descriptions.',
      `It needs a window of at least ${Number(f.prompt.window_min).toLocaleString()} tokens.`) : null;
    el.replaceChildren(h('h2', { class: 'act-figs-h' }, 'This agent', ...(t ? [' ', t.btn] : [])), ...(t ? [t.more] : []), h('div', { class: 'act-figs-row' }, ...figs));
  }).catch(() => {});
  refresh();
  return { el, refresh };
}

// Now (9 Dec, one line since 13 Dec): what this agent's own requests to the model are doing, in words. The queue as a
// picture is on Models › Live. Its own only (/api/v2/models/queue?agent=): nothing of any other agent but how many are
// ahead of it.
function nowRow(name) {
  const words = h('span', { class: 'act-now-words', role: 'status' }, 'Looking…');
  const el = h('p', { class: 'act-now', 'aria-label': 'Now' }, h('span', { class: 'act-now-dot', 'aria-hidden': 'true' }), 'Now: ', words);
  let alive = true, timer = 0;
  const say = (d) => {
    if (!d || !d.known) return 'the model’s queue could not be read just now';
    const run = (d.running || [])[0], wait = (d.waiting || [])[0];
    const n = (d.waiting || []).length;
    if (run) return `${run.phase ? run.phase.toLowerCase() : 'working'}: ${(KIND[run.who] || 'a request').toLowerCase()}, ${secs(run.seconds || 0)}${n ? ` · ${n} waiting` : ''}`;
    if (wait) return `waiting for the model${d.ahead ? `, ${d.ahead} ahead` : ''}: ${(KIND[wait.who] || 'a request').toLowerCase()}, ${secs(wait.seconds || 0)}`;
    return d.off ? 'the AI computer is off' : 'idle';
  };
  async function look() {
    if (!alive) return;
    if (document.visibilityState === 'visible' && el.isConnected) {
      const d = await getJSON(`/api/v2/models/queue?agent=${encodeURIComponent(name)}`).catch(() => null);
      if (!alive) return;
      const text = say(d);
      if (words.textContent !== text) words.textContent = text;
      el.classList.toggle('busy', !!(d && ((d.running || []).length || (d.waiting || []).length)));
    }
    timer = setTimeout(look, 2500);
  }
  timer = setTimeout(look, 300);
  return { el, stop: () => { alive = false; clearTimeout(timer); } };
}

// The one set of words for how a run ended.
export const OUTCOMES = {
  done: { word: 'Done', cls: 'good' },
  failed: { word: 'Failed', cls: 'bad' },
  queued: { word: 'Queued', cls: 'wait' },
  stopped: { word: 'Stopped', cls: '' },
  missed: { word: 'Missed', cls: 'wait' },
  working: { word: 'Working…', cls: 'good' },
  skipped: { word: 'Not answered', cls: '' },   // a request nobody was meant to answer, or was allowed to: not a failure
};
const WHY = { ai_off: 'the AI computer was off', ai_testing: 'the model was being tested', ai_busy: 'the model was busy', no_reply: 'no answer came',
  loop: 'went round in circles, so it was stopped', cap: 'ran out of steps before it finished' };
const QUEUED_WHY = { ai_testing: 'runs when the model test is done', ai_busy: 'runs when the model is free', no_reply: 'tried once more when the model is free' };
// Kinds of run, in the charts' fixed colour order (a kind keeps its colour whatever is filtered).
const KINDS = [
  { key: 'chat', word: 'Chats', cls: 'k1' },
  { key: 'job', word: 'Scheduled jobs', cls: 'k2' },
  { key: 'noticeboard', word: 'Noticeboard', cls: 'k3' },
  { key: 'voice', word: 'House speaker', cls: 'k4' },
  { key: 'other', word: 'Asked by Logos', cls: 'k5' },
];
const RANGES = [{ days: 1, word: 'Today' }, { days: 7, word: '7 days' }, { days: 30, word: '30 days' }];
const PROBLEMS = new Set(['failed', 'missed', 'queued']);
const BEFORE = { 1: 'yesterday', 7: 'the 7 days before', 30: 'the 30 days before' };

export const took = (s) => (!s ? '' : s < 60 ? `${s} s` : s < 3600 ? `${Math.round(s / 60)} min`
  : `${Math.floor(s / 3600)} h${Math.round((s % 3600) / 60) ? ` ${Math.round((s % 3600) / 60)} min` : ''}`);
const tools = (n) => (n ? `${n} tool${n === 1 ? '' : 's'}` : '');
const plural = (n, one, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const keyOf = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const dayKey = (ts) => keyOf(new Date(ts * 1000));
const fromKey = (key) => { const [y, m, d] = key.split('-').map(Number); return new Date(y, m - 1, d); };
const shortDay = (key) => fromKey(key).toLocaleDateString([], { day: 'numeric', month: 'short' });
const hourWord = (hr) => new Date(2026, 0, 1, hr).toLocaleTimeString([], { hour: 'numeric' });
function dayName(key) {
  const ago = Math.round((new Date(new Date().toDateString()) - fromKey(key)) / 86400000);
  return ago === 0 ? 'Today' : ago === 1 ? 'Yesterday' : fromKey(key).toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'short' });
}
// The days from `since` (a time) for `n` days, as keys.
function daysFrom(since, n) {
  const out = [], d = new Date(since * 1000);
  for (let i = 0; i < n; i += 1) { out.push(keyOf(d)); d.setDate(d.getDate() + 1); }
  return out;
}
const median = (xs) => { if (!xs.length) return 0; const s = [...xs].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : Math.round((s[m - 1] + s[m]) / 2); };

// ── the filters, kept in the link ─────────────────────────────────────────────

function readState() {
  const q = new URLSearchParams(location.hash.split('?')[1] || '');
  const range = RANGES.some((r) => String(r.days) === q.get('range')) ? Number(q.get('range')) : 7;
  const list = (k, ok) => new Set((q.get(k) || '').split(',').filter((x) => ok.includes(x)));
  return { range, kinds: list('kind', KINDS.map((k) => k.key)), outcomes: list('outcome', Object.keys(OUTCOMES)),
    job: q.get('job') || '', problems: q.get('problems') === '1', all: q.get('all') === '1',
    why: /^[a-z_]{1,24}$/.test(q.get('why') || '') ? q.get('why') : '' };   // one reason: what a digest line opens
}
function writeState(name, s) {
  const q = new URLSearchParams();
  if (s.range !== 7) q.set('range', s.range);
  if (s.kinds.size) q.set('kind', [...s.kinds].join(','));
  if (s.outcomes.size) q.set('outcome', [...s.outcomes].join(','));
  if (s.job) q.set('job', s.job);
  if (s.problems) q.set('problems', '1');
  if (s.why) q.set('why', s.why);
  if (s.all) q.set('all', '1');
  const want = `#/agents/${name}/activity${q.toString() ? `?${q}` : ''}`;
  if (location.hash !== want) history.replaceState(null, '', want);
}
const filtered = (s) => s.kinds.size || s.outcomes.size || s.job || s.problems || s.why;
const keep = (s) => (r) => (!s.kinds.size || s.kinds.has(r.kind)) && (!s.outcomes.size || s.outcomes.has(r.outcome))
  && (!s.job || r.label === s.job) && (!s.problems || PROBLEMS.has(r.outcome)) && (!s.why || r.why === s.why);

// ── a run in the list ─────────────────────────────────────────────────────────

// A row opens (tap or click) when there is more to it: which tools it used, in words, on your own runs (30 Nov:
// the count in the row, the names when opened; never what they were asked), and its chat when it is yours.
// A request at the house speaker, or a chat message Logos answered itself (6 Dec, gateway/request_record.py), says
// what handled it ("Done by Logos (quick command)", "Answered by Home", "Not answered: the AI computer was busy
// with a game") and opens to its stages in order: fixed words from the gateway, never what was said.
const opened = new Set();                  // rows left open across the minute's refresh
function runRow(r) {
  const o = OUTCOMES[r.outcome] || OUTCOMES.failed;
  const why = r.detail ? '' : r.outcome === 'queued' ? QUEUED_WHY[r.why] || 'runs when the AI computer is back' : r.outcome === 'failed' ? WHY[r.why] || '' : '';
  const meta = [r.detail, took(r.seconds), tools(r.tools), why].filter(Boolean).join(' · ');
  const words = `${hhmm(r.start)} ${r.label}: ${o.word}${meta ? `, ${meta}` : ''}`;
  const cells = [h('span', { class: 'run-time' }, hhmm(r.start)),
    h('span', { class: 'run-what' }, h('span', { class: 'run-label' }, r.label), meta ? h('span', { class: 'run-meta' }, meta) : null),
    r.outcome === 'done' ? null : h('span', { class: `run-outcome run-flag ${o.cls}` }, o.word)];     // only problems get a word
  const used = (r.used || []).length ? h('p', { class: 'run-used' }, `Used: ${r.used.join(', ')}`) : null;
  const stages = (r.steps || []).length ? h('ol', { class: 'run-steps', 'aria-label': 'What happened, in order' }, r.steps.map((line) => h('li', {}, line))) : null;
  if (!used && !r.open && !stages) return h('div', { class: `run-item kind-${r.kind}`, role: 'listitem' }, h('div', { class: 'run-row', 'aria-label': words }, ...cells));
  const key = `${r.start} ${r.label}`;
  const more = h('div', { class: 'run-more', hidden: !opened.has(key) },
    stages,
    used || (r.tools || stages ? null : h('p', { class: 'run-used' }, 'No tools used.')),
    r.open ? h('a', { class: 'run-open', href: r.open }, 'Open the chat ›') : null);
  const btn = h('button', { type: 'button', class: 'run-row opens', 'aria-expanded': String(opened.has(key)), 'aria-label': words }, ...cells);
  btn.addEventListener('click', () => {
    const open = more.hidden;
    more.hidden = !open; btn.setAttribute('aria-expanded', String(open));
    if (open) opened.add(key); else opened.delete(key);
  });
  return h('div', { class: `run-item kind-${r.kind}`, role: 'listitem' }, btn, more);
}

// ── charts: hand-drawn SVG, like the Models screen's ─────────────────────────

const NS = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs = {}, ...kids) => {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) el.setAttribute(k, v);
  el.append(...kids.flat().filter((k) => k != null));
  return el;
};
// Drawn narrower on a phone, so the axis words stay readable when the chart is scaled to the screen.
const chartWidth = () => (window.matchMedia('(max-width: 599px)').matches ? 340 : 520);
function axis(max) {
  if (max <= 0) return { top: 4, ticks: [0, 2, 4] };
  const raw = max / 4, pow = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max(1, Math.ceil([1, 2, 2.5, 5, 10].map((m) => m * pow).find((s) => s >= raw)));
  const ticks = [];
  for (let v = 0; v < max + step && ticks.length < 6; v += step) ticks.push(v);
  return { top: ticks[ticks.length - 1], ticks };
}
// A rounded data end, square at the baseline.
const barPath = (x, yb, w, height, r) => `M${x},${yb} V${yb - height + r} Q${x},${yb - height} ${x + r},${yb - height} H${x + w - r} Q${x + w},${yb - height} ${x + w},${yb - height + r} V${yb} Z`;
function tipAt(tip, x, W, lines) {
  tip.replaceChildren(...lines);
  tip.hidden = false;
  tip.style.left = `${Math.min(85, Math.max(15, (x / W) * 100))}%`;
}
// A table with the same numbers, for anyone who would rather read them (and when colour is not enough).
function tableView(head, rows) {
  return h('details', { class: 'act-table' }, h('summary', {}, 'Show as a table'),
    h('div', { class: 'act-table-scroll' }, h('table', {},
      h('thead', {}, h('tr', {}, head.map((c, i) => h('th', { class: i ? 'num' : null, scope: 'col' }, c)))),
      h('tbody', {}, rows.map((r) => h('tr', {}, r.map((c, i) => (i ? h('td', { class: 'num' }, c) : h('th', { scope: 'row' }, c)))))))));
}
function chartCard(title, note, body, table) {
  return h('section', { class: 'card act-chart', 'aria-label': title }, h('h2', {}, title), note ? h('p', { class: 'when' }, note) : null, body, table);
}

// Columns, one per slot (a day, or an hour today); more than one series stacks.
// An axis of seconds: steps a clock would use (10 s, 1 min, 5 min), at most five of them.
function timeAxis(max) {
  const step = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400].find((x) => max / x <= 4 && (max <= 60 || x >= 60)) || 28800;      // past a minute, whole minutes
  const ticks = [];
  for (let v = 0; v < Math.max(max, 1) + step && ticks.length < 6; v += step) ticks.push(v);
  return { top: ticks[ticks.length - 1], ticks };
}
const tickTime = (v) => (!v ? '0' : v < 60 ? `${v} s` : v < 3600 ? `${v / 60} min` : `${v / 3600} h`);
function columns(slots, series, { label, every = 1, fmt = (n) => n.toLocaleString(), time = false }) {
  const W = chartWidth(), H = 200, L = 34, R = 8, T = 10, B = 24;
  const totals = slots.map((s) => series.reduce((n, x) => n + (s.v[x.key] || 0), 0));
  const { top, ticks } = (time ? timeAxis : axis)(Math.max(0, ...totals));
  const slot = (W - L - R) / slots.length, bar = Math.min(24, Math.max(3, slot - 3));
  const step = Math.max(every, Math.ceil(46 / slot));
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const tip = h('div', { class: 'chart-tip', role: 'status', hidden: true });
  const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': label, class: 'chart act-svg' }, svg('title', {}, label));
  for (const t of ticks) {
    root.append(svg('line', { x1: L, x2: W - R, y1: y(t), y2: y(t), class: t === 0 ? 'axis' : 'grid' }),
      svg('text', { x: L - 6, y: y(t) + 4, 'text-anchor': 'end', class: 'tick' }, time ? tickTime(t) : fmt(t)));
  }
  slots.forEach((s, i) => {
    const cx = L + slot * i + slot / 2;
    if (i % step === 0) {                         // as many words as fit side by side, none cut at the edge
      root.append(svg('text', { x: Math.min(W - R - 20, Math.max(L + 20, cx)), y: H - 7, 'text-anchor': 'middle', class: 'tick' }, s.tick));
    }
    let base = 0;
    const present = series.filter((x) => (s.v[x.key] || 0) > 0);
    present.forEach((x, n) => {
      const v = s.v[x.key], gap = n > 0 ? 2 : 0;
      const height = Math.max(1, y(base) - y(base + v) - gap), r = n === present.length - 1 ? Math.min(4, height, bar / 2) : 0;
      root.append(svg('path', { class: `mark ${x.cls}`, d: barPath(cx - bar / 2, y(base) - gap, bar, height, r) }));
      base += v;
    });
    const words = `${s.name}: ${series.length > 1 ? series.map((x) => `${x.label} ${fmt(s.v[x.key] || 0)}`).join(', ') : `${fmt(s.v[series[0].key] || 0)}`}`;
    const hit = svg('rect', { x: L + slot * i, y: T, width: slot, height: H - T - B, class: 'hit', tabindex: 0, 'aria-label': words });
    const show = () => tipAt(tip, cx, W, [h('strong', {}, s.name),
      ...series.map((x) => h('span', {}, series.length > 1 ? h('i', { class: `swatch ${x.cls}` }) : null, `${series.length > 1 ? `${x.label}: ` : ''}${fmt(s.v[x.key] || 0)}`))]);
    const hide = () => { tip.hidden = true; };
    hit.addEventListener('pointerenter', show); hit.addEventListener('pointerleave', hide);
    hit.addEventListener('focus', show); hit.addEventListener('blur', hide);
    root.append(hit);
  });
  const legend = series.length > 1 ? h('div', { class: 'legend' }, series.map((x) => h('span', {}, h('i', { class: `swatch ${x.cls}` }), x.label))) : null;
  return h('div', { class: 'chart-box' }, legend, h('div', { class: 'chart-wrap' }, root, tip));
}

// When in the week the agent is busy: weekday by hour, darker is busier.
function heatmap(runs) {
  const grid = Array.from({ length: 7 }, () => Array(24).fill(0));
  for (const r of runs) { const d = new Date(r.start * 1000); grid[(d.getDay() + 6) % 7][d.getHours()] += 1; }
  const max = Math.max(0, ...grid.flat());
  const W = chartWidth(), L = 36, T = 4, B = 20, cell = (W - L - 4) / 24, ch = 16, H = T + 7 * (ch + 2) + B;
  const days = Array.from({ length: 7 }, (_, i) => new Date(2026, 0, 5 + i).toLocaleDateString([], { weekday: 'short' }));
  const step = (n) => (!n ? 0 : Math.min(5, 1 + Math.floor((n / max) * 4.999)));
  const busiest = grid.flatMap((row, d) => row.map((n, hr) => ({ n, d, hr }))).sort((a, b) => b.n - a.n).filter((c) => c.n).slice(0, 3);
  const label = busiest.length ? `Busiest times: ${busiest.map((c) => `${days[c.d]} ${hourWord(c.hr)} (${c.n})`).join(', ')}` : 'No runs in these days';
  const tip = h('div', { class: 'chart-tip', role: 'status', hidden: true });
  const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': label, class: 'chart act-svg act-heat' }, svg('title', {}, label));
  grid.forEach((row, d) => {
    const yy = T + d * (ch + 2);
    root.append(svg('text', { x: L - 6, y: yy + ch - 4, 'text-anchor': 'end', class: 'tick' }, days[d]));
    row.forEach((n, hr) => {
      const x = L + hr * cell;
      const c = svg('rect', { x: x + 1, y: yy, width: cell - 2, height: ch, rx: 3, class: `heat h${step(n)}` });
      c.addEventListener('pointerenter', () => tipAt(tip, x + cell / 2, W, [h('strong', {}, `${days[d]} ${hourWord(hr)}`), h('span', {}, plural(n, 'run'))]));
      c.addEventListener('pointerleave', () => { tip.hidden = true; });
      root.append(c);
    });
  });
  for (const hr of [0, 6, 12, 18]) root.append(svg('text', { x: L + hr * cell + 1, y: H - 5, class: 'tick' }, hourWord(hr)));
  const scale = h('div', { class: 'legend act-scale', 'aria-hidden': 'true' }, h('span', {}, 'Fewer'),
    ...[1, 2, 3, 4, 5].map((n) => h('i', { class: `swatch heat-swatch h${n}` })), h('span', {}, 'More'));
  const byHour = Array.from({ length: 24 }, (_, hr) => [hourWord(hr), grid.reduce((n, row) => n + row[hr], 0)]).filter((r) => r[1]);
  return [h('div', { class: 'chart-box' }, h('div', { class: 'chart-wrap' }, root, tip), scale), tableView(['Hour', 'Runs'], byHour)];
}

// How long runs take: the typical (median) time of each kind of work, slowest first; the longest in the table.
function durations(runs) {
  const by = new Map();
  for (const r of runs) if (r.seconds != null) { if (!by.has(r.label)) by.set(r.label, []); by.get(r.label).push(r.seconds); }
  const rows = [...by].map(([label, xs]) => ({ label, typ: median(xs), max: Math.max(...xs), n: xs.length })).sort((a, b) => b.typ - a.typ).slice(0, 6);
  if (!rows.length) return [none('No finished runs to time.')];
  const max = Math.max(1, ...rows.map((r) => r.typ));
  const list = h('div', { class: 'act-bars', role: 'list' }, rows.map((r) => h('div', { class: 'act-bar-row', role: 'listitem',
    'aria-label': `${r.label}: typically ${took(r.typ) || '0 s'}, longest ${took(r.max) || '0 s'}, ${plural(r.n, 'run')}` },
  h('span', { class: 'act-bar-label' }, r.label),
  h('span', { class: 'act-bar-track' }, h('span', { class: 'act-bar-fill', style: `width:${Math.max(1, (r.typ / max) * 100)}%` }),
    h('span', { class: 'act-bar-value' }, took(r.typ) || '0 s')))));
  return [list, tableView(['Work', 'Typical', 'Longest', 'Runs'], rows.map((r) => [r.label, took(r.typ) || '0 s', took(r.max) || '0 s', r.n]))];
}

// ── the tiles ─────────────────────────────────────────────────────────────────

// "▲ 3 vs yesterday": the arrow says which way, the colour whether that is good (never colour alone).
function trend(now, then, { good = 0, fmt = (n) => n.toLocaleString(), period }) {
  if (then == null) return null;
  const diff = now - then;
  if (!diff) return h('span', { class: 'act-trend' }, `Same as ${period}`);
  const cls = !good ? '' : (diff > 0) === (good > 0) ? 'up-good' : 'up-bad';
  return h('span', { class: `act-trend ${cls}` }, `${diff > 0 ? '▲' : '▼'} ${fmt(Math.abs(diff))} vs ${period}`);
}
function tile(label, value, sub, delta, cls = '') {
  return h('div', { class: `card act-tile ${cls}`, role: 'group', 'aria-label': label },
    h('span', { class: 'act-tile-label' }, label), h('span', { class: 'act-tile-value' }, value),
    sub ? h('span', { class: 'act-tile-sub' }, sub) : null, delta);
}
const isBad = (r) => r.outcome === 'failed' || r.outcome === 'missed';
// The slow one in ten: nine in ten take less (nearest rank).
const ninth = (xs) => { if (!xs.length) return 0; const v = [...xs].sort((a, b) => a - b); return v[Math.min(v.length - 1, Math.ceil(0.9 * v.length) - 1)]; };
// A chat reply's time counts once it is answered: one that failed, was queued or is still being written says nothing of it.
const chatTimes = (runs) => runs.filter((r) => r.kind === 'chat' && r.outcome === 'done' && r.seconds != null).map((r) => r.seconds);
function sums(runs) {
  const timed = runs.filter((r) => r.seconds != null);
  const failed = runs.filter(isBad).length;
  const slowest = timed.reduce((m, r) => (!m || r.seconds > m.seconds ? r : m), null);
  const chats = chatTimes(runs);
  return { n: runs.length, failed, rate: runs.length ? Math.round((failed / runs.length) * 100) : 0, typ: median(timed.map((r) => r.seconds)),
    slow: slowest ? slowest.seconds : 0, slowest, tools: runs.reduce((n, r) => n + (r.tools || 0), 0),
    chats: chats.length, chatTyp: median(chats), chatSlow: ninth(chats) };
}
function sumDays(map, keys, f) { return keys.reduce((n, k) => n + (map[k] ? f(map[k]) : 0), 0); }
// 1,234,567 tokens as "1.2M", 34,500 as "35k": a tile has room for a short number.
export const shortCount = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(n < 1e7 ? 1 : 0)}M` : n >= 1e4 ? `${Math.round(n / 1e3)}k` : n >= 1e3 ? `${(n / 1e3).toFixed(1)}k` : String(Math.round(n)));
const secsWord = (v) => (v == null ? '—' : v < 10 ? `${Math.round(v * 10) / 10} s` : took(Math.round(v)));
const group = (name, tiles) => {
  const shown = tiles.filter(Boolean);
  return shown.length ? h('section', { class: 'act-group', 'aria-label': name }, h('h3', { class: 'act-group-h' }, name), h('div', { class: 'act-tile-row' }, shown)) : null;
};

function tiles(d, now, then, keys, prevKeys, period) {
  const model = d.model || {};
  const wait = (ks) => { const s = sumDays(model, ks, (x) => x.wait_s || 0), n = sumDays(model, ks, (x) => x.served || 0); return n ? Math.round(s / n) : 0; };
  const longest = keys.reduce((m, k) => Math.max(m, (model[k] || {}).wait_max || 0), 0);
  const off = (ks) => Math.round(sumDays(model, ks, (x) => x.off_min || 0));
  const known = (ks) => ks.some((k) => model[k]);
  const mins = (m) => took(m * 60) || '0 min';
  // This agent's own requests to the model (gateway/agent_use.py); `was` only when the records reach back that far.
  const use = d.use && d.use.now && d.use.now.requests ? d.use.now : null, was = use && d.use.before && d.use.before.requests ? d.use.before : null;
  const vs = (key, good, fmt) => (use && was && use[key] != null && was[key] != null ? trend(use[key], was[key], { good, fmt, period }) : null);
  const both = now.n && then.n;
  const slowest = now.slowest ? `${now.slowest.label} · ${dayKey(now.slowest.start) === dayKey(Date.now() / 1000) ? '' : `${shortDay(dayKey(now.slowest.start))}, `}${hhmm(now.slowest.start)}` : null;
  return h('div', { class: 'act-tiles' },
    group('Chat answers', now.chats || (use && use.first_p50 != null) ? [
      now.chats ? tile('Typical answer', took(now.chatTyp) || '0 s', 'half the answers take less',
        then.chats ? trend(now.chatTyp, then.chatTyp, { good: -1, fmt: (n) => took(n), period }) : null) : null,
      now.chats ? tile('Slow answer', took(now.chatSlow) || '0 s', 'one in ten takes longer',
        then.chats ? trend(now.chatSlow, then.chatSlow, { good: -1, fmt: (n) => took(n), period }) : null) : null,
      use && use.first_p50 != null ? tile('First word', secsWord(use.first_p50), use.first_p90 != null ? `one in ten after ${secsWord(use.first_p90)}` : null,
        vs('first_p50', -1, secsWord)) : null] : []),
    group('Runs', [
      tile('Runs', now.n.toLocaleString(), null, trend(now.n, then.n, { period })),
      tile('Failure rate', now.n ? `${now.rate}%` : '—', now.n ? `${now.failed.toLocaleString()} of ${now.n.toLocaleString()} runs failed or missed` : null,
        both ? trend(now.rate, then.rate, { good: -1, fmt: (n) => `${n}%`, period }) : null, now.rate >= 10 ? 'bad' : ''),
      tile('Typical time', took(now.typ) || '—', 'half the runs take less', both ? trend(now.typ, then.typ, { good: -1, fmt: (n) => took(n), period }) : null),
      tile('Slowest run', now.n ? took(now.slow) || '0 s' : '—', slowest, both ? trend(now.slow, then.slow, { good: -1, fmt: (n) => took(n), period }) : null)]),
    group('The model', [
      // This agent's own waiting where it is kept; else the household's, said so.
      use && use.wait != null
        ? tile('Waiting for the AI', use.wait >= 0.5 ? secsWord(use.wait) : 'No wait', use.wait_max >= 0.5 ? `longest ${secsWord(use.wait_max)}` : null, vs('wait', -1, secsWord))
        : tile('Waiting for the AI', known(keys) ? (wait(keys) ? `${took(wait(keys))}` : 'No wait') : '—',
          known(keys) ? `${longest ? `longest ${took(Math.round(longest))} · ` : ''}all agents` : 'not measured yet',
          known(keys) && known(prevKeys) ? trend(wait(keys), wait(prevKeys), { good: -1, fmt: (n) => took(n) || '0 s', period }) : null),
      use && use.tps != null ? tile('Writing speed', `${use.tps < 10 ? use.tps : Math.round(use.tps)}`, 'tokens a second', vs('tps', 1, (n) => `${Math.round(n * 10) / 10}`)) : null,
      use ? tile('Tokens written', shortCount(use.tok_out), `${shortCount(use.tok_in)} read · ${use.requests.toLocaleString()} ${use.requests === 1 ? 'request' : 'requests'}`,
        vs('tok_out', 0, shortCount)) : null,
      use && use.fill_max != null ? tile('Fullest window', `${use.fill_max}%`,
        `typically ${use.fill_p50}% of ${shortCount(d.use.window)} tokens`, null, use.fill_max >= 85 ? 'bad' : '') : null,
      tile('AI computer off', known(keys) ? (off(keys) ? mins(off(keys)) : 'Never') : '—', known(keys) ? 'the whole household' : 'not measured yet',
        known(keys) && known(prevKeys) ? trend(off(keys), off(prevKeys), { good: -1, fmt: mins, period }) : null, off(keys) ? 'bad' : '')]));
}

// Each scheduled job in the range: how often it ran, failed or was missed, its usual time and its last run, the ones with
// trouble first. A job's name filters the page to it.
function jobsCard(runs, s, change) {
  const by = new Map();
  for (const r of runs) if (r.kind === 'job') { if (!by.has(r.label)) by.set(r.label, []); by.get(r.label).push(r); }
  if (!by.size) return null;
  const rows = [...by].map(([label, xs]) => {
    const last = xs.reduce((m, r) => (r.start > m.start ? r : m));
    return { label, n: xs.length, bad: xs.filter(isBad).length, typ: median(xs.filter((r) => r.seconds != null && r.outcome === 'done').map((r) => r.seconds)), last };
  }).sort((a, b) => b.bad - a.bad || b.n - a.n || a.label.localeCompare(b.label));
  const lastWords = (r) => `${dayKey(r.start) === dayKey(Date.now() / 1000) ? hhmm(r.start) : shortDay(dayKey(r.start))}${r.outcome === 'done' ? '' : ` · ${(OUTCOMES[r.outcome] || OUTCOMES.done).word}`}`;
  // A line each, not a table: a phone has no room for five columns.
  return h('section', { class: 'card act-chart act-jobs', 'aria-label': 'Scheduled jobs' }, h('h2', {}, 'Scheduled jobs'),
    h('div', { class: 'act-job-list', role: 'list' }, rows.map((r) => h('div', { class: 'act-job-row', role: 'listitem' },
      h('button', { type: 'button', class: 'linkish act-job-pick', 'aria-pressed': String(s.job === r.label),
        onclick: () => { s.job = s.job === r.label ? '' : r.label; change(); } }, r.label),
      h('span', { class: 'act-job-facts' }, plural(r.n, 'run'), ' · ',
        h('span', { class: r.bad ? 'act-bad' : null }, r.bad ? `${r.bad.toLocaleString()} failed or missed` : 'none failed'),
        r.typ ? ` · typically ${took(r.typ)}` : '', ' · last ', h('span', { class: isBad(r.last) ? 'act-bad' : null }, lastWords(r.last)))))));
}

// ── the page ──────────────────────────────────────────────────────────────────

function chip(word, on, onclick, swatch = null) {
  return h('button', { type: 'button', class: `act-chip${on ? ' on' : ''}`, 'aria-pressed': String(on), onclick },
    swatch ? h('i', { class: `swatch ${swatch}`, 'aria-hidden': 'true' }) : null, word);
}

function filterBar(s, jobs, change) {
  const toggle = (set, k) => () => { if (set.has(k)) set.delete(k); else set.add(k); change(); };
  const range = h('div', { class: 'act-range', role: 'group', 'aria-label': 'How far back' },
    RANGES.map((r) => h('button', { type: 'button', class: `act-seg${s.range === r.days ? ' on' : ''}`, 'aria-pressed': String(s.range === r.days),
      onclick: () => { s.range = r.days; change(); } }, r.word)));
  const job = jobs.length ? h('label', { class: 'act-job' }, h('span', { class: 'visually-hidden' }, 'Scheduled job'),
    h('select', { onchange: (e) => { s.job = e.target.value; change(); } },
      h('option', { value: '' }, 'Every job and chat'),
      [...new Set([...jobs, ...(s.job ? [s.job] : [])])].sort().map((j) => h('option', { value: j, selected: s.job === j }, j)))) : null;
  // The kind and outcome chips fold behind one Filters button on every width (13 Dec); the fold stays as it was across redraws.
  const on = s.kinds.size + s.outcomes.size + (s.problems ? 1 : 0) + (s.why ? 1 : 0);
  const fold = h('button', { type: 'button', class: 'chip-pill act-fold', 'aria-expanded': String(filtersOpen),
    onclick: () => { filtersOpen = !filtersOpen; more.classList.toggle('open', filtersOpen); fold.setAttribute('aria-expanded', String(filtersOpen)); } },
    on ? `Filters · ${on}` : 'Filters');
  const more = h('div', { class: `act-filter-more${filtersOpen ? ' open' : ''}` },
    h('div', { class: 'act-filter-row', role: 'group', 'aria-label': 'Kinds of run' },
      KINDS.map((k) => chip(k.word, s.kinds.has(k.key), toggle(s.kinds, k.key), k.cls))),
    h('div', { class: 'act-filter-row', role: 'group', 'aria-label': 'How runs ended' },
      chip('Only problems', s.problems, () => { s.problems = !s.problems; change(); }),
      s.why ? chip('One reason only', true, () => { s.why = ''; change(); }) : null,
      ['done', 'failed', 'queued', 'stopped', 'missed'].map((o) => chip(OUTCOMES[o].word, s.outcomes.has(o), toggle(s.outcomes, o))),
      filtered(s) ? h('button', { type: 'button', class: 'linkish act-clear', onclick: () => {
        s.kinds.clear(); s.outcomes.clear(); s.job = ''; s.problems = false; s.why = ''; change();
      } }, 'Clear filters') : null));
  return h('div', { class: 'act-filters' }, h('div', { class: 'act-filter-row' }, range, job, fold), more);
}
let filtersOpen = false;
const MORE_KEY = 'logos.activity.more';

function dashboard(d, s, change) {
  const pass = keep(s);
  const runs = (d.runs || []).filter(pass);
  const before = (d.before || []).map(([start, seconds, kind, outcome, tools, label]) => ({ start, seconds, kind, outcome, tools, label })).filter(pass);
  const keys = daysFrom(d.since, s.range), prevKeys = daysFrom(d.since - s.range * 86400, s.range);
  const period = BEFORE[s.range];
  const kinds = KINDS.filter((k) => (!s.kinds.size || s.kinds.has(k.key)) && (d.runs || []).some((r) => r.kind === k.key));
  const series = (kinds.length ? kinds : [KINDS[0]]).map((k) => ({ key: k.key, label: k.word, cls: k.cls }));
  const today = s.range === 1;
  const slots = today
    ? Array.from({ length: 24 }, (_, hr) => ({ name: hourWord(hr), tick: hourWord(hr), v: {}, f: 0, hr }))
    : keys.map((k) => ({ name: shortDay(k), tick: shortDay(k), v: {}, f: 0, k }));
  const at = new Map(slots.map((sl, i) => [today ? sl.hr : sl.k, i]));
  for (const r of runs) {
    const sl = slots[at.get(today ? new Date(r.start * 1000).getHours() : dayKey(r.start))];
    if (!sl) continue;
    sl.v[r.kind] = (sl.v[r.kind] || 0) + 1;
    if (r.outcome === 'failed' || r.outcome === 'missed') sl.f += 1;
  }
  const every = today ? 6 : s.range === 7 ? 1 : 7;
  const what = today ? 'hour' : 'day';
  // The one chart open (13 Dec): runs by day, the ones that failed or were missed in red on the same bars.
  const both = slots.map((sl) => { const n = Object.values(sl.v).reduce((x, y) => x + y, 0); return { ...sl, v: { ok: n - sl.f, f: sl.f } }; });
  const SERIES = [{ key: 'ok', label: 'Done', cls: 'k1' }, { key: 'f', label: 'Failed or missed', cls: 'bad' }];
  const main = chartCard(`Runs by ${what}`, null,
    columns(both, SERIES, { label: `Runs by ${what}; failed or missed in red`, every }),
    tableView([today ? 'Hour' : 'Day', 'Done', 'Failed or missed'], both.filter((sl) => sl.v.ok || sl.v.f).map((sl) => [sl.name, sl.v.ok, sl.v.f])));
  const byKind = chartCard(`Runs by ${what} and kind`, null,
    columns(slots, series, { label: `Runs by ${what}, by kind`, every }),
    tableView([today ? 'Hour' : 'Day', ...series.map((x) => x.label)], slots.filter((sl) => series.some((x) => sl.v[x.key]))
      .map((sl) => [sl.name, ...series.map((x) => sl.v[x.key] || 0)])));
  // How long chat answers took, by day (or hour): the typical one of each.
  const chatBy = new Map();
  for (const r of runs) {
    if (r.kind !== 'chat' || r.outcome !== 'done' || r.seconds == null) continue;
    const i = at.get(today ? new Date(r.start * 1000).getHours() : dayKey(r.start));
    if (i == null) continue;
    if (!chatBy.has(i)) chatBy.set(i, []);
    chatBy.get(i).push(r.seconds);
  }
  const chatSlots = slots.map((sl, i) => ({ ...sl, v: { t: chatBy.has(i) ? Math.max(1, median(chatBy.get(i))) : 0 }, n: (chatBy.get(i) || []).length }));
  const chatChart = chatBy.size ? chartCard(`Chat answers by ${what}`, 'The typical time to answer.',
    columns(chatSlots, [{ key: 't', label: 'Typical answer', cls: 'k1' }], { label: `Typical chat answer time by ${what}`, every, time: true, fmt: (n) => took(n) || '0 s' }),
    tableView([today ? 'Hour' : 'Day', 'Typical', 'Answers'], chatSlots.filter((sl) => sl.n).map((sl) => [sl.name, took(sl.v.t), sl.n]))) : null;
  const extra = [chatChart, jobsCard(runs, s, change), byKind,
    today ? null : chartCard('Busy hours', 'When runs started, by weekday and hour.', ...heatmap(runs)),
    chartCard('How long runs take', 'Typical time for each kind of work, slowest first.', ...durations(runs))];
  return { runs, tiles: tiles(d, sums(runs), sums(before), keys, prevKeys, period), chart: main, extra: h('div', { class: 'act-charts' }, extra.filter(Boolean)) };
}

// ── what failed and why ───────────────────────────────────────────────────────

// The card keeps its own period (the day that just ended first: it is what a morning look wants) and is made once
// per visit, so the page's minute-by-minute redraw does not empty it. Every word in it comes from the gateway's
// fixed lines; here only the layout, and the arrow (more failures is the bad way, said in words too).
const DIGEST_PERIODS = [{ key: 'yesterday', word: 'Yesterday' }, { key: 'today', word: 'Today' }, { key: 'week', word: '7 days' }];
const LAYERS = { logos: 'Logos', agent: 'The agent' };
const DIGEST_OPEN = 'logos-act-digest-open';    // this browser remembers the card open or folded
const wasOpen = () => { try { return localStorage.getItem(DIGEST_OPEN) === '1'; } catch (e) { return false; } };
const DIGEST_FIRST = 5;                  // the reasons shown at once; the rest wait behind "more reasons"
function digestLine(r, many) {
  const more = r.before != null && r.count > r.before, fewer = r.before != null && r.count < r.before;
  // A rule that fired more often is not better or worse by itself: its arrow has no colour.
  const way = r.kind !== 'problem' ? '' : more ? ' up-bad' : fewer ? ' up-good' : '';
  const trendEl = r.trend ? h('span', { class: `act-trend${way}` }, `${more ? '▲ ' : fewer ? '▼ ' : ''}${r.trend}`) : null;
  const whose = (r.agents || []).map((a) => {
    const words = many ? `${a.name}: ${a.count.toLocaleString()}` : 'Show these';
    if (a.open) return h('a', { class: 'act-digest-open', href: a.open }, `${words} ›`);
    return many ? h('span', { class: 'act-digest-whose' }, words) : null;
  }).filter(Boolean);
  return h('li', { class: 'act-digest-line' },
    h('span', { class: 'act-digest-text' }, r.text),
    h('span', { class: 'act-digest-meta' }, h('span', { class: 'pill act-digest-layer', title: 'The layer it belongs to' }, LAYERS[r.layer] || ''), trendEl, ...whose));
}
function digestCard() {
  let period = 'yesterday', alive = true;
  const got = new Map();
  const body = h('div', { class: 'act-digest-body' }, loading('rows', 2));
  const seg = h('div', { class: 'act-range act-digest-range', role: 'group', 'aria-label': 'Which days' });
  // 9 Dec: one line until opened ("takes up too much space, in the wrong space"): the name and the count; opened, the
  // days and the reasons. It sits just above the list of runs, which its lines filter. Open or folded is remembered.
  const short = h('span', { class: 'act-digest-short when' });
  const el = h('details', { class: 'card act-digest', 'aria-label': 'What failed and why', open: wasOpen() ? '' : null,
    ontoggle: () => { try { localStorage.setItem(DIGEST_OPEN, el.open ? '1' : '0'); } catch (e) { /* private window */ } } },
    h('summary', { class: 'act-digest-head' }, h('h2', {}, 'What failed and why'), short), seg, body);
  const segs = () => seg.replaceChildren(...DIGEST_PERIODS.map((p) => h('button', { type: 'button', class: `act-digest-seg${period === p.key ? ' on' : ''}`,
    'aria-pressed': String(period === p.key), onclick: () => { period = p.key; segs(); load(); } }, p.word)));
  function show(d) {
    const many = (d.agents || []).length > 1;
    const purpose = (d.by_design || []).reduce((n, r) => n + r.count, 0);
    const asked = (d.seen || {}).speaker;
    short.textContent = d.headline || '';
    body.replaceChildren(...[
      h('p', { class: `act-digest-headline${d.total ? '' : ' none'}` }, d.headline),
      d.lines.length ? h('ul', { class: 'act-digest-lines' }, d.lines.slice(0, DIGEST_FIRST).map((r) => digestLine(r, many))) : null,
      d.lines.length > DIGEST_FIRST ? h('details', { class: 'act-digest-more act-digest-rest' },
        h('summary', {}, plural(d.lines.length - DIGEST_FIRST, 'more reason')),
        h('ul', { class: 'act-digest-lines' }, d.lines.slice(DIGEST_FIRST).map((r) => digestLine(r, many)))) : null,
      (d.by_design || []).length ? h('details', { class: 'act-digest-more' },
        h('summary', {}, `Not answered on purpose (${purpose.toLocaleString()})`),
        h('p', { class: 'when' }, 'The rules worked as set: a permission, the wake word, privacy.'),
        h('ul', { class: 'act-digest-lines' }, d.by_design.map((r) => digestLine(r, many)))) : null,
      (d.gone || []).length ? h('details', { class: 'act-digest-more' },
        h('summary', {}, `No longer happening (${d.gone.length})`),
        h('ul', { class: 'act-digest-lines plain' }, d.gone.map((r) => h('li', { class: 'act-digest-line' }, h('span', { class: 'act-digest-text' }, r.text))))) : null,
      ...(d.context || []).map((c) => h('p', { class: 'when act-digest-context' }, c.text)),
      (d.unread || []).length ? h('p', { class: 'when act-digest-unread' }, `Not counted, because it could not be read just now: ${d.unread.join(', ')} (chat replies and scheduled jobs).`) : null,
      h('p', { class: 'when act-digest-foot' }, [
        asked ? `${plural(asked, 'request')} at the house speaker in all.` : null,
        many ? `Counted for ${d.agents.map((a) => a.display_name).join(', ')}.` : null,
        'Counted by Logos from fixed reasons: never what was said.'].filter(Boolean).join(' ')),
    ].filter(Boolean));
  }
  async function load(fresh = false) {
    const want = period;
    if (got.has(want) && !fresh) { show(got.get(want)); return; }
    if (!got.has(want)) body.replaceChildren(loading('rows', 2));
    try {
      const d = await getJSON(`/api/v2/failure-digest?period=${want}`);
      got.set(want, d);
      if (alive && period === want) show(d);
    } catch (e) {
      if (alive && period === want && !got.has(want)) body.replaceChildren(h('p', { class: 'when' }, 'Could not work this out just now.'));
    }
  }
  segs(); load();
  return { el, refresh: () => load(true), stop: () => { alive = false; } };
}

// The admin's side-by-side: every agent's numbers for the same range.
async function allAgents(agents, s) {
  const rows = await Promise.all(agents.map((a) => getJSON(`/api/v2/agents/${encodeURIComponent(a.name)}/timeline?days=${s.range}`)
    .then((d) => ({ a, d })).catch(() => ({ a, d: null }))));
  return h('section', { class: 'card act-all', 'aria-label': 'All agents' }, h('h2', {}, 'All agents'),
    h('div', { class: 'act-table-scroll' }, h('table', {},
      h('thead', {}, h('tr', {}, ['Agent', 'Runs', 'Failed', 'Typical time', 'Tool calls', 'Messages'].map((c, i) => h('th', { scope: 'col', class: i ? 'num' : null }, c)))),
      h('tbody', {}, rows.map(({ a, d }) => {
        if (!d) return h('tr', {}, h('th', { scope: 'row' }, a.display_name), h('td', { colspan: 5 }, 'Could not be read'));
        const x = sums((d.runs || []).filter(keep(s)));
        const msgs = sumDays(d.daily || {}, daysFrom(d.since, s.range), (m) => m.messages || 0);
        return h('tr', {}, h('th', { scope: 'row' }, h('a', { href: `#/agents/${a.name}/activity${s.range !== 7 ? `?range=${s.range}` : ''}` }, a.display_name)),
          h('td', { class: 'num' }, x.n.toLocaleString()), h('td', { class: 'num' }, x.n ? `${x.failed} (${x.rate}%)` : '0'),
          h('td', { class: 'num' }, took(x.typ) || '—'), h('td', { class: 'num' }, x.tools.toLocaleString()), h('td', { class: 'num' }, msgs.toLocaleString()));
      })))));
}

export async function activityView(root, name) {
  let alive = true, timer = null, runPage = 0;
  const s = readState();
  const got = new Map();                      // range -> its answer, for switching back and forth
  const page = h('div', { class: 'page activity-page' });
  // The agent bar sits above the page, edge to edge, as on the agent's Chat and Brain (30 Nov: it was inset and
  // looked different from the other agent pages).
  const view = h('div', { class: 'activity-view' }, page);
  root.replaceChildren(view);
  page.append(h('h1', {}, 'Activity'), loading('rows', 6));
  const yours = getJSON('/api/v2/agents').then((d) => d.agents || []).catch(() => []);
  const digest = digestCard();
  const now = nowRow(name);
  const never = tip('what Activity shows', 'How it worked: never what was said.');
  const just = justDone();

  async function fetchRange(fresh) {
    if (!fresh && got.has(s.range)) return got.get(s.range);
    const d = await getJSON(`/api/v2/agents/${encodeURIComponent(name)}/timeline?days=${s.range}`);
    got.set(s.range, d);
    return d;
  }

  async function draw(fresh = false) {
    let d, agents;
    try { [d, agents] = await Promise.all([fetchRange(fresh), yours]); } catch (e) {
      if (!alive) return;
      page.replaceChildren(h('h1', {}, 'Activity'), h('div', { class: 'notice' }, 'Could not load this agent\'s activity just now.'));
      return;
    }
    if (!alive) return;
    writeState(name, s);
    const keepFocus = document.activeElement && page.contains(document.activeElement) ? document.activeElement.textContent : null;
    const mine = agents.find((a) => a.name === name);
    const head = mine ? agentBar(mine, 'activity', agents) : null;
    // Whoever manages Logos opens any agent's activity from here (the agent bar lists only their own agents).
    const admin = (d.agents || []).length > 1 && d.agents.some((a) => !a.yours);
    const picker = admin
      ? h('nav', { class: 'chip-row activity-agents', 'aria-label': 'Whose activity' },
        h('a', { class: `chip-pill${s.all ? ' on' : ''}`, href: `#/agents/${name}/activity?all=1${s.range !== 7 ? `&range=${s.range}` : ''}`,
          'aria-current': s.all ? 'page' : null, onclick: (e) => { e.preventDefault(); s.all = !s.all; draw(); } }, 'All agents'),
        ...d.agents.map((a) => h('a', {
          class: `chip-pill${a.name === name && !s.all ? ' on' : ''}`, href: `#/agents/${a.name}/activity`, 'aria-current': a.name === name && !s.all ? 'page' : null }, a.display_name)))
      : null;
    const change = () => { runPage = 0; draw(); };
    const allJobs = [...new Set([...(d.runs || []), ...(d.before || []).map((b) => ({ kind: b[2], label: b[5] }))]
      .filter((r) => r.kind === 'job').map((r) => r.label))];
    const dash = dashboard(d, s, change);
    const byDay = new Map();
    for (const r of dash.runs) { const k = dayKey(r.start); if (!byDay.has(k)) byDay.set(k, []); byDay.get(k).push(r); }
    if (!filtered(s)) for (const [k, n] of Object.entries(d.checks || {})) if (n && dayKey(d.since) <= k && !byDay.has(k)) byDay.set(k, []);
    const keys = [...byDay.keys()].sort().reverse();
    // Twenty runs to a page, whole days only (pager.js dayPages: a page never starts mid-day; a day over twenty is a page
    // of its own), each under its day. A day of quick checks only sits with the runs before it.
    const flat = keys.flatMap((k) => byDay.get(k).map((r) => [k, r]));
    const breaks = dayPages(flat, (e) => e[0], runsPage());
    runPage = clampPage(runPage, flat.length, breaks);
    const onPage = pageOf(flat, runPage, breaks);
    const firstOf = (n) => (flat[breaks[n]] || [''])[0];
    const here = new Map();
    for (const [k, r] of onPage) { if (!here.has(k)) here.set(k, []); here.get(k).push(r); }
    for (const k of keys) if (!byDay.get(k).length && (runPage === 0 || k < firstOf(runPage)) && k > firstOf(runPage + 1)) here.set(k, []);
    const sections = keys.filter((k) => here.has(k)).map((k) => {
      const list = here.get(k), all = byDay.get(k), checks = filtered(s) ? 0 : (d.checks || {})[k] || 0;
      return h('section', { class: 'run-day', 'aria-label': dayName(k) },
        h('h2', { class: 'run-day-head' }, `${dayName(k)}`, h('span', { class: 'act-day-count' }, all.length ? ` · ${plural(all.length, 'run')}` : '')),
        list.length ? h('div', { class: 'run-list', role: 'list' }, ...list.map(runRow)) : null,
        checks ? h('p', { class: 'when run-checks' }, `And ${checks} quick check${checks === 1 ? '' : 's'} that needed no AI.`) : null);
    });
    const more2 = pager({ total: flat.length, size: breaks, page: runPage, label: 'Runs', names: ['Newer', 'Older'],
      top: () => page.querySelector('.act-list-head'), onPage: (to) => { runPage = to; return draw(); } });
    const todays = (d.runs || []).filter((r) => dayKey(r.start) === dayKey(Date.now() / 1000));
    const failedToday = todays.filter((r) => r.outcome === 'failed').length;
    // "failed or missed" is a button: it shows only those runs, and all of them again.
    const inRange = dash.runs.length, badInRange = dash.runs.filter((r) => r.outcome === 'failed' || r.outcome === 'missed').length;
    const rangeWord = s.range === 1 ? 'today' : `in ${s.range} days`;
    const figs = [fig(todays.length.toLocaleString(), todays.length === 1 ? 'run today' : 'runs today'),
      fig(String(failedToday), 'failed today', failedToday ? 'bad' : ''),
      ...(s.range === 1 ? [] : [fig(inRange.toLocaleString(), `${inRange === 1 ? 'run' : 'runs'} ${rangeWord}`), fig(String(badInRange), 'failed or missed', badInRange ? 'bad' : '', badInRange || s.problems ? () => { s.problems = !s.problems; change(); } : null)])];
    const side = s.all && admin ? await allAgents(d.agents, s) : null;
    if (!alive) return;
    // Behind "More charts and figures": the comparison tiles and the other charts; kept open or shut on this device.
    const more = foldMore('More charts and figures', [dash.tiles, dash.extra], { key: MORE_KEY });
    view.replaceChildren(...[head, page].filter(Boolean));
    page.replaceChildren(...[
      h('h1', { class: `agents-title${head ? ' visually-hidden' : ''}` }, `${d.display_name}: activity`),
      picker,
      h('div', { class: 'act-now-line' }, now.el, never.btn), never.more,
      h('section', { class: 'act-figs activity-today', 'aria-label': 'Runs' }, h('div', { class: 'act-figs-row' }, ...figs)),
      mine ? just.el : null,
      d.error ? h('div', { class: 'notice' }, `${d.display_name} could not be read just now.`) : null,
      filterBar(s, allJobs, change),
      side,
      dash.chart,
      digest.el,
      more.btn, more.body,
      h('h2', { class: 'act-list-head' }, filtered(s) ? `Runs that match (${dash.runs.length.toLocaleString()})` : 'Every run'),
      sections.length ? h('div', { class: 'run-days' }, ...sections) : none(filtered(s) ? 'No runs match these filters.' : 'Nothing in these days.'),
      more2,
    ].filter(Boolean));
    if (keepFocus) {
      const again = [...page.querySelectorAll('.act-filters button')].find((b) => b.textContent === keepFocus);
      if (again) again.focus();
    }
    reveal(page.querySelector('.run-days'));
  }
  await draw();
  timer = setInterval(() => { if (alive && !document.hidden) { draw(true); digest.refresh(); just.refresh(); } }, 60000);
  return () => { alive = false; digest.stop(); just.stop(); now.stop(); clearInterval(timer); };
}
