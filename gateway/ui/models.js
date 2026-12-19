// Models screen (13 Dec: Overview, Live, Manage): is everything that answers up, who answers each agent right now, and what
// the paid fallbacks have cost this month. All figures come from the model gateway's records. This file builds the header and
// the Manage page; Overview is models-dash.js, Live models-live.js, the cost row models-cost.js.
import { h, getJSON, loading, modelName } from './util.js';
import { modelPc, pcLinked } from './model-pc.js';
import { testingGround } from './testing-ground.js';
import { modelFixes } from './model-fixes.js';
import { speakerTestsCard } from './speaker-tests.js';
import { weekBlocks } from './models-week.js';
import { costPanels, usd } from './models-cost.js';
import { panel, group } from './models-ui.js';
import { improvementRows } from './model-improvement.js';
import { agentsModel } from './agents-model.js';

function ago(iso) {
  if (!iso) return '';
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (mins < 2) return 'just now';
  if (mins < 60) return `${mins} minutes ago`;
  if (mins < 48 * 60) return `${Math.round(mins / 60)} hours ago`;
  return `${Math.round(mins / 1440)} days ago`;
}

function meter(used, limit) {
  const pct = limit > 0 ? Math.min(100, (used / limit) * 100) : 0;
  return h('div', { class: 'meter', role: 'img', 'aria-label': `${usd(used)} of ${usd(limit)} used` },
    h('div', { class: `meter-fill ${pct >= 100 ? 'full' : ''}`, style: `width:${pct}%` }));
}

// "Who answers" (13 Dec): a fixed grid of agent cells (name, the model and when, a tag); the household's own agents only (the model
// tests' agent stood in it too). With a paid provider it is the spend table, admin-only and in full.
function whoPanel(d, sub, top = null) {
  const paidOn = d.paid_providers.length > 0;
  if (!paidOn) {
    const own = d.agents.filter((a) => !a.test);
    const cell = (a) => {
      const c = a.current;
      const local = a.now.kind === 'local';
      // Local is the usual case and the panel's sub-line already says how many: a dot with the words in its title, not a pill per agent.
      return h('li', { class: 'm-agent', 'data-agent': a.name || '' },
        h('div', { class: 'mk-grow' }, h('b', {}, local ? h('span', { class: 'm-dot', role: 'img', 'aria-label': a.now.label, title: a.now.label }) : null, a.display_name),
          h('span', { class: 'when m-agent-last', title: c ? c.model : '' }, c ? `${modelName(c.model)} · ${ago(c.last_call)}` : 'No answers yet')),
        local ? null : h('span', { class: `m-tag ${a.now.kind === 'none' ? 'bad' : ''}`, title: a.now.label }, a.now.label));
    };
    return panel({ id: 'who', title: 'Who answers', cols: 12, sub, label: 'Agents', why: 'Every agent answers on the home server: nothing is sent out or spent.',
      body: [top, own.length ? h('ul', { class: 'm-agents' }, own.map(cell)) : h('p', { class: 'when' }, 'No agents yet.')] });
  }
  const rows = d.agents.map((a) => {
    const last = a.current
      ? `${a.current.kind === 'local' ? 'Local' : a.current.provider} · ${modelName(a.current.model)}, ${ago(a.current.last_call)}`
      : 'No calls yet';
    const chain = a.fallbacks.length
      ? a.fallbacks.map((f) => `${f.provider} · ${modelName(f.model)}${f.spent_out ? ' (limit spent)' : ''}`).join(', then ')
      : 'None';
    return h('tr', {},
      h('td', {}, h('strong', {}, a.display_name), a.test ? h('span', { class: 'when' }, ' test agent') : null),
      h('td', {}, h('span', { class: `status ${a.now.kind === 'none' ? 'down' : a.now.kind === 'local' ? 'up' : 'paid'}` }, a.now.label),
        h('div', { class: 'when' }, `Last answered by: ${last}`),
        a.current && a.current.since ? h('div', { class: 'when' }, `On that one since ${ago(a.current.since)}`) : null),
      h('td', {}, chain),
      h('td', { class: 'num' }, h('strong', {}, usd(a.month_usd)), h('span', { class: 'when' }, ` of ${usd(a.limit_usd)}`),
        meter(a.month_usd, a.limit_usd), h('div', { class: 'when' }, `${usd(a.left_usd)} left`)),
      h('td', { class: 'num' }, h('span', { class: a.over ? 'bad strong' : '' }, usd(a.projected_usd)),
        a.over ? h('div', { class: 'bad' }, 'Over the limit: paid answers would stop before month end') : null));
  });
  return panel({ id: 'who', title: 'Who answers', cols: 12, sub: `and spend in ${d.month}`, label: 'Agents', why: 'The projection carries on the last 7 days, hour by hour, since paid answers cluster when the local model is off.',
    body: [top, h('div', { class: 'table-box' }, h('table', { class: 'plain wide' },
      h('thead', {}, h('tr', {}, ['Agent', 'Answering now', 'Paid fallback', 'Spent this month', 'Projected month end'].map((t, i) => h('th', { class: i > 2 ? 'num' : '' }, t)))),
      h('tbody', {}, rows)))] });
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
// doing now, models-live.js) and Manage (settings, for whoever manages Logos).
const TABS = [['overview', 'Overview', '#/models'], ['live', 'Live', '#/models/live'], ['manage', 'Manage', '#/models/manage']];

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
  let shown = null;
  const page = h('div', { class: `page models-page m-${tab}` }, head, tools, down, notice);
  // The names people know ("Gary's agent"), not usernames: the models page's own list, and the agents this person can see.
  const names = Object.fromEntries((d.agents || []).map((a) => [a.name, a.display_name]));
  try { const a = await getJSON('/api/v2/agents'); for (const x of [...(a.agents || []), ...(a.others || [])]) if (x.display_name && !names[x.name]) names[x.name] = x.display_name; } catch (e) { /* the usernames, capitalised */ }

  // Manage (13 Dec, the plan's chunk 3 to 8): four rows of panels on the Overview's grid, each row folds as Overview's do.
  async function blocksManage(d) {
    const pc = await modelPc(() => paint());
    if (!alive) return null;
    const ground = await testingGround(() => paint());     // weekly model tests at night (7 Dec)
    const speaker = await speakerTestsCard();              // 13 Dec: the way into Speaker › Tests, for who may open it
    const fixes = await modelFixes();                      // 15 Dec: the model profiles' fixes and their switches
    if (!alive) return null;
    let week = null;                                   // the fixed prompt sizes (models-week.js; the rest of the week is on Overview now)
    try { week = await getJSON('/api/v2/models/stats'); } catch (e) { week = null; }
    if (!alive) return null;
    let c = null;
    try { c = await getJSON('/api/v2/models/local-cost'); } catch (e) { c = null; }
    if (!alive) return null;
    const own = d.agents.filter((a) => !a.test), local_n = own.filter((a) => a.now.kind === 'local').length;
    const whoSub = !own.length ? 'no agents yet' : local_n === own.length ? `all ${own.length} on the local model` : `${local_n} of ${own.length} on the local model`;
    const allModel = await agentsModel(() => paint());       // 19 Dec: every agent's model, in one go
    if (!alive) return null;
    const who = whoPanel(d, whoSub, allModel);
    return h('div', { class: 'md md-manage' }, h('div', { class: 'md-groups' },
      group('manage-pc', 'Model PC', pc.panels, { label: 'Model PC' }),
      group('manage-pause', 'Pausing and testing', [pc.pause, ground,
        speaker && panel({ id: 'speaker', title: 'Speaker', cols: 5, cls: 'm-speaker', body: [speaker.querySelector('.st-list')] })]),
      // Model improvement (the reviewer that proposes fixes) heads the fixes it proposes: its switch was a Settings page.
      group('manage-fixes', 'Model fixes', [panel({ id: 'fixes', title: 'Model improvement', cols: 12, label: 'Model improvement panel', cls: 'mi-panel',
        body: improvementRows({ onChange: () => paint() }) }), ...fixes], { label: 'Model fixes' }),
      group('manage-agents', 'Agents and their windows', [who, ...weekBlocks(week, names)]),
      group('manage-cost', 'Cost', costPanels({ c, d, state: costState }))));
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
    // (On Live the server's own alert says why it is off, a game or a test: not said twice, 13 Dec.)
    const names_ = [...(server && !server.up && tab !== 'live' ? ['Model server'] : []), ...((st && st.services) || []).filter((s) => !s.up).map((s) => s.name)];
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
    const manage = await blocksManage(data);
    if (!alive || !manage) return;
    holdPlace(root, () => {
      drawHead();
      drawDown(data);
      notice.hidden = !data.error; notice.textContent = data.error || '';
      if (page.parentElement !== root) root.replaceChildren(page);
      if (shown) shown.replaceWith(manage); else page.append(manage);
      shown = manage;
    });
    pointAt();
  }

  // A notification that points at one panel (#/models/manage?at=ground): once, after the first draw, that panel is brought
  // into view and flashed (its row opened for now if it was folded, nothing kept). An id the page does not have does nothing.
  let pointed = false;
  function pointAt() {
    if (pointed) return;
    pointed = true;
    const at = new URLSearchParams(location.hash.split('?')[1] || '').get('at');
    const el = at && shown ? [...shown.querySelectorAll('[data-panel]')].find((e) => e.dataset.panel === at) : null;
    if (!el) return;
    const grid = el.closest('.md-grid');
    if (grid && grid.hidden) {
      grid.hidden = false;
      const btn = grid.previousElementSibling && grid.previousElementSibling.querySelector('.md-fold');
      if (btn) { btn.setAttribute('aria-expanded', 'true'); const chev = btn.querySelector('.md-chev'); if (chev) chev.textContent = '⌄'; }
    }
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (!alive) return;
      el.scrollIntoView({ block: 'start', behavior: 'auto' });
      el.classList.remove('at-flash'); void el.offsetWidth; el.classList.add('at-flash');
      setTimeout(() => el.classList.remove('at-flash'), 2200);
    }));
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
