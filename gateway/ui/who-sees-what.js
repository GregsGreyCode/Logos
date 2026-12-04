// Settings › Who can see what (approved by the household admin, 4 Dec; a table since 4 Dec): what others can see about
// YOU, from your own setup (GET /api/v2/me/visibility, gateway/visibility_api.py). The table is the server's
// (gateway/visibility_facts.py COLUMNS × ROWS): each cell a short answer and the full sentence, and beside it there where
// the code makes it true. Nothing in the table is written here: this file only puts names on the columns, your own facts
// under a row's title (your calendars and with whom, your mailboxes, your voice print, Claude Advisor) and says when a
// row does not apply to you. (4 Dec: the advice under the table, What leaves this machine and The Logos machine itself, is gone.) Each statement with
// its evidence beside it in this file (file:line, under gateway/ unless another folder is named).
// A desktop (the page 720 px or wider): a grid, rows your things, columns who could see them; a cell or a row's title
// opens its full sentence(s) under the row. Narrower: a "Who" picker (Household · Agents · the household agent by its name · Admin · Logos) over a
// list of your things and what that one sees, each opening its full sentence.
import { h, getJSON, loading, emptyState } from './util.js';
import { setRow, intro, group, blocks, slot, openRow } from './setting.js';

const PATH = '/api/v2/me/visibility';
let seq = 0;
const uid = (p) => `${p}-${++seq}`;

// "Ann", "Ann and Sam", "Ann, Sam and Bo".
const names = (list) => {
  const l = (list || []).filter(Boolean);
  return l.length <= 1 ? (l[0] || '') : `${l.slice(0, -1).join(', ')} and ${l[l.length - 1]}`;
};
const value = (text) => (text ? h('span', { class: 'st-value wsw-value' }, text) : null);
const row = (id, o) => setRow({ ...o, control: value(o.value), attrs: { 'data-wsw': id } });
const SPOKEN = { '✓': 'yes', '✗': 'no', '—': 'not worked out yet' };
const spoken = (s) => SPOKEN[s] || s;

// ── who each column is, by name ────────────────────────────────────────────────────────────────────────────────────
// Two roles (docs/roles.md; auth/rbac.py is_admin): whoever manages Logos (the admin role: dashboard_api.py _admin_names)
// and your household's admin (households.py admins_of); a household with none has whoever manages Logos as its admin.
function youAnd(you, list) {
  const l = (list || []).filter(Boolean);
  return you ? (l.length ? `You and ${names(l)}` : 'You') : names(l);
}
function columnNames(d) {
  const me = d.me.display_name;
  const hh = d.household || {};
  const home = (d.agents || []).find((a) => a.household);
  const hhAdmins = (d.household_admins || []).filter((n) => n !== me);
  const logos = (d.admins || []).filter((n) => n !== me);
  const hhAdmin = d.you_household_admin || hhAdmins.length ? youAnd(d.you_household_admin, hhAdmins) : youAnd(d.you_manage, logos);
  return {
    household: !hh.walls && (hh.others || []).length ? 'Everyone with an account here' : names(hh.others) || 'Nobody else yet',
    agents: names(d.others_agents) || 'None yet',
    home: home ? 'Your household’s agent' : 'The household agent',   // the column's title is its name (visibility_facts.named)
    hh_admin: hhAdmin || 'Whoever manages Logos',
    logos: youAnd(d.you_manage, logos) || 'Whoever manages Logos',
  };
}

// ── your own facts, under a row's title; a row that does not apply to you ─────────────────────────────────────────────
function yours(d) {
  const cal = d.calendar, mail = d.email, v = d.voice, adv = d.advisor;
  const shared = (d.agents || []).filter((a) => !a.household && (a.shared_with || []).length);
  const out = {};
  if (shared.length) out.chats = `Shared: ${names(shared.map((a) => a.display_name))}`;
  if (mail && mail.mailboxes) out.email = mail.mailboxes > 1 ? `${mail.mailboxes} mailboxes connected` : '1 mailbox connected';
  const mine = (cal && cal.mine) || [];
  if (mine.length) out.private_cals = mine.map((t) => `${t.name}: ${t.shared_with.length ? names(t.shared_with) : 'only you'}`).join(' · ');
  if (v && v.enrolled) out.voice_print = v.state === 'active' ? 'On' : 'Learning';
  if (adv && adv.on) out.advisor = 'On for you';
  return out;
}
function absent(d) {
  return {
    no_mailbox: !!(d.email && !d.email.mailboxes),
    no_calendar: !!(d.calendar && d.calendar.has === false),
    no_voice: !!(d.voice && !d.voice.enrolled),
    advisor_off: !!(d.advisor && !d.advisor.on),
  };
}

// ── the table ──────────────────────────────────────────────────────────────────────────────────────────────────────
function short(text) {
  const mark = text === '✓' ? 'wsw-yes' : text === '✗' ? 'wsw-no' : text === '—' ? 'wsw-unknown' : 'wsw-words';
  return h('span', { class: `wsw-short ${mark}` }, text);
}

// A cell your configuration decides (gateway/visibility_live.py: source "settings"): a small mark beside its answer,
// said in words to a screen reader, and in its full sentence where that setting is changed.
const LIVE_SAY = 'from your current settings';
const live = (cell) => cell && cell.source === 'settings';
const liveMark = (cell) => (live(cell)
  ? h('span', { class: 'wsw-live', title: `Worked out ${LIVE_SAY}` }, h('span', { 'aria-hidden': 'true' }, '●'), h('span', { class: 'visually-hidden' }, ` (${LIVE_SAY})`))
  : null);
const PLACES = [['#/settings/permissions', 'Settings › Permissions'], ['#/settings/households', 'Settings › Households'],
  ['#/settings/calendar', 'Settings › Calendar'], ['#/settings/email', 'Settings › Email'], ['#/calendar', 'the Calendar’s event types'],
  ['#/agents', 'your agent’s settings']];
const placeOf = (link) => (PLACES.find(([p]) => link === p || link.startsWith(`${p}?`) || link.startsWith(`${p}/`)) || [null, 'where it is set'])[1];

// One answer in full: who, then the sentence.
function sentence(col, who, cell) {
  return h('div', { class: 'wsw-sentence', 'data-col': col.id },
    h('p', { class: 'wsw-sentence-who' }, h('strong', {}, col.title), who ? ` · ${who}` : '', ': ', short(cell.short)),
    h('p', { class: 'wsw-sentence-text' }, cell.full),
    live(cell) ? h('p', { class: 'wsw-sentence-live' }, h('span', { class: 'wsw-live', 'aria-hidden': 'true' }, '●'),
      ` Worked out ${LIVE_SAY}`, cell.link ? [' · ', h('a', { href: cell.link }, `Change it in ${placeOf(cell.link)}`)] : '', '.') : null);
}

// A detail place under a row: one cell's sentence, or (the row's title) all five. Each button that opens it says so.
function detailOf(d, ctx, r) {
  const box = h('div', { class: 'wsw-detail', id: uid('wsw-detail'), role: 'region', 'aria-label': `${r.title}: in full`, hidden: true });
  let openBy = null;
  const close = () => {
    box.hidden = true;
    if (openBy) openBy.setAttribute('aria-expanded', 'false');
    openBy = null;
    box.closest('.wsw-detail-row')?.setAttribute('hidden', '');
  };
  const show = (btn, cols) => {
    if (openBy === btn) { close(); return; }
    if (openBy) openBy.setAttribute('aria-expanded', 'false');
    openBy = btn;
    btn.setAttribute('aria-expanded', 'true');
    const mine = ctx.yours[r.id];
    box.replaceChildren(...cols.map((c) => sentence(c, ctx.who[c.id], r.cells[c.id])),
      ...(mine ? [h('p', { class: 'wsw-sentence-yours' }, `Yours: ${mine}`)] : []));
    box.hidden = false;
    box.closest('.wsw-detail-row')?.removeAttribute('hidden');
  };
  return { box, show, close };
}

function rowHead(ctx, r) {
  const mine = ctx.absent[r.absent] ? r.absent_say : ctx.yours[r.id];
  return [h('span', { class: 'wsw-thing' }, r.title), mine ? h('span', { class: `wsw-yours${ctx.absent[r.absent] ? ' wsw-not-yours' : ''}` }, mine) : null];
}

function grid(d, ctx) {
  const head = h('tr', {}, h('th', { scope: 'col', class: 'wsw-corner' }, h('span', { class: 'visually-hidden' }, 'Your things')),
    ...ctx.columns.map((c) => h('th', { scope: 'col', 'data-col': c.id },
      h('span', { class: 'wsw-col-title' }, c.title), h('span', { class: 'wsw-col-who' }, ctx.who[c.id]))));
  const body = h('tbody', {});
  for (const r of ctx.rows) {
    const det = detailOf(d, ctx, r);
    const rowBtn = h('button', { type: 'button', class: 'wsw-rowbtn', 'aria-expanded': 'false', 'aria-controls': det.box.id,
      'aria-label': `${r.title}: everyone, in full` }, ...rowHead(ctx, r));
    rowBtn.addEventListener('click', () => det.show(rowBtn, ctx.columns));
    const tr = h('tr', { class: `wsw-r${ctx.absent[r.absent] ? ' wsw-absent' : ''}`, 'data-row': r.id }, h('th', { scope: 'row' }, rowBtn),
      ...ctx.columns.map((c) => {
        const cell = r.cells[c.id];
        const b = h('button', { type: 'button', class: 'wsw-cell', 'aria-expanded': 'false', 'aria-controls': det.box.id, 'data-col': c.id,
          'aria-label': `${r.title}, ${c.title}: ${spoken(cell.short)}${live(cell) ? `, ${LIVE_SAY}` : ''}. In full` }, short(cell.short), liveMark(cell));
        b.addEventListener('click', () => det.show(b, [c]));
        return h('td', { 'data-col': c.id }, b);
      }));
    body.append(tr, h('tr', { class: 'wsw-detail-row', hidden: true }, h('td', { colspan: String(ctx.columns.length + 1) }, det.box)));
  }
  return h('div', { class: 'wsw-grid-wrap' },
    h('table', { class: 'wsw-grid' }, h('caption', { class: 'visually-hidden' }, 'Who could see your things: a row for each, a column for each kind of someone. Each answer opens its full sentence.'),
      h('thead', {}, head), body));
}

// Narrower: pick who, then your things and what they see.
function picker(d, ctx) {
  const listBox = h('div', { class: 'wsw-list', role: 'tabpanel' });
  const whoLine = h('p', { class: 'when wsw-pick-who' });
  const btns = ctx.columns.map((c) => h('button', { type: 'button', role: 'tab', class: 'wsw-pick', 'data-col': c.id, id: uid('wsw-pick') }, c.pick));
  const bar = h('div', { class: 'wsw-picks', role: 'tablist', 'aria-label': 'Who' }, ...btns);
  function select(i, focus = false) {
    const c = ctx.columns[i];
    btns.forEach((b, j) => { b.setAttribute('aria-selected', String(j === i)); b.tabIndex = j === i ? 0 : -1; });
    listBox.setAttribute('aria-labelledby', btns[i].id);
    listBox.dataset.col = c.id;
    whoLine.replaceChildren(h('strong', {}, ctx.who[c.id]), ` · ${c.who}`);
    listBox.replaceChildren(...ctx.rows.map((r) => {
      const cell = r.cells[c.id];
      const det = detailOf(d, ctx, r);
      const b = h('button', { type: 'button', class: 'wsw-item', 'aria-expanded': 'false', 'aria-controls': det.box.id, 'data-row': r.id },
        h('span', { class: 'wsw-item-thing' }, ...rowHead(ctx, r)), h('span', { class: 'wsw-arrow', 'aria-hidden': 'true' }, '→'),
        h('span', { class: 'wsw-item-what' }, short(cell.short), liveMark(cell), h('span', { class: 'visually-hidden' }, ` (${spoken(cell.short)})`)));
      b.addEventListener('click', () => det.show(b, [c]));
      return h('div', { class: `wsw-li${ctx.absent[r.absent] ? ' wsw-absent' : ''}` }, b, det.box);
    }));
    if (focus) btns[i].focus();
  }
  btns.forEach((b, i) => b.addEventListener('click', () => select(i)));
  bar.addEventListener('keydown', (e) => {
    const i = btns.indexOf(document.activeElement);
    const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: btns.length - 1 }[e.key];
    if (i < 0 || to == null) return;
    e.preventDefault();
    select((to + btns.length) % btns.length, true);
  });
  select(0);
  return h('div', { class: 'wsw-phone' }, bar, whoLine, listBox);
}

function table(d) {
  const ctx = { columns: d.columns || [], rows: d.rows || [], who: columnNames(d), yours: yours(d), absent: absent(d) };
  // content, not settings rows (.st-content: as Permissions' grid): its own buttons and picker
  return h('section', { class: 'wsw-who st-content', 'aria-label': 'Who could see your things' },
    h('h2', { class: 'st-h' }, 'Who could see your things'),
    h('p', { class: 'when st-hnote' }, 'Tap an answer for the full sentence. ', h('span', { class: 'wsw-live', 'aria-hidden': 'true' }, '●'),
      ' worked out from your current settings; the rest is how Logos always works.'),
    grid(d, ctx), picker(d, ctx));
}

export function whoSeesWhatPage(body) {
  let alive = true;
  const top = slot(intro({ title: 'Who can see what', short: 'What others can see about you, from how Logos works today.',
    more: ['Each answer is checked against Logos itself, and the page uses your own setup: your agents, calendars and email.',
      'Short version: your chats, notes and email are yours and your agent’s; your own calendar is shared with your household.'] }));
  const box = slot(loading('rows', 6));
  body.classList.add('wsw-body');
  body.replaceChildren(blocks(...top.nodes, ...box.nodes));
  getJSON(PATH).then((d) => {
    if (!alive) return;
    box.fill(table(d));
  }).catch(() => {
    if (alive) box.fill(emptyState({ icon: 'lock', heading: 'This could not be loaded just now', text: 'Try again in a moment.' }));
  });
  return () => { alive = false; body.classList.remove('wsw-body'); };
}

// For Permissions and Your account: a row that opens this page.
export const whoSeesWhatLink = () => openRow({ title: 'Who can see what', short: 'What others can see about you', href: '#/settings/privacy', cls: 'wsw-link' });
