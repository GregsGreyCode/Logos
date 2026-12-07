// Settings › Households (F50, admin only; docs/households.md): the households on this Logos, who is in each,
// and their household agent. An admin makes a new (empty) household, renames one, moves a person to another
// household or out of all of them, and deletes an empty one. People outside a household see none of its
// calendars: a move changes that at once (gateway/households_api.py).
// The same rows as every Settings page (3 Dec): a group per household (its name, its agent, its people with the
// household they are in as a choice, its add-ons as switches, Delete last in red); forms in a sheet.
// Under each person in a household, a "Household admin" switch (docs/roles.md): their household's admin manages its
// agents, permissions and speaker; whoever manages Logos is one of every household's already. It saves at once, as the
// add-ons' switches do.
import { h, api, getJSON, loading, emptyState, ask, formSheet } from './util.js';
import { setRow, intro, group, actionRow, button, choice, toggle, valueButton, blocks, slot } from './setting.js';

const PATH = '/api/v2/households';
const AGENT_STATE = { running: 'Running', stopped: 'Not running', none: '' };

export function householdsPage(body) {
  let alive = true, data = null, close = null;
  const msg = h('p', { class: 'when', role: 'status' });
  const list = slot(loading('rows', 3));
  const shut = () => { if (close) { const c = close; close = null; c(); } };

  // A name, in a sheet: a new household, or renaming one.
  function nameSheet({ title, id, value = '', submit, onSave }) {
    const name = h('input', { id, type: 'text', maxlength: 40, autocomplete: 'off', value, placeholder: 'For example: The Rivers' });
    // A form sheet (util.js): Cancel and Save always in view, Save greyed until the name changes.
    close = formSheet({ title, save: submit, cls: id === 'hh-new-name' ? 'hh-new' : 'hh-rename', focus: name,
      body: h('div', { class: 'settings-form st-form' }, h('label', { for: id, class: 'field-label' }, 'Name'), name),
      onClose: () => { close = null; },
      onSave: async () => {
        const n = name.value.trim();
        if (!n) { name.focus(); return 'Give it a name first.'; }
        return (await onSave(n)) || msg.textContent;
      } }).close;
  }
  const addRow = actionRow({ title: 'New household', short: 'Its own agent, shared calendars and lists.', label: 'Add', btnCls: 'hh-add',
    onClick: () => nameSheet({ title: 'New household', id: 'hh-new-name', submit: 'Add household',
      onSave: (n) => send(PATH, 'POST', { name: n }, `${n} added. Move people into it below.`) }) });
  const addGroup = group('', { label: 'New household' }, addRow);
  body.replaceChildren(blocks({ cls: 'hh-page', attrs: { 'aria-label': 'Households' } },
    intro({ title: 'Households', short: 'People outside a household see none of its calendars.',
      more: 'Each household has its own agent, shared calendars and lists. A household admin manages its agents, permissions and speaker; only whoever manages Logos adds or removes people and households.' }),
    ...list.nodes, addGroup, msg));

  async function send(path, method, payload, done) {
    msg.textContent = 'Saving…';
    const r = await api(path, { method, body: payload }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { msg.textContent = out.message || 'That did not save just now.'; return false; }
    data = out;
    // What the server could not do by itself (7 Dec: a chat id written by hand it cannot tell is theirs), after "moved".
    msg.textContent = [done || 'Saved.', ...(out.notes || [])].join(' ');
    draw();
    return true;
  }

  function person(p, current) {
    const pick = choice({ name: `hh-move-${p.username}`, label: `Household of ${p.display_name}`, value: current,
      options: [...data.households.map((x) => ({ value: x.id, label: x.name })), { value: '', label: 'No household', short: 'Sees only their own calendar' }],
      onPick: async (to) => {
        const where = to ? data.households.find((x) => x.id === to).name : 'no household';
        if (!await send(`${PATH}/people/${encodeURIComponent(p.username)}`, 'PUT', { household: to },
          `${p.display_name} moved to ${where}. Their calendars follow in a minute.`)) pick.setValue(current);
      } });
    pick.classList.add('hh-move');
    return setRow({ title: p.display_name, short: `@${p.username}${p.household_admin ? ' · household admin' : ''}`, control: pick,
      cls: 'hh-person', attrs: { 'data-user': p.username } });
  }

  // Whether this person is their household's admin: a switch, saved at once.
  function adminRow(p, x) {
    const id = `hh-${x.id}-admin-${p.username}`;
    const sw = toggle({ id, label: `${p.display_name}: household admin of ${x.name}`, checked: !!p.household_admin,
      onChange: async (on, e) => {
        e.target.disabled = true;
        const ok = await send(`${PATH}/${encodeURIComponent(x.id)}/admins/${encodeURIComponent(p.username)}`, 'PUT', { on },
          on ? `${p.display_name} now manages the agents and permissions of ${x.name}.` : `${p.display_name} is no longer household admin of ${x.name}.`);
        if (!ok) { e.target.checked = !on; e.target.disabled = false; }
      } });
    return setRow({ title: 'Household admin', short: p.household_admin ? `${p.display_name} manages this household’s agents and permissions` : `Let ${p.display_name} manage this household’s agents and permissions`, labelFor: id,
      control: sw, cls: 'hh-admin', attrs: { 'data-user': p.username } });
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
  function agentRow(x) {
    const state = !x.agent && x.agent_state !== 'setting_up' ? 'No household agent yet'
      : x.agent ? [x.agent_name, AGENT_STATE[x.agent_state]].filter(Boolean).join(' · ') : 'Setting up…';
    const canSetUp = !x.first && (!x.agent || x.agent_state === 'needs_attention') && x.agent_state !== 'setting_up';
    const steps = (x.setup || []).length ? h('ul', { class: 'hh-steps', 'aria-label': 'Setting up its agent' }, ...x.setup.map((s) =>
      h('li', { class: `hh-step ${s.state}` }, h('span', {}, s.label), h('span', { class: 'when' }, [STEP[s.state] || s.state, s.detail].filter(Boolean).join(': '))))) : null;
    return setRow({ title: 'Household agent', short: h('span', { class: 'hh-agent' }, state), cls: 'hh-agent-row',
      control: canSetUp ? button(x.agent ? 'Try again' : 'Set up', (ev) => setUp(x, ev.currentTarget),
        { cls: 'hh-setup', attrs: { 'aria-label': x.agent ? 'Try setting up this household’s agent again' : 'Set up this household’s agent' } }) : null,
      after: steps });
  }

  // Phase 4: the household's add-ons, each a switch. Home Assistant is the first household's alone, the speaker the
  // household it belongs to (x.blocked says which this household cannot turn on, and why; one already on can go off).
  const LISTS = { live: 'Lists are in Home Assistant.', prepared: 'Lists are kept by Logos until Home Assistant is on.', off: '' };
  function addonRows(x) {
    return (data.addons || []).map((a) => {
      const why = x.blocked ? x.blocked[a.id] : (!x.first && a.first_only);
      const blocked = why && !x.addons[a.id] ? why : '';
      const short = blocked ? a.first_only : a.id === 'lists' && x.addons.lists && LISTS[x.lists_mode] ? h('span', { class: 'hh-lists-mode' }, LISTS[x.lists_mode]) : '';
      const sw = toggle({ id: `hh-${x.id}-${a.id}`, label: `${a.label} for ${x.name}`, checked: !!x.addons[a.id], disabled: !!blocked,
        onChange: async (on, e) => {
          e.target.disabled = true;
          if (!await send(`${PATH}/${encodeURIComponent(x.id)}`, 'PATCH', { addons: { [a.id]: on } },
            `${a.label}: ${on ? 'on' : 'off'} for ${x.name}. Its agents restart to take it in.`)) {
            e.target.checked = !on; e.target.disabled = false;
          }
        } });
      return setRow({ title: a.label, short, labelFor: `hh-${x.id}-${a.id}`, control: sw, cls: `hh-addon${blocked ? ' off' : ''}`, attrs: { 'data-addon': a.id } });
    });
  }

  function card(x) {
    const rename = valueButton({ value: x.name, label: `Rename ${x.name}`, cls: 'hh-rename-btn',
      onOpen: () => nameSheet({ title: `Rename ${x.name}`, id: `hh-name-${x.id}`, value: x.name, submit: 'Save',
        onSave: (n) => send(`${PATH}/${encodeURIComponent(x.id)}`, 'PATCH', { name: n }, 'Renamed.') }) });
    const people = x.members.length ? x.members.flatMap((p) => [person(p, x.id), adminRow(p, x)]) : [setRow({ title: 'People', short: 'No one yet.', cls: 'hh-empty' })];
    const canDelete = !x.first && !x.agent && !x.members.length;
    return group(x.name, { cls: 'hh-card', label: x.name, attrs: { 'data-household': x.id } },
      setRow({ title: 'Name', control: rename, cls: 'hh-name' }),
      agentRow(x), ...people, ...addonRows(x),
      canDelete ? actionRow({ title: 'Delete this household', short: 'It has no one in it and no agent.', label: 'Delete', danger: true,
        btnAttrs: { 'aria-label': `Delete ${x.name}` },
        onClick: async () => {
          if (await ask({ title: `Delete ${x.name}?`, text: 'It has no one in it and no agent.', yes: 'Delete', danger: true })) {
            send(`${PATH}/${encodeURIComponent(x.id)}`, 'DELETE', undefined, `${x.name} deleted.`);
          }
        } }) : null);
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

  function draw() {
    if (!data || !alive) return;
    // The households file is there and cannot be read (7 Dec): the page says why nothing is listed, in the server's
    // words (which name the file and the copy kept beside it), and offers no change, as the server would refuse it.
    addGroup.hidden = !!data.broken;
    if (data.broken) { list.fill(h('p', { class: 'notice hh-broken', role: 'alert' }, data.broken)); return; }
    if (!data.households.length) {
      list.fill(emptyState({ icon: 'people', heading: 'One household: everyone',
        text: 'There is no household agent here, so everyone sees everyone’s calendars. Add a household to start.' }));
      return;
    }
    const outside = data.outside.length ? group('Not in a household', { cls: 'hh-card hh-outside', label: 'Not in a household', note: 'They see only their own calendar.' },
      ...data.outside.map((p) => person(p, ''))) : '';
    list.fill(...data.households.map(card), outside);
  }

  getJSON(PATH).then((d) => { data = d; draw(); if (d.households.some((x) => x.agent_state === 'setting_up')) refresh(); })
    .catch(() => list.fill(h('p', { class: 'none' }, 'The households could not be loaded just now.')));
  return () => { alive = false; clearTimeout(timer); shut(); };
}

// "2 households": the row's value in Settings.
export async function householdsSummary() {
  const d = await getJSON(PATH);
  const n = (d.households || []).length;
  return n > 1 ? `${n} households` : n ? '1 household' : '';
}
