// People screen (4 Dec): whoever manages Logos (everyone), or a household admin (their own households' people and agents,
// as the server gives them: people_view); a plain member is refused here and by the server. Who can sign in and who can use which agent (your own account is in
// Settings › Your account). An admin also adds
// people by invitation (F38), opens each person's page (what was set up, who can see what), removes
// and restores them, and sees the list of admin actions. The server checks every one of these again.
import { h, api, getJSON, loading, icon, ICONS, subpage, can, emptyState } from './util.js';
import { sitesSummary } from './settings.js';
import { auditCard } from './people-audit.js';

export const slug = (name) => name.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().trim()
  .split(/\s+/)[0].replace(/[^a-z0-9-]+/g, '-').replace(/^[^a-z]+|-+$/g, '').slice(0, 31);

const day = (t) => new Date(t * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' });
const when = (t) => new Date(t * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const STATE = {
  setting_up: 'Setting up…', needs_attention: 'Setup needs a look', invited: 'Invited', invite_expired: 'Invitation expired',
  removing: 'Removing…', removed: 'Removed',
};
const ACTIONS = {
  person_invited: 'invited', invite_renewed: 'sent a new invitation link for', invite_cancelled: 'cancelled the invitation of',
  invite_accepted: 'accepted the invitation', person_setup: 'ran the setup again for', person_removed: 'removed',
  person_restored: 'restored', person_deleted: 'deleted for good (30 days after removal)', create_user: 'added an account for',
  update_user: 'changed the account of', admin_set_password: 'set a new password for', setup_wipe: 'removed all accounts',
  person_role_set: 'changed the role of', household_admin_set: 'made a household admin:', household_admin_unset: 'made no longer a household admin:',
  agent_export_started: 'started an export of the agent of', agent_export_downloaded: 'downloaded an export of the agent of',
  agent_export_deleted: 'deleted an export of the agent of',
  agent_import_started: 'started bringing an agent file into the agent of', agent_import_done: 'brought an agent file into the agent of',
  agent_import_failed: 'could not bring an agent file into the agent of', agent_import_put_back_started: 'started putting back, as before an import, the agent of',
  agent_import_put_back_done: 'put back, as before an import, the agent of', agent_import_put_back_failed: 'could not put back, as before an import, the agent of',
  agent_import_copy_deleted: 'deleted a kept copy of the agent of',
  password_reset_link: 'made a password reset link for', password_reset_done: 'chose a new password',
  passkey_added: 'added fingerprint sign-in on a device', passkey_removed: 'removed fingerprint sign-in from a device',
  app_lock_on: 'turned the app lock on for a device', app_lock_off: 'turned the app lock off for a device',
  app_lock_pin_set: 'set a PIN code for the app lock', app_lock_pin_removed: 'had the app lock PIN code removed', app_lock_pin_locked_out: 'typed a wrong app lock PIN code five times',
};

// Everyone in one row style (28 Nov): icon, name, a status line under it, and a chevron when it opens a page.
function personRow(href, name, value, attention = false, glyph = 'user') {
  return h(href ? 'a' : 'div', { href, class: `set-row person-link two-line${href ? '' : ' no-link'}` },
    h('span', { class: 'set-icon' }, icon(ICONS[glyph])),
    h('span', { class: 'set-text' }, h('span', { class: 'set-name' }, name),
      h('span', { class: `set-value${attention ? ' attention' : ''}` }, value || '')),
    href ? h('span', { class: 'set-chevron' }, icon(ICONS.chevron)) : null);
}

// The link to hand over, shown once (the server keeps only its hash).
// ``page``: invite (an invitation) or reset (a new password, 4 Dec).
function linkBox(token, expires, page = 'invite') {
  const url = `${location.origin}/${page}#${token}`;
  const input = h('input', { type: 'text', readonly: true, value: url, class: 'invite-link',
    'aria-label': page === 'reset' ? 'Password reset link' : 'Invitation link', onfocus: (e) => e.target.select() });
  const note = h('span', { class: 'when' });
  return h('div', { class: 'invite-box', role: 'status' },
    h('p', {}, h('strong', {}, 'Send them this link privately'), ' (a message to them alone). It works once, until ', day(expires),
      '. It is shown only now: if it is lost, make a new one from their page.'),
    input,
    h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn', onclick: async () => {
      try { await navigator.clipboard.writeText(url); note.textContent = 'Copied.'; } catch (e) { input.select(); note.textContent = 'Select it and copy.'; }
    } }, 'Copy the link'), note));
}

export async function peopleView(root, [who], state) {
  // Members never open it (the household admin, 4 Dec): the names other screens need come from /api/v2/me/people.
  if (!can('people_view')) {
    if (!matchMedia('(min-width: 820px)').matches) subpage({ title: 'People', back: '#/settings', backLabel: 'Settings' });
    root.replaceChildren(h('div', { class: 'page people-page' }, emptyState({ icon: 'lock', heading: 'Only your household’s admin sees People',
      text: 'Who can see what is yours is in Settings › Who can see what.', action: { admin: true } })));
    return null;
  }
  if (who) return personView(root, who, state);
  let alive = true;
  // On a phone People is reached from Settings: its back arrow goes there (28 Nov).
  if (!matchMedia('(min-width: 820px)').matches) subpage({ title: 'People', back: '#/settings', backLabel: 'Settings' });
  const everyone = h('section', { class: 'set-group people-list', 'aria-label': 'People' }, loading('rows', 2));
  const pending = h('div', { class: 'stack' });
  const sites = h('div', { class: 'people-sites' });
  const log = h('div', { class: 'stack' });
  const addBox = h('div', { class: 'people-add' });

  async function load() {
    let d;
    try { d = await getJSON('/api/v2/people'); } catch (e) {
      everyone.replaceChildren(h('div', { class: 'notice' }, 'Could not load people.'));
      return;
    }
    if (!alive) return;
    const page = (p) => `#/people/${encodeURIComponent(p.username)}`;     // the server lists only the people you may open
    // 9 Dec, redone with one intention: who is here, what each is to this Logos, and what needs you. A row is the
    // person's initial and name, then their role and their agent by name; a state that wants attention stands first.
    // Not the username (it is on the person's own page) and not "you": nobody needs telling which one they are.
    const role = (p) => (p.is_admin ? 'Admin' : (p.household_admin || []).length ? 'Household admin' : '');
    const line = (p) => { const uses = d.agents.filter((a) => p.agents && p.agents[a.name]).map((a) => a.display_name);
      return [STATE[p.state] || (p.is_you || p.signed_in_before ? '' : 'Has not signed in yet'), role(p), uses.length ? uses.join(', ') : 'No agent'].filter(Boolean).join(' · '); };
    const face = (p) => h('span', { class: 'avatar people-face', 'aria-hidden': 'true' }, (p.display_name || p.username || '?').trim().slice(0, 1).toUpperCase());
    everyone.replaceChildren(...d.people.map((p) => { const r = personRow(page(p), p.display_name, line(p), !!STATE[p.state] || !(p.is_you || p.signed_in_before));
      r.querySelector('.set-icon').replaceWith(face(p)); return r; }));
    if (!d.is_admin) return;
    const invited = d.invited || [], removed = d.removed || [];
    pending.replaceChildren(...[
      invited.length ? h('section', { class: 'set-group', 'aria-label': 'Invited' }, h('h2', { class: 'set-group-title' }, 'Invited'),
        ...invited.map((p) => personRow(`#/people/${encodeURIComponent(p.username)}`, p.display_name,
          p.state === 'invited' ? `Until ${day(p.invite_expires)}` : 'Link expired', p.state !== 'invited'))) : null,
      removed.length ? h('section', { class: 'set-group', 'aria-label': 'Removed' }, h('h2', { class: 'set-group-title' }, 'Removed'),
        ...removed.map((p) => personRow(`#/people/${encodeURIComponent(p.username)}`, p.display_name,
          p.state === 'removing' ? 'Removing…' : (p.delete_after ? `Restorable until ${day(p.delete_after)}` : 'Removed')))) : null,
    ].filter(Boolean));
    if (!addBox.children.length) {
      const form = addPerson(d.offers);
      form.hidden = true;
      const open = h('button', { type: 'button', class: 'btn people-add-btn', 'aria-expanded': 'false', onclick: () => {
        form.hidden = !form.hidden; open.setAttribute('aria-expanded', String(!form.hidden));
        open.textContent = form.hidden ? 'Add a person' : 'Close the form';
        if (!form.hidden) form.querySelector('#np-name').focus();
      } }, 'Add a person');
      addBox.replaceChildren(open, form);
    }
    if (!log.children.length) log.replaceChildren(auditCard());
  }

  // E6: what the agents may reach beyond Logos, as one row (28 Nov): its own page in Settings has the list. Its own
  // small section with a heading, under People and Invited (2 Dec: it sat alone in a third column with no heading).
  sitesSummary().then((v) => {
    if (!alive || !v) return;
    sites.replaceChildren(h('section', { class: 'set-group', 'aria-label': 'Sites' }, h('h2', { class: 'set-group-title' }, 'Sites'),
      personRow('#/settings/sites', 'What the agents may reach beyond Logos', v, false, 'globe')));
  }).catch(() => {});

  function field(id, label, type, extra = {}) {
    const input = h('input', { id, type, ...extra });
    return [h('label', { for: id, class: 'field-label' }, label), input];
  }

  function tick(id, label, on, hint) {
    const box = h('input', { type: 'checkbox', id, checked: on ? true : null });
    return [h('label', { class: 'tick', for: id }, box, h('span', {}, label, hint ? h('span', { class: 'when block' }, hint) : null)), box];
  }

  function addPerson(offers) {
    const o = offers || {};
    const [nl, name] = field('np-name', 'Their name', 'text', { autocomplete: 'off', maxlength: '60' });
    const [ul, user] = field('np-user', 'Username (also their agent’s name)', 'text', { autocomplete: 'off', maxlength: '31',
      autocapitalize: 'none', spellcheck: 'false', pattern: '[a-z][a-z0-9-]{1,30}' });
    const [el, email] = field('np-email', 'Email (optional)', 'email', { autocomplete: 'off' });
    let typed = false;
    name.addEventListener('input', () => { if (!typed) user.value = slug(name.value); });
    user.addEventListener('input', () => { typed = true; });
    const picks = [];
    const add = (id, label, on, hint) => { const [row, box] = tick(id, label, on, hint); picks.push([id, box]); return row; };
    const days = h('select', { id: 'np-days', 'aria-label': 'The link works for' },
      [1, 3, 7, 14].map((n) => h('option', { value: String(n), selected: n === 7 ? true : null }, `${n} day${n > 1 ? 's' : ''}`)));
    const homePick = (o.households || []).length > 1 ? h('select', { id: 'np-household_id' },
      ...o.households.map((x, i) => h('option', { value: x.id, selected: i === 0 ? true : null }, x.name)),
      h('option', { value: '' }, 'No household')) : null;
    const note = h('div', { class: 'result when', role: 'status' });
    const out = h('div');
    return h('form', { class: 'card form', 'aria-label': 'Add a person', onsubmit: async (e) => {
      e.preventDefault();
      out.replaceChildren();
      if (!name.value.trim() || !user.value) { note.textContent = 'Give their name and a username.'; return; }
      const body = { display_name: name.value.trim(), username: user.value.trim(), email: email.value.trim(), days: Number(days.value) };
      for (const [id, box] of picks) body[id.replace('np-', '')] = box.checked;
      if (homePick) { body.household_id = homePick.value; body.household = !!homePick.value; }
      note.textContent = 'Adding…';
      const r = await api('/api/v2/people', { method: 'POST', body });
      const res = await r.json().catch(() => ({}));
      if (!r.ok) { note.textContent = res.message || 'Could not add them.'; return; }
      note.textContent = `${body.display_name} is invited. Their agent is set up when they open the link and choose a password.`;
      out.replaceChildren(linkBox(res.token, res.expires_at));
      name.value = ''; user.value = ''; email.value = ''; typed = false;
      load();
    } }, h('h2', {}, 'Add a person'),
    h('p', { class: 'when' }, 'They get a link to choose a password. Only they can see their own agent.'),
    nl, name, ul, user, el, email,
    h('div', { class: 'ticks', role: 'group', 'aria-label': 'Also set up' }, h('span', { class: 'field-label' }, 'Also set up'),
      o.chat ? add('np-chat', 'Chat in Logos', true, `@${user.value || 'name'}:${o.matrix_server || ''}, with the same password`) : null,
      o.calendar ? add('np-calendar', 'Their own calendar', true, 'Also Household; the others see it read only') : null,
      o.household && !homePick ? add('np-household', 'Join the household agent', true, 'It answers them and sees their busy times') : null,
      add('np-email_read', 'Their agent may read their email', true, 'Once they connect it in Settings › Email; read only')),
    // F50: more than one household: which one they join (its agent answers them; they see its calendars and lists).
    homePick ? h('label', { for: 'np-household_id', class: 'field-label' }, 'Household') : '', homePick || '',
    h('label', { for: 'np-days', class: 'field-label' }, 'The link works for'), days,
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn' }, 'Invite')), note, out);
  }

  root.replaceChildren(h('div', { class: 'page people-page' },
    h('header', {}, h('h1', {}, 'People', h('span', { class: 'beta-tag' }, 'Beta'))),
    addBox, h('div', { class: 'people-groups' }, everyone, pending), sites,
    log));
  await load();
  return () => { alive = false; };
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
  const act = async (path, opts, note, after) => {
    note.textContent = 'Working…';
    const r = await api(path, opts);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { note.textContent = d.message || 'That did not work.'; return null; }
    note.textContent = '';
    if (after) after(d);
    load();
    return d;
  };
  const enc = encodeURIComponent(username);
  // A link just made (a new invitation, or a password reset): shown once, kept across the page's reloads until it is left.
  let made = null;
  const madeBox = (kind) => (made && made.kind === kind ? linkBox(made.token, made.expires_at, kind) : '');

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
      a.action === 'person_role_set' ? (MADE[a.role] || 'Changed their role') : cap(ACTIONS[a.action] || a.action),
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
    if (rows.length) parts.push(section('Role and sign-in', ppTable('Role and sign-in', ['Setting', 'Now'], rows, 'pp-actions'), note, out, madeBox('reset')));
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

  const head = subpage({ title: '', back: '#/people', backLabel: 'People' });
  head.replaceChild(title, head.querySelector('h1'));
  root.replaceChildren(h('div', { class: 'page person-page' }, head, body));
  await load();
  return () => { alive = false; clearTimeout(timer); };
}

const MADE = { admin: 'Made a Logos admin', user: 'Made an ordinary member' };    // person_role_set, by the role given
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
