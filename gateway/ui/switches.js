// Settings › Switches and plugs (4 Dec): which switches and plugs Logos may turn on and off. The household's admin
// ticks them from what Home Assistant has; none is ticked to begin with. The house service keeps the list and refuses
// every other switch, whatever asks (gateway/house_switches_api.py, gateway/house_service.py). What each agent may do
// with the chosen ones is in Settings › Permissions (Switches and plugs). Ticks are saved together with Save: the
// house service restarts once (a few seconds), not once a tick.
import { h, api, getJSON, loading, emptyState } from './util.js';
import { intro, group, setRow, actionRow, blocks, slot, toggle } from './setting.js';

const PATH = '/api/v2/house/switches';
// The line under a name is the device itself; the switch beside it is whether Logos may switch it (5 Dec: "toggle
// off · On now" read as a contradiction), so the key above the list says which is which.
const says = (s) => (s.state === 'on' ? 'It’s on now' : s.state === 'off' ? 'It’s off now' : 'Not answering now');
const KEY = 'Turned on here means Logos may switch it.';

export function switchesPage(body) {
  let alive = true, data = null, picked = new Set(), saved = new Set(), busy = false;
  const msg = h('p', { class: 'when sw-msg', role: 'status' });
  const key = h('p', { class: 'when sw-key', hidden: true }, KEY);
  const list = slot(group('Switches and plugs', { label: 'Switches and plugs', list: h('div', { class: 'rows' }, loading('rows', 4)) }));
  const save = actionRow({ title: 'None chosen', short: 'Nothing to save.', label: 'Save', cls: 'sw-save', btnCls: 'sw-save-btn',
    onClick: () => put() });
  const foot = group('', { label: 'Save', cls: 'sw-foot', after: msg }, save);
  foot.hidden = true;
  body.replaceChildren(blocks(
    intro({ title: 'Switches and plugs', short: 'The switches and plugs Logos may turn on and off.',
      more: ['Logos switches only what is ticked here: an agent asked in chat, a quick command at the speaker, a routine. Any other switch is refused by Logos itself, whatever asks. None is ticked to begin with.',
        'On and off only. Tick what is safe to switch without anyone looking at it. What each agent may do with these is in Settings › Permissions, under Switches and plugs.',
        'Settings of a device (a child lock, a speaker’s mute, a robot vacuum’s own switches) and switches hidden in Home Assistant are not offered here.'] }),
    key, ...list.nodes, foot));

  const changes = () => [...picked].filter((x) => !saved.has(x)).length + [...saved].filter((x) => !picked.has(x)).length;
  function count() {
    const n = picked.size, c = changes();
    save.querySelector('.st-title').textContent = n === 0 ? 'None chosen' : n === 1 ? '1 chosen' : `${n} chosen`;
    save.querySelector('.st-short').textContent = c === 0 ? 'Nothing to save.' : c === 1 ? '1 change not saved yet.' : `${c} changes not saved yet.`;
    save.button.disabled = busy || c === 0;
    save.dataset.changes = String(c);
  }
  const line = (s) => setRow({ title: s.name || s.id, short: says(s), cls: 'sw-row', attrs: { 'data-id': s.id, 'data-ticked': picked.has(s.id) ? '1' : '0' },
    control: toggle({ label: `Logos may switch ${s.name || s.id}${s.room ? ` (${s.room})` : ''}`, checked: picked.has(s.id),
      onChange: (on, e) => {
        if (on) picked.add(s.id); else picked.delete(s.id);
        e.target.closest('.sw-row').dataset.ticked = on ? '1' : '0';
        msg.textContent = '';
        count();
      } }) });
  function draw() {
    if (!alive || !data) return;
    key.hidden = true;
    if (!data.ready) {
      foot.hidden = true;
      list.fill(group('', { label: 'Switches and plugs' }, emptyState({ icon: 'plug', heading: 'The switches could not be read',
        text: data.message || 'Home Assistant did not answer just now.' })));
      return;
    }
    const all = data.switches || [], gone = data.gone || [];
    if (!all.length && !gone.length) {
      foot.hidden = true;
      list.fill(group('', { label: 'Switches and plugs' }, emptyState({ icon: 'plug', heading: 'No switches or plugs in Home Assistant',
        text: 'One added there shows here, not ticked.' })));
      return;
    }
    const rooms = [];
    for (const s of all) {
      const name = s.room || 'No room';
      let r = rooms.find((x) => x.name === name);
      if (!r) rooms.push(r = { name, rows: [] });
      r.rows.push(s);
    }
    const groups = rooms.map((r) => group(r.name, { label: `Switches and plugs: ${r.name}`, cls: 'sw-room' }, ...r.rows.map(line)));
    if (gone.length) {
      groups.push(group('No longer in Home Assistant', { label: 'No longer in Home Assistant', cls: 'sw-gone',
        note: 'Chosen before, and gone or renamed there since. Logos cannot switch them.' },
      ...gone.map((id) => line({ id, name: id, state: '' }))));
    }
    list.fill(groups);
    foot.hidden = false;
    key.hidden = false;
    count();
  }
  function take(d) {
    data = d;
    saved = new Set([...(d.switches || []).filter((s) => s.ticked).map((s) => s.id), ...(d.gone || [])]);
    picked = new Set(saved);
  }
  async function put() {
    if (busy || !changes()) return;
    busy = true; count();
    msg.textContent = 'Saving…';
    const r = await api(PATH, { method: 'PUT', body: { switches: [...picked].sort() } }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    busy = false;
    if (!alive) return;
    if (!r || !r.ok) { msg.textContent = d.message || 'That did not save just now.'; count(); return; }
    take(d); draw();
    const n = picked.size;
    msg.textContent = n === 0 ? 'Saved. Logos switches no switch or plug.'
      : `Saved. Logos may switch ${n === 1 ? 'the one chosen' : `the ${n} chosen`}, within a few seconds.`;
  }

  getJSON(PATH).then((d) => { take(d); draw(); })
    .catch(() => list.fill(group('', { label: 'Switches and plugs' }, h('p', { class: 'none' }, 'The switches could not be loaded just now.'))));
  return () => { alive = false; };
}

// "2 chosen": the row's value in Settings.
export async function switchesSummary() {
  const d = await getJSON(PATH);
  const n = d.ticked || 0;
  return n === 0 ? 'None chosen' : `${n} chosen`;
}
