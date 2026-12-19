// Settings › Permissions: what each agent may read and do, area by area, from the rules in force
// (gateway/permissions.py, /api/v2/permissions, docs/permissions.md).
// The page is one table. Overview (#/settings/permissions): a row for each area, a column for each agent, each cell one
// chip with the level in force (when the area's rules differ for an agent: its highest, and how low it goes). An area's
// name opens its own page (#/settings/permissions/<area>): a row for each rule, the same columns, each cell a button.
// A cell opens a dialog (a sheet on a phone): where the household's admin (whoever manages Logos, or a household admin of
// it) may lower it, the levels it may take, none above the default, with Save in view (util.js formSheet,
// "Discard changes?" when closed unsaved), and a toast saying what changed, with Undo; where it is fixed, a lock and why.
// What enforces a cell, where it is set and how strongly it holds (Locked, Checked, Setting, Told) sit behind a closed
// "Technical details" in that dialog. A rule that is only an instruction to the AI carries a speech-bubble mark; one line
// under the table says so. Recent changes (admin) is one row under the table that opens the list in a dialog, and "How
// turns start" (admin) the one under it that opens its own page (#/settings/permissions/origins, origins.js).
// Someone who sees more than one household that has an agent (the server offers only those) picks one at the top
// (?household=…); a household admin is shown only the households they are in or manage. A link to a cell
// (?cell=calendar.own_write&agent=…) or a Settings search result lands on its area's page with the cell in focus.
// The restart flow: a service refuses a lowered agent at once and its routines stop at once, but the tools the agent is
// shown only change when it restarts (any restart: this page's Restart now, a deploy, its settings). Such a cell carries a
// mark ("restart"), its dialog says "Applies at once" or "Needs <agent> to restart", and a banner at the top, one for
// each agent, says "N changes are waiting for <agent> to restart" with Restart now and Discard (the same banner as on an
// agent's own settings page, gateway/ui/agent-settings.js). Nothing restarts by itself.
import { h, api, getJSON, loading, emptyState, sheet, formSheet, icon, ICONS, when, ask } from './util.js';
import { setRow, group, openRow, slot, choice, foldMore, blocks, tip } from './setting.js';
import { originsPage, ORIGINS_NAME } from './origins.js';

const PATH = '/api/v2/permissions';
const HOME = '#/settings/permissions';
const FIND = 'logos.settings.find';

const MARKS = { locked: ICONS.lock, checked: ICONS.shield, setting: ICONS.gear, told: ICONS.chat };
const RANK = { none: 0, read: 1, suggest: 2, tell: 3, act: 4 };

const query = () => new URLSearchParams(location.hash.split('?')[1] || '');

const strengthOf = (d, id) => (d.strengths || []).find((s) => s.id === id) || { id, name: id, short: '' };
const levelById = (d, id) => (d.scale.find((s) => s.id === id) || {}).name || id;
// A switches cell with no switch or plug ticked holds its level but has nothing to work on: shown as "Nothing chosen"
// (the quiet No access look), and counted as No access in the overview. The level itself is not changed.
const unchosen = (cell) => !!cell.unchosen;
const shownLevel = (cell) => (unchosen(cell) ? 'none' : cell.level);
const levelName = (d, cell) => (unchosen(cell) ? 'Nothing chosen' : levelById(d, cell.level));
const canEdit = (d, cell) => !!(d.editable && cell.edit && (cell.edit.options || []).length > 1);
// A change of this cell waits for the agent to restart: in words, for the cell's label and its details.
const waitWords = (d, cell, agent) => (!cell.waiting ? ''
  : cell.waiting.kind === 'level' ? `Waiting for ${agent.display_name} to restart: ${levelById(d, cell.waiting.to)} once it does.`
    : cell.waiting.kind === 'routine' ? `In force now. Its routine could not be changed just now (${agent.display_name} was not running): it follows at its next restart.`
      : `In force now. The tools ${agent.display_name} is shown follow at its next restart.`);
const waitMark = (cell) => (cell.waiting ? h('span', { class: 'perm-wait-mark', 'data-waiting': cell.waiting.kind },
  icon(ICONS.clock), h('span', {}, cell.waiting.kind === 'level' ? 'waits for restart' : 'restart to finish')) : '');

// The mark for how strongly a rule holds: its icon, and its name as a tooltip. On the table only Told (and a fixed rule's
// lock) is drawn; all four are named in words behind "Technical details".
function strMark(d, id, { words = false } = {}) {
  const s = strengthOf(d, id);
  return h('span', { class: `perm-str perm-str-${id}`, title: `${s.name}: ${s.short}`, 'data-strength': id,
    ...(words ? {} : { 'aria-hidden': 'true' }) }, icon(MARKS[id] || ICONS.alert), words ? h('span', { class: 'perm-str-name' }, s.name) : '');
}

// `code` in the server's words (a setting, a rule's name) drawn as code.
const words = (text) => String(text || '').split(/`([^`]+)`/).map((part, i) => (i % 2 ? h('code', {}, part) : part));

const dotOf = (a) => h('span', { class: `dot ${a.name}`, style: `background: var(--agent-${a.name}, var(--${a.name}, var(--accent)))`, 'aria-hidden': 'true' });

// What each level means for one cell, in the change sheet: one short line each.
function levelWords(d, ab, id) {
  const pick = (m) => m[id] || '';
  if (ab.id === 'email.draft') return pick({ none: 'No drafts at all, not even in the chat.', suggest: 'Drafts in the chat only, for its person to copy.',
    tell: 'Saves drafts in its person’s Drafts, then says so. Never sends.' });
  if (ab.id === 'email.read') return pick({ none: 'No reading or drafting. Settings › Email are untouched.', read: 'Reads its person’s own mail, never anyone else’s.' });
  if (ab.id === 'calendar.from_email') return pick({ none: 'No dates are taken from email.', suggest: 'Dates in new email become drafts to Add or Discard.' });
  if (ab.id === 'lights.lights') return pick({ none: 'It cannot see or switch lights, scenes or quick commands.', read: 'Sees which lights are on; it cannot switch any.',
    tell: 'Switches, dims and colours lights, then says so.' });
  if (ab.id === 'lights.scenes') return pick({ none: 'It cannot see or start scenes.', tell: 'Starts the home’s scenes when asked, then says so.' });
  if (ab.id === 'lights.quick') return pick({ none: 'No quick commands: the agent does it itself (slower).', tell: 'Short commands (“kitchen off”) done at once, with Undo.' });
  if (ab.id === 'devices.switches') return pick({ none: 'It cannot see or switch any switch or plug.', read: 'Sees the chosen switches; it cannot switch any.',
    tell: 'Turns the chosen ones on or off (Settings › Switches and plugs).' });
  if (ab.id === 'devices.vacuum') return pick({ none: 'It cannot see or start the robot vacuum.',
    read: 'Sees what it is doing; it cannot start, stop or send it anywhere.', tell: 'Sends the robot vacuum to rooms, pauses and docks it.' });
  if (ab.id === 'devices.other') return pick({ none: 'It cannot see or change the home’s other devices.',
    read: 'Sees what they are doing; it cannot change any.', tell: 'Sets dehumidifiers, fans, TVs and speakers, then says so.' });
  if (ab.id.startsWith('lists.')) {
    const own = ab.id === 'lists.personal';
    return pick({ none: own ? 'It cannot see or change its own lists. Lists screen untouched.' : 'It cannot see or change shared lists. Lists screen untouched.',
      read: own ? 'Sees its person’s lists; it changes nothing.' : 'Sees the shared lists; it changes nothing.',
      tell: own ? 'Adds, ticks and removes items; makes or deletes lists.' : 'Adds, ticks and removes items; makes new lists.' });
  }
  const REST = {
    'web.search': { none: 'It cannot search the web or read web pages.', read: 'Searches the web and reads pages when asked.' },
    'web.tables': { none: 'It cannot make booking links.', suggest: 'Finds a table and gives you the link. You book.' },
    'web.shopping': { none: 'It cannot look in shops for you.', suggest: 'Finds things and gives you Buy buttons. You pay.' },
    'timers.timers': { none: 'No timers from the agent. People still set them (Timers card).', tell: 'Sets, pauses and cancels timers and alarms, then says so.' },
    'agents.messages': { none: 'It cannot message other agents. It still reads and answers.', tell: 'Tells other agents something; its person is told.' },
    'agents.requests': { none: 'It cannot ask other agents anything. It still answers.', suggest: 'Asks another agent; that agent’s person answers.' },
    'agents.shared_change': { none: 'It cannot ask for shared changes; its person still can.', suggest: 'Asks the household agent; a person accepts it first.' },
    'setup.chat': { none: 'It cannot change set-up from the chat.', tell: 'Says what is set up and picks the Spotify speaker.' },
    'skills.library': { none: 'It cannot use the shared library. Its own skills are untouched.', tell: 'Searches the shared skills and takes a copy.' },
    'network.homelab': { none: 'It cannot read the homelab’s menu or ask it for anything.', read: 'Reads the fixed menu; it cannot ask for a change.',
      suggest: 'Reads the menu and asks for changes; an admin approves.' },
    'network.connectors': { none: 'It cannot use Jellyseerr or see and read Docmost spaces.', read: 'Only looks: it cannot request a film or ask for a space.',
      tell: 'Requests films with no approval; asks for Docmost spaces.' },
    'network.alerts': { none: 'It cannot read alerts; the admins still get every alert.', read: 'Reads the homelab’s alerts and notices; it changes nothing.' },
    'model.advisor': { none: 'It cannot ask Claude. Its person’s Advisor screen is untouched.', suggest: 'Prepares a question for Claude; its person approves it.' },
    'speaker.answers': { none: 'Its name no longer wakes the speaker. Timers still work.', tell: 'Answers out loud when woken by its name; posted in its chat.' },
    'speaker.say': { none: 'It never speaks up by itself; it writes in the chat.', tell: 'Says short things by itself, never in quiet hours.' },
    'speaker.private': { none: 'Private answers go to the chat, never aloud.', tell: 'Says private things aloud only to its person, at home.' },
    'calendar.types': { none: 'It cannot make or change them; its person still can.', tell: 'Makes or changes its person’s event types, then says so.' },
    'calendar.shared_types': { none: 'Not given to it, even where the owner allows it.', tell: 'Changes their events for its person, as the owner allowed.' },
  };
  if (REST[ab.id]) return REST[ab.id][id] || '';
  if (/_write$/.test(ab.id)) return pick({ none: 'Look only: it cannot change anything, nor suggest.', suggest: 'Drafts only: its person adds or discards each one.', tell: 'Changes it, then says what it did.' })
    || (d.scale.find((x) => x.id === id) || {}).short || '';
  return pick({ none: 'Not given to it at all.', read: ab.id === 'calendar.people_read' ? 'Sees them.' : 'Sees everything in it.' })
    || (d.scale.find((x) => x.id === id) || {}).short || '';
}

// ── the dialog of one cell ──────────────────────────────────────────────────────────────────────────────────────────

// Behind "Technical details", closed: one line for how strongly it holds, each part as its mark and a plain sentence, what
// is not caught; and, behind a second fold, where it is enforced and set (services, files, settings).
function technical(d, ab, cell) {
  const partRow = (p) => h('li', { class: `perm-part perm-part-${p.strength}` }, strMark(d, p.strength, { words: true }),
    h('span', { class: 'perm-part-text' }, plain(p.what)));
  const s = strengthOf(d, cell.strength);
  const edit = cell.edit || {};
  const where = foldMore('Where it is enforced', [
    ...[...(cell.parts || []), ...(cell.gaps || [])].map((p) => h('p', { class: 'perm-where' }, h('strong', {}, `${strengthOf(d, p.strength).name}: `), ...words(p.where))),
    h('dl', { class: 'perm-d-facts' },
      h('dt', {}, 'Enforced by'), h('dd', {}, ...words(cell.enforced)),
      h('dt', {}, 'Set by'), h('dd', {}, ...words(cell.source))),
  ]);
  where.btn.classList.add('perm-where-btn');
  const fold = foldMore('Technical details', [
    h('p', { class: 'when perm-overall' }, (cell.parts || []).length > 1 ? `Holds as ${s.name}, its weakest part.` : `Holds as ${s.name}.`),
    h('ul', { class: 'perm-parts' }, ...(cell.parts || []).map(partRow)),
    (cell.gaps || []).length ? h('div', { class: 'perm-d-gaps' }, h('p', { class: 'when' }, 'Not caught:'), h('ul', { class: 'perm-parts' }, ...cell.gaps.map(partRow))) : '',
    cell.locked && cell.lock_reason && edit.reason && edit.reason !== cell.lock_reason ? h('p', { class: 'when perm-d-lockwhy' }, ...words(edit.reason)) : '',
    canEdit(d, cell) && (cell.waiting || (cell.edit && cell.edit.changed)) ? h('p', { class: 'when perm-d-now' }, 'In force now: ', ...plain(cell.allows)) : '',
    edit.changed ? h('p', { class: 'when' }, `Changed here; the default is ${levelById(d, edit.default)}.`) : '',
    where.btn, where.body,
  ]);
  fold.btn.classList.add('perm-tech-btn');
  return h('div', { class: 'perm-tech' }, fold.btn, fold.body);
}
// Which switches and plugs there are for any agent is the admin's list on its own Settings page; the cell here is what
// an agent may do with them. One row in the cell's dialog leads there (where the person may open it).
const switchesRow = (d, ab, cell) => (ab.id === 'devices.switches' && (d.admin || unchosen(cell))
  ? h('div', { class: 'perm-switches-box' },
    unchosen(cell) ? h('p', { class: 'when perm-d-unchosen' }, 'No switch or plug is chosen yet.') : '',
    d.admin ? h('div', { class: 'st-list perm-switches-link' }, openRow({ title: 'Choose which switches and plugs', href: '#/settings/switches' })) : '') : '');
// The server's words without code marks (the code is behind "Where it is enforced").
const plain = (text) => [String(text || '').replace(/`/g, '')];

// The dialog's head under its title: the agent, small, with its colour dot.
const agentLine = (agent, cell) => h('div', { class: 'perm-dlg-head' }, h('p', { class: 'perm-dlg-agent' }, dotOf(agent), h('span', {}, agent.display_name)),
  cell && cell.note ? h('p', { class: 'perm-dlg-note' }, cell.note) : '');

// A cell that cannot be changed (or is read only): its level, a lock, one sentence why, and the details behind the fold.
function infoLines(d, ab, agent, cell) {
  const edit = cell.edit || {};
  const reason = (cell.locked && cell.lock_reason) || edit.reason;
  const why = h('p', { class: 'perm-d-fixed' }, 'Not changeable here: ', ...(reason ? words(reason) : [cell.locked ? 'it is a fixed rule.' : 'nothing to change.']));
  return [
    agentLine(agent, cell),
    h('p', { class: 'perm-d-level' }, h('span', { class: `perm-level perm-${shownLevel(cell)}` }, levelName(d, cell)),
      cell.locked ? h('span', { class: 'perm-d-locked' }, icon(ICONS.lock), 'Fixed rule') : ''),
    why, switchesRow(d, ab, cell),
    cell.waiting ? h('p', { class: 'perm-d-wait' }, icon(ICONS.clock), h('span', {}, waitWords(d, cell, agent))) : '',
    technical(d, ab, cell),
  ];
}

// A change: the levels this cell may take as a list to pick from, each with a short line, Save in view (a form sheet).
// One short line says whether it applies at once or needs a restart; the long explanation is behind its ⓘ.
// Saved: the page drawn again and a toast with Undo.
function editSheet(ctx, area, ab, agent, cell) {
  const { d } = ctx;
  const edit = cell.edit;
  // What is chosen: the level in force, or the one that waits for a restart (not in force yet).
  const chosen = cell.waiting && cell.waiting.kind === 'level' ? cell.waiting.to : cell.level;
  const list = h('div', { class: 'settings-choices st-options perm-choices', role: 'radiogroup', 'aria-label': `${ab.name}: level` },
    ...edit.options.map((id) => h('label', { class: 'st-option', 'data-level': id },
      h('input', { type: 'radio', name: 'perm-level', value: id, checked: id === chosen ? '' : null }),
      h('span', { class: 'st-option-text' }, h('strong', {}, levelById(d, id), id === edit.default ? h('span', { class: 'when perm-default' }, ' · the default') : ''),
        h('span', { class: 'when block' }, levelWords(d, ab, id))),
      h('span', { class: 'st-tick', 'aria-hidden': 'true' }, '✓'))));
  const short = edit.restart === 'needs' ? `Needs ${agent.display_name} to restart.` : edit.restart === 'follows' ? 'Applies at once; its tools follow at its next restart.' : 'Applies at once.';
  const more = edit.applies ? tip('When this applies', edit.applies) : null;
  const applies = h('div', { class: `perm-applies${edit.restart ? ' perm-applies-restart' : ''}`, 'data-restart': edit.restart || 'no' },
    h('p', { class: 'when perm-applies-line' }, h('span', {}, short), more ? more.btn : ''), more ? more.more : '');
  const body = [agentLine(agent, cell), list, applies, switchesRow(d, ab, cell),
    cell.waiting ? h('p', { class: 'perm-d-wait' }, icon(ICONS.clock), h('span', {}, waitWords(d, cell, agent))) : '',
    technical(d, ab, cell)];
  formSheet({ title: ab.name, cls: 'perm-edit-sheet', body, label: `${agent.display_name}: ${area.name} · ${ab.name}`,
    focus: list.querySelector('input:checked') || list.querySelector('input'),
    onSave: async () => {
      const level = (list.querySelector('input:checked') || {}).value;
      if (!level || level === chosen) return true;
      return ctx.save([{ agent: agent.name, cell: ab.id, level }], `${agent.display_name}, ${ab.name}: now ${levelById(d, level)}.`, true, agent);
    } });
}

// A cell opens its dialog: to change where it may be, else what it is and why it is fixed.
function openCell(ctx, area, ab, agent, cell) {
  ctx.anchor = `.perm-cell[data-agent="${agent.name}"][data-ability="${ab.id}"]`;
  if (canEdit(ctx.d, cell)) { editSheet(ctx, area, ab, agent, cell); return; }
  sheet({ title: ab.name, body: h('div', { class: 'perm-details st-details' }, ...infoLines(ctx.d, ab, agent, cell)) });
}

// One cell's words for a screen reader: agent, rule, level, the note that goes with it ("in chat only"), what is only told.
const cellWords = (d, cell) => `${unchosen(cell) ? `Nothing chosen; level ${levelById(d, cell.level)}` : levelName(d, cell)}${cell.note ? ` (${cell.note})` : ''}${cell.strength === 'told' ? '; only told to the AI' : ''}${cell.waiting ? '; waiting for a restart' : ''}`
  + `${cell.locked ? '; fixed rule' : ''}${canEdit(d, cell) ? '; can be changed' : ''}`;

// ── the tables ──────────────────────────────────────────────────────────────────────────────────────────────────────

// The table's head: the corner, then each agent by its name and colour.
function tableHead(d, corner) {
  return h('thead', {}, h('tr', {}, h('th', { scope: 'col', class: 'perm-corner' }, h('span', { class: 'visually-hidden' }, corner)),
    ...d.agents.map((a) => h('th', { scope: 'col', class: 'perm-agent', 'data-agent': a.name }, dotOf(a), h('span', {}, a.display_name)))));
}
// The table inside a scroller: on a phone the first column stays and the agents scroll sideways.
function scroller(d, label, table) {
  table.style.setProperty('--perm-n', String(d.agents.length));
  return h('div', { class: 'perm-scroll', role: 'region', tabindex: '0', 'aria-label': label }, table);
}

// An area's cell for one agent: its highest level, and "some: <lowest>" when the rules of the area differ.
function chipOf(d, area, a) {
  const cells = area.abilities.map((ab) => ab.cells[a.name]);
  const levels = cells.map(shownLevel);
  const top = levels.reduce((m, l) => (RANK[l] > RANK[m] ? l : m), levels[0] || 'none');
  const low = levels.reduce((m, l) => (RANK[l] < RANK[m] ? l : m), levels[0] || 'none');
  const waits = cells.some((c) => c.waiting);
  const mixed = low !== top;
  const said = `${levelById(d, top)}${mixed ? `; some rules lower, down to ${levelById(d, low)}` : ''}`;
  const say = `${a.display_name}, ${area.name}: ${said}${waits ? '; waiting for a restart' : ''}`;
  return h('span', { class: `perm-chip perm-${top}${mixed ? ' perm-mixed' : ''}`, 'data-agent': a.name, 'data-level': top, 'data-low': low, title: say },
    h('span', { class: 'perm-chip-top' }, h('span', { class: 'perm-level-name' }, levelById(d, top)),
      mixed ? h('span', { class: 'perm-mixed-mark', 'aria-hidden': 'true' }, '…') : ''),
    waits ? h('span', { class: 'perm-badges' }, h('span', { class: 'perm-wait-icon', 'aria-hidden': 'true' }, icon(ICONS.clock))) : '',
    h('span', { class: 'visually-hidden' }, ` (${said}${waits ? '; waiting for a restart' : ''})`));
}

// Every area, every agent: one chip each.
function overview(ctx) {
  const { d } = ctx;
  const hh = d.households && d.households.length > 1 ? `?household=${encodeURIComponent(d.household)}` : '';
  const rows = d.areas.map((area) => {
    const can = d.editable && area.abilities.some((ab) => d.agents.some((a) => canEdit(d, ab.cells[a.name])));
    return h('tr', { 'data-area': area.id },
      h('th', { scope: 'row', class: 'perm-rule' }, h('a', { href: `${HOME}/${area.id}${hh}`, class: 'perm-area-link' }, h('span', { class: 'perm-area-name' }, area.name),
        d.editable && !can ? h('span', { class: 'perm-lock', title: 'Fixed', 'aria-label': 'Fixed' }, icon(ICONS.lock)) : '',
        h('span', { class: 'perm-go', 'aria-hidden': 'true' }, '›'))),
      ...d.agents.map((a) => h('td', {}, chipOf(d, area, a))));
  });
  return h('table', { class: 'perm-table perm-overview', 'aria-label': 'What each agent may do, by area' },
    h('caption', { class: 'visually-hidden' }, 'What each agent may do, by area. An area opens its rules.'), tableHead(d, 'Area'), h('tbody', {}, ...rows));
}

// One area: a row for each rule, a button in each cell.
function areaTable(ctx, area) {
  const { d } = ctx;
  const rows = area.abilities.map((ab) => h('tr', { 'data-ability': ab.id },
    h('th', { scope: 'row', class: 'perm-rule' }, ab.name),
    ...d.agents.map((a) => {
      const cell = ab.cells[a.name];
      const can = canEdit(d, cell);
      const btn = h('button', { type: 'button', class: `perm-cell perm-${shownLevel(cell)}${unchosen(cell) ? ' perm-unchosen' : ''}${cell.locked ? ' perm-locked' : ''}${can ? ' perm-can' : ''}${cell.edit && cell.edit.changed ? ' perm-changed' : ''}${cell.waiting ? ' perm-waiting' : ''}`,
        'aria-label': `${a.display_name}, ${ab.name}: ${cellWords(d, cell)}`, 'aria-haspopup': 'dialog',
        ...(unchosen(cell) ? { title: `Nothing chosen; level ${levelById(d, cell.level)}` } : {}),
        'data-agent': a.name, 'data-ability': ab.id, 'data-strength': cell.strength },
      h('span', { class: 'perm-chip-top' }, h('span', { class: 'perm-level-name' }, levelName(d, cell)),
        cell.strength === 'told' ? strMark(d, 'told') : ''),
      cell.locked ? h('span', { class: 'perm-badges' }, h('span', { class: 'perm-lock', 'aria-hidden': 'true' }, icon(ICONS.lock))) : '',
      cell.note ? h('span', { class: 'perm-more', 'aria-hidden': 'true' }, '…') : '', waitMark(cell));
      btn.addEventListener('click', () => openCell(ctx, area, ab, a, cell));
      return h('td', {}, h('div', { class: 'perm-cellbox' }, btn, cell.note ? h('span', { class: 'perm-note' }, cell.note) : ''));
    })));
  return h('table', { class: 'perm-table perm-area-table', 'data-area': area.id, 'aria-label': `${area.name}: what each agent may do` },
    h('caption', { class: 'visually-hidden' }, `${area.name}: a row for each rule. A cell opens its details.`), tableHead(d, 'Rule'), h('tbody', {}, ...rows));
}

// The one line above the overview: what the mark after a level means.
function mixedLegend() {
  return h('p', { class: 'when perm-legend perm-legend-mixed' }, h('span', { class: 'perm-legend-item' }, h('span', { class: 'perm-mixed-mark', 'aria-hidden': 'true' }, '…'), 'Some rules in the area are lower.'));
}

// The one line under an area's table: what the mark is, in the page's own words, and the lock.
function legend(d) {
  return h('p', { class: 'when perm-legend' }, h('span', { class: 'perm-legend-item' }, strMark(d, 'told'), strengthOf(d, 'told').short),
    d.editable ? h('span', { class: 'perm-legend-item' }, h('span', { class: 'perm-lock', 'aria-hidden': 'true' }, icon(ICONS.lock)), 'Fixed rule') : '');
}

// The last changes made here (your household’s admin, or whoever manages Logos): who, when, from what to what. One row
// under the table; it opens the list in a dialog.
function changesRow(d) {
  if (!d.admin) return null;
  const origins = openRow({ title: ORIGINS_NAME, cls: 'perm-origins-row', href: `${HOME}/origins` });
  if (!(d.changes || []).length) return h('div', { class: 'st-list perm-changes' }, origins);
  const names = Object.fromEntries(d.agents.map((a) => [a.name, a.display_name]));
  const abName = Object.fromEntries(d.areas.flatMap((ar) => ar.abilities.map((ab) => [ab.id, ab.name])));
  const n = d.changes.length;
  const list = () => h('ul', { class: 'perm-change-list' }, ...d.changes.map((e) => h('li', {},
    h('span', {}, `${names[e.agent] || e.agent}, ${abName[e.cell] || e.cell}: ${levelById(d, e.from)} → ${levelById(d, e.to)}${e.cancelled ? ` · ${e.cancelled === 1 ? '1 open homelab request' : `${e.cancelled} open homelab requests`} cancelled` : ''}`),
    h('span', { class: 'when block' }, `${when(e.at)} · ${e.by}`))));
  return h('div', { class: 'st-list perm-changes' }, openRow({ title: 'Recent changes', short: `${n} ${n === 1 ? 'change' : 'changes'} · latest ${when(d.changes[0].at)}`,
    cls: 'perm-changes-row', onOpen: () => sheet({ title: 'Recent changes', body: list() }) }), origins);
}

// The banner, one for each agent with changes that wait for it to restart (and for a restart under way or just over):
// what waits, Restart now and Discard. The same banner and the same restart as on an agent's own settings page; here
// it also says what a restart is for. Nothing restarts until it is pressed.
const RUNNING = ['waiting', 'restarting'];
function waitLine(d, c) {
  const to = levelById(d, c.to);
  return c.kind === 'level' ? `${c.name}: ${levelById(d, c.from)} now, ${to} once it restarts`
    : c.kind === 'routine' ? `${c.name}: ${to} is in force; its routine follows`
      : `${c.name}: ${to} is in force; its tools follow`;
}
function restartBanner(ctx, name) {
  const { d } = ctx;
  const w = (d.waiting || []).find((x) => x.agent === name);
  const job = ctx.jobs[name] || { state: 'idle' };
  const shown = w ? w.display_name : ((d.agents.find((a) => a.name === name) || {}).display_name || name);
  const n = w ? w.changes.length : 0;
  const running = RUNNING.includes(job.state);
  const busy = ctx.busy[name];                          // it was in the middle of a reply when Restart now was pressed
  const status = h('p', { class: 'apply-status', role: 'status' });
  if (running) status.textContent = `${job.message || 'Restarting…'} (${job.seconds || 0} s)`;
  else if (job.state === 'failed') status.textContent = job.message || `${shown} could not be restarted.`;
  else if (busy) status.textContent = busy;
  else if (job.state === 'done' && !w) status.textContent = job.message || `${shown} is back, with its new permissions.`;
  else status.textContent = `${n === 1 ? '1 change is' : `${n} changes are`} waiting for ${shown} to restart`;
  const btn = (text, cls, fn) => { const b = h('button', { type: 'button', class: `btn small ${cls}` }, text); b.addEventListener('click', fn); return b; };
  const buttons = [];
  // While it only waits for the agent to be idle it can be stopped (7 Dec: the wait is up to half an hour); what
  // waits stays waiting, and both ways to restart are offered again.
  const stoppedWait = job.reason === 'cancelled';
  if (running && job.can_cancel) buttons.push(btn('Cancel', 'ghost perm-restart-cancel', () => ctx.cancel(name)));
  if (w && !running) {
    buttons.push(btn(job.state === 'failed' && job.reason !== 'agent_busy' && !stoppedWait ? 'Try again' : 'Restart now', 'apply-restart perm-restart-now', () => ctx.restart(name, false)));
    if (busy || job.reason === 'agent_busy' || stoppedWait) buttons.push(btn('Restart when idle', 'perm-restart-idle', () => ctx.restart(name, true)));
    buttons.push(btn('Discard', 'ghost perm-restart-discard', () => ctx.discard(name)));
  }
  const bar = h('div', { class: 'apply-bar', hidden: running ? null : '' }, h('span', { class: 'apply-fill',
    style: `width: ${job.state === 'restarting' ? Math.min(95, 5 + (job.seconds || 0) * 1.2) : 5}%` }));
  return h('div', { class: `apply-banner perm-restart-banner st-content${running ? ' busy' : ''}${job.state === 'failed' ? ' bad' : ''}${job.state === 'done' && !w ? ' good' : ''}`,
    role: 'region', 'aria-label': `Restart ${shown}`, 'data-agent': name, 'data-state': running ? job.state : job.state === 'failed' ? 'failed' : busy ? 'busy' : w ? 'waiting' : 'done' },
  h('div', { class: 'apply-banner-main' }, status, ...buttons),
  w && !running ? h('ul', { class: 'perm-wait-list' }, ...w.changes.map((c) => h('li', { 'data-cell': c.cell }, waitLine(d, c)))) : '',
  w && !running ? h('p', { class: 'apply-note' }, `A restart means about a minute without replies from ${shown}. Nothing restarts until you press it.`) : '',
  bar);
}

// The scale, once, behind the page's ⓘ: what each level means.
const scaleMore = (d) => [
  'Worked out from what Logos and its services enforce now: what each agent is set up to do, its settings and the household’s add-ons.',
  ...d.scale.map((s) => h('p', {}, h('strong', {}, `${s.name}: `), s.short)),
  h('p', {}, 'A cell that spans several rules shows the highest level. Where it ends in …, some of the rules are lower; the area’s page shows each. A rule marked with a speech bubble is only an instruction to the AI: nothing checks it.'),
  h('p', {}, 'A lowered agent is refused at once, and its routines stop. Where the tools it is shown must catch up, that waits for its next restart (Restart now, at the top, or any other restart). Lowering an agent never takes anything from its person. Nothing here gives an agent more than its definition does.'),
];
const keepLine = (d) => (d.editable ? 'You can lower some cells; a lock marks the fixed ones.'
  : d.table ? 'Read only until this household’s permissions can be read again.'
  : d.admin ?'Read only: nothing here can be changed yet.' : 'Read only: your household’s admin can lower some cells.');

// The element that scrolls the page around ``el``: the nearest scrolling ancestor, else the document.
function scrollerOf(el) {
  for (let n = el.parentElement; n; n = n.parentElement) {
    const o = getComputedStyle(n).overflowY;
    if ((o === 'auto' || o === 'scroll') && n.scrollHeight > n.clientHeight) return n;
  }
  return document.scrollingElement || document.documentElement;
}

// The desktop's breadcrumb past "Permissions" on an area's page: a link back, then the area (named once it is loaded).
export function permissionsCrumb(id) {
  return h('span', { class: 'perm-crumb' }, h('a', { href: HOME, class: 'perm-crumb-back' }, 'Permissions'),
    h('span', { class: 'set-crumb-sep', 'aria-hidden': 'true' }, ' › '), h('span', { class: 'perm-crumb-area', 'data-area': id }, id === 'origins' ? ORIGINS_NAME : id));
}

export function permissionsPage(body, sub = '') {
  if (sub === 'origins') return originsPage(body);
  let alive = true;
  // A search result or a link to a cell opens its area's page (read before reveal(), which takes the search's note away).
  let find = null;
  try { find = JSON.parse(sessionStorage.getItem(FIND) || 'null'); } catch (e) { find = null; }
  const q = query();
  const wantCell = q.get('cell') || '';
  const wantAgent = q.get('agent') || '';
  const box = slot(loading('rows', 4));
  const top = slot();
  const pickHousehold = slot();
  const banners = slot();
  const toast = h('div', { class: 'perm-toast', role: 'status', 'aria-live': 'polite', hidden: '' });
  let toastTimer = null;
  body.classList.add('perm-body');
  body.replaceChildren(blocks({ cls: 'permissions-page', attrs: { 'aria-label': 'Permissions' } }, ...top.nodes, ...pickHousehold.nodes, ...banners.nodes, ...box.nodes), toast);
  const ctx = { d: null, save: null, jobs: {}, busy: {}, anchor: '' };
  let poll = null;
  const hid = () => (ctx.d && ctx.d.household) || '';

  function drawBanners() {
    const d = ctx.d;
    // The household's table cannot be read (7 Dec, ``table`` from the server): said first, to everyone who sees the
    // page, with what is in force meanwhile. Nothing can be changed then (``editable`` is off).
    const unread = d && d.table ? h('p', { class: 'notice perm-unread st-content', role: 'alert', 'data-state': d.table.state }, d.table.message) : null;
    if (!d || !d.admin) { banners.fill(unread); return; }
    const names = d.agents.map((a) => a.name).filter((n) => (d.waiting || []).some((w) => w.agent === n)
      || ['waiting', 'restarting', 'failed', 'done'].includes((ctx.jobs[n] || {}).state));
    banners.fill(unread, ...names.map((n) => restartBanner(ctx, n)));
  }
  // What the server says of a restart: one under way, or one that failed while its changes still wait (the banner
  // says why). One that ended well a while ago is not news on a page opened later.
  const takeJobs = (d) => {
    for (const [n, j] of Object.entries((d && d.restart) || {})) {
      if (RUNNING.includes(j.state) || (j.state === 'failed' && !ctx.jobs[n] && (d.waiting || []).some((w) => w.agent === n))) ctx.jobs[n] = j;
    }
  };
  // While one restarts: asked every two seconds; once it is over, the page is read again (what waited is in force).
  function watch(name) {
    clearTimeout(poll);
    poll = setTimeout(async () => {
      poll = null;
      if (!alive) return;
      const got = await getJSON(`${PATH}/restart?agent=${encodeURIComponent(name)}`).catch(() => null);
      if (!alive) return;
      if (got && got.state !== 'idle') ctx.jobs[name] = got;
      if (got && !RUNNING.includes(got.state)) {
        const d = await getJSON(hid() ? `${PATH}?household=${encodeURIComponent(hid())}` : PATH).catch(() => null);
        if (!alive) return;
        if (d) { ctx.d = d; draw(); } else drawBanners();
        if (got.state === 'done') setTimeout(() => { if (alive && (ctx.jobs[name] || {}).state === 'done') { delete ctx.jobs[name]; drawBanners(); } }, 8000);
        return;
      }
      drawBanners();
      watch(name);
    }, 2000);
  }
  ctx.restart = async (name, whenIdle) => {
    const w = (ctx.d.waiting || []).find((x) => x.agent === name);
    if (!w) return;
    if (!whenIdle && !await ask({ title: `Restart ${w.display_name}?`, text: 'It does not reply for about a minute. If it is in the middle of a reply, it is not restarted and you can choose to wait for it.', yes: 'Restart' })) return;
    const r = await api(`${PATH}/restart`, { method: 'POST', body: { agent: name, household: hid(), ...(whenIdle ? { when_idle: true } : {}) } }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!alive) return;
    delete ctx.busy[name];
    if (r && r.status === 202) { ctx.jobs[name] = out; drawBanners(); watch(name); return; }
    if (r && r.status === 409 && out.error === 'agent_busy') { delete ctx.jobs[name]; ctx.busy[name] = out.message; drawBanners(); return; }
    ctx.jobs[name] = { state: 'failed', message: out.message || 'It could not be restarted just now. The changes are still waiting.' };
    drawBanners();
  };
  ctx.cancel = async (name) => {
    const r = await api(`${PATH}/restart/cancel`, { method: 'POST', body: { agent: name, household: hid() } }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!alive) return;
    // Stopping the wait is not a failure (7 Dec: it stayed as a red banner): the banner goes back to what waits, with
    // both ways to restart, and a line says once that the wait was stopped. The server keeps nothing of it.
    if (r && r.ok) {
      clearTimeout(poll); poll = null;
      ctx.jobs[name] = { state: 'idle', reason: 'cancelled' };
      drawBanners();
      say(out.message || 'Stopped waiting. Nothing was restarted, and the changes are still waiting.');
      return;
    }
    say(out.message || 'That could not be stopped just now.');
  };
  ctx.discard = async (name) => {
    const w = (ctx.d.waiting || []).find((x) => x.agent === name);
    if (!w) return;
    const n = w.changes.length;
    const back = w.changes.slice(0, 4).map((c) => `${c.name} back to ${levelById(ctx.d, c.from)}`).join('; ');
    if (!await ask({ title: n === 1 ? `Discard the change waiting for ${w.display_name}?` : `Discard the ${n} changes waiting for ${w.display_name}?`,
      text: `Each goes back to what ${w.display_name} runs with now, at once: ${back}${n > 4 ? `; and ${n - 4} more` : ''}. Nothing restarts.`, yes: 'Discard', danger: true })) return;
    const r = await api(`${PATH}/discard`, { method: 'POST', body: { agent: name, household: hid() } }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!alive) return;
    if (!r || !r.ok) { say(out.message || 'That could not be discarded just now.'); return; }
    delete ctx.jobs[name]; delete ctx.busy[name];
    ctx.d = out;
    draw();
    say(`Discarded: ${w.display_name} is as it was.`);
  };

  function say(text, undo) {
    clearTimeout(toastTimer);
    const kids = [h('span', {}, text)];
    if (undo) {
      const b = h('button', { type: 'button', class: 'linkish perm-undo' }, 'Undo');
      b.addEventListener('click', async () => {
        b.disabled = true;
        const out = await ctx.save(undo, 'Put back as it was.', false);
        if (out !== true) say(typeof out === 'string' ? out : 'That could not be undone just now.');
      });
      kids.push(' ', b);
    }
    toast.replaceChildren(...kids);
    toast.hidden = false;
    toastTimer = setTimeout(() => { toast.hidden = true; }, 12000);
  }

  // A change (or an Undo): sent, then the page drawn again from the answer. True when saved; else what went wrong.
  ctx.save = async (changes, text, offerUndo = true, agent = null) => {
    let r;
    try {
      r = await api(PATH, { method: 'PUT', body: { household: ctx.d.household, changes, ...(offerUndo ? {} : { undo: true }) } });   // an Undo is told to the agent's people as "put back"
    } catch (e) { return 'That did not save just now.'; }
    const out = await r.json().catch(() => ({}));
    if (!r.ok) return out.message || 'That did not save just now.';
    if (!alive) return true;
    ctx.d = out;
    draw();
    const done = out.done || [];
    // What it means for the agent itself: said in the toast, and the banner at the top has Restart now.
    const waits = done.filter((e) => e.waits).map((e) => e.waits);
    const who = agent ? agent.display_name : 'the agent';
    if (waits.length && offerUndo) {
      text += waits.every((k) => k === 'level') ? ` Not in force yet: it waits for ${who} to restart.`
        : waits.every((k) => k === 'routine') ? ` In force now; its routine follows when ${who} next restarts.`
          : ` In force now; its tools follow when ${who} next restarts.`;
    }
    // Its routine for this stopped (or came back) with the change, without a restart.
    const routines = done.filter((e) => e.routine).map((e) => e.routine);
    if (routines.length && offerUndo) {
      text += routines.map((r) => ` Its routine for ${r.name} ${r.state === 'paused' ? 'stopped at once' : 'runs again'}.`).join('');
    }
    // The homelab menu lowered: the changes it had asked for are cancelled with it, and Undo does not bring them back.
    const gone = done.reduce((n, e) => n + (e.cancelled || 0), 0);
    if (gone) text += gone === 1 ? ' The change it had asked for on the homelab was cancelled; Undo does not bring it back.'
      : ` The ${gone} changes it had asked for on the homelab were cancelled; Undo does not bring them back.`;
    say(done.length > 1 && offerUndo ? `${text} (with ${done.length - 1} more that go with it)` : text,
      offerUndo && done.length ? done.map((e) => ({ agent: e.agent, cell: e.cell, level: e.from })) : null);
    return true;
  };

  // Where the page is on screen stays put when it is drawn again (a saved change, a restart): the cell last opened is
  // held where it was, else the scroll place as it was.
  function keepPlace(fn) {
    const sc = scrollerOf(body);
    const top0 = sc.scrollTop;
    const was = ctx.anchor ? body.querySelector(ctx.anchor) : null;
    const at = was ? was.getBoundingClientRect().top : 0;
    fn();
    const settle = () => {
      sc.scrollTop = top0;
      const again = ctx.anchor ? body.querySelector(ctx.anchor) : null;
      if (was && again) sc.scrollTop += again.getBoundingClientRect().top - at;
    };
    settle();
    requestAnimationFrame(() => requestAnimationFrame(settle));       // and again once late layout (fonts, the banner) is done
  }
  // The page's names follow the area: the desktop's breadcrumb, the phone's top bar and its heading.
  function chrome(area, d) {
    if (!sub) return;
    const back = `${HOME}${d.households && d.households.length > 1 ? `?household=${encodeURIComponent(d.household)}` : ''}`;
    for (const a of document.querySelectorAll('.topbar-back, .subpage-back, .perm-crumb-back')) a.setAttribute('href', back);
    const name = area ? area.name : 'Permissions';
    for (const e of document.querySelectorAll('.perm-crumb-area, #screen-name, .subpage-head h1')) e.textContent = name;
  }

  function draw() {
    const d = ctx.d;
    if (!d.agents || !d.agents.length) {
      top.fill();
      box.fill(emptyState({ icon: 'agents', heading: 'You have no agents in this household yet' }));
      banners.fill();
      return;
    }
    const area = sub ? d.areas.find((ar) => ar.id === sub) : null;
    if (sub && !area) { location.replace(HOME); return; }
    top.fill(setRow({ cls: 'st-intro', attrs: { 'data-st-title': 'Permissions' }, short: keepLine(d),
      more: area ? null : [...scaleMore(d), h('p', {}, 'What others, people and agents, can see about you: ', h('a', { href: '#/settings/privacy' }, 'Who can see what ›'))] }));
    takeJobs(d);
    drawBanners();
    const going = Object.keys(ctx.jobs).find((n) => RUNNING.includes(ctx.jobs[n].state));
    if (going && !poll) watch(going);
    chrome(area, d);
    keepPlace(() => box.fill(h('section', { class: `perm-who st-content${area ? ' perm-in-area' : ''}`, 'aria-label': area ? area.name : 'Permissions by area' },
      area ? null : mixedLegend(),
      scroller(d, area ? `${area.name}: what each agent may do` : 'What each agent may do, by area', area ? areaTable(ctx, area) : overview(ctx)),
      area ? legend(d) : null, area ? null : changesRow(d))));
  }

  function households(d) {
    const hs = d.households || [];
    if (hs.length < 2) { pickHousehold.fill(); return; }
    // Not a group of the page's blocks: the table is not to be squeezed into a column beside it.
    pickHousehold.fill(h('div', { class: 'perm-household-wrap st-content' }, group('', { cls: 'perm-household', label: 'Household' }, setRow({ title: 'Household', short: 'Whose agents are shown',
      control: choice({ name: 'perm-household', label: 'Household', value: d.household, options: hs.map((x) => ({ value: x.id, label: x.name })),
        onPick: (v) => {
          const q2 = query();
          q2.delete('cell'); q2.delete('agent');
          q2.set('household', v);
          history.replaceState(history.state, '', `${location.hash.split('?')[0]}?${q2}`);
          load(v);
        } }) }))));
  }

  function load(hid) {
    box.fill(loading('rows', 4));
    getJSON(hid ? `${PATH}?household=${encodeURIComponent(hid)}` : PATH).then((d) => {
      if (!alive) return;
      ctx.d = d;
      households(d);
      draw();
    }).catch(() => { if (alive) box.fill(h('p', { class: 'none' }, 'The permissions could not be loaded just now.')); });
  }

  // The area's page a link or a search result leads to, and the rule on it (the search's words are the rule's name).
  const target = (d) => {
    const ar = wantCell ? d.areas.find((x) => x.abilities.some((ab) => ab.id === wantCell)) : null;
    if (ar) return { area: ar, cell: wantCell };
    const named = find && find.href === location.hash.split('?')[0] && find.heading ? d.areas.find((x) => x.name === find.heading) : null;
    if (!named) return null;
    const ab = find.title ? named.abilities.find((x) => x.name === find.title) : null;
    return { area: named, cell: ab ? ab.id : '' };
  };
  getJSON(q.get('household') ? `${PATH}?household=${encodeURIComponent(q.get('household'))}` : PATH).then((d) => {
    if (!alive) return;
    ctx.d = d;
    const to = sub ? null : target(d);
    if (to) {
      const q2 = new URLSearchParams();
      if (q.get('household')) q2.set('household', q.get('household'));
      if (to.cell) q2.set('cell', to.cell);
      if (wantAgent) q2.set('agent', wantAgent);
      const qs = q2.toString();
      location.replace(`${HOME}/${to.area.id}${qs ? `?${qs}` : ''}`);
      return;
    }
    households(d);
    draw();
    const area = sub ? d.areas.find((ar) => ar.id === sub) : null;
    if (area && wantCell) {
      const agent = wantAgent && d.agents.some((a) => a.name === wantAgent) ? wantAgent : (d.agents.find((a) => a.yours) || d.agents[0]).name;
      const el = body.querySelector(`.perm-cell[data-ability="${wantCell}"][data-agent="${agent}"]`);
      if (el) {
        el.scrollIntoView({ block: 'center' }); el.focus({ preventScroll: true });
        const tr = el.closest('tr');
        tr.classList.add('perm-found');
        setTimeout(() => tr.classList.remove('perm-found'), 2600);
      }
    }
  }).catch((e) => {
    if (!alive) return;
    box.fill(h('p', { class: 'none' }, e && e.status === 403 ? 'You do not manage that household.' : 'The permissions could not be loaded just now.'));
  });
  return () => { alive = false; clearTimeout(toastTimer); clearTimeout(poll); body.classList.remove('perm-body'); };
}

// The Settings list's line: how many agents.
export async function permissionsSummary(household = '') {
  const d = await getJSON(household ? `${PATH}?household=${encodeURIComponent(household)}` : PATH);
  const n = (d.agents || []).length;
  return n ? `${n} agent${n === 1 ? '' : 's'}` : '';
}
