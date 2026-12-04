// Settings › Who can see what (approved by the household admin, 4 Dec; a table since 4 Dec): what others can see about
// YOU, from your own setup (GET /api/v2/me/visibility, gateway/visibility_api.py). The table is the server's
// (gateway/visibility_facts.py COLUMNS × ROWS): each cell a short answer and the full sentence, and beside it there where
// the code makes it true. Nothing in the table is written here: this file only puts names on the columns, your own facts
// under a row's title (your calendars and with whom, your mailboxes, your voice print, Claude Advisor) and says when a
// row does not apply to you. Below the table, What leaves this machine and The Logos machine itself, each statement with
// its evidence beside it in this file (file:line, under gateway/ unless another folder is named).
// A desktop (the page 720 px or wider): a grid, rows your things, columns who could see them; a cell or a row's title
// opens its full sentence(s) under the row. Narrower: a "Who" picker (Household · Agents · Home · Admin · Logos) over a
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
    home: home ? home.display_name : 'Home',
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
      ' worked out from your current settings; the rest is how Logos always works. Whoever runs the machine itself is under The Logos machine itself, below.'),
    grid(d, ctx), picker(d, ctx));
}

// ── what leaves the machine ────────────────────────────────────────────────────────────────────────────────────────
function leavesGroup(d) {
  const rows = [];
  // Local models only: BRAIN_STAYS_LOCAL (model_gateway.py:57-62), local_only_problems refuses fallbacks, paid providers
  // and keys, and a model server at a public address (model_server_problem: loopback, LAN, link-local or tailnet
  // 100.64/10 only, a name only if it resolves to those), checked at every start (agent_runtime.py up:
  // require_local_only) and save (agent_settings_api.py: require_local_only).
  rows.push(row('out-models', { title: 'Your agent’s thinking', short: 'On the AI computer the household set up; paid cloud AI is refused',
    more: 'That computer must be this machine or on the home network or tailnet: a model server at an internet address is refused.' }));
  // Claude Advisor: an agent opts in (advisor_host.py:51-53, never Home); only the question you approved word for word
  // (advisor_service.py:337 hash), screened (228-252), with a fixed system prompt (66), goes to Anthropic (586-627);
  // a "research" question lets Claude search the web on Anthropic's side (596).
  const adv = d.advisor;
  rows.push(row('out-advisor', { title: 'Claude Advisor', short: 'Only a question you approve, word for word, goes to Anthropic',
    value: adv ? (adv.on ? 'On for you' : 'Off for you') : null,
    more: 'Nothing else from your agent is attached. For a research question Claude may search the web itself. A question with a private name or a date of birth is refused, not sent.' }));
  // Web searches: through the web reader (web_service.py:1-14) to search engines (web_host.py:95-100); a search with a
  // private name, address, number or key is refused (web_service.py:342-394); names: home-names.txt, the agents' and
  // people's names, brain people pages, and the private Household words (web_host.py private_names, household_names:
  // saved words but common English/French ones; names known automatically from people, agents, birthdays and
  // anniversaries, not calendar places; a name that is also a word only with its capital). Applied when the reader
  // is (re)started (web_host.py up), and by the Advisor (advisor_host.py up) and skills (skills_library.py privacy_filter).
  // Sites a person allowed their agent: a direct route, not through the reader (network_approvals.py:1-25).
  rows.push(row('out-web', { title: 'Web searches', short: 'The words go to search engines; private names are refused',
    more: 'Through the web reader: a search with a household name (Household words included), an email address, a phone or account number is not sent. Sites you allowed your agent are reached directly.' }));
  // Email: read from Gmail (IMAP, read only: mail_service.py:494-566) or Outlook (Graph: 66-71); drafts there only
  // where switched on (mail_connect.py, mail_service.py save_draft); no agent can send: only your own Send on a draft
  // (E3 step 2: mail_service.py /drafts takes a person's own screens only).
  rows.push(row('out-mail', { title: 'Email', short: 'Read from your provider; only you can send',
    more: 'Drafts are saved in your mailbox only where you allowed it. Nothing is sent unless you press Send on a draft yourself; your agent never can.' }));
  // Phone alerts: Web Push, encrypted (push.py:160-172) through the browser's push service. Private mode: a chat alert
  // is "Logos · New message" (push.py:191-192, handle_notify); every other kind goes through push.send_to, which keeps
  // only "Logos" and the kind's words (push.py:216-248 PRIVATE_WORDS, private_message), whatever the sender wrote
  // (calendar_alerts.py, timers_api.py, notify_watch.py, permission_notices.py …; tests/unit/test_push.py).
  const priv = d.alerts && d.alerts.private;
  rows.push(row('out-alerts', { title: 'Phone alerts', short: 'Encrypted, through your browser’s push service',
    value: d.alerts ? (priv ? 'Private' : 'Who wrote') : null,
    keep: priv ? 'Private: your lock screen shows only “Logos” and the kind of alert (“New message”, “A reminder”, “A timer is done”), never a name, a group or a title.' : null,
    more: 'The push service carries them sealed. What your lock screen shows is set in Settings › Notifications: who wrote and event, timer and notice titles, or, private, only what kind of alert it is.' }));
  // Also: the weather (Open-Meteo, a rounded place: web_service.py:121-125, home.py:775-807), updates
  // (scripts/logos-deploy:226 git fetch). The app's fonts and the login/setup pages' Alpine are Logos's own copies
  // (html/app.html: /ui/vendor/fonts/fonts.css; html/login.html, html/setup.html: /ui/vendor/alpine); no served page,
  // style or script loads from another host (tests/unit/test_no_external_loads.py). Brains synced to phones for
  // Obsidian: Syncthing with global discovery, relays and NAT traversal off, local discovery on (scripts/logos-sync
  // OPTIONS, applied by up and private; docs/brain-sync.md), so notes go only between the machine and the phone.
  rows.push(row('out-other', { title: 'Small things', short: 'The weather and updates',
    more: 'The weather is asked for a rounded place. Updates are fetched from where Logos is published. The app’s fonts and code are its own copies: opening Logos, or its sign-in page, asks no other site for anything. Notes synced to a phone go straight between this machine and the phone, never through outside servers.' }));
  return group('What leaves this machine', { cls: 'wsw-leaves' }, ...rows);
}

// ── the machine itself ─────────────────────────────────────────────────────────────────────────────────────────────
function machineGroup() {
  return group('The Logos machine itself', { cls: 'wsw-machine' },
    // Plain storage: each agent's two volumes, memories and state.db (every conversation) and its brain
    // (agent_runtime.py:7-9, 77-78; docs/backups.md:18); auth.db in clear, "filesystem perms are the trust boundary"
    // (auth/db.py:251-255); mail.db (mail_service.py:63), advisor.db (advisor_service.py:122-133).
    row('machine-server', { title: 'Whoever runs the machine',
      keep: 'Whoever runs the Logos machine (with access to the server itself, not just the app) can technically read what is stored on it, including your agent’s memory of your conversations. The app keeps these apart; the machine does not encrypt them at rest.' }),
    // Matrix: end-to-end encrypted (ui/mx.js:1-4, ui/chat-mx.js:496, matrix_host.py:4-5), federation off
    // (matrix_host.py:76-90); the agent decrypts in its sandbox and keeps its copy (state.db). The Advisor's room is
    // not encrypted (advisor_host.py:14).
    row('machine-chats', { title: 'Your chats', short: 'End-to-end encrypted, and stored encrypted on the chat server',
      more: 'Your agent keeps its own readable copy, as its memory. The Claude Advisor’s room is not encrypted.' }),
    // Passwords: only hashes (auth/password.py argon2; calendar_host.py:91 bcrypt). Secrets: file permissions, not
    // encryption (agent_secrets.py:154-158; mail_host.py:89-92).
    row('machine-secrets', { title: 'Passwords and logins', short: 'Your password is kept only as a hash; email logins are locked files',
      more: 'Email logins and keys are readable only by the Logos account on the machine, not encrypted.' }),
    // Backups (docs/backups.md:7-24, scripts/logos-backup-export): conversations, memories, brains, accounts.
    row('machine-backups', { title: 'Backups', short: 'If set up, a nightly copy goes where the household chose',
      more: 'It holds conversations, agents’ memories and notes, and accounts.' }));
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
    box.fill(table(d), leavesGroup(d), machineGroup());
  }).catch(() => {
    if (alive) box.fill(emptyState({ icon: 'lock', heading: 'This could not be loaded just now', text: 'Try again in a moment.' }));
  });
  return () => { alive = false; body.classList.remove('wsw-body'); };
}

// For Permissions and Your account: a row that opens this page.
export const whoSeesWhatLink = () => openRow({ title: 'Who can see what', short: 'What others can see about you', href: '#/settings/privacy', cls: 'wsw-link' });
