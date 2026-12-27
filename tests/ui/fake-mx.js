// F36 harness: a DM with Gary's agent and the Household Group (Gary, Béla, the household agent).
const ME = '@gary:test', BELA = '@bela:test', HH = '@household-agent:test', GA = '@gary-agent:test';
let n = 0; const handlers = new Map();
class Ev {
  constructor(room, type, content, sender, ago = 0) { this.room = room; this.t = type; this.c = content; this.s = sender; this.id = `$e${++n}`; this.ts = Date.now() - ago * 60000 + n; this.red = false; }
  getId() { return this.id; } getType() { return this.t; } getContent() { return this.c; } getWireContent() { return this.c; }
  getSender() { return this.s; } getTs() { return this.ts; } isRedacted() { return !!this.redacted; } isEncrypted() { return false; }
  isDecryptionFailure() { return false; } getRoomId() { return this.room; } getSenderKey() { return 'own'; }
}
// The household agent renamed (checks/household_agent_name.mjs): the cookie fake_hh_name, as the rename sets its Matrix name.
const HH_NAME = decodeURIComponent((document.cookie.match(/(?:^|;\s*)fake_hh_name=([^;]+)/) || [])[1] || '') || 'Household agent';
const NAMES = { [ME]: 'Gary', [BELA]: 'Béla', [HH]: HH_NAME, [GA]: 'Gary agent' };
// Power levels (group Remove, 4 Dec): localStorage 'fake.pl' = {"<room id>": {"users": {...}, "kick": 50}} before the page
// draws; by default the Household Group was made by the household agent (100) and you are a moderator there (50).
// Members' powerLevel is worked out as the library does (users, else users_default).
const PL = { '!group:test': { users: { '@household-agent:test': 100, '@gary:test': 50 }, users_default: 0, kick: 50 } };
const CREATOR = { '!group:test': '@household-agent:test' };
try { Object.assign(PL, JSON.parse(localStorage.getItem('fake.pl') || '{}')); } catch (e) {}
// Who made a room and its version (household group levels, 4 Dec): localStorage 'fake.create' = {"<room id>": {"sender":
// "@gary:test", "room_version": "12"}}. Version 12: the creator outranks everyone and is not in "users".
// Whether a group's agents follow it (org.logos.agents_follow, group-follow.js): localStorage 'fake.follow' = {"<room id>": true}.
const FOLLOW_TYPE = 'org.logos.agents_follow';
const FOLLOW = {};
try { Object.assign(FOLLOW, JSON.parse(localStorage.getItem('fake.follow') || '{}')); } catch (e) {}
const CREATE = {};
try { Object.assign(CREATE, JSON.parse(localStorage.getItem('fake.create') || '{}')); } catch (e) {}
for (const [id, c] of Object.entries(CREATE)) if (c.sender) CREATOR[id] = c.sender;
// Who is in a room, replaced (household chat members, 17 Dec): localStorage 'fake.members' = {"<room id>": [{"id", "name",
// "membership", "sender", "was"}]}; "sender" and "was" are what the member event says (who made it, the membership before).
const MEMBERS = {};
try { Object.assign(MEMBERS, JSON.parse(localStorage.getItem('fake.members') || '{}')); } catch (e) {}
function mkRoom(id, name, members, events, mine = 'join', nameless = false) {
  const pl = () => PL[id] || { users: { [members[0]]: 100 } };
  const given = MEMBERS[id];
  if (given) { members = given.map((g) => g.id); for (const g of given) NAMES[g.id] = g.name || NAMES[g.id] || g.id.slice(1, g.id.indexOf(':')); }
  const mems = members.map((u) => ({ userId: u, name: NAMES[u], membership: given ? given.find((g) => g.id === u).membership : 'join', roomId: id,
    events: { member: given ? { getSender: () => given.find((g) => g.id === u).sender || '', getPrevContent: () => ({ membership: given.find((g) => g.id === u).was || '' }) } : null },
    get powerLevel() { const p = pl(); if ((CREATE[id] || {}).room_version === '12' && CREATOR[id] === u) return Infinity;
      return Number((p.users || {})[u] ?? p.users_default ?? 0); } }));
  const state = { getStateEvents: (type) => (type === 'm.room.power_levels' ? { getContent: () => pl() }
    : type === FOLLOW_TYPE ? (FOLLOW[id] === undefined ? null : { getContent: () => ({ follow: FOLLOW[id] }) })
    : type === 'm.room.name' ? (nameless && !room.named ? null : { getContent: () => ({ name: room.name }) })
    : type === 'm.room.create' ? { getSender: () => CREATOR[id] || members[0], getContent: () => ({ room_version: (CREATE[id] || {}).room_version || '10' }) } : null) };
  const room = { roomId: id, name, currentState: state, loadMembersIfNeeded: async () => {},
    // An invitation sent from this page shows in the room as the server's sync would show it.
    addInvite: (u) => { const m = mems.find((x) => x.userId === u); if (m) m.membership = 'invite'; else mems.push({ userId: u, name: NAMES[u] || u.slice(1, u.indexOf(':')), membership: 'invite', roomId: id, powerLevel: 0, events: { member: null } }); }, hasEncryptionStateEvent: () => true, getMyMembership: () => mine, getMember: (u) => mems.find((m) => m.userId === u) || null, getMembers: () => mems,
    getJoinedMemberCount: () => mems.length, getLastActiveTimestamp: () => Date.now(), getLiveTimeline: () => ({ getEvents: () => events }),
    findEventById: (x) => events.find((e) => e.id === x), getEventReadUpTo: () => (id === D && window.__mx && window.__mx.readTo !== undefined ? window.__mx.readTo : id === D && events.length ? events[events.length - 1].id : null), getThreads: () => [], getTypingMembers: () => [], events,
    // The room's account data (the conversations' seen marks, 9 Dec), kept over a reload as the chat server keeps it.
    getAccountData: (type) => { const v = accountData()[`${id}|${type}`]; return v ? { getType: () => type, getContent: () => v } : undefined; } };
  return room;
}
const accountData = () => { try { return JSON.parse(localStorage.getItem('fake.accountData') || '{}'); } catch (e) { return {}; } };
const G = '!group:test', D = '!dm:test';
const gev = [
  new Ev(G, 'm.room.message', { msgtype: 'm.text', body: 'Hermes — changes-daily' }, HH, 30),
  new Ev(G, 'm.room.message', { msgtype: 'm.text', body: '**What changed this week**\n' + Array.from({ length: 16 }, (_, i) => `- **Item ${i + 1}:** something that changed in the agents or the home servers this week.`).join('\n') }, HH, 29),
  new Ev(G, 'm.room.message', { msgtype: 'm.text', body: 'Shall we do pasta tonight?' }, BELA, 10),
  new Ev(G, 'm.room.message', { msgtype: 'm.text', body: 'And buy bread on the way' }, BELA, 9),
  new Ev(G, 'm.room.message', { msgtype: 'm.text', body: 'Yes!' }, ME, 8),
  new Ev(G, 'm.room.message', { msgtype: 'm.text', body: 'Reminder: the green bin goes out tonight, and the recycling too.' }, HH, 3),
];
const dev = [new Ev(D, 'm.room.message', { msgtype: 'm.text', body: 'hi' }, ME, 5), new Ev(D, 'm.room.message', { msgtype: 'm.text', body: 'Your dentist moved to Thursday at 10:30; I updated the calendar.' }, GA, 4)];
// A chip already in the DM when the page is drawn (checks/panel_chip.mjs): localStorage 'fake.chip' = a panel id; it is 30 seconds old.
try { const c = localStorage.getItem('fake.chip'); if (c) dev.push(new Ev(D, 'm.room.message', { msgtype: 'm.notice', body: 'Comparison: Older', 'org.logos.panel': { id: c, kind: 'compare', v: 1 } }, GA, 0.5)); } catch (e) {}
dev.push(new Ev(D, 'm.reaction', { 'm.relates_to': { rel_type: 'm.annotation', event_id: dev[0].id, key: '✅' } }, GA, 3));
// localStorage 'fake.hhInvite' = '1': you are invited to the household's chat instead of in it.
const rooms = [mkRoom(D, '', [ME, GA], dev), mkRoom(G, 'Household Group', [ME, BELA, HH], gev, localStorage.getItem('fake.hhInvite') === '1' ? 'invite' : 'join'), mkRoom('!inv:test', 'Holiday planning', [BELA, HH], [], 'invite')];
// A second, ordinary group (checks/household_chat.mjs): localStorage 'fake.crew' = '1'.
if (localStorage.getItem('fake.crew') === '1') rooms.push(mkRoom('!crew:test', 'Holiday crew', [ME, BELA, HH], [new Ev('!crew:test', 'm.room.message', { msgtype: 'm.text', body: 'Who has the tent?' }, BELA, 20)]));
// Invitations from agents (13 Dec, checks/agent_invites.mjs): localStorage 'fake.agentInvites' = '1' adds Gary's own agent's
// chat with him (its home room, unnamed) and an unnamed chat the household agent invited him to.
if (localStorage.getItem('fake.agentInvites') === '1') {
  for (const [id, by] of [['!own:test', GA], ['!hhdm:test', HH]]) {
    const r = mkRoom(id, by.slice(1, by.indexOf(':')), [by, ME], [], 'invite', true);      // no name of its own: the library's own is the account's
    const me = r.getMember(ME); me.membership = 'invite'; me.events = { member: { getSender: () => by } };
    rooms.push(r);
  }
}
// The household agent's own chat with Gary (13 Dec, checks/agents_rail.mjs): localStorage 'fake.hhDm' = '1', its one message old, so
// the Agents section's fixed order (the API's) differs from an order by recency.
if (localStorage.getItem('fake.hhDm') === '1') rooms.push(mkRoom('!hhown:test', '', [ME, HH], [new Ev('!hhown:test', 'm.room.message', { msgtype: 'm.text', body: 'Morning summary is ready.' }, HH, 60 * 24 * 3)]));
const emit = (name, ...a) => (handlers.get(name) || []).forEach((f) => f(...a));
window.__mx = { sent: [], stateFails: localStorage.getItem('fake.stateFails') === '1' };
window.__mx.emit = emit;                  // checks send the library's other events by name (chat_keeps_bubbles: a local echo, a decrypted message)
// Tests may add more group chats before the page draws: localStorage 'fake.groups' = N.
try { const k = Number(localStorage.getItem('fake.groups') || 0); for (let i = 0; i < k; i++) { const id = `!g${i}:test`; rooms.push(mkRoom(id, `Group ${i + 1}${i % 3 === 0 ? ' trip' : ''}`, [ME, BELA, HH], [new Ev(id, 'm.room.message', { msgtype: 'm.text', body: `Plan number ${i + 1}` }, BELA, 60 + i)])); } } catch (e) {}
// Empties a room (an agent's chat with nothing said yet): checks/agent_rows_state.mjs.
window.__mx.clear = (roomId) => { client.getRoom(roomId).events.length = 0; };
// window.__mx.readTo = an event id or null: the DM's read marker stays there (and moves with a read receipt) instead of following the newest message.
window.__mx.addEvent = (roomId, content, sender, ago = 0) => { const r = client.getRoom(roomId); const ev = new Ev(roomId, 'm.room.message', content, sender || GA, ago); r.events.push(ev); emit('Room.timeline', ev, r); return ev.id; };
// The chip an agent's logos-panel plugin leaves for a panel (13 Dec, checks/panel_chip.mjs): a notice with org.logos.panel.
// `ago` in minutes; `sender` defaults to the agent (anyone else's chip must be ignored).
window.__mx.addChip = (roomId, f, sender, ago = 0) => window.__mx.addEvent(roomId, { msgtype: 'm.notice', body: `Comparison: ${f.title || 'Kettles'}`, 'org.logos.panel': { id: f.id, kind: f.kind || 'compare', v: f.v || 1 } }, sender, ago);
// An edit of an earlier message (Matrix m.replace), as an agent that writes its answer into the chat as it comes sends
// one every second or two (docs/streaming.md, checks/stream_answer.mjs): the whole text so far, "* " before the fallback.
// "extra": fields beside the words, in the edit and in its new content (the web confirmation's "done", checks/web_confirm.mjs).
window.__mx.editEvent = (roomId, id, body, sender, extra = {}) => { const r = client.getRoom(roomId); const ev = new Ev(roomId, 'm.room.message', { msgtype: 'm.text', body: `* ${body}`, ...extra,
  'm.new_content': { msgtype: 'm.text', body, ...extra }, 'm.relates_to': { rel_type: 'm.replace', event_id: id } }, sender || GA); r.events.push(ev); emit('Room.timeline', ev, r); return ev.id; };
// The agent says it is working (typing), or stops: what keeps "is thinking" on the page between its messages.
window.__mx.typing = (roomId, on, sender) => emit('RoomMember.typing', {}, { roomId, userId: sender || GA, typing: !!on });
// A message of yours in a given send state (the library's local echo): 'sending', or 'sent' (the server has it, no echo yet).
// A conversation (thread) of its own: your first message, then the agent's reply in it.
window.__mx.addThread = (roomId, title, reply) => { const r = client.getRoom(roomId); const root = new Ev(roomId, 'm.room.message', { msgtype: 'm.text', body: title }, ME);
  const ev = new Ev(roomId, 'm.room.message', { msgtype: 'm.text', body: reply || 'Done.', 'm.relates_to': { rel_type: 'm.thread', event_id: root.id } }, GA); ev.threadRootId = root.id;
  r.events.push(root, ev); emit('Room.timeline', root, r); emit('Room.timeline', ev, r); return root.id; };
// A message the server has since redacted (opens_on_unread): the library's isRedacted() says so.
window.__mx.markRedacted = (roomId, id) => { const e = client.getRoom(roomId).findEventById(id); if (e) e.redacted = true; };
// One more reply in a conversation (conv_unread): from the agent, or from you (on another device, say).
window.__mx.addReply = (roomId, rootId, body, sender) => { const r = client.getRoom(roomId); const ev = new Ev(roomId, 'm.room.message', { msgtype: 'm.text', body, 'm.relates_to': { rel_type: 'm.thread', event_id: rootId } }, sender || GA);
  ev.threadRootId = rootId; r.events.push(ev); emit('Room.timeline', ev, r); return ev.id; };
// The seen marks changed on another device: the chat server sends the room's account data again.
window.__mx.seenElsewhere = (roomId, content) => { const all = accountData(); all[`${roomId}|logos.seen`] = content; localStorage.setItem('fake.accountData', JSON.stringify(all));
  const r = client.getRoom(roomId); emit('Room.accountData', r.getAccountData('logos.seen'), r); };
// A conversation whose first message is further back than the page holds (conv_titles_far): only its replies are in the
// room; the first message comes from the server when asked for by itself (fetchRoomEvent), after `wait` ms.
window.__mx.far = {};
window.__mx.addFarThread = (roomId, title, sender, wait = 0, replies = 2) => { const r = client.getRoom(roomId); const root = new Ev(roomId, 'm.room.message', { msgtype: 'm.text', body: title }, sender || ME, 60 * 24 * 5);
  window.__mx.far[root.id] = { root, wait, asked: 0 };
  for (let i = 0; i < replies; i++) { const ev = new Ev(roomId, 'm.room.message', { msgtype: 'm.text', body: `Reply ${i + 1} in ${title}`, 'm.relates_to': { rel_type: 'm.thread', event_id: root.id } }, i % 2 ? ME : GA); ev.threadRootId = root.id; r.events.push(ev); emit('Room.timeline', ev, r); }
  return root.id; };
// A conversation none of whose messages the page holds (convs_from_server): the server lists it (its first message, how
// many replies, when the last was) and gives its messages when it is opened.
window.__mx.listed = {};
window.__mx.addListedThread = (roomId, title, sender, replies = 2, daysAgo = 3) => { const root = new Ev(roomId, 'm.room.message', { msgtype: 'm.text', body: title }, sender || ME, 60 * 24 * daysAgo);
  const evs = []; for (let i = 0; i < replies; i++) { const ev = new Ev(roomId, 'm.room.message', { msgtype: 'm.text', body: `Old reply ${i + 1} in ${title}`, 'm.relates_to': { rel_type: 'm.thread', event_id: root.id } }, i % 2 ? ME : GA, 60 * 24 * daysAgo - 5 - i); ev.threadRootId = root.id; evs.push(ev); }
  window.__mx.listed[root.id] = { root, evs }; window.__mx.far[root.id] = { root, wait: 0, asked: 0 }; return root.id; };
// The library losing your newest message from the room (chat_sent_stays), and getting it back where it was.
window.__mx.dropLastMine = (roomId) => { const r = client.getRoom(roomId); const i = r.events.map((e) => e.s).lastIndexOf(ME); if (i < 0) return -1; window.__mx.dropped = [i, r.events.splice(i, 1)[0]]; return i; };
window.__mx.restoreMine = (roomId) => { const r = client.getRoom(roomId); const [i, ev] = window.__mx.dropped || []; if (!ev) return; r.events.splice(i, 0, ev); window.__mx.dropped = null; emit('Room.timeline', ev, r); };
window.__mx.addMine =(roomId, body, status) => { const r = client.getRoom(roomId); const ev = new Ev(roomId, 'm.room.message', { msgtype: 'm.text', body }, ME); ev.status = status || null; r.events.push(ev); emit('Room.timeline', ev, r); return ev.id; };
// Older history the server holds back until asked (notification_jump): localStorage 'fake.history' = N messages in the DM,
// 40+ days old, ids $old0 (oldest) … $old<N-1>; each scrollback(room, n) brings the next n (window.__mx.scrolled counts them).
const olderHeld = new Map();
try { const k = Number(localStorage.getItem('fake.history') || 0);
  if (k) olderHeld.set(D, Array.from({ length: k }, (_, i) => { const e = new Ev(D, 'm.room.message', { msgtype: 'm.text',
    body: i % 2 ? `Old question ${i}` : `Old answer ${i}: a reply from a while back, long enough to wrap onto a second line on a phone.` }, i % 2 ? ME : GA, 60 * 24 * 40 + (k - i)); e.id = `$old${i}`; return e; })); } catch (e) {}
async function scrollback(room, n = 30) {
  const sd = Number(localStorage.getItem('fake.scrollDelay') || 0); if (sd) await new Promise((r) => setTimeout(r, sd));      // opens_on_unread: slow scrollbacks
  const h = olderHeld.get(room.roomId); window.__mx.scrolled = (window.__mx.scrolled || 0) + 1;
  if (!h || !h.length) return room;
  await new Promise((r) => setTimeout(r, 30));
  room.events.unshift(...h.splice(Math.max(0, h.length - n)));
  return room;
}
// Agents' security identities (agent_identity): localStorage 'fake.identity' = {"<matrix id>": {"master": "<key>",
// "changed": true, "wasVerified": false}} before the page draws; window.__mx.identityChange(id, master, wasVerified)
// changes one later, as the library says (userTrustStatusChanged). Pins and withdrawals are counted in window.__mx.
const ids_ = {};
try { Object.assign(ids_, JSON.parse(localStorage.getItem('fake.identity') || '{}')); } catch (e) {}
const vstatus = (u) => { const x = ids_[u] || {}; return { needsUserApproval: !!x.changed && !x.wasVerified,
  isCrossSigningVerified: () => !!x.verified, wasCrossSigningVerified: () => !!x.wasVerified && !x.verified }; };
const fakeCrypto = { getOwnDeviceKeys: async () => ({ curve25519: 'own' }), getUserDeviceInfo: async () => new Map(),
  getUserVerificationStatus: async (u) => vstatus(u),
  getUserCrossSigningKeys: async (u) => (ids_[u] ? { master_key: { keys: { [`ed25519:${ids_[u].master}`]: ids_[u].master } } } : null),
  pinCurrentUserIdentity: async (u) => { (window.__mx.pinned ||= []).push(u); if (ids_[u]) ids_[u].changed = false; },
  withdrawVerificationRequirement: async (u) => { (window.__mx.withdrawn ||= []).push(u); if (ids_[u]) { ids_[u].wasVerified = false; } } };
window.__mx_ids = ids_;
const client = {
  getUserId: () => ME, getRooms: () => rooms, getRoom: (id) => rooms.find((r) => r.roomId === id) || null,
  getCrypto: () => fakeCrypto,
  downloadKeysForUsers: async (ids) => ({ master_keys: Object.fromEntries(ids.filter((u) => ids_[u]).map((u) => [u, { keys: { [`ed25519:${ids_[u].master}`]: ids_[u].master } }])) }),
  on: (name, f) => handlers.set(name, [...(handlers.get(name) || []), f]), off: () => {},
  setRoomAccountData: async (roomId, type, content) => { const all = accountData(); all[`${roomId}|${type}`] = JSON.parse(JSON.stringify(content));
    localStorage.setItem('fake.accountData', JSON.stringify(all)); (window.__mx.accountSaved ||= []).push([roomId, type, all[`${roomId}|${type}`]]); return {}; },
  sendReadReceipt: async (ev) => { (window.__mx.receipts ||= []).push(ev.getId()); if (window.__mx.readTo !== undefined) window.__mx.readTo = ev.getId(); }, scrollback, sendTyping: async () => {},
  sendMessage: async (roomId, a, b) => { const r = client.getRoom(roomId); const content = b || a; window.__mx.sent.push([roomId, content]);
    (window.__mx.sentIn ||= []).push(b ? a : null);          // and the thread each went to (null: the main conversation)
    const ev = new Ev(roomId, 'm.room.message', content, ME); r.events.push(ev);
    // window.__mx.offline: the send fails and stays in the chat as "not sent" (as matrix-js-sdk's local echo does)
    if (window.__mx.offline) { ev.status = 'not_sent'; emit('Room.timeline', ev, r); throw new Error('fetch failed: Failed to fetch'); }
    emit('Room.timeline', ev, r); return { event_id: ev.id }; },
  resendEvent: async (ev) => { (window.__mx.resent ||= []).push(ev.c.body); if (window.__mx.offline) throw new Error('still offline'); ev.status = null; return {}; },
  cancelPendingEvent: (ev) => { for (const r of rooms) { const i = r.events.indexOf(ev); if (i >= 0) r.events.splice(i, 1); } (window.__mx.cancelled ||= []).push(ev.c.body); },
  createRoom: async (o) => { window.__mx.created = o; const id = '!new:test'; rooms.push(mkRoom(id, o.name, [ME, ...o.invite], [])); return { room_id: id }; },
  joinRoom: async (id) => { (window.__mx.joined ||= []).push(id); return {}; },
  leave: async (id) => { (window.__mx.left ||= []).push(id); return {}; },
  invite: async (id, u) => { (window.__mx.invited ||= []).push([id, u]); client.getRoom(id)?.addInvite?.(u); return {}; },
  // Remove: the member leaves the room (as the server's kick does); window.__mx.kickFails: the server says no.
  kick: async (id, u, reason) => { if (window.__mx.kickFails) { const e = new Error('You do not have permission'); e.errcode = 'M_FORBIDDEN'; e.httpStatus = 403; throw e; }
    (window.__mx.kicked ||= []).push([id, u]); (window.__mx.kickReasons ||= []).push(reason); const m = client.getRoom(id)?.getMember(u); if (m) m.membership = 'leave'; return {}; },
  // The room's levels changed (household group levels): kept as the room's new state; window.__mx.stateFails: the server says no.
  sendStateEvent: async (id, type, content, key) => { window.__mx.stateTries = (window.__mx.stateTries || 0) + 1; if (window.__mx.stateFails) { const e = new Error('You do not have permission'); e.errcode = 'M_FORBIDDEN'; e.httpStatus = 403; throw e; }
    (window.__mx.state ||= []).push([id, type, JSON.parse(JSON.stringify(content)), key]); if (type === 'm.room.power_levels') PL[id] = JSON.parse(JSON.stringify(content));
    if (type === FOLLOW_TYPE) { FOLLOW[id] = content.follow === true; const r = client.getRoom(id); const ev = new Ev(id, FOLLOW_TYPE, { follow: content.follow === true }, ME); r.events.push(ev); emit('Room.timeline', ev, r); }
    if (type === 'm.room.name') { const r0 = client.getRoom(id); if (r0) { r0.name = content.name; r0.named = true; } }
    return { event_id: '$state' }; },
  mxcUrlToHttp: (mxc) => (window.__mx.blobs || {})[mxc] || null,
  getAccessToken: () => 'tok',
  fetchRoomEvent: async (roomId, id) => { const f = window.__mx.far[id]; if (!f) throw new Error('M_NOT_FOUND'); f.asked += 1;
    if (f.wait) await new Promise((ok) => setTimeout(ok, f.wait)); if (f.gone) throw new Error('M_NOT_FOUND'); return f.root; },
  getEventMapper: () => (raw) => raw?.__ev || raw,
  createThreadListMessagesRequest: async (roomId) => { const d = Number(localStorage.getItem('fake.listDelay') || 0); if (d) await new Promise((ok) => setTimeout(ok, d)); window.__mx.listAsked = (window.__mx.listAsked || 0) + 1; if (window.__mx.noThreadList) throw new Error('M_UNRECOGNIZED');
    return { chunk: Object.values(window.__mx.listed).filter((t) => t.root.room === roomId).map((t) => ({ event_id: t.root.id, origin_server_ts: t.root.ts, __ev: t.root,
      unsigned: { 'm.relations': { 'm.thread': { count: t.evs.length, latest_event: { origin_server_ts: Math.max(t.root.ts, ...t.evs.map((e) => e.ts)),
        sender: [t.root, ...t.evs].sort((a, b) => b.ts - a.ts)[0].s } } } } })) }; },
  relations: async (roomId, id) => ({ events: [...((window.__mx.listed[id] || {}).evs || [])].reverse() }),
  uploadContent: async (blob, opts) => { const id = `mxc://test/up${Object.keys(window.__mx.blobs ||= {}).length}`; window.__mx.blobs[id] = URL.createObjectURL(blob); (window.__mx.uploads ||= []).push({ id, opts, size: blob.size }); return { content_uri: id }; },
  setPusher: async (p) => { (window.__mx.pushers ||= []).push(p); return {}; },
  // A reaction appears in the chat as it does from the server; a take-back is accepted but, as on Gary's phone
  // (23 Nov, an encrypted room), the reaction is never marked redacted: the page must drop it itself.
  sendEvent: async (roomId, type, content) => { const r = client.getRoom(roomId); const ev = new Ev(roomId, type, content, ME); r.events.push(ev);
    (window.__mx.events ||= []).push([type, content]); emit('Room.timeline', ev, r); return { event_id: ev.id }; },
  redactEvent: async (roomId, id) => { (window.__mx.redacted ||= []).push(id); return {}; },
};
// The sync, as the library runs it, with mx.js's real watchdog on it (kick, restart, pushed; 1 Dec). It says
// SYNCING every 10 s while well. window.__mx.stall('soft'): the poll hangs until the library is asked to retry (a kick);
// stall('dead'): every poll hangs, also a retried one, until a fresh loop is started (a restart); stall('quiet'): the
// loop asks no more, with nothing to cut or retry (mx.js's idle watcher, 9 Dec). Meanwhile window.__mx.serverSend()
// keeps a message on the "server"; it reaches the chat once the sync works again.
// As the library's loop, this one always has a poll out while it works, asked through mx.js's own fetchFn (which is
// how mx.js knows of it: a loop with no poll out for some seconds is taken for one that stopped asking, and replaced).
// The poll stays in this page: it hangs until it is answered here (every 10 s while well) or cut by a kick.
import { watch as realWatch, pushed as realPushed, kick as realKick, fetchFn as realFetchFn } from '/ui/mx.js?real';
let syncMode = 'ok';
const held = [];
Object.assign(window.__mx, { retries: 0, restarts: 0 });
const deliver = (roomId, content, sender) => window.__mx.addEvent(roomId, content, sender);
const FAKE_POLL = '/_matrix/client/v3/sync?fake=1&timeout=86400000&since=fake';   // a poll that goes on (has `since`), never timed out here
const pageFetch = window.fetch.bind(window);
let answer = null, out = false;
window.fetch = (url, o = {}) => (String(url) !== FAKE_POLL ? pageFetch(url, o) : new Promise((res, rej) => {
  // Out of reach (a check took the browser offline, or lets nothing through): no answer, as for a real poll; else
  // reach.js hears "the server answered" every 10 s from a poll that never left the page (9 Dec: out_of_reach's and
  // screen_notices' line never came up). So each answer first looks at the server, as reach.js does.
  answer = () => pageFetch('/sw.js', { method: 'HEAD', cache: 'no-store' }).then(
    () => res(new Response('{}', { headers: { 'Content-Type': 'application/json' } })), () => rej(new TypeError('Failed to fetch')));
  if (o.signal) o.signal.addEventListener('abort', () => rej(new DOMException('The poll was cut', 'AbortError')), { once: true });
}));
function poll() {
  if (out || syncMode === 'quiet') return;
  out = true;
  realFetchFn(FAKE_POLL).then(() => { out = false; if (syncMode === 'ok') { emit('sync', 'SYNCING', 'SYNCING'); poll(); } }, () => { out = false; });
}
function recovered() { syncMode = 'ok'; while (held.length) deliver(...held.shift()); emit('sync', 'SYNCING', 'RECONNECTING'); poll(); }
class FakeSync {
  constructor() { this.running = false; }
  stop() { this.running = false; }
  async doSync() { this.running = true; window.__mx.restarts += 1; recovered(); }
}
Object.assign(client, { clientRunning: true, clientOpts: {}, buildSyncApiOptions: () => ({}), syncApi: Object.assign(new FakeSync(), { running: true }),
  retryImmediately: () => { window.__mx.retries += 1; if (syncMode === 'soft') recovered(); else poll(); return true; } });
// Someone else turned "agents follow" on or off (the library's state event, in the timeline).
window.__mx.setFollow = (roomId, on, sender, ago = 0) => { FOLLOW[roomId] = !!on; const r = client.getRoom(roomId); const ev = new Ev(roomId, FOLLOW_TYPE, { follow: !!on }, sender || BELA, ago); r.events.push(ev); emit('Room.timeline', ev, r); return ev.id; };
window.__mx.stall = (mode) => { syncMode = mode || 'soft'; if (syncMode === 'quiet' && out && answer) answer(); };
window.__mx.identityChange = (u, master, wasVerified = false) => { ids_[u] = { master, changed: true, wasVerified }; emit('userTrustStatusChanged', u, vstatus(u)); };
window.__mx.serverSend = (roomId, body, sender) => { const c = [roomId, { msgtype: 'm.text', body }, sender || GA]; if (syncMode === 'ok') deliver(...c); else held.push(c); };
setInterval(() => { if (syncMode === 'ok' && out && answer) answer(); }, 10000);
poll();
realWatch(client, { ClientEvent: { Sync: 'sync' }, RoomEvent: { Timeline: 'Room.timeline' } });
export const pushed = realPushed; export const kick = realKick;
export { latestText } from '/ui/mx.js?real';
// One window runs the chat (chat_one_window): another window having it shows the bar; Use here is counted.
export const elsewhere = () => !!window.__mx.elsewhere;
export const useHere = async () => { window.__mx.usedHere = (window.__mx.usedHere || 0) + 1; };
window.__mx.goElsewhere = () => { window.__mx.elsewhere = true; window.dispatchEvent(new CustomEvent('logos:chat-elsewhere')); };
export const ready = async () => (window.__mx.elsewhere ? null : client);
export const elsewhereWords = () => ({ app: 'Chat is open in the Logos app', tab: 'Chat is open in another browser tab' }[window.__mx.holder] || 'Chat is open in another window');
window.__mx.holderIs = (k) => { window.__mx.holder = k; window.dispatchEvent(new CustomEvent('logos:chat-holder')); };
// A device not connected to the chats yet (checks/onboarding.mjs): localStorage fake.mxNew = '1' before the page loads.
const fresh = { saved: localStorage.getItem('fake.mxNew') !== '1', verified: localStorage.getItem('fake.mxNew') !== '1' };
// A brand-new chat account, with no encryption identity yet (checks/chat_first_setup.mjs): localStorage fake.mxNoIdentity
// = '1'. setUp makes it (window.__mx.setUps: the passwords it was given; window.__mx.setUpFail: an error it throws once).
// The real logic is checked on its own there (mx.js setUpIdentity against a fake crypto API).
fresh.identity = localStorage.getItem('fake.mxNoIdentity') !== '1';
if (!fresh.identity) fresh.verified = false;
export const hasIdentity = async () => fresh.identity;
// A set-up that made the identity here but never stored it under a recovery key (chat_needs_https.mjs): localStorage
// fake.mxKeyMissing = '1'. setUp finishes it. secure() and its words are the real ones (window.isSecureContext).
fresh.keyMissing = localStorage.getItem('fake.mxKeyMissing') === '1';
export const keyMissing = async () => fresh.keyMissing;
export { secure, NEEDS_HTTPS, openHttps } from '/ui/mx.js?real';
export const setUp = async (password) => { (window.__mx.setUps ||= []).push(password);
  if (window.__mx.setUpFail) { const e = window.__mx.setUpFail; window.__mx.setUpFail = null; throw e; }
  fresh.identity = true; fresh.verified = true; fresh.keyMissing = false;
  return { privateKey: new Uint8Array(32).fill(7), encoded: 'EsTc F1rs tK3y 0001 xR8v Nq4s Hj6t Yb2c Fg5w Zp7k Mn1d Qq2w' }; };
export const saved = () => fresh.saved;
// The chat library starting late (checks/opens_on_unread.mjs): localStorage 'fake.getDelay' = ms before get() gives the client.
export const get = async () => { const d = Number(localStorage.getItem('fake.getDelay') || 0); if (d) await new Promise((ok) => setTimeout(ok, d)); return client; };
export const warm = () => {}; export const screenDrawn = () => {};
export const fromCopy = () => false; export const caughtUp = async () => true;      // mx-store.js: never from a kept copy here
export const bind = () => {}; export const isVerified = async () => fresh.verified;
export const connect = async (u, pw) => { (window.__mx.connects ||= []).push(pw); fresh.saved = true; }; export const unlock = async () => { fresh.verified = true; return { verified: true }; }; const DAY = 86400000;
export const devices = async () => [
  { id: 'A', name: 'Logos (Chrome on Android)', here: true, verified: true, lastSeen: Date.now() },
  { id: 'B', name: 'Element X', verified: true, lastSeen: Date.now() - 1.5 * 3600000 },
  { id: 'C', name: 'Logos (Chrome on Windows)', verified: true, lastSeen: Date.now() - 1 * DAY },
  { id: 'D', name: 'Logos (Chrome on Android)', verified: true, lastSeen: Date.now() - 1.7 * DAY },
  { id: 'E', name: 'Element Classic Android', verified: true, lastSeen: Date.now() - 4 * DAY },
  { id: 'F', name: 'Logos agent', verified: false, lastSeen: Date.now() - 5 * DAY }];
export const signOut = async (id, pw) => { (window.__mx.signedOut ||= []).push([id, pw]); }; export const disconnect = async () => {}; export const forget = async () => { window.__mx.forgot = true; try { sessionStorage.setItem('mx-forgot', '1'); } catch (e) {} };
export const rest = () => { window.__mx.rested = true; try { sessionStorage.setItem('mx-rested', '1'); } catch (e) {} };
// A new recovery key (4 Dec): window.__mx.recovery.state is what this browser can do (mx.recoveryCheck's answer),
// .fail an error for useRecoveryKey to throw; .used what was put in place. The real logic is checked on its own
// (checks/recovery_key.mjs runs mx.js's rotateRecoveryKey against a fake crypto API).
window.__mx.recovery = { state: { ok: true, backup: 'here' }, fail: null, used: null, made: 0 };
export class RecoveryKeyError extends Error { constructor(code, message) { super(message); this.code = code; } }
export const recoveryKeyState = async () => window.__mx.recovery.state;
export const newRecoveryKey = async () => { const r = window.__mx.recovery; r.made += 1;
  return { privateKey: new Uint8Array(32).fill(r.made), encoded: `EsTc 7Q2b Wd9P kL3m ${String(r.made).padStart(4, '0')} xR8v Nq4s Hj6t Yb2c Fg5w Zp7k Mn1d` }; };
export const useRecoveryKey = async (key, opts = {}) => { const r = window.__mx.recovery; if (r.fail) throw r.fail;
  r.used = { encoded: key.encoded, freshBackup: !!opts.freshBackup }; return { backup: opts.freshBackup ? 'new' : 'kept' }; };
export const sdk = () => import('/ui/vendor/matrix/matrix.js');
