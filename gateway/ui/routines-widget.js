// Home's Routines widget: a button for each routine the person chose, in their order. A press runs it now, as saying its
// phrase would (POST …/routines/spoken/<id>/press), or, for an "At a time" routine someone asked an agent for, asks for
// its Run now (POST …/jobs/<id>/run). What may be chosen is what GET /api/v2/widgets/routines lists; the choice is kept
// with the login as `routines_home` (a list of the keys, in order). A routine that is gone is not drawn; one renamed
// shows its new name. docs/widgets.md.
import { h, api } from './util.js';
import { getPref, setPref } from './prefs.js';

const PREF = 'routines_home';
const WORDS = { busy: 'Running…', done: 'Done', queued: 'Queued', failed: 'Failed' };
const state = new Map();                 // key → 'busy' | 'done' | 'queued' | 'failed' (kept across redraws)
let said = '';                           // what happened to the last press, in words

const chosen = () => { const v = getPref(PREF, []); return Array.isArray(v) ? v.filter((k) => typeof k === 'string') : []; };
const pathOf = (key) => {
  const [agent, id] = key.replace(/^job:/, '').split('/');
  return key.startsWith('job:') ? `/api/v2/agents/${encodeURIComponent(agent)}/jobs/${encodeURIComponent(id)}/run`
    : `/api/v2/agents/${encodeURIComponent(agent)}/routines/spoken/${encodeURIComponent(id)}/press`;
};

// Every button of this routine, and the line under them, are set in place (never redrawn: the focus stays where it is).
function paint(key) {
  const now = state.get(key) || '';
  for (const b of document.querySelectorAll('.w-routine-btn')) {
    if (b.dataset.key !== key) continue;
    b.setAttribute('aria-disabled', String(now === 'busy'));   // not `disabled`: that would take the keyboard's focus away
    b.setAttribute('aria-busy', String(now === 'busy'));
    b.className = `btn quiet w-routine-btn${now ? ` is-${now}` : ''}`;
    b.querySelector('.w-routine-state').textContent = WORDS[now] || '';
  }
  for (const s of document.querySelectorAll('.w-routines-said')) s.textContent = said;
}
const settle = (key, phase, ms) => setTimeout(() => { if (state.get(key) === phase) { state.delete(key); paint(key); } }, ms);

async function press(key, name) {
  if (state.get(key) === 'busy') return;                   // a second tap while it runs: nothing
  state.set(key, 'busy'); said = ''; paint(key);
  const r = await api(pathOf(key), { method: 'POST', body: {} }).catch(() => null);
  const got = r ? await r.json().catch(() => null) : null;
  if (r && r.ok && !(got && got.problems)) {
    const job = key.startsWith('job:');
    state.set(key, job ? 'queued' : 'done'); said = '';
    paint(key); settle(key, job ? 'queued' : 'done', 2500);
    return;
  }
  state.set(key, 'failed');
  said = r && r.ok ? `${name}: ${got.problems === 1 ? 'one step was' : `${got.problems} steps were`} not done. The chat says which.`
    : `${name}: ${(got && got.message) || (r ? 'Logos could not run it.' : 'Logos did not answer.')}`;
  paint(key); settle(key, 'failed', 5000);
}

// The buttons, or (when asked) the choosing. Drawn once from the widget's data; renamed or deleted routines show on its
// next refresh (Home asks every 30 s).
export function routinesButtons(d, compact) {
  const list = (d && d.routines) || [];
  const byKey = new Map(list.map((r) => [r.key, r]));
  const root = h('div', { class: `w-routines-in${compact ? ' compact' : ''}` });
  let choosing = false;

  const labelOf = (r, group) => (group.filter((x) => x.name === r.name).length > 1 ? `${r.name} (${r.agent})` : r.name);

  function buttons() {
    const picks = chosen().filter((k) => byKey.has(k)).map((k) => byKey.get(k));
    if (!list.length) {
      return [h('div', { class: 'w-card' }, h('p', {}, 'No routines yet'), h('a', { class: 'btn quiet small', href: '#/agents' }, 'Open Routines'))];
    }
    if (!picks.length) {
      return [h('button', { type: 'button', class: 'btn quiet w-routines-pick', onclick: () => { choosing = true; view(); } }, 'Choose routines')];
    }
    return [h('div', { class: 'w-routine-grid', role: 'group', 'aria-label': 'Routines' }, ...picks.map((r) => {
      const name = labelOf(r, picks);
      const b = h('button', { type: 'button', class: 'btn quiet w-routine-btn', 'data-key': r.key, onclick: () => press(r.key, name) },
        h('span', { class: 'w-routine-name' }, name), h('span', { class: 'w-routine-state' }));
      return b;
    })), h('p', { class: 'when w-routines-said', role: 'status' }, said)];
  }

  function chooser() {
    const keep = chosen().filter((k) => byKey.has(k));
    const rest = list.filter((r) => !keep.includes(r.key));
    const save = (next) => { setPref(PREF, next); view(); };
    const move = (i, by) => { const l = [...keep]; const [x] = l.splice(i, 1); l.splice(i + by, 0, x); save(l); };
    const named = (r) => labelOf(r, list);
    const row = (r, i) => {
      const on = i !== null;
      const id = `w-routines-${r.key.replace(/[^a-z0-9]/gi, '-')}`;
      return h('li', { class: 'w-routines-row' },
        h('input', { id, type: 'checkbox', checked: on, onchange: (e) => save(e.target.checked ? [...keep, r.key] : keep.filter((k) => k !== r.key)) }),
        h('label', { for: id }, named(r)),
        on ? h('button', { type: 'button', class: 'place-btn', 'aria-label': `Move ${r.name} up`, title: 'Up', disabled: i === 0, onclick: () => move(i, -1) }, '↑') : null,
        on ? h('button', { type: 'button', class: 'place-btn', 'aria-label': `Move ${r.name} down`, title: 'Down', disabled: i === keep.length - 1, onclick: () => move(i, 1) }, '↓') : null);
    };
    return [h('div', { class: 'w-routines-choose', 'aria-label': 'Choose routines' },
      h('ul', { class: 'w-routines-list' }, ...keep.map((k, i) => row(byKey.get(k), i)), ...rest.map((r) => row(r, null))),
      h('button', { type: 'button', class: 'btn small w-routines-done', onclick: () => { choosing = false; view(); } }, 'Done'))];
  }

  function view() {
    root.replaceChildren(...(choosing && list.length ? chooser() : buttons()));
    for (const k of state.keys()) paint(k);
  }
  root._choose = () => { if (list.length) { choosing = true; view(); } };
  view();
  return [root];
}
