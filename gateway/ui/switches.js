// Settings › Switches and plugs: which switches and plugs Logos may turn on and off. The page lists only the ones
// it may switch, each with Remove; "Add" opens everything Home Assistant has, by room, with a search, to pick from
// (Home Assistant files many things as a switch: a speaker's Do not disturb, a hoover's rooms). None is allowed to
// begin with. The house service keeps the list and refuses every other switch, whatever asks
// (gateway/house_switches_api.py, gateway/house_service.py). What each agent may do with the allowed ones is in
// Settings › Permissions (Switches and plugs). A change is saved at once: Remove one by one, Add all that were
// picked together (the house service restarts once, a few seconds).
import { h, api, getJSON, loading, emptyState, formSheet } from './util.js';
import { intro, group, actionRow, blocks, slot } from './setting.js';

const PATH = '/api/v2/house/switches';
const says = (s) => (s.state === 'on' ? 'on now' : s.state === 'off' ? 'off now' : 'not answering now');

export function switchesPage(body) {
  let alive = true, data = null, busy = false;
  const msg = h('p', { class: 'when sw-msg', role: 'status' });
  const list = slot(group('', { label: 'What Logos may switch', list: h('div', { class: 'rows' }, loading('rows', 2)) }));
  const add = actionRow({ title: 'Add a switch or plug', label: 'Add', cls: 'sw-add', btnCls: 'sw-add-btn', onClick: () => pick() });
  add.button.disabled = true;
  body.replaceChildren(blocks(
    intro({ title: 'Switches and plugs', short: 'Allow only what is safe to switch with no one looking.',
      more: ['Any other switch is refused by Logos itself, whatever asks: an agent, a quick command, a routine. What each agent may do with these is in Settings › Permissions.',
        'Settings of a device (a child lock, a speaker’s mute) and switches hidden in Home Assistant are not offered here.'] }),
    ...list.nodes, group('', { label: 'Add a switch or plug', after: msg }, add)));

  const allowed = () => [...(data.switches || []).filter((s) => s.ticked), ...(data.gone || []).map((id) => ({ id, name: id, gone: true }))];
  const others = () => (data.switches || []).filter((s) => !s.ticked);

  async function put(ids, done) {
    if (busy) return false;
    busy = true; msg.textContent = 'Saving…';
    const r = await api(PATH, { method: 'PUT', body: { switches: [...ids].sort() } }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    busy = false;
    if (!alive) return false;
    if (!r || !r.ok) { msg.textContent = d.message || 'That did not save just now.'; return false; }
    data = d; draw();
    msg.textContent = done;
    return true;
  }

  const row = (s) => actionRow({ title: s.name || s.id, cls: 'sw-row', attrs: { 'data-id': s.id },
    short: s.gone ? 'No longer in Home Assistant: Logos cannot switch it.' : [s.room, says(s)].filter(Boolean).join(' · '),
    label: 'Remove', danger: true, btnAttrs: { 'aria-label': `Remove ${s.name || s.id}: Logos may no longer switch it` },
    onClick: async (e) => {
      e.target.disabled = true;
      if (!await put(allowed().filter((x) => x.id !== s.id).map((x) => x.id), `Logos may no longer switch ${s.name || s.id}.`)) e.target.disabled = false;
    } });

  function draw() {
    if (!alive || !data) return;
    if (!data.ready) {
      add.button.disabled = true;
      list.fill(group('', { label: 'What Logos may switch' }, emptyState({ icon: 'plug', heading: 'The switches could not be read',
        text: data.message || 'Home Assistant did not answer just now.' })));
      return;
    }
    const mine = allowed();
    add.button.disabled = !others().length;
    list.fill(group('', { label: 'What Logos may switch', cls: 'sw-allowed' }, ...(mine.length ? mine.map(row)
      : [emptyState({ icon: 'plug', heading: 'Logos may switch nothing yet',
        text: (data.switches || []).length ? '' : 'Home Assistant has no switches or plugs.' })])));
  }

  // Everything else Home Assistant has, by room, with a search: tick, then Add.
  function pick() {
    if (!data || !data.ready) return;
    const rest = others();
    const rooms = [];
    for (const s of rest) {
      const name = s.room || 'No room';
      let r = rooms.find((x) => x.name === name);
      if (!r) rooms.push(r = { name, rows: [] });
      r.rows.push(s);
    }
    const boxes = [];
    const sections = rooms.map((r) => {
      const lines = r.rows.map((s) => {
        const box = h('input', { type: 'checkbox', value: s.id, 'aria-label': `${s.name || s.id}${s.room ? ` (${s.room})` : ''}` });
        boxes.push(box);
        return h('label', { class: 'sw-pick', 'data-id': s.id }, box,
          h('span', { class: 'sw-pick-text' }, h('strong', {}, s.name || s.id), h('span', { class: 'when' }, says(s))));
      });
      return h('section', { class: 'sw-pick-room' }, h('h3', { class: 'st-h' }, r.name), ...lines);
    });
    const none = h('p', { class: 'none', hidden: true }, 'Nothing by that name.');
    const find = h('input', { type: 'search', class: 'sw-find', placeholder: 'Search', 'aria-label': 'Search the switches and plugs', autocomplete: 'off', spellcheck: 'false' });
    find.addEventListener('input', () => {
      const q = find.value.trim().toLowerCase();
      let shown = 0;
      for (const sec of sections) {
        let any = 0;
        for (const l of sec.querySelectorAll('.sw-pick')) { l.hidden = !!q && !l.textContent.toLowerCase().includes(q); if (!l.hidden) any += 1; }
        sec.hidden = !any; shown += any;
      }
      none.hidden = shown > 0;
    });
    formSheet({ title: 'Add a switch or plug', save: 'Add', cls: 'sw-sheet', focus: rest.length > 8 ? find : null,
      body: h('div', { class: 'st-form sw-pick-list' }, rest.length > 8 ? h('div', { 'data-fs-ignore': '' }, find) : null, ...sections, none),
      onSave: async () => {
        const ids = boxes.filter((b) => b.checked).map((b) => b.value);
        if (!ids.length) return 'Tick one first.';
        const n = ids.length;
        return (await put([...allowed().map((x) => x.id), ...ids], `Logos may switch ${n === 1 ? 'it' : `the ${n} added`}, within a few seconds.`)) || msg.textContent;
      } });
  }

  getJSON(PATH).then((d) => { data = d; draw(); })
    .catch(() => list.fill(group('', { label: 'What Logos may switch' }, h('p', { class: 'none' }, 'The switches could not be loaded just now.'))));
  return () => { alive = false; };
}

// "2 allowed": the row's value in Settings.
export async function switchesSummary() {
  const d = await getJSON(PATH);
  const n = d.ticked || 0;
  return n === 0 ? 'None allowed' : `${n} allowed`;
}
