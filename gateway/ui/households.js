// Settings › Households (F50, admin only; docs/households.md): the households on this Logos, who is in each,
// and their household agent. An admin makes a new (empty) household, renames one, moves a person to another
// household or out of all of them, and deletes an empty one. People outside a household see none of its
// calendars: a move changes that at once (gateway/households_api.py).
import { h, api, getJSON, loading, emptyState, ask } from './util.js';

const PATH = '/api/v2/households';
const AGENT_STATE = { running: 'Running', stopped: 'Not running', none: '' };

export function householdsPage(body) {
  let alive = true, data = null, renaming = null;
  const msg = h('p', { class: 'when', role: 'status' });
  const list = h('div', { class: 'hh-list' }, loading('rows', 3));
  const name = h('input', { id: 'hh-new-name', type: 'text', maxlength: 40, autocomplete: 'off', placeholder: 'For example: The Rivers' });
  const addForm = h('form', { class: 'settings-form hh-new', 'aria-label': 'New household', onsubmit: async (ev) => {
    ev.preventDefault();
    const n = name.value.trim();
    if (!n) { msg.textContent = 'Give it a name first.'; name.focus(); return; }
    if (await send(PATH, 'POST', { name: n }, `${n} added. Move people into it below.`)) name.value = '';
  } },
  h('label', { for: 'hh-new-name', class: 'field-label' }, 'New household'), name,
  h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn' }, 'Add household')));
  body.replaceChildren(h('section', { 'aria-label': 'Households', class: 'hh-page' },
    h('p', { class: 'when' }, 'Each household has its own household agent, shared calendars and lists. People outside a household see none of its calendars.'),
    list, addForm, msg));

  async function send(path, method, payload, done) {
    msg.textContent = 'Saving…';
    const r = await api(path, { method, body: payload }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { msg.textContent = out.message || 'That did not save just now.'; return false; }
    data = out;
    renaming = null;
    msg.textContent = done || 'Saved.';
    draw();
    return true;
  }

  const options = (current) => [
    ...data.households.map((x) => h('option', { value: x.id, selected: x.id === current || null }, x.name)),
    h('option', { value: '', selected: !current || null }, 'No household')];

  function person(p, current) {
    const pick = h('select', { class: 'hh-move', 'aria-label': `Household of ${p.display_name}`, onchange: async (ev) => {
      const to = ev.target.value;
      const where = to ? data.households.find((x) => x.id === to).name : 'no household';
      ev.target.disabled = true;
      if (!await send(`${PATH}/people/${encodeURIComponent(p.username)}`, 'PUT', { household: to },
        `${p.display_name} moved to ${where}. Their calendars follow in a minute.`)) { ev.target.value = current; ev.target.disabled = false; }
    } }, options(current));
    return h('div', { class: 'row-item hh-person', 'data-user': p.username },
      h('span', { class: 'row-main' }, h('strong', {}, p.display_name), h('span', { class: 'when block' }, `@${p.username}`)), pick);
  }

  async function setUp(x, btn) {
    btn.disabled = true;
    msg.textContent = 'Setting it up…';
    const r = await api(`${PATH}/${encodeURIComponent(x.id)}/agent`, { method: 'POST', body: {} }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { msg.textContent = out.message || 'That did not start just now.'; btn.disabled = false; return; }
    msg.textContent = 'Setting up its agent: a minute or two.';
    refresh();
  }

  const STEP = { ok: 'Done', failed: 'Failed', skipped: 'Skipped', running: 'Working…', waiting: 'Waiting' };
  function agentLine(x) {
    const parts = [];
    if (!x.agent && x.agent_state !== 'setting_up') parts.push(h('p', { class: 'when hh-agent' }, 'No household agent yet'));
    else if (x.agent) parts.push(h('p', { class: 'when hh-agent' }, [x.agent_name, AGENT_STATE[x.agent_state]].filter(Boolean).join(' · ')));
    if ((x.setup || []).length) {
      parts.push(h('ul', { class: 'hh-steps', 'aria-label': 'Setting up its agent' }, ...x.setup.map((s) =>
        h('li', { class: `hh-step ${s.state}` }, h('span', {}, s.label), h('span', { class: 'when' }, [STEP[s.state] || s.state, s.detail].filter(Boolean).join(': '))))));
    }
    if (!x.first && (!x.agent || x.agent_state === 'needs_attention') && x.agent_state !== 'setting_up') {
      const btn = h('button', { type: 'button', class: 'btn quiet hh-setup', onclick: (ev) => setUp(x, ev.currentTarget) },
        x.agent ? 'Try again' : 'Set up this household’s agent');
      parts.push(btn);
    }
    return parts;
  }

  let timer = null;
  function refresh() {
    clearTimeout(timer);
    getJSON(PATH).then((d) => {
      if (!alive) return;
      data = d; draw();
      if (d.households.some((x) => x.agent_state === 'setting_up')) timer = setTimeout(refresh, 3000);
    }).catch(() => {});
  }

  function card(x) {
    const title = renaming === x.id
      ? h('form', { class: 'hh-rename', 'aria-label': `Rename ${x.name}`, onsubmit: (ev) => {
        ev.preventDefault();
        send(`${PATH}/${encodeURIComponent(x.id)}`, 'PATCH', { name: ev.target.querySelector('input').value }, 'Renamed.');
      } }, h('input', { type: 'text', value: x.name, maxlength: 40, 'aria-label': 'Name' }),
      h('button', { type: 'submit', class: 'btn small' }, 'Save'),
      h('button', { type: 'button', class: 'btn small quiet', onclick: () => { renaming = null; draw(); } }, 'Cancel'))
      : h('div', { class: 'hh-head' }, h('h2', {}, x.name),
        h('button', { type: 'button', class: 'btn small quiet', 'aria-label': `Rename ${x.name}`, onclick: () => { renaming = x.id; draw(); } }, 'Rename'),
        !x.first && !x.agent && !x.members.length ? h('button', { type: 'button', class: 'btn small quiet danger', 'aria-label': `Delete ${x.name}`, onclick: async () => {
          if (await ask({ title: `Delete ${x.name}?`, text: 'It has no one in it and no agent.', yes: 'Delete', danger: true })) {
            send(`${PATH}/${encodeURIComponent(x.id)}`, 'DELETE', undefined, `${x.name} deleted.`);
          }
        } }, 'Delete') : null);
    const people = x.members.length ? h('div', { class: 'rows' }, ...x.members.map((p) => person(p, x.id)))
      : h('p', { class: 'none' }, 'No one yet.');
    return h('section', { class: 'card hh-card', 'data-household': x.id, 'aria-label': x.name }, title, ...agentLine(x), people, addons(x));
  }

  // Phase 4: the household's add-ons, each a switch. Home Assistant and the speaker are the first household's alone.
  const LISTS = { live: 'Lists are in Home Assistant.', prepared: 'Lists are kept by Logos until Home Assistant is on.', off: '' };
  function addons(x) {
    const rows = (data.addons || []).map((a) => {
      const blocked = !x.first && a.first_only;
      const sw = h('input', { type: 'checkbox', id: `hh-${x.id}-${a.id}`, checked: x.addons[a.id] ? '' : null, disabled: blocked ? '' : null,
        'aria-label': `${a.label} for ${x.name}`, onchange: async (e) => {
          e.target.disabled = true;
          if (!await send(`${PATH}/${encodeURIComponent(x.id)}`, 'PATCH', { addons: { [a.id]: e.target.checked } },
            `${a.label}: ${e.target.checked ? 'on' : 'off'} for ${x.name}. Its agents restart to take it in.`)) {
            e.target.checked = !e.target.checked; e.target.disabled = false;
          }
        } });
      return h('div', { class: `hh-addon${blocked ? ' off' : ''}`, 'data-addon': a.id },
        h('label', { class: 'switch' }, sw, h('span', { class: 'switch-track', 'aria-hidden': 'true' })),
        h('span', {}, h('strong', {}, a.label), blocked ? h('span', { class: 'when block' }, a.first_only) : ''));
    });
    if (!rows.length) return '';
    return h('div', { class: 'hh-addons', role: 'group', 'aria-label': `Add-ons for ${x.name}` },
      h('h3', { class: 'field-label' }, 'Add-ons'), ...rows,
      LISTS[x.lists_mode] ? h('p', { class: 'when hh-lists-mode' }, LISTS[x.lists_mode]) : '');
  }

  function draw() {
    if (!data || !alive) return;
    if (!data.households.length) {
      list.replaceChildren(emptyState({ icon: 'people', heading: 'One household: everyone',
        text: 'There is no household agent here, so everyone sees everyone’s calendars. Add a household to start.' }));
      return;
    }
    const outside = data.outside.length ? h('section', { class: 'card hh-card hh-outside', 'aria-label': 'Not in a household' },
      h('div', { class: 'hh-head' }, h('h2', {}, 'Not in a household')),
      h('p', { class: 'when' }, 'They see only their own calendar.'),
      h('div', { class: 'rows' }, ...data.outside.map((p) => person(p, '')))) : '';
    list.replaceChildren(...data.households.map(card), outside);
  }

  getJSON(PATH).then((d) => { data = d; draw(); if (d.households.some((x) => x.agent_state === 'setting_up')) refresh(); })
    .catch(() => list.replaceChildren(h('p', { class: 'none' }, 'The households could not be loaded just now.')));
  return () => { alive = false; clearTimeout(timer); };
}

// "2 households": the row's value in Settings.
export async function householdsSummary() {
  const d = await getJSON(PATH);
  const n = (d.households || []).length;
  return n > 1 ? `${n} households` : n ? '1 household' : '';
}
