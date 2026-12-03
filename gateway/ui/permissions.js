// Settings › Permissions (stage 1, 3 Dec): what each agent may read and do, ability by ability, from the rules in force
// (gateway/permissions.py, /api/v2/permissions, docs/permissions.md). Read only: nothing here changes a rule yet.
// Each cell also says how strongly it holds (Locked, Checked, Setting, Told: which rules are real and which are only
// words to the AI), with a mark that is an icon and words, never colour alone; a filter narrows the page to the cells
// that are only told to the AI, or held only by a setting.
// A desktop: one grid per area (abilities down, agents across), each cell its level and mark; a cell opens its details
// in the side panel beside the page (a sheet where there is none). A phone: one agent at a time (a switch at the top),
// its abilities as rows, each with its level and mark, opening the same details in a sheet.
import { h, getJSON, loading, emptyState, sheet, icon, ICONS } from './util.js';
import { setRow, intro, group, valueButton, blocks, block, slot } from './setting.js';

const PATH = '/api/v2/permissions';
const WIDE = '(min-width: 820px)';
let picked = '';                                  // the agent a phone shows, kept while the page is redrawn
let only = 'all';                                 // the filter: all, told, setting

const MARKS = { locked: ICONS.lock, checked: ICONS.shield, setting: ICONS.gear, told: ICONS.chat };
const FILTERS = [
  { id: 'all', name: 'All' },
  { id: 'told', name: 'Only told to the AI' },
  { id: 'setting', name: 'Setting only' },
];

const strengthOf = (d, id) => (d.strengths || []).find((s) => s.id === id) || { id, name: id, short: '' };
const levelName = (d, cell) => (d.scale.find((s) => s.id === cell.level) || {}).name || cell.level;

// The mark for how strongly a cell holds: its icon, and its name as a tooltip (the cell's own label says it in words).
function strMark(d, id, { words = false } = {}) {
  const s = strengthOf(d, id);
  return h('span', { class: `perm-str perm-str-${id}`, title: `${s.name}: ${s.short}`, 'data-strength': id,
    ...(words ? {} : { 'aria-hidden': 'true' }) }, icon(MARKS[id] || ICONS.alert), words ? h('span', { class: 'perm-str-name' }, s.name) : '');
}

// A row of tabs (the agent switch, the filter): arrow keys, Home and End pick along it, as on Settings › Your voice.
function arrows(el) {
  el.addEventListener('keydown', (e) => {
    const tabs = [...el.querySelectorAll('[role="tab"]')], i = tabs.indexOf(document.activeElement);
    const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (i < 0 || to == null) return;
    e.preventDefault();
    tabs[(to + tabs.length) % tabs.length].click();
  });
  return el;
}

const matches = (cell) => only === 'all' || cell.strength === only;

// `code` in the server's words (a setting, a rule's name) drawn as code.
const words = (text) => String(text || '').split(/`([^`]+)`/).map((part, i) => (i % 2 ? h('code', {}, part) : part));

// The details of one cell: what it allows, how strongly each part of it holds and what holds it, where its value comes
// from, and that it cannot be changed here yet. A desktop with the side panel: there; anywhere else: a sheet.
function details(d, area, ab, agent, cell) {
  const s = strengthOf(d, cell.strength);
  const partRow = (p) => h('li', { class: `perm-part perm-part-${p.strength}` }, strMark(d, p.strength, { words: true }),
    h('span', { class: 'perm-part-text' }, h('span', {}, ...words(p.what)), h('span', { class: 'when block' }, ...words(p.where))));
  const lines = [
    h('p', { class: 'perm-d-level' }, h('span', { class: `perm-level perm-${cell.level}` }, levelName(d, cell)),
      h('span', { class: 'perm-d-str' }, strMark(d, cell.strength, { words: true })),
      cell.locked ? h('span', { class: 'perm-d-locked' }, 'Fixed rule') : ''),
    h('p', {}, ...words(cell.allows)),
    cell.note ? h('p', { class: 'when' }, cell.note.charAt(0).toUpperCase() + cell.note.slice(1), '.') : '',
    h('section', { class: 'perm-d-parts', 'aria-label': 'How strongly it holds' },
      h('h3', {}, 'How strongly it holds'),
      h('p', { class: 'when' }, (cell.parts || []).length > 1 ? `${s.name} overall: as strong as its weakest part.` : `${s.name}: ${s.short}`),
      h('ul', {}, ...(cell.parts || []).map(partRow))),
    (cell.gaps || []).length ? h('section', { class: 'perm-d-parts perm-d-gaps', 'aria-label': 'Not caught' },
      h('h3', {}, 'Not caught'), h('ul', {}, ...cell.gaps.map(partRow))) : '',
    cell.locked && cell.lock_reason ? h('p', { class: 'perm-d-why' }, h('strong', {}, 'Why it is fixed: '), ...words(cell.lock_reason)) : '',
    h('dl', { class: 'perm-d-facts' },
      h('dt', {}, 'Enforced by'), h('dd', {}, ...words(cell.enforced)),
      h('dt', {}, 'Set by'), h('dd', {}, ...words(cell.source))),
    h('p', { class: 'when perm-d-fixed' }, 'Not changeable here yet.'),
  ];
  const title = `${agent.display_name}: ${area.name} · ${ab.name}`;
  const panel = document.querySelector('.settings-layout.st-panel-on .st-panel');
  if (panel) {
    panel.replaceChildren(h('h2', { class: 'st-panel-title' }, title), h('div', { class: 'perm-details' }, ...lines));
    return;
  }
  sheet({ title, body: h('div', { class: 'perm-details st-details' }, ...lines) });
}

// One cell's words: the level, the note that goes with it ("in chat only"), and how strongly it holds.
const cellWords = (d, cell) => `${levelName(d, cell)}${cell.note ? ` (${cell.note})` : ''}; ${strengthOf(d, cell.strength).name}`
  + `${cell.locked ? ', fixed rule' : ''}`;

// The filter's empty page.
const nothing = () => block('perm-none', h('p', { class: 'none' },
  only === 'told' ? 'Nothing here rests only on what the AI is told.' : 'Nothing here rests only on a setting.'));

// A desktop: one block per area, its abilities down and the agents across; with a filter, only the abilities with a
// cell that matches, the others in the row dimmed.
function grids(d) {
  const out = d.areas.map((area) => {
    const abs = area.abilities.filter((ab) => d.agents.some((a) => matches(ab.cells[a.name])));
    if (!abs.length) return null;
    return block('perm-area', h('h2', { class: 'st-h' }, area.name),
      h('div', { class: 'perm-scroll st-content' },
        h('table', { class: 'perm-grid', style: `min-width: ${140 + 100 * d.agents.length}px`, 'aria-label': `${area.name}: what each agent may do` },
          h('thead', {}, h('tr', {}, h('th', { scope: 'col', class: 'perm-ab' }, h('span', { class: 'visually-hidden' }, 'Ability')),
            ...d.agents.map((a) => h('th', { scope: 'col', class: 'perm-agent' },
              h('span', { class: `dot ${a.name}`, style: `background: var(--agent-${a.name}, var(--${a.name}, var(--accent)))`, 'aria-hidden': 'true' }),
              h('span', {}, a.display_name))))),
          h('tbody', {}, ...abs.map((ab) => h('tr', { 'data-ability': ab.id },
            h('th', { scope: 'row', class: 'perm-ab' }, ab.name),
            ...d.agents.map((a) => {
              const cell = ab.cells[a.name];
              const btn = h('button', { type: 'button', class: `perm-cell perm-${cell.level}${cell.locked ? ' perm-locked' : ''}${matches(cell) ? '' : ' perm-dim'}`,
                'aria-label': `${a.display_name}, ${area.name} ${ab.name}: ${cellWords(d, cell)}`,
                'aria-haspopup': 'dialog', 'data-agent': a.name, 'data-ability': ab.id, 'data-strength': cell.strength },
              h('span', { class: 'perm-level-name' }, levelName(d, cell)), strMark(d, cell.strength),
              cell.note ? h('span', { class: 'perm-note' }, cell.note) : '');
              btn.addEventListener('click', () => {
                for (const c of document.querySelectorAll('.perm-cell.perm-current')) c.classList.remove('perm-current');
                btn.classList.add('perm-current');
                details(d, area, ab, a, cell);
              });
              return h('td', {}, btn);
            })))))));
  }).filter(Boolean);
  return out.length ? out : [nothing()];
}

// A phone: the agent picked with a switch (one button per agent), then each area as a group of rows.
function agentSwitch(d, redraw) {
  const el = h('div', { class: 'st-tabs perm-seg', role: 'tablist', 'aria-label': 'Agent' }, ...d.agents.map((a) => {
    const on = a.name === picked;
    const b = h('button', { type: 'button', role: 'tab', class: 'st-tab perm-seg-btn', 'aria-selected': String(on), tabindex: on ? '0' : '-1', 'data-agent': a.name },
      h('span', { class: 'dot', style: `background: var(--agent-${a.name}, var(--${a.name}, var(--accent)))`, 'aria-hidden': 'true' }),
      h('span', {}, a.display_name));
    b.addEventListener('click', () => { picked = a.name; redraw(); });
    return b;
  }));
  return block('perm-pick', arrows(el));
}

function rows(d) {
  const agent = d.agents.find((a) => a.name === picked) || d.agents[0];
  picked = agent.name;
  const out = d.areas.map((area) => {
    const abs = area.abilities.filter((ab) => matches(ab.cells[agent.name]));
    if (!abs.length) return null;
    return group(area.name, { cls: 'perm-area-rows' }, ...abs.map((ab) => {
      const cell = ab.cells[agent.name];
      const btn = valueButton({ value: levelName(d, cell), label: `${area.name} ${ab.name}: ${cellWords(d, cell)}`,
        cls: `perm-value perm-${cell.level}`, onOpen: () => details(d, area, ab, agent, cell) });
      btn.prepend(strMark(d, cell.strength));
      btn.dataset.ability = ab.id;
      btn.dataset.strength = cell.strength;
      return setRow({ title: ab.name, short: cell.note, control: btn, cls: `perm-row${cell.locked ? ' perm-locked' : ''}` });
    }));
  }).filter(Boolean);
  return out.length ? out : [nothing()];
}

// The key: what each mark means, and the filter.
function key(d, redraw) {
  const chips = h('div', { class: 'st-tabs perm-filters', role: 'tablist', 'aria-label': 'Show' }, ...FILTERS.map((f) => {
    const n = f.id === 'all' ? null : d.areas.reduce((t, ar) => t + ar.abilities.reduce((u, ab) =>
      u + d.agents.filter((a) => ab.cells[a.name].strength === f.id).length, 0), 0);
    const b = h('button', { type: 'button', role: 'tab', class: 'st-tab', 'aria-selected': String(only === f.id), tabindex: only === f.id ? '0' : '-1', 'data-filter': f.id },
      f.name, n != null ? h('span', { class: 'perm-filter-n' }, String(n)) : '');
    b.addEventListener('click', () => { only = f.id; redraw(); });
    return b;
  }));
  const legend = h('ul', { class: 'perm-legend', 'aria-label': 'How strongly a rule holds, hardest first' },
    ...(d.strengths || []).map((s) => h('li', {}, strMark(d, s.id, { words: true }), h('span', { class: 'when' }, s.short))));
  return block('perm-key', h('h2', { class: 'st-h' }, 'How strongly it holds'), legend, arrows(chips));
}

// The scale, once, under the page's intro: what each level means.
const scaleMore = (d) => [
  'What each agent may read and do, worked out from the rules Logos and its services follow now: an agent’s definition, its settings, the household’s add-ons and the sandbox’s rules. Nothing here changes them yet.',
  ...d.scale.map((s) => h('p', {}, h('strong', {}, `${s.name}: `), s.short)),
  h('p', {}, 'Each cell’s mark says how strongly it holds, from Locked (impossible) to Told (only words to the AI). A cell is as strong as its weakest part; its details list every part. A fixed rule can never be raised, whatever is set.'),
];

export function permissionsPage(body) {
  let alive = true;
  const box = slot(loading('rows', 4));
  const top = slot();
  const tools = slot();
  body.replaceChildren(blocks({ cls: 'permissions-page', attrs: { 'aria-label': 'Permissions' } }, ...top.nodes, ...tools.nodes, ...box.nodes));
  getJSON(PATH).then((d) => {
    if (!alive) return;
    if (!d.agents || !d.agents.length) { box.fill(emptyState({ icon: 'agents', heading: 'You have no agents yet' })); return; }
    top.fill(intro({ title: 'Permissions', short: 'What each agent may read and do, and how strongly each rule holds.',
      keep: 'Read only: nothing here can be changed yet.', more: scaleMore(d) }));
    const wide = matchMedia(WIDE).matches;
    if (!wide && !d.agents.some((a) => a.name === picked)) picked = d.agents[0].name;
    const redraw = () => {
      if (!alive) return;
      const focus = document.activeElement && (document.activeElement.dataset.filter || document.activeElement.dataset.agent);
      tools.fill(wide ? null : agentSwitch(d, redraw), key(d, redraw));
      box.fill(...(wide ? grids(d) : rows(d)));
      if (focus) {
        const again = body.querySelector(`.perm-filters [data-filter="${focus}"], .perm-seg [data-agent="${focus}"]`);
        if (again) again.focus({ preventScroll: true });
      }
    };
    redraw();
  }).catch(() => { if (alive) box.fill(h('p', { class: 'none' }, 'The permissions could not be loaded just now.')); });
  return () => { alive = false; };
}

// The Settings list's line: how many agents.
export async function permissionsSummary() {
  const d = await getJSON(PATH);
  const n = (d.agents || []).length;
  return n ? `${n} agent${n === 1 ? '' : 's'}` : '';
}
