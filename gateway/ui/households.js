// Settings › Households (F50, admin only; docs/households.md): the households on this Logos, who is in each,
// and their household agent. An admin makes a new (empty) household, renames one, moves a person to another
// household or out of all of them, and deletes an empty one. People outside a household see none of its
// calendars: a move changes that at once (gateway/households_api.py).
// The same rows as every Settings page (Greg, 3 Dec): a group per household (its name, its agent, its people with the
// household they are in as a choice, its add-ons as switches, Delete last in red); forms in a sheet.
import { h, api, getJSON, loading, emptyState, ask, sheet } from './util.js';
import { setRow, intro, group, actionRow, button, choice, toggle, valueButton } from './setting.js';

const PATH = '/api/v2/households';
const AGENT_STATE = { running: 'Running', stopped: 'Not running', none: '' };

export function householdsPage(body) {
  let alive = true, data = null, close = null;
  const msg = h('p', { class: 'when', role: 'status' });
  const list = h('div', { class: 'hh-list' }, loading('rows', 3));
  const shut = () => { if (close) { const c = close; close = null; c(); } };

  // A name, in a sheet: a new household, or renaming one.
  function nameSheet({ title, id, value = '', submit, onSave }) {
    const name = h('input', { id, type: 'text', maxlength: 40, autocomplete: 'off', value, placeholder: 'For example: The Rivers' });
    const note = h('p', { class: 'when', role: 'status' });
    const form = h('form', { class: `settings-form st-form${id === 'hh-new-name' ? ' hh-new' : ' hh-rename'}`, 'aria-label': title, onsubmit: async (ev) => {
      ev.preventDefault();
      const n = name.value.trim();
      if (!n) { note.textContent = msg.textContent = 'Give it a name first.'; name.focus(); return; }
      if (await onSave(n)) shut(); else note.textContent = msg.textContent;
    } },
    h('label', { for: id, class: 'field-label' }, 'Name'), name,
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn' }, submit),
      h('button', { type: 'button', class: 'btn quiet', onclick: shut }, 'Cancel')), note);
    close = sheet({ title, body: form, onClose: () => { close = null; } });
    setTimeout(() => name.focus(), 0);
  }
  const addRow = actionRow({ title: 'New household', short: 'Its own agent, shared calendars and lists.', label: 'Add', btnCls: 'hh-add',
    onClick: () => nameSheet({ title: 'New household', id: 'hh-new-name', submit: 'Add household',
      onSave: (n) => send(PATH, 'POST', { name: n }, `${n} added. Move people into it below.`) }) });
  body.replaceChildren(h('section', { 'aria-label': 'Households', class: 'hh-page' },
    intro({ title: 'Households', short: 'Who is in which household, and its agent.',
      more: 'Each household has its own household agent, shared calendars and lists. People outside a household see none of its calendars.' }),
    list, group('', { label: 'New household' }, addRow), msg));

  async function send(path, method, payload, done) {
    msg.textContent = 'Saving…';
    const r = await api(path, { method, body: payload }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { msg.textContent = out.message || 'That did not save just now.'; return false; }
    data = out;
    msg.textContent = done || 'Saved.';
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
    return setRow({ title: p.display_name, short: `@${p.username}`, control: pick, cls: 'hh-person', attrs: { 'data-user': p.username } });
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

  // Phase 4: the household's add-ons, each a switch. Home Assistant and the speaker are the first household's alone.
  const LISTS = { live: 'Lists are in Home Assistant.', prepared: 'Lists are kept by Logos until Home Assistant is on.', off: '' };
  function addonRows(x) {
    return (data.addons || []).map((a) => {
      const blocked = !x.first && a.first_only;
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
    const people = x.members.length ? x.members.map((p) => person(p, x.id)) : [setRow({ title: 'People', short: 'No one yet.', cls: 'hh-empty' })];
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
    if (!data.households.length) {
      list.replaceChildren(emptyState({ icon: 'people', heading: 'One household: everyone',
        text: 'There is no household agent here, so everyone sees everyone’s calendars. Add a household to start.' }));
      return;
    }
    const outside = data.outside.length ? group('Not in a household', { cls: 'hh-card hh-outside', label: 'Not in a household', note: 'They see only their own calendar.' },
      ...data.outside.map((p) => person(p, ''))) : '';
    list.replaceChildren(...data.households.map(card), outside);
  }

  getJSON(PATH).then((d) => { data = d; draw(); if (d.households.some((x) => x.agent_state === 'setting_up')) refresh(); })
    .catch(() => list.replaceChildren(h('p', { class: 'none' }, 'The households could not be loaded just now.')));
  return () => { alive = false; clearTimeout(timer); shut(); };
}

// "2 households": the row's value in Settings.
export async function householdsSummary() {
  const d = await getJSON(PATH);
  const n = (d.households || []).length;
  return n > 1 ? `${n} households` : n ? '1 household' : '';
}
