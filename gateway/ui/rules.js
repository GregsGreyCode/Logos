// The rules agents follow (gateway/house_rules.py, docs/house-rules.md), read by topic, each opening in a sheet:
// one agent's, under its settings (#/agents/<name>/settings/rules), and a household's (#/people/_rules/<household>),
// where its admin also writes the house rules every agent of the household follows.
import { h, api, getJSON, loading, markdown, sheet, formSheet, ask, subpage, emptyState, can, when } from './util.js';
import { group, openRow, actionRow, setRow, blocks } from './setting.js';

const words = (text) => h('div', { class: 'md rules-text' }, ...markdown(text));
const enc = encodeURIComponent;
export const rulesHref = (hid) => `#/people/_rules/${enc(hid || 'household')}`;

const topicRow = (t, who = '') => openRow({ title: t.title, short: who, cls: 'rules-topic',
  onOpen: () => sheet({ title: t.title, body: h('div', {}, who ? h('p', { class: 'when' }, `Followed by: ${who}`) : null, words(t.text)) }) });

function page(root, cls, head) {
  const body = h('div', { class: 'rules-body' }, loading('rows', 6));
  root.replaceChildren(h('div', { class: `page rules-page ${cls}` }, head, body));
  return body;
}

// ── one agent's ───────────────────────────────────────────────────────────────────────────────
export async function agentRulesView(root, name) {
  let alive = true;
  const body = page(root, 'agent-rules', subpage({ title: 'Rules it follows', back: `#/agents/${enc(name)}/settings`, backLabel: 'its settings' }));
  getJSON(`/api/v2/agents/${enc(name)}/settings/rules`).then((d) => {
    if (!alive) return;
    document.title = `${d.display_name}: rules · Logos`;
    const mem = d.memory;                                    // only for the agent's own people
    body.replaceChildren(blocks(
      d.house ? group('House rules', { cls: 'rules-house' }, h('div', { class: 'st-row' }, words(d.house))) : null,
      group('Rules that come with Logos', { cls: 'rules-shared' }, ...d.topics.map((t) => topicRow(t))),
      mem ? group('Its own notes', { cls: 'rules-memory', note: 'Only the people this agent belongs to see these.' },
        ...(mem.length ? mem.map((t) => h('div', { class: 'st-row' }, words(t))) : [setRow({ title: 'None yet' })])) : null));
  }).catch((e) => {
    if (alive) body.replaceChildren(h('div', { class: 'notice' }, e.status === 404 ? 'Only the people this agent belongs to can see its rules.' : 'The rules could not be loaded just now.'));
  });
  return () => { alive = false; };
}

// ── a household's ─────────────────────────────────────────────────────────────────────────────
export async function householdRulesView(root, hid) {
  hid = hid || 'household';
  let alive = true, d = null, close = null;
  const body = page(root, 'household-rules', subpage({ title: 'Shared rules', back: '#/people', backLabel: 'Household' }));
  if (!can('agents_all', hid)) {
    body.replaceChildren(emptyState({ icon: 'lock', heading: 'Only an admin of this household can see this', action: { admin: true } }));
    return null;
  }
  const url = `/api/v2/households/${enc(hid)}/rules`;
  const said = h('p', { class: 'when', role: 'status' });

  function edit() {
    const area = h('textarea', { id: 'house-rules-text', class: 'soul-text', rows: '10', spellcheck: 'true', maxlength: String(d.house.limit), 'aria-label': 'House rules' });
    area.value = d.house.text;
    close = formSheet({ title: 'House rules', focus: area, cls: 'house-rules-form', onClose: () => { close = null; },
      body: h('div', { class: 'st-form' }, area, h('p', { class: 'when' }, 'The people these agents belong to can read them, and are told when they change.')),
      onSave: async () => {
        const r = await api(url, { method: 'PUT', body: { text: area.value, version: d.house.version } });
        const res = await r.json().catch(() => ({}));
        if (!r.ok) return res.message || 'That did not save just now.';
        d = res; said.textContent = 'Saved.';
        if (alive) draw();
        return true;
      } }).close;
  }

  // Saved rules are read when the agent restarts: one at a time (the server refuses a second).
  async function restart(a, btn) {
    if (!await ask({ title: `Restart ${a.display_name}?`, text: 'A restart means about a minute without replies.', yes: 'Restart now' })) return;
    const at = `/api/v2/agents/${enc(a.name)}/settings/apply`;
    btn.disabled = true;
    const r = await api(at, { method: 'POST' }).catch(() => null);
    let job = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { said.textContent = job.message || 'That did not work just now.'; btn.disabled = false; return; }
    while (alive && ['waiting', 'restarting'].includes(job.state)) {
      said.textContent = job.message || 'Restarting…';
      await new Promise((ok) => setTimeout(ok, 2000));
      job = await getJSON(at).catch(() => job);
    }
    if (!alive) return;
    said.textContent = job.message || '';
    d = await getJSON(url).catch(() => d);
    if (alive) draw();
  }

  function draw() {
    const names = new Map(d.agents.map((a) => [a.name, a.display_name]));
    const who = (t) => (t.agents.length === d.agents.length ? (d.agents.length > 1 ? 'All agents' : '') : t.agents.map((n) => names.get(n)).join(', '));
    const x = d.house, waiting = d.agents.filter((a) => a.pending);
    body.replaceChildren(blocks(
      group('House rules', { cls: 'rules-house', after: said },
        actionRow({ title: 'For every agent here', short: x.text ? [`Changed${x.by_name ? ` by ${x.by_name}` : ''}`, x.ts ? when(x.ts) : ''].filter(Boolean).join(' · ') : 'None yet',
          more: 'What you want every agent of this household to do, such as how to write to you or what to leave alone. What an agent is allowed to do is in Permissions.',
          label: x.text ? 'Edit' : 'Write', btnCls: 'house-rules-edit', btnAttrs: { 'aria-haspopup': 'dialog', 'aria-label': `${x.text ? 'Edit' : 'Write'} the house rules` }, onClick: edit }),
        x.text ? h('div', { class: 'st-row' }, words(x.text)) : null,
        ...waiting.map((a) => (a.stopped
          ? openRow({ title: a.display_name, short: 'Stopped: start it, then restart it to use what was saved', href: `#/agents/${enc(a.name)}/settings`, cls: 'rules-waiting' })
          : actionRow({ title: a.display_name, short: 'Uses what was saved after a restart', label: 'Restart now', cls: 'rules-waiting', attrs: { 'data-agent': a.name },
            btnAttrs: { 'aria-label': `Restart ${a.display_name} now` }, onClick: (e) => restart(a, e.currentTarget) })))),
      group('Rules that come with Logos', { cls: 'rules-shared' }, ...d.topics.map((t) => topicRow(t, who(t))))));
  }
  try { d = await getJSON(url); } catch (e) { body.replaceChildren(h('div', { class: 'notice' }, 'The rules could not be loaded just now.')); return () => { alive = false; }; }
  draw();
  return () => { alive = false; if (close) close(); };
}
