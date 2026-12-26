// The Household page (10 Dec; it was People, and Settings › Households beside it): who is in the household, the
// household itself (its name, agent and add-ons: households.js), who was invited or removed, and adding a person.
// Whoever manages Logos sees every household; a household admin their own household's people (as the server gives
// them: people_view); a plain member is refused here and by the server. Each person opens their own page (what was
// set up, who can see what, their role and household, removing and restoring). The list of admin actions is one row
// away (History). The server checks every one of these again.
import { h, api, getJSON, loading, subpage, can, householdAdminOf, emptyState, formSheet } from './util.js';
import { group, openRow, actionRow, blocks, choice } from './setting.js';
import { householdsPart } from './households.js';
import { auditCard } from './people-audit.js';
import { householdMusicRow } from './music-speaker.js';
import { permissionsSummary } from './permissions.js';
import { sitesSummary } from './settings.js';
import { householdRulesView, rulesHref } from './rules.js';
import { homeConnectorsPage, homeConnectorsSummary, connectorsHref } from './home-connectors.js';

export const slug = (name) => name.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().trim()
  .split(/\s+/)[0].replace(/[^a-z0-9-]+/g, '-').replace(/^[^a-z]+|-+$/g, '').slice(0, 31);

const day = (t) => new Date(t * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' });
const when = (t) => new Date(t * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const STATE = {
  setting_up: 'Setting up…', needs_attention: 'Setup needs a look', invited: 'Invited', invite_expired: 'Invitation expired',
  removing: 'Removing…', removed: 'Removed',
};
const AGENT_STATE = { running: 'Running', stopped: 'Stopped', restarting: 'Restarting…', down: 'Not running' };
// What was done, in the table of one person's page (the person is the page's: no "for" or "of" left hanging, 12 Dec).
const ACTIONS = {
  person_invited: 'invited', invite_renewed: 'sent a new invitation link', invite_cancelled: 'cancelled the invitation',
  invite_accepted: 'accepted the invitation', person_setup: 'ran the setup again', person_removed: 'removed',
  person_restored: 'restored', person_deleted: 'deleted for good (30 days after removal)', create_user: 'added the account',
  update_user: 'changed the account', admin_set_password: 'set a new password', setup_wipe: 'removed all accounts',
  person_role_set: 'changed the role', household_admin_set: 'made a household admin', household_admin_unset: 'made no longer a household admin',
  household_member_moved: 'moved to another household',
  agent_export_started: 'started an export of their agent', agent_export_downloaded: 'downloaded an export of their agent',
  agent_export_deleted: 'deleted an export of their agent',
  agent_import_started: 'started bringing an agent file into their agent', agent_import_done: 'brought an agent file into their agent',
  agent_import_failed: 'could not bring an agent file into their agent', agent_import_put_back_started: 'started putting their agent back as before an import',
  agent_import_put_back_done: 'put their agent back as before an import', agent_import_put_back_failed: 'could not put their agent back as before an import',
  agent_import_copy_deleted: 'deleted a kept copy of their agent',
  password_reset_link: 'made a password reset link', password_reset_done: 'chose a new password',
  passkey_added: 'added fingerprint sign-in on a device', passkey_removed: 'removed fingerprint sign-in from a device',
  app_lock_on: 'turned the app lock on for a device', app_lock_off: 'turned the app lock off for a device',
  app_lock_pin_set: 'set a PIN code for the app lock', app_lock_pin_removed: 'had the app lock PIN code removed', app_lock_pin_locked_out: 'typed a wrong app lock PIN code five times',
};
// One this page does not know yet: its own name in words ("household_member_moved" was shown as "Household_member_moved").
export const actionWords = (action) => ACTIONS[action] || String(action || '').replace(/_/g, ' ');

// One person, one row (the rows of every Settings page: setting.js): their initial, name, and one line under it.
function personRow(p, line, attention = false) {
  const row = openRow({ title: p.display_name, short: line, href: `#/people/${encodeURIComponent(p.username)}`, cls: `person-link${attention ? ' attention' : ''}`,
    attrs: { 'data-user': p.username } });
  row.querySelector('.st-open').prepend(h('span', { class: 'avatar people-face', 'aria-hidden': 'true' }, (p.display_name || p.username || '?').trim().slice(0, 1).toUpperCase()));
  return row;
}

// The link to hand over, shown once (the server keeps only its hash).
// ``page``: invite (an invitation) or reset (a new password, 4 Dec).
// ``address``: the install's own address (LOGOS_PUBLIC_URL, docs/people.md), else this page's; a localhost one (an SSH
// tunnel, 13 Dec) works only on this machine, so it says so.
const LOCAL = /^(localhost|127\.\d+\.\d+\.\d+|\[::1\])$/;
function linkBox(token, expires, page = 'invite', address = '') {
  const url = `${address || location.origin}/${page}#${token}`;
  const local = !address && LOCAL.test(location.hostname);
  const input = h('input', { type: 'text', readonly: true, value: url, class: 'invite-link',
    'aria-label': page === 'reset' ? 'Password reset link' : 'Invitation link', onfocus: (e) => e.target.select() });
  const note = h('span', { class: 'when' });
  return h('div', { class: 'invite-box', role: 'status' },
    h('p', {}, h('strong', {}, 'Send them this link privately.'), ' It works once, until ', day(expires), ', and is shown only now.'),
    input,
    local ? h('p', { class: 'warn invite-local' }, 'A localhost address works only on this machine: swap in the address they open Logos on (docs/people.md).') : null,
    h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn', onclick: async () => {
      try { await navigator.clipboard.writeText(url); note.textContent = 'Copied.'; } catch (e) { input.select(); note.textContent = 'Select it and copy.'; }
    } }, 'Copy the link'), note));
}

export async function peopleView(root, [who, ...rest], state) {
  // Members never open it (the household admin, 4 Dec): the names other screens need come from /api/v2/me/people.
  if (!can('people_view')) {
    if (!matchMedia('(min-width: 820px)').matches) subpage({ title: 'Household', back: '#/settings', backLabel: 'Settings' });
    root.replaceChildren(h('div', { class: 'page people-page' }, emptyState({ icon: 'lock', heading: 'Only your household’s admin sees this page',
      text: 'Who can see what is yours is in Settings › Who can see what.', action: { admin: true } })));
    return null;
  }
  if (who === HISTORY) return historyView(root);
  if (who === CONNECTORS) return connectorsView(root, rest[0]);
  if (who === RULES) return householdRulesView(root, rest[0]);
  if (who) return personView(root, who, state);
  let alive = true, d = null, homes = null, closeForm = null;
  // On a phone the page is reached from Settings: its back arrow goes there (28 Nov).
  if (!matchMedia('(min-width: 820px)').matches) subpage({ title: 'Household', back: '#/settings', backLabel: 'Settings' });
  const title = h('h1', {}, 'Household', h('span', { class: 'beta-tag' }, 'Beta'));
  const everyone = group('People', { cls: 'people-list', label: 'People' }, loading('rows', 2));
  const allAgents = group('Agents', { cls: 'hh-agents', label: 'Agents' });
  allAgents.hidden = true;
  const invitedBox = group('Invited', { cls: 'people-invited', label: 'Invited' });
  const removedBox = group('Removed', { cls: 'people-removed', label: 'Removed' });
  const made = h('div', { class: 'people-made' });
  const addRow = actionRow({ title: 'Add a person', short: 'By an invitation link', label: 'Add', btnCls: 'people-add-btn', cls: 'people-add-row', onClick: () => addPerson() });
  const historyRow = openRow({ title: 'History', short: 'What admins changed', href: `#/people/${HISTORY}`, cls: 'people-history-row' });
  const manage = group('Manage', { cls: 'people-manage', label: 'Manage' }, addRow, historyRow);
  invitedBox.hidden = true; removedBox.hidden = true; manage.hidden = true;

  // What each person is to this Logos, and what needs you (9 Dec): a state that wants attention first, then their role
  // and their agent by name. Not the username (it is on the person's own page) and not "you".
  const role = (p) => (p.is_admin ? 'Admin' : (p.household_admin || []).length ? 'Household admin' : '');
  let voices = new Map();
  // Whether the house speaker knows their voice (gateway/voice_id.py): only for someone with a voice print.
  const voiceOf = (p) => { const v = voices.get(p.username); return v ? (v.state === 'active' ? 'Speaker knows their voice' : 'Speaker is learning their voice') : ''; };
  const line = (p) => { const uses = d.agents.filter((a) => p.agents && p.agents[a.name]).map((a) => a.display_name);
    return [STATE[p.state] || (p.is_you || p.signed_in_before ? '' : 'Has not signed in yet'), role(p), uses.length ? uses.join(', ') : 'No agent', voiceOf(p)].filter(Boolean).join(' · '); };
  const rowOf = (p) => personRow(p, line(p), !!STATE[p.state] || !(p.is_you || p.signed_in_before));
  // A household's Home connectors row: how many are set up, opening its page.
  const connectorsRow = (hid) => { const row = openRow({ title: 'Home connectors', href: connectorsHref(hid), cls: 'hh-connectors', value: '…' });
    homeConnectorsSummary(hid).then((s) => { const v = row.querySelector('.st-value'); if (v && alive) v.textContent = s.value; }).catch(() => {});
    return row; };
  // What a household's agents may do, each opening its page for that household: Permissions and Sites. They are here
  // and not in Settings for whoever has these rows (settings.js agentsGroup, onHouseholdPage).
  const fillValue = (row, p) => { p.then((v) => { const el = row.querySelector('.st-value'); if (el && alive) el.textContent = v || ''; }).catch(() => {}); return row; };
  const agentsMayRows = (hid) => [
    can('agents_all', hid) ? openRow({ title: 'Shared rules', href: rulesHref(hid), cls: 'hh-rules' }) : null,
    can('permissions_edit', hid) ? fillValue(openRow({ title: 'Permissions', href: `#/settings/permissions?household=${encodeURIComponent(hid)}`, cls: 'hh-permissions', value: '…' }), permissionsSummary(hid)) : null,
    can('sites_all', hid) ? fillValue(openRow({ title: 'Sites', href: `#/settings/sites?household=${encodeURIComponent(hid)}`, cls: 'hh-sites', value: '…' }), sitesSummary(hid)) : null];
  // A household's agents (households.js asks): its own, and its people's, each opening its settings.
  const agentRowsOf = (x) => { const by = new Map(((d && d.people) || []).map((p) => [p.username, p]));
    const others = new Set(((homes && homes.households) || []).filter((y) => y.id !== x.id && y.agent).map((y) => y.agent));
    return ((d && d.agents) || []).filter((a) => a.name === x.agent || (!others.has(a.name) && (x.members || []).some((m) => by.has(m.username) && (by.get(m.username).agents || {})[a.name])))
      .sort((p, q) => (q.name === x.agent) - (p.name === x.agent)).map(agentRow); };     // the household's own first
  const agentRow = (a) => openRow({ title: a.display_name, href: `#/agents/${encodeURIComponent(a.name)}/settings`, cls: 'hh-agent-link', attrs: { 'data-agent': a.name },
    value: AGENT_STATE[a.state] || '', label: `${a.display_name}${AGENT_STATE[a.state] ? `, ${AGENT_STATE[a.state].toLowerCase()}` : ''}: its settings` });
  // The rows of a household's members (households.js asks): each as this page knows them.
  const rowsOf = (members) => { const by = new Map(((d && d.people) || []).map((p) => [p.username, p]));
    return members.map((m) => (by.has(m.username) ? rowOf(by.get(m.username)) : personRow(m, ''))); };
  const part = can('households') ? householdsPart({ peopleRows: rowsOf, agentRows: agentRowsOf,
    musicRow: (x, say) => householdMusicRow(x.id, { say, alive: () => alive }),
    connectorsRow: (x) => (can('home_connectors', x.id) ? connectorsRow(x.id) : null), agentsMayRows: (x) => agentsMayRows(x.id), onData: (x) => { homes = x; draw(); } }) : null;
  if (part) manage.list.append(part.add);
  // A household admin sees no household card (those are whoever manages Logos's): their own household's Home
  // connectors row stands alone.
  const mineIds = part ? [] : householdAdminOf();
  const mineBox = mineIds.length ? group('Household', { cls: 'hh-mine', label: 'Household' },
    ...mineIds.flatMap((x) => [can('home_connectors', x) ? connectorsRow(x) : null, ...agentsMayRows(x)])) : null;

  function draw() {
    if (!alive || !d) return;
    const many = homes && !homes.broken && (homes.households || []).length;
    // With households read, each household lists its own people (households.js); without, everyone in one list.
    everyone.hidden = !!many;
    title.firstChild.textContent = many > 1 ? 'Households' : 'Household';
    everyone.list.replaceChildren(...(many ? [] : d.people.map(rowOf)));     // never the same person in two lists, shown or not
    allAgents.hidden = !!many || !(d.agents || []).length;                    // no households read: every agent in one list
    allAgents.list.replaceChildren(...(many ? [] : (d.agents || []).map(agentRow)));
  }

  async function load() {
    const said = getJSON('/api/v2/voiceprint/people').catch(() => null);
    try { d = await getJSON('/api/v2/people'); } catch (e) {
      everyone.list.replaceChildren(h('div', { class: 'notice' }, 'Could not load people.'));
      return;
    }
    const v = await said;                                 // not there (no speaker): the lines say nothing of voices
    if (!alive) return;
    voices = new Map(((v && v.people) || []).map((x) => [x.username, x]));
    if (part) part.redraw(); else draw();
    if (!d.is_admin) return;
    const invited = d.invited || [], removed = d.removed || [];
    invitedBox.list.replaceChildren(...invited.map((p) => personRow(p, p.state === 'invited' ? `Until ${day(p.invite_expires)}` : 'Link expired', p.state !== 'invited')));
    removedBox.list.replaceChildren(...removed.map((p) => personRow(p, p.state === 'removing' ? 'Removing…' : (p.delete_after ? `Restorable until ${day(p.delete_after)}` : 'Removed'))));
    invitedBox.hidden = !invited.length; removedBox.hidden = !removed.length; manage.hidden = false;
  }

  function field(id, label, type, extra = {}) {
    const input = h('input', { id, type, ...extra });
    return [h('label', { for: id, class: 'field-label' }, label), input];
  }

  function tick(id, label, on, hint) {
    const box = h('input', { type: 'checkbox', id, checked: on ? true : null });
    return [h('label', { class: 'tick', for: id }, box, h('span', {}, label, hint ? h('span', { class: 'when block' }, hint) : null)), box];
  }

  // Add a person: a form in a sheet (10 Dec: it was a card that pushed the page down). The link to hand over is shown
  // on the page once the sheet has closed.
  function addPerson() {
    const o = d.offers || {};
    const [nl, name] = field('np-name', 'Their name', 'text', { autocomplete: 'off', maxlength: '60' });
    const [ul, user] = field('np-user', 'Username (also their agent’s name)', 'text', { autocomplete: 'off', maxlength: '31',
      autocapitalize: 'none', spellcheck: 'false', pattern: '[a-z][a-z0-9-]{1,30}' });
    const [el, email] = field('np-email', 'Email (optional)', 'email', { autocomplete: 'off' });
    let typed = false;
    name.addEventListener('input', () => { if (!typed) user.value = slug(name.value); });
    user.addEventListener('input', () => { typed = true; });
    const picks = [];
    const add = (id, label, on, hint) => { const [row, box] = tick(id, label, on, hint); picks.push([id, box]); return row; };
    const days = h('select', { id: 'np-days' },
      [1, 3, 7, 14].map((n) => h('option', { value: String(n), selected: n === 7 ? true : null }, `${n} day${n > 1 ? 's' : ''}`)));
    // F50: more than one household: which one they join (its agent answers them; they see its calendars and lists).
    const homePick = (o.households || []).length > 1 ? h('select', { id: 'np-household_id' },
      ...o.households.map((x, i) => h('option', { value: x.id, selected: i === 0 ? true : null }, x.name)),
      h('option', { value: '' }, 'No household')) : null;
    closeForm = formSheet({ title: 'Add a person', save: 'Invite', cls: 'people-add', focus: name,
      ready: () => !!(name.value.trim() && user.value.trim()),
      body: h('div', { class: 'settings-form form people-form' }, nl, name, ul, user, el, email,
        h('div', { class: 'ticks', role: 'group', 'aria-label': 'Also set up' }, h('span', { class: 'field-label' }, 'Also set up'),
          o.chat ? add('np-chat', 'Chat in Logos', true) : null,
          o.calendar ? add('np-calendar', 'Their own calendar', true) : null,
          o.household && !homePick ? add('np-household', 'Join the household agent', true) : null,
          add('np-email_read', 'Their agent may read their email', true, 'Once they connect it in Settings › Email')),
        homePick ? h('label', { for: 'np-household_id', class: 'field-label' }, 'Household') : null, homePick,
        h('label', { for: 'np-days', class: 'field-label' }, 'The link works for'), days),
      onClose: () => { closeForm = null; },
      onSave: async () => {
        const body = { display_name: name.value.trim(), username: user.value.trim(), email: email.value.trim(), days: Number(days.value) };
        for (const [id, box] of picks) body[id.replace('np-', '')] = box.checked;
        if (homePick) { body.household_id = homePick.value; body.household = !!homePick.value; }
        const r = await api('/api/v2/people', { method: 'POST', body });
        const res = await r.json().catch(() => ({}));
        if (!r.ok) return res.message || 'Could not add them.';
        made.replaceChildren(h('p', { class: 'when people-made-note', role: 'status' }, `${body.display_name} is invited.`), linkBox(res.token, res.expires_at, 'invite', res.address));
        load();
        return true;
      } }).close;
  }

  root.replaceChildren(h('div', { class: 'page people-page' }, h('header', {}, title),
    blocks({ cls: 'people-blocks', attrs: { 'aria-label': 'Household' } },
      made, everyone, allAgents, mineBox, ...(part ? part.nodes : []), invitedBox, removedBox, manage, ...(part ? [part.msg] : []))));
  await load();
  return () => { alive = false; if (part) part.stop(); if (closeForm) closeForm(); };
}

// ── History: what admins changed ──────────────────────────────────────────────────────────────
// Its own page (10 Dec: the table took most of the People page). "_history" is no one's username (a username starts
// with a letter).
const HISTORY = '_history';
// One household's home connectors (home-connectors.js): what its agents can use on its home network.
const CONNECTORS = '_connectors';
// The rules a household's agents share, and its house rules (rules.js).
const RULES = '_rules';
async function connectorsView(root, hid) {
  const homes = await getJSON('/api/v2/households').catch(() => null);
  const all = (homes && homes.households) || [];
  const home = all.find((x) => x.id === hid);
  const head = subpage({ title: all.length > 1 && home ? `Home connectors: ${home.name}` : 'Home connectors', back: '#/people', backLabel: 'Household' });
  const body = h('div', { class: 'st-scope hc-host' });
  root.replaceChildren(h('div', { class: 'page people-page people-connectors' }, head, body));
  if (!can('home_connectors', hid || 'household')) { body.append(emptyState({ icon: 'lock', heading: 'Only an admin of this household can see this', action: { admin: true } })); return null; }
  return homeConnectorsPage(body, { household: hid || '' });
}
function historyView(root) {
  const head = subpage({ title: 'History', back: '#/people', backLabel: 'Household' });
  root.replaceChildren(h('div', { class: 'page people-page people-history' }, head, can('people') ? auditCard()
    : emptyState({ icon: 'lock', heading: 'Only whoever manages Logos sees the history' })));
  return null;
}

// ── one person's page ─────────────────────────────────────────────────────────────────────────
// 4 Dec ("more tables like the permissions"): a header card (who they are, their role), then short tables in the style of
// Settings › Who can see what (a row each; on a phone each row stacks as label · value), and what can be done about them
// at the bottom. Every fact is the server's (GET /api/v2/people/{username}); a long sentence opens on a tap.

const STEP = { ok: ['✓', 'Done'], failed: ['✗', 'Failed'], skipped: ['–', 'Skipped'], running: ['…', 'Running'], waiting: ['·', 'Waiting'] };

// A table whose rows stack on a phone: ``cols`` [label, ...], ``rows`` [[cell, ...], ...] (a cell: text or a node).
function ppTable(label, cols, rows, cls = '') {
  return h('table', { class: `pp-table ${cls}`.trim() }, h('caption', { class: 'visually-hidden' }, label),
    h('thead', {}, h('tr', {}, ...cols.map((c) => h('th', { scope: 'col' }, c)))),
    h('tbody', {}, ...rows.map((r) => h('tr', {}, ...r.map((cell, i) =>
      h(i === 0 ? 'th' : 'td', { ...(i === 0 ? { scope: 'row' } : {}), 'data-label': cols[i] }, cell))))));
}

// A short answer that opens its long sentence on a tap (as Who can see what's cells).
function more(short, long) {
  if (!long) return short;
  return h('details', { class: 'pp-more' }, h('summary', {}, short, h('i', { class: 'pp-i', 'aria-hidden': 'true' }, 'i')),
    h('p', { class: 'when' }, long));
}

async function personView(root, username, state) {
  let alive = true, timer = null;
  const body = h('div', { class: 'stack pp-body' }, loading('card', 2));
  const title = h('h1', {}, '');
  const isAdmin = can('people');
  const section = (label, ...children) => h('section', { class: 'card pp-section', 'aria-label': label }, h('h2', {}, label), ...children);
  // The button last pressed on the page (a dialog's Yes is outside it, so the one that opened the dialog stays it).
  let pressed = null;
  body.addEventListener('click', (e) => { const b = e.target.closest && e.target.closest('button'); if (b) pressed = b; }, true);
  // While it works (13 Dec, fresh install: a slow action showed nothing but "Working…" far below): the pressed button
  // turns busy, as a sheet's Save does, and its section's buttons wait.
  const act = async (path, opts, note, after) => {
    const where = note.closest('section');
    const btn = pressed && pressed.isConnected && where && where.contains(pressed) ? pressed : null;
    const held = where ? [...where.querySelectorAll('button')].filter((b) => !b.disabled) : [];
    for (const b of held) b.disabled = true;
    if (btn) btn.setAttribute('aria-busy', 'true');
    note.textContent = 'Working…';
    try {
      const r = await api(path, opts);
      const d = await r.json().catch(() => ({}));
      if (!r.ok) { note.textContent = d.message || 'That did not work.'; return null; }
      note.textContent = '';
      if (after) after(d);
      load();
      return d;
    } catch (e) {
      note.textContent = 'That did not work.';
      return null;
    } finally {
      for (const b of held) b.disabled = false;
      if (btn) btn.removeAttribute('aria-busy');
    }
  };
  const enc = encodeURIComponent(username);
  // A link just made (a new invitation, or a password reset): shown once, kept across the page's reloads until it is left.
  let made = null, said = '';
  const madeBox = (kind) => (made && made.kind === kind ? linkBox(made.token, made.expires_at, kind, made.address) : '');

  function roleChips(p) {
    const chips = [];
    if (p.is_admin) chips.push(h('span', { class: 'pp-chip pp-chip-logos' }, 'Logos admin'));
    for (const n of p.household_admin || []) chips.push(h('span', { class: 'pp-chip pp-chip-hh' }, `Household admin · ${n}`));
    if (!chips.length) chips.push(h('span', { class: 'pp-chip' }, 'Member'));
    return chips;
  }

  function headCard(p) {
    const facts = [['Signs in as', p.username],
      ['Household', p.household ? p.household.name : 'None'],
      ['Last signed in', p.last_login ? when(p.last_login / 1000) : 'Not yet']];
    if (p.email) facts.push(['Sign-in email', p.email]);
    return h('section', { class: 'card pp-head', 'aria-label': 'Who they are' },
      h('div', { class: 'pp-chips' }, ...roleChips(p)),
      h('dl', { class: 'pp-facts' }, ...facts.flatMap(([k, v]) => [h('dt', {}, k), h('dd', {}, v)])));
  }

  function steps(list, p) {
    const note = h('div', { class: 'result when', role: 'status' });
    const failed = list.some((s) => s.state === 'failed');
    return section('Set up',
      ppTable('What was set up for them', ['Step', 'State', 'Detail'], list.map((s) => {
        const [mark, word] = STEP[s.state] || ['·', s.state];
        return [s.label, h('span', { class: `pp-state pp-${s.state}` }, h('span', { 'aria-hidden': 'true' }, mark), ` ${word}`), s.detail || '–'];
      }), 'pp-steps'),
      failed && isAdmin && p.state !== 'setting_up' ? h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn quiet', onclick: () =>
        act(`/api/v2/people/${enc}/setup`, { method: 'POST', body: {} }, note) }, 'Run the setup again')) : null,
      note);
  }

  function seeing(v) {
    const parts = [];
    parts.push(section('Their agents', v.uses.length ? ppTable('The agents they use', ['Agent', 'Shared with'], v.uses.map((u) =>
      [h('a', { href: `#/agents/${encodeURIComponent(u.name)}` }, u.display_name), u.shared_with.length ? u.shared_with.join(', ') : 'Theirs alone']))
      : h('p', { class: 'none' }, 'None yet.')));
    const rows = v.reach_rows || (v.reach || []).map((r) => ({ area: r, what: '' }));
    if (rows.length) {
      parts.push(section('What their agent can reach',
        ppTable(`What ${v.own_agent || 'their agent'} can reach`, ['Area', 'What'], rows.map((r) => [r.area, r.what || '–']), 'pp-reach'),
        v.own_agent ? h('p', { class: 'when pp-link' }, 'What it may do, in detail: ',
          h('a', { href: `#/settings/permissions?agent=${encodeURIComponent(v.own_agent)}` }, 'Settings › Permissions'), '.') : null));
    }
    if (v.seen_by.length) {
      parts.push(section('Who can see what is theirs',
        ppTable('Who can see what is theirs', ['What', 'Who'], v.seen_by.map((s) => [more(s.what, s.note), s.who.join(' · ')]), 'pp-seen'),
        h('p', { class: 'when wsw-people-link pp-link' }, 'All of it, for each person: ', h('a', { href: '#/settings/privacy' }, 'Settings › Who can see what'), '.')));
    }
    return parts;
  }

  function history(list) {
    return section('Admin actions about them', ppTable('Admin actions about them', ['What', 'Who', 'When'], list.map((a) => [
      a.action === 'person_role_set' ? (MADE[a.role] || 'Changed their role') : cap(actionWords(a.action)),
      a.by || 'Logos', when(a.at)]), 'pp-history'));
  }

  function invite(p) {
    const note = h('div', { class: 'result when', role: 'status' });
    const out = h('div');
    const expired = p.state === 'invite_expired';
    return section('Invitation',
      h('p', {}, expired ? 'Their link has expired. Make a new one and send it to them.' : `Their link works until ${day(p.invite.expires_at)}. They have not opened it yet.`),
      h('div', { class: 'row' },
        h('button', { type: 'button', class: 'btn', onclick: () => act(`/api/v2/people/${enc}/invite`,
          { method: 'POST', body: { days: 7 } }, note, (d) => { made = { kind: 'invite', ...d }; }) }, 'Make a new link'),
        h('button', { type: 'button', class: 'btn danger', onclick: (e) => {
          if (e.target.dataset.armed !== '1') { e.target.dataset.armed = '1'; e.target.textContent = 'Press again to cancel it'; return; }
          act(`/api/v2/people/${enc}/invite`, { method: 'DELETE' }, note, () => { location.hash = '#/people'; });
        } }, 'Cancel the invitation')),
      note, out, madeBox('invite'));
  }

  // What can be done about them, together at the bottom (4 Dec): their role, household admin, password, removing.
  function actions(p) {
    const c = p.can || {};
    const rows = [];
    const note = h('div', { class: 'result when', role: 'status' });
    const out = h('div', { class: 'pp-out' });
    if (c.role) {
      const set = (role) => act(`/api/v2/people/${enc}/role`, { method: 'PUT', body: { role } }, note);
      const pick = h('div', { class: 'pp-seg', role: 'group', 'aria-label': 'Logos role' },
        ...[['admin', 'Logos admin'], ['user', 'Member']].map(([v, label]) => h('button', { type: 'button', class: 'pp-seg-btn',
          'aria-pressed': String(p.role === v), disabled: p.role === v || (v === 'user' && p.last_admin) ? true : null,
          onclick: () => set(v) }, label)));
      rows.push([more('Logos role', 'A Logos admin manages Logos: updates, models, people and households, and every household. '
        + 'There is always at least one.'), h('div', { class: 'pp-act' }, pick,
        p.last_admin ? h('span', { class: 'when' }, `${p.is_you ? 'You are' : 'They are'} the last Logos admin: make someone else one first.`) : null)]);
    }
    if (c.household) {
      const now = p.household ? p.household.id : '';
      const pick = choice({ name: 'pp-household', id: 'pp-household', label: `Household of ${p.display_name}`, value: now,
        options: [...p.households.map((x) => ({ value: x.id, label: x.name })), { value: '', label: 'No household', short: 'Sees only their own calendar' }],
        onPick: async (to) => {
          // What the server could not do by itself (a chat id written by hand) comes back as notes: said once the page is drawn again.
          const where = to ? p.households.find((x) => x.id === to).name : 'no household';
          if (!await act(`/api/v2/households/people/${enc}`, { method: 'PUT', body: { household: to } }, note,
            (out) => { said = [`Moved to ${where}.`, ...(out.notes || [])].join(' '); })) pick.setValue(now);
        } });
      rows.push([more('Household', 'Its agent answers them, and they see its calendars and lists. The calendars follow a move in a minute.'), h('div', { class: 'pp-act' }, pick)]);
    }
    if (c.household_admin && p.household) {
      const on = (p.household.admins || []).includes(p.username);
      rows.push([more(`Household admin of ${p.household.name}`, 'Manages the household: its agents, what they may do, its speaker; '
        + 'sees its people on this screen.'),
      h('div', { class: 'pp-act' }, h('button', { type: 'button', class: 'pp-switch', role: 'switch', 'aria-checked': String(on),
        'aria-label': `Household admin of ${p.household.name}`,
        onclick: () => act(`/api/v2/people/${enc}/household-admin`, { method: 'PUT', body: { on: !on } }, note) },
      h('span', { class: 'pp-knob', 'aria-hidden': 'true' })), h('span', { class: 'when' }, on ? 'Yes' : 'No'))]);
    }
    if (c.password_reset) {
      const btn = h('button', { type: 'button', class: 'btn quiet', onclick: (e) => {
        if (e.target.dataset.armed !== '1') { e.target.dataset.armed = '1'; e.target.textContent = 'Press again: they are signed out now'; return; }
        act(`/api/v2/people/${enc}/password-reset`, { method: 'POST', body: {} }, note,
          (d) => { made = { kind: 'reset', ...d }; });
      } }, 'Reset password');
      rows.push([more('Password', 'Makes a one-time link for them to choose a new password. At once their old password stops '
        + 'working and they are signed out everywhere; they are told who reset it. You never see their password.'),
      h('div', { class: 'pp-act' }, btn, p.password_reset ? h('span', { class: 'when' }, `A link works until ${when(p.password_reset.expires_at)}`) : null)]);
    }
    const parts = [];
    const told = said ? h('p', { class: 'when pp-said', role: 'status' }, said) : null;
    said = '';
    if (rows.length) parts.push(section('Role and sign-in', ppTable('Role and sign-in', ['Setting', 'Now'], rows, 'pp-actions'), told, note, out, madeBox('reset')));
    if (isAdmin && p.exportable && !p.removed) parts.push(exportAgent(p));
    if (isAdmin && 'removable' in p && p.state !== 'removing' && !p.removed) parts.push(remove(p));
    return parts;
  }

  // Their agent as one encrypted file (7 Dec; agent-export.js): nothing changes here, so it sits above Remove, not in it.
  function exportAgent(p) {
    return section('Export their agent', h('p', { class: 'when' }, 'Everything their agent knows and their own calendars, lists and mailbox '
      + 'connection, as one file locked with a passphrase, to take to another Logos. Nothing changes here.'),
    h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn pp-export', onclick: async () => {
      const { exportSheet } = await import('./agent-export.js');
      exportSheet({ username: p.username, name: p.display_name, self: !!p.is_you });
    } }, 'Export agent…')));
  }

  function remove(p) {
    const note = h('div', { class: 'result when', role: 'status' });
    if (!p.removable) return section('Remove', h('p', { class: 'when' }, p.not_removable_because || 'They cannot be removed from here.'));
    const confirm = h('input', { type: 'text', id: 'rm-confirm', autocomplete: 'off', autocapitalize: 'none', spellcheck: 'false' });
    const form = h('div', { class: 'pp-remove-form', hidden: true },
      h('p', { class: 'when' }, 'They can no longer sign in, and their agent stops. Its brain, memories and chats are kept for 30 days and can be ',
        'restored from this page; after that they are deleted for good, with their calendar and chat accounts. Their email login is deleted now.'),
      h('label', { for: 'rm-confirm', class: 'field-label' }, `Type “${p.username}” to confirm`), confirm,
      h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn danger', onclick: () => {
        if (confirm.value.trim() !== p.username) { note.textContent = `Type “${p.username}” first.`; return; }
        act(`/api/v2/people/${enc}/remove`, { method: 'POST', body: { confirm: confirm.value.trim() } }, note);
      } }, 'Remove them')), note);
    const open = h('button', { type: 'button', class: 'btn danger quiet', 'aria-expanded': 'false', onclick: () => {
      form.hidden = !form.hidden; open.setAttribute('aria-expanded', String(!form.hidden));
      if (!form.hidden) confirm.focus();
    } }, `Remove ${p.display_name}…`);
    return h('section', { class: 'card form danger-zone', 'aria-label': 'Remove' }, h('h2', {}, `Remove ${p.display_name}`),
      h('p', { class: 'when' }, 'Their brain, memories and chats are kept for 30 days.'), h('div', { class: 'row' }, open), form);
  }

  function removed(p) {
    const note = h('div', { class: 'result when', role: 'status' });
    const r = p.removed;
    return section('Removed',
      h('p', {}, `Removed ${when(r.removed_at)}${r.by ? ` by ${r.by}` : ''}. ${r.agent ? 'Their agent’s brain, memories and chats are' : 'Their account is'} kept until ${day(r.delete_after)}, then deleted for good.`),
      (r.notes || []).length ? h('ul', { class: 'plain-list when' }, r.notes.map((n) => h('li', {}, n))) : null,
      h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn', onclick: () =>
        act(`/api/v2/people/${enc}/restore`, { method: 'POST', body: {} }, note) }, `Restore ${p.display_name}`)),
      note);
  }

  async function load() {
    let p;
    try { p = await getJSON(`/api/v2/people/${enc}`); } catch (e) {
      body.replaceChildren(h('div', { class: 'notice' }, e.status === 404 ? 'There is nobody by that name.' : 'Could not load them.'));
      return;
    }
    if (!alive) return;
    title.textContent = p.display_name;
    const name = document.getElementById('screen-name');
    if (name) name.textContent = p.display_name;
    const parts = [headCard(p)];
    if (STATE[p.state]) parts.push(h('p', { class: 'notice person-state' }, STATE[p.state]));
    if (p.invite) parts.push(invite(p));
    if ((p.steps || []).length && !p.removed) parts.push(steps(p.steps, p));
    if (p.visibility) parts.push(...seeing(p.visibility));
    if ((p.history || []).length) parts.push(history(p.history));
    if (p.removed) parts.push(removed(p));
    else parts.push(...actions(p));
    body.replaceChildren(...parts);
    clearTimeout(timer);
    if (['setting_up', 'removing'].includes(p.state) || p.busy) timer = setTimeout(() => { if (alive) load(); }, 3000);
  }

  const head = subpage({ title: '', back: '#/people', backLabel: 'Household' });
  head.replaceChild(title, head.querySelector('h1'));
  root.replaceChildren(h('div', { class: 'page person-page' }, head, body));
  await load();
  return () => { alive = false; clearTimeout(timer); };
}

const MADE = { admin: 'Made a Logos admin', user: 'Made an ordinary member' };    // person_role_set, by the role given
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
