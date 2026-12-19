// Home's Routines widget: a button for each routine the person chose, in their order. A press runs it now, as saying its
// phrase would (POST …/routines/spoken/<id>/press), or, for a timed routine of an agent they may change, asks for its
// Run now (POST …/jobs/<id>/run). What may be chosen is what GET /api/v2/widgets/routines lists; the choice is kept
// with the login as `routines_home` (a list of the keys, in order). A routine that is gone is not drawn; one renamed
// shows its new name; a key the server did not list (an agent that was stopped, a failed read) is kept, not forgotten.
// docs/widgets.md.
import { h, api, getJSON } from './util.js';
import { getPref, setPref } from './prefs.js';

const PREF = 'routines_home';
const MAX = 24;
const WORDS = { busy: 'Running…', again: 'Started elsewhere', done: 'Done', queued: 'Queued', asked: 'Asked', partly: 'Partly done', failed: 'Failed' };
const state = new Map();                 // key → a phase (kept across redraws)
let said = '';                           // what went wrong with the last press, in words (gone at the next press, or after 8 s)
let saidTimer = 0;
// One line for all of them, moved into whichever widget is drawn: so a redraw does not announce it again.
const sayEl = h('p', { class: 'notice w-routines-said', hidden: true });

const chosen = () => { const v = getPref(PREF, []); return Array.isArray(v) ? v.filter((k) => typeof k === 'string') : []; };
const agentOf = (key) => key.replace(/^job:/, '').split('/')[0];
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
    b.setAttribute('aria-disabled', String(now === 'busy' || b.classList.contains('is-off')));   // not `disabled`: that would take the keyboard's focus away
    b.setAttribute('aria-busy', String(now === 'busy'));
    b.className = `btn quiet w-routine-btn${b.classList.contains('is-off') ? ' is-off' : ''}${now ? ` is-${now}` : ''}`;
    b.querySelector('.w-routine-state').textContent = WORDS[now] || '';
    const off = b.classList.contains('is-off');
    b.setAttribute('aria-label', `${b.dataset.name}${off ? ', off' : ''}${now ? `, ${WORDS[now].replace('…', '').toLowerCase()}` : ''}`);   // the name stays whatever it is doing
  }
  paintSaid();
}
function paintSaid() {
  if (sayEl.textContent !== said) sayEl.textContent = said;
  if (said) sayEl.setAttribute('role', 'alert'); else sayEl.removeAttribute('role');
  sayEl.hidden = !said;
}
const settle = (key, phase, ms) => setTimeout(() => { if (state.get(key) === phase) { state.delete(key); paint(key); } }, ms);
const sayFor = (words) => { clearTimeout(saidTimer); said = words; if (words) saidTimer = setTimeout(() => { said = ''; paintSaid(); }, 8000); };

async function press(key, name) {
  if (state.get(key) === 'busy') return;                   // a second tap while it runs: nothing
  state.set(key, 'busy'); sayFor(''); paint(key);
  const r = await api(pathOf(key), { method: 'POST', body: {} }).catch(() => null);
  const got = r ? await r.json().catch(() => null) : null;
  let phase = 'failed', words = '';
  if (r && r.ok) window.dispatchEvent(new Event('logos:routine-ran'));       // the Timers widget looks again (widgets.js)
  if (r && r.ok && got) {
    const bad = got.problems || 0, all = got.steps || 0;
    if (got.again) phase = 'again';                          // another device pressed it just now: not claimed as done
    else if (!bad) phase = key.startsWith('job:') ? 'queued' : got.asked ? 'asked' : 'done';
    else if (all && bad < all) { phase = 'partly'; words = `${name}: partly done. ${bad === 1 ? 'One step was' : `${bad} steps were`} not done. The chat says which.`; }
    else words = `${name}: nothing was done. The chat says why.`;
  } else words = `${name}: ${(got && got.message) || (r && r.status === 404 ? 'That routine is no longer there.' : r ? 'Logos could not run it.' : 'Logos did not answer.')}`;
  state.set(key, phase); sayFor(words); paint(key); settle(key, phase, phase === 'failed' || phase === 'partly' ? 5000 : 2500);
}

// Where the focus was inside `root`, found again after it is drawn anew (the key and which control of it).
const focusMark = (root) => { const a = document.activeElement; return a && root.contains(a) && a.dataset ? a.dataset.focus || '' : ''; };
function refocus(root, mark) {
  if (!mark) return;
  const el = [...root.querySelectorAll('[data-focus]')].find((e) => e.dataset.focus === mark && !e.disabled)
    || [...root.querySelectorAll('[data-focus]')].find((e) => e.dataset.focus.split('|')[0] === mark.split('|')[0] && !e.disabled);
  if (el) el.focus();
}

// The buttons, or (when asked) the choosing.
export function routinesButtons(d, compact) {
  let data = d || {};
  const index = () => new Map(((data && data.routines) || []).map((r) => [r.key, r]));
  let byKey = index();
  const root = h('div', { class: `w-routines-in${compact ? ' compact' : ''}` });
  let choosing = false, note = '';
  const total = () => ((data && data.routines) || []).length;

  const labelOf = (r, group) => (group.filter((x) => x.name === r.name).length > 1 ? `${r.name} (${r.agent})` : r.name);

  function buttons() {
    const picks = chosen().filter((k) => byKey.has(k)).map((k) => byKey.get(k));
    if (!total()) {
      return [h('div', { class: 'w-card' }, h('p', {}, 'No routines yet'), h('a', { class: 'btn quiet small', href: '#/agents' }, 'Open Routines'))];
    }
    if (!picks.length) {
      return [h('button', { type: 'button', class: 'btn quiet w-routines-pick', 'data-focus': 'pick', onclick: () => open() }, 'Choose routines')];
    }
    return [h('div', { class: 'w-routine-grid', role: 'group', 'aria-label': 'Routines' }, ...picks.map((r) => {
      const name = labelOf(r, picks);
      const off = r.on === false;                                // turned off: greyed out, a press does nothing
      return h('button', { type: 'button', class: `btn quiet w-routine-btn${off ? ' is-off' : ''}`, 'data-key': r.key, 'data-focus': r.key, 'data-name': name,
        'aria-label': off ? `${name}, off` : name, ...(off ? { 'aria-disabled': 'true' } : {}), onclick: () => { if (!off) press(r.key, name); } },
        h('span', { class: 'w-routine-name' }, name), off ? h('span', { class: 'w-routine-offtag' }, 'Off') : null,
        h('span', { class: 'w-routine-state', 'aria-hidden': 'true' }));
    })), sayEl];
  }

  // Gone for certain: its agent's list was read in full and it is not in it. Anything else is kept.
  const gone = (k) => {
    const known = k.startsWith('job:') ? data.jobs_known : data.known;
    return Array.isArray(known) && known.includes(agentOf(k)) && !byKey.has(k);
  };

  function chooser() {
    const all = chosen().filter((k) => !gone(k));
    const shown = all.filter((k) => byKey.has(k));
    const rest = ((data && data.routines) || []).filter((r) => !all.includes(r.key));
    const save = async (next) => {
      const prev = chosen();
      note = ''; view();
      const ok = await setPref(PREF, next);
      if (!ok) { await setPref(PREF, prev); note = 'That could not be saved just now.'; }
      view();
    };
    const move = (k, by) => {
      const at = shown.indexOf(k), other = shown[at + by];
      if (other === undefined) return;
      const l = [...all]; const i = l.indexOf(k), j = l.indexOf(other);
      l[i] = other; l[j] = k; save(l);
    };
    const full = all.length >= MAX;
    const row = (r, on) => {
      const id = `w-routines-${r.key.replace(/[^a-z0-9]/gi, '-')}`;
      const at = shown.indexOf(r.key);
      return h('li', { class: 'w-routines-row' },
        h('input', { id, type: 'checkbox', checked: on, disabled: !on && full, 'data-focus': `${r.key}|box`,
          onchange: (e) => save(e.target.checked ? [...all, r.key] : all.filter((k) => k !== r.key)) }),
        h('label', { for: id }, labelOf(r, (data.routines || [])) + (r.on === false ? ' (off)' : '')),
        on ? h('button', { type: 'button', class: 'place-btn', 'data-focus': `${r.key}|up`, 'aria-label': `Move ${r.name} up`, title: 'Up', disabled: at === 0, onclick: () => move(r.key, -1) }, '↑') : null,
        on ? h('button', { type: 'button', class: 'place-btn', 'data-focus': `${r.key}|down`, 'aria-label': `Move ${r.name} down`, title: 'Down', disabled: at === shown.length - 1, onclick: () => move(r.key, 1) }, '↓') : null);
    };
    return [h('div', { class: 'w-routines-choose', 'aria-label': 'Choose routines' },
      h('ul', { class: 'w-routines-list' }, ...shown.map((k) => row(byKey.get(k), true)), ...rest.map((r) => row(r, false))),
      full ? h('p', { class: 'when' }, `Up to ${MAX} routines.`) : null,
      note ? h('p', { class: 'notice', role: 'alert' }, note) : null,
      h('button', { type: 'button', class: 'btn small w-routines-done', 'data-focus': 'done', onclick: () => { choosing = false; note = ''; view(); } }, 'Done'))];
  }

  function view() {
    const mark = focusMark(root);
    root.replaceChildren(...(choosing && total() ? chooser() : buttons()));
    for (const k of state.keys()) paint(k);
    paintSaid();
    refocus(root, mark);
  }
  // The choosing starts from a fresh list that includes the timed routines (the widget's own list leaves them out until
  // one is chosen: each is a call into its agent).
  async function open() {
    choosing = true; view();
    const fresh = await getJSON('/api/v2/widgets/routines?jobs=1').catch(() => null);
    if (fresh && Array.isArray(fresh.routines)) { data = fresh; byKey = index(); view(); }
  }
  root._choose = () => { if (total()) open(); else root.querySelector('a, button')?.focus(); };   // none at all: the link to Routines is what there is
  view();
  return [root];
}
