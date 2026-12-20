// The households of this Logos (F50; docs/households.md), as the Household page shows them (10 Dec: Settings ›
// Households and Manage › People were two pages about the same thing; this is their one page, drawn by people.js).
// For whoever manages Logos: each household's people (a row each, opening the person's page: people.js gives the rows),
// then the household itself: its name, its agent, its add-ons as switches, Delete last in red. Which household a person
// is in, and whether they are its admin, are on the person's own page. Forms open in a sheet.
//
// With several households (20 Dec: "as a multi household page this is poor": every household's groups flowed into the
// same columns, one's people under another's switches) the page is a list and a detail. The list: a card per household
// with who is in it, its agent and what it still needs, then New household. The detail: the chosen household alone, in
// fixed groups (People, Agents, Household, Add-ons), the add-ons it cannot have yet folded away under their reason. On
// a phone the list is the page and a card opens its household, with a way back. One household is drawn as before.
import { h, api, getJSON, loading, ask, formSheet } from './util.js';
import { setRow, group, actionRow, button, toggle, valueButton, slot, foldMore } from './setting.js';

const PATH = '/api/v2/households';
const AGENT_STATE = { running: 'Running', stopped: 'Not running', none: '' };
// The household chosen in the list, and whether a phone shows it (not the list): kept while the app is open, so coming
// back from a person's or an agent's page lands where it was left.
let chosen = '', opened = false;
const KEEP = 'logos.households.shown';
try { const k = JSON.parse(sessionStorage.getItem(KEEP) || 'null'); if (k) { chosen = String(k.id || ''); opened = !!k.open; } } catch (e) { /* the first one */ }
const keep = () => { try { sessionStorage.setItem(KEEP, JSON.stringify({ id: chosen, open: opened })); } catch (e) { /* this page only */ } };

// peopleRows(members): the rows of these people (people.js). onData(data | null): each time the households are read
// (null: this person may not read them, or they could not be read), so the page can draw what is not a household's.
// Returns { nodes, add, msg, stop }: the households' groups, the "New household" row, the status line.
export function householdsPart({ peopleRows, agentRows = () => [], connectorsRow = () => null, musicRow = () => null, agentsMayRows = () => [], onData = () => {} }) {
  let alive = true, data = null, close = null;
  const msg = h('p', { class: 'when hh-msg', role: 'status' });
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
  const add = actionRow({ title: 'New household', short: 'Its own agent, shared calendars and lists.', label: 'Add', btnCls: 'hh-add', cls: 'hh-new-row',
    onClick: () => nameSheet({ title: 'New household', id: 'hh-new-name', submit: 'Add household',
      onSave: (n) => send(PATH, 'POST', { name: n }, `${n} added.`) }) });
  const newHousehold = () => add.button.click();

  async function send(path, method, payload, done) {
    msg.textContent = 'Saving…';
    const r = await api(path, { method, body: payload }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { msg.textContent = out.message || 'That did not save just now.'; return false; }
    // A household just added is the one shown.
    const had = new Set(((data && data.households) || []).map((x) => x.id));
    const fresh = method === 'POST' && path === PATH ? (out.households || []).find((x) => !had.has(x.id)) : null;
    if (fresh) { chosen = fresh.id; opened = true; }
    data = out;
    // What the server could not do by itself (7 Dec: a chat id written by hand it cannot tell is theirs), after "moved".
    msg.textContent = [done || 'Saved.', ...(out.notes || [])].join(' ');
    draw();
    return true;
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
  function addonRows(x, apart = false) {
    const can = [], cannot = [];
    for (const a of data.addons || []) {
      const why = x.blocked ? x.blocked[a.id] : (!x.first && a.first_only);
      const blocked = why && !x.addons[a.id] ? why : '';
      // The reason this household has (13 Dec: the first household without Home Assistant read "not possible yet for
      // another household"): the server's own, else the general one.
      const short = blocked ? blocked : a.id === 'lists' && x.addons.lists && LISTS[x.lists_mode] ? h('span', { class: 'hh-lists-mode' }, LISTS[x.lists_mode]) : '';
      const sw = toggle({ id: `hh-${x.id}-${a.id}`, label: `${a.label} for ${x.name}`, checked: !!x.addons[a.id], disabled: !!blocked,
        onChange: async (on, e) => {
          e.target.disabled = true;
          if (!await send(`${PATH}/${encodeURIComponent(x.id)}`, 'PATCH', { addons: { [a.id]: on } },
            `${a.label}: ${on ? 'on' : 'off'} for ${x.name}. Its agents restart to take it in.`)) {
            e.target.checked = !on; e.target.disabled = false;
          }
        } });
      (blocked ? cannot : can).push(setRow({ title: a.label, short, labelFor: `hh-${x.id}-${a.id}`, control: sw, cls: `hh-addon${blocked ? ' off' : ''}`, attrs: { 'data-addon': a.id } }));
    }
    return apart ? { can, cannot } : (data.addons || []).map((a) => [...can, ...cannot].find((r) => r.dataset.addon === a.id));
  }

  const renameOf = (x) => valueButton({ value: x.name, label: `Rename ${x.name}`, cls: 'hh-rename-btn',
    onOpen: () => nameSheet({ title: `Rename ${x.name}`, id: `hh-name-${x.id}`, value: x.name, submit: 'Save',
      onSave: (n) => send(`${PATH}/${encodeURIComponent(x.id)}`, 'PATCH', { name: n }, 'Renamed.') }) });
  const deleteRow = (x) => (!x.first && !x.agent && !x.members.length ? actionRow({ title: 'Delete this household', short: 'It has no one in it and no agent.', label: 'Delete', danger: true,
    btnAttrs: { 'aria-label': `Delete ${x.name}` },
    onClick: async () => {
      if (await ask({ title: `Delete ${x.name}?`, text: 'It has no one in it and no agent.', yes: 'Delete', danger: true })) {
        send(`${PATH}/${encodeURIComponent(x.id)}`, 'DELETE', undefined, `${x.name} deleted.`);
      }
    } }) : null);

  // ── several households: a list and a detail ──
  const people = (n) => (n ? `${n} ${n === 1 ? 'person' : 'people'}` : 'No one yet');
  const needsAgent = (x) => (!x.agent && x.agent_state !== 'setting_up') || x.agent_state === 'needs_attention';
  const agentWords = (x) => (x.agent_state === 'setting_up' ? 'Setting up its agent…' : x.agent_state === 'needs_attention' ? 'Its agent needs a look'
    : x.agent ? [x.agent_name, AGENT_STATE[x.agent_state]].filter(Boolean).join(' · ') : 'No household agent yet');
  function pickCard(x) {
    const on = (data.addons || []).filter((a) => x.addons[a.id]).length;
    return h('button', { type: 'button', class: `hh-pick${x.id === chosen ? ' on' : ''}`, 'data-household': x.id, 'aria-current': x.id === chosen ? 'true' : null,
      onclick: () => { chosen = x.id; opened = true; draw(); const d = list.nodes.find((n) => n.classList && n.classList.contains('hh-split')); if (d) d.querySelector('.hh-detail-h')?.focus(); } },
    h('strong', { class: 'hh-pick-name st-clip' }, x.name),
    h('span', { class: 'hh-pick-line' }, people(x.members.length)),
    h('span', { class: `hh-pick-line${needsAgent(x) ? ' attention' : ''}` }, agentWords(x)),
    h('span', { class: 'hh-pick-line' }, `${on} of ${(data.addons || []).length} add-ons on`));
  }
  function detail(x) {
    const ag = agentRows(x), { can, cannot } = addonRows(x, true);
    const fold = cannot.length ? foldMore(`Not available here yet (${cannot.length})`, h('div', { class: 'st-list hh-cannot' }, ...cannot)) : null;
    return h('div', { class: 'hh-detail hh-card', 'data-household': x.id },
      h('div', { class: 'hh-detail-head' },
        h('button', { type: 'button', class: 'linkish hh-back', onclick: () => { opened = false; draw(); } }, '‹ Households'),
        h('h2', { class: 'hh-detail-h', tabindex: -1 }, x.name)),
      h('div', { class: 'hh-detail-groups' },
        group('People', { cls: 'hh-people', label: `People of ${x.name}`, attrs: { 'data-household': x.id } },
          ...(x.members.length ? peopleRows(x.members) : [setRow({ title: 'No one yet', cls: 'hh-empty' })])),
        ag.length ? group('Agents', { cls: 'hh-agents', label: `Agents of ${x.name}`, attrs: { 'data-household': x.id } }, ...ag, ...agentsMayRows(x)) : null,
        group('Household', { cls: 'hh-own', label: `${x.name}: the household` },
          setRow({ title: 'Name', control: renameOf(x), cls: 'hh-name' }), agentRow(x), musicRow(x, (t) => { msg.textContent = t; }), connectorsRow(x), deleteRow(x)),
        group('Add-ons', { cls: 'hh-addons', label: `Add-ons of ${x.name}`, after: fold ? [fold.btn, fold.body] : [] }, ...can)));
  }
  function split() {
    if (!data.households.some((x) => x.id === chosen)) { chosen = data.households[0].id; opened = false; }
    keep();
    return h('div', { class: `hh-split${opened ? ' open' : ''}` },
      h('nav', { class: 'hh-rail', 'aria-label': 'Households' }, ...data.households.map(pickCard),
        h('button', { type: 'button', class: 'btn quiet hh-rail-new', onclick: newHousehold }, '+ New household')),
      detail(data.households.find((x) => x.id === chosen)));
  }

  function card(x) {
    const rename = valueButton({ value: x.name, label: `Rename ${x.name}`, cls: 'hh-rename-btn',
      onOpen: () => nameSheet({ title: `Rename ${x.name}`, id: `hh-name-${x.id}`, value: x.name, submit: 'Save',
        onSave: (n) => send(`${PATH}/${encodeURIComponent(x.id)}`, 'PATCH', { name: n }, 'Renamed.') }) });
    const many = data.households.length > 1;
    const canDelete = !x.first && !x.agent && !x.members.length;
    return [group(many ? x.name : 'People', { cls: 'hh-people', label: many ? `People of ${x.name}` : 'People', attrs: { 'data-household': x.id } },
      ...(x.members.length ? peopleRows(x.members) : [setRow({ title: 'No one yet', cls: 'hh-empty' })])),
    ...((ag) => (ag.length ? [group(many ? `${x.name}: agents` : 'Agents', { cls: 'hh-agents', label: many ? `Agents of ${x.name}` : 'Agents', attrs: { 'data-household': x.id } }, ...ag, ...agentsMayRows(x))] : []))(agentRows(x)),
    group(many ? `${x.name}: the household` : 'Household', { cls: 'hh-card', label: many ? `${x.name}: the household` : 'Household', attrs: { 'data-household': x.id } },
      setRow({ title: 'Name', control: rename, cls: 'hh-name' }),
      agentRow(x), ...addonRows(x), musicRow(x, (t) => { msg.textContent = t; }), connectorsRow(x),
      canDelete ? actionRow({ title: 'Delete this household', short: 'It has no one in it and no agent.', label: 'Delete', danger: true,
        btnAttrs: { 'aria-label': `Delete ${x.name}` },
        onClick: async () => {
          if (await ask({ title: `Delete ${x.name}?`, text: 'It has no one in it and no agent.', yes: 'Delete', danger: true })) {
            send(`${PATH}/${encodeURIComponent(x.id)}`, 'DELETE', undefined, `${x.name} deleted.`);
          }
        } }) : null)];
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
    if (!alive) return;
    onData(data);
    if (!data) { list.fill(); return; }
    // The households file is there and cannot be read (7 Dec): the page says why nothing is listed, in the server's
    // words (which name the file and the copy kept beside it), and offers no change, as the server would refuse it.
    add.hidden = !!data.broken || data.households.length > 1;      // with several, New household is in their list
    if (data.broken) { list.fill(h('p', { class: 'notice hh-broken', role: 'alert' }, data.broken)); return; }
    const outside = data.households.length && data.outside.length ? group('Not in a household', { cls: 'hh-people hh-outside', label: 'Not in a household' },
      ...peopleRows(data.outside)) : '';
    list.fill(...(data.households.length > 1 ? [split()] : data.households.flatMap(card)), outside);
  }

  getJSON(PATH).then((d) => { data = d; draw(); if (d.households.some((x) => x.agent_state === 'setting_up')) refresh(); })
    .catch(() => { data = null; draw(); });
  return { nodes: list.nodes, add, msg, stop: () => { alive = false; clearTimeout(timer); shut(); }, redraw: draw };
}

// "2 households": the row's value in Settings.
export async function householdsSummary() {
  const d = await getJSON(PATH);
  const n = (d.households || []).length;
  return n > 1 ? `${n} households` : n ? '1 household' : '';
}
