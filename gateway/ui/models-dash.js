// The Models page's Overview (13 Dec, the dashboard redesign; spec: the stat strip, the availability band and a grid of
// charts, all from GET /api/v2/models/series?range=1h|24h|7d|30d, built by gateway/model_series.py). The charts are
// gateway/ui/charts.js; this file lays them out and feeds them. The page is built once: a new range or a refresh updates the
// charts in place, so the reader's place and a pinned reading are kept. Refreshes every minute (every 15 s on the last hour)
// and not while the page is hidden. Names, reasons and labels from the server only ever become text.
import { h, getJSON, modelName } from './util.js';
import { getPref, setPref } from './prefs.js';
import { timeSync, timeChart, bandStrip, sparkline, statTile, statStrip, heatmap, rankedBars, tableView, fmtNum } from './charts.js';
import { span } from './models-week.js';
import { panel as box, group } from './models-ui.js';

const RANGES = [['1h', '1h'], ['24h', '24h'], ['7d', '7d'], ['30d', '30d']];
const LAST = { '1h': 'hour', '24h': '24 h', '7d': '7 days', '30d': '30 days' };
const SECS = { '1h': 3600, '24h': 86400, '7d': 7 * 86400, '30d': 30 * 86400 };
// How long something was known of the model, in plain words (the Availability line, when that is less than the range)
const lasted = (s) => (s >= 36 * 3600 ? `${Math.round(s / 8640) / 10} days` : s >= 90 * 60 ? `${Math.round(s / 3600)} h` : `${Math.max(1, Math.round(s / 60))} min`);
const STATE = { ready: 'Ready', loading: 'Loading', game: 'Game', off: 'Off' };
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const secs = (v) => (v >= 10 ? String(Math.round(v)) : String(Math.round(v * 10) / 10));
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const toolName = (t) => String(t).replace(/^mcp_+/, '').replace(/__+/g, ' · ').replace(/_/g, ' ');
const median = (v) => { const a = v.filter(isNum).sort((x, y) => x - y); return a.length ? a[Math.floor((a.length - 1) / 2)] : null; };
const last = (v) => { for (let i = (v || []).length - 1; i >= 0; i--) if (isNum(v[i])) return v[i]; return null; };
function money(n, cur) {
  const v = Number(n || 0), f = (x) => { try { return x.toLocaleString([], { style: 'currency', currency: cur }); } catch (e) { return `${x.toFixed(2)} ${cur || ''}`.trim(); } };
  return v !== 0 && Math.abs(v) < 0.005 ? `< ${f(0.01)}` : f(v);
}

// A chart panel (models-ui.js `panel`, with the Table switch): `setChart` swaps the chart (the window-fill chart is drawn again
// when the agents it names change).
function panel({ id, title, why, cols, sub = '', chart = null, acts = [] }) {
  const slot = h('div', { class: 'md-slot' });
  const p = box({ id, title, cols, sub, why, body: [slot] });
  let cur = null;
  const api = {
    node: p.node, title, setSub: p.setSub,
    setChart(c) {
      if (cur && cur !== c) cur.destroy();
      cur = c;
      p.acts.replaceChildren(...acts, ...(p.info ? [p.info.btn] : []), ...(c.tableData ? [tableView(c)] : []));
      slot.replaceChildren(c.node);
    },
    get chart() { return cur; },
  };
  if (chart) api.setChart(chart);
  return api;
}

// How a figure changed since the range before it, in few words (a stat is about 140 px wide): the arrow, the amount, "vs prev."
// (the range picker above says how long that was). goodUp: true if higher is better, false if lower is, null if neither.
function change(now, prev, { abs = false, goodUp = null, unit = '' } = {}) {
  if (!isNum(now) || !isNum(prev)) return null;
  const ch = now - prev, flat = abs ? Math.abs(ch) < 0.5 : Math.abs(ch) <= Math.abs(prev) * 0.005;
  const dir = flat ? 'flat' : ch > 0 ? 'up' : 'down';
  const amount = abs ? `${fmtNum(Math.round(Math.abs(ch)))}${unit}` : `${Math.round((Math.abs(ch) / (Math.abs(prev) || 1)) * 100)}%`;
  return { dir, goodUp, text: flat ? 'same as prev.' : `${amount} vs prev.` };
}

export function modelsDash({ names = {}, admin = false, model = null } = {}) {
  let alive = true, range = getPref('models_range', '24h');
  if (!RANGES.some(([k]) => k === range)) range = '24h';
  let seq = 0, timer = null, lastAt = 0, data = null;
  const who = (a) => names[a] || cap(a);

  // ---- the two time axes: everything on one, and the requests in their own coarser columns ----
  const sync = timeSync({ start: 0, end: 1, step: 1 });
  const syncCols = timeSync({ start: 0, end: 1, step: 1 });

  // ---- the range picker: models.js puts it in the tool row (13 Dec); the model's name is the State tile's sub-line ----
  const loaded = model && model.loaded && model.loaded[0] ? modelName(model.loaded[0].model) : 'No model loaded';
  const seg = h('div', { class: 'act-range md-range', role: 'group', 'aria-label': 'How far back' },
    RANGES.map(([k, word]) => h('button', { type: 'button', class: `act-seg${k === range ? ' on' : ''}`, 'data-range': k, 'aria-pressed': String(k === range),
      onclick: () => pick(k) }, word)));

  // ---- the stat strip ----
  const T = {
    state: statTile({ label: 'State', status: { kind: 'off', text: '…' }, sub: loaded }),
    available: statTile({ label: 'Available', value: '–' }),
    requests: statTile({ label: 'Requests', value: '–' }),
    first: statTile({ label: 'First word', value: '–' }),
    speed: statTile({ label: 'Write speed', value: '–' }),
    cache: statTile({ label: 'Prompt cache', value: '–' }),
    failed: statTile({ label: 'Failed', value: '–' }),
    gpu: statTile({ label: 'GPU memory', value: '–' }),
  };
  const strip = statStrip(Object.values(T));

  // ---- charts ----
  const band = bandStrip(sync, [], [], { label: 'Availability' });
  // The model test and the test agents (13 Dec): their own muted column, for admins; every other figure leaves them out.
  const kinds = [['person', 'Person', 'cat-1'], ['speaker', 'Speaker', 'cat-2'], ['scheduled', 'Scheduled', 'cat-3'], ['sub', 'Sub-agent', 'cat-4'],
    ...(admin ? [['test', 'Tests', 'muted']] : [])];
  const cReq = timeChart(syncCols, { label: 'Requests by kind', kind: 'columns', fmt: (v) => String(Math.round(v)), series: [
    ...kinds.map(([key, name, cls]) => ({ key, name, cls, values: [] })), { key: 'failed', name: 'Failed', cls: 'bad', as: 'dot', values: [] }] });
  const cWait = timeChart(sync, { label: 'Wait for first word', kind: 'line', bridge: true, fmt: (v) => `${secs(v)} s`, series: [
    { key: 'first_p50', name: 'Middle (p50)', cls: 'muted', values: [] }, { key: 'first_p95', name: 'Slowest 1 in 20 (p95)', cls: 'accent', values: [] }] });
  const cLine = timeChart(sync, { label: 'Time in line', kind: 'line', bridge: true, fmt: (v) => `${secs(v)} s`, series: [{ key: 'wait_p95', name: 'Slowest 1 in 20', cls: 'cat-2', values: [] }] });
  const cSpeed = timeChart(sync, { label: 'Write speed', kind: 'line', bridge: true, fmt: (v) => `${Math.round(v)} tok/s`, series: [{ key: 'tps_p50', name: 'Median', cls: 'cat-1', values: [] }] });
  const cBusy = timeChart(sync, { label: 'Model busy', kind: 'area', yMax: 100, fmt: (v) => `${Math.round(v)}%`, series: [{ key: 'busy_pct', name: 'Busy', cls: 'cat-1', values: [] }] });
  const cPrompt = timeChart(sync, { label: 'Prompt tokens', kind: 'stack', fmt: (v) => fmtNum(v), series: [
    { key: 'prompt_new', name: 'New', cls: 'cat-1', values: [] }, { key: 'prompt_cached', name: 'Cached', cls: 'cat-3', values: [] }] });
  const small = { height: 100 };
  const cMem = timeChart(sync, { ...small, label: 'GPU memory', kind: 'area', fmt: (v) => `${Math.round(v * 10) / 10} GB`, series: [{ key: 'gpu_used', name: 'Used', cls: 'cat-3', values: [] }] });
  const cPower = timeChart(sync, { ...small, label: 'GPU power', kind: 'line', fmt: (v) => `${Math.round(v)} W`, series: [{ key: 'gpu_w', name: 'Average', cls: 'cat-4', values: [] }] });
  const cTemp = timeChart(sync, { ...small, label: 'GPU temperature', kind: 'line', fmt: (v) => `${Math.round(v)} °C`, series: [{ key: 'gpu_temp', name: 'Hottest', cls: 'cat-2', values: [] }] });
  const cUtil = timeChart(sync, { ...small, label: 'GPU busy', kind: 'line', yMax: 100, fmt: (v) => `${Math.round(v)}%`, series: [{ key: 'gpu_util', name: 'Average', cls: 'cat-1', values: [] }] });
  const heat = heatmap({ label: 'Busy hours', days: [], data: [] });
  const cWho = rankedBars({ label: 'Who used it', rows: [] });
  const cTools = rankedBars({ label: 'Tools', rows: [] });
  const cFails = rankedBars({ label: 'Failures by reason', rows: [], cls: 'bad' });
  const cCost = admin ? rankedBars({ label: 'Local vs cloud', rows: [] }) : null;

  const P = {
    req: panel({ id: 'requests', title: 'Requests by kind', cols: 6, chart: cReq, why: 'Requests sent to the model while it was on, by what asked; a red mark is a failed one. Tests are their own grey column.' }),
    wait: panel({ id: 'wait', title: 'Wait for first word', cols: 6, chart: cWait, why: 'How long until the first word showed, including time in line: the middle and the slowest 1 in 20.' }),
    line: panel({ id: 'line', title: 'Time in line', cols: 4, chart: cLine, why: 'How long the slowest 1 in 20 waited behind another reply.' }),
    speed: panel({ id: 'speed', title: 'Write speed', cols: 4, chart: cSpeed, why: 'Tokens written per second while replying (a token is about three quarters of a word), the median; the dashed line is the median over this range.' }),
    busy: panel({ id: 'busy', title: 'Model busy', cols: 4, chart: cBusy, why: 'The share of the time the model was answering, tests and benchmarks included: time it was not free for the household.' }),
    prompt: panel({ id: 'prompt', title: 'Prompt tokens', cols: 6, chart: cPrompt, why: 'What was sent to the model: new text, and text it already had in its cache.' }),
    ctx: panel({ id: 'window', title: 'Window fill by agent', cols: 6, why: 'How full each agent\'s window got; older messages are summarised near the dashed line.' }),
    mem: panel({ id: 'gpu-memory', title: 'Memory', cols: 3, chart: cMem, why: 'Memory in use on the graphics card, against what it has.' }),
    power: panel({ id: 'gpu-power', title: 'Power', cols: 3, chart: cPower, why: 'The power the graphics card drew, on average.' }),
    temp: panel({ id: 'gpu-temp', title: 'Temperature', cols: 3, chart: cTemp, why: 'The hottest the card got in each step.' }),
    util: panel({ id: 'gpu-busy', title: 'Busy', cols: 3, chart: cUtil, why: 'How hard the graphics card worked, on average.' }),
    heat: panel({ id: 'hours', title: 'Busy hours', cols: 12, chart: heat, why: 'Requests by day and hour; darker is busier.' }),
    who: panel({ id: 'who', title: 'Who used it', cols: 6, chart: cWho, why: 'The time the model spent writing replies for each agent, not counting time in line, and how many replies. Refused and failed requests are not counted here.' }),
    tools: panel({ id: 'tools', title: 'Tools', cols: 6, chart: cTools, why: 'The tools the agents called, and which ones failed.' }),
    fails: panel({ id: 'failures', title: 'Failures by reason', cols: 6, chart: cFails, why: 'Why requests failed while the model was on. Requests refused while it was off are the grey line, counted only there: the time off is in Availability.' }),
    cost: admin ? panel({ id: 'cost', title: 'Local vs cloud', cols: 6, chart: cCost, why: 'Electricity at home against what the same tokens would cost on Claude, by whole days.' }) : null,
  };
  P.heat.node.hidden = true;
  // Marks on or off (14 Dec: "so we can see the colours … properly"): the event lines and their key, kept on this device.
  const MARKS = 'logos.models.band-marks';
  let marksOn = true; try { marksOn = localStorage.getItem(MARKS) !== 'off'; } catch (e) { /* on */ }
  const marksBtn = h('button', { type: 'button', class: 'vz-tbtn md-marks', 'aria-pressed': String(marksOn), title: 'Show or hide the marks for model loads, updates and test runs' }, 'Marks');
  const bandPanel = panel({ id: 'availability', title: 'Availability', cols: 12, chart: band, acts: [marksBtn], why: 'Green is ready; grey is off, hatched is game time. Marks show model loads, updates and test runs.' });
  bandPanel.node.classList.add('md-band');
  bandPanel.node.classList.toggle('no-marks', !marksOn);
  marksBtn.addEventListener('click', () => {
    marksOn = !marksOn; marksBtn.setAttribute('aria-pressed', String(marksOn)); bandPanel.node.classList.toggle('no-marks', !marksOn);
    try { localStorage.setItem(MARKS, marksOn ? 'on' : 'off'); } catch (e) { /* this time only */ }
  });

  const grid = h('div', { class: 'md-groups' },
    group('dash-replies', 'Replies', [P.req, P.wait, P.line, P.speed, P.busy, P.prompt, P.ctx]),
    group('dash-gpu', 'The graphics card', [P.mem, P.power, P.temp, P.util]),
    P.heat.node,
    group('dash-use', 'Use and cost', [P.who, P.tools, P.fails, P.cost]));
  const notice = h('p', { class: 'md-notice when', role: 'status', hidden: true });
  const node = h('div', { class: 'md' }, notice, strip, bandPanel.node, grid);

  // ---- feeding it ----
  const everything = [band, cReq, cWait, cLine, cSpeed, cBusy, cPrompt, cMem, cPower, cTemp, cUtil, heat, cWho, cTools, cFails, ...(cCost ? [cCost] : [])];
  let ctxKey = '';
  function stats(d) {
    const s = d.stats, r = s.range, p = s.prev, sp = s.spark, now = s.now || {};
    const st = now.state || null;
    T.state.update({ status: { kind: st || 'off', text: st ? STATE[st] : 'Unknown' } });
    T.available.update({ value: isNum(r.available) ? String(Math.round(r.available)) : '–', unit: '%', spark: sp.available,
      delta: change(r.available, p.available, { abs: true, goodUp: true, unit: ' pts' }) });
    T.requests.update({ value: String(r.requests ?? 0), spark: sp.requests, delta: change(r.requests, p.requests, { goodUp: null }) });
    T.first.update({ value: isNum(r.first_p50) ? secs(r.first_p50) : '–', unit: isNum(r.first_p50) ? 's' : '', spark: sparkline(sp.first_p50, { bridge: true }),
      delta: isNum(r.first_p95) ? `p95 ${secs(r.first_p95)} s` : null });
    T.speed.update({ value: isNum(r.tps_p50) ? String(Math.round(r.tps_p50)) : '–', unit: isNum(r.tps_p50) ? 'tok/s' : '', spark: sparkline(sp.tps_p50, { bridge: true }),
      delta: change(r.tps_p50, p.tps_p50, { goodUp: true }) });
    T.cache.update({ value: isNum(r.cache_pct) ? String(Math.round(r.cache_pct)) : '–', unit: isNum(r.cache_pct) ? '%' : '', spark: sparkline(sp.cache_pct, { bridge: true }),
      delta: change(r.cache_pct, p.cache_pct, { abs: true, goodUp: true, unit: ' pts' }) });
    T.failed.update({ value: String(r.failed ?? 0), tone: r.failed > 0 ? 'bad' : null, spark: sp.failed, delta: change(r.failed, p.failed, { abs: true, goodUp: false }) });
    const used = now.gpu_used, total = now.gpu_total;
    T.gpu.update(isNum(used) && isNum(total) && total > 0
      ? { value: String(Math.round(used * 10) / 10), unit: `/ ${Math.round(total * 10) / 10} GB`, delta: `${Math.round((used / total) * 100)}% in use`, meter: used / total }
      : { value: '–', unit: '', delta: null, meter: null });
  }
  function windows(d) {
    const ctx = d.series.ctx || {}, keys = Object.keys(ctx);
    const key = keys.join('|');
    if (key !== ctxKey || !P.ctx.chart) {
      ctxKey = key;
      const cls = (k, i) => (k === 'Other agents' ? 'muted' : `cat-${(i % 4) + 1}`);
      const c = timeChart(sync, { label: 'Window fill by agent', kind: 'line', bridge: true, yMax: 100, fmt: (v) => `${Math.round(v)}%`, refLines: [{ value: 85, label: '85%' }],
        series: keys.map((k, i) => ({ key: k, name: who(k), cls: cls(k, i), values: ctx[k] })) });
      const old = everything.indexOf(P.ctx.chart);
      if (old >= 0) everything.splice(old, 1);
      P.ctx.setChart(c);
      everything.push(c);
    } else P.ctx.chart.update({ series: Object.entries(ctx).map(([key, values]) => ({ key, values })) });
  }
  function apply(d) {
    data = d;
    const rc = d.req_cols, S = d.series;
    const a = { start: d.start, end: d.end, step: d.step };
    if (sync.start !== a.start || sync.end !== a.end || sync.step !== a.step) sync.setRange(a);
    const b = { start: rc.t[0], end: rc.t[0] + rc.t.length * rc.step, step: rc.step };
    if (syncCols.start !== b.start || syncCols.end !== b.end || syncCols.step !== b.step) syncCols.setRange(b);
    syncCols.annotate({ bands: d.bands, events: d.events });
    band.update({ spans: d.bands, events: d.events });
    stats(d);
    const sr = d.stats.range;
    band.node.dataset.label = 'Availability';
    // Says how much was watched when it is less than the range (a young stats file), so 100% of a few hours
    // never reads as 100% of the week.
    const short = isNum(sr.watched) && sr.watched < 0.9 * SECS[range];
    bandPanel.setSub(!isNum(sr.available) ? ''
      : short ? `Ready ${Math.round(sr.available)}% of the ${lasted(sr.watched)} on record (of the last ${LAST[range]})`
        : `Ready ${Math.round(sr.available)}% of the last ${LAST[range]}`);
    cReq.update({ series: { person: rc.person, speaker: rc.speaker, scheduled: rc.scheduled, sub: rc.sub, ...(admin ? { test: rc.test || [] } : {}), failed: rc.failed } });
    cWait.update({ series: { first_p50: S.first_p50, first_p95: S.first_p95 } });
    cLine.update({ series: { wait_p95: S.wait_p95 } });
    const med = median(S.tps_p50);
    cSpeed.update({ series: { tps_p50: S.tps_p50 }, refLines: med == null ? [] : [{ value: Math.round(med), label: `Median ${Math.round(med)}` }] });
    cBusy.update({ series: { busy_pct: S.busy_pct } });
    cPrompt.update({ series: { prompt_new: S.prompt_new, prompt_cached: S.prompt_cached } });
    const total = last(S.gpu_total) || d.stats.now.gpu_total;
    cMem.update({ series: { gpu_used: S.gpu_used }, ceil: isNum(total) ? { value: total, label: `${Math.round(total * 10) / 10} GB limit` } : null });
    cPower.update({ series: { gpu_w: S.gpu_w } });
    cTemp.update({ series: { gpu_temp: S.gpu_temp } });
    cUtil.update({ series: { gpu_util: S.gpu_util } });
    windows(d);
    // busy hours: the days of the range, oldest first
    const showHeat = range === '7d' || range === '30d';
    P.heat.node.hidden = !showHeat;
    if (showHeat) {
      const days = [], idx = new Map();
      for (let t = d.start; t < d.end + 3600; t += 86400) {
        const dt = new Date(t * 1000), k = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
        if (!idx.has(k)) { idx.set(k, days.length); days.push(dt.toLocaleDateString([], { weekday: 'short', day: 'numeric' })); }
      }
      heat.update({ days, data: d.heat.filter((c) => idx.has(c[0])).map((c) => [idx.get(c[0]), c[1], c[2], c[3]]) });
    }
    cWho.update(d.who.map((w) => ({ name: w.other ? 'Other agents' : w.test ? 'Tests and benchmarks' : who(w.agent), value: w.busy_s,
      text: `${span(w.busy_s)} · ${w.requests}`, ...(w.test ? { cls: 'muted' } : {}) })));
    const tools = d.tools || { top: [] };
    cTools.update(tools.known === false ? [] : tools.top.map((x) => ({ name: toolName(x.tool), value: x.used, text: x.failed ? `${x.used} · ${x.failed} failed` : String(x.used) })));
    const f = d.fails || { total: 0, reasons: [] };
    cFails.update([...f.reasons.map((x) => ({ name: cap(x.label), value: x.n, text: String(x.n), cls: 'bad' })),
      ...(f.off ? [{ name: 'Refused while the model was off', value: f.off, text: `${f.off} · not counted`, cls: 'muted' }] : [])]);
    P.fails.setSub(`${f.total} failed of ${sr.requests ?? 0}`);
    if (cCost) {
      const c = d.cost && d.cost.range;
      const cur = d.cost && d.cost.currency;
      if (c && c.local) {
        cCost.update([{ name: 'At home', value: c.local.total, text: money(c.local.total, cur), cls: 'cat-3' },
          ...(c.cloud || []).map((x) => ({ name: String(x.label || x.model).replace(/^Claude /, ''), value: x.cost, text: money(x.cost, cur) }))]);
        P.cost.setSub(`${d.cost.days} ${d.cost.days === 1 ? 'day' : 'days'} of figures`);
      } else { cCost.update([]); P.cost.setSub(null); }
    }
  }
  function say(text) { notice.textContent = text || ''; notice.hidden = !text; }
  async function load(quiet) {
    const mine = ++seq;
    if (!quiet) for (const c of everything) c.loading(true);
    let d;
    try { d = await getJSON(`/api/v2/models/series?range=${range}`); } catch (e) {
      if (mine === seq && alive) { say('Could not load the model figures.'); for (const c of everything) c.loading(false); }
      return;
    }
    if (mine !== seq || !alive) return;
    say('');
    if (quiet && (sync.pinned || syncCols.pinned)) return;       // a reading is pinned: it stays until the reader lets go
    lastAt = Date.now();
    apply(d);
  }
  function pick(k) {
    if (k === range) return;
    range = k;
    for (const b of seg.children) { const on = b.dataset.range === k; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); }
    setPref('models_range', k).catch(() => {});
    load(false);
    schedule();
  }
  const every = () => (range === '1h' ? 15000 : 60000);
  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(async () => { if (document.visibilityState === 'visible') await load(true); if (alive) schedule(); }, every());
  }
  const onVisible = () => { if (document.visibilityState === 'visible' && alive && Date.now() - lastAt > every()) load(true); };
  return {
    node,
    start() { document.addEventListener('visibilitychange', onVisible); load(false); schedule(); },
    stop() {
      alive = false; clearTimeout(timer); document.removeEventListener('visibilitychange', onVisible);
      sync.destroy(); syncCols.destroy();
    },
    get data() { return data; },
    range: seg,
  };
}
