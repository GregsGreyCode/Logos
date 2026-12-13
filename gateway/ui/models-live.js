// The Models page's Live tab (13 Dec, chunks 2 and 3 of the Models plan): the model right now. Built once and updated in place
// (tiles, charts and the queue redraw themselves; nothing repaints the page, so the reader's place stays). Reads
// GET /api/v2/models/local (the loaded model, the PC's numbers), /api/v2/models/series?range=1h (the three small charts and two
// sparks) and the queue (model-queue.js, every 2.5 s), every 15 s while the page is visible. Services come from models.js
// (setStatus). Names, reasons and addresses from the server only ever become text.
import { h, getJSON, api, modelName, ask, formSheet } from './util.js';
import { tip } from './setting.js';
import { timeSync, timeChart, sparkline, statTile, statStrip } from './charts.js';
import { queueCard, QUEUE_WHY } from './model-queue.js';

const EVERY = 15000;                                  // the figures behind it are cached for about this long: never ask faster
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const count = (n) => Number(n || 0).toLocaleString();
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const gb = (b) => Math.round((b / 2 ** 30) * 10) / 10;
const last = (v) => { for (let i = (v || []).length - 1; i >= 0; i--) if (isNum(v[i])) return v[i]; return null; };
const yes = (v) => (v === true ? 'On' : v === false ? 'Off' : '—');
const post = async (action, body) => {
  const r = await api(`/api/v2/models/local/${action}`, { method: 'POST', body });
  return { ok: r.ok, body: await r.json().catch(() => ({})) };
};

// A panel, as Overview's (models-dash.js): title, a muted sub-line, the ⓘ and the actions at the right.
function box({ id, title, cols, sub = '', why = null, acts = [], body = [], cls = '' }) {
  const info = why ? tip(title, ...[why].flat()) : null;
  const subEl = h('span', { class: 'md-sub-i' }, sub);
  const node = h('section', { class: `md-panel md-c${cols} ${cls}`.trim(), 'data-panel': id },
    h('div', { class: 'md-hh' }, h('h3', {}, title, subEl), h('div', { class: 'md-acts' }, ...(info ? [info.btn] : []), ...acts)), info ? info.more : null, ...body);
  return { node, setSub(t) { subEl.textContent = t || ''; } };
}
// One cell of a facts grid: a label, a figure, a short note. tone 'warn' for what needs attention.
const fact = (label, value, note = null, tone = '') => h('div', { class: `m-fact${tone ? ` ${tone}` : ''}` },
  h('div', { class: 'l', title: label }, label), h('div', { class: 'v' }, ...[value].flat()), note ? h('div', { class: 'n' }, ...[note].flat()) : null);
const unit = (u) => h('small', {}, ` ${u}`);

// A check's one sentence becomes a bold lead, a short rest and, behind the ⓘ, whatever more it says (docs/ui-text.md).
function alertRow({ lead, rest = '', why = null, action = null, level = 'warn' }) {
  const info = why ? tip(lead.replace(/[:.]$/, ''), why) : null;
  return h('div', { class: 'ml-alertbox' }, h('div', { class: `ml-alert${level === 'bad' ? ' bad' : ''}`, role: 'alert' },
    h('span', { class: 'ml-bang', 'aria-hidden': 'true' }, '!'), h('span', { class: 'visually-hidden' }, 'Problem: '),
    h('span', { class: 'ml-txt' }, h('b', {}, lead), rest ? ` ${rest}` : ''), ...(info ? [info.btn] : []), ...(action ? [action] : [])), info ? info.more : null);
}
function splitCheck(text) {
  const [first, ...more] = String(text).split(/(?<=[.!?])\s+/);
  const i = first.indexOf(': ');
  return { lead: i > 0 ? first.slice(0, i + 1) : first, rest: i > 0 ? first.slice(i + 2) : '', why: more.join(' ') || null };
}

export function liveDash({ names = {}, admin = false, pcManaged = false, onSeen = () => {} } = {}) {
  let alive = true, timer = null, seq = 0, lastAt = 0, busy = false;
  let loc = null, ser = null, q = null, status = null, canChange = false, structKey = '';
  const ring = [], ringAt = { t: 0 };                   // the Now tile's spark: running + waiting, one sample per 10 s, about 10 min
  const sync = timeSync({ start: 0, end: 1, step: 1 });

  // ---- the stat strip ----
  const T = {
    state: statTile({ label: 'State', status: { kind: 'off', text: '…' } }),
    now: statTile({ label: 'Now', value: '–' }),
    speed: statTile({ label: 'Write speed', value: '–' }),
    cache: statTile({ label: 'Prompt cache', value: '–' }),
    kv: statTile({ label: 'KV cache', value: '–' }),
    mem: statTile({ label: 'GPU memory', value: '–' }),
    gpu: statTile({ label: 'GPU', value: '–' }),
    svc: statTile({ label: 'Services', value: '–' }),
  };
  const strip = statStrip(Object.values(T));
  const alerts = h('div', { class: 'ml-alerts' });

  // ---- Working on: the queue (model-queue.js) ----
  const queue = queueCard({ bare: true, onData: (d) => { q = d; sample(d); paintTiles(); nowBox.setSub(queueSub(d)); } });
  const nowBox = box({ id: 'now', title: 'Working on', cols: 8, cls: 'ml-now', why: QUEUE_WHY, body: [queue.node] });
  const queueSub = (d) => {
    if (!d || d.kept) return '';
    if (!d.known) return 'not readable just now';
    if (d.off) return `the AI computer is off${d.parked_n ? ` · ${d.parked_n} kept for later` : ''}`;
    return `${(d.running || []).length} running · ${(d.waiting || []).length} in line${d.parked_n ? ` · ${d.parked_n} kept for later` : ''}`;
  };
  function sample(d) {
    if (!d || !d.known || d.kept || Date.now() - ringAt.t < 10000) return;
    ringAt.t = Date.now();
    ring.push((d.running || []).length + (d.waiting || []).length);
    if (ring.length > 60) ring.shift();
  }

  // ---- Last hour: three small charts on one time axis ----
  const mini = (label, key, kind, cls, fmt, yMax) => {
    const c = timeChart(sync, { label, kind, height: 64, yMax, bridge: true, fmt, legend: false, series: [{ key, name: label, cls, values: [] }] });
    const now = h('b', {});
    return { c, key, fmt, now, node: h('div', { class: 'ml-mini' }, h('div', { class: 'ml-ml' }, h('span', {}, label), now), c.node) };
  };
  const secs = (v) => `${v >= 10 ? Math.round(v) : Math.round(v * 10) / 10} s`;
  const M = [mini('Model busy', 'busy_pct', 'area', 'cat-1', (v) => `${Math.round(v)}%`, 100),
    mini('Write speed', 'tps_p50', 'line', 'cat-3', (v) => `${Math.round(v)} tok/s`),
    mini('Wait for first word (p95)', 'first_p95', 'line', 'cat-2', secs)];
  const hourBox = box({ id: 'hour', title: 'Last hour', cols: 4, cls: 'ml-hour', why: 'The same figures as Overview at 1h, drawn again every 15 seconds.', body: [h('div', { class: 'ml-minis' }, ...M.map((m) => m.node))] });

  // ---- Loaded model(s), one panel each; Services ----
  const loadedSlot = h('div', { class: 'ml-loaded' });
  const svcCells = h('div', { class: 'ml-svcs' });
  const svcBox = box({ id: 'services', title: 'Services', cols: 12, cls: 'ml-svc-box', body: [svcCells] });
  const grid = h('div', { class: 'md-grid' }, nowBox.node, hourBox.node, loadedSlot, svcBox.node);
  const node = h('div', { class: 'md ml' }, alerts, strip, grid);

  // ---- the numbers ----
  const firstUp = () => ((loc && loc.servers) || []).find((s) => s.up && (s.loaded || []).length) || null;
  function paintTiles() {
    const srv = firstUp(), m = srv && srv.loaded[0], lv = m && m.live, inst = m && m.instances[0];
    const servers = (loc && loc.servers) || [];
    // State
    let st;
    if (loc && servers.length && !servers.some((s) => s.up)) st = { kind: servers[0].off === 'game' ? 'game' : 'off', text: servers[0].off === 'game' ? 'Game' : 'Off' };
    else if (loc && !srv) st = { kind: 'loading', text: 'Nothing loaded' };
    else if (!loc) st = { kind: 'off', text: '…' };
    else { const run = q && q.known ? (q.running || []).length : (lv && lv.requests_processing) || 0; st = { kind: 'ready', text: run ? 'Answering' : 'Idle' }; }
    T.state.update({ status: st, sub: m ? modelName(m.name) : null });
    // Now
    const run = q && q.known ? (q.running || []).length : lv ? lv.requests_processing : null;
    const wait = q && q.known ? (q.waiting || []).length : lv ? lv.requests_deferred : null;
    T.now.update(isNum(run) ? { value: String(run), unit: 'running', delta: `${wait || 0} in line`, spark: ring.length > 1 ? sparkline(ring) : null } : { value: '–', unit: '', delta: null, spark: null });
    // Speed, cache
    const on = lv && lv.metrics_on;
    const n = (v) => (isNum(v) ? count(Math.round(v)) : '–');
    T.speed.update(on ? { value: n(lv.generation_tokens_per_s), unit: 'tok/s', delta: `reads ${n(lv.prompt_tokens_per_s)} tok/s`, spark: ser ? sparkline(ser.S.tps_p50, { bridge: true }) : null }
      : { value: '–', unit: '', delta: lv && lv.metrics_on === false ? 'no --metrics' : null, spark: null });
    T.cache.update(on && isNum(lv.prompt_cache_hit_ratio) ? { value: String(Math.round(lv.prompt_cache_hit_ratio * 100)), unit: '%', delta: 'of the prompt reused', meter: lv.prompt_cache_hit_ratio }
      : { value: '–', unit: '', delta: null, meter: null });
    if (on && isNum(lv.kv_cache_usage_ratio)) T.kv.update({ label: 'KV cache', value: String(Math.round(lv.kv_cache_usage_ratio * 100)), unit: '%', delta: 'of the window in use', meter: lv.kv_cache_usage_ratio });
    else T.kv.update({ label: 'Window', value: inst && inst.context_length ? `${Math.round(inst.context_length / 1000)}k` : '–', unit: inst ? 'tokens' : '', delta: null, meter: null });
    // GPU
    const g = lv && lv.gpu;
    T.mem.update(g && g.memory_total_bytes ? { value: String(gb(g.memory_used_bytes || 0)), unit: `/ ${gb(g.memory_total_bytes)} GB`, delta: `${Math.round(((g.memory_used_bytes || 0) / g.memory_total_bytes) * 100)}% in use`, meter: (g.memory_used_bytes || 0) / g.memory_total_bytes }
      : { value: '–', unit: '', delta: null, meter: null });
    T.gpu.update(g && isNum(g.temperature_celsius) ? { value: String(Math.round(g.temperature_celsius)), unit: '°C',
      delta: [isNum(g.util_percent) ? `${Math.round(g.util_percent)}% busy` : null, isNum(g.power_watts) ? `${Math.round(g.power_watts)} W` : null].filter(Boolean).join(' · ') || null,
      spark: ser ? sparkline(ser.S.gpu_util, { bridge: true }) : null } : { value: '–', unit: '', delta: null, spark: null });
  }

  // ---- what the server says it is: alerts, the loaded panels (rebuilt only when something other than the live figures changes) ----
  const restartButton = (srv, cls = 'btn') => {
    const swap = srv.kind === 'llama-swap', word = swap ? 'Restart the model' : 'Reload with Logos settings';
    const b = h('button', { type: 'button', class: cls, onclick: async () => {
      if (!await ask({ title: swap ? 'Restart the agents\' model?' : 'Reload the agents\' model?', text: swap ? 'The agents cannot answer for a few seconds.' : 'The agents cannot answer for about a minute.', yes: swap ? 'Restart' : 'Reload' })) return;
      b.disabled = true; b.textContent = swap ? 'Restarting…' : 'Reloading…';
      const r = await post('reload', { server: srv.server });
      b.textContent = !r.ok ? (r.body.error || 'Could not reload.') : swap ? 'Restarted.' : `Reloaded with ${count(r.body.config && r.body.config.context_length)} tokens.`;
      setTimeout(() => { b.disabled = false; b.textContent = word; }, 4000);
      tick();
    } }, word);
    return b;
  };
  function gpuForm(srv) {
    const hw = srv.hardware || {};
    const gpu = h('input', { id: 'gpu-name', type: 'text', value: hw.gpu || '', placeholder: 'e.g. RTX 4080 Super', maxlength: 80 });
    const vram = h('input', { id: 'gpu-vram', type: 'number', value: hw.vram_gb || '', min: 0, max: 1024, step: 1, placeholder: 'GB', inputmode: 'numeric' });
    formSheet({ title: 'This PC\'s GPU', cls: 'gpu-sheet', focus: gpu,
      body: h('div', { class: 'st-form' }, h('label', { for: 'gpu-name', class: 'field-label' }, 'GPU name'), gpu,
        h('label', { for: 'gpu-vram', class: 'field-label' }, 'GPU memory in GB'), vram,
        h('p', { class: 'when' }, 'The checks and advice follow from it.')),
      onSave: async () => {
        const r = await post('hardware', { server: srv.server, gpu: gpu.value, vram_gb: Number(vram.value || 0) });
        if (!r.ok) return r.body.error || 'Could not save.';
        tick();
        return true;
      } });
  }
  const gpuCell = (srv) => {
    const hw = srv.hardware || {};
    const edit = canChange ? h('button', { type: 'button', class: 'linkish', onclick: () => gpuForm(srv) }, hw.vram_gb ? 'Change' : 'Tell Logos') : null;
    return fact('GPU', hw.gpu || 'Not told yet', [hw.vram_gb ? `${hw.vram_gb} GB` : '', hw.vram_gb && edit ? ' · ' : '', edit]);
  };
  const tag = (text, cls = '') => h('span', { class: `m-tag ${cls}`.trim() }, text);

  function loadedPanels(srv, first) {
    const out = [], addr = `${srv.server} · ${srv.kind}`;
    const notes = (srv.checks || []).filter((c) => c.level !== 'warn').map((c) => c.text);
    if (!srv.up) {
      out.push(box({ id: `loaded-${out.length}`, title: srv.title || 'Not answering', cols: 12, sub: addr, acts: [tag('Off', 'bad')], cls: 'ml-loaded-box', body: [h('div', { class: 'm-facts' }, gpuCell(srv))] }).node);
      return out;
    }
    if (!(srv.loaded || []).length) {
      out.push(box({ id: 'loaded-0', title: 'Nothing loaded', cols: 12, sub: addr, why: 'The first message loads the agents\' model, which takes about a minute.', cls: 'ml-loaded-box', body: [h('div', { class: 'm-facts' }, gpuCell(srv))] }).node);
      return out;
    }
    let k = 0;
    for (const m of srv.loaded) {
      const ours = srv.want[m.key];
      for (const i of m.instances) {
        const swap = srv.kind === 'llama-swap';
        const cells = [
          fact('Window', [count(i.context_length), unit('tokens')], !(m.contexts || []).length && ours ? `Logos loads ${count(ours.load)}` : ''),
          fact('Slots', String(i.parallel ?? '—'), i.parallel === 1 ? 'one reply at a time' : i.parallel > 1 ? 'split the window · want 1' : '', i.parallel > 1 ? 'warn' : ''),
          ...(m.contexts || []).map((c) => fact(names[c.agent] || cap(c.agent), [count(c.gets), unit('tokens')],
            c.fixed ? 'size set in Agents › Settings' : c.restart ? `runs ${count(c.runs)} until restarted` : 'its share of the window')),
          fact('File', [String(m.size_gb), unit('GB')], [m.quantization, m.params].filter(Boolean).join(' · ')),
          swap ? fact('KV cache', String(i.kv_cache_type || 'f16').toUpperCase(), i.offload_kv_cache_to_gpu === false ? 'in memory' : 'on the GPU') : fact('KV cache on GPU', yes(i.offload_kv_cache_to_gpu)),
          fact('Flash attention', yes(i.flash_attention)),
          swap ? fact('Experts on the CPU', i.n_cpu_moe === 'all' ? 'all layers' : i.n_cpu_moe ? [String(i.n_cpu_moe), unit('layers')] : 'none') : fact('Experts', String(i.num_experts ?? '—')),
          gpuCell(srv),
        ];
        let after = null;
        if (swap) {
          if (pcManaged) cells.push(fact('Settings', 'Model PC', admin ? h('a', { href: '#/models/manage' }, 'Change on Manage ›') : null));
          else {
            const about = tip('config.yaml', 'Changes to config.yaml need llama-swap restarted: "Restart the model" reloads the settings llama-swap already read, unless it runs with -watch-config.');
            cells.push(fact('Settings', 'config.yaml', ['on that PC ', about.btn])); after = about.more;
          }
        }
        const unload = canChange && !ours ? h('button', { type: 'button', class: 'btn ghost small', onclick: async (ev) => {
          if (!await ask({ title: `Unload ${m.key}?`, text: 'No agent uses it.', yes: 'Unload' })) return;
          ev.target.disabled = true;
          const r = await post('unload', { server: srv.server, instance: i.id });
          ev.target.textContent = r.ok ? 'Unloaded' : 'Could not unload';
        } }, 'Unload') : null;
        const lms = !swap ? h('details', { class: 'lms-only' }, h('summary', {}, 'Settings only the LM Studio app can change'),
          h('div', { class: 'table-box' }, h('table', { class: 'plain ml-table' }, h('thead', {}, h('tr', {}, ['Setting', 'Set it to', 'Why'].map((t) => h('th', {}, t)))),
            h('tbody', {}, (srv.advice || []).map((a) => h('tr', {}, h('td', {}, a.setting), h('td', {}, h('strong', {}, a.value)), h('td', {}, a.why))))))) : null;
        out.push(box({ id: `loaded-${k++}`, title: modelName(m.name), cols: 12, sub: addr, why: first && !out.length && notes.length ? notes : null, cls: 'ml-loaded-box',
          acts: [tag(ours ? `Used by ${ours.agents.map((a) => names[a] || cap(a)).join(', ')}` : 'Not used by any agent', ours ? 'ok' : ''),
            ...(canChange && Object.keys(srv.want).length ? [restartButton(srv, 'btn small')] : []), ...(unload ? [unload] : [])],
          body: [h('div', { class: 'm-facts' }, ...cells), after, lms] }).node);
      }
    }
    return out;
  }
  function paintStructure() {
    const servers = (loc && loc.servers) || [];
    const al = [];
    servers.forEach((srv) => {
      if (!srv.up) al.push(alertRow({ lead: srv.title || 'Not answering', rest: srv.error || 'The model server is off, or that PC is busy.', level: 'bad' }));
      for (const c of srv.checks || []) if (c.level === 'warn') {
        const s = splitCheck(c.text);
        al.push(alertRow({ ...s, action: canChange && Object.keys(srv.want).length ? (pcManaged ? (admin ? h('a', { class: 'btn small ghost', href: '#/models/manage' }, 'Set it on Manage ›') : null) : restartButton(srv, 'btn small')) : null }));
      }
      const lv = srv.up && srv.loaded && srv.loaded[0] && srv.loaded[0].live;
      if (lv && lv.metrics_on === false) al.push(alertRow({ lead: 'No speed figures.', rest: 'llama-server has no --metrics.',
        why: 'Add --metrics to llama-server\'s command in config.yaml, then restart the model.' }));
    });
    alerts.replaceChildren(...al);
    loadedSlot.replaceChildren(...servers.flatMap((s, n) => loadedPanels(s, n === 0)));
    if (!servers.length) loadedSlot.replaceChildren();
  }
  // The live figures change every poll; the rest of the answer rarely: only that decides whether the panels are drawn again.
  const keyOf = (d) => JSON.stringify(d, (k, v) => (k === 'live' || k === 'queue' || k === 'speed' ? undefined : v));

  async function loadLocal() {
    const d = await getJSON('/api/v2/models/local');
    if (!alive) return;
    loc = d; canChange = !!d.can_change;
    const key = keyOf(d);
    if (key !== structKey) { structKey = key; paintStructure(); }
    paintTiles();
  }
  async function loadSeries() {
    const d = await getJSON('/api/v2/models/series?range=1h');
    if (!alive) return;
    ser = { S: d.series || {} };
    if (sync.start !== d.start || sync.end !== d.end || sync.step !== d.step) sync.setRange({ start: d.start, end: d.end, step: d.step });
    if (sync.pinned) return;
    for (const m of M) { m.c.update({ series: { [m.key]: ser.S[m.key] || [] } }); const v = last(ser.S[m.key]); m.now.textContent = isNum(v) ? m.fmt(v) : '–'; }
    paintTiles();
  }
  async function tick() {
    if (!alive || busy) return;
    busy = true;
    const mine = ++seq;
    const [a] = await Promise.allSettled([loadLocal(), loadSeries()]);
    busy = false;
    if (!alive || mine !== seq) return;
    if (a.status === 'fulfilled') { lastAt = Date.now(); onSeen(lastAt); }
  }
  const schedule = () => { clearTimeout(timer); timer = setTimeout(async () => { if (document.visibilityState === 'visible') await tick(); if (alive) schedule(); }, EVERY); };
  const onVisible = () => { if (document.visibilityState === 'visible' && alive && Date.now() - lastAt > EVERY) tick(); };

  // ---- services: models.js hands over what /api/v2/models says (the model server first, then the services) ----
  function setStatus(d) {
    status = d && d.status;
    if (!status) return;
    const server = status.model_server, svc = status.services || [];
    const items = [...(server ? [{ name: 'Model server', what: server.ready ? 'answers the agents' : server.up ? 'loading its model' : '', up: !!server.up }] : []), ...svc];
    const down = svc.filter((s) => !s.up);
    T.svc.update(down.length ? { value: `${down.length} down`, unit: '', tone: 'bad', sub: down.map((s) => s.name).join(', '), delta: null }
      : { value: `${svc.length} of ${svc.length}`, unit: 'up', tone: null, sub: null, delta: null });
    svcBox.setSub(`${svc.length - down.length} of ${svc.length} up`);
    svcCells.replaceChildren(...items.map((s) => h('div', { class: `ml-svc${s.up ? '' : ' down'}` }, h('span', { class: `m-dot${s.up ? '' : ' bad'}`, 'aria-hidden': 'true' }),
      h('div', { class: 'ml-svc-t' }, h('b', {}, s.name), s.what ? h('span', {}, s.what) : null), h('span', { class: 'ml-svc-s' }, s.up ? 'Up' : 'Down'))));
  }

  return {
    node, setStatus,
    start() { document.addEventListener('visibilitychange', onVisible); tick(); schedule(); },
    stop() { alive = false; clearTimeout(timer); document.removeEventListener('visibilitychange', onVisible); queue.stop(); sync.destroy(); },
  };
}
