// S6.6 Activity (Greg, 30 Nov): an agent's recent runs, newest first, grouped by day: when each started, how long it
// took, what kind of run it was (a chat reply, a scheduled job by its name, a noticeboard check, the house speaker),
// how it ended, and how many tools it used. Times, kinds and outcomes only: never what was said, asked or looked up
// (the household admin sees every agent's, so it must never show a conversation). gateway/run_timeline.py.
// Your own runs open to the tools they used (in words) and, for a chat, its chat. Quick checks that did not need the AI (every few minutes) are counted per day.
import { h, getJSON, none, loading, reveal } from './util.js';
import { agentBar } from './agents-void.js';

// The one set of words for how a run ended.
export const OUTCOMES = {
  done: { word: 'Done', cls: 'good' },
  failed: { word: 'Failed', cls: 'bad' },
  queued: { word: 'Queued', cls: 'wait' },
  stopped: { word: 'Stopped', cls: '' },
  missed: { word: 'Missed', cls: 'wait' },
  working: { word: 'Working…', cls: 'good' },
};
const WHY = { ai_off: 'the AI computer was off', no_reply: 'no answer came' };

export const took = (s) => (!s ? '' : s < 60 ? `${s} s` : s < 3600 ? `${Math.round(s / 60)} min`
  : `${Math.floor(s / 3600)} h${Math.round((s % 3600) / 60) ? ` ${Math.round((s % 3600) / 60)} min` : ''}`);
const tools = (n) => (n ? `${n} tool${n === 1 ? '' : 's'}` : '');
const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const dayKey = (ts) => { const d = new Date(ts * 1000); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
function dayName(key) {
  const [y, m, d] = key.split('-').map(Number), day = new Date(y, m - 1, d);
  const ago = Math.round((new Date(new Date().toDateString()) - day) / 86400000);
  return ago === 0 ? 'Today' : ago === 1 ? 'Yesterday' : day.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'short' });
}

// A row opens (tap or click) when there is more to it: which tools it used, in words, on your own runs (Greg, 30 Nov:
// the count in the row, the names when opened; never what they were asked), and its chat when it is yours.
const opened = new Set();                  // rows left open across the minute's refresh
function runRow(r) {
  const o = OUTCOMES[r.outcome] || OUTCOMES.failed;
  const why = r.outcome === 'queued' ? 'runs when the AI computer is back' : r.outcome === 'failed' ? WHY[r.why] || '' : '';
  const meta = [took(r.seconds), tools(r.tools), why].filter(Boolean).join(' · ');
  const words = `${hhmm(r.start)} ${r.label}: ${o.word}${meta ? `, ${meta}` : ''}`;
  const cells = [h('span', { class: 'run-time' }, hhmm(r.start)),
    h('span', { class: 'run-what' }, h('span', { class: 'run-label' }, r.label), meta ? h('span', { class: 'run-meta' }, meta) : null),
    h('span', { class: `pill run-outcome ${o.cls}` }, o.word)];
  const used = (r.used || []).length ? h('p', { class: 'run-used' }, `Used: ${r.used.join(', ')}`) : null;
  if (!used && !r.open) return h('div', { class: `run-item kind-${r.kind}`, role: 'listitem' }, h('div', { class: 'run-row', 'aria-label': words }, ...cells));
  const key = `${r.start} ${r.label}`;
  const more = h('div', { class: 'run-more', hidden: !opened.has(key) },
    used || (r.tools ? null : h('p', { class: 'run-used' }, 'No tools used.')),
    r.open ? h('a', { class: 'run-open', href: r.open }, 'Open the chat ›') : null);
  const btn = h('button', { type: 'button', class: 'run-row opens', 'aria-expanded': String(opened.has(key)), 'aria-label': words }, ...cells);
  btn.addEventListener('click', () => {
    const open = more.hidden;
    more.hidden = !open; btn.setAttribute('aria-expanded', String(open));
    if (open) opened.add(key); else opened.delete(key);
  });
  return h('div', { class: `run-item kind-${r.kind}`, role: 'listitem' }, btn, more);
}

export async function activityView(root, name) {
  let alive = true, days = 2, timer = null;
  const page = h('div', { class: 'page activity-page' });
  root.replaceChildren(page);
  page.append(h('h1', {}, 'Activity'), loading('rows', 6));
  const yours = getJSON('/api/v2/agents').then((d) => d.agents || []).catch(() => []);

  async function draw() {
    let d, agents;
    try { [d, agents] = await Promise.all([getJSON(`/api/v2/agents/${encodeURIComponent(name)}/timeline?days=${days}`), yours]); } catch (e) {
      if (!alive) return;
      page.replaceChildren(h('h1', {}, 'Activity'), h('div', { class: 'notice' }, 'Could not load this agent\'s activity just now.'));
      return;
    }
    if (!alive) return;
    const mine = agents.find((a) => a.name === name);
    const head = mine ? agentBar(mine, 'activity', agents) : null;
    // Whoever manages Logos opens any agent's activity from here (the agent bar lists only their own agents).
    const picker = (d.agents || []).length > 1 && d.agents.some((a) => !a.yours)
      ? h('nav', { class: 'chip-row activity-agents', 'aria-label': 'Whose activity' }, ...d.agents.map((a) => h('a', {
        class: `chip-pill${a.name === name ? ' on' : ''}`, href: `#/agents/${a.name}/activity`, 'aria-current': a.name === name ? 'page' : null }, a.display_name)))
      : null;
    const runs = [...(d.runs || [])].sort((a, b) => b.start - a.start);
    const byDay = new Map();
    for (const r of runs) { const k = dayKey(r.start); if (!byDay.has(k)) byDay.set(k, []); byDay.get(k).push(r); }
    for (const k of Object.keys(d.checks || {})) if (!byDay.has(k)) byDay.set(k, []);
    const keys = [...byDay.keys()].sort().reverse();
    const todayKey = dayKey(Date.now() / 1000);
    const todays = byDay.get(todayKey) || [];
    const failed = todays.filter((r) => r.outcome === 'failed').length;
    const summary = [`${todays.length} run${todays.length === 1 ? '' : 's'}`, failed ? `${failed} failed` : null,
      `${d.today?.messages || 0} message${d.today?.messages === 1 ? '' : 's'} sent`].filter(Boolean).join(' · ');
    const sections = keys.map((k) => {
      const list = byDay.get(k), checks = (d.checks || {})[k] || 0;
      return h('section', { class: 'run-day', 'aria-label': dayName(k) },
        h('h2', { class: 'run-day-head' }, dayName(k)),
        list.length ? h('div', { class: 'card run-list', role: 'list' }, ...list.map(runRow)) : null,
        checks ? h('p', { class: 'when run-checks' }, `And ${checks} quick check${checks === 1 ? '' : 's'} that needed no AI.`) : null);
    });
    const more = days < 7 ? h('button', { type: 'button', class: 'btn quiet', onclick: () => { days = 7; more.disabled = true; more.textContent = 'Loading…'; draw(); } },
      'Show earlier days') : null;
    page.replaceChildren(...[
      head,
      h('h1', { class: `agents-title${head ? ' visually-hidden' : ''}` }, `${d.display_name}: activity`),
      picker,
      h('div', { class: 'activity-top' },
        h('p', { class: 'activity-today' }, h('strong', {}, 'Today '), summary),
        h('p', { class: 'when' }, d.admin_view ? `When ${d.display_name} worked and how it went: never what was said.`
          : 'When it worked and how it went: what was said stays in the chat.')),
      d.error ? h('div', { class: 'notice' }, `${d.display_name} could not be read just now.`) : null,
      sections.length ? h('div', { class: 'run-days' }, ...sections) : none('Nothing in these days.'),
      more,
    ].filter(Boolean));
    reveal(page.querySelector('.run-days'));
  }
  await draw();
  timer = setInterval(() => { if (alive && !document.hidden) draw(); }, 60000);
  return () => { alive = false; clearInterval(timer); };
}
