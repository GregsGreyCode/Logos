// People › Admin actions (4 Dec, redesigned at the household admin's ask: "makes sense but the way it's presented
// doesn't"): every change an admin made to people, newest first, from GET /api/v2/people/audit (gateway/people_api.py;
// nothing secret is logged, so nothing secret is shown). A wide screen gets a table like Settings › Who can see what:
// When · Who · Action · About, grouped by day; a phone gets one line each ("Alex removed Sam", the time under it).
// Each opens its detail: the exact time and, when the row kept any, what the action changed. Filters above it.
import { h, getJSON, loading, icon, ICONS } from './util.js';
import { pager, clampPage } from './pager.js';

// Each action: its short name in the table, the words of the phone's sentence, an icon, a colour and its filter.
// "setup_wipe" was the old "Start again" button (removed 4 Dec): its rows stay readable.
const KINDS = {
  person_invited: ['invited', 'invited', 'mail', 'add', 'people'],
  invite_renewed: ['new invitation link', 'sent a new invitation link to', 'mail', 'add', 'people'],
  invite_cancelled: ['cancelled invitation', 'cancelled the invitation of', 'close', 'remove', 'people'],
  invite_accepted: ['accepted invitation', 'accepted the invitation', 'check', 'add', 'people'],
  person_setup: ['set up again', 'ran the setup again for', 'refresh', 'plain', 'people'],
  create_user: ['added account', 'added an account for', 'plus', 'add', 'people'],
  update_user: ['changed account', 'changed the account of', 'pencil', 'plain', 'people'],
  household_member_moved: ['moved to a household', 'moved', 'home', 'plain', 'people'],
  admin_set_password: ['reset password', 'set a new password for', 'lock', 'role', 'roles'],
  person_role_set: ['changed role', 'changed the role of', 'shield', 'role', 'roles'],
  password_reset_link: ['password reset link', 'sent a password reset link to', 'lock', 'role', 'roles'],
  password_reset_done: ['chose a new password', 'chose a new password', 'lock', 'role', 'roles'],
  passkey_added: ['added fingerprint sign-in', 'added fingerprint sign-in on a device', 'lock', 'role', 'roles'],
  passkey_removed: ['removed fingerprint sign-in', 'removed fingerprint sign-in from a device', 'lock', 'role', 'roles'],
  app_lock_on: ['turned the app lock on', 'turned the app lock on for a device', 'lock', 'role', 'roles'],
  app_lock_off: ['turned the app lock off', 'turned the app lock off for a device', 'lock', 'role', 'roles'],
  app_lock_pin_set: ['set an app lock PIN', 'set a PIN code for the app lock', 'lock', 'role', 'roles'],
  app_lock_pin_removed: ['app lock PIN removed', 'had the app lock PIN code removed', 'lock', 'role', 'roles'],
  app_lock_pin_locked_out: ['wrong app lock PIN five times', 'typed a wrong app lock PIN code five times', 'lock', 'role', 'roles'],
  household_admin_set: ['made household admin', 'made household admin:', 'shield', 'role', 'roles'],
  household_admin_unset: ['no longer household admin', 'took household admin away from', 'shield', 'role', 'roles'],
  person_removed: ['removed', 'removed', 'trash', 'remove', 'removals'],
  person_restored: ['restored', 'restored', 'refresh', 'add', 'removals'],
  person_deleted: ['deleted for good', 'deleted for good (30 days after removal):', 'trash', 'remove', 'removals'],
  setup_wipe: ['reset all accounts', 'reset all accounts', 'alert', 'remove', 'removals'],
};
const FILTERS = [['all', 'All'], ['people', 'People'], ['roles', 'Roles & passwords'], ['removals', 'Removals']];
const PAGE = 12;
const SELF = new Set(['invite_accepted', 'password_reset_done', 'passkey_added', 'passkey_removed', 'app_lock_on', 'app_lock_off', 'app_lock_pin_set', 'app_lock_pin_locked_out']);   // done by the person themselves: no About

function kindOf(a) {
  const k = KINDS[a.action];
  if (a.action === 'update_user' && a.detail?.role) return ['changed role', 'changed the role of', 'shield', 'role', 'roles'];
  if (k) return k;
  // An action this screen does not know yet (another change may add some): its own name, filed by what it sounds like.
  const words = a.action.replace(/_/g, ' ');
  const group = /password|role|admin/.test(a.action) ? 'roles' : /remov|delet|restor/.test(a.action) ? 'removals' : 'people';
  return [words, words, group === 'roles' ? 'shield' : group === 'removals' ? 'trash' : 'user', group === 'roles' ? 'role' : 'plain', group];
}

const exact = (t) => new Date(t * 1000).toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric',
  hour: '2-digit', minute: '2-digit' });
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

export function dayName(t, now = Date.now()) {
  const d = new Date(t * 1000), today = midnight(new Date(now));
  const days = Math.round((today - midnight(d)) / 86400000);
  if (days <= 0) return 'Today';
  if (days === 1) return 'Yesterday';
  return d.toLocaleDateString([], { day: 'numeric', month: 'short', ...(d.getFullYear() !== new Date(now).getFullYear() ? { year: 'numeric' } : {}) });
}

// Today: how long ago; another day (its heading says which): the time.
export function ago(t, now = Date.now()) {
  const s = Math.max(0, Math.round(now / 1000 - t));
  if (dayName(t, now) !== 'Today') return clock(t);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

function chip(name, username) {
  if (!name) return h('span', { class: 'audit-none', 'aria-label': 'nobody' }, '');
  const inner = [h('span', { class: 'avatar audit-avatar', 'aria-hidden': 'true' }, name.trim().charAt(0).toUpperCase() || '?'), h('span', {}, name)];
  return username ? h('a', { class: 'audit-chip', href: `#/people/${encodeURIComponent(username)}`, onclick: (e) => e.stopPropagation() }, ...inner)
    : h('span', { class: 'audit-chip' }, ...inner);
}

// Who did it: the server's name; a row whose admin's account is gone (the old Start again removed every account) says so.
const byName = (a) => a.by || (a.action === 'setup_wipe' ? 'An admin' : 'Logos');

function detailLines(a) {
  const d = a.detail || {};
  const lines = [['When', exact(a.at)]];
  if (d.role) lines.push(['Role now', d.role]);
  if (d.status) lines.push(['Account', d.status]);
  if (d.name) lines.push(['Name now', d.name]);
  if (d.household) lines.push(['Household', d.household]);
  if (d.set_up) lines.push(['Also set up', d.set_up.length ? d.set_up.join(', ') : 'nothing else']);
  if (d.until) lines.push(['Link works until', new Date(d.until * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' })]);
  if (a.action === 'setup_wipe') lines.push(['What it was', 'The old “Start again” button: every account was removed. It is no longer in Logos.']);
  return h('dl', { class: 'audit-detail' }, ...lines.flatMap(([k, v]) => [h('dt', {}, k), h('dd', {}, v)]));
}

export function auditCard() {
  let all = [], total = 0, filter = 'all', page = 0;
  const wide = h('div', { class: 'audit-wide' });
  const phone = h('div', { class: 'audit-phone' });
  const body = h('div', { class: 'audit-body' }, loading('rows', 3));
  const pages = h('div', { class: 'audit-pages' });           // twelve to a page (pager.js, 11 Dec: it was "Show all")
  const chips = h('div', { class: 'audit-filters', role: 'group', 'aria-label': 'Show' }, ...FILTERS.map(([id, label]) =>
    h('button', { type: 'button', class: 'audit-filter', 'data-filter': id, 'aria-pressed': String(id === filter), onclick: () => {
      filter = id;
      for (const b of chips.children) b.setAttribute('aria-pressed', String(b.dataset.filter === id));
      turn(0);
    } }, label)));

  function rowsByDay(rows) {
    const days = [];
    for (const a of rows) {
      const name = dayName(a.at);
      if (!days.length || days[days.length - 1][0] !== name) days.push([name, []]);
      days[days.length - 1][1].push(a);
    }
    return days;
  }

  function toggle(btn, box) {
    const open = btn.getAttribute('aria-expanded') !== 'true';
    btn.setAttribute('aria-expanded', String(open));
    box.hidden = !open;
  }

  function table(days) {
    const tbody = [];
    for (const [day, rows] of days) {
      tbody.push(h('tr', { class: 'audit-day' }, h('th', { colspan: '4', scope: 'colgroup' }, day)));
      for (const a of rows) {
        const [short, , glyph, tone] = kindOf(a);
        const det = h('tr', { class: 'audit-detail-row', hidden: true }, h('td', { colspan: '4' }, detailLines(a)));
        const btn = h('button', { type: 'button', class: 'audit-when', title: exact(a.at), 'aria-expanded': 'false',
          onclick: (e) => { e.stopPropagation(); toggle(btn, det); } }, ago(a.at));
        tbody.push(h('tr', { class: 'audit-row', 'data-action': a.action, onclick: () => toggle(btn, det) },
          h('td', {}, btn),
          h('td', {}, chip(byName(a), a.by ? a.by_username : '')),
          h('td', {}, h('span', { class: `audit-act ${tone}` }, icon(ICONS[glyph] || ICONS.user), h('span', {}, short))),
          h('td', {}, SELF.has(a.action) ? chip('') : chip(a.about, a.about_username))), det);
      }
    }
    return h('table', { class: 'audit-grid' },
      h('caption', { class: 'visually-hidden' }, 'Admin actions: when, who did it, what they did and to whom. Each row opens its detail.'),
      h('thead', {}, h('tr', {}, ...['When', 'Who', 'Action', 'About'].map((t) => h('th', { scope: 'col' }, t)))),
      h('tbody', {}, ...tbody));
  }

  function list(days) {
    const out = [];
    for (const [day, rows] of days) {
      out.push(h('h3', { class: 'audit-day-title' }, day));
      for (const a of rows) {
        const [, words, glyph, tone] = kindOf(a);
        const det = h('div', { class: 'audit-li-detail', hidden: true }, detailLines(a));
        const about = a.about && !SELF.has(a.action) ? [' ', h('strong', {}, a.about)] : [];
        const btn = h('button', { type: 'button', class: 'audit-item', 'aria-expanded': 'false', onclick: () => toggle(btn, det) },
          h('span', { class: `audit-icon ${tone}` }, icon(ICONS[glyph] || ICONS.user)),
          h('span', { class: 'audit-text' }, h('span', { class: 'audit-sentence' }, h('strong', {}, byName(a)), ` ${words}`, ...about),
            h('span', { class: 'when', title: exact(a.at) }, ago(a.at))));
        out.push(h('div', { class: 'audit-li', 'data-action': a.action }, btn, det));
      }
    }
    return out;
  }

  // The server gives a hundred at a time (?offset=): the newest first; older ones are asked for as Older reaches them.
  // A filter (people, roles, removals) is told from what is here, so it reads the rest at once.
  async function more(upto) {
    while (all.length < total && all.length < upto) {
      const d = await getJSON(`/api/v2/people/audit?offset=${all.length}`);
      if (!(d.actions || []).length) { total = all.length; break; }
      all = all.concat(d.actions);
      total = Math.max(total, d.total || 0);
    }
  }

  async function turn(to) {
    page = to;
    try { await more(filter === 'all' ? (to + 1) * PAGE : Infinity); } catch { /* the pages already here stay */ }
    draw();
  }

  function draw() {
    const rows = filter === 'all' ? all : all.filter((a) => kindOf(a)[4] === filter);
    const count = filter === 'all' ? Math.max(total, rows.length) : rows.length;
    page = clampPage(page, count, PAGE);
    const shown = rows.slice(page * PAGE, (page + 1) * PAGE);
    pages.replaceChildren(pager({ total: count, size: PAGE, page, label: 'Admin actions', names: ['Newer', 'Older'], top: () => body,
      onPage: turn }));
    if (!shown.length) { body.replaceChildren(h('p', { class: 'none' }, filter === 'all' ? 'Nothing yet.' : 'None of these yet.')); return; }
    const days = rowsByDay(shown);
    wide.replaceChildren(table(days));
    phone.replaceChildren(...list(days));
    body.replaceChildren(wide, phone);
  }

  getJSON('/api/v2/people/audit').then((d) => { all = d.actions || []; total = Math.max(d.total || 0, all.length); draw(); })
    .catch(() => body.replaceChildren(h('p', { class: 'none' }, 'Could not load them.')));
  // On its own page (Household › History, 10 Dec) the page's title says what this is: no heading nor sentence of its own.
  return h('section', { class: 'card audit-card', 'aria-label': 'What admins changed' }, chips, body, pages);
}
