// Settings › Who can see what (approved by the household admin, 4 Dec): what others can see about YOU, in plain
// household words, from your own setup (GET /api/v2/me/visibility, gateway/visibility_api.py). Nothing here is
// assumed: each statement has, beside it in this file, where the code makes it true (file:line, under gateway/ unless
// another folder is named). When the code changes, change the words here. What whoever manages Logos and your household's
// admin can and cannot do is one table on the server (visibility_facts.ADMIN_CAN / ADMIN_CANNOT), each line with the scope
// of its capability in the registry (auth/rbac.py ADMIN; docs/roles.md): "household" lines your household's admin can
// do too, "logos" lines whoever manages Logos alone.
import { h, getJSON, loading, emptyState } from './util.js';
import { setRow, intro, group, blocks, slot, openRow } from './setting.js';

const PATH = '/api/v2/me/visibility';

// "Ann", "Ann and Sam", "Ann, Sam and Bo".
const names = (list) => {
  const l = (list || []).filter(Boolean);
  return l.length <= 1 ? (l[0] || '') : `${l.slice(0, -1).join(', ')} and ${l[l.length - 1]}`;
};
const value = (text) => (text ? h('span', { class: 'st-value wsw-value' }, text) : null);
const row = (id, o) => setRow({ ...o, control: value(o.value), attrs: { 'data-wsw': id } });

// ── your household's admin, and whoever manages Logos ──────────────────────────────────────────────────────────────
// Two roles (docs/roles.md; auth/rbac.py is_admin): whoever manages Logos (the admin role: dashboard_api.py _admin_names) has
// every capability for every household; a household admin (households.py admins_of) has the "household" ones for their own
// household only. A line's scope comes from the registry (visibility_api.py gather: admin_can[].scope).
function adminGroups(d) {
  const admins = (d.admins || []).filter((n) => n !== d.me.display_name);
  const logosWho = d.you_manage
    ? (admins.length ? `You and ${names(admins)} manage Logos` : 'You manage Logos')
    : `${names(d.admins) || 'Whoever manages Logos'} ${(d.admins || []).length > 1 ? 'manage' : 'manages'} Logos`;
  const hhAdmins = (d.household_admins || []).filter((n) => n !== d.me.display_name);
  const hhWho = d.you_household_admin
    ? (hhAdmins.length ? `You and ${names(hhAdmins)} are your household’s admins` : 'You are your household’s admin')
    : hhAdmins.length ? `${names(hhAdmins)} ${hhAdmins.length > 1 ? 'are your household’s admins' : 'is your household’s admin'}` : '';
  // No household admin of its own: whoever manages Logos is its admin.
  const hhNote = hhWho ? `${hhWho}. ${logosWho} and can see this too.`
    : `Whoever manages Logos is your household’s admin: ${d.you_manage ? 'you' : names(d.admins) || 'ask in your household'}.`;
  const advisorOn = !!(d.advisor && d.advisor.on);
  const can = (d.admin_can || []).filter((r) => r.when !== 'advisor' || advisorOn);
  const line = (r) => row(`admin-${r.id}`, { title: r.title, short: r.short, more: r.more || null });
  const household = can.filter((r) => r.scope !== 'logos');
  const logos = can.filter((r) => r.scope === 'logos');
  return [
    group('Your household’s admin can see', { cls: 'wsw-admin-can wsw-household-admin-can',
      note: hhNote }, ...household.map(line)),
    logos.length ? group('Only whoever manages Logos can see', { cls: 'wsw-admin-can wsw-logos-admin-can', note: `${logosWho}.` }, ...logos.map(line)) : null,
    group('…and neither can', { cls: 'wsw-admin-cannot' },
      ...(d.admin_cannot || []).map((r) => row(`admin-not-${r.id}`, { title: r.title, short: r.short, more: r.more || null }))),
  ].filter(Boolean);
}

// ── the people of your household ───────────────────────────────────────────────────────────────────────────────────
function peopleGroup(d) {
  const hh = d.household || {};
  const others = hh.others || [];
  const them = others.length ? names(others) : 'the others in your household';
  const cal = d.calendar || null;
  const rows = [];
  // Your own calendar: everyone in your household sees it and changes it — the Calendar screen's editor key
  // (calendar_host.py:627-644, the loop at 638-640; dashboard_api.py:2462-2486), their phones (a read-write link,
  // calendar_host.py:132-137) and Home (reader key, 609-624). Only within the household (may_see, 318-326).
  if (!cal || cal.has !== false) {
    rows.push(row('people-calendar', { title: 'Your own calendar', short: `${them} can see it in full and change it`,
      more: 'On the Calendar screen, on Home and on their phones. Nobody outside your household sees it, not even busy times.' }));
  }
  // Your further calendars (event types): only those you share each one with (shared_with: see and change; seen_by: see
  // only) — calendar_host.py:419-450 extra_calendars / shared_extras; never linked into anyone else's phone (234-241);
  // only you rename them or change who has access (home.py:417-418).
  const mine = (cal && cal.mine) || [];
  if (mine.length) {
    for (const t of mine) {
      rows.push(row('people-type', { title: t.name, short: t.shared_with.length ? `Shared with ${names(t.shared_with)}` : 'Only you',
        more: t.shared_with.length ? 'They see it and change its events. Only you rename it or change who has access.' : 'One of your own calendars, shared with nobody.' }));
    }
  } else {
    rows.push(row('people-types', { title: 'Calendars you add', short: 'Only the people you share each one with',
      more: 'A calendar you add on the Calendar screen is yours alone until you share it, and then only with the people you pick.' }));
  }
  // Household and Other: every member's keys and agents (calendar_host.py:351-355, 469-471, 616, 637). Changing an
  // event someone else added needs their OK for an agent (calendar_service.py:238-246, 1143-1160).
  rows.push(row('people-household', { title: 'Household and Other calendars', short: 'Everyone in your household sees and changes them' }));
  // Lists: personal lists are an agent with exactly one owner, never the household agent (house_host.py:126-133);
  // never posted in a chat that is not that person's own (fast_home_api.py:1173-1175); at the speaker only when the
  // voice is recognised for certain (quick_lists.py:23-27). Shared lists: the household.
  rows.push(row('people-lists', { title: 'Lists', short: 'Shared lists: everyone; your own lists: you and your agent',
    more: 'At the house speaker your own lists are used only when it is sure the voice is yours.' }));
  // The speaker: each exchange (the words heard and the full answer, with your name when your voice is recognised) is
  // posted in the answering agent's main room (infra/agent-plugins/logos-speaker-chat/__init__.py:1-19); Home's room
  // has everyone in the household (household_agents.py:55-57); a personal agent's room only its person (people.py:182-183).
  rows.push(row('people-speaker', { title: 'What you ask Home at the speaker', short: 'Your words and its answer go in Home’s chat, which they read',
    more: 'With your name when your voice is recognised. What you ask your own agent there goes in your own chat with it.' }));
  // Chats with an agent you share: a web chat is only the person who had it (dashboard_api.py:69-92), and only they can
  // stop a reply in it (http_api.py _handle_chat_cancel: the run's starter, and may_use); its scheduled
  // jobs and shared room: its Matrix room has everyone it serves (household_agents.py:55-57).
  const shared = (d.agents || []).filter((a) => a.shared_with === null || (a.shared_with || []).length);
  rows.push(row('people-chats', { title: 'Your chats with a shared agent', short: 'Only you see your conversations',
    value: shared.length ? names(shared.map((a) => a.display_name)) : null,
    more: 'Everyone who uses the agent sees its shared room and its scheduled messages.' }));
  // Your name: the people of your household get it for their screens (people_api.py handle_names: your household's
  // people only, everyone when there are no households; username and name, nothing else). The People screen, with
  // the agents each person uses, is your household's admin and whoever manages Logos (rbac.py ADMIN "people_view";
  // the admin line above).
  rows.push(row('people-name', { title: 'Your name', short: 'Your household sees it, to add you to a group chat',
    more: 'Your name and sign-in name only. Which agents you use is on the People screen, which only your household’s admin and whoever manages Logos open.' }));
  // Voice print: the people of your household (and its household admins, whoever manages Logos) see its name and state;
  // nobody in another household does (voice_id.py _people_seen, handle_people; the numbers: voice_tuning only).
  const v = d.voice;
  rows.push(row('people-voice', { title: 'Your voice print', short: 'Your household sees whether it is learning or on',
    value: v ? (!v.enrolled ? 'None' : v.state === 'active' ? 'On' : 'Learning') : null,
    more: 'Its name and state only: no numbers, no recordings. People in other households do not see it; whoever manages Logos does.' }));
  // Energy budget: the Calendar shows only your own (home.py:485-495); adding to your calendar shows the adder which
  // of your rules it breaks, by name (calendar_service.py:1921-1956, 968-992).
  rows.push(row('people-energy', { title: 'Your energy budget', short: 'Only you see it; someone adding to your calendar sees a rule it breaks',
    more: 'For example “4 this week, budget 3”, when what they add goes over it.' }));
  // Presence: no route shows it (presence.py:1-21, used for the speaker and timers only).
  rows.push(row('people-presence', { title: 'Whether you are home', short: 'Not shown to anyone; used for the speaker and timers' }));
  const note = !hh.walls ? 'Everyone with an account here counts as your household.'
    : others.length ? `Your household${hh.name ? `, ${hh.name}` : ''}: you and ${names(others)}.` : 'Nobody else is in your household yet.';
  return group('People in your household', { cls: 'wsw-people', note }, ...rows);
}

// ── agents ─────────────────────────────────────────────────────────────────────────────────────────────────────────
function agentsGroup(d) {
  const own = (d.agents || []).find((a) => a.own);
  const mail = d.email || null;
  const rows = [];
  // Your own agent: your calendar, your further calendars, Household and Other in full; the other household people's
  // own calendars read only (calendar_host.py:469-493); your email, read only, drafts only where you allow
  // (mail_host.py:55-57, mail_connect.py:15-17, mail_service.py:13-14 never sends); your own lists (house_host.py:126-133).
  rows.push(row('agents-own', { title: own ? own.display_name : 'Your own agent', short: 'Your email, calendars, own lists and its notes',
    value: !mail ? null : mail.mailboxes ? (mail.mailboxes > 1 ? `${mail.mailboxes} mailboxes` : 'Email connected') : 'No email',
    more: 'It reads your email but never sends any; it saves drafts only in a mailbox where you switched that on. It sees your calendar and the household’s and can change them, and the other household people’s own calendars, read only.' }));
  // Home (the household agent): busy times only of your own calendar (calendar_service.py:1224-1226, all-day and free
  // events dropped 1236-1244), never your further calendars; it can count your energy budget (outings, rest days,
  // free evenings — _seen_people 1857-1862, energy 2003-2051, titles only to your own agent 2052-2056). Never email
  // (mail_host.py:50-64, mail_service.py:831-834).
  rows.push(row('agents-home', { title: 'Home, the household agent', short: 'Busy times on your calendar, never your email',
    more: 'It also gets your energy budget’s counts (outings this week, rest days, free evenings) without event names. It sees the Household and Other calendars in full.' }));
  // Agents of people in your household (wanted by the household admin, 4 Dec): your own calendar read in full —
  // calendar_host.py:464 _calendars_for, the loop at 490-493 (each other person of the same household, may_see 318-326:
  // the same household only, so agents in other households get nothing, not even busy times); titles, places, notes
  // (calendar_service.py:1188-1199); never changed (1108-1113: they ask your agent through the noticeboard). Your further
  // calendars only if you shared them "and their agent" (calendar_host.py:479-486, 437-442).
  rows.push(row('agents-others', { title: 'Agents of people in your household', short: 'Read your own calendar in full; to change it they ask yours',
    more: 'Agents of people in your household can read your own calendar in full (to tell when you’re free); to change it they ask your agent. Agents in other households see nothing of it. Your further private calendars only if you share them. Titles, places and notes included. Never your email.' }));
  return group('Agents', { cls: 'wsw-agents' }, ...rows);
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
  // where switched on (mail_connect.py:15-17; mail_service.py:535-536, 327-351); never sent (no SMTP, no Mail.Send, 311-313).
  rows.push(row('out-mail', { title: 'Email', short: 'Read from your provider; nothing is ever sent',
    more: 'Drafts are saved in your mailbox only where you allowed it.' }));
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
    more: ['Each line is checked against Logos itself, and the page uses your own setup: your agents, calendars and email.',
      'Short version: your chats, notes and email are yours and your agent’s; your own calendar is shared with your household.'] }));
  const box = slot(loading('rows', 6));
  body.replaceChildren(blocks(...top.nodes, ...box.nodes));
  getJSON(PATH).then((d) => {
    if (!alive) return;
    box.fill(...adminGroups(d), peopleGroup(d), agentsGroup(d), leavesGroup(d), machineGroup());
  }).catch(() => {
    if (alive) box.fill(emptyState({ icon: 'lock', heading: 'This could not be loaded just now', text: 'Try again in a moment.' }));
  });
  return () => { alive = false; };
}

// For Permissions and Your account: a row that opens this page.
export const whoSeesWhatLink = () => openRow({ title: 'Who can see what', short: 'What others can see about you', href: '#/settings/privacy', cls: 'wsw-link' });
