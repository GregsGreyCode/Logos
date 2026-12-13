// Models › Manage › Cost (13 Dec, the plan's chunk 7; moved out of models.js): "Local vs cloud" (the electricity the model PC used,
// against what Claude would have cost, and the prices that work it out) and, when a paid provider answers, the month's spend and the
// requests and spend per day. Admin-only: Manage is. Names and labels from the server only ever become text.
import { h, api, getJSON, formSheet } from './util.js';
import { statTile, statStrip, rankedBars, timeSync, timeChart, tableView } from './charts.js';
import { panel } from './models-ui.js';

const PROVIDER_NAMES = { anthropic: 'Claude Advisor (Anthropic)', openrouter: 'OpenRouter', openai: 'OpenAI' };
export const usd = (n) => (n > 0 && n < 0.01 ? '< $0.01' : `$${Number(n || 0).toFixed(2)}`);
export const count = (n) => Number(n || 0).toLocaleString();
// 4.6M, 159K: the same in every browser language (some write "4.6m").
export function compact(n) {
  const v = Number(n || 0);
  for (const [d, u] of [[1e9, 'B'], [1e6, 'M'], [1e3, 'K']]) {
    if (Math.abs(v) >= d) return `${(v / d).toFixed(v / d >= 100 ? 0 : 1).replace(/\.0$/, '')}${u}`;
  }
  return String(Math.round(v));
}
export function money(n, cur) {
  const v = Number(n || 0);
  const f = (x) => { try { return x.toLocaleString([], { style: 'currency', currency: cur }); } catch (e) { return `${x.toFixed(2)} ${cur}`; } };
  return v !== 0 && Math.abs(v) < 0.005 ? `< ${f(0.01)}` : f(v);
}
const hours = (s) => (s >= 3600 ? `${(s / 3600).toFixed(1)} h` : `${Math.round(s / 60)} min`);
const short = (label) => label.replace(/^Claude /, '');
const day = (iso) => new Date(`${iso}T12:00:00Z`).toLocaleDateString([], { day: 'numeric', month: 'short' });

// What each agent used this month, from the model gateway's own records (the guard cannot tell agents apart): ranked bars.
function agentShares(agents) {
  const rows = (agents || []).map((a) => {
    const local = (a.models || []).filter((m) => m.kind === 'local');
    return { name: a.display_name, in: local.reduce((s, m) => s + (m.prompt_tokens || 0), 0), out: local.reduce((s, m) => s + (m.completion_tokens || 0), 0) };
  }).filter((r) => r.in + r.out > 0);
  const all = rows.reduce((s, r) => s + r.in + r.out, 0);
  if (!all) return null;
  const bars = rankedBars({ label: 'By agent this month', rows: rows.sort((a, b) => b.in + b.out - a.in - a.out).map((r) => ({ name: r.name, value: r.in + r.out,
    text: `${compact(r.in)} in · ${compact(r.out)} out · ${Math.round(((r.in + r.out) / all) * 100)} %` })) });
  return h('div', { class: 'cost-agents' }, h('h4', {}, 'By agent this month'), bars.node);
}

// The prices in one visible line, with Change opening them in a form sheet (util.js; 3 Dec: Cancel and Save always in view).
function settingsLine(s, repaint) {
  const open = () => {
    const field = (label, attrs) => h('label', {}, h('span', { class: 'when' }, label), h('input', attrs));
    const form = h('div', { class: 'cost-form' },
      field(`Electricity per kWh (${s.currency})`, { type: 'number', name: 'price', min: 0, max: 10, step: 0.001, value: s.price_per_kwh, inputmode: 'decimal' }),
      field('Currency', { type: 'text', name: 'currency', maxlength: 3, value: s.currency, autocapitalize: 'characters' }),
      field(`${s.currency} per US dollar`, { type: 'number', name: 'usd_rate', min: 0.0001, step: 0.0001, value: s.usd_rate, inputmode: 'decimal' }),
      field('GPU idle baseline (watts)', { type: 'number', name: 'baseline', min: 0, max: 2000, step: 1, value: s.baseline_watts ?? '', inputmode: 'numeric',
        placeholder: s.idle_measured_watts != null ? `measured ${Math.round(s.idle_measured_watts)}` : '0' }));
    const v = (n) => form.querySelector(`[name="${n}"]`).value;
    formSheet({ title: 'Prices and settings', cls: 'cost-sheet', focus: form.querySelector('input'),
      body: [form, h('p', { class: 'when' }, 'Idle baseline: what the GPU draws with no model loaded. Empty uses the one measured; 0 counts every watt.')],
      onSave: async () => {
        const r = await api('/api/v2/models/local-cost', { method: 'PUT', body: {
          price_per_kwh: Number(v('price')), currency: v('currency'), usd_rate: Number(v('usd_rate')), baseline_watts: v('baseline') === '' ? null : Number(v('baseline')) } });
        const b = await r.json().catch(() => ({}));
        if (!r.ok) return b.error || 'Could not save.';
        repaint();
        return true;
      } });
  };
  const now = [`${s.price_per_kwh} ${s.currency} per kWh`, `${s.usd_rate} ${s.currency} per US dollar`,
    s.baseline_watts != null ? `idle ${s.baseline_watts} W` : (s.idle_measured_watts != null ? `idle ${Math.round(s.idle_measured_watts)} W (measured)` : '')].filter(Boolean).join(' · ');
  return h('div', { class: 'cost-settings mk-set' }, h('span', { class: 'cost-now' }, now), h('button', { type: 'button', class: 'btn ghost small cost-change', onclick: open }, 'Change prices'));
}

function localVsCloud(c, agents, state, redraw, refresh) {
  const cur = c.settings.currency;
  const periods = [['today', 'Today'], ['this_month', 'This month'], ['all', c.since ? `Since ${new Date(c.since).toLocaleDateString([], { day: 'numeric', month: 'short' })}` : 'Since tracking began']];
  const p = c[state.period] || c.today;
  // The period: the page's segmented control (13 Dec; class cost-periods kept for the screen checks)
  const tabs = h('div', { class: 'act-range cost-periods', role: 'group', 'aria-label': 'Period' }, periods.map(([k, label]) => h('button', {
    type: 'button', class: `act-seg${state.period === k ? ' on' : ''}`, 'aria-pressed': String(state.period === k), onclick: () => { state.period = k; redraw(); } }, label)));
  const t = p.tokens, e = p.energy;
  const cachedPct = t.prompt ? Math.round((t.cached / t.prompt) * 100) : 0;
  const strip = statStrip([
    statTile({ label: 'Tokens in', value: compact(t.prompt), delta: p.cache_measured ? `${cachedPct} % reused from the cache` : 'cache not measured: counted as not cached' }),
    statTile({ label: 'Tokens out', value: compact(t.completion) }),
    statTile({ label: 'Requests', value: count(p.requests), delta: p.busy_s ? `${hours(p.busy_s)} answering` : null }),
    statTile({ label: 'Electricity', value: money(p.local.total, cur), delta: p.energy_measured
      ? `${e.answering_kwh.toFixed(2)} kWh answering (${money(p.local.answering, cur)}) · ${e.loaded_kwh.toFixed(2)} kWh kept loaded (${money(p.local.loaded, cur)})` : 'no GPU power readings yet' })]);
  const verdict = (x) => (x.saved >= 0
    ? h('span', { class: 'ok' }, `saves ${money(x.saved, cur)}`)
    : h('span', { class: 'bad' }, `${money(-x.saved, cur)} cheaper on ${short(x.label)}`));
  // This month with a projection (9 Dec): the month's end is two columns of the same table, electricity at home as its first row.
  const proj = c.projected && state.period === 'this_month' ? c.projected : null;
  const month = proj ? c.month.split(' ')[0] : '';
  const then = proj ? new Map(proj.cloud.map((x) => [x.model, x])) : null;
  const table = h('table', { class: `plain cost-table${proj ? ' cost-month' : ''}` },
    h('thead', {}, h('tr', {}, h('th', {}, proj ? '' : 'On Claude'), h('th', { class: 'num' }, proj ? 'So far' : 'Would cost'),
      proj ? h('th', { class: 'num cost-then', title: `Carries on the last ${proj.from_days} days` }, `By end of ${month}`) : null,
      h('th', { class: 'num' }, proj ? 'Against home by then' : 'Against local'))),
    h('tbody', {},
      proj ? h('tr', { class: 'cost-home' }, h('td', {}, 'At home (electricity)'), h('td', { class: 'num' }, money(p.local.total, cur)),
        h('td', { class: 'num cost-then' }, money(proj.local, cur)), h('td', { class: 'num' }, '')) : null,
      p.cloud.map((x) => h('tr', { 'data-model': x.model }, h('td', {}, short(x.label)),
        h('td', { class: 'num' }, money(x.cost, cur)),
        proj ? h('td', { class: 'num cost-then' }, then.has(x.model) ? money(then.get(x.model).cost, cur) : '') : null,
        h('td', { class: 'num' }, verdict(proj && then.has(x.model) ? then.get(x.model) : x))))));
  const haiku = (c.prices.models || []).find((m) => (m.assumed || []).includes('cache_read'));
  const notes = h('ul', { class: 'plain cost-notes when' },
    h('li', {}, 'Local cost is the GPU\'s electricity only: not the PC\'s other parts or the hardware.'),
    h('li', {}, `Claude list prices (${c.prices.as_of}) at ${c.settings.usd_rate} ${cur} per dollar; cached tokens at the cache-read price, the cache-write premium left out.`),
    haiku ? h('li', {}, `${short(haiku.label)}'s cache-read price is not published: assumed 10 % of its input price. Prompts over ${count(haiku.long.over)} tokens use its higher rates.`) : null,
    c.settings.baseline_used ? h('li', {}, `${Math.round(c.settings.baseline_used)} W of GPU idle draw is left out (${c.settings.baseline_from === 'setting' ? 'set below' : 'measured with no model loaded'}).`) : null);
  return panel({ id: 'cost', title: 'Local vs cloud', cols: 12, sub: 'what running at home saves', why: notes, acts: [tabs], label: 'Local vs cloud',
    body: [h('div', { class: 'm-cost-body mk-cost' }, strip, h('div', { class: 'table-box' }, table)),
      state.period === 'this_month' ? agentShares(agents) : null, settingsLine(c.settings, refresh)] });
}

// The paid side (only when a paid provider answers): the month in tiles, and requests and spend per day as columns.
function paidPanels(d) {
  const totals = panel({ id: 'totals', title: 'All agents this month', cols: 12, sub: `${usd(d.total.month_usd)} spent`, label: 'Totals',
    body: [statStrip([statTile({ label: 'Spent', value: usd(d.total.month_usd), delta: `of ${usd(d.total.limit_usd)} in limits` }),
      statTile({ label: 'Projected month end', value: usd(d.total.projected_usd) }),
      // Names people know, not provider ids ("anthropic" is the Claude Advisor's spend, 23 Nov).
      ...d.providers.map((p) => statTile({ label: p.kind === 'local' ? 'Local model' : PROVIDER_NAMES[p.provider] || p.provider, value: p.kind === 'local' ? 'Free' : usd(p.usd), delta: `${count(p.requests)} requests` }))])] });
  const days = d.daily || [];
  if (!days.length) return [totals];
  const at = (iso) => new Date(`${iso}T12:00:00`).getTime() / 1000;
  const sync = timeSync({ start: at(days[0].date) - 43200, end: at(days[days.length - 1].date) + 43200, step: 86400, fmtTime: (t) => day(new Date(t * 1000 + 43200000).toISOString().slice(0, 10)) });
  const reqs = timeChart(sync, { label: 'Requests per day over the last 30 days, local and paid', kind: 'columns', fmt: (v) => String(Math.round(v)), series: [
    { key: 'local', name: 'Local (free)', cls: 'cat-1', values: days.map((x) => x.local) }, { key: 'paid', name: 'Paid', cls: 'cat-2', values: days.map((x) => x.paid) }] });
  const over = panel({ id: 'overtime', title: 'Requests per day', cols: (d.daily || []).some((x) => Number(x.usd) > 0) ? 6 : 12, sub: 'last 30 days', acts: [tableView(reqs)], label: 'Over time', body: [reqs.node] });
  const out = [totals, over];
  // An empty chart when nothing was paid says less than one line (23 Nov).
  if (days.some((x) => Number(x.usd) > 0)) {
    const spend = timeChart(sync, { label: 'Paid spend per day over the last 30 days', kind: 'columns', fmt: (v) => usd(v), series: [{ key: 'usd', name: 'Spend', cls: 'cat-2', values: days.map((x) => x.usd) }] });
    out.push(panel({ id: 'spend', title: 'Paid spend per day', cols: 6, sub: 'last 30 days', acts: [tableView(spend)], body: [spend.node] }));
  }
  return out;
}

// The panels of the Cost row. c: GET /api/v2/models/local-cost (or null); d: GET /api/v2/models; state: { period } kept across redraws.
// The local-vs-cloud panel is drawn again in place when the period changes (its wrapper takes no box of its own).
export function costPanels({ c, d, state }) {
  const out = [];
  if (c && c.today) {
    const home = h('div', { class: 'md-wrap' });
    const draw = () => home.replaceChildren(localVsCloud(c, d.agents, state, draw, async () => {
      try { c = await getJSON('/api/v2/models/local-cost'); } catch (e) { /* keep the last figures */ }
      draw();
    }).node);
    draw();
    out.push({ node: home });
  }
  if (d.total) out.push(...paidPanels(d));
  return out;
}
