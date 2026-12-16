// Settings › Permissions › How turns start (#/settings/permissions/origins; docs/turn-origin.md): for each agent, how many
// of its turns started each way over the last 7 days and the last 24 hours, why some starts were not known, and which of
// Logos's own timed jobs ran (and how many ran with instructions that were not Logos's). Counts only (GET /api/v2/permissions/origins): no turn, no person, no message. Read-only.
// The same table as Permissions (a row for each kind, a column for each agent); a phone scrolls it sideways inside its box.
import { h, getJSON, loading, emptyState } from './util.js';
import { slot } from './setting.js';

const PATH = '/api/v2/permissions/origins';
const HOME = '#/settings/permissions';
export const ORIGINS_NAME = 'How turns start';

const KINDS = { person: 'A person wrote', speaker: 'Someone spoke to the speaker', accepted: 'A request was accepted', routine: 'A routine step',
  job: 'A timed job', agent: 'Another agent wrote', unknown: 'Not known' };
const WHY = { no_event: 'No message to check', bad_event: 'Message could not be read', not_found: 'Chat server had no such message',
  matrix_down: 'Chat server not reached', no_login: 'Agent not signed in to chat', replayed: 'Message already used by another turn',
  too_old: 'Message too old', sender_not_person: 'Sender is not one of its people', parent_unknown: 'Helper of a turn with no origin',
  bad_job: 'Job not recognised' };
const HOW = { words: 'Same words', again: 'Sent again', reaction: 'A reaction', recent: 'Only a recent message' };
const JOBS = { other: 'Other jobs', changed: 'Instructions changed' };

const dotOf = (a) => h('span', { class: `dot ${a.name}`, style: `background: var(--agent-${a.name}, var(--${a.name}, var(--accent)))`, 'aria-hidden': 'true' });

// One table: `rows` is [[key, words]]; `of(agent)` is that agent's {key: count}.
function table(label, d, rows, of) {
  const n = (a, key) => (of(a) || {})[key] || 0;
  const head = h('thead', {}, h('tr', {}, h('th', { scope: 'col', class: 'perm-corner' }, h('span', { class: 'visually-hidden' }, label)),
    ...d.agents.map((a) => h('th', { scope: 'col', class: 'perm-agent', 'data-agent': a.name }, dotOf(a), h('span', {}, a.display_name)))));
  const body = h('tbody', {}, ...rows.map(([key, words]) => h('tr', { 'data-key': key }, h('th', { scope: 'row', class: 'perm-rule' }, words),
    ...d.agents.map((a) => h('td', { class: `origins-count${n(a, key) ? '' : ' origins-zero'}`, 'data-agent': a.name }, n(a, key) ? String(n(a, key)) : '–')))));
  const t = h('table', { class: 'perm-table origins-table', 'aria-label': label }, h('caption', { class: 'visually-hidden' }, label), head, body);
  t.style.setProperty('--perm-n', String(d.agents.length));
  return h('div', { class: 'perm-scroll', role: 'region', tabindex: '0', 'aria-label': label }, t);
}

// Rows for the words some agent has a count for, most first.
const used = (d, field, words) => {
  const total = {};
  for (const a of d.agents) for (const [k, v] of Object.entries(a[field] || {})) total[k] = (total[k] || 0) + v;
  return Object.keys(total).sort((x, y) => total[y] - total[x] || x.localeCompare(y)).map((k) => [k, words[k] || k]);
};
// A readable name for one of Logos's own jobs: the words the gateway has for it, else its id in capitals ("Morning briefing").
const jobName = (id, labels) => (labels && labels[id]) || id.charAt(0).toUpperCase() + id.slice(1).replace(/[-_]+/g, ' ');

export function originsPage(body) {
  let alive = true;
  const box = slot(loading('rows', 4));
  body.classList.add('perm-body');
  body.replaceChildren(h('div', { class: 'st-blocks origins-page', 'aria-label': ORIGINS_NAME }, ...box.nodes));
  // The page's names: the desktop's breadcrumb, the phone's top bar and its heading (as Permissions does for an area).
  for (const a of document.querySelectorAll('.topbar-back, .subpage-back, .perm-crumb-back')) a.setAttribute('href', HOME);
  for (const e of document.querySelectorAll('.perm-crumb-area, #screen-name, .subpage-head h1')) e.textContent = ORIGINS_NAME;
  const section = (title, table) => h('section', { class: 'origins-group', 'aria-label': title }, h('h2', { class: 'st-h' }, title), table);
  getJSON(PATH).then((d) => {
    if (!alive) return;
    if (!d.agents || !d.agents.length) { box.fill(emptyState({ icon: 'agents', heading: 'You have no agents in this household yet' })); return; }
    const kinds = (d.kinds || Object.keys(KINDS)).map((k) => [k, KINDS[k] || k]);
    const why = used(d, 'why', WHY);
    const names = Object.fromEntries(d.agents.flatMap((a) => Object.keys(a.jobs || {})).map((k) => [k, JOBS[k] || jobName(k, d.job_labels)]));
    const how = ['words', 'again', 'reaction', 'recent'].filter((k) => d.agents.some((a) => ((a.how || {})[k] || 0) > 0)).map((k) => [k, HOW[k]]);
    const jobs = used(d, 'jobs', names);
    if (d.agents.some((a) => a.changed)) jobs.push(['changed', JOBS.changed]);
    box.fill(h('section', { class: 'perm-who st-content origins-who', 'aria-label': ORIGINS_NAME },
      section('Last 7 days', table('Turns in the last 7 days, by how they started', d, kinds, (a) => a.week)),
      section('Last 24 hours', table('Turns in the last 24 hours, by how they started', d, kinds, (a) => a.day)),
      why.length ? section('Starts that were not known', table('Why a start was not known, last 7 days', d, why, (a) => a.why)) : null,
      how.length ? section('How a message was matched', table('How a message was matched, last 7 days', d, how, (a) => a.how)) : null,
      jobs.length ? section('Timed jobs', table('Timed jobs run, last 7 days', d, jobs, (a) => ({ ...a.jobs, changed: a.changed }))) : null));
  }).catch((e) => {
    if (alive) box.fill(h('p', { class: 'none' }, e && e.status === 403 ? 'Only your household’s admin or whoever manages Logos sees this.' : 'This could not be loaded just now.'));
  });
  return () => { alive = false; body.classList.remove('perm-body'); };
}
