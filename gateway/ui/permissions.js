// Settings › Permissions (stage 1, 3 Dec): what each agent may read and do, ability by ability, from the rules in force
// (gateway/permissions.py, /api/v2/permissions, docs/permissions.md). Read only: nothing here changes a rule yet.
// A desktop: one grid per area (abilities down, agents across), each cell its level; a cell opens its details in the
// side panel beside the page (a sheet where there is none). A phone: one agent at a time (a picker at the top), its
// abilities as rows, each with its level, opening the same details in a sheet.
import { h, getJSON, loading, emptyState, sheet, icon, ICONS } from './util.js';
import { setRow, intro, group, choice, valueButton, blocks, block, slot } from './setting.js';

const PATH = '/api/v2/permissions';
const WIDE = '(min-width: 820px)';
let picked = '';                                  // the agent a phone shows, kept while the page is redrawn

const lockMark = () => h('span', { class: 'perm-lock', title: 'Fixed rule', 'aria-hidden': 'true' }, icon(ICONS.lock));

// `code` in the server's words (a setting, a rule's name) drawn as code.
const words = (text) => String(text || '').split(/`([^`]+)`/).map((part, i) => (i % 2 ? h('code', {}, part) : part));

// The details of one cell: what it allows, where it is enforced, where its value comes from, and that it cannot be
// changed here yet. A desktop with the side panel: there; anywhere else: a sheet.
function details(d, area, ab, agent, cell) {
  const level = (d.scale.find((s) => s.id === cell.level) || {});
  const lines = [
    h('p', { class: 'perm-d-level' }, h('span', { class: `perm-level perm-${cell.level}` }, level.name || cell.level),
      cell.locked ? h('span', { class: 'perm-d-locked' }, lockMark(), ' Fixed rule') : ''),
    h('p', {}, ...words(cell.allows)),
    cell.note ? h('p', { class: 'when' }, cell.note.charAt(0).toUpperCase() + cell.note.slice(1), '.') : '',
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

// One cell's words: the level, and the note that goes with it ("in chat only").
const cellWords = (d, cell) => `${(d.scale.find((s) => s.id === cell.level) || {}).name || cell.level}${cell.note ? ` (${cell.note})` : ''}`;

// A desktop: one block per area, its abilities down and the agents across.
function grids(d) {
  return d.areas.map((area) => block('perm-area', h('h2', { class: 'st-h' }, area.name),
    h('div', { class: 'perm-scroll st-content' },
      h('table', { class: 'perm-grid', style: `min-width: ${140 + 100 * d.agents.length}px`, 'aria-label': `${area.name}: what each agent may do` },
        h('thead', {}, h('tr', {}, h('th', { scope: 'col', class: 'perm-ab' }, h('span', { class: 'visually-hidden' }, 'Ability')),
          ...d.agents.map((a) => h('th', { scope: 'col', class: 'perm-agent' },
            h('span', { class: `dot ${a.name}`, style: `background: var(--agent-${a.name}, var(--${a.name}, var(--accent)))`, 'aria-hidden': 'true' }),
            h('span', {}, a.display_name))))),
        h('tbody', {}, ...area.abilities.map((ab) => h('tr', {},
          h('th', { scope: 'row', class: 'perm-ab' }, ab.name),
          ...d.agents.map((a) => {
            const cell = ab.cells[a.name];
            const btn = h('button', { type: 'button', class: `perm-cell perm-${cell.level}${cell.locked ? ' perm-locked' : ''}`,
              'aria-label': `${a.display_name}, ${area.name} ${ab.name}: ${cellWords(d, cell)}${cell.locked ? ', fixed rule' : ''}`,
              'aria-haspopup': 'dialog', 'data-agent': a.name, 'data-ability': ab.id },
            h('span', { class: 'perm-level-name' }, (d.scale.find((s) => s.id === cell.level) || {}).name || cell.level,
              cell.locked ? lockMark() : ''),
            cell.note ? h('span', { class: 'perm-note' }, cell.note) : '');
            btn.addEventListener('click', () => {
              for (const c of document.querySelectorAll('.perm-cell.perm-current')) c.classList.remove('perm-current');
              btn.classList.add('perm-current');
              details(d, area, ab, a, cell);
            });
            return h('td', {}, btn);
          }))))))));
}

// A phone: the agent picked, then each area as a group of rows.
function rows(d, box) {
  const agent = d.agents.find((a) => a.name === picked) || d.agents[0];
  picked = agent.name;
  const pick = group('', { label: 'Agent' }, setRow({ title: 'Agent', short: 'Whose permissions are shown.',
    control: choice({ name: 'perm_agent', label: 'Agent', value: agent.name,
      options: d.agents.map((a) => ({ value: a.name, label: a.display_name, short: a.kind === 'household' ? 'The household’s agent' : '' })),
      onPick: (v) => { picked = v; box.fill(...rows(d, box)); } }) }));
  return [pick, ...d.areas.map((area) => group(area.name, { cls: 'perm-area-rows' }, ...area.abilities.map((ab) => {
    const cell = ab.cells[agent.name];
    const name = (d.scale.find((s) => s.id === cell.level) || {}).name || cell.level;
    const btn = valueButton({ value: name, label: `${area.name} ${ab.name}`, cls: `perm-value perm-${cell.level}`,
      onOpen: () => details(d, area, ab, agent, cell) });
    if (cell.locked) btn.prepend(lockMark());
    btn.dataset.ability = ab.id;
    return setRow({ title: ab.name, short: cell.note, control: btn, cls: `perm-row${cell.locked ? ' perm-locked' : ''}` });
  })))];
}

// The scale, once, under the page's intro: what each level means.
const scaleMore = (d) => [
  'What each agent may read and do, worked out from the rules Logos and its services follow now: an agent’s definition, its settings, the household’s add-ons and the sandbox’s rules. Nothing here changes them yet.',
  ...d.scale.map((s) => h('p', {}, h('strong', {}, `${s.name}: `), s.short)),
  h('p', {}, lockMark(), ' A fixed rule: it can never be raised, whatever is set.'),
];

export function permissionsPage(body) {
  let alive = true;
  const box = slot(loading('rows', 4));
  const top = slot();
  body.replaceChildren(blocks({ cls: 'permissions-page', attrs: { 'aria-label': 'Permissions' } }, ...top.nodes, ...box.nodes));
  getJSON(PATH).then((d) => {
    if (!alive) return;
    if (!d.agents || !d.agents.length) { box.fill(emptyState({ icon: 'agents', heading: 'You have no agents yet' })); return; }
    top.fill(intro({ title: 'Permissions', short: 'What each agent may read and do, from the rules in force.',
      keep: 'Read only: nothing here can be changed yet.', more: scaleMore(d) }));
    box.fill(...(matchMedia(WIDE).matches ? grids(d) : rows(d, box)));
  }).catch(() => { if (alive) box.fill(h('p', { class: 'none' }, 'The permissions could not be loaded just now.')); });
  return () => { alive = false; };
}

// The Settings list's line: how many agents.
export async function permissionsSummary() {
  const d = await getJSON(PATH);
  const n = (d.agents || []).length;
  return n ? `${n} agent${n === 1 ? '' : 's'}` : '';
}
