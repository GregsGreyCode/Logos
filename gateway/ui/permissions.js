// Settings › Permissions: what each agent may read and do, ability by ability, from the rules in force
// (gateway/permissions.py, /api/v2/permissions, docs/permissions.md). Stage 1 (3 Dec): read only, each cell saying how
// strongly it holds (Locked, Checked, Setting, Told: which rules are real and which are only words to the AI), with a
// mark that is an icon and words, never colour alone; a filter narrows the page to the cells told to the AI, or held
// only by a setting.
// Stage 2 (4 Dec): the household's admin (whoever manages Logos, or a household admin of it) may lower a cell, area by area (calendars first, then lights and scenes, lists, the speaker, email, and the rest one cell at a time). An editable cell opens a
// form sheet (util.js formSheet: Save always in view, "Discard changes?" when closed unsaved) with the levels it may
// take, none above its definition's; a toast says what changed, with Undo. Everyone else sees it read only.
// The areas are headers that open and close (all closed at first; remembered per area on this device), each closed one
// summing up per agent its highest level and how many cells are only told to the AI. The filter opens the areas that
// have such cells and closes the rest; a search result or a link to a cell (?cell=calendar.own_write) opens its area.
// Whoever manages Logos, or someone who sees more than one household (a household admin of another), picks one at the top
// (?household=…); a household admin is shown only the households they are in or manage.
// The restart flow (4 Dec): a service refuses a lowered agent at once and its routines stop at once, but the tools
// the agent is shown only change when it restarts (any restart: this page's Restart now, a deploy, its settings). Such a cell carries a mark ("restart": its level is the one in force, the
// mark says its sandbox has not caught up), its form says "Applies at once" or "Needs <agent> to restart", and a banner
// at the top, one for each agent, says "N changes are waiting for <agent> to restart" with Restart now and Discard
// (the same banner as on an agent's own settings page, gateway/ui/agent-settings.js). Nothing restarts by itself.
// A desktop: one grid per area (abilities down, agents across), each cell its level and mark; a cell opens its details
// in the side panel beside the page (a sheet where there is none). A phone: one agent at a time (a switch at the top),
// its abilities as rows, each with its level and mark, opening the same details in a sheet.
import { h, api, getJSON, loading, emptyState, sheet, formSheet, icon, ICONS, shortName, when, ask } from './util.js';
import { setRow, intro, group, valueButton, blocks, block, slot, choice } from './setting.js';

const PATH = '/api/v2/permissions';
const WIDE = '(min-width: 820px)';
const OPEN_KEY = 'logos.permissions.open';
const FIND = 'logos.settings.find';
let picked = '';                                  // the agent a phone shows, kept while the page is redrawn
let only = 'all';                                 // the filter: all, told, setting

const MARKS = { locked: ICONS.lock, checked: ICONS.shield, setting: ICONS.gear, told: ICONS.chat };
const FILTERS = [
  { id: 'all', name: 'All' },
  { id: 'told', name: 'Only told to the AI' },
  { id: 'setting', name: 'Setting only' },
];
const RANK = { none: 0, read: 1, suggest: 2, tell: 3, act: 4 };

// Which areas are open, remembered on this device (all closed at first).
function loadOpen() {
  try { const o = JSON.parse(localStorage.getItem(OPEN_KEY) || '{}'); return o && typeof o === 'object' ? o : {}; } catch (e) { return {}; }
}
let opened = loadOpen();
const saveOpen = () => { try { localStorage.setItem(OPEN_KEY, JSON.stringify(opened)); } catch (e) { /* private window */ } };

const query = () => new URLSearchParams(location.hash.split('?')[1] || '');

const strengthOf = (d, id) => (d.strengths || []).find((s) => s.id === id) || { id, name: id, short: '' };
const levelById = (d, id) => (d.scale.find((s) => s.id === id) || {}).name || id;
const levelName = (d, cell) => levelById(d, cell.level);
const canEdit = (d, cell) => !!(d.editable && cell.edit && (cell.edit.options || []).length > 1);
// A change of this cell waits for the agent to restart: in words, for the cell's label and its details.
const waitWords = (d, cell, agent) => (!cell.waiting ? ''
  : cell.waiting.kind === 'level' ? `Waiting for ${agent.display_name} to restart: ${levelById(d, cell.waiting.to)} once it does.`
    : cell.waiting.kind === 'routine' ? `In force now. Its routine could not be changed just now (${agent.display_name} was not running): it follows at its next restart.`
      : `In force now. The tools ${agent.display_name} is shown follow at its next restart.`);
const waitMark = (cell) => (cell.waiting ? h('span', { class: 'perm-wait-mark', 'data-waiting': cell.waiting.kind },
  icon(ICONS.clock), h('span', {}, cell.waiting.kind === 'level' ? 'waits for restart' : 'restart to finish')) : '');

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

// What each level means for one cell, in the change sheet.
function levelWords(d, ab, id) {
  if (ab.id === 'email.draft') {
    const E = { none: 'No drafts at all, not even in the chat.', suggest: 'Drafts in the chat only, for its person to copy.',
      tell: 'Saves drafts in its person’s Drafts where they allow it, then says so. Never sends.' };
    return E[id] || '';
  }
  if (ab.id === 'email.read') {
    const R = { none: 'It cannot read, search or draft email, and takes no dates from it. Its person’s own mail and Settings › Email are untouched.',
      read: 'Reads its person’s own mailboxes: new mail, conversations, search. Never anyone else’s.' };
    return R[id] || '';
  }
  if (ab.id === 'calendar.from_email') {
    const F = { none: 'No dates are taken from email. Its job still runs but is given no email, and what comes meanwhile is never looked at later.',
      suggest: 'Dates in its person’s new email become draft events that wait for Add or Discard on the Calendar.' };
    return F[id] || '';
  }
  if (ab.id.startsWith('lights.')) {
    const L = ab.id === 'lights.lights'
      ? { none: 'It cannot see or switch the lights. No scenes or quick commands either.',
        read: 'Sees which lights are on and can say so; it cannot switch any. No scenes or quick commands either.',
        tell: 'Switches, dims and colours the lights when asked, then says what it did.' }
      : ab.id === 'lights.scenes'
      ? { none: 'It cannot see or start scenes; the lights themselves stay as they are set here.', tell: 'Starts the home’s scenes when asked, then says what it did.' }
      : { none: 'No quick commands: everything goes to the agent itself, which takes a little longer.', tell: 'Short commands (“kitchen off”) are done at once by Logos, with Undo.' };
    return L[id] || '';
  }
  if (ab.id === 'devices.switches') {
    const S = { none: 'It cannot see or switch any switch or plug.',
      read: 'Sees the chosen switches and plugs and which are on, and can say so; it cannot switch any.',
      tell: 'Turns the chosen switches and plugs on and off when asked, then says what it did. Which ones: Settings › Switches and plugs.' };
    return S[id] || '';
  }
  if (ab.id === 'devices.vacuum') {
    const V = { none: 'It cannot see or start the robot vacuum.',
      read: 'Sees what the robot vacuum is doing and can say so; it cannot start, stop or send it anywhere.',
      tell: 'Sends the robot vacuum to rooms, pauses, stops and docks it when asked, then says what it did.' };
    return V[id] || '';
  }
  if (ab.id.startsWith('lists.')) {
    const own = ab.id === 'lists.personal';
    const L = { none: own ? 'It cannot see or change its person’s own lists. They still have them on the Lists screen.'
        : 'It cannot see or change the shared lists, nor do a quick list command. People still have them on the Lists screen.',
      read: own ? 'Sees its person’s own lists and can say what is on them; it changes nothing.'
        : 'Sees the shared lists and can say what is on them; it changes nothing.',
      tell: own ? 'Adds, ticks, changes and removes items on its person’s own lists when asked, and makes, moves or deletes one.'
        : 'Adds, ticks, changes and removes items on the shared lists when asked, and makes a new list.' };
    return L[id] || '';
  }
  // The rest (4 Dec), one cell each.
  const REST = {
    'web.search': { none: 'It cannot search the web or read web pages. The weather and the sites its people chose for it are untouched.',
      read: 'Searches the web and reads the pages it finds, when asked.' },
    'web.tables': { none: 'It cannot make restaurant booking links.',
      suggest: 'Finds a table and gives you OpenTable’s link. You book.' },
    'web.shopping': { none: 'It cannot look in shops for you.',
      suggest: 'Finds things in shops and gives you Buy buttons. You pay.' },
    'timers.timers': { none: 'It cannot set, list or change timers and alarms. People still set them at the speaker, in a chat and on the Timers card.',
      tell: 'Sets, lists, pauses and cancels timers and alarms when asked, then says what it did.' },
    'agents.messages': { none: 'It cannot tell other agents anything. It still reads what it is sent and answers what it is asked.',
      tell: 'Tells other agents in its household something; its person is told.' },
    'agents.requests': { none: 'It cannot ask other agents a question or for a reminder, so it cannot ask for a change to someone else’s calendar either. It still answers what it is asked.',
      suggest: 'Asks another agent a question or for a reminder; that agent’s person answers.' },
    'agents.shared_change': { none: 'It cannot ask the household agent for a change to shared things. Its person can still make the change themselves.',
      suggest: 'Asks the household agent for a change to shared things; a person accepts it first.' },
    'setup.chat': { none: 'It cannot change set-up from the chat. It still says what is set up, with a link to each Settings page.',
      tell: 'Says what is set up for its person and, when asked, chooses the Spotify speaker. It never sees a password.' },
    'skills.library': { none: 'It cannot search the household’s shared skills or take one. Its own skills, and copies it already took, are untouched.',
      tell: 'Searches the household’s shared skills and takes a copy that is then its own.' },
    'network.homelab': { none: 'It cannot read the homelab’s menu or ask for anything from it.',
      read: 'Reads from the fixed menu only; it cannot ask for a change.',
      suggest: 'Reads from the fixed menu and asks for changes from it; an admin approves each one.' },
    'network.connectors': { none: 'It cannot use Jellyseerr or see and read Docmost spaces.',
      read: 'Searches Jellyseerr and reads the Docmost spaces approved for it; it cannot request a film or ask for a space.',
      tell: 'Searches Jellyseerr and requests films and series, with no approval; asks for Docmost spaces and reads those approved for it.' },
    'network.alerts': { none: 'It cannot read the homelab’s alerts or the patcher’s notices. The admins still get every alert on their phones.',
      read: 'Reads the homelab’s alerts and the patcher’s notices; it changes nothing.' },
    'model.advisor': { none: 'It cannot prepare a question for Claude or ask for more budget. Its person’s Advisor screen is untouched.',
      suggest: 'Prepares a question for Claude; its person approves each one before it is sent.' },
  };
  if (REST[ab.id]) return REST[ab.id][id] || '';
  if (ab.id.startsWith('speaker.')) {
    const S = ab.id === 'speaker.answers'
      ? { none: 'Its name no longer wakes the speaker, and it answers nothing there. Timers, the time and the volume still work for everyone.',
        tell: 'Answers out loud when woken by its name; the exchange is posted in its chat.' }
      : ab.id === 'speaker.say'
      ? { none: 'It never speaks up by itself: what it wants to say goes in the chat. Timers and alarms still ring.',
        tell: 'Says something short by itself (a reminder), never in quiet hours, and in the chat too.' }
      : { none: 'Nothing private is ever said aloud: such an answer goes to the chat, even with its person at home.',
        tell: 'Says private things aloud only to its recognised person while their phone is at home.' };
    return S[id] || '';
  }
  const change = /_write$/.test(ab.id);
  const W = ab.id === 'calendar.types'
    ? { none: 'It cannot make or change them; its person still can, on the Calendar.', tell: 'Makes or changes its person’s event types when asked, then says what it did.' }
    : ab.id === 'calendar.shared_types'
    ? { none: 'Not given to it, even where the owner chose “and their agent”.', tell: 'Changes their events for its person, as the owner allowed.' }
    : change
    ? { none: 'Look only: it cannot change anything there, nor suggest.', suggest: 'Drafts only: its person adds or discards each one on the Calendar.',
      tell: 'Changes it, then says what it did.' }
    : { none: 'Not given to it at all.', read: ab.id === 'calendar.people_read' ? 'Sees them (or when they are busy).' : 'Sees everything in it.' };
  return W[id] || (d.scale.find((s) => s.id === id) || {}).short || '';
}

// The details of one cell: what it allows, how strongly each part of it holds and what holds it, where its value comes
// from, and whether it can be changed here.
function detailLines(d, area, ab, agent, cell, { change = null } = {}) {
  const s = strengthOf(d, cell.strength);
  const partRow = (p) => h('li', { class: `perm-part perm-part-${p.strength}` }, strMark(d, p.strength, { words: true }),
    h('span', { class: 'perm-part-text' }, h('span', {}, ...words(p.what)), h('span', { class: 'when block' }, ...words(p.where))));
  const edit = cell.edit || {};
  let foot;
  if (canEdit(d, cell) && change) {
    const b = h('button', { type: 'button', class: 'btn perm-change', 'aria-haspopup': 'dialog' }, 'Change…');
    b.addEventListener('click', change);
    foot = h('div', { class: 'perm-d-edit' }, h('p', { class: 'when' }, edit.changed
      ? `Changed here; its definition gives it ${levelById(d, edit.default)}.` : 'You can lower this; nothing here gives more than its definition does.'), b);
  } else if (canEdit(d, cell)) {
    foot = null;
  } else if (edit.reason) {
    foot = h('p', { class: 'when perm-d-fixed' }, 'Not changeable here: ', ...words(edit.reason));
  } else {
    foot = h('p', { class: 'when perm-d-fixed' }, cell.locked ? 'Not changeable here: it is a fixed rule.' : 'Not changeable here.');
  }
  return [
    h('p', { class: 'perm-d-level' }, h('span', { class: `perm-level perm-${cell.level}` }, levelName(d, cell)),
      h('span', { class: 'perm-d-str' }, strMark(d, cell.strength, { words: true })),
      cell.locked ? h('span', { class: 'perm-d-locked' }, 'Fixed rule') : ''),
    h('p', {}, ...words(cell.allows)),
    cell.note ? h('p', { class: 'when' }, cell.note.charAt(0).toUpperCase() + cell.note.slice(1), '.') : '',
    cell.waiting ? h('p', { class: 'perm-d-wait' }, icon(ICONS.clock), h('span', {}, waitWords(d, cell, agent))) : '',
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
    foot,
  ];
}

// The page's state shared by its parts: the answer, how to save a change, how to draw again.
function details(ctx, area, ab, agent, cell) {
  const { d } = ctx;
  const title = `${agent.display_name}: ${area.name} · ${ab.name}`;
  const panel = document.querySelector('.settings-layout.st-panel-on .st-panel');
  if (panel) {
    panel.replaceChildren(h('h2', { class: 'st-panel-title' }, title),
      h('div', { class: 'perm-details' }, ...detailLines(d, area, ab, agent, cell, { change: () => editSheet(ctx, area, ab, agent, cell, false) })));
    return;
  }
  if (canEdit(d, cell)) { editSheet(ctx, area, ab, agent, cell, true); return; }
  sheet({ title, body: h('div', { class: 'perm-details st-details' }, ...detailLines(d, area, ab, agent, cell)) });
}

// A change: the levels this cell may take as a list to pick from, Save in view (a form sheet), the details under it on a
// phone. Saved: the page drawn again and a toast with Undo.
function editSheet(ctx, area, ab, agent, cell, withDetails) {
  const { d } = ctx;
  const edit = cell.edit;
  // What is chosen: the level in force, or the one that waits for a restart (not in force yet).
  const chosen = cell.waiting && cell.waiting.kind === 'level' ? cell.waiting.to : cell.level;
  const list = h('div', { class: 'settings-choices st-options perm-choices', role: 'radiogroup', 'aria-label': `${ab.name}: level` },
    ...edit.options.map((id) => h('label', { class: 'st-option', 'data-level': id },
      h('input', { type: 'radio', name: 'perm-level', value: id, checked: id === chosen ? '' : null }),
      h('span', { class: 'st-option-text' }, h('strong', {}, levelById(d, id), id === edit.default ? h('span', { class: 'when perm-default' }, ' · its definition’s') : ''),
        h('span', { class: 'when block' }, levelWords(d, ab, id))),
      h('span', { class: 'st-tick', 'aria-hidden': 'true' }, '✓'))));
  const body = [list, h('p', { class: `when perm-applies${edit.restart ? ' perm-applies-restart' : ''}`, 'data-restart': edit.restart || 'no' }, edit.applies || ''),
    withDetails ? h('div', { class: 'perm-details perm-edit-details' }, ...detailLines(d, area, ab, agent, cell)) : null];
  formSheet({ title: `${agent.display_name}: ${ab.name}`, cls: 'perm-edit-sheet', body, label: `${agent.display_name}: ${area.name} · ${ab.name}`,
    focus: list.querySelector('input:checked') || list.querySelector('input'),
    onSave: async () => {
      const level = (list.querySelector('input:checked') || {}).value;
      if (!level || level === chosen) return true;
      return ctx.save([{ agent: agent.name, cell: ab.id, level }], `${agent.display_name}, ${ab.name}: now ${levelById(d, level)}.`, true, agent);
    } });
}

// One cell's words: the level, the note that goes with it ("in chat only"), how strongly it holds, whether it can change.
const cellWords = (d, cell) => `${levelName(d, cell)}${cell.note ? ` (${cell.note})` : ''}; ${strengthOf(d, cell.strength).name}${cell.waiting ? '; waiting for a restart' : ''}`
  + `${cell.locked ? ', fixed rule' : ''}${canEdit(d, cell) ? ', can be changed' : ''}`;

// The filter's empty page.
const nothing = () => block('perm-none', h('p', { class: 'none' },
  only === 'told' ? 'Nothing here rests only on what the AI is told.' : 'Nothing here rests only on a setting.'));

// A closed area's line: per agent its highest level there, and how many of its cells are only told to the AI.
function summary(d, area, agents) {
  const top = (a) => area.abilities.reduce((m, ab) => (RANK[ab.cells[a.name].level] > RANK[m] ? ab.cells[a.name].level : m), 'none');
  const told = area.abilities.reduce((t, ab) => t + agents.filter((a) => ab.cells[a.name].strength === 'told').length, 0);
  const out = agents.map((a) => (agents.length > 1 ? `${shortName(a.display_name)}: ${levelById(d, top(a))}` : levelById(d, top(a))));
  if (told) out.push(`${told} told to the AI`);
  return out.join(' · ');
}

// One area: a header that opens and closes (a real button, aria-expanded), with its summary; open, its cells.
function areaBlock(ctx, area, agents, inner) {
  const { d } = ctx;
  const open = !!opened[area.id];
  const bodyId = `perm-area-${area.id}`;
  const can = d.editable && area.abilities.some((ab) => agents.some((a) => canEdit(d, ab.cells[a.name])));
  const btn = h('button', { type: 'button', class: 'st-open perm-fold', 'aria-expanded': String(open), 'aria-controls': bodyId, 'data-fold': area.id },
    h('span', { class: 'st-text' }, h('span', { class: 'st-head' }, h('strong', { class: 'st-title' }, area.name),
      can ? h('span', { class: 'perm-can-tag' }, 'can change') : ''),
    h('span', { class: 'when perm-sum' }, summary(d, area, agents))),
    h('span', { class: 'st-caret perm-caret', 'aria-hidden': 'true' }, '›'));
  btn.addEventListener('click', () => {
    opened[area.id] = !opened[area.id]; saveOpen();
    ctx.pin = { sel: `.perm-fold[data-fold="${area.id}"]`, top: btn.getBoundingClientRect().top };   // stays where it was tapped
    ctx.redraw();
  });
  const body = h('div', { class: 'perm-area-body', id: bodyId, hidden: open ? null : '' }, ...(open ? inner() : []));
  return h('section', { class: `st-group perm-area${open ? ' perm-open' : ''}${can ? ' perm-editable' : ''}`, 'aria-label': area.name, 'data-area': area.id },
    h('h2', { class: 'perm-fold-h' }, btn), body);
}

// A desktop: one block per area, its abilities down and the agents across; with a filter, only the abilities with a
// cell that matches, the others in the row dimmed.
function grids(ctx) {
  const { d } = ctx;
  return d.areas.map((area) => areaBlock(ctx, area, d.agents, () => {
    const abs = area.abilities.filter((ab) => d.agents.some((a) => matches(ab.cells[a.name])));
    if (!abs.length) return [nothing()];
    return [h('div', { class: 'perm-scroll st-content' },
      h('table', { class: 'perm-grid', style: `min-width: ${140 + 100 * d.agents.length}px`, 'aria-label': `${area.name}: what each agent may do` },
        h('thead', {}, h('tr', {}, h('th', { scope: 'col', class: 'perm-ab' }, h('span', { class: 'visually-hidden' }, 'Ability')),
          ...d.agents.map((a) => h('th', { scope: 'col', class: 'perm-agent' },
            h('span', { class: `dot ${a.name}`, style: `background: var(--agent-${a.name}, var(--${a.name}, var(--accent)))`, 'aria-hidden': 'true' }),
            h('span', {}, a.display_name))))),
        h('tbody', {}, ...abs.map((ab) => h('tr', { 'data-ability': ab.id },
          h('th', { scope: 'row', class: 'perm-ab' }, ab.name),
          ...d.agents.map((a) => {
            const cell = ab.cells[a.name];
            const can = canEdit(d, cell);
            const btn = h('button', { type: 'button', class: `perm-cell perm-${cell.level}${cell.locked ? ' perm-locked' : ''}${matches(cell) ? '' : ' perm-dim'}${can ? ' perm-can' : ''}${cell.edit && cell.edit.changed ? ' perm-changed' : ''}${cell.waiting ? ' perm-waiting' : ''}`,
              'aria-label': `${a.display_name}, ${area.name} ${ab.name}: ${cellWords(d, cell)}`,
              'aria-haspopup': 'dialog', 'data-agent': a.name, 'data-ability': ab.id, 'data-strength': cell.strength },
            h('span', { class: 'perm-level-name' }, levelName(d, cell)), strMark(d, cell.strength),
            can ? h('span', { class: 'perm-can-mark', title: 'Can be changed', 'aria-hidden': 'true' }, icon(ICONS.pencil)) : '',
            cell.note ? h('span', { class: 'perm-note' }, cell.note) : '', waitMark(cell));
            btn.addEventListener('click', () => {
              for (const c of document.querySelectorAll('.perm-cell.perm-current')) c.classList.remove('perm-current');
              btn.classList.add('perm-current');
              details(ctx, area, ab, a, cell);
            });
            return h('td', {}, btn);
          }))))))];
  }));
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

function rows(ctx) {
  const { d } = ctx;
  const agent = d.agents.find((a) => a.name === picked) || d.agents[0];
  picked = agent.name;
  return d.areas.map((area) => areaBlock(ctx, area, [agent], () => {
    const abs = area.abilities.filter((ab) => matches(ab.cells[agent.name]));
    if (!abs.length) return [nothing()];
    return [h('div', { class: 'st-list' }, ...abs.map((ab) => {
      const cell = ab.cells[agent.name];
      const can = canEdit(d, cell);
      const btn = valueButton({ value: levelName(d, cell), label: `${area.name} ${ab.name}: ${cellWords(d, cell)}`,
        cls: `perm-value perm-${cell.level}${can ? ' perm-can' : ''}`, onOpen: () => details(ctx, area, ab, agent, cell) });
      btn.prepend(strMark(d, cell.strength));
      btn.dataset.ability = ab.id;
      btn.dataset.strength = cell.strength;
      if (cell.waiting) btn.dataset.waiting = cell.waiting.kind;
      return setRow({ title: ab.name, short: [cell.note, cell.waiting ? (cell.waiting.kind === 'level' ? 'waits for restart' : 'restart to finish') : ''].filter(Boolean).join(' · '), control: btn, cls: `perm-row${cell.locked ? ' perm-locked' : ''}${can ? ' perm-can-row' : ''}${cell.waiting ? ' perm-waiting-row' : ''}` });
    }))];
  }));
}

// The key: what each mark means, and the filter. A filter opens the areas with a matching cell and closes the rest.
function key(ctx) {
  const { d } = ctx;
  const shown = () => (matchMedia(WIDE).matches ? d.agents : d.agents.filter((a) => a.name === picked));
  const chips = h('div', { class: 'st-tabs perm-filters', role: 'tablist', 'aria-label': 'Show' }, ...FILTERS.map((f) => {
    const n = f.id === 'all' ? null : d.areas.reduce((t, ar) => t + ar.abilities.reduce((u, ab) =>
      u + d.agents.filter((a) => ab.cells[a.name].strength === f.id).length, 0), 0);
    const b = h('button', { type: 'button', role: 'tab', class: 'st-tab', 'aria-selected': String(only === f.id), tabindex: only === f.id ? '0' : '-1', 'data-filter': f.id },
      f.name, n != null ? h('span', { class: 'perm-filter-n' }, String(n)) : '');
    b.addEventListener('click', () => {
      only = f.id;
      if (f.id !== 'all') {
        const agents = shown();
        for (const ar of d.areas) opened[ar.id] = ar.abilities.some((ab) => agents.some((a) => ab.cells[a.name].strength === f.id));
        saveOpen();
      }
      ctx.redraw();
    });
    return b;
  }));
  const legend = h('ul', { class: 'perm-legend', 'aria-label': 'How strongly a rule holds, hardest first' },
    ...(d.strengths || []).map((s) => h('li', {}, strMark(d, s.id, { words: true }), h('span', { class: 'when' }, s.short))));
  return block('perm-key', h('h2', { class: 'st-h' }, 'How strongly it holds'), legend, arrows(chips));
}

// The last changes made here (your household’s admin, or whoever manages Logos): who, when, from what to what.
function changesBlock(d) {
  if (!d.admin || !(d.changes || []).length) return null;
  const names = Object.fromEntries(d.agents.map((a) => [a.name, a.display_name]));
  const abName = Object.fromEntries(d.areas.flatMap((ar) => ar.abilities.map((ab) => [ab.id, ab.name])));
  return block('perm-changes st-content', h('h2', { class: 'st-h' }, 'Recent changes'),
    h('ul', { class: 'perm-change-list' }, ...d.changes.slice(0, 6).map((e) => h('li', {},
      h('span', {}, `${names[e.agent] || e.agent}, ${abName[e.cell] || e.cell}: ${levelById(d, e.from)} → ${levelById(d, e.to)}${e.cancelled ? ` · ${e.cancelled === 1 ? '1 open homelab request' : `${e.cancelled} open homelab requests`} cancelled` : ''}`),
      h('span', { class: 'when block' }, `${when(e.at)} · ${e.by}`)))));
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

// The scale, once, under the page's intro: what each level means.
const scaleMore = (d) => [
  'Worked out from what Logos and its services enforce now: each agent’s definition, its settings and the household’s add-ons.',
  ...d.scale.map((s) => h('p', {}, h('strong', {}, `${s.name}: `), s.short)),
  h('p', {}, 'Each cell’s mark says how strongly it holds, from Locked (impossible) to Told (only words to the AI). A cell is as strong as its weakest part; its details list every part.'),
  h('p', {}, 'A lowered agent is refused at once, and its routines stop. Where the tools it is shown must catch up, that waits for its next restart (Restart now, at the top, or any other restart). Lowering an agent never takes anything from its person. Nothing here gives an agent more than its definition does.'),
];
const keepLine = (d) => (d.editable ? 'You can lower the cells marked “can change”; the others are fixed.'
  : d.table ? 'Read only until this household’s permissions can be read again.'
  : d.admin ?'Read only: nothing here can be changed yet.' : 'Read only: your household’s admin can lower the cells marked “can change”.');

// The element that scrolls the page around ``el``: the nearest scrolling ancestor, else the document.
function scrollerOf(el) {
  for (let n = el.parentElement; n; n = n.parentElement) {
    const o = getComputedStyle(n).overflowY;
    if ((o === 'auto' || o === 'scroll') && n.scrollHeight > n.clientHeight) return n;
  }
  return document.scrollingElement || document.documentElement;
}

export function permissionsPage(body) {
  let alive = true;
  // A search result or a link to a cell opens its area (read before reveal(), which takes the search's note away).
  let find = null;
  try { find = JSON.parse(sessionStorage.getItem(FIND) || 'null'); } catch (e) { find = null; }
  const q = query();
  const wantCell = q.get('cell') || '';
  const wantAgent = q.get('agent') || '';
  const box = slot(loading('rows', 4));
  const top = slot();
  const pickHousehold = slot();
  const tools = slot();
  const banners = slot();
  const recent = slot();
  const toast = h('div', { class: 'perm-toast', role: 'status', 'aria-live': 'polite', hidden: '' });
  let toastTimer = null;
  body.replaceChildren(blocks({ cls: 'permissions-page', attrs: { 'aria-label': 'Permissions' } }, ...top.nodes, ...pickHousehold.nodes, ...banners.nodes, ...tools.nodes, ...box.nodes, ...recent.nodes), toast);
  const ctx = { d: null, redraw: () => {}, save: null, jobs: {}, busy: {} };
  let poll = null;
  const hid = () => (ctx.d && ctx.d.household) || '';

  // The banners: an agent with something waiting, or with a restart from here under way or just over.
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

  function draw() {
    const d = ctx.d;
    if (!d.agents || !d.agents.length) {
      top.fill(intro({ title: 'Permissions', short: 'What each agent may read and do, and how strongly each rule holds.' }));
      box.fill(emptyState({ icon: 'agents', heading: 'You have no agents in this household yet' }));
      tools.fill(); recent.fill(); banners.fill();
      return;
    }
    top.fill(intro({ title: 'Permissions', short: 'What each agent may read and do, and how strongly each rule holds.',
      keep: keepLine(d), more: [...scaleMore(d), h('p', {}, 'What others, people and agents, can see about you: ', h('a', { href: '#/settings/privacy' }, 'Who can see what ›'))] }));
    takeJobs(d);
    drawBanners();
    const going = Object.keys(ctx.jobs).find((n) => RUNNING.includes(ctx.jobs[n].state));
    if (going && !poll) watch(going);
    const wide = matchMedia(WIDE).matches;
    if (!d.agents.some((a) => a.name === picked)) picked = (wantAgent && d.agents.some((a) => a.name === wantAgent)) ? wantAgent : d.agents[0].name;
    const redraw = () => {
      if (!alive) return;
      const a = document.activeElement;
      const focus = a && (a.dataset.filter || a.dataset.agent || a.dataset.fold) ? { filter: a.dataset.filter, agent: a.dataset.agent, fold: a.dataset.fold } : null;
      // Where the tapped control sits on screen, so it stays there (4 Dec: on a phone, opening an area jumped the
      // page elsewhere: everything is drawn again, the page is shorter for a moment and the scroll position is lost).
      const held = ctx.pin || (focus && body.contains(a) ? { top: a.getBoundingClientRect().top } : null);
      ctx.pin = null;
      const scroller = held ? scrollerOf(body) : null;
      const keepTop = scroller ? scroller.scrollTop : 0;
      tools.fill(wide ? null : agentSwitch(d, redraw), key(ctx));
      box.fill(...(wide ? grids(ctx) : rows(ctx)));
      recent.fill(changesBlock(d));
      if (focus) {
        const sel = focus.fold ? `.perm-fold[data-fold="${focus.fold}"]` : focus.filter ? `.perm-filters [data-filter="${focus.filter}"]`
          : `.perm-seg [data-agent="${focus.agent}"]`;
        const again = body.querySelector(sel);
        if (again) again.focus({ preventScroll: true });
      }
      const back = held && held.sel ? body.querySelector(held.sel) : null;
      const target = back || (focus && body.contains(document.activeElement) ? document.activeElement : null);
      if (scroller && target) {
        const settle = () => { scroller.scrollTop += target.getBoundingClientRect().top - held.top; };
        scroller.scrollTop = keepTop; settle();
        requestAnimationFrame(() => requestAnimationFrame(settle));   // and again once late layout (fonts, the bar) is done
      }
    };
    ctx.redraw = redraw;
    redraw();
  }

  function households(d) {
    const hs = d.households || [];
    if (hs.length < 2) { pickHousehold.fill(); return; }
    pickHousehold.fill(group('', { cls: 'perm-household', label: 'Household' }, setRow({ title: 'Household', short: 'Whose agents are shown',
      control: choice({ name: 'perm-household', label: 'Household', value: d.household, options: hs.map((x) => ({ value: x.id, label: x.name })),
        onPick: (v) => {
          const q2 = query();
          q2.delete('cell'); q2.delete('agent');
          q2.set('household', v);
          history.replaceState(history.state, '', `${location.hash.split('?')[0]}?${q2}`);
          picked = '';
          load(v);
        } }) })));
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

  // The area a search result or a link leads to: open, before the first drawing (and the cell shown on a desktop).
  const first = (d) => {
    const areaOf = wantCell ? d.areas.find((ar) => ar.abilities.some((ab) => ab.id === wantCell)) : null;
    const byHeading = find && find.href === location.hash.split('?')[0] && find.heading ? d.areas.find((ar) => ar.name === find.heading) : null;
    for (const ar of [areaOf, byHeading]) if (ar && !opened[ar.id]) { opened[ar.id] = true; saveOpen(); }
    return areaOf;
  };
  getJSON(q.get('household') ? `${PATH}?household=${encodeURIComponent(q.get('household'))}` : PATH).then((d) => {
    if (!alive) return;
    ctx.d = d;
    const areaOf = first(d);
    households(d);
    draw();
    if (areaOf) {
      const agent = wantAgent && d.agents.some((a) => a.name === wantAgent) ? wantAgent : picked || (d.agents[0] || {}).name;
      const el = body.querySelector(`.perm-cell[data-ability="${wantCell}"][data-agent="${agent}"], .perm-value[data-ability="${wantCell}"]`);
      if (el) { el.scrollIntoView({ block: 'center' }); el.focus({ preventScroll: true }); }
    }
  }).catch((e) => {
    if (!alive) return;
    box.fill(h('p', { class: 'none' }, e && e.status === 403 ? 'You do not manage that household.' : 'The permissions could not be loaded just now.'));
  });
  return () => { alive = false; clearTimeout(toastTimer); clearTimeout(poll); };
}

// The Settings list's line: how many agents.
export async function permissionsSummary() {
  const d = await getJSON(PATH);
  const n = (d.agents || []).length;
  return n ? `${n} agent${n === 1 ? '' : 's'}` : '';
}
