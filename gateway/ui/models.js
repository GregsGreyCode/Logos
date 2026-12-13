// Models screen: is everything that answers up, who answers each agent right now, and what
// the paid fallbacks have cost this month. All figures come from the model gateway's records.
import { h, getJSON, api, none, loading, modelName, formSheet } from './util.js';
import { modelPc, pcLinked } from './model-pc.js';
import { testingGround } from './testing-ground.js';
import { speakerTestsCard } from './speaker-tests.js';
import { tip } from './setting.js';
import { getPref, setPref } from './prefs.js';
import { weekBlocks } from './models-week.js';
const PROVIDER_NAMES = { anthropic: 'Claude Advisor (Anthropic)', openrouter: 'OpenRouter', openai: 'OpenAI' };

const NS = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs = {}, ...kids) => {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) el.setAttribute(k, v);
  el.append(...kids.flat().filter((k) => k != null));
  return el;
};

const usd = (n) => (n > 0 && n < 0.01 ? '< $0.01' : `$${Number(n || 0).toFixed(2)}`);
const count = (n) => Number(n || 0).toLocaleString();
const dayLabel = (iso) => new Date(`${iso}T12:00:00Z`).toLocaleDateString([], { day: 'numeric', month: 'short' });

function ago(iso) {
  if (!iso) return '';
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (mins < 2) return 'just now';
  if (mins < 60) return `${mins} minutes ago`;
  if (mins < 48 * 60) return `${Math.round(mins / 60)} hours ago`;
  return `${Math.round(mins / 1440)} days ago`;
}

// Clean axis steps: 0 .. top in four steps of 1, 2, 2.5 or 5 times a power of ten.
function axis(max, money) {
  if (max <= 0) return { top: money ? 0.01 : 4, ticks: money ? [0, 0.01] : [0, 2, 4] };
  const raw = max / 4;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * pow).find((s) => s >= raw);
  const whole = money ? step : Math.max(1, Math.ceil(step));
  const ticks = [];
  for (let v = 0; v < max + whole - 1e-12 && ticks.length < 6; v += whole) ticks.push(v);
  return { top: ticks[ticks.length - 1], ticks };
}

// A column chart of one value per day. `series` is [{ key, label, cls }]; more than one stacks.
// Hovering or focusing a day shows its figures; the same numbers are in the table underneath.
function columns(days, series, { money = false, label }) {
  const W = 520, H = 220, L = 44, R = 8, T = 12, B = 26;
  const totals = days.map((d) => series.reduce((s, x) => s + (d[x.key] || 0), 0));
  const { top, ticks } = axis(Math.max(...totals, 0), money);
  const slot = (W - L - R) / days.length;
  const bar = Math.min(24, Math.max(4, slot - 4));
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const fmt = (v) => (money ? `$${v < 1 ? v.toFixed(2) : v.toFixed(v % 1 ? 1 : 0)}` : count(v));
  const tip = h('div', { class: 'chart-tip', role: 'status', hidden: true });
  const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': label, class: 'chart' });

  for (const t of ticks) {
    root.append(svg('line', { x1: L, x2: W - R, y1: y(t), y2: y(t), class: t === 0 ? 'axis' : 'grid' }),
      svg('text', { x: L - 8, y: y(t) + 4, 'text-anchor': 'end', class: 'tick' }, fmt(t)));
  }
  days.forEach((d, i) => {
    const cx = L + slot * i + slot / 2;
    if (i % 7 === 1 || i === days.length - 1) {
      root.append(svg('text', { x: cx, y: H - 8, 'text-anchor': i === days.length - 1 ? 'end' : 'middle', class: 'tick' },
        dayLabel(d.date)));
    }
    let base = 0;
    const present = series.filter((s) => (d[s.key] || 0) > 0);
    present.forEach((s, n) => {
      const v = d[s.key];
      const y0 = y(base), y1 = y(base + v);
      const gap = n > 0 ? 2 : 0;                      // surface gap between stacked segments
      const height = Math.max(1, y0 - y1 - gap);
      const topMost = n === present.length - 1;
      const r = topMost ? Math.min(4, height) : 0;    // rounded data end, square at the baseline
      const x = cx - bar / 2, yb = y0 - gap, yt = yb - height;
      root.append(svg('path', { class: `mark ${s.cls}`,
        d: `M${x},${yb} V${yt + r} Q${x},${yt} ${x + r},${yt} H${x + bar - r} Q${x + bar},${yt} ${x + bar},${yt + r} V${yb} Z` }));
      base += v;
    });
    // A hit target the full height of the plot: easier than aiming at a short bar.
    const hit = svg('rect', { x: L + slot * i, y: T, width: slot, height: H - T - B, class: 'hit', tabindex: 0,
      'aria-label': `${dayLabel(d.date)}: ${series.map((s) => `${s.label} ${fmt(d[s.key] || 0)}`).join(', ')}` });
    const show = () => {
      tip.replaceChildren(h('strong', {}, dayLabel(d.date)),
        ...series.map((s) => h('span', {}, series.length > 1 ? h('i', { class: `swatch ${s.cls}` }) : null,
          `${series.length > 1 ? `${s.label}: ` : ''}${fmt(d[s.key] || 0)}`)));
      tip.hidden = false;
      tip.style.left = `${Math.min(88, Math.max(12, (cx / W) * 100))}%`;
    };
    const hide = () => { tip.hidden = true; };
    hit.addEventListener('pointerenter', show); hit.addEventListener('pointerleave', hide);
    hit.addEventListener('focus', show); hit.addEventListener('blur', hide);
    root.append(hit);
  });
  const legend = series.length > 1 ? h('div', { class: 'legend' },
    series.map((s) => h('span', {}, h('i', { class: `swatch ${s.cls}` }), s.label))) : null;
  return h('div', { class: 'chart-box' }, legend, h('div', { class: 'chart-wrap' }, root, tip));
}

// 7 Dec, the page laid out with intent: figures to read at a glance are large, with what explains them small beneath;
// settings are a quiet list beside them. The first part of a value ("14.8 of 16.0 GB · 61 °C") is the figure, the rest
// and the note go under it. The words and their order are as they were in the plain list: the " · " between them is
// kept for whoever reads the text, and not drawn. bar: 0 to 1, a thin meter under the figure.
function stats(rows, cls = '') {
  return h('dl', { class: `facts m-stats ${cls}`.trim() }, rows.map(([k, v, note, bar]) => {
    const parts = String(v).split(' · ');
    const under = [...parts.slice(1), note].filter(Boolean).join(' · ');
    return h('div', { class: 'm-stat' }, h('dt', {}, k), h('dd', {}, h('span', { class: 'm-val' }, parts[0]),
      bar != null ? h('span', { class: `m-bar${bar >= 0.9 ? ' hot' : ''}`, 'aria-hidden': 'true' }, h('i', { style: `width:${Math.round(Math.min(1, Math.max(0, bar)) * 100)}%` })) : null,
      under ? h('span', { class: 'm-sep' }, ' · ') : null, under ? h('span', { class: 'm-sub' }, under) : null));
  }));
}
function meter(used, limit) {
  const pct = limit > 0 ? Math.min(100, (used / limit) * 100) : 0;
  return h('div', { class: 'meter', role: 'img', 'aria-label': `${usd(used)} of ${usd(limit)} used` },
    h('div', { class: `meter-fill ${pct >= 100 ? 'full' : ''}`, style: `width:${pct}%` }));
}

// "Who answers" without a paid provider (11 Dec, rebuilt as the rest of Logos is: a row each, the answer at the right,
// the explanation behind an ⓘ, and only the household's own agents: the model tests' agent stood in it too).
function whoAnswers(agents) {
  const own = agents.filter((a) => !a.test);
  const how = tip('who answers', 'Every agent answers on the home server: nothing is sent out or spent.');
  const row = (a) => {
    const c = a.current;
    return h('li', { class: 'm-agent', 'data-agent': a.name || '' },
      h('div', { class: 'm-agent-top' }, h('strong', {}, a.display_name),
        h('span', { class: `status ${a.now.kind === 'none' ? 'down' : a.now.kind === 'local' ? 'up' : 'paid'}` }, a.now.label)),
      h('div', { class: 'when m-agent-last' }, c ? `${modelName(c.model)} · ${ago(c.last_call)}` : 'No answers yet'));
  };
  return h('section', { 'aria-label': 'Agents' }, h('div', { class: 'card' },
    h('h2', { class: 'm-card-head' }, 'Who answers ', how.btn), how.more,
    own.length ? h('ul', { class: 'm-agents' }, own.map(row)) : none('No agents yet.')));
}

// ── Local vs cloud (28 Nov): the electricity the model PC used, against what Claude would have cost ──

// 4.6M, 159K: the same in every browser language (some write "4.6m").
function compact(n) {
  const v = Number(n || 0);
  for (const [d, u] of [[1e9, 'B'], [1e6, 'M'], [1e3, 'K']]) {
    if (Math.abs(v) >= d) return `${(v / d).toFixed(v / d >= 100 ? 0 : 1).replace(/\.0$/, '')}${u}`;
  }
  return String(Math.round(v));
}
function money(n, cur) {
  const v = Number(n || 0);
  const f = (x) => { try { return x.toLocaleString([], { style: 'currency', currency: cur }); } catch (e) { return `${x.toFixed(2)} ${cur}`; } };
  return v !== 0 && Math.abs(v) < 0.005 ? `< ${f(0.01)}` : f(v);
}
const hours = (s) => (s >= 3600 ? `${(s / 3600).toFixed(1)} h` : `${Math.round(s / 60)} min`);
const short = (label) => label.replace(/^Claude /, '');

// What each agent used this month, from the model gateway's own records (the guard cannot tell agents apart).
function agentShares(agents) {
  const rows = (agents || []).map((a) => {
    const local = (a.models || []).filter((m) => m.kind === 'local');
    return { name: a.display_name, in: local.reduce((s, m) => s + (m.prompt_tokens || 0), 0), out: local.reduce((s, m) => s + (m.completion_tokens || 0), 0) };
  }).filter((r) => r.in + r.out > 0);
  const all = rows.reduce((s, r) => s + r.in + r.out, 0);
  if (!all) return null;
  return h('div', { class: 'cost-agents' }, h('h3', {}, 'By agent this month'),
    h('ul', { class: 'plain' }, rows.sort((a, b) => b.in + b.out - a.in - a.out).map((r) => h('li', {},
      h('strong', {}, r.name), ` ${compact(r.in)} in · ${compact(r.out)} out`,
      h('span', { class: 'when' }, ` · ${Math.round(((r.in + r.out) / all) * 100)} %`)))));
}

function costSettings(s, repaint) {
  // The values in a line; Change opens them in a form sheet (util.js; 3 Dec: Cancel and Save always in view).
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
  return h('details', { class: 'cost-settings' }, h('summary', {}, 'Prices and settings'),
    h('p', { class: 'when cost-now' }, now, ' ', h('button', { type: 'button', class: 'linkish cost-change', onclick: open }, 'Change')));
}

function localVsCloud(c, agents, state, redraw, refresh) {
  const cur = c.settings.currency;
  const periods = [['today', 'Today'], ['this_month', 'This month'], ['all', c.since ? `Since ${new Date(c.since).toLocaleDateString([], { day: 'numeric', month: 'short' })}` : 'Since tracking began']];
  const p = c[state.period] || c.today;
  const tabs = h('div', { class: 'cost-periods', role: 'group', 'aria-label': 'Period' }, periods.map(([k, label]) => h('button', {
    type: 'button', class: 'btn small', 'aria-pressed': String(state.period === k), onclick: () => { state.period = k; redraw(); } }, label)));
  const t = p.tokens, e = p.energy;
  const cachedPct = t.prompt ? Math.round((t.cached / t.prompt) * 100) : 0;
  const facts = [
    ['Tokens in', compact(t.prompt), p.cache_measured ? `${cachedPct} % reused from the cache` : 'cache not measured: counted as not cached'],
    ['Tokens out', compact(t.completion), ''],
    ['Requests', count(p.requests), p.busy_s ? `${hours(p.busy_s)} answering` : ''],
    ['Electricity', money(p.local.total, cur), p.energy_measured
      ? `${e.answering_kwh.toFixed(2)} kWh answering (${money(p.local.answering, cur)}) · ${e.loaded_kwh.toFixed(2)} kWh kept loaded (${money(p.local.loaded, cur)})`
      : 'no GPU power readings yet'],
  ];
  const verdict = (x) => (x.saved >= 0
    ? h('span', { class: 'ok' }, `saves ${money(x.saved, cur)}`)
    : h('span', { class: 'bad' }, `${money(-x.saved, cur)} cheaper on ${short(x.label)}`));
  // This month with a projection (9 Dec: "why do we have projected for december in text rather than something
  // useful?"): the month's end is two columns of the same table, electricity at home as its first row, so each
  // Claude model's cost by then sits beside what home will have cost and what that saves.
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
  const how = tip('how this is worked out', notes);
  return h('section', { 'aria-label': 'Local vs cloud' },
    h('div', { class: 'card cost-card' },
      h('div', { class: 'm-card-head' }, h('div', {}, h('p', { class: 'label' }, 'Local vs cloud'), h('h2', {}, 'What running at home saves ', how.btn)), tabs),
      how.more,
      h('div', { class: 'm-cost-body' }, stats(facts), h('div', { class: 'table-box' }, table)),
      state.period === 'this_month' ? agentShares(agents) : null,
      costSettings(c.settings, refresh)));
}

// Keep the reader's place (8 Dec, the owner, on phone and desktop: adding a program and taking it off "moved me
// twice"). The page is drawn anew after every change and every minute; the heading nearest the top of the view is
// found again in the new page (by its words, and which of that wording it was) and put back where it was on screen.
const scroller = (el) => {
  for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
    const o = getComputedStyle(p).overflowY;
    if ((o === 'auto' || o === 'scroll') && p.scrollHeight > p.clientHeight) return p;
  }
  return null;
};
const headings = (root) => [...root.querySelectorAll('h1, h2, h3, h4')];
const keyOf = (el, all) => {
  const words = `${el.tagName}|${el.textContent.trim()}`;
  return `${words}|${all.filter((x) => `${x.tagName}|${x.textContent.trim()}` === words).indexOf(el)}`;
};
export function holdPlace(root, draw) {
  const all = headings(root);
  const shown = all.filter((el) => el.getClientRects().length);
  const top = (el) => el.getBoundingClientRect().top;
  // The first heading in view; else the last one above it (the reader is in its section).
  const anchor = shown.find((el) => top(el) >= 0 && top(el) < window.innerHeight) || shown.filter((el) => top(el) < 0).pop();
  const key = anchor ? keyOf(anchor, all) : null, was = anchor ? top(anchor) : 0;
  draw();
  if (!key) return;
  const now = headings(root), again = now.find((el) => keyOf(el, now) === key);
  if (!again) return;
  const by = top(again) - was;
  if (Math.abs(by) < 1) return;
  const sc = scroller(root);
  if (sc) sc.scrollTop += by; else window.scrollBy(0, by);
}

// Models is three pages (13 Dec, the dashboard redesign): Overview (the charts, models-dash.js), Live (what the model is
// doing now) and Manage (settings, for whoever manages Logos). Their blocks keep their place in this file's fold board:
// each can fold to one line (kept with the login as models_folded); nothing is dragged or resized any more.
const TABS = [['overview', 'Overview', '#/models'], ['live', 'Live', '#/models/live'], ['manage', 'Manage', '#/models/manage']];
const WIDE = new Set(['queue', 'pc', 'cost', 'totals', 'overtime', 'prompt']);          // blocks that take the page's whole width
const kindOf = (id) => (id.startsWith('server-') ? 'server' : id);

// A block folded to one line, with what it says now; the small fold button in its corner and the folded line itself open it again.
function foldBoard() {
  const node = h('div', { class: 'm-board' });
  const blocks = new Map();
  let folded = new Set(getPref('models_folded', []) || []);
  const keep = () => setPref('models_folded', [...folded]).catch(() => {});
  function show(b, id) {
    const isFolded = folded.has(id);
    b.el.classList.toggle('arr-folded', isFolded);
    if (b.inner) b.inner.hidden = isFolded;
    b.row.hidden = !isFolded;
    b.quick.hidden = isFolded;
    b.quick.setAttribute('aria-label', `Fold to one line: ${b.name}`);
    if (isFolded) b.row.replaceChildren(h('strong', {}, b.name), h('span', { class: 'arr-fold-sum' }, b.summary || ''), h('span', { class: 'arr-fold-open', 'aria-hidden': 'true' }, '⌄'));
    b.row.setAttribute('aria-label', `Show ${b.name}`);
  }
  function fold(id, v) {
    if (v) folded.add(id); else folded.delete(id);
    keep();
    const b = blocks.get(id);
    if (b) show(b, id);
  }
  return {
    node,
    set(list) {
      const now = list.filter((b) => b && b.node);
      for (const [id, b] of [...blocks]) if (!now.some((g) => g.id === id)) { b.el.remove(); blocks.delete(id); }
      now.forEach((g, i) => {
        let b = blocks.get(g.id);
        if (!b) {
          b = { el: h('div', { class: `arr-block m-block${WIDE.has(kindOf(g.id)) ? ' wide' : ''}`, 'data-widget': g.id }) };
          b.row = h('button', { type: 'button', class: 'arr-fold-row', hidden: true, onclick: () => fold(g.id, false) });
          b.quick = h('button', { type: 'button', class: 'arr-quick-fold', title: 'Fold to one line', onclick: () => fold(g.id, true) }, '⌃');
          b.el.append(b.row, b.quick);
          blocks.set(g.id, b);
        }
        b.name = g.name; b.summary = g.summary || '';
        if (b.inner !== g.node) { if (b.inner) b.inner.replaceWith(g.node); else b.el.append(g.node); b.inner = g.node; }
        if (node.children[i] !== b.el) node.insertBefore(b.el, node.children[i] || null);
        show(b, g.id);
      });
    },
  };
}

export async function modelsView(root, rest = []) {
  let alive = true;
  let timer = null;
  let dash = null;
  const costState = { period: 'today' };
  const title = () => h('h1', {}, 'Models', h('span', { class: 'beta-tag' }, 'Beta'));
  root.replaceChildren(h('div', { class: 'page models-page' }, title(), loading()));
  let d;
  try { d = await getJSON('/api/v2/models'); } catch (e) {
    root.replaceChildren(h('div', { class: 'page models-page' }, title(), h('div', { class: 'notice' }, 'Could not load the model status.')));
    return null;
  }
  if (!alive) return null;
  const admin = !!d.all_agents;
  let tab = rest[0] === 'live' ? 'live' : rest[0] === 'manage' ? 'manage' : 'overview';
  if (tab === 'manage' && !admin) { tab = 'overview'; history.replaceState(history.state, '', '#/models'); }   // Manage is for whoever manages Logos
  const tabs = h('div', { class: 'act-range m-tabs', role: 'group', 'aria-label': 'Models pages' },
    TABS.filter(([k]) => k !== 'manage' || admin).map(([k, word, href]) => h('a', { class: `act-seg m-tab${k === tab ? ' on' : ''}`, href, 'data-tab': k,
      ...(k === tab ? { 'aria-current': 'page' } : {}) }, word)));
  const head = h('header', { class: 'page-band m-head' }), tools = h('div', { class: 'm-tools' }), notice = h('div', { class: 'notice', hidden: true });
  const down = h('div', { class: 'm-down', role: 'status', hidden: true });      // 13 Dec: shown on every tab, only while something is down
  let live = null;
  const board = foldBoard();
  const page = h('div', { class: `page models-page m-${tab}` }, head, tools, down, notice);
  // The names people know ("Gary's agent"), not usernames: the models page's own list, and the agents this person can see.
  const names = Object.fromEntries((d.agents || []).map((a) => [a.name, a.display_name]));
  try { const a = await getJSON('/api/v2/agents'); for (const x of [...(a.agents || []), ...(a.others || [])]) if (x.display_name && !names[x.name]) names[x.name] = x.display_name; } catch (e) { /* the usernames, capitalised */ }

  async function blocksManage(d) {
    const pc = await modelPc(() => paint());
    if (!alive) return [];
    const ground = await testingGround(() => paint());     // weekly model tests at night (7 Dec)
    const speaker = await speakerTestsCard();              // 13 Dec: the way into Speaker › Tests, for who may open it
    if (!alive) return [];
    const paidOn = d.paid_providers.length > 0;
    const rows = d.agents.map((a) => {
      const last = a.current
        ? `${a.current.kind === 'local' ? 'Local' : a.current.provider} · ${modelName(a.current.model)}, ${ago(a.current.last_call)}`
        : 'No calls yet';
      const chain = a.fallbacks.length
        ? a.fallbacks.map((f) => `${f.provider} · ${modelName(f.model)}${f.spent_out ? ' (limit spent)' : ''}`).join(', then ')
        : 'None';
      const who = [
        h('td', {}, h('strong', {}, a.display_name), a.test ? h('span', { class: 'when' }, ' test agent') : null),
        h('td', {}, h('span', { class: `status ${a.now.kind === 'none' ? 'down' : a.now.kind === 'local' ? 'up' : 'paid'}` }, a.now.label),
          h('div', { class: 'when' }, `Last answered by: ${last}`),
          a.current && a.current.since ? h('div', { class: 'when' }, `On that one since ${ago(a.current.since)}`) : null)];
      // The brain stays local: without a paid provider there is no fallback, spend or projection to show.
      if (!paidOn) return h('tr', {}, who);
      return h('tr', {}, ...who,
        h('td', {}, chain),
        h('td', { class: 'num' }, h('strong', {}, usd(a.month_usd)), h('span', { class: 'when' }, ` of ${usd(a.limit_usd)}`),
          meter(a.month_usd, a.limit_usd), h('div', { class: 'when' }, `${usd(a.left_usd)} left`)),
        h('td', { class: 'num' }, h('span', { class: a.over ? 'bad strong' : '' }, usd(a.projected_usd)),
          a.over ? h('div', { class: 'bad' }, 'Over the limit: paid answers would stop before month end') : null));
    });
    // Paid: how the projection is made, behind the ⓘ. Local only: what stays at home, in view (privacy).
    const how = paidOn ? tip('the projection', 'It carries on the last 7 days, hour by hour, since paid answers cluster when the local model is off.') : null;
    const who = paidOn ? h('section', { 'aria-label': 'Agents' },
      h('h2', { class: 'label' }, `Who answers, and spend in ${d.month} `, how.btn), how.more,
      h('div', { class: 'table-box' }, h('table', { class: 'plain wide' },
        h('thead', {}, h('tr', {}, ['Agent', 'Answering now', 'Paid fallback', 'Spent this month', 'Projected month end'].map((t, i) => h('th', { class: i > 2 ? 'num' : '' }, t)))),
        h('tbody', {}, rows))))
      : whoAnswers(d.agents);
    const own = d.agents.filter((a) => !a.test), local_n = own.filter((a) => a.now.kind === 'local').length;
    const whoSummary = !own.length ? 'No agents yet' : local_n === own.length ? `${own.length} agent${own.length === 1 ? '' : 's'}, all on the local model`
      : `${local_n} of ${own.length} on the local model`;
    const sections = [
      { id: 'pc', name: 'Model PC', node: pc.node, summary: pc.summary },
      { id: 'pause', name: 'Pause the model', node: pc.pause, summary: 'For games and other programs on the PC' },
      { id: 'ground', name: 'Testing ground', node: ground, summary: ground ? ground.dataset.summary : '' },
      speaker ? { id: 'speaker', name: 'Speaker', node: speaker, summary: speaker.dataset.summary } : null,
      { id: 'who', name: 'Who answers', node: who, summary: whoSummary },
    ];
    let week = null;                                   // the fixed prompt sizes (models-week.js; the rest of the week is on Overview now)
    try { week = await getJSON('/api/v2/models/stats'); } catch (e) { week = null; }
    if (!alive) return [];
    sections.push(...weekBlocks(week, names));
    let c = null;
    try { c = await getJSON('/api/v2/models/local-cost'); } catch (e) { c = null; }
    if (!alive) return [];
    if (c && c.today) {
      const slot = h('div', {});
      const draw = () => slot.replaceChildren(localVsCloud(c, d.agents, costState, draw, async () => {
        try { c = await getJSON('/api/v2/models/local-cost'); } catch (e) { /* keep the last figures */ }
        draw();
      }));
      draw();
      sections.push({ id: 'cost', name: 'Local vs cloud', node: slot, summary: 'What running at home saves' });
    }
    if (d.total) {
      const requestSeries = [{ key: 'local', label: 'Local (free)', cls: 's1' }, { key: 'paid', label: 'Paid', cls: 's2' }];
      const table = h('div', { class: 'table-box', hidden: true }, h('table', { class: 'plain' },
        h('thead', {}, h('tr', {}, ['Day', 'Local requests', 'Paid requests', 'Spend'].map((t, i) => h('th', { class: i ? 'num' : '' }, t)))),
        h('tbody', {}, d.daily.filter((x) => x.local || x.paid).reverse().map((x) => h('tr', {},
          h('td', {}, dayLabel(x.date)), h('td', { class: 'num' }, count(x.local)),
          h('td', { class: 'num' }, count(x.paid)), h('td', { class: 'num' }, usd(x.usd)))))));
      const toggle = h('button', { type: 'button', class: 'linkish', 'aria-expanded': 'false', onclick: () => {
        table.hidden = !table.hidden;
        toggle.setAttribute('aria-expanded', String(!table.hidden));
        toggle.textContent = table.hidden ? 'Show these figures as a table' : 'Hide the table';
      } }, 'Show these figures as a table');
      sections.push(
        { id: 'totals', name: 'All agents this month', summary: `${usd(d.total.month_usd)} spent`, node: h('section', { 'aria-label': 'Totals' },
          h('h2', { class: 'label' }, 'All agents this month'),
          h('div', { class: 'cards tiles' },
            h('div', { class: 'card tile' }, h('p', { class: 'when' }, 'Spent'), h('div', { class: 'figure' }, usd(d.total.month_usd)),
              h('p', { class: 'when' }, `of ${usd(d.total.limit_usd)} in limits`)),
            h('div', { class: 'card tile' }, h('p', { class: 'when' }, 'Projected month end'),
              h('div', { class: 'figure' }, usd(d.total.projected_usd))),
            // Names people know, not provider ids ("anthropic" is the Claude Advisor's spend, 23 Nov).
            d.providers.map((p) => h('div', { class: 'card tile' }, h('p', { class: 'when' }, p.kind === 'local' ? 'Local model' : PROVIDER_NAMES[p.provider] || p.provider),
              h('div', { class: 'figure' }, p.kind === 'local' ? 'Free' : usd(p.usd)),
              h('p', { class: 'when' }, `${count(p.requests)} requests`))))) },
        { id: 'overtime', name: 'Over time', summary: 'Requests and spend per day', node: h('section', { 'aria-label': 'Over time' },
          h('div', { class: 'cards charts' },
            h('div', { class: 'card' }, h('h2', {}, 'Requests per day'),
              columns(d.daily, requestSeries, { label: 'Requests per day over the last 30 days, local and paid' })),
            // An empty chart when nothing was paid says less than one line (23 Nov).
            (d.daily || []).some((x) => Number(x.usd) > 0)
              ? h('div', { class: 'card' }, h('h2', {}, 'Paid spend per day'),
                columns(d.daily, [{ key: 'usd', label: 'Spend', cls: 's2' }], { money: true, label: 'Paid spend per day over the last 30 days' }))
              : h('div', { class: 'card' }, h('h2', {}, 'Paid spend per day'), h('p', { class: 'when' }, 'Nothing paid in the last 30 days.'))),
          toggle, table) });
    }
    return sections;
  }

  // The title band holds the name and the Beta tag; the tool row under it, the pages and (right) the range or the Live mark.
  // 13 Dec: no health chip. What is down shows as one short row under the tool row on every tab (below), and Live has the
  // Services tile and panel (models-live.js).
  let seenAt = Date.now(), liveTimer = null;
  const liveText = () => { const n = Math.round((Date.now() - seenAt) / 1000); return n >= 60 ? `Live · last update ${Math.round(n / 60)} min ago` : `Live · ${n < 5 ? 'just now' : `${n} s ago`}`; };
  const liveMark = h('span', { class: 'm-live', role: 'status', 'aria-live': 'polite' }), liveWords = h('span', {}, liveText());
  liveMark.append(h('span', { class: 'm-dot', 'aria-hidden': 'true' }), liveWords);
  const seen = (t) => { seenAt = t || Date.now(); liveWords.textContent = liveText(); };
  const drawHead = () => {
    head.replaceChildren(h('h1', {}, 'Models', h('span', { class: 'beta-tag' }, 'Beta')));
    tools.replaceChildren(tabs, h('div', { class: 'm-tools-r' }, tab === 'overview' ? dash && dash.range : tab === 'live' ? liveMark : null));
  };
  // Who is down, in few words: the model server first, then the services.
  function drawDown(data) {
    const st = data && data.status, server = st && st.model_server;
    const names_ = [...(server && !server.up ? ['Model server'] : []), ...((st && st.services) || []).filter((s) => !s.up).map((s) => s.name)];
    down.hidden = !names_.length;
    if (!names_.length) { down.replaceChildren(); return; }
    const words = names_.length === 1 ? `${names_[0]} is ${names_[0] === 'Model server' ? 'off' : 'down'}` : names_.length === 2 ? `${names_[0]} and ${names_[1]} are down` : `${names_.length} services are down`;
    down.replaceChildren(h('span', { class: 'm-dot bad', 'aria-hidden': 'true' }), h('b', {}, words), ...(tab === 'live' ? [] : [h('a', { class: 'm-down-go', href: '#/models/live' }, 'See Live')]));
  }
  // The status is asked every 30 s on Live (its Services tile) and every minute elsewhere, not while the page is hidden.
  async function pollStatus() {
    if (document.visibilityState !== 'visible') return;
    let data; try { data = await getJSON('/api/v2/models'); } catch (e) { return; }
    if (!alive) return;
    drawDown(data); if (live) live.setStatus(data);
  }

  async function paint() {
    let data;
    try { data = await getJSON('/api/v2/models'); } catch (e) { return; }
    if (!alive) return;
    const sections = await blocksManage(data);
    if (!alive) return;
    holdPlace(root, () => {
      drawHead();
      drawDown(data);
      notice.hidden = !data.error; notice.textContent = data.error || '';
      if (!board.node.isConnected) page.append(board.node);
      if (page.parentElement !== root) root.replaceChildren(page);
      board.set(sections);
    });
  }

  drawDown(d);
  if (tab === 'overview') {
    const { modelsDash } = await import('./models-dash.js');
    if (!alive) return null;
    dash = modelsDash({ names, admin, model: d.status.model_server });
    drawHead();
    page.append(dash.node);
    root.replaceChildren(page);
    dash.start();
    timer = setInterval(pollStatus, 60000);
    return () => { alive = false; clearInterval(timer); dash.stop(); };
  }
  if (tab === 'live') {
    const { liveDash } = await import('./models-live.js');
    const managed = await pcLinked();
    if (!alive) return null;
    live = liveDash({ names, admin, pcManaged: managed, onSeen: seen });
    drawHead();
    page.append(live.node);
    root.replaceChildren(page);
    live.setStatus(d);
    live.start();
    liveTimer = setInterval(() => { liveWords.textContent = liveText(); }, 15000);
    timer = setInterval(pollStatus, 30000);
    return () => { alive = false; clearInterval(timer); clearInterval(liveTimer); live.stop(); };
  }
  await paint();
  timer = setInterval(() => { if (document.visibilityState === 'visible') paint(); }, 60000);
  return () => { alive = false; clearInterval(timer); };
}
