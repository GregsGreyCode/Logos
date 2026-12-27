// Chat as your Matrix room (story M2): the conversation is your encrypted Element room with the agent,
// read and written by this browser as one of your Matrix devices (mx.js, story M1). The same messages
// appear here and in Element X, live. Under each of the agent's replies, "Thinking" folds out its
// reasoning and tool calls (from the agent's own record, /api/v2/agents/<name>/steps).
// Old web conversations stay readable for 30 days under Archive (21 Nov).
// M3: each further conversation is a thread in the room. "New conversation" posts a notice as its title
// (agents ignore notices) and the first message inside the thread, so the agent answers there, as its own
// conversation. Its title is that first message; threads quiet for 30 days leave the list (21 Nov).
// On a phone the conversations are chips above the chat (K2 chosen).
import { chatDrafts } from './mail-outbox.js';
import { reveal, h, api, compareSix, offerSections, getJSON, markdown, when, listWhen, none, loading, focusIfKeyboard, icon, ICONS, holdReload, messageKey, enterSends, ask, aiNow, testingWords, clockTime } from './util.js';
import * as mx from './mx.js';
import * as identity from './agent-identity.js';
import { clearRoom, viewingRoom } from './push.js';
import { voiceNote, imageThumb, fileCard, prepareFile, sendPrepared, fileSize } from './media.js';
import { stepsView, jumpEvent } from './chat.js';
import { visit, keepHint, validConv } from './chat-open.js';
import { takeAskFull, takeDraft, handedTo } from './home.js';
import { createRecorder, voiceBar, isParked, throwParked } from './voice.js';
import * as notices from './notices.js';
import { agentBar, mark, viewPill, groupPill } from './agents-void.js';
import { getPref } from './prefs.js';
import * as rail from './rail.js';
import { chatAsPage } from './appearance.js';
import { keepDraft } from './drafts.js';
import { peek, keep, forget } from './cache.js';
import { muteButton, closeMuteMenu, openMuteMenu, muteOf } from './chat-mute.js';
import { echoWords, applyFixes, fixableWords, openFix } from './chat-fix.js';
import { dropZone, takeFiles, filesOf, filesWaiting } from './file-drop.js';
import { KIND_ICON } from './panel-compare.js';
import { FOLLOW_TYPE, followRow, changeLine } from './group-follow.js';
import { tip } from './setting.js';

const ARCHIVE_DAYS = 30;
// Where each conversation was left, for this page's life (9 Dec: opened the first time, a conversation shows its end;
// going back and forth between conversations, each is where it was). Not kept once something new was said in it.
const leftAt = new Map();
const LEFT_KEEP = 30 * 60000;
const PAGE_FOLD_AFTER = 6 * 3600000;       // a big answer folds once it is this old (and something was said after it)
const THREAD_DAYS = 30;
const JUMP_EVENTS = 600, JUMP_MS = 8000;      // how far back a notification's message is looked for
const TITLE_MARK = '💬 ';
// hermes opens a "Hermes — <job>" thread for a scheduled message (a briefing, the daily question).
// Those show by the job's plain name, and in the chat as the message itself (21 Nov).
const CRON_ROOT = /^Hermes\s+[—–-]\s+(\S+)\s*$/;
const JOB_TITLES = { 'morning-briefing': 'Morning briefing', 'morning-briefing-weekend': 'Morning briefing',
  'daily-question': 'Daily question', 'weekly-digest': 'Weekly digest', 'changes-daily': 'What changed',
  'changes-week': 'What changed this week', 'noticeboard-check': 'Waiting on you', 'noticeboard-urgent': 'Urgent' };
// The quoted line(s) a reply starts with ("> <Name> …" then a blank line: the Matrix reply fallback), left out
// when the message is shown: the quote is drawn from the message it answers instead.
export function stripReplyFallback(t) {
  const m = /^(?:> [^\n]*\n)+\n/.exec(t);
  return m ? t.slice(m[0].length) : t;
}

export const jobTitle = (job) => JOB_TITLES[job] || (job.charAt(0).toUpperCase() + job.slice(1)).replace(/[-_]+/g, ' ');
const cronJob = (ev) => (ev && ev.getType && ev.getType() === 'm.room.message' && CRON_ROOT.exec(String(ev.getContent()?.body || ''))?.[1]) || null;
const titleOf = (ev) => (ev && ev.isDecryptionFailure && ev.isDecryptionFailure()
  ? 'Locked conversation'
  : cronJob(ev) ? jobTitle(cronJob(ev))
    : String(ev?.getContent()?.body || 'Conversation').replace(/^💬\s*/, '').slice(0, 80));

export function pickRoom(c, agentId) {
  const rooms = c.getRooms().filter((r) => r.getMyMembership() === 'join'
    && ['join', 'invite'].includes(r.getMember(agentId)?.membership));
  // The direct room with the agent first (two members), else the busiest room it shares with you.
  rooms.sort((a, b) => (a.getJoinedMemberCount() === 2 ? 0 : 1) - (b.getJoinedMemberCount() === 2 ? 0 : 1)
    || b.getLastActiveTimestamp() - a.getLastActiveTimestamp());
  return rooms[0] || null;
}

// The household agent whose chat (its home room) this is, with the household's name: the room is listed, titled and
// treated as that household's fixed chat, whatever the room itself is still called (docs/matrix-chat.md, "The
// household's chat"). null for any other room.
export function householdChatOf(agents, roomId) {
  return (agents || []).find((a) => a.household && a.household_name && a.home_room && a.home_room === roomId) || null;
}
// What a room is called here: the household's name for its chat, else its own name.
export function roomTitle(agents, room, fallback = 'Group') {
  return householdChatOf(agents, room?.roomId)?.household_name || room?.name || fallback;
}

// F36 (22 Nov): a group is a Matrix room you share with at least one agent and someone else
// (the household's chat among them). Each opens like an agent's chat, at #/chat/<agent>/group/<room id>.
export function groupsOf(c, agents) {
  const ids = new Set(agents.map((a) => a.matrix_id).filter(Boolean));
  const me = c.getUserId();
  const out = [];
  for (const room of c.getRooms()) {
    if (room.getMyMembership() !== 'join') continue;
    const members = room.getMembers().filter((mb) => ['join', 'invite'].includes(mb.membership));
    const bots = members.filter((mb) => ids.has(mb.userId));
    const people = members.filter((mb) => !ids.has(mb.userId) && mb.userId !== me);
    if (!bots.length || !people.length) continue;
    const home = householdChatOf(agents, room.roomId);
    const agent = home || agents.find((a) => a.matrix_id === bots[0].userId);
    out.push({ room, agent, household: !!home, name: roomTitle(agents, room), link: groupLink(agent, room.roomId),
      people: people.map((mb) => mb.name), agents: bots.map((mb) => mb.userId) });
  }
  // The household's chat first, the rest by latest activity.
  return out.sort((a, b) => (b.household ? 1 : 0) - (a.household ? 1 : 0) || b.room.getLastActiveTimestamp() - a.room.getLastActiveTimestamp());
}
// Removing someone from a group (4 Dec): Matrix lets you only with the room's "kick" power, and only someone below
// you. The library works out each member's level (room creators included); the room's own rules say what kick takes.
export function powerOf(room, userId) {
  const mb = room?.getMember?.(userId);
  if (mb && typeof mb.powerLevel === 'number') return mb.powerLevel;
  const pl = room?.currentState?.getStateEvents?.('m.room.power_levels', '')?.getContent?.() || {};
  return Number((pl.users || {})[userId] ?? pl.users_default ?? 0);
}
export function mayRemove(room, me, userId) {
  if (!room || !userId || userId === me) return false;
  const pl = room.currentState?.getStateEvents?.('m.room.power_levels', '')?.getContent?.() || {};
  const mine = powerOf(room, me);
  return mine >= Number(pl.kick ?? 50) && powerOf(room, userId) < mine;
}
// The household's group as Logos wants it (4 Dec, gateway/household_room_power.py): its household admins at 50, the
// rules asking no more than that to remove or invite, and more for the rest. The household agent does it where it can;
// a group a person made (room version 12: its creator outranks everyone, the agent has 0) is done from here, with the
// login of whoever opens it and has the power: its creator, or someone at the level that changes the room's levels.
const CREATORS_UNLISTED = new Set(['12']);
const numOr = (v, d) => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? d : Number(v));
// What this person may do to the room's levels: null (nothing), else {top, creators} (top: their level, creators: ids
// never touched).
export function levelsPower(room, me) {
  const create = room?.currentState?.getStateEvents?.('m.room.create', '');
  const cc = create?.getContent?.() || {};
  const creators = new Set([create?.getSender?.(), ...(Array.isArray(cc.additional_creators) ? cc.additional_creators : [])].filter(Boolean));
  if (CREATORS_UNLISTED.has(String(cc.room_version || '1')) && creators.has(me)) return { top: Infinity, creators };
  const pl = room?.currentState?.getStateEvents?.('m.room.power_levels', '')?.getContent?.() || {};
  const mine = numOr((pl.users || {})[me], numOr(pl.users_default, 0));
  const need = numOr((pl.events || {})['m.room.power_levels'], numOr(pl.state_default, 50));
  return mine >= need ? { top: mine, creators } : null;
}
// As household_room_power.plan: the new content (or null when all is right), who was raised to 50, who went back,
// and which rules changed. Never lowers anyone above 50, never touches the creators, the agent or yourself.
export function levelsPlan(content, want, power, keep) {
  const R = want.rules || {};
  const lvl = numOr(R.admin_level, 50), D = R.defaults || {};
  if (!(power && power.top > lvl)) return null;
  const top = Math.min(power.top, 100);
  const keepers = new Set([...(power.creators || []), ...(keep || [])]);
  const wanted = want.users || {};
  const users = { ...(content.users || {}) };
  const dflt = numOr(content.users_default, 0);
  const added = Object.keys(wanted).filter((u) => !keepers.has(u) && numOr(users[u], dflt) < lvl).sort();
  const removed = Object.keys(users).filter((u) => !keepers.has(u) && !(u in wanted) && numOr(users[u], dflt) === lvl).sort();
  for (const u of added) users[u] = lvl;
  for (const u of removed) delete users[u];
  const rules = {};
  for (const [k, at] of Object.entries(R.at_most || {})) if (numOr(content[k], numOr(D[k], 50)) > at) rules[k] = at;
  for (const k of R.kept_above || []) if (numOr(content[k], numOr(D[k], 50)) <= lvl) rules[k] = top;
  const next = { ...content, ...rules };
  if (R.events === 'raised') {
    const ev = { ...(content.events || {}) };
    const at = R.events_at || {};          // events a household admin may send (agents follow this group): at that level, never raised
    const raised = Object.keys(ev).filter((e) => !(e in at) && numOr(ev[e], 0) > 0 && numOr(ev[e], 0) <= lvl);
    for (const e of raised) { ev[e] = top; rules[`events.${e}`] = top; }
    const lowered = Object.keys(at).filter((e) => numOr(ev[e], Infinity) !== at[e]);
    for (const e of lowered) { ev[e] = at[e]; rules[`events.${e}`] = at[e]; }
    if (raised.length || lowered.length) next.events = ev;
  }
  if (added.length || removed.length) next.users = users;
  if (!added.length && !removed.length && !Object.keys(rules).length) return null;
  return { content: next, added, removed, rules };
}
// The household's chat is a fixed thing: named as the household, its members the household's people and its agent.
// Done here only where the household agent has not the power (a room a person made); where it has, the gateway does it.
// What this person may do in the room: null (nothing), else what they have the power for.
const topOf = (room, id) => {
  const create = room?.currentState?.getStateEvents?.('m.room.create', '');
  const cc = create?.getContent?.() || {};
  const creators = new Set([create?.getSender?.(), ...(Array.isArray(cc.additional_creators) ? cc.additional_creators : [])].filter(Boolean));
  return CREATORS_UNLISTED.has(String(cc.room_version || '1')) && creators.has(id) ? Infinity : powerOf(room, id);
};
const R_ADMIN = 50;
export function chatPower(room, me) {
  const pl = room?.currentState?.getStateEvents?.('m.room.power_levels', '')?.getContent?.() || {};
  const top = topOf(room, me);
  const may = { invite: top >= numOr(pl.invite, 0), kick: top >= numOr(pl.kick, 50),
    name: top >= numOr((pl.events || {})['m.room.name'], numOr(pl.state_default, 50)) };
  return top >= numOr(R_ADMIN, 50) && (may.invite || may.kick || may.name) ? { top, ...may } : null;       // level 0 may invite in a room, but is not who keeps it
}
// As household_room_power.members_plan: who to invite and who to take out. ``current``: [{userId, membership, sender, was}].
export function membersPlan(current, want, agentId, complete = true) {
  const agent = String(agentId || '').toLowerCase();
  const wanted = new Map((want || []).filter((w) => w && String(w).toLowerCase() !== agent).map((w) => [String(w).toLowerCase(), w]));
  if (!wanted.size) return { invite: [], kick: [] };
  const now = new Map(current.map((m) => [String(m.userId).toLowerCase(), m]));
  const invite = [];
  for (const [low, id] of [...wanted].sort()) {
    const m = now.get(low);
    if (!m) invite.push(id);
    else if (m.membership === 'leave' && (String(m.sender || '').toLowerCase() !== low || m.was === 'join')) invite.push(id);
  }
  let kick = [];
  if (complete) kick = current.filter((m) => ['join', 'invite'].includes(m.membership) && String(m.userId).toLowerCase() !== agent
    && !wanted.has(String(m.userId).toLowerCase())).map((m) => m.userId).sort();
  if (kick.length) {
    const stay = current.some((m) => ['join', 'invite'].includes(m.membership) && wanted.has(String(m.userId).toLowerCase()));
    if (!stay && !invite.length) kick = [];
  }
  return { invite, kick };
}
const chatTried = new Set();
async function syncHouseholdChat(c, room, hhAgent, got) {
  try {
    const me = c.getUserId(), want = got.want || {};
    const may = chatPower(room, me);
    if (!may || topOf(room, got.agent_id || hhAgent.matrix_id) > 50) return;       // nobody here has the power, or the agent has it: the gateway does it
    try { await room.loadMembersIfNeeded?.(); } catch (e) { return; }
    const current = room.getMembers().map((mb) => ({ userId: mb.userId, membership: mb.membership, sender: mb.events?.member?.getSender?.() || '',
      was: mb.events?.member?.getPrevContent?.()?.membership || '' }));
    const plan = Array.isArray(want.members) ? membersPlan(current, want.members, got.agent_id, want.complete === true) : { invite: [], kick: [] };
    const invite = may.invite ? plan.invite : [];
    const kick = may.kick ? plan.kick.filter((id) => id !== me && (may.top === Infinity || powerOf(room, id) < may.top)) : [];
    const name = typeof want.name === 'string' && want.name && may.name
      && (room.currentState?.getStateEvents?.('m.room.name', '')?.getContent?.()?.name ?? '') !== want.name ? want.name : '';
    if (!invite.length && !kick.length && !name) return;
    const key = `${room.roomId}|${JSON.stringify({ invite, kick, name })}`;
    let tried = [];
    try { tried = JSON.parse(sessionStorage.getItem('logos.chat.tried') || '[]'); } catch (e) { /* none */ }
    if (chatTried.has(key) || tried.includes(key)) return;
    chatTried.add(key);
    try { sessionStorage.setItem('logos.chat.tried', JSON.stringify([...tried, key].slice(-20))); } catch (e) { /* private mode */ }
    const done = { invited: [], removed: [], renamed: false };
    for (const id of kick) {
      try { await c.kick(room.roomId, id, 'Not in this household'); done.removed.push(id); } catch (err) { console.warn('Household chat: could not take someone out', err?.errcode || err?.httpStatus); }
    }
    for (const id of invite) {
      try { await c.invite(room.roomId, id); done.invited.push(id); } catch (err) { console.warn('Household chat: could not invite someone', err?.errcode || err?.httpStatus); }
    }
    if (name) {
      try { await c.sendStateEvent(room.roomId, 'm.room.name', { name }, ''); done.renamed = true; } catch (err) { console.warn('Household chat: could not rename', err?.errcode || err?.httpStatus); }
    }
    if (done.invited.length || done.removed.length || done.renamed) {
      api(`/api/v2/households/${encodeURIComponent(hhAgent.household_id)}/room-levels/applied`, { method: 'POST', body: done }).catch(() => {});
    }
  } catch (e) { /* quiet: the next time it is opened */ }
}
const levelsTried = new Set();                 // once per change: a refusal is not tried again (this session)
// Opening a household's group: bring its levels to what Logos wants, quietly, if this person can and something differs.
// Never in a room that is not a household's group (its household agent's home room). Returns a line to show, or ''.
export async function syncHouseholdLevels(c, room, agents) {
  const me = c.getUserId();
  const hhAgent = (agents || []).find((a) => a.household && a.household_id && a.home_room && a.home_room === room?.roomId);
  if (!hhAgent) return '';
  const power = levelsPower(room, me);
  const mayChat = chatPower(room, me);
  if (!power && !mayChat) return '';
  const got = await getJSON(`/api/v2/households/${encodeURIComponent(hhAgent.household_id)}/room-levels`).catch(() => null);
  if (!got || got.room_id !== room.roomId || !got.want) return '';
  if (householdChatOf(agents, room.roomId)) await syncHouseholdChat(c, room, hhAgent, got);       // only where the panel treats it as the household's chat
  if (!power) return '';
  const content = room.currentState.getStateEvents('m.room.power_levels', '')?.getContent?.() || {};
  const plan = levelsPlan(content, got.want, power, [got.agent_id, hhAgent.matrix_id, me]);
  if (!plan) return '';
  const key = `${room.roomId}|${JSON.stringify(plan.content)}`;
  let tried = [];
  try { tried = JSON.parse(sessionStorage.getItem('logos.levels.tried') || '[]'); } catch (e) { /* none */ }
  if (levelsTried.has(key) || tried.includes(key)) return '';
  levelsTried.add(key);
  try { sessionStorage.setItem('logos.levels.tried', JSON.stringify([...tried, key].slice(-20))); } catch (e) { /* private mode */ }
  try {
    await c.sendStateEvent(room.roomId, 'm.room.power_levels', plan.content, '');
  } catch (err) {
    console.warn('Household chat levels not changed: the server said no', err?.errcode || err?.httpStatus || err?.message);
    return '';
  }
  api(`/api/v2/households/${encodeURIComponent(hhAgent.household_id)}/room-levels/applied`,
    { method: 'POST', body: { set: plan.added, unset: plan.removed, rules: plan.rules } }).catch(() => {});
  return '';
}

// An agent this room is set up for (its home room, or it made the room, as the household agent made the household's
// group): its reminders and the household's messages go there, so it is taken out only with a clear yes.
export function roomNeeds(room, agents, userId) {
  const a = agents.find((x) => x.matrix_id === userId);
  if (!a) return null;
  const creator = room?.currentState?.getStateEvents?.('m.room.create', '')?.getSender?.();
  return a.home_room === room?.roomId || creator === userId ? a : null;
}

// An answer still being written, cut back to where it reads well: the first rows of a table show as lines of | bars |
// until its |---| row has come, and a row half written as a short one, so those last lines wait for the next words.
// Not inside a code block, and never the whole of what there is. (An open code block needs nothing: markdown() shows
// it as code to the end, and hermes closes it in what it sends.)
export function settled(text) {
  const lines = String(text).split('\n');
  let i = lines.length;
  while (i > 0 && /^\s*\|/.test(lines[i - 1])) i -= 1;
  if (i === lines.length || (lines.slice(0, i).join('\n').match(/```/g) || []).length % 2) return text;
  const tail = lines.slice(i), row = /^\s*\|.*\|\s*$/;
  const table = tail.length >= 2 && row.test(tail[0]) && row.test(tail[1]) && /^[\s|:-]+$/.test(tail[1]);
  const keep = table ? lines.length - (row.test(tail[tail.length - 1]) ? 0 : 1) : i;
  const out = lines.slice(0, keep).join('\n');
  return out.trim() ? out : text;
}

// An answer shown a little at a time between two of the agent's edits (the smooth reveal, docs/streaming.md): the first
// `n` characters of what it has written, cut back to where it reads well. Back to the end of a word; a table row comes
// whole or not at all (half of one is a row with fewer cells); a list or heading mark waits for its first word; and
// on the last line a **bold**, `code`, ~~struck~~ or *slanted* run or a [link](…) still open waits until it has
// closed, so its marks never show as text and then turn into the look. Inside a code block only the word rule holds.
export function revealedTo(text, n) {
  text = String(text);
  if (n >= text.length) return text;
  let i = Math.max(0, Math.floor(n));
  while (i > 0 && !/\s/.test(text[i])) i -= 1;
  let out = text.slice(0, i);
  if ((out.match(/```/g) || []).length % 2) return out;
  const start = out.lastIndexOf('\n') + 1;
  let line = out.slice(start);
  if (/^\s*\|/.test(line) && text[i] !== '\n') line = '';
  else if (/^\s*([-*+]|\d+[.)]|#{1,6}|>)?\s*$/.test(line)) line = '';
  else {
    let cut = line.length;
    const open = (mark) => { const at = []; for (let k = line.indexOf(mark); k >= 0; k = line.indexOf(mark, k + mark.length)) at.push(k); if (at.length % 2) cut = Math.min(cut, at[at.length - 1]); };
    open('`'); open('**'); open('~~');
    // One * before a word (not of a **, not the mark of a list item): slanted words still open.
    const lone = [...line.matchAll(/(?<!\*)\*(?![*\s])/g)].map((m) => m.index).filter((k) => line.slice(0, k).trim());
    if (lone.length % 2) cut = Math.min(cut, lone[lone.length - 1]);
    const link = line.match(/!?\[[^\]]*(\]\([^)]*)?$/);
    if (link) cut = Math.min(cut, link.index);
    line = line.slice(0, cut);
  }
  out = (out.slice(0, start) + line).replace(/\s+$/, '');
  return out;
}

// The Agents screen's list (22 Nov): each agent's own chat and each group, newest first, with its
// last message and how many of the others' messages you have not read.
export function conversationsOf(c, agents) {
  const me = c.getUserId();
  const rows = [];
  const summary = (room, threads = false) => {
    // Unread: the others' messages after your read marker and after your own last message. The marker
    // is found in the whole timeline, where it usually sits on a reaction (the agent's ✅), not a
    // message; looked for among the messages only, it was never found and the count never cleared.
    const all = room.getLiveTimeline().getEvents();
    const readId = room.getEventReadUpTo?.(me);
    let seenUpTo = -1;
    all.forEach((e, i) => { if (e.getId() === readId || e.getSender() === me) seenUpTo = i; });
    const isMsg = (e) => e.getType() === 'm.room.message' && !e.isRedacted?.()
      && !(e.getContent()['m.relates_to']?.rel_type === 'm.replace') && e.getContent().msgtype !== 'm.notice'
      && !CRON_ROOT.test(String(e.getContent().body || ''));
    const msgs = all.map((e, i) => [e, i]).filter(([e]) => isMsg(e));
    const last = msgs.length ? msgs[msgs.length - 1][0] : null;
    // As it reads now: a message changed since (an agent's answer written as it comes starts as its first words).
    const now = last ? mx.latestText(all, last) : null;
    const unread = msgs.filter(([e, i]) => i > seenUpTo && e.getSender() !== me).length;
    const who = last ? (last.getSender() === me ? 'You' : room.getMember(last.getSender())?.name || '') : '';
    const text = last ? (last.isDecryptionFailure?.() ? 'Locked message' : String(now ?? last.getContent().body ?? '').replace(/\s+/g, ' ').replace(/[*_`#>]/g, '')) : '';
    return { ts: last ? last.getTs() : 0, text, who, unread, ...(threads ? inConversations(room, all, msgs.map(([e]) => e), last) : {}) };
  };
  // An agent's chat is several conversations (10 Dec: "the most recent message being shown on the agent page... should
  // it default to showing the most recent message of main only?"). The row keeps the newest message of them all, and
  // says which conversation it is in when that is not the main one (`conv`); `fresh`: some conversation holds something
  // you have not seen, by the same marks the chat's own dots go by ("logos.seen"); `open`: the newest such
  // conversation, where a tap on the row goes (none: the main one).
  const inConversations = (room, all, msgs, last) => {
    const keyOf = (e) => {
      const r = e.threadRootId;
      if (!r || r === e.getId()) return 'main';
      // A scheduled message nobody answered is shown in the main conversation, not as one of its own.
      if (cronJob(room.findEventById(r)) && msgs.filter((x) => x.threadRootId === r && x.getId() !== r).length <= 1) return 'main';
      return r;
    };
    const kept = peek(`chat.titles.${room.roomId}`)?.v || {};
    const title = (id) => { const ev = room.findEventById(id);
      return ev && !(ev.getType() === 'm.room.encrypted' && !ev.isDecryptionFailure?.()) ? titleOf(ev) : kept[id] || 'Conversation'; };
    const seen = room.getAccountData?.('logos.seen')?.getContent?.() || {};
    const lasts = new Map();
    for (const e of msgs) {
      const k = keyOf(e), l = lasts.get(k) || { other: 0, mine: 0 };
      if (e.getSender() === me) l.mine = Math.max(l.mine, e.getTs()); else l.other = Math.max(l.other, e.getTs());
      lasts.set(k, l);
    }
    const fresh = !seen.floor ? [] : [...lasts].filter(([k, l]) => l.other > Math.max(Number(seen.floor) || 0, Number(seen.at?.[k]) || 0, l.mine))
      .sort((x, y) => y[1].other - x[1].other).map(([k]) => k);
    const at = last ? keyOf(last) : 'main';
    return { conv: at === 'main' ? '' : title(at), fresh: fresh.length > 0, open: fresh.length && fresh[0] !== 'main' ? fresh[0] : null };
  };
  for (const a of agents.filter((x) => x.matrix_id)) {
    const room = pickRoom(c, a.matrix_id);
    if (room && room.getJoinedMemberCount() <= 2) {
      const sum = summary(room, true);
      // The row's address names no conversation: the chat chooses on opening (matrixChat, chooseOpening); a notification,
      // pressed, goes to its own thread (notify.js). The thread with the new reply shows its dot in the list under the agent.
      rows.push({ kind: 'agent', agent: a, name: a.display_name, link: `#/chat/${a.name}`, roomId: room.roomId, ...sum });
    }
  }
  for (const g of groupsOf(c, agents)) rows.push({ kind: 'group', agent: g.agent, household: g.household, name: g.name, link: g.link, roomId: g.room.roomId, members: g.room.getJoinedMemberCount?.() || 0, ...summary(g.room) });
  // A chat with a reply you have not seen comes first, the newest reply on top; then the rest by their last message
  // (23 Nov: "most recently responded to and not checked").
  for (const r of rows) r.fresh = !!(r.unread || r.fresh);
  return rows.sort((x, y) => (y.fresh - x.fresh) || y.ts - x.ts);
}
export const groupLink = (agent, roomId) => `#/chat/${agent.name}/group/${encodeURIComponent(roomId)}`;
const escapeHtml = (t) => String(t).replace(/[&<>"]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch]));

// Swipe right (starting in the left part of the screen) or pinch two fingers together: back.
// Touch only; a mouse never triggers it. Returns the function that removes the listeners.
export function backGestures(el, back) {
  if (!el) return () => {};
  let start = null, pinch = null;
  const dist = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
  const onStart = (e) => {
    if (e.touches.length === 2) { pinch = dist(e.touches); start = null; return; }
    const t = e.touches[0];
    start = e.touches.length === 1 && t.clientX < window.innerWidth * 0.4 && !e.target.closest('textarea, input, .mx-chips')
      ? { x: t.clientX, y: t.clientY } : null;
  };
  const onMove = (e) => {
    if (pinch && e.touches.length === 2 && dist(e.touches) < pinch * 0.6) { pinch = null; back(); return; }
    if (!start || e.touches.length !== 1) return;
    const dx = e.touches[0].clientX - start.x, dy = Math.abs(e.touches[0].clientY - start.y);
    if (dy > 40) { start = null; return; }
    if (dx > 0 && dy < dx / 2) { el.style.transition = 'none'; el.style.transform = `translateX(${dx * 0.8}px)`; el.style.opacity = String(1 - Math.min(dx / 400, 0.5)); }
    if (dx > 120 && dy < dx / 2) { start = null; back(); }
  };
  const settle = () => { el.style.transition = 'transform .2s ease, opacity .2s ease'; el.style.transform = ''; el.style.opacity = ''; };
  const onEnd = (e) => { if (e.touches.length < 2) pinch = null; if (!e.touches.length) { start = null; settle(); } };
  el.addEventListener('touchstart', onStart, { passive: true });
  el.addEventListener('touchmove', onMove, { passive: true });
  el.addEventListener('touchend', onEnd, { passive: true });
  return () => { el.removeEventListener('touchstart', onStart); el.removeEventListener('touchmove', onMove); el.removeEventListener('touchend', onEnd); };
}

// Swipe left on a chat: its list of chats (a group: who is in it) comes in from the right; swipe right on the list: away.
// From anywhere on the chat, as the very edge is the phone's own Back. Not over something that scrolls sideways itself, nor
// while words are selected. Returns the function that removes the listeners.
export function panelSwipe(el, { isOpen, open, close, can }) {
  let s = null;
  const sideways = (n) => { for (; n && n !== el; n = n.parentElement) if (n.scrollWidth > n.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(n).overflowX)) return true; return false; };
  const onStart = (e) => {
    const t = e.touches[0], onSide = !!e.target.closest('.side');
    const sel = window.getSelection?.();
    s = e.touches.length === 1 && can() && (onSide || e.target.closest('section.chat')) && !e.target.closest('textarea, input, .rec-bar')
      && !(sel && !sel.isCollapsed) && !sideways(e.target) ? { x: t.clientX, y: t.clientY, onSide } : null;
  };
  const onMove = (e) => {
    if (!s) return;
    if (e.touches.length !== 1) { s = null; return; }
    const dx = e.touches[0].clientX - s.x, dy = Math.abs(e.touches[0].clientY - s.y);
    if (dy > 40) { s = null; return; }
    if (Math.abs(dx) < 70 || dy > Math.abs(dx) / 2) return;
    const { onSide } = s; s = null;
    if (dx < 0 && !onSide && !isOpen()) open(); else if (dx > 0 && onSide && isOpen()) close();
  };
  const onEnd = () => { s = null; };
  const on = [['touchstart', onStart], ['touchmove', onMove], ['touchend', onEnd], ['touchcancel', onEnd]];
  for (const [n, f] of on) el.addEventListener(n, f, { passive: true });
  return () => { for (const [n, f] of on) el.removeEventListener(n, f); };
}

// A room's messages still on their way. The library keeps them apart only with pendingEventOrdering "detached"; with
// the default ("chronological", how mx.js makes the client) they are in the timeline and getPendingEvents throws (12 Dec:
// on a real server that error, every 10 s and inside Send's own error handling, left a failed send saying nothing).
export function pendingOf(room) {
  try { return room.getPendingEvents?.() || []; } catch (e) { return []; }
}

// ── the last chat shown, kept on this device (17 Dec) ───────────────────────────────────────────────────────────────
// The last LOG_ROWS rows of each of the last LOG_CHATS chats opened, as drawn (cache.js: this person's, cleared when
// they sign out). Pictures and voice held only in this page's memory (blob: addresses) are left out: gone with the page.
const LOG_ROWS = 40, LOG_CHATS = 8, LOG_BYTES = 200000;
const logKey = (agent, threadId, group) => `chatlog:${group ? `group:${group}` : `${agent.name}:${threadId || 'main'}`}`;
function lastLog(key) {
  const k = peek(key);
  return k && k.v && typeof k.v.html === 'string' && k.v.html ? k.v.html : null;
}
function keepLog(key, log) {
  const rows = [...log.children].filter((el) => !el.matches('.mx-older, .loading, .notice, .empty') && !el.querySelector('.loading')).slice(-LOG_ROWS);
  if (!rows.length) return;
  const box = document.createElement('div');
  for (const el of rows) box.append(el.cloneNode(true));
  for (const el of box.querySelectorAll('[src^="blob:"], [href^="blob:"], [poster^="blob:"]')) { el.removeAttribute('src'); el.removeAttribute('href'); el.removeAttribute('poster'); }
  for (const el of box.querySelectorAll('.flash, .jumped')) el.classList.remove('flash', 'jumped');
  const html = box.innerHTML;
  if (html.length > LOG_BYTES || html === lastLog(key)) return;
  keep(key, { html });
  const list = (peek('chatlog-list')?.v || []).filter((k) => k !== key);
  list.unshift(key);
  for (const old of list.splice(LOG_CHATS)) forget(old);
  keep('chatlog-list', list);
}

// How long the chat waits for the server's list of conversations before choosing from what it holds.
const OPEN_WAIT = 2500;

// The phone's row of conversations as it was last drawn for each agent (its markup and where its strip was scrolled to),
// for the next conversation of that agent to begin with (seedChips).
const chipsKept = new Map();
export function seedChips(row, kept, here) {
  if (!kept) return false;
  row.innerHTML = kept.html;                      // the row's own markup, as drawLists built it
  for (const a of row.querySelectorAll('a.mx-chip')) {
    const on = a.getAttribute('href') === here;
    a.classList.toggle('lit', on && !a.classList.contains('on'));                           // it lights up (app.css)
    a.classList.toggle('on', on); a.setAttribute('aria-selected', String(on));
    if (on) { a.classList.remove('unread'); a.querySelector('.conv-new')?.remove(); }      // it is being read now
  }
  const topics = row.querySelector('.mx-topics');
  if (topics) requestAnimationFrame(() => { topics.scrollLeft = kept.left; });               // once it is on the page
  return true;
}

export async function matrixChat(root, agent, agents, state, sideBits, threadId = null, groupId = null) {
  const go = sideBits.go || ((hash) => { location.hash = hash; });
  const inputId = 'chat-input';
  const group = groupId || null;
  if (group) threadId = null;               // a group is one conversation (hermes: one session per room)
  const isNew = threadId === 'new';
  let alive = true;
  const off = [];
  // Opening an agent's chat with no conversation named (no thread, no event in the address): it opens on the conversation
  // whose newest unread message is the latest, Main included, and on Main when nothing is unread (chooseOpening below).
  // Until that is chosen nothing of Main is drawn (`choosing`).
  const startHash = location.hash.split('?')[0];
  const parkAs = `${agent.name}|${group ? `g:${group}` : threadId ? `t:${threadId}` : 'main'}`;      // a recording left here, paused (voice.js)
  let choosing = !threadId && !group && !isNew && !isParked(parkAs) && !sideBits.settled && visit.agent !== agent.name && !jumpEvent() && !handedTo(agent.name) && !filesWaiting(agent.name);
  if (!choosing) visit.agent = agent.name;
  const onThisChat = () => location.hash.split('?')[0].split('/').slice(0, 3).join('/') === `#/chat/${agent.name}`;
  off.push(() => { if (!onThisChat() && visit.agent === agent.name) visit.agent = null; });
  // Whether the person has begun to read or type (anything touched, a key, a wheel turn), or the wait for the live room has run out
  // (OPEN_WAIT from the start, the library's own start and the scrollbacks included): from then on the chat is not moved, and
  // Main is drawn from its device copy (giveUp).
  let engaged = false, engagedNow = () => {}, giveUp = () => {};
  const engagedP = new Promise((ok) => { engagedNow = ok; });
  // A conversation gone to by the opening's own guess (chat.js: from what the device kept or an alert): looked for in the live room.
  const guessed = !!threadId && visit.guess === threadId;
  visit.guess = null;
  if (choosing || guessed) {
    const touch = () => { engaged = true; engagedNow(); giveUp(); };
    for (const n of ['pointerdown', 'touchstart', 'keydown', 'wheel', 'focusin']) { root.addEventListener(n, touch, { capture: true, passive: true }); off.push(() => root.removeEventListener(n, touch, { capture: true })); }
  }
  const log = h('div', { class: 'log', role: 'log', 'aria-live': 'polite' }, loading('bubbles', 6));
  const input = h('textarea', { id: inputId, rows: '1', placeholder: isNew ? 'Start a new chat: its first message is its title'
    : threadId ? 'Reply' : `Message ${agent.display_name}` });
  // The box grows with what is in it, up to about half the screen, so a long message or a voice
  // transcript can be read and scrolled before it is sent (21 Nov).
  const grow = () => {
    input.style.height = 'auto';
    const max = Math.round(window.innerHeight * (window.innerWidth < 600 ? 0.45 : 0.4));
    const hgt = Math.min(input.scrollHeight + 2, max);
    input.style.height = `${hgt}px`;
    input.style.overflowY = input.scrollHeight + 2 > max ? 'auto' : 'hidden';
    input.classList.toggle('tall', hgt > 60);
  };
  input.addEventListener('input', grow);
  const main = group ? groupLink(agent, group) : `#/chat/${agent.name}`;
  // In any conversation but the main one the agent's name stays on screen (an agent's request, 3 Dec: "they know which
  // agent they're talking to"): first in the way back on a wide screen, a small line over the title on a phone.
  const crumb = threadId ? h('a', { href: main, class: 'mx-crumb', 'aria-label': `Main conversation with ${agent.display_name}` },
    h('span', { class: 'mx-crumb-agent' }, agent.display_name), h('span', { class: 'mx-crumb-rest' }, ' · Main conversation ›')) : null;
  const threadAgent = threadId ? h('span', { class: 'mx-thread-agent' }, agent.display_name) : null;
  const convTitle = h('span', { class: 'mx-conv-title' }, isNew ? 'New chat' : '');
  const chipsRow = h('div', { class: 'mx-chips phone-only', role: 'tablist', 'aria-label': 'Chats' });
  // The row as it last was for this agent, shown at once with the chip of the conversation now opened lit: the row is
  // built again for every conversation, and stood empty until the room was read (drawLists), so it went and came back
  // on every change of conversation.
  const seeded = !group && seedChips(chipsRow, chipsKept.get(agent.name), isNew ? `${main}/thread/new` : threadId ? `${main}/thread/${encodeURIComponent(threadId)}` : main);
  if (seeded) chipsRow.querySelector('.mx-chip.panel')?.addEventListener('click', () => sideBits.convBtn?.click());
  // Send (23 Nov): the arrow when there is something to send; with nothing in the box and the agent working,
  // it is Stop (■), which asks the agent to stop; otherwise it rests. The microphone is a button of its own,
  // tap to start and tap to finish (voice.js), no longer a hold.
  const send = h('button', { type: 'submit', class: 'btn send-btn idle', 'aria-label': 'Send', title: 'Send', disabled: true },
    h('span', { class: 'btn-words' }, 'Send'), h('span', { class: 'send-ico' }, icon(ICONS.send)), h('span', { class: 'stop-ico' }, icon(ICONS.stop)));
  const note = h('p', { class: 'when mx-note', role: 'status' });
  // Sent before the chat is connected (18 Dec: while the chat drew from the device's copy and its library started, Send
  // did nothing useful). Each message waits here, in order, shown as waiting; it goes as soon as the chat is connected,
  // one after the other. Handed to the chat library it is its own from then on (its "sending…", its ! and retry), and it
  // leaves this list at that moment, so it is never sent twice. Kept with this person's copies (cache.js, sealed) until
  // then, so a page that starts over sends it after; never lost: if it cannot go, it says so and keeps the words.
  const queueKey = `chatqueue:${agent.name}:${group ? `g:${group}` : threadId ? `t:${threadId}` : 'main'}`;
  let queue = (peek(queueKey)?.v || []).filter((q) => q && typeof q.text === 'string' && q.text.trim()).map((q) => ({ text: q.text, spoken: q.spoken || null, at: q.at || Date.now(), failed: '' }));
  let live = false, flushing = false;
  const queueBox = h('div', { class: 'mx-queue', 'aria-label': 'Waiting to send', hidden: !queue.length });
  const saveQueue = () => { if (queue.length) keep(queueKey, queue.map(({ text, spoken, at }) => ({ text, spoken, at }))); else forget(queueKey); };
  function drawQueue() {
    queueBox.hidden = !queue.length;
    queueBox.replaceChildren(...queue.map((q) => h('div', { class: `msg user mx-queued${q.failed ? ' failed' : ''}` },
      h('div', { class: 'mx-queued-text' }, q.files ? `${q.files.length} ${q.files.length === 1 ? 'file' : 'files'}${q.text ? ` · ${q.text}` : ''}` : q.text),
      h('div', { class: 'mx-queued-state' }, q.failed
        ? [`Not sent: ${q.failed} `, h('button', { type: 'button', class: 'linkish mx-queued-again', onclick: () => { for (const x of queue) x.failed = ''; drawQueue(); flushQueue(); } }, 'Send again'),
          ' · ', h('button', { type: 'button', class: 'linkish mx-queued-back', onclick: () => toBox(q) }, 'Back to the box')]
        : 'Waiting to send…'))));
  }
  // A message that cannot go: its words back in the box (after anything typed there), out of the list.
  function toBox(q) {
    queue = queue.filter((x) => x !== q); saveQueue(); drawQueue();
    if (q.files) { files = [...q.files, ...files].slice(0, MAX_FILES); drawPending(); }
    if (q.text) { input.value = input.value.trim() ? `${q.text}\n\n${input.value}` : q.text; grow(); }
    syncSend(); draft.save(); input.focus();
  }
  function enqueue(item) {
    queue.push({ ...item, at: Date.now(), failed: '' });
    saveQueue(); drawQueue();
  }
  function failQueue(why) { for (const q of queue) q.failed = why; drawQueue(); }
  // In order, one at a time. Stops at the first that could not be handed over (it waits, with Send again).
  async function flushQueue() {
    if (flushing || !live) return;
    flushing = true;
    try {
      while (alive && queue.length && !queue[0].failed) {
        const q = queue[0];
        if (!room) { failQueue(`no chat with ${agent.display_name} yet.`); break; }
        queue.shift(); saveQueue(); drawQueue();             // handed over: from here the library's, never sent again from here
        if (q.files) await sendFiles(q.text, q.files);
        else await sendText(q.text, q.spoken, true);
      }
    } finally { flushing = false; }
  }
  off.push(holdReload(() => queue.length > 0));
  drawQueue();
  // E3 step 2 (4 Dec): a reply this agent saved in your Drafts, waiting for you: "Open draft" (mail-outbox.js).
  const draftsLine = group ? null : chatDrafts(agent.name);
  const thinkingMore = h('span', { class: 'mx-thinking-more' });
  // Settings > Debug details (10 Dec): a second line here while the agent works, and one under each finished answer.
  const debugLine = h('span', { class: 'mx-debug' });
  const debugOn = () => !group && !!getPref('debug', false);
  const thinkingRow = h('div', { class: 'mx-thinking', hidden: true },
    // One sentence that wraps as text (23 Nov: as three flex items it split into columns on a phone).
    // The agent's own mark, pulsing in step with its mark in the header (28 Nov).
    h('span', { class: 'mx-thinking-mark', 'aria-hidden': 'true' }, mark(agent, { size: 'tiny' })),
    h('span', { class: 'mx-thinking-text' }, `${agent.display_name} is thinking`, h('span', { class: 'dots', 'aria-hidden': 'true' }, '…'), ' ', thinkingMore, debugLine));
  // The line goes as soon as the answer's first words are on the page (an answer written as it comes, docs/streaming.md:
  // "is thinking" under words appearing was wrong), and comes back if nothing more is written for WRITING_MS while the
  // agent still works (it went to look something up). Only the line: the agent still counts as working (Stop, the pulse).
  const WRITING_MS = 4000;
  let writingAt = 0, writingId = null, writingTimer = null, unsettled = false;
  const isWriting = () => Date.now() - writingAt < WRITING_MS;
  function syncWriting() {
    const on = !thinkingRow.hidden && isWriting() && !!latestShown && latestShown.getId() === writingId;
    thinkingRow.classList.toggle('writing', on);
    clearTimeout(writingTimer);
    // When the writing stops: drawn once more, so the line is right and the answer is shown whole (settled()).
    if (isWriting() && (on || unsettled)) writingTimer = setTimeout(() => { unsettled = false; if (alive) draw(false); }, WRITING_MS - (Date.now() - writingAt) + 30);
  }
  // ── the smooth reveal (10 Dec, docs/streaming.md) ───────────────────────────────────────────
  // The agent's edits come about every 1.5 s and the model writes fast, so each one added a block of a hundred words or
  // more at once. Here the new words of an edit are shown a few at a time instead, at a pace that has them all on the
  // page by the time the next edit is expected: the time between the last edits, measured (FLOW_GAP before there is
  // one). Whatever is still to show when an edit arrives is paced with the new words, so the page is never more than
  // one edit behind; when the agent stops (it is no longer typing) what is left comes within FLOW_END. Only the message
  // being written is drawn again, at most once per FLOW_TICK and only when a whole word more can be shown. Not with
  // Settings › Animations off, not in a tab that is not on screen, and never for an
  // answer that arrives whole or is read back from the room's past. While a finger or the mouse is down on the
  // message, words in it are selected or its row of reactions is open, the steps wait (the next edit still draws it,
  // as before), so a tap, a selection and Reply / Copy act on what is shown.
  const FLOW_TICK = 80, FLOW_GAP = 1500, FLOW_END = 300, FLOW_SLOWEST = 0.03;      // ms; characters per ms
  let flow = null;       // { id, target, shown, cut, at, gap, until, last, timer }: `shown` characters of `target` are due on the page, `cut` are
  let flowHand = false, flowHandTimer = null;
  const flowStill = () => document.documentElement.dataset.anim === 'off' || document.visibilityState !== 'visible';
  const flowEnd = () => { if (flow) { clearTimeout(flow.timer); flow = null; } };
  off.push(flowEnd);
  // What bubbleFor() draws for a message: its content, or while its new words are being shown, that much of it.
  function revealed(id, content) {
    if (!flow || flow.id !== id) return content;
    if (content.body !== flow.target || !isWriting()) { if (flow.shown < flow.target.length) flowEnd(); return content; }
    if (flow.shown >= flow.target.length) { flow.cut = flow.target.length; return content; }
    const body = revealedTo(flow.target, flow.shown);
    flow.cut = body.length;
    return { ...content, body };
  }
  const flowHeld = () => {
    if (flowHand || pickerFor === flow.id) return true;
    const sel = window.getSelection?.();
    return !!sel && !sel.isCollapsed && !!sel.anchorNode && !!log.querySelector(`.msg[data-ev="${CSS.escape(flow.id)}"]`)?.contains(sel.anchorNode);
  };
  function flowStep() {
    if (!flow) return;
    flow.timer = null;
    if (!alive || !isWriting()) { flowEnd(); return; }
    const t = performance.now(), full = flow.target.length;
    if (flowStill()) flow.shown = full;
    else if (flow.shown < full) flow.shown = Math.min(full, flow.shown + Math.max((full - flow.shown) / Math.max(flow.until - t, FLOW_TICK), FLOW_SLOWEST) * (t - flow.last));
    flow.last = t;
    const next = flow.shown >= full ? full : revealedTo(flow.target, flow.shown).length;
    const held = next > flow.cut && flowHeld();
    if (next > flow.cut && !held && !due) drawAnswer(flow.id);
    if (flow && (flow.shown < full || held)) flow.timer = setTimeout(flowStep, held && flow.shown >= full ? 250 : FLOW_TICK);
  }
  // An edit of the answer being written has arrived (growAnswer): from here its new words are paced.
  function flowTo(id, body) {
    if (writingId !== id || Date.now() - writingAt > 200 || flowStill()) { if (flow && flow.id === id) flowEnd(); return; }
    const t = performance.now();
    if (!flow || flow.id !== id) {
      flowEnd();
      // What the page shows of it now: the message as it was sent, whole.
      const was = String((drawn?.edits.get(id) || room.findEventById(id)?.getContent() || {}).body || '');
      flow = { id, target: was, shown: was.length, cut: was.length, at: 0, gap: FLOW_GAP, until: 0, last: t, timer: null };
    }
    if (body === flow.target) return;
    let same = 0;
    const most = Math.min(body.length, flow.target.length);
    while (same < most && body[same] === flow.target[same]) same += 1;
    // Words already on the page were changed (not only a code block hermes had closed for the time being): shown at once.
    if (same < Math.min(flow.shown, flow.target.length) - 8) { flowEnd(); return; }
    if (flow.at && t - flow.at < WRITING_MS) flow.gap = Math.min(2500, Math.max(250, (flow.gap + (t - flow.at)) / 2));
    flow.shown = Math.min(flow.shown, same); flow.cut = Math.min(flow.cut, same);
    flow.at = t; flow.target = body; flow.until = t + (typing ? flow.gap : FLOW_END);
    if (!flow.timer) { flow.last = t; flow.timer = setTimeout(flowStep, FLOW_TICK); }
  }
  // The agent has stopped: what is left to show comes quickly.
  const flowFinish = () => { if (flow && flow.shown < flow.target.length) flow.until = Math.min(flow.until, performance.now() + FLOW_END); };
  const flowBack = () => { if (flow && flow.timer && flowStill()) { clearTimeout(flow.timer); flowStep(); } };
  document.addEventListener('visibilitychange', flowBack); off.push(() => document.removeEventListener('visibilitychange', flowBack));
  log.addEventListener('pointerdown', (e) => { if (flow && e.target.closest?.(`.msg[data-ev="${CSS.escape(flow.id)}"]`)) { clearTimeout(flowHandTimer); flowHand = true; } }, { passive: true, capture: true });
  const flowHandUp = () => { if (flowHand) { clearTimeout(flowHandTimer); flowHandTimer = setTimeout(() => { flowHand = false; }, 120); } };
  for (const k of ['pointerup', 'pointercancel']) { document.addEventListener(k, flowHandUp, { passive: true }); off.push(() => document.removeEventListener(k, flowHandUp)); }
  const idLine = h('div', { class: 'model-line down mx-identity-line', role: 'alert', hidden: true });
  // This device connected but not set up or unlocked (12 Dec: a clean install's admin was stuck there, and Send did nothing
  // that anyone could see): the agents answer verified devices only, so it says so, with the way to fix it.
  const setupLine = h('div', { class: 'model-line down mx-setup-line', role: 'alert', hidden: true },
    'This device is not set up for chat yet, so agents will not answer it. ', h('a', { href: '#/settings/matrix' }, 'Set it up'));
  // The AI computer being off, or a model test holding it (11 Dec), is said in the box itself (12 Dec): its placeholder,
  // and "Off" beside it once something is typed (the form's data-ai; the line above the box is gone).
  const OFF_PLACEHOLDER = "AI computer off \u00b7 answered when it's back on";
  let modelUp = agent.model_up, testing = aiNow().testing;
  const modelLine = { hidden: true };                  // whether the box says so now
  let composerEl = null, basePlaceholder = input.placeholder;
  const paintModel = () => {
    const held = modelUp !== false && !!testing && testing * 1000 > Date.now();
    modelLine.hidden = !(modelUp === false || held);
    if (!composerEl) return;
    const state = modelUp === false ? 'off' : held ? 'testing' : '';
    if ((composerEl.dataset.ai || '') !== state) composerEl.dataset.ai = state;
    const words = state === 'off' ? OFF_PLACEHOLDER : state === 'testing' ? `Being tested until ${clockTime(testing)} \u00b7 answered after` : basePlaceholder;
    if (input.placeholder !== words) input.placeholder = words;
  };
  // The line goes as soon as the AI computer is back (1 Dec: on his phone it stayed until he closed the app; it
  // was only ever set when the chat opened). Asked again every 15 s while it shows (slower the longer it lasts, at most
  // a minute), at once when the app comes back to the screen (a phone asleep pauses timers), when the connection comes
  // back, when the logo's own check says so (aiState's logos-ai), and an answer from the agent hides it outright.
  let modelWait = 15000, modelTimer = null;
  const showModel = (up, held) => {
    if (held !== undefined) testing = held || null;
    else if (up !== true && up !== false) return;
    if (up === true || up === false) modelUp = up;
    paintModel();
    if (modelLine.hidden) { modelWait = 15000; clearTimeout(modelTimer); modelTimer = null; } else if (!modelTimer) nextModel();
  };
  const checkModel = async () => {
    clearTimeout(modelTimer); modelTimer = null;
    if (!alive) return;
    if (document.visibilityState === 'visible') {
      try { const d = await getJSON(`/api/v2/model?agent=${encodeURIComponent(agent.name)}`); showModel(d.model_up, d.testing_until || null); } catch (e) { /* asked again below */ }
    }
    if (alive && !modelLine.hidden && !modelTimer) nextModel();
  };
  function nextModel() { modelTimer = setTimeout(checkModel, modelWait); modelWait = Math.min(Math.round(modelWait * 1.5), 60000); }
  const modelBack = () => { if (document.visibilityState === 'visible') { modelWait = 15000; checkModel(); } };
  const onAi = (e) => { const up = e.detail && e.detail.up, held = (e.detail && e.detail.testing) || null;
    if (held !== testing) showModel(undefined, held);          // a model test began or ended: said (or gone) at once
    if (up === false || (up === true && modelUp === false)) checkModel(); };
  document.addEventListener('visibilitychange', modelBack); off.push(() => document.removeEventListener('visibilitychange', modelBack));
  window.addEventListener('online', modelBack); off.push(() => window.removeEventListener('online', modelBack));
  window.addEventListener('pageshow', modelBack); off.push(() => window.removeEventListener('pageshow', modelBack));
  window.addEventListener('logos-ai', onAi); off.push(() => window.removeEventListener('logos-ai', onAi));
  off.push(() => clearTimeout(modelTimer));
  // 📎 (22 Nov; several at once 23 Nov): photos and files wait in a strip above the box, each with
  // ✕, while you type the message that goes with them; Send sends them all, then the message, so the agent
  // answers them together (the logos-media-batch plugin makes them one turn). The phone's picker offers
  // the camera too.
  const MAX_FILES = 10;
  const picker = h('input', { type: 'file', multiple: true, class: 'visually-hidden', tabindex: '-1', 'aria-hidden': 'true',
    accept: 'image/*,video/*,audio/*,application/pdf,.doc,.docx,.xls,.xlsx,.txt,.csv,.md' });
  const attach = h('button', { type: 'button', class: 'mx-attach', 'aria-label': 'Add photos or files', title: 'Add photos or files',
    onclick: () => picker.click() }, icon(ICONS.clip));
  const pending = h('div', { class: 'mx-pending', hidden: true });
  // Replying to one message (28 Nov): its quote above the box, ✕ to drop it; the message sent carries
  // m.in_reply_to (and the quoted line in its text, so the agent reads which message it answers).
  let replyTo = null;                        // { id, name, text }
  const replyBar = h('div', { class: 'mx-reply-bar', hidden: true, role: 'status' });
  function setReply(r) {
    replyTo = r;
    replyBar.hidden = !r;
    replyBar.replaceChildren(...(r ? [h('div', { class: 'mx-reply-what' }, h('span', { class: 'mx-reply-label' }, `Replying to ${r.name}`),
      h('span', { class: 'mx-reply-text' }, r.text)),
    h('button', { type: 'button', class: 'mx-reply-x', 'aria-label': 'Do not reply to it', title: 'Do not reply to it', onclick: () => { setReply(null); input.focus(); } }, '✕')] : []));
    if (r) input.focus();
  }
  const snippet = (t) => { const one = stripReplyFallback(String(t || '')).replace(/\s+/g, ' ').trim(); return one.length > 120 ? `${one.slice(0, 117)}…` : one; };
  let files = [];
  let draft = null;                           // the words in the box, kept in this browser (drafts.js), set below
  function drawPending() {
    pending.hidden = !files.length;
    pending.replaceChildren(...files.map((f, i) => h('span', { class: 'mx-pending-item', title: f.name },
      f.type.startsWith('image/') ? h('img', { class: 'mx-pending-img', alt: f.name, src: f._url || (f._url = URL.createObjectURL(f)) })
        : h('span', { class: 'mx-pending-file' }, icon(ICONS.file), h('span', {}, f.name)),
      h('button', { type: 'button', class: 'mx-pending-x', 'aria-label': `Leave out ${f.name}`, onclick: () => { files.splice(i, 1); drawPending(); idle(); } }, '✕'))),
    files.length < MAX_FILES ? h('button', { type: 'button', class: 'mx-pending-add', 'aria-label': 'Add more', onclick: () => picker.click() }, '+') : '',
    h('span', { class: 'when mx-pending-hint' }, `${files.length} ${files.length === 1 ? 'file' : 'files'} · add a message, then send`));
    if (draft) draft.save();
  }
  picker.addEventListener('change', () => { const picked = [...(picker.files || [])]; picker.value = ''; addFiles(picked); });
  // Picked, dropped on the conversation, pasted into the box, or dropped on the agent elsewhere (file-drop.js).
  function addFiles(picked) {
    if (!picked.length) return;
    const big = picked.filter((f) => f.size > 45 * 1024 * 1024);
    const all = [...files, ...picked.filter((f) => f.size <= 45 * 1024 * 1024)];
    files = all.slice(0, MAX_FILES);
    note.textContent = big.length ? `${big.map((f) => f.name).join(', ')}: too big to send (45 MB at most).`
      : all.length > MAX_FILES ? `${MAX_FILES} at most in one go: the rest were left out.` : '';
    drawPending(); idle(); input.focus();
  }
  // Every file uploaded first, then the messages back to back: the photos, then the text.
  async function sendFiles(text, given = null) {
    const list = given || files.slice();
    if (!given) { files = []; drawPending(); }
    if (!live) {                              // not connected yet: they wait, in order (the files only while this page lives)
      if (!given && text === input.value) { input.value = ''; grow(); draft.clear(); }
      enqueue({ text: String(text || '').trim(), files: list }); syncSend(); return;
    }
    note.textContent = list.length === 1 ? `Sending ${list[0].name}…` : `Sending ${list.length} files…`;
    try {
      const extra = group ? (() => { const g = groupMessage(text || ''); return { 'm.mentions': g['m.mentions'] || {} }; })() : askThis();
      const contents = await Promise.all(list.map((f) => prepareFile(c, room.roomId, f)));
      const where = threadId && !isNew ? threadId : null;
      for (const content of contents) await sendPrepared(c, room.roomId, content, { threadId: where, extra });
      note.textContent = '';
      for (const f of list) if (f._url) URL.revokeObjectURL(f._url);
      if (text && text.trim()) await sendText(text);
    } catch (err) { note.textContent = `Not sent: ${err.message}. They are kept above; send again.`; files = list; drawPending(); idle(); }
  }
  const say = (t) => { note.replaceChildren(typeof t === 'string' ? document.createTextNode(t) : t); };
  // A finished recording is sent at once as a voice message (23 Nov): a bubble with the recording's shape and
  // length and its transcript underneath, to glance over and correct names in a later message. While the words are
  // being worked out a placeholder bubble shows (voicing).
  let voicing = null;
  const voice = createRecorder({ agent: agent.name, say,
    // Left before the words were ready (another conversation opened): they are still sent here, where they were spoken.
    conv: group ? `g:${group}` : threadId ? `t:${threadId}` : 'main', background: true,
    onWords: (text, meta) => sendText(text, meta),
    // Left while still recording: paused and kept for this conversation, with a card to go back to it.
    parkAs,
    onParked: (at) => {
      const id = `voice-paused-${parkAs}`, title = isNew ? 'New chat' : threadId ? convTitle.textContent : '';
      notices.show(id, { tone: 'calm', role: 'status', text: [`Recording paused at ${at} · ${title || agent.display_name}`],
        actions: [{ label: 'Go back', onClick: () => { location.hash = isNew ? `${main}/thread/new` : threadId ? `${main}/thread/${encodeURIComponent(threadId)}` : main; } },
          { label: 'Throw away', quiet: true, onClick: () => { throwParked(parkAs); notices.hide(id); } }] });
    },
    onAway: (message, again) => {
      const id = `voice-away-${Date.now()}`;
      notices.show(id, { tone: 'warn', role: 'alert', text: [`Your voice message to ${agent.display_name} was not sent. ${message}`],
        actions: again ? [{ label: 'Try again', onClick: () => { notices.hide(id); again(); } }] : [], dismiss: () => notices.hide(id) });
    },
    onElsewhere: (conv, text, meta) => {
      const msg = { msgtype: 'm.text', body: text, ...askThis(), 'org.logos.voice': { seconds: meta.seconds, wave: meta.wave } };
      return conv === 'main' ? c.sendMessage(room.roomId, msg) : c.sendMessage(room.roomId, conv.slice(2), msg);
    },
    onTranscribing: (meta) => { if (alive) { voicing = meta; draw(true); } },
    onSettled: () => { voicing = null; if (alive) draw(false); },
    onBusy: (b) => form.classList.toggle('transcribing', b) });
  const submit = () => {
    if (send.dataset.mode === 'stop') { stopAgent(); return; }
    return files.length ? sendFiles(input.value) : sendText(input.value);
  };
  const form = h('form', { class: 'composer', onsubmit: (e) => { e.preventDefault(); submit(); } },
    h('label', { for: inputId, class: 'sr' }, 'Message'), attach, picker,
    h('span', { class: 'composer-status', role: 'status' }, icon(ICONS.pause), h('span', {}, 'Off')), input, voice.mic, send, voice.bar);
  if (voice.unpark()) notices.hide(`voice-paused-${parkAs}`);
  composerEl = form; paintModel(); if (!modelLine.hidden) nextModel();
  // @ in a group (household admin, 4 Dec: the household chats only here now): typing @ offers the agents in the
  // room; picking one puts "@Name " in the box, and the message then asks that agent (groupMessage: m.mentions and a
  // pill, as its chip does). Arrow keys move, Enter or Tab pick, Escape closes. Typing "@Name" in full works too.
  const mentionList = h('div', { class: 'mx-mention-list', role: 'listbox', 'aria-label': 'Agents to ask', hidden: true });
  let mentionAt = -1, mentionPick = 0, mentionChoices = [];
  const mentionQuery = () => {
    const upto = input.value.slice(0, input.selectionStart ?? input.value.length);
    const m = /(^|\s)@([^\s@]{0,30})$/.exec(upto);
    return m ? { at: upto.length - m[2].length - 1, q: m[2].toLowerCase() } : null;
  };
  function closeMentions() { mentionList.hidden = true; mentionChoices = []; input.removeAttribute('aria-activedescendant'); }
  function drawMentions() {
    const mq = group && room ? mentionQuery() : null;
    mentionChoices = mq ? inRoom().filter((a) => a.display_name.toLowerCase().startsWith(mq.q)
      || a.display_name.toLowerCase().split(/\s+/).some((w) => w.startsWith(mq.q))) : [];
    if (!mentionChoices.length) { closeMentions(); return; }
    mentionAt = mq.at; mentionPick = Math.min(mentionPick, mentionChoices.length - 1);
    mentionList.replaceChildren(...mentionChoices.map((a, i) => h('button', { type: 'button', role: 'option', id: `${inputId}-at-${i}`,
      class: `mx-mention${i === mentionPick ? ' on' : ''}`, 'aria-selected': String(i === mentionPick), tabindex: '-1',
      onmousedown: (e) => e.preventDefault(), onclick: () => pickMention(a) }, `@${a.display_name}`)));
    input.setAttribute('aria-activedescendant', `${inputId}-at-${mentionPick}`);
    mentionList.hidden = false;
  }
  function pickMention(a) {
    const caret = input.selectionStart ?? input.value.length;
    const put = `@${a.display_name} `;
    input.value = input.value.slice(0, mentionAt) + put + input.value.slice(caret);
    const at = mentionAt + put.length;
    input.setSelectionRange(at, at);
    closeMentions(); input.focus(); grow(); syncSend(); draft?.save?.();
  }
  input.addEventListener('keydown', (e) => {
    if (mentionList.hidden || !mentionChoices.length) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault(); e.stopImmediatePropagation();
      mentionPick = (mentionPick + (e.key === 'ArrowDown' ? 1 : mentionChoices.length - 1)) % mentionChoices.length; drawMentions();
    } else if ((e.key === 'Enter' && !e.shiftKey) || e.key === 'Tab') {
      e.preventDefault(); e.stopImmediatePropagation(); pickMention(mentionChoices[mentionPick]);
    } else if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); closeMentions(); }
  });
  if (group) {
    form.classList.add('has-mention');
    form.append(mentionList);
    input.addEventListener('input', () => { mentionPick = 0; drawMentions(); });
    input.addEventListener('click', drawMentions);
    input.addEventListener('blur', () => setTimeout(closeMentions, 150));
  }
  input.addEventListener('keydown', (e) => { messageKey(e, submit); });
  if (!enterSends()) input.setAttribute('enterkeyhint', 'enter');      // the phone keyboard shows a return key, not Send
  // Send, Stop or resting, from what is in the box and whether the agent is working (thinkingRow shows it).
  function syncSend() {
    const has = !!input.value.trim() || files.length > 0;
    const mode = has ? 'send' : (!thinkingRow.hidden ? 'stop' : 'idle');
    send.dataset.mode = mode;
    send.classList.toggle('idle', mode === 'idle'); send.classList.toggle('stop', mode === 'stop');
    const words = mode === 'stop' ? `Stop ${agent.display_name}` : 'Send';
    send.setAttribute('aria-label', words); send.title = words;
    send.disabled = mode === 'idle';
  }
  const idle = syncSend;                                   // its old name, used where files are added or removed
  input.addEventListener('input', syncSend);
  // What is typed here is kept per conversation (1 Dec: a reload lost what he was typing): put back when this
  // conversation opens again, forgotten when it is sent. Files waiting cannot be kept, only their names, to say so.
  draft = keepDraft(input, `chat:${agent.name}:${group ? `g:${group}` : threadId ? `t:${threadId}` : 'main'}`, { files: () => files.map((f) => f.name) });
  off.push(() => draft.stop());
  if (draft.restored) syncSend();
  if (draft.restoredFiles.length) {
    note.textContent = `${draft.restoredFiles.join(', ')} ${draft.restoredFiles.length === 1 ? 'was' : 'were'} waiting to be sent when the page started over: add ${draft.restoredFiles.length === 1 ? 'it' : 'them'} again.`;
    draft.save();                             // said once: the names go, the words stay
  }
  // Stop: hermes stops the running answer for /stop whatever its settings (it is sent as a message).
  async function stopAgent() {
    send.disabled = true;
    await sendText('/stop');
    say(`Asked ${agent.display_name} to stop.`);
    setTimeout(syncSend, 1200);
  }
  syncSend();
  off.push(() => voice.destroy());

  // In a group: the agent chat's header (28 Nov: "the household's chat UI is different from the agent UIs"), the one
  // agent bar (agents-void.js agentBar): ‹ back, the group's picture, its name with ▾ (the agents, then your groups) and who
  // is in it underneath; ≡ on the right opens its panel (members, invite, leave). Above the box, the agents to ask: agents
  // answer in a group only when asked (an @mention), so the message says whom it is for.
  const groupTitle = h('span', { class: 'mark-name' }, 'Group');
  const groupWho = h('span', { class: 'when group-who' });
  const mxAgents = agents.filter((a) => a.matrix_id);
  // The chat's own buttons (≡: the chats panel) sit in the bar, just before the view pill (UI review, 28 Nov).
  // An agent's chat (not a group): Chat in the view pill shows or hides the Chats list, so no ≡ of its own (30 Nov).
  const pillChats = !group && !threadId && sideBits.chats ? sideBits.chats : null;
  // The chat's bell (1 Dec): shown while this chat is muted (5 Dec: muting itself is in the ⋯ menu); filled in once the room is known.
  const muteSlot = h('span', { class: 'chat-mute-slot' });
  // Between a phone and a computer (an unfolded phone, a tablet) there is neither the phone's row of chats nor the column:
  // there the list's own button shows too, in the main conversation as in a thread (.chats-btn, app.css).
  if (!group && sideBits.reopen) sideBits.reopen.classList.add('chats-btn');
  const tools = pillChats ? [muteSlot, sideBits.reopen, sideBits.viewMenu]
    : [muteSlot, sideBits.reopen, sideBits.viewMenu, sideBits.convBtn];
  // A thread (any conversation but the main one) has the main one's "Chat ▾" pill at the right end, after the bell, where
  // it had a ≡ beside the title (2 Dec: the bell and "a DIFFERENT hamburger-style menu button sit glued right after
  // the title"). Chat in it does what ≡ did: shows or hides the Chats list. On a phone too (5 Dec: there a thread had a
  // bell where the main conversation has ⋯, so the two tops differed); the phone's ☰ Chats chip stays as well.
  const threadPill = threadId && !group && sideBits.chats ? viewPill(agent, 'chat', sideBits.chats) : null;
  // A group has no ⋯ menu in its bar; while the chats column shows (no bar then) it has one on its row.
  const groupMenu = group ? groupPill({ members: () => sideBits.reopen?.click(), chats: sideBits.chats }) : null;
  if (groupMenu) off.push(() => groupMenu.stop());
  const headBar = threadId ? null : group
    ? agentBar(agent, null, mxAgents, { group: { link: main, title: groupTitle, who: groupWho }, tools, hotkey: true })
    : agentBar(agent, 'chat', mxAgents, { tools, hotkey: true, chats: pillChats });
  const pageTitle = h('h1', { class: 'visually-hidden' }, agent.display_name);
  // While the agent works, its mark in the header and the one in the thinking row pulse together (28 Nov): one
  // class on the chat starts both, and both animations are given the same start time so they stay in step.
  let pulseFrom = null;
  function syncWorking() {
    const sec = root.querySelector('section.chat');
    if (!sec) return;
    const on = !thinkingRow.hidden;
    if (on === sec.classList.contains('agent-working') && (!on || pulseFrom !== null)) return;
    sec.classList.toggle('agent-working', on);
    if (!on) { pulseFrom = null; return; }
    // Only the thinking row's mark pulses (28 Nov: the header's logo could not keep step with the menu's, so it went).
    for (const el of sec.querySelectorAll('.mx-thinking-mark .mark-glow')) el.classList.add('work-pulse');
    pulseFrom = document.timeline.currentTime;
    requestAnimationFrame(() => {
      for (const el of sec.querySelectorAll('.work-pulse')) for (const a of el.getAnimations()) if (a.animationName === 'work-pulse') a.startTime = pulseFrom;
    });
  }
  // In the message box's own panel, on a line above the text (28 Nov: it floated between the messages and the
  // box, lined up with neither): who the message is for, read with the message.
  const askRow = h('div', { class: 'mx-ask', hidden: !group, role: 'group', 'aria-label': 'Ask an agent' });
  // Desktop: inline, between attach and the text, as a "To:" would be. Phone: the line above (app.css).
  if (group) { form.classList.add('has-ask'); form.insertBefore(askRow, input); }
  let asking = new Set();                    // the agents your next message in the group is for
  const askKey = `logos.group.ask.${group}`;

  root.replaceChildren(
    h('section', { class: 'chat', 'aria-label': 'Conversation' },
      h('header', { class: `chat-head${group ? ' group-head' : ''}${headBar ? ' with-bar' : ''}${threadId ? ' thread-head' : ''}` },
        // The one agent bar (UI review, 28 Nov); inside a thread, its title with a way back.
        headBar || crumb, threadId ? h('h1', { class: 'mx-thread-title' }, threadAgent, convTitle) : pageTitle,
        ...(headBar ? [] : [muteSlot, sideBits.reopen || null, sideBits.viewMenu || null, sideBits.convBtn || null,
          threadPill])),
      group ? null : chipsRow, log, queueBox, thinkingRow, note, setupLine, idLine, draftsLine, replyBar, pending, form),
    ...[sideBits.side, sideBits.sideScrim].filter(Boolean));

  // Phone (21 Nov): in a conversation the chat's own header replaces the Logos bar, and you go
  // back to all your agents by swiping right, by pinching (zooming out to the floating agents), or by
  // tapping the agent's mark.
  {
    document.documentElement.classList.add('in-conv');
    off.push(() => document.documentElement.classList.remove('in-conv'));
    off.push(backGestures(root.querySelector('section.chat'), () => { location.hash = '#/chat'; }));
  }
  // Once per browser, on a touch screen: say the gestures exist.
  try {
    if (matchMedia('(pointer: coarse)').matches && !localStorage.getItem('logos.tip.back')) {
      localStorage.setItem('logos.tip.back', '1');
      const tip = h('div', { class: 'gesture-tip', role: 'status' }, 'Tip: swipe right or pinch to see all your agents');
      log.before(tip);
      setTimeout(() => tip.classList.add('gone'), 5000);
      // Where the tip is in the flow (above the list), the list grows upward as it goes: a chat scrolled up keeps its
      // place (13 Dec: the messages jumped 53 px); one at the bottom stays at the bottom by itself.
      setTimeout(() => {
        const top = log.getBoundingClientRect().top, atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
        tip.remove();
        if (!atEnd) log.scrollTop += log.getBoundingClientRect().top - top;
      }, 5600);
    }
  } catch (e) { /* no storage: no tip */ }

  // The chat as it was last shown on this device, drawn at once while the chat connects (17 Dec: on a phone the chat
  // library and its encryption take seconds to start, and the chat showed empty bubbles meanwhile). Only what this
  // person was shown here, kept with their other copies (cache.js: gone when they sign out, or disconnect chat on this
  // device); read only, until the live chat replaces it.
  // (not while choosing: the copy is Main's, and Main is not shown until it is known that nothing newer is waiting elsewhere,
  // or the wait has run out or the person has touched the page: giveUp)
  const keptLog = isNew ? null : lastLog(logKey(agent, threadId, group));
  const showKept = () => {
    if (!keptLog || !alive) return;
    const box = document.createElement('div');
    box.innerHTML = keptLog;
    log.replaceChildren(...box.childNodes);
    log.classList.add('mx-kept');
    log.scrollTop = log.scrollHeight;
    requestAnimationFrame(() => { if (log.classList.contains('mx-kept')) log.scrollTop = log.scrollHeight; });
  };
  if (!choosing) showKept();
  else {
    giveUp = () => { if (!choosing) return; engaged = true; engagedNow(); choosing = false; if (onThisChat()) visit.agent = agent.name; showKept(); };
    const waitTimer = setTimeout(giveUp, OPEN_WAIT);
    off.push(() => clearTimeout(waitTimer));
  }
  let c, room;
  mx.screenDrawn();                          // the chat library runs once this is on the screen (mx.js warm)
  try {
    c = await mx.get();
  } catch (e) {
    if (visit.agent === agent.name) visit.agent = null;
    log.replaceChildren(h('div', { class: 'notice' }, `This device could not connect to your chats (${e.message}). `,
      h('a', { href: '#/settings/matrix' }, 'Check Settings › Chats & devices'), '.'));
    failQueue('this device could not connect to your chats.');
    return () => { alive = false; for (const f of off) f(); };
  }
  if (!alive) return () => {};
  const me = c.getUserId();
  const m = await mx.sdk();
  mx.isVerified().then((v) => { setupLine.hidden = !!v; }, () => {});

  // Where each of your messages came from: this browser, or another of your devices (Element X…),
  // told apart by the sending device's key; names of devices new since the page opened are looked up.
  const deviceNames = new Map();
  let ownKey = '';
  try { ownKey = (await c.getCrypto().getOwnDeviceKeys()).curve25519; } catch (e) { /* older crypto */ }
  async function readNames() {
    try {
      const info = await c.getCrypto().getUserDeviceInfo([me], true);
      for (const d of (info.get(me) || new Map()).values()) deviceNames.set(d.getIdentityKey(), d.displayName || d.deviceId);
    } catch (e) { /* names are a nicety */ }
  }
  // Device names are a nicety: wait at most 0.3 s for them, so opening a chat never hangs on it.
  await Promise.race([readNames(), new Promise((ok) => setTimeout(ok, 300))]);
  let looking = false, lookedAt = 0;
  const fromWhere = (ev) => {
    // 'sent' is the library's word for "the server has it, its echo has not come back yet" (23 Nov: photos said
    // "sending…" while the agent was already working on them). Working on it: "received". Otherwise the tick.
    if (ev.status === 'sent') return !thinkingRow.hidden ? 'received' : 'sent';
    if (ev.status) return ev.status === 'not_sent' ? 'not sent · tap or hold to retry' : 'sending…';
    const key = ev.getSenderKey && ev.getSenderKey();
    if (!key || key === ownKey) return 'sent';
    const name = deviceNames.get(key);
    // Look a missing name up again at most every five minutes: a device that has gone (an old browser) never
    // gets one, and looking it up and redrawing on every draw redrew the chat for ever (27 Nov: the ☺ flickered).
    if (!name && !looking && Date.now() - lookedAt > 300000) {
      looking = true; lookedAt = Date.now();
      readNames().then(() => { looking = false; if (deviceNames.get(key)) redraw(); });
    }
    return name ? `from ${name}` : 'from another of your devices';
  };

  room = group ? c.getRoom(group) : pickRoom(c, agent.matrix_id);
  // Begun from the device's copy of the sync (mx-store.js): a chat made elsewhere since is not in it yet. Not "no chat"
  // (and never a second one started) before the server has answered.
  const findRoom = () => (group ? c.getRoom(group) : pickRoom(c, agent.matrix_id));
  if ((!room || (group && room.getMyMembership() !== 'join')) && mx.fromCopy()) { await mx.caughtUp(); if (!alive) return () => {}; room = findRoom(); }
  // A message still on its way (not yet sent, not yet failed) is not thrown away by a reload the page makes by itself;
  // two minutes at most, so a send that hangs does not stop a stuck chat from starting over for good.
  off.push(holdReload(() => !!room && [...pendingOf(room), ...room.getLiveTimeline().getEvents().slice(-20)]
    .some((ev) => ev.status && ev.status !== 'sent' && ev.status !== 'not_sent' && ev.status !== 'cancelled' && Date.now() - (ev.getTs?.() || 0) < 120000)));
  // This chat is on screen: the service worker shows no notification for it while it is in front (push.js showing),
  // and coming back to it (the app reopened, the window focused) takes away any that came meanwhile (1 Dec).
  if (room) {
    // A group's header has no room for a bell (its name and who is in it; at every size): there only the struck-through bell
    // shows while it is muted (a tap opens the menu), and the menu is in the group's panel (≡) and the Chats list.
    // An agent's chat (5 Dec): muting is in the ⋯ menu at the right end, and the header shows the struck-through bell
    // only while the chat is muted, as a group's does; a thread the same, at every size.
    const pill = group ? groupMenu : headBar ? headBar.viewMenu : threadPill;
    const inMenu = !!(pill && pill.setMute);
    const bell = muteButton(room.roomId, { onlyWhenMuted: !!group || inMenu });
    if (inMenu) off.push(pill.setMute(room.roomId));
    muteSlot.replaceChildren(bell.el); off.push(bell.stop, closeMuteMenu);
    off.push(viewingRoom(room.roomId));
    const backToIt = () => { if (alive && document.visibilityState === 'visible') clearRoom(room.roomId); };
    document.addEventListener('visibilitychange', backToIt); off.push(() => document.removeEventListener('visibilitychange', backToIt));
    window.addEventListener('focus', backToIt); off.push(() => window.removeEventListener('focus', backToIt));
    backToIt();
  }
  const allAgents = [...agents, ...(sideBits.others || [])].filter((a) => a.matrix_id);
  const agentIds = new Set(allAgents.map((a) => a.matrix_id));
  const inRoom = () => allAgents.filter((a) => ['join', 'invite'].includes(room?.getMember(a.matrix_id)?.membership));
  const nameOf = (id) => room?.getMember(id)?.name || allAgents.find((a) => a.matrix_id === id)?.display_name || id;
  // The side panel (panel.js; the first chat only): found once the room is. A panel's "changed by" is "agent" or a username.
  const panels = sideBits.panels || null;
  const attachPanels = () => {
    if (!panels || !room) return;
    const named = (who) => { const m = room.getMembers?.().find((x) => x.userId.startsWith(`@${who}:`)); return m?.name || who.charAt(0).toUpperCase() + who.slice(1); };
    panels.attach({ room: room.roomId, thread: threadId && threadId !== 'new' ? threadId : '', agent, group: !!group, nameOf: named });
  };
  attachPanels();
  // While the chats column shows there is no top bar (13 Dec): the chat's ⋯ menu and its side panel's button sit on its lit
  // row in the column (rail.js hang), and go back to the bar when the column goes (narrower, hidden, tucked for a panel).
  const menuNode = group ? groupMenu : headBar ? headBar.viewMenu : threadPill;
  const menuHome = menuNode && menuNode.parentNode;
  let latestPanel = null;                                  // the newest panel chip in the chat (autoOpenChip)
  const panelBtn = panels ? h('button', { type: 'button', class: 'rail-btn rail-panel-btn', title: 'Side panel', 'aria-label': 'Side panel', 'aria-pressed': 'false', hidden: true,
    onclick: () => { if (panels.isOpen()) panels.close(); else if (latestPanel) panels.openChip(latestPanel); } }, icon(KIND_ICON)) : null;
  const syncPanelBtn = () => { if (!panelBtn) return; panelBtn.hidden = !(latestPanel || panels.isOpen()); panelBtn.setAttribute('aria-pressed', String(panels.isOpen())); };
  if (panels) { panels.onChange(syncPanelBtn); syncPanelBtn(); }
  const placeActs = () => {
    if (rail.shown() && rail.hang(main, [panelBtn, menuNode].filter(Boolean))) return;
    rail.unhang();
    if (menuNode && menuHome && menuNode.parentNode !== menuHome) menuHome.append(menuNode);
  };
  placeActs();
  window.addEventListener('logos:rail', placeActs); off.push(() => window.removeEventListener('logos:rail', placeActs));
  if (group && (!room || room.getMyMembership() !== 'join')) {
    log.replaceChildren(h('div', { class: 'empty' }, h('h1', {}, 'Not in this group'),
      h('p', {}, 'You are not in this group any more, or it has not reached this browser yet.')));
    failQueue('you are not in this group.');
    return () => { alive = false; for (const f of off) f(); };
  }
  // An agent in this chat whose security identity changed without Logos making the change (agent-identity.js): one
  // line saying so, until it is sorted out. A change Logos made (a recorded reset) is accepted quietly and shows nothing.
  const idAgents = () => (group ? inRoom() : [agent]).filter((a) => a.matrix_id);
  const drawIdentity = () => {
    const odd = idAgents().filter((a) => identity.stateOf(a.matrix_id) === 'unexpected');
    idLine.hidden = !odd.length;
    idLine.textContent = odd.map((a) => identity.warningText(a.display_name || nameOf(a.matrix_id))).join(' ');
  };
  off.push(identity.onChange(drawIdentity));
  identity.watch(c, allAgents.map((a) => a.matrix_id));
  identity.watch(c, idAgents().map((a) => a.matrix_id));
  drawIdentity();
  if (group) {
    groupTitle.textContent = roomTitle(allAgents, room);
    pageTitle.textContent = roomTitle(allAgents, room);
    const people = room.getMembers().filter((mb) => mb.membership === 'join' && !agentIds.has(mb.userId)).map((mb) => (mb.userId === me ? 'you' : mb.name));
    groupWho.textContent = [...people, ...inRoom().map((a) => a.display_name)].join(', ');
    basePlaceholder = `Message ${roomTitle(allAgents, room, 'the group')}`; paintModel();
    try { asking = new Set(JSON.parse(localStorage.getItem(askKey) || '[]')); } catch (e) { asking = new Set(); }
    const drawAsk = () => {
      for (const id of [...asking]) if (!inRoom().some((a) => a.matrix_id === id)) asking.delete(id);
      askRow.replaceChildren(...inRoom().map((a) => h('button', {
        type: 'button', class: `chip mx-ask-chip${asking.has(a.matrix_id) ? ' on' : ''}`, 'aria-pressed': String(asking.has(a.matrix_id)),
        title: asking.has(a.matrix_id) ? `Your message goes to ${a.display_name} too` : `Only people read it; tap to ask ${a.display_name}`,
        onclick: () => {
          if (asking.has(a.matrix_id)) asking.delete(a.matrix_id); else asking.add(a.matrix_id);
          try { localStorage.setItem(askKey, JSON.stringify([...asking])); } catch (e) { /* remembered for this visit only */ }
          drawAsk();
        } }, asking.has(a.matrix_id) ? `✓ ${a.display_name} will answer` : `@ ${a.display_name}`)));
    };
    drawAsk();
  }
  if (!room) {
    log.replaceChildren(h('div', { class: 'empty' }, h('h1', {}, `No room with ${agent.display_name} yet`),
      h('p', {}, 'Start the conversation here.'),
      h('button', { type: 'button', class: 'btn', onclick: async (e) => {
        e.target.disabled = true;
        try {
          const r = await c.createRoom({ preset: 'trusted_private_chat', is_direct: true, invite: [agent.matrix_id],
            initial_state: [{ type: 'm.room.encryption', state_key: '', content: { algorithm: 'm.megolm.v1.aes-sha2' } }] });
          // Mark it as the direct chat with the agent, as Element does, so both show it the same way.
          const direct = c.getAccountData('m.direct')?.getContent() || {};
          await c.setAccountData('m.direct', { ...direct, [agent.matrix_id]: [...(direct[agent.matrix_id] || []), r.room_id] });
          for (let i = 0; i < 50 && !c.getRoom(r.room_id); i++) await new Promise((ok) => setTimeout(ok, 200));
          room = c.getRoom(r.room_id);
          attachPanels();
          // Made, but not yet here (the chat's sync not running): said, with a way on, never a dead button.
          if (!room) {
            note.replaceChildren(`The chat with ${agent.display_name} was made but has not reached this device yet. `,
              h('a', { href: location.hash, onclick: (ev) => { ev.preventDefault(); location.reload(); } }, 'Reload'));
            return;
          }
          draw(true);
        } catch (err) {
          note.textContent = `Could not start the conversation: ${err.message}`;
          e.target.disabled = false;
        }
      } }, 'Start the conversation')));
  }

  // ── drawing the room ────────────────────────────────────────────────────────────────────────
  const steps = new Map();                 // reply text -> its thinking, fetched when opened
  let replyMap = new Map();                // thread root id -> { count, last }
  let lastReceipt = null;                  // the event this browser last marked as read
  let briefs = new Map();                  // scheduled-message thread root id -> the message itself
  // A conversation's title is its first message, and the page holds only the room's recent messages. One whose
  // first message is further back than that showed as "Conversation" until enough history happened to load
  // (3 Dec: two conversations lost their titles). So a first message the page does not
  // hold is asked for by itself, once, and the titles last shown are kept on this device and used meanwhile.
  const farRoots = new Map();              // thread root id -> its message, fetched | 'asking' | 'failed'
  const keptTitles = (room && peek(`chat.titles.${room.roomId}`)?.v) || {};
  function rootOf(id) {
    const ev = room.findEventById(id);
    if (ev) return ev;
    const far = farRoots.get(id);
    if (far && typeof far !== 'string') return far;
    if (!far) askRoot(id);
    return null;
  }
  // Still locked (its key on its way): not yet a title to show or keep.
  const readable = (ev) => !!ev && !(ev.getType() === 'm.room.encrypted' && !ev.isDecryptionFailure?.());
  const askedTimes = new Map();
  async function askRoot(id) {
    farRoots.set(id, 'asking'); askedTimes.set(id, (askedTimes.get(id) || 0) + 1);
    try {
      const ev = c.getEventMapper()(await c.fetchRoomEvent(room.roomId, id));
      if (ev.isEncrypted?.() && c.decryptEventIfNeeded) await c.decryptEventIfNeeded(ev);
      farRoots.set(id, ev);
    } catch (e) {
      farRoots.set(id, 'failed');
      // Asked again in a while, three times at most (one the server no longer has stays "Conversation").
      if (askedTimes.get(id) < 3) setTimeout(() => { if (alive && farRoots.get(id) === 'failed') { farRoots.delete(id); redraw(); } }, 30000);
    }
    if (alive) redraw();
  }
  // Which conversations there are is asked of the server, not worked out from the messages this page happens to hold
  // (5 Dec: after a reload only "Main conversation" was listed; "Daily question" and another appeared after going to
  // another chat and back a few times, each visit loading 200 more messages, until their last replies were among
  // them). The server lists each conversation with its first message, how many replies and when the last one was.
  const listed = new Map();                // thread root id -> { count, last }, as the server says
  async function askThreads() {
    if (!room || group || !c.createThreadListMessagesRequest) return;
    try {
      // The server gives them by when each began, newest first, 50 at a time: a few pages, so one begun long ago and
      // still in use is found (the 30-day rule is applied to its last reply, in threadsNow).
      const chunk = [];
      for (let from = null, page = 0; page < 4; page++) {
        const res = await c.createThreadListMessagesRequest(room.roomId, from, 50);
        chunk.push(...(res?.chunk || []));
        from = res?.next_batch || null;
        if (!from || !(res?.chunk || []).length) break;
      }
      const toEvent = c.getEventMapper();
      for (const raw of chunk) {
        const sum = raw?.unsigned?.['m.relations']?.['m.thread'];
        if (!raw?.event_id || !sum) continue;
        const lastAt = sum.latest_event?.origin_server_ts || raw.origin_server_ts || 0, from = sum.latest_event?.sender || '';
        // other / mine: when the last reply from someone else, or from you, was (9 Dec: which conversations hold something new)
        listed.set(raw.event_id, { count: sum.count || 1, last: lastAt, other: from && from !== me ? lastAt : 0, mine: from === me ? lastAt : 0 });
        if (room.findEventById(raw.event_id) || typeof farRoots.get(raw.event_id) === 'object') continue;
        try {
          const ev = toEvent(raw);
          if (ev.isEncrypted?.() && c.decryptEventIfNeeded) await c.decryptEventIfNeeded(ev);
          farRoots.set(raw.event_id, ev);
        } catch (e) { /* asked for by itself when listed (rootOf) */ }
      }
    } catch (e) { return; }                // a server without the list: the conversations among the loaded messages, as before
    if (alive) redraw();
  }
  // An opened conversation's own messages come from the server too: the ones further back than the page holds
  // would be missing from it (only its first message and whatever recent replies were loaded).
  let farReplies = [];                     // this conversation's messages the room's loaded part does not hold
  async function askReplies() {
    if (!room || !threadId || isNew || !c.relations) return;
    try {
      const res = await c.relations(room.roomId, threadId, 'm.thread', null, { limit: 100 });
      farReplies = (res?.events || []).filter((e) => e && e.getId && e.getId() !== threadId);
    } catch (e) { return; }
    if (alive) redraw();
  }
  // Replies of which a tool did not work (a search that came back about something else, a page that could not be read):
  // asked of Logos when the chat opens and whenever the agent has finished, by the start of each reply's text, as its
  // steps are found. Such a reply says so under it, whatever Show thinking is.
  const plainKey = (t) => Array.from(String(t).split(/\s+/).filter(Boolean).join(' ')).slice(0, 120).join('');     // by character, as Logos cuts it
  let problems = new Map(), sources = new Map(), problemsSig = '', problemsVer = 0, problemsAt = 0;
  async function askProblems() {
    if (!agent?.name || Date.now() - problemsAt < 3000) return;
    problemsAt = Date.now();
    try {
      const r = await getJSON(`/api/v2/agents/${agent.name}/reply-notes`);
      const sig = JSON.stringify(r.replies || []);
      if (!alive || sig === problemsSig) return;
      problemsSig = sig; problemsVer++;
      problems = new Map([...(r.replies || [])].reverse().filter((x) => (x.problems || []).length).map((x) => [x.text, x.problems]));
      sources = new Map([...(r.replies || [])].reverse().filter((x) => (x.sources || []).length).map((x) => [x.text, x.sources]));
      steps.clear(); redraw();
    } catch (e) { /* asked again when the agent next finishes */ }
  }
  const toolName = (t) => String(t).replace(/^mcp__\w+?__/, '');
  const problemKind = (p) => (p.kind === 'warning' ? 'a warning' : p.times > 1 ? `failed ${p.times} times` : 'failed');
  const problemWords = (list) => list.map((p) => `${toolName(p.tool)}: ${problemKind(p)}`).join(' · ');
  // One tool that did not work, told by itself: what it was asked, what it answered, and what worked after it. The rest of
  // the thinking stays closed under it.
  function problemCard(p) {
    let tried = String(p.args || '');
    try {
      const a = JSON.parse(tried);
      if (a && typeof a === 'object') tried = Object.entries(a).filter(([, v]) => v !== null && v !== '').map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`).join('\n');
    } catch (e) { /* cut short, or plain words: as it is */ }
    const row = (label, text) => (text ? [h('dt', {}, label), h('dd', {}, text)] : []);
    return h('div', { class: `mx-fail${p.kind === 'warning' ? ' warning' : ''}` },
      h('p', { class: 'mx-fail-head' }, h('strong', {}, toolName(p.tool)), ` ${problemKind(p)}`),
      h('dl', {}, ...row('Tried', tried), ...row('Answer', p.why || 'No reason given'),
        ...row('Then', (p.after || []).length ? `${p.after.map(toolName).join(', ')} worked` : 'No other tool worked after it')));
  }
  // The web pages a reply came from ("Sources (3) ›", closed): those the agent read, then those its searches found, as
  // Logos has them from the tools' own results. Only http(s) addresses, opened in a new tab.
  function sourcesLine(list) {
    const row = (x) => {
      let site = '';
      try { site = new URL(x.url).hostname.replace(/^www\./, ''); } catch (e) { return null; }
      if (!/^https?:\/\//i.test(x.url)) return null;
      return h('li', { class: x.kind === 'read' ? 'read' : '' },
        h('a', { href: x.url, target: '_blank', rel: 'noopener noreferrer' }, x.title || site),
        x.title || x.kind === 'read' ? h('span', { class: 'mx-source-site' }, [x.title ? site : '', x.kind === 'read' ? 'read' : ''].filter(Boolean).join(' · ')) : null);
    };
    const rows = list.map(row).filter(Boolean);
    if (!rows.length) return null;
    return h('details', { class: 'mx-think mx-sources' }, h('summary', {}, `Sources (${rows.length}) ›`), h('ul', {}, ...rows));
  }
  function thinking(text, probs = null) {
    const box = h('div', { class: 'mx-steps' }, loading());
    const d = h('details', { class: 'mx-think', ontoggle: async () => {
      if (!d.open || steps.has(text)) return;
      try {
        const r = await getJSON(`/api/v2/agents/${agent.name}/steps?text=${encodeURIComponent(text.slice(0, 200))}`);
        steps.set(text, r);
        const told = probs ? r.problems || [] : [];
        const v = stepsView(r.steps || [], told.length ? 'Show all thinking' : '');
        box.replaceChildren(...told.map(problemCard), v ? v : none('No thinking was recorded for this reply.'));
        if (told.length) d.querySelector('.mx-problem-tools')?.remove();
        else if (v) v.open = true;
      } catch (e) { box.replaceChildren(none('The thinking could not be read just now.')); }
    } }, h('summary', {}, probs ? `${probs.length} tool problem${probs.length > 1 ? 's' : ''} ›` : 'Thinking ›'),
    probs ? h('p', { class: 'mx-problem-tools' }, problemWords(probs)) : null, box);
    if (probs) d.classList.add('mx-problem');
    return d;
  }

  // Under a message: its time; for yours, a tick when it is in the room (also in Element X, on hover)
  // or where it came from ("from Element X") when another of your devices sent it.
  // One line under a message: its time (only at the end of a run), where it came from, and a tick that
  // turns green once the agent has acknowledged it (its ✅ reaction, no longer shown as a chip).
  function metaFor(ev, mine, edited, showTime = true, seen = false) {
    const where = mine ? fromWhere(ev) : '';
    const sentHere = where === 'sent';
    const words = [showTime ? when(ev.getTs() / 1000) : '', sentHere ? '' : where, edited ? 'edited' : ''].filter(Boolean).join(' · ');
    if (!words && !sentHere) return null;
    return h('span', { class: 'when mx-meta', title: sentHere ? `Sent${seen ? ` · seen by ${agent.display_name}` : ''}` : null },
      words, sentHere ? h('span', { class: `mx-tick${seen ? ' seen' : ''}`, 'aria-label': seen ? 'seen' : 'sent' }, icon(ICONS.check)) : null);
  }
  // ── AI computer events and day marks, drawn as dividers (12 Dec) ────────────────────────────────────────
  // The model watch says when the AI computer goes off and comes back: a message with org.logos.event, or (older ones)
  // the same words from an agent. They show as one line in the flow, not as an agent's message.
  const AI_OFF = 'The AI computer is off.', AI_ON = 'The AI computer is back on.';
  function aiEvent(ev) {
    if (ev.getType() !== 'm.room.message') return null;
    const content = ev.getContent() || {}, e = content['org.logos.event'];
    if (e && e.kind === 'ai' && (e.state === 'off' || e.state === 'on')) return { state: e.state, since: Number(e.since) > 0 ? e.since * 1000 : ev.getTs() };
    if (!agentIds.has(ev.getSender())) return null;
    const body = String(content.body || '').replace(/\*/g, '').trim();
    if (body.startsWith(AI_OFF)) return { state: 'off', since: ev.getTs() };
    if (body.startsWith(AI_ON)) return { state: 'on', since: ev.getTs() };
    return null;
  }
  const clockMs = (ms) => clockTime(ms / 1000);
  const dayKey = (ms) => { const d = new Date(ms); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
  const weekday = (ms) => new Date(ms).toLocaleDateString([], { weekday: 'short' });
  // A time with its weekday unless it is today.
  const atMs = (ms) => (dayKey(ms) === dayKey(Date.now()) ? clockMs(ms) : `${weekday(ms)} ${clockMs(ms)}`);
  function dayLabel(ms) {
    const k = dayKey(ms);
    if (k === dayKey(Date.now())) return 'Today';
    if (k === dayKey(Date.now() - 86400000)) return 'Yesterday';
    return new Date(ms).toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' });
  }
  // The messages shown, as the rows drawn: messages, AI computer lines (an off directly followed by its on is one line,
  // keyed on the off event) and day marks. Returns [{ kind: 'msg'|'ai'|'day', ev, ... }].
  function rowsOf(messages, changes = []) {
    // The group's "agents follow" changes are quiet lines between its messages, in time order.
    const shown = changes.length ? [...messages, ...changes].sort((a, b) => a.getTs() - b.getTs()) : messages;
    const seq = [], ai = shown.map((e) => (e.getType() === FOLLOW_TYPE ? null : aiEvent(e)));
    let lastDay = '';
    const day = (ms) => { const k = dayKey(ms); if (k !== lastDay && (lastDay || k !== dayKey(Date.now()))) seq.push({ kind: 'day', key: k, text: dayLabel(ms) }); lastDay = k; };
    for (let i = 0; i < shown.length; i++) {
      const ev = shown[i], a = ai[i];
      if (ev.getType() === FOLLOW_TYPE) {
        day(ev.getTs());
        seq.push({ kind: 'ai', ev, text: changeLine(nameOf(ev.getSender()), ev.getContent()?.follow === true, !!householdChatOf(allAgents, room?.roomId)), evs: ev.getId() });
        continue;
      }
      if (!a) { day(ev.getTs()); seq.push({ kind: 'msg', ev }); continue; }
      if (a.state === 'on' && i > 0 && ai[i - 1] && ai[i - 1].state === 'off') continue;      // part of the off line above
      day(a.since);
      let text, evs = [ev.getId()];
      if (a.state === 'off' && ai[i + 1] && ai[i + 1].state === 'on') {
        const b = ai[i + 1].since;
        text = dayKey(a.since) === dayKey(b) ? `AI computer off ${clockMs(a.since)}–${clockMs(b)}` : `AI computer off ${weekday(a.since)} ${clockMs(a.since)} – ${clockMs(b)}`;
        evs.push(shown[i + 1].getId());
      } else if (a.state === 'off') text = i === shown.length - 1 ? `AI computer off since ${atMs(a.since)}` : `AI computer off · ${atMs(a.since)}`;
      else text = `AI computer back · ${atMs(a.since)}`;
      seq.push({ kind: 'ai', ev, text, evs: evs.join(' ') });
    }
    return seq;
  }
  // What the house speaker card says (heard card): the label, the outcome line, and the answer left over.
  const WHY = { off: 'the AI computer was off', game: 'a game was running', testing: 'a model test was running', down: "the AI computer didn't answer", gave_up: 'it took too long' };
  const SPEAKER_SENTENCE = /^(Yesterday )?(?:At|at) (\d{1,2}:\d{2})\.\s+(Not done|Kept): ([^\n]*)\n*/;
  function speakerParts(sp, all, postMs) {
    const cut = all.indexOf('\n\n');
    let answer = cut >= 0 ? all.slice(cut + 2) : all;
    let outcome = ['done', 'kept', 'not_done'].includes(sp.outcome) ? sp.outcome : '';
    let why = WHY[sp.why] || '', asked = '';
    if (Number(sp.asked_at) > 0 && Math.abs(sp.asked_at * 1000 - postMs) > 120000) asked = when(sp.asked_at);
    const m = SPEAKER_SENTENCE.exec(answer);
    if (m) {
      answer = answer.slice(m[0].length);
      if (!outcome) outcome = m[3] === 'Kept' ? 'kept' : 'not_done';
      if (!why) why = m[4].trim().replace(/\.$/, '');
      if (!asked) asked = `${m[1] ? 'Yesterday ' : ''}${m[2]}`;
    }
    if (!outcome && (sp.kept || sp.by === 'logos')) outcome = 'done';
    let words = '', ic = ICONS.check;
    if (outcome === 'done') words = sp.kept ? `Done later${asked ? ` · asked ${asked}` : ''}` : 'Done';
    else if (outcome === 'kept') { words = 'Kept · done when the AI computer is back'; ic = ICONS.pause; }
    else if (outcome === 'not_done') { words = `Not done${why ? ` · ${why}` : ''}`; ic = ICONS.close; }
    return { answer, asked: sp.kept ? '' : asked, outcome, words, ic };
  }
  const ACK = new Set(['✅', '✔️', '👀']);
  const unfolded = new Set();              // long posts opened with Show all (kept across redraws)

  let latestShown = null;
  // The questions in a reply: its sentences that end in "?" (markdown stripped), the last three.
  function questionsIn(text) {
    const plain = String(text).replace(/```[\s\S]*?```/g, ' ').replace(/[*_`#>|]/g, '').replace(/\[(.*?)\]\([^)]*\)/g, '$1');
    const found = plain.split(/\n+/).flatMap((line) => line.match(/[^.!?]*\?/g) || []).map((q) => q.replace(/^[\s\-•\d.)]+/, '').trim())
      .filter((q) => q.length > 8 && q.length < 300);
    return [...new Set(found)].slice(-3);
  }
  let prevShownId = null;                    // the message drawn just above the one being drawn (draw())
  // What speech-to-text heard, word by word: a tap on a word opens Fix a word (chat-fix.js, 4 Dec). The fixes made
  // here are kept by message, for this screen only.
  const fixedHere = new Map();
  const fixWord = (id) => (word) => { try { localStorage.setItem('logos.tip.fixword', 'done'); } catch { /* private mode */ } for (const t of document.querySelectorAll('.mx-voice-tip')) t.remove(); return openFix({ heard: word,
    say: (t) => note.replaceChildren(typeof t === 'string' ? document.createTextNode(t) : t),
    onLocal: (from, to) => {
      const list = (fixedHere.get(id) || []).filter(([f]) => f.toLowerCase() !== from.toLowerCase());
      if (to) list.push([from, to]);
      fixedHere.set(id, list);
      draw(false);
    } }); };
  const heardWords = (text, id) => fixableWords(applyFixes(text, fixedHere.get(id)), fixWord(id));
  // Once per browser (15 Dec): under a voice message just sent, say that its words can be tapped. It goes for good
  // when a word is first tapped, or three days after it was first shown.
  const TIP_FIX = 'logos.tip.fixword', TIP_FIX_DAYS = 3, TIP_FIX_FRESH = 10 * 60 * 1000;
  const fixTip = (ts) => {
    try {
      const seen = localStorage.getItem(TIP_FIX);
      if (seen === 'done' || Date.now() - ts > TIP_FIX_FRESH) return null;
      if (!seen) localStorage.setItem(TIP_FIX, String(Date.now()));
      else if (Date.now() - Number(seen) > TIP_FIX_DAYS * 86400000) { localStorage.setItem(TIP_FIX, 'done'); return null; }
      return h('div', { class: 'mx-voice-tip' }, 'Tap a word to fix how it is written');
    } catch { return null; }
  };
  // ── A question the agent's own Logos plugin asks (logos-web-confirm, docs/web-confirm.md):
  // an action it holds back until you allow it. It is a message from the agent with org.logos.confirm: { ask: { id,
  // what } } beside its words, which only the plugin can send (a model writes a message's words, never its fields).
  // Allow and Don't send a message of yours with org.logos.confirm: { id, allow }: the id and nothing else, so what a
  // press allows is the plugin's own record, never anything written in the chat. Answered (your press, in this chat's
  // events, or the plugin's "done" after a typed yes or no), or a day old (the plugin forgets it then): no buttons.
  const CONFIRM_KEY = 'org.logos.confirm', CONFIRM_KEEP = 24 * 3600 * 1000;
  const confirmAsk = (ev) => {
    const a = agentIds.has(ev.getSender()) && ev.getType() === 'm.room.message' ? ev.getContent()[CONFIRM_KEY]?.ask : null;
    return a && typeof a.id === 'string' && a.id && typeof a.what === 'string' && a.what ? a : null;
  };
  // ── A side panel the agent made (logos-panel plugin, docs/panels.md): a small notice with org.logos.panel: { id, kind, v }
  // beside its words, which only the plugin can send. Drawn as a chip that opens the panel; trusted only from an agent and
  // only with an id of the shape Logos makes (nothing else is ever fetched or opened). The title is Logos's own, fetched.
  const PANEL_KEY = 'org.logos.panel', PANEL_ID = /^pn_[0-9a-f]{24}$/, PANEL_FRESH = 2 * 60000;
  const PANEL_LABEL = { compare: 'Comparison' };
  const panelChip = (ev, content) => {
    if (!agentIds.has(ev.getSender()) || ev.getType() !== 'm.room.message') return null;
    const f = (content || ev.getContent() || {})[PANEL_KEY];
    return f && typeof f.id === 'string' && PANEL_ID.test(f.id) && typeof f.kind === 'string' ? { id: f.id, kind: f.kind, v: Number.isInteger(f.v) && f.v > 0 ? f.v : 1 } : null;
  };
  const panelInfo = new Map();                         // id -> { title, at } as Logos last said
  function panelChipEl(ev, f, content) {
    const label = PANEL_LABEL[f.kind] || 'Panel';
    const title = h('span', { class: 'mx-panel-chip-title' }, String(content.body || '').replace(/^[^:]{1,20}: /, '').slice(0, 80));
    const upd = h('span', { class: 'mx-panel-chip-upd' });
    const paint = () => {
      const i = panelInfo.get(f.id);
      if (i && i.title) title.textContent = i.title;
      upd.textContent = f.v > 1 ? `Updated ${clockTime((i && i.at) || ev.getTs() / 1000)}` : '';
    };
    const b = h('button', { type: 'button', class: 'mx-panel-chip', 'data-panel': f.id, 'aria-label': `${label}: open the panel`, onclick: () => panels.openChip(f.id) },
      h('span', { class: 'mx-panel-chip-ico', 'aria-hidden': 'true' }, icon(KIND_ICON)),
      h('span', { class: 'mx-panel-chip-text' }, h('span', { class: 'mx-panel-chip-kind' }, label), title, upd),
      h('span', { class: 'mx-panel-chip-go', 'aria-hidden': 'true' }, '›'));
    paint();
    const have = panelInfo.get(f.id);
    if (!have || have.v !== f.v) {
      getJSON(`/api/v2/panels/${f.id}`).then((j) => { panelInfo.set(f.id, { title: String(j.title || ''), at: j.updated_at || 0, v: f.v }); paint(); }).catch(() => {});
    }
    return b;
  }
  // A chip that arrived while the page was open, is the newest, and is under two minutes old opens its panel by itself on a
  // wide screen (panels.autoOpen refuses a phone). The first draw only learns which chips were already there.
  let chipsKnown = null;
  function autoOpenChip(shown, edits) {
    if (!panels) return;
    const chips = shown.filter((ev) => ev.getId() && !ev.getId().startsWith('~') && panelChip(ev, edits.get(ev.getId())));
    const fresh = chips.filter((ev) => chipsKnown && !chipsKnown.has(ev.getId()));
    chipsKnown = new Set([...(chipsKnown || []), ...chips.map((ev) => ev.getId())]);
    const last = chips[chips.length - 1];
    latestPanel = last ? panelChip(last, edits.get(last.getId())).id : null; syncPanelBtn();
    if (last && fresh.includes(last) && Date.now() - last.getTs() < PANEL_FRESH) panels.autoOpen(panelChip(last, edits.get(last.getId())).id);
  }
  // Each question's state in one pass over the events, the last word winning (11 Dec: asked of every message in turn
  // it read the whole room once per question; draw() works it out once and bubbleFor / the keys look it up).
  let confirmStates = null;
  function confirmStatesOf(events) {
    const out = new Map();
    for (const e of events) {
      const f = e.getType() === 'm.room.message' && !e.isRedacted?.() ? e.getContent()[CONFIRM_KEY] : null;
      if (!f) continue;
      if (agentIds.has(e.getSender())) { if (f.done && typeof f.done.state === 'string') out.set(f.done.id, f.done.state); }
      else if (typeof f.allow === 'boolean' && e.status !== 'not_sent') out.set(f.id, f.allow ? 'allowed' : 'declined');
    }
    return out;
  }
  const confirmState = (id) => (confirmStates || confirmStatesOf(eventsNow())).get(id) || '';
  async function answerConfirm(id, allow, buttons) {
    buttons.forEach((b) => { b.disabled = true; });
    const content = { ...(group ? groupMessage(allow ? 'Allowed' : 'Not allowed') : { msgtype: 'm.text', body: allow ? 'Allowed' : 'Not allowed', ...askThis() }),
      [CONFIRM_KEY]: { id, allow } };
    try { if (threadId) await c.sendMessage(room.roomId, threadId, content); else await c.sendMessage(room.roomId, content); }
    catch (e) { buttons.forEach((b) => { b.disabled = false; }); }
  }
  function confirmCard(ev, ask) {
    const state = confirmState(ask.id);
    const what = `${ask.what.slice(0, 200)}.`;
    if (state === 'allowed' || state === 'declined') return h('div', { class: 'mx-confirm done' }, h('span', { class: 'mx-confirm-what' }, `${state === 'allowed' ? 'Allowed' : 'Not allowed'}: ${what}`));
    const words = h('span', { class: 'mx-confirm-what' }, `Needs your yes first: ${what}`);
    if (Date.now() - ev.getTs() > CONFIRM_KEEP) return h('div', { class: 'mx-confirm done' }, words);
    const yes = h('button', { type: 'button', class: 'btn small mx-confirm-allow' }, 'Allow');
    const no = h('button', { type: 'button', class: 'btn quiet small mx-confirm-dont' }, 'Don’t');
    yes.onclick = () => answerConfirm(ask.id, true, [yes, no]);
    no.onclick = () => answerConfirm(ask.id, false, [yes, no]);
    return h('div', { class: 'mx-confirm' }, words, h('div', { class: 'mx-confirm-buttons' }, yes, no));
  }
  function bubbleFor(ev, edits, reactions, inMain, showTime = true, showName = false) {
    const mine = ev.getSender() === me;
    const fromAgent = agentIds.has(ev.getSender());
    const content = revealed(ev.getId(), edits.get(ev.getId()) || ev.getContent());
    const kind = content.msgtype;
    const thread = inMain ? replyMap.get(ev.getId()) : null;
    const job = cronJob(ev);
    if (job && (!inMain || group)) return h('p', { class: 'when mx-thread-start' }, `${jobTitle(job)} · ${when(ev.getTs() / 1000)}`);
    if (job && briefs.has(ev.getId())) {
      // The message itself, under a small label; only a conversation that went on links onwards.
      const turn = bubbleFor(briefs.get(ev.getId()), edits, reactions, false, showTime);
      turn.prepend(h('span', { class: 'mx-job' }, jobTitle(job)));
      const more = (thread?.count || 1) - 1;
      if (more > 0) turn.append(h('a', { class: 'mx-thread-link', href: `${main}/thread/${encodeURIComponent(ev.getId())}` },
        `↳ ${more} repl${more === 1 ? 'y' : 'ies'} · open`));
      return turn;
    }
    if (kind === 'm.notice' && String(content.body || '').startsWith(TITLE_MARK.trim())) {
      // A conversation's title (M3): in the main timeline, a link into it; inside it, its heading.
      const n = thread ? thread.count : 0;
      return inMain
        ? h('a', { class: 'mx-thread-link', href: `${main}/thread/${encodeURIComponent(ev.getId())}` },
          `↳ ${titleOf(ev)}`, h('span', { class: 'when' }, ` · ${n} message${n === 1 ? '' : 's'} · open this conversation`))
        : h('p', { class: 'when mx-thread-start' }, `Started ${when(ev.getTs() / 1000)}`);
    }
    let body, heardText = null;
    const echo = fromAgent ? echoWords(content.body) : null;
    if (ev.isDecryptionFailure && ev.isDecryptionFailure()) body = [h('em', { class: 'when' }, 'Could not decrypt this message (sent before this browser was connected, and not in your key backup).')];
    // Voice notes, images and files open here (22 Nov), decrypted in this browser (media.js).
    else if (kind === 'm.audio') body = [voiceNote(c, content)];
    else if (kind === 'm.image') body = [imageThumb(c, content)];
    else if (kind === 'm.file' || kind === 'm.video') body = [fileCard(c, content, kind)];
    else if (mine && content['org.logos.voice'] && content['org.logos.voice'].seconds > 0) {
      // A voice message: its shape and length, the transcript underneath (each word can be fixed).
      heardText = stripReplyFallback(String(content.body || ''));
      body = [voiceBar(content['org.logos.voice']), h('div', { class: 'mx-voice-words' }, ...heardWords(heardText, ev.getId())), fixTip(ev.getTs())].filter(Boolean);
    } else if (fromAgent && content['org.logos.speaker'] && typeof content['org.logos.speaker'].heard === 'string') {
      // Said through the house speaker (V1.3, logos-speaker-chat): the words heard, then the agent's answer.
      // Who spoke is not known, so it is the agent's message quoting them, never shown as someone's own.
      // "done by Logos" (6 Dec): Logos did it itself, without the agent (a quick command, a timer, a routine).
      const sp = content['org.logos.speaker'], parts = speakerParts(sp, String(content.body || ''), ev.getTs());
      const place = 'at the house speaker', who = typeof sp.who === 'string' && sp.who ? sp.who : '';
      const label = `${who ? `${who} ` : 'Heard '}${parts.asked ? `${parts.asked} ` : ''}${place}${sp.held ? ' · private, not said aloud' : sp.late ? ' · answered here' : ''}`;
      body = [h('div', { class: 'mx-speaker' }, h('span', { class: 'mx-voice-mic', 'aria-hidden': 'true' }, icon(ICONS.mic)),
        h('div', {}, h('span', { class: 'mx-speaker-label' }, label),
          h('q', { class: 'mx-speaker-heard' }, ...heardWords(sp.heard, ev.getId())),
          parts.words ? h('div', { class: 'mx-outcome', 'data-outcome': parts.outcome }, h('span', { class: 'mx-outcome-icon', 'aria-hidden': 'true' }, icon(parts.ic)), parts.words) : null)),
      ...(parts.answer.trim() ? markdown(parts.answer) : [])];
      heardText = sp.heard;
    } else if (confirmAsk(ev)) {
      body = [confirmCard(ev, confirmAsk(ev))];
    } else if (panels && panelChip(ev, content)) {
      body = [panelChipEl(ev, panelChip(ev, content), content)];
    } else if (echo !== null && (kind === 'm.text' || kind === 'm.notice')) {
      // The agent's echo of a voice note (hermes, "Show what it heard": 🎙️ "…"): what it heard, each word can be fixed.
      heardText = echo;
      body = [h('div', { class: 'mx-speaker mx-echo' }, h('span', { class: 'mx-voice-mic', 'aria-hidden': 'true' }, icon(ICONS.mic)),
        h('div', {}, h('span', { class: 'mx-speaker-label' }, 'What it heard'),
          h('q', { class: 'mx-speaker-heard mx-echo-words' }, ...heardWords(echo, ev.getId()))))];
    } else {
      const plainBody = stripReplyFallback(String(content.body || ''));
      const shownBody = fromAgent && ev.getId() === writingId && isWriting() ? settled(plainBody) : plainBody;
      if (shownBody !== plainBody) unsettled = true;
      body = mine ? [plainBody] : markdown(shownBody, panels && ev.getId() ? { onOffers: (ids, id) => panels.fromOffers(ev.getId(), ids, id) } : {});
      // A chat message Logos answered itself, without the agent (6 Dec; the agent's logos-fast-home plugin marks
      // the reply as it sends it): said quietly under it, so it is plain which of the two answered.
      if (fromAgent && content['org.logos.by'] === 'logos') body.push(h('span', { class: 'mx-by-logos' }, 'Done by Logos'));
    }
    const inReplyTo = content['m.relates_to']?.['m.in_reply_to']?.event_id;
    // An agent marks every answer as a reply to the message it answers: a quote of the message just above
    // says nothing, so only a reply to something further up shows one (28 Nov). A person's reply always shows its
    // quote: they chose Reply (2 Dec: a reply to the message just above looked like a new message).
    const justAbove = prevShownId === inReplyTo && fromAgent;
    if (inReplyTo && !justAbove) {
      // The message answered may be further back than the page holds (10 Dec: in a long conversation the quote read
      // "an earlier message"): then it is among the conversation's own messages from the server, or asked for by itself.
      const orig = room.findEventById(inReplyTo) || farReplies.find((e) => e.getId() === inReplyTo) || rootOf(inReplyTo);
      const partOf = typeof content['org.logos.quote'] === 'string' ? snippet(content['org.logos.quote']) : '';
      const what = partOf || (orig ? snippet((edits.get(inReplyTo) || orig.getContent()).body) : 'an earlier message');
      body.unshift(h('button', { type: 'button', class: 'mx-quote', title: 'Show that message', onclick: (e) => {
        e.stopPropagation();
        const el = log.querySelector(`[data-ev="${CSS.escape(inReplyTo)}"]`);
        if (el) { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); el.classList.add('flash'); setTimeout(() => el.classList.remove('flash'), 1200); }
      } }, h('span', { class: 'mx-quote-name' }, orig ? nameOf(orig.getSender()) : ''), h('span', { class: 'mx-quote-text' }, what)));
    }
    const rx = [...(reactions.get(ev.getId()) || [])];
    const seen = mine && rx.some(([k, r]) => ACK.has(k) && r.n > (r.mine ? 1 : 0));
    const chips = rx.filter(([k, r]) => !(mine && ACK.has(k) && !r.mine));
    // "edited" is said of a person's message only: an agent's answer written into the chat as it comes is one message
    // edited every second or two (docs/streaming.md), and its last edit is simply the answer.
    const meta = metaFor(ev, mine, edits.has(ev.getId()) && !fromAgent, showTime && !(group && !mine), seen);
    // "Thinking ›" under a reply only with Settings > Show thinking on (21 Nov: off by default).
    const probs = ev.getSender() === agent.matrix_id && kind === 'm.text' && content.body ? problems.get(plainKey(content.body)) || null : null;
    const think = ev.getSender() === agent.matrix_id && kind === 'm.text' && content.body && (probs || getPref('thinking', false)) ? thinking(String(content.body), probs) : null;
    const srcs = ev.getSender() === agent.matrix_id && kind === 'm.text' && content.body ? sourcesLine(sources.get(plainKey(content.body)) || []) : null;
    const sum = debugSums.has(ev.getId()) ? h('span', { class: 'mx-debug-sum' }, debugSums.get(ev.getId())) : null;
    const canReact = ev.getId() && !ev.getId().startsWith('~') && !(ev.isDecryptionFailure && ev.isDecryptionFailure());
    const bubble = h('div', { class: `msg ${mine ? 'user' : 'assistant'}${mine || fromAgent ? '' : ' person'}`, 'data-ev': ev.getId() || '' }, ...body);
    // Two or more offers in one message (a phone, or a window too narrow for the panel beside): "Compare" under the cards.
    if (panels && fromAgent && ev.getId() && !ev.getId().startsWith('~')) {
      // One link per section of a reply in sections (util.offerSections), else one for the reply; at most 6 offers each.
      const all = [...bubble.querySelectorAll('.md-offer[data-offer]')];
      const parts = offerSections(bubble);
      const sets = parts.some((cs) => new Set(cs.map((b) => b.dataset.offer)).size > 1) ? parts : [all];
      for (const cards of sets) {
        const ids = compareSix([...new Set(cards.map((b) => b.dataset.offer))]);
        if (ids.length > 1) cards[cards.length - 1].after(h('button', { type: 'button', class: 'md-compare-link',
          onclick: (e) => { e.stopPropagation(); panels.openCompare(ev.getId(), ids); } }, 'Compare'));
      }
    }
    if (fromAgent && chatAsPage()) {            // code to copy, a wide table free to scroll on its own
      for (const pre of bubble.querySelectorAll('pre')) {
        const copy = h('button', { type: 'button', class: 'btn quiet small mx-copy', onclick: async (e) => { e.stopPropagation();
          try { await navigator.clipboard.writeText(pre.querySelector('code').textContent); copy.textContent = 'Copied'; } catch (err) { copy.textContent = 'Not copied'; }
          setTimeout(() => { copy.textContent = 'Copy'; }, 1500); } }, 'Copy');
        const box = h('div', { class: 'mx-code' }); pre.replaceWith(box); box.append(copy, pre);
      }
      // 19 Dec ("I have to manually select which parts of the text I want to copy"): words written to be sent somewhere
      // else (a message that is not an email) come in a quote, and each quote has Copy under it: its words as shown, alone.
      if (navigator.clipboard) for (const q of bubble.querySelectorAll('blockquote')) {
        if (q.parentElement.closest('blockquote')) continue;
        const copy = h('button', { type: 'button', class: 'btn quiet small mx-said-copy', onclick: async (e) => { e.stopPropagation();
          try { await navigator.clipboard.writeText(q.innerText.trim()); copy.textContent = 'Copied'; } catch (err) { copy.textContent = 'Not copied'; }
          setTimeout(() => { copy.textContent = 'Copy'; }, 1500); } }, 'Copy');
        const box = h('div', { class: 'mx-said' }); q.replaceWith(box); box.append(q, copy);
      }
      // The same day: the agent set its draft between two rules ("***" above and below) instead, and there was no
      // button. Plain words between one rule and the next (no heading, table or code: those are sections of an
      // answer, not words to send) get Copy as a quote does.
      if (navigator.clipboard) {
        const rules = [...bubble.children].filter((el) => el.tagName === 'HR');
        for (let i = 0; i + 1 < rules.length; i += 1) {
          const part = []; for (let el = rules[i].nextElementSibling; el && el !== rules[i + 1]; el = el.nextElementSibling) part.push(el);
          if (!part.length || !part.every((el) => ['P', 'UL', 'OL'].includes(el.tagName))) continue;
          const words = h('div', { class: 'mx-said-words' });
          const copy = h('button', { type: 'button', class: 'btn quiet small mx-said-copy', onclick: async (e) => { e.stopPropagation();
            try { await navigator.clipboard.writeText(words.innerText.trim()); copy.textContent = 'Copied'; } catch (err) { copy.textContent = 'Not copied'; }
            setTimeout(() => { copy.textContent = 'Copy'; }, 1500); } }, 'Copy');
          const box = h('div', { class: 'mx-said mx-said-ruled' }); part[0].before(box); words.append(...part); box.append(words, copy);
        }
      }
    }
    const text = stripReplyFallback(String(content.body || ''));
    // Long replies fold, but not the newest one while it is the last thing said and under 10 minutes old
    // (23 Nov: a question at the end of a long answer was hidden while it waited on him).
    const fresh = ev === latestShown && Date.now() - ev.getTs() < 10 * 60000;
    // An agent's answer is a page, read whole (9 Dec). It folds only once it is both big and old (the same evening:
    // "long answers should fold eventually ... so that you can scroll easier in the main conversation"): over about
    // 2,500 characters or 40 lines, said more than six hours ago, and no longer the last thing said.
    const lines = text.split('\n').length;
    const bigAndOld = (text.length > 2500 || lines > 40) && ev !== latestShown && Date.now() - ev.getTs() > PAGE_FOLD_AFTER;
    const long = !mine && !fresh && (fromAgent && chatAsPage() ? bigAndOld : (text.length > 700 || lines > 12));
    const folded = long && !unfolded.has(ev.getId());
    if (folded) bubble.classList.add('folded');
    // A long message folds; tap or click the bubble to open it, again to fold it (23 Nov: no "Show all" words).
    if (long) {
      const flip = () => { if (unfolded.has(ev.getId())) unfolded.delete(ev.getId()); else unfolded.add(ev.getId()); draw(false); };
      bubble.classList.add('foldable');
      bubble.setAttribute('role', 'button'); bubble.tabIndex = 0; bubble.setAttribute('aria-expanded', String(!folded));
      bubble.setAttribute('aria-label', folded ? 'Long message, tap to read it all' : 'Long message, tap to fold it');
      bubble.addEventListener('click', (e) => {
        // Folded: a tap opens it. Open: a tap brings the reactions (below), whose row has Fold.
        if (folded && !e.target.closest('a, button') && !String(getSelection())) { e.stopImmediatePropagation(); flip(); }
      });
      bubble.addEventListener('keydown', (e) => { if ((e.key === 'Enter' || e.key === ' ') && e.target === bubble) { e.preventDefault(); flip(); } });
    }
    // A folded message that asks something shows its question under the fold, so it is never missed.
    const asks = folded ? questionsIn(text) : [];
    const turn = h('div', { class: `mx-turn ${mine ? 'me' : 'agent'}${showTime ? '' : ' grouped'}` },
      showName ? h('div', { class: 'mx-head' }, h('span', { class: `mx-sender${fromAgent ? ' bot' : ''}` }, nameOf(ev.getSender())),
        h('span', { class: 'when mx-head-when' }, clockTime(ev.getTs() / 1000))) : null,
      bubble,
      asks.length ? h('div', { class: 'mx-asks', role: 'note' }, h('span', { class: 'mx-asks-label' }, asks.length > 1 ? 'Questions' : 'Question'),
        ...asks.map((q) => h('p', {}, q))) : null,
      chips.length ? h('div', { class: 'mx-reactions' }, chips.map(([k, r]) => h('button', {
        type: 'button', class: `chip mx-react${r.mine ? ' mine' : ''}`, 'aria-pressed': String(!!r.mine),
        title: r.mine ? 'Take your reaction back' : 'React with this too', onclick: () => react(ev, k, r.mine),
      }, `${k}${r.n > 1 ? ` ${r.n}` : ''}`))) : null,
      meta || think || srcs || sum ? h('div', { class: 'mx-foot' }, meta, think, srcs, sum) : null,
      thread ? h('a', { class: 'mx-thread-link', href: `${main}/thread/${encodeURIComponent(ev.getId())}` },
        `↳ ${thread.count} repl${thread.count === 1 ? 'y' : 'ies'} · open this conversation`) : null);
    if (mine && ev.status === 'not_sent') {
      bubble.classList.add('failed');
      const openFail = () => { failMenuFor = failMenuFor === ev ? null : ev; draw(false); };
      bubble.append(h('button', { type: 'button', class: 'mx-failed', 'aria-label': 'Not sent: retry or delete', title: 'Not sent: retry or delete', onclick: (e) => { e.stopPropagation(); openFail(); } }, '!'));
      longPress(bubble, openFail);
      bubble.addEventListener('click', openFail);
      if (failMenuFor === ev) turn.insertBefore(failMenu(ev), bubble.nextSibling);
    }
    if (canReact && !(mine && ev.status === 'not_sent')) {
      const open = () => { pickerFor = pickerFor === ev.getId() ? null : ev.getId(); draw(false); };
      bubble.append(h('button', { type: 'button', class: 'mx-react-open', 'aria-label': 'React to this message', title: 'React', onclick: (e) => { e.stopPropagation(); open(); } }, '☺'));
      // 14 Dec ("hard to copy sections of responses on mobile"): a long press is the phone's own, selecting words to copy,
      // and a tap opens this row. Only a voice message keeps the long press: a tap on one of its words fixes that word.
      if (heardText !== null) longPress(bubble, open);
      // A tap (or click) on the message brings the reactions too (28 Nov), not only ☺ and a long press;
      // not on a link or a button in it, nor when text is being selected to copy.
      bubble.classList.add('tappable');
      bubble.addEventListener('click', (e) => { if (!e.target.closest('a, button, summary, audio, video, img') && !String(getSelection())) open(); });
      if (pickerFor === ev.getId()) turn.insertBefore(pickerOf(ev, new Map(rx.map(([k, r]) => [k, r.mine])), text,
        { name: nameOf(ev.getSender()), fold: long && !folded ? () => { unfolded.delete(ev.getId()); pickerFor = null; draw(false); } : null,
          fix: heardText !== null ? () => { closePicker(); fixWord(ev.getId())(''); } : null }), bubble.nextSibling);
    }
    return turn;
  }

  // 19 Dec ("I received these 3 separate messages"): an agent that writes its answer before each step of the work has
  // each copy sent as a message of its own (a tool call ends the message, docs/streaming.md). Of an agent's messages
  // one after another within two minutes, one whose words the next one starts with is not drawn, and neither is one
  // still being written that so far only repeats the one before it.
  const SAME_GAP = 2 * 60000;
  function onceEach(evs, edits) {
    const words = (ev) => { const c = edits.get(ev.getId()) || ev.getContent(); return c.msgtype === 'm.text' ? stripReplyFallback(String(c.body || '')).trim().replace(/[.!…\s]+$/, '') : ''; };
    const pair = (a, b) => a && b && agentIds.has(a.getSender()) && a.getSender() === b.getSender() && b.getTs() - a.getTs() <= SAME_GAP && b.getTs() >= a.getTs();
    const out = [];
    for (const ev of evs) {
      const prev = out[out.length - 1], w = words(ev), pw = prev ? words(prev) : '';
      if (w && pw && pair(prev, ev)) {
        if (pw.length >= 12 && w.startsWith(pw)) out.pop();                 // said again, whole or with more after it
        else if (pw.startsWith(w)) continue;                                // so far only the same words again
      }
      out.push(ev);
    }
    return out;
  }

  // ── reactions (F35, 22 Nov): a long press on a message (a phone) or its ☺ button (a mouse)
  // opens a row of emoji; a tap sends it as a Matrix reaction, tapping your own again takes it back.
  // Agents only act on reactions to their own approval prompts, so a reaction never starts a reply.
  // The agent hears every reaction at its next turn; 👎 and ❤️ also go into its lessons, and ❓ / 🔁
  // ask it to explain more or try again (logos-reactions, docs/messages.md; /emojis lists them).
  const QUICK = ['👍', '👎', '❤️', '😂', '❓', '🔁'];
  const QUICK_HINT = { '👎': 'Not right: the agent notes it', '❤️': 'Loved it: the agent notes it',
    '❓': 'Ask the agent to explain more', '🔁': 'Ask the agent to try again' };
  async function react(ev, key, mineId) {
    pickerFor = null;
    try {
      if (mineId) { await c.redactEvent(room.roomId, mineId); takenBack.add(mineId); }
      else await c.sendEvent(room.roomId, 'm.reaction', { 'm.relates_to': { rel_type: 'm.annotation', event_id: ev.getId(), key } });
      note.textContent = '';
    } catch (e) { note.textContent = `Reaction not sent: ${e.message}`; }
    draw(false);
  }
  // Which message has its emoji row open; kept here because every new event redraws the chat.
  let pickerFor = null;
  const takenBack = new Set();               // your reactions taken back here, gone from the screen at once
  function closePicker() { if (pickerFor) { pickerFor = null; draw(false); } }
  function pickerOf(ev, have, text, { name = '', fold = null, fix = null } = {}) {
    const row = h('div', { class: 'mx-picker', role: 'menu', 'aria-label': 'React' },
      ...QUICK.map((k) => h('button', { type: 'button', role: 'menuitem', class: have.get(k) ? 'mine' : '', 'aria-label': QUICK_HINT[k] || `React ${k}`, title: QUICK_HINT[k] || '',
        'aria-pressed': String(!!have.get(k)), onclick: () => react(ev, k, have.get(k) || null) }, k)),
      // Reply, Copy and Fold together, in one style, apart from the emoji (28 Nov: on a phone Reply wrapped
      // onto a line of its own, in another colour from Copy).
      h('span', { class: 'mx-picker-actions' },
        h('button', { type: 'button', role: 'menuitem', class: 'mx-act mx-reply', onclick: () => { closePicker(); setReply({ id: ev.getId(), sender: ev.getSender(), name: name || 'them', text: snippet(text) || 'a message', full: stripReplyFallback(text).trim().slice(0, 1000) }); } }, 'Reply'),
        text && navigator.clipboard ? h('button', { type: 'button', role: 'menuitem', class: 'mx-act mx-copy', onclick: async () => {
          closePicker();
          try { await navigator.clipboard.writeText(text.trim()); note.textContent = 'Copied.'; } catch { note.textContent = 'Could not copy.'; }
        } }, 'Copy') : null,
        fix ? h('button', { type: 'button', role: 'menuitem', class: 'mx-act mx-fix', onclick: fix }, 'Fix a word') : null,
        fold ? h('button', { type: 'button', role: 'menuitem', class: 'mx-act mx-fold', onclick: fold }, 'Fold') : null));
    requestAnimationFrame(() => { if (row.isConnected && !row.contains(document.activeElement)) row.querySelector('button')?.focus({ preventScroll: true }); });
    return row;
  }
  const outside = (e) => { if (pickerFor && !e.target.closest('.mx-picker, .mx-react-open, .msg.tappable')) closePicker(); };
  const escape = (e) => { if (e.key === 'Escape') closePicker(); };
  document.addEventListener('pointerdown', outside); document.addEventListener('keydown', escape);
  off.push(() => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', escape); });
  // 19 Dec ("select a specific section in their agent's message to reply to it"): words selected inside one message
  // have Reply under them. The reply quotes those words alone (to the agent too), so "this" needs no explaining.
  const partBtn = h('button', { type: 'button', class: 'btn small mx-part-reply', hidden: true }, 'Reply');
  let part = null, partGone = null;
  const partMsg = (n) => (n && (n.nodeType === 1 ? n : n.parentElement))?.closest?.('.msg[data-ev]') || null;
  function partLook() {
    const sel = window.getSelection?.();
    const words = sel && sel.rangeCount && !sel.isCollapsed ? String(sel).trim() : '';
    const msg = words ? partMsg(sel.anchorNode) : null;
    const id = msg && msg === partMsg(sel.focusNode) && log.contains(msg) ? msg.dataset.ev : '';
    const ev = id && !id.startsWith('~') ? room?.findEventById(id) : null;
    if (!ev) {                                 // a moment's grace: on a phone the tap on Reply can drop the selection first
      clearTimeout(partGone); partGone = setTimeout(() => { part = null; partBtn.hidden = true; }, 250);
      return;
    }
    clearTimeout(partGone);
    part = { id, sender: ev.getSender(), name: nameOf(ev.getSender()) || 'them', words };
    partBtn.hidden = false;
    const rects = sel.getRangeAt(0).getClientRects(), end = rects[rects.length - 1] || sel.getRangeAt(0).getBoundingClientRect();
    const box = log.getBoundingClientRect(), w = partBtn.offsetWidth, hgt = partBtn.offsetHeight;
    const gap = matchMedia('(pointer: coarse)').matches ? 30 : 8;      // clear of a phone's selection handles
    partBtn.style.top = `${Math.round(Math.max(box.top + 4, Math.min(end.bottom + gap, box.bottom - hgt - 4)))}px`;
    partBtn.style.left = `${Math.round(Math.max(8, Math.min(end.right - w, innerWidth - w - 8)))}px`;
  }
  let partDue = 0;
  const partSoon = () => { cancelAnimationFrame(partDue); partDue = requestAnimationFrame(partLook); };
  partBtn.addEventListener('pointerdown', (e) => e.preventDefault());       // the selection and the focus stay as they are
  partBtn.addEventListener('click', () => {
    if (!part) return;
    const p = part; part = null; partBtn.hidden = true; clearTimeout(partGone);
    window.getSelection?.().removeAllRanges();
    closePicker();
    setReply({ id: p.id, sender: p.sender, name: p.name, text: snippet(p.words) || 'a message', full: p.words.slice(0, 1000), part: true });
  });
  document.body.append(partBtn);
  document.addEventListener('selectionchange', partSoon); log.addEventListener('scroll', partSoon, { passive: true });
  off.push(() => { document.removeEventListener('selectionchange', partSoon); cancelAnimationFrame(partDue); clearTimeout(partGone); partBtn.remove(); });
  function longPress(el, fire) {
    let t = null, x = 0, y = 0, held = 0;
    const stop = () => { clearTimeout(t); t = null; };
    el.addEventListener('click', (e) => { if (Date.now() - held < 700 && e.target.closest('.mx-w')) { e.stopPropagation(); e.preventDefault(); } }, true);
    el.addEventListener('pointerdown', (e) => {
      // A heard word (a button: a tap fixes it) still takes the hold (6 Dec: on a phone a voice message of your own,
      // all words, had no way to its row, so no Reply to it); the tap that ends the hold then fixes nothing.
      if (e.pointerType === 'mouse' || e.target.closest('a, button:not(.mx-w), summary')) return;
      x = e.clientX; y = e.clientY; stop();
      t = setTimeout(() => { t = null; held = Date.now(); navigator.vibrate?.(10); fire(); }, 450);
    });
    el.addEventListener('pointermove', (e) => { if (t && Math.hypot(e.clientX - x, e.clientY - y) > 10) stop(); });
    ['pointerup', 'pointercancel', 'pointerleave'].forEach((n) => el.addEventListener(n, stop));
    // On a touch screen the long press is ours: no system menu or word selection on the bubble.
    el.addEventListener('contextmenu', (e) => { if (matchMedia('(pointer: coarse)').matches) e.preventDefault(); });
  }

  // ── the conversations: Main, then threads (newest first, those quiet for 30 days left out) ──────
  function threadsNow() {
    if (!room) return [];
    const since = Date.now() - THREAD_DAYS * 86400000;
    const ids = new Set([...replyMap.keys(), ...listed.keys()]);
    const most = (id, k) => Math.max(replyMap.get(id)?.[k] || 0, listed.get(id)?.[k] || 0);
    // A scheduled message nobody answered is not a conversation: known from the loaded messages (briefs), or, for one
    // only the server listed, from its first message being a job's.
    const brief = (t) => briefs.has(t.id) || (!replyMap.has(t.id) && !!cronJob(t.root));
    const list = [...ids].map((id) => ({ id, root: rootOf(id), count: most(id, 'count'), last: most(id, 'last') }))
      .filter((t) => !t.root?.isDecryptionFailure() && !(brief(t) && t.count <= 1) && t.last >= since)
      // Its first message still on its way: the title it had last time; one never listed waits for it (a scheduled
      // message nobody answered is not a conversation, and only its first message says so). Not to be had: "Conversation".
      .filter((t) => t.root || keptTitles[t.id] || farRoots.get(t.id) === 'failed')
      .map((t) => ({ id: t.id, known: readable(t.root), title: readable(t.root) ? titleOf(t.root) : keptTitles[t.id] || 'Conversation', last: t.last }))
      .sort((a, b) => b.last - a.last);
    let changed = false;
    for (const t of list) if (t.known && keptTitles[t.id] !== t.title) { keptTitles[t.id] = t.title; changed = true; }
    if (Object.keys(keptTitles).length > 60) for (const id of Object.keys(keptTitles)) if (!ids.has(id)) { delete keptTitles[id]; changed = true; }
    if (changed) keep(`chat.titles.${room.roomId}`, keptTitles);
    return list;
  }
  // ── Which conversations hold something you have not seen (9 Dec: "if i'm up to date with luna in my main chat but
  // if i've got unread messages in my daily question conversation, i would like it visible ... a little notification
  // icon next to the conversation title in the chats column"). Matrix's own read mark is one for the whole chat, and
  // opening any conversation moves it past everything, so it cannot say which conversation was read. Logos keeps
  // its own: when you last had each conversation on screen, in this chat's account data on the chat server
  // ("logos.seen": { floor, at: { main | <conversation id>: time } }), so it follows you to your other devices. A
  // conversation is new when someone else's last message in it is later than that, and later than your own last
  // message there. "floor": when this began; nothing before it counts, so the first visit starts clean.
  const SEEN = 'logos.seen';
  const seen = { floor: 0, at: {} };
  let seenTimer = null;
  function seenNow() {
    const got = room?.getAccountData?.(SEEN)?.getContent?.() || {};
    if (got.floor && (!seen.floor || got.floor < seen.floor)) seen.floor = Number(got.floor) || 0;
    for (const [k, v] of Object.entries(got.at || {})) if (Number(v) > (seen.at[k] || 0)) seen.at[k] = Number(v);
    if (!seen.floor) { seen.floor = Date.now(); saveSeen(); }
    return seen;
  }
  function saveSeen() {
    if (!room || !c.setRoomAccountData || seenTimer) return;
    seenTimer = setTimeout(() => {
      seenTimer = null;
      if (!alive) return;
      const since = Date.now() - THREAD_DAYS * 86400000;      // a conversation gone from the list is forgotten
      for (const k of Object.keys(seen.at)) if (k !== 'main' && seen.at[k] < since) delete seen.at[k];
      c.setRoomAccountData(room.roomId, SEEN, { floor: seen.floor, at: { ...seen.at } }).catch(() => {});
    }, 600);
  }
  off.push(() => clearTimeout(seenTimer));
  // Someone else's last message in each conversation, and yours: { other, mine }. Main: the messages in no conversation,
  // and a scheduled message nobody answered (it is shown in Main, not as a conversation).
  function lastIn(key) {
    if (key !== 'main') {
      const a = replyMap.get(key), b = listed.get(key);
      return { other: Math.max(a?.other || 0, b?.other || 0), mine: Math.max(a?.mine || 0, b?.mine || 0) };
    }
    let other = 0, mine = 0;
    for (const e of room.getLiveTimeline().getEvents()) {
      if (e.getType() !== 'm.room.message' || e.isRedacted?.() || e.getContent()['m.relates_to']?.rel_type === 'm.replace') continue;
      const r = e.threadRootId, inMain = !r || r === e.getId() || (briefs.get(r) === e && (replyMap.get(r)?.count || 1) <= 1);
      if (!inMain || e.getContent().msgtype === 'm.notice' || cronJob(e)) continue;
      if (e.getSender() === me) mine = Math.max(mine, e.getTs()); else other = Math.max(other, e.getTs());
    }
    return { other, mine };
  }
  const here = () => (group || isNew ? null : threadId || 'main');
  const isUnread = (key) => {
    if (group || !room) return false;
    const s = seenNow(), l = lastIn(key);
    return l.other > Math.max(s.floor, s.at[key] || 0, l.mine);
  };
  // How many messages from someone else an unread conversation holds since it was last seen, of those the page has (a
  // conversation only listed by the server has none here): at least 1, since isUnread() said so.
  function unreadCount(key) {
    const s = seenNow(), mark = Math.max(s.floor, s.at[key] || 0, lastIn(key).mine);
    let n = 0;
    for (const e of room.getLiveTimeline().getEvents()) {
      if (e.getType() !== 'm.room.message' || e.isRedacted?.() || e.getSender() === me || e.getTs() <= mark || e.getContent()['m.relates_to']?.rel_type === 'm.replace') continue;
      const r = e.threadRootId, inMain = !r || r === e.getId() || (briefs.get(r) === e && (replyMap.get(r)?.count || 1) <= 1);
      if (key === 'main' ? inMain && e.getContent().msgtype !== 'm.notice' && !cronJob(e) : r === key && r !== e.getId()) n++;
    }
    return Math.max(1, n);
  }
  // The conversation on screen has been seen, up to its last message. Only while the page is on screen.
  function markSeen() {
    const key = here();
    if (!key || !room || document.visibilityState !== 'visible') return;
    const s = seenNow(), l = lastIn(key);
    if (l.other > (s.at[key] || 0) && l.other > s.floor) { s.at[key] = l.other; saveSeen(); }
  }
  // Which conversation an opening lands on (no conversation named): of those holding something unread, by the marks the dots
  // go by (isUnread), the one whose newest message from someone else is the latest; Main counts as one of them. Nothing unread, or
  // the chat muted (chat-mute.js: a mute is the whole chat's, and is about its alerts, so it does not pull anywhere): null, Main.
  // Waits for the server's list of conversations (those the page holds no messages of); giveUp ends the wait at OPEN_WAIT from
  // the start, or at a touch.
  async function chooseOpening(listAsked) {
    if (!room || muteOf(room.roomId)) return null;
    await Promise.race([listAsked, engagedP]);
    if (engaged) return null;
    replyMap = threadReplies();
    return newestOf(['main', ...threadsNow().map((t) => t.id)].filter(isUnread));
  }
  // (A scheduled message nobody answered is Main here, as it is in the list; an alert's own thread id for one may still open it as a
  // thread: chat-open.js.)
  // Of these conversations (all unread), the thread holding the newest message from someone else (Main counts: it wins ties and
  // gives null).
  function newestOf(keys) {
    let best = null;
    for (const k of keys) {
      const at = lastIn(k).other;
      if (!best || at > best.at || (at === best.at && k === 'main')) best = { k, at };
    }
    return best && best.k !== 'main' ? best.k : null;
  }
  const convList = h('div', { class: 'convs' });
  let listsSig = '', hintSig = '', hintKey = null, listsDrawn = false;
  // The hint is never older than what the person saw live: stamped when a push for this chat reaches the page, and on leaving it.
  const stampHint = () => { if (room && !group && !isNew && !choosing && listsDrawn) keepHint(agent.name, room.roomId, hintKey, true); };
  const onWorker = (e) => { if (e.data && e.data.type === 'logos-push' && room && e.data.room === room.roomId && document.visibilityState === 'visible') stampHint(); };
  if (navigator.serviceWorker) { navigator.serviceWorker.addEventListener('message', onWorker); off.push(() => navigator.serviceWorker.removeEventListener('message', onWorker)); }
  off.unshift(() => { try { stampHint(); } catch (e) { /* left before the lists were first drawn */ } });
  function drawLists() {
    const list = threadsNow();
    markSeen();
    // Which conversations hold something new, worked out once (11 Dec: each lastIn('main') reads the whole room). The
    // lists are drawn again only when what they show changed: every event used to rebuild the chips and read their layout.
    const unread = new Map(['main', ...list.map((t) => t.id)].map((k) => [k, isUnread(k)]));
    // Main's own time: its agent's row has the ⋯ where its time was while this chat is open, so the list says it.
    const mainIn = lastIn('main'), mainLast = Math.max(mainIn.other, mainIn.mine);
    // A conversation with something new says how many (22 Dec: a count where its time was, so it is plain there is something to open).
    const counts = new Map([...unread].filter(([, on]) => on).map(([k]) => [k, unreadCount(k)]));
    const sig = JSON.stringify([threadId, isNew, new Date().toDateString(), mainLast, list.map((t) => [t.id, t.title, t.last]), [...unread], [...counts]]);
    // Kept on this device for the next opening (chat-open.js): where the newest unread message is, worked out when the lists change.
    // (Also when Main's newest message from someone else changes: it can then win over a thread's.)
    const hs = `${sig}|${mainIn.other}`;
    if (hs !== hintSig) { hintSig = hs; hintKey = newestOf([...unread].filter(([, on]) => on).map(([k]) => k)); }
    if (onThisChat()) listsDrawn = true;
    if (!group && !isNew && !choosing && onThisChat()) keepHint(agent.name, room.roomId, hintKey);      // (not by a chat the person has already left while it was starting)
    if (sig === listsSig) return;
    listsSig = sig;
    const dot = (key, on) => (!on && unread.get(key) ? h('span', { class: 'conv-new', role: 'img', 'aria-label': 'New messages', title: 'New messages' }) : null);
    // A row ends in its time (a list's time: the time today, else the date, as on the rows above it), or, with something new, in the count.
    const count = (key, on) => { if (on || !unread.get(key)) return null; const n = counts.get(key) || 1, words = n === 1 ? '1 new message' : `${n} new messages`;
      return h('span', { class: 'conv-new conv-count', role: 'img', 'aria-label': words, title: words }, String(n)); };
    const link = (href, title, last, on, key) => { const d = count(key, on); return h('a', { href, class: `conv-link${d ? ' unread' : ''}`, 'aria-current': on ? 'true' : null },
      h('span', { class: 'conv-title' }, title), d || h('span', { class: 'when' }, last ? listWhen(last / 1000) : '')); };
    convList.replaceChildren(link(main, 'Main conversation', mainLast, !threadId && !isNew, 'main'),
      ...list.map((t) => link(`${main}/thread/${encodeURIComponent(t.id)}`, t.title, t.last, t.id === threadId, t.id)));
    const chip = (href, label, on, extra, title = label, key = null) => { const d = key ? dot(key, on) : null; return h('a', { href, class: `mx-chip${on ? ' on' : ''}${extra || ''}${d ? ' unread' : ''}`, role: 'tab', 'aria-selected': String(!!on), title }, h('span', { class: 'chip-text' }, label), d); };
    // On a phone (10 Dec: "how difficult it is for a mobile user to access other chats with the constrained width"): the
    // list of every conversation (☰) and a new one (+) are two small buttons that stay at the start of the row, in the
    // main conversation as in any other; the conversations take the rest, in a strip that scrolls sideways on its own,
    // fading at whichever edge has more; the one you are in is scrolled into view.
    const panel = sideBits.convBtn ? h('button', { type: 'button', class: 'mx-chip panel', 'aria-label': 'All conversations', title: 'All conversations',
      onclick: () => sideBits.convBtn.click() }, h('span', { 'aria-hidden': 'true' }, '☰')) : null;
    // A dot on ☰ while another conversation holds something new: its own chip may be scrolled out of the row (10 Dec:
    // "how will users know that a notification is waiting in a specific thread").
    const cur = here();
    if (panel && ['main', ...list.map((t) => t.id)].some((k) => k !== cur && unread.get(k))) {
      panel.classList.add('unread'); panel.setAttribute('aria-label', 'All conversations, new messages');
      panel.append(h('span', { class: 'conv-new', 'aria-hidden': 'true' }));
    }
    const topics = h('div', { class: 'mx-topics' }, chip(main, 'Main', !threadId, '', 'Main conversation', 'main'),
      ...list.map((t) => chip(`${main}/thread/${encodeURIComponent(t.id)}`, t.title, t.id === threadId, '', t.title, t.id)));
    const edges = () => {
      const more = topics.scrollWidth - topics.clientWidth;
      topics.classList.toggle('more-left', topics.scrollLeft > 2);
      topics.classList.toggle('more-right', more - topics.scrollLeft > 2);
    };
    topics.addEventListener('scroll', edges, { passive: true });
    const add = chip(`${main}/thread/new`, '+', isNew, ' add', 'New chat');
    add.setAttribute('aria-label', 'New chat');
    // The strip stays where it was scrolled to in the row shown until now (the one kept from the conversation left).
    const was = chipsRow.querySelector('.mx-topics')?.scrollLeft || 0;
    chipsRow.replaceChildren(...[panel, add, topics].filter(Boolean));   // never the word "null" (30 Nov)
    topics.scrollLeft = was;
    const keep = () => { if (!group) chipsKept.set(agent.name, { html: chipsRow.innerHTML, left: topics.scrollLeft }); };
    topics.addEventListener('scroll', keep, { passive: true });
    requestAnimationFrame(() => {
      const on = topics.querySelector('.mx-chip.on');
      if (on && (on.offsetLeft < topics.scrollLeft || on.offsetLeft + on.offsetWidth > topics.scrollLeft + topics.clientWidth)) {
        const left = Math.max(0, on.offsetLeft + on.offsetWidth - topics.clientWidth);   // (.mx-topics is positioned)
        if (document.documentElement.dataset.anim === 'off' || !topics.scrollTo) topics.scrollLeft = left; else topics.scrollTo({ left, behavior: 'smooth' });
      }
      edges(); keep();
    });
  }

  // The events of what is on screen: the main timeline, or one thread (its first message, then the replies).
  function eventsNow() {
    const held = keepMine(room.getLiveTimeline().getEvents());
    if (!threadId || isNew) return held;
    const have = new Set(held.map((e) => e.getId()));
    const far = farReplies.filter((e) => !have.has(e.getId()));
    const all = far.length ? [...far, ...held].sort((a, b) => a.getTs() - b.getTs()) : held;
    const rootEv = all.find((e) => e.getId() === threadId) || rootOf(threadId);
    // A reaction, an edit or a take-back carries no conversation of its own (the library gives it none), so the ones
    // about a message of this conversation come along (3 Dec: a 👍 inside a conversation was sent and never shown).
    const farIds = new Set(far.map((e) => e.getId()));
    const here = new Set([threadId, ...all.filter((e) => e.threadRootId === threadId || farIds.has(e.getId())).map((e) => e.getId())]);
    const about = (e) => {
      if (e.getType() === 'm.room.redaction') return true;
      const rel = e.getContent()['m.relates_to'] || e.getWireContent()?.['m.relates_to'];
      return !!rel && (rel.rel_type === 'm.annotation' || rel.rel_type === 'm.replace') && here.has(rel.event_id);
    };
    return [rootEv, ...all.filter((e) => e.getId() !== threadId && (e.threadRootId === threadId || farIds.has(e.getId()) || about(e)))].filter(Boolean);
  }
  // What you sent from this page stays on it (1 Dec: a message to an agent went from the chat as it was sent, and
  // came back only after a refresh; the server had it, the agent answered it). The library's own copy of each one is kept
  // for 30 minutes; one that is missing from the room's timeline (and not there under its id or its send id) is put
  // back where its time puts it, and the server is told why (gateway.log: resynced=own-lost-…) to find the cause.
  const mineSent = new Map();                // the send's id (txn) or event id -> the library's event
  function keepSent(ev) {
    if (!ev || !room || ev.getRoomId?.() !== room.roomId || ev.getSender?.() !== me || ev.getType?.() === 'm.room.redaction') return;
    const k = ev.getTxnId?.() || ev.getUnsigned?.()?.transaction_id || ev.getId();
    if (k && !mineSent.has(k)) mineSent.set(k, ev);
  }
  const lostNoted = new Set();
  function keepMine(all) {
    if (!mineSent.size) return all;
    const ids = new Set(), txns = new Set();
    for (const e of all) { ids.add(e.getId()); const t = e.getTxnId?.() || e.getUnsigned?.()?.transaction_id; if (t) txns.add(t); }
    const back = [];
    for (const [k, ev] of mineSent) {
      if (Date.now() - ev.getTs() > 30 * 60000 || ev.status === 'cancelled' || ev.isRedacted?.()) { mineSent.delete(k); continue; }
      if (all.includes(ev) || ids.has(ev.getId()) || txns.has(k)) continue;
      // Only what the server has: a failed message you deleted, or one sent again as a new one, stays gone.
      if (ev.status && ev.status !== 'sent') continue;
      back.push(ev);
      if (!lostNoted.has(k)) {
        lostNoted.add(k);
        const why = `${room.findEventById?.(ev.getId()) ? 'other-timeline' : 'not-in-room'}-${String(ev.status || 'sent').replace(/[^a-z]/g, '')}`;
        fetch(`/api/v2/me?resynced=own-lost-${why}`, { credentials: 'same-origin' }).catch(() => {});
      }
    }
    if (!back.length) return all;
    return [...all, ...back].sort((a, b) => a.getTs() - b.getTs());
  }
  // Replies per thread, from each message's thread mark (m.relates_to rel_type m.thread).
  function threadReplies() {
    const n = new Map();
    briefs = new Map();
    if (group) return n;
    for (const e of room.getLiveTimeline().getEvents()) {
      const r = e.threadRootId;
      if (r && r !== e.getId() && e.getType() === 'm.room.message') {
        const was = n.get(r), theirs = e.getSender() !== me, edit = e.getContent()['m.relates_to']?.rel_type === 'm.replace';
        n.set(r, { count: (was?.count || 0) + 1, last: e.getTs(),
          other: theirs && !edit ? e.getTs() : was?.other || 0, mine: theirs ? was?.mine || 0 : e.getTs() });
        const root = rootOf(r);
        if (!briefs.has(r) && cronJob(root) && e.getSender() === root.getSender()) briefs.set(r, e);
      }
    }
    return n;
  }

  // What a message's bubble is drawn from (11 Dec): the chat is no longer rebuilt whole on every event, only the bubbles
  // whose key changed. Anything bubbleFor() reads must be here, or its bubble stays as it was. A bubble that is being
  // written (its words come a few at a time) has no key and is drawn at every draw. The key only reads: it never calls revealed(), rootOf() or bubbleFor(),
  // which start things (the reveal's steps, a fetch, an unsettled mark).
  const objNo = new WeakMap();
  let objNext = 0;
  const objId = (o) => { if (!o || typeof o !== 'object') return 0; let n = objNo.get(o); if (!n) objNo.set(o, n = ++objNext); return n; };
  const SEP = '\u0001';
  // What every bubble depends on alike: when it changes, all of them are drawn again.
  const drawSig = () => [chatAsPage(), !!getPref('thinking', false), problemsVer, new Date().toDateString()].join(SEP);
  function rowKey(ev, d, showTime, showName, prevId, now) {
    const id = ev.getId() || '';
    if ((flow && flow.id === id) || (writingId === id && isWriting())) return null;
    const sender = ev.getSender(), mine = sender === me;
    const content = d.edits.get(id) || ev.getContent() || {};
    const rx = d.reactions.get(id), age = now - ev.getTs();
    const k = [id, ev.getType(), objId(content), ev.isDecryptionFailure?.() ? 'x' : '', ev.status || '', ev.getTs(),
      showTime ? 't' : '', showName ? `n${nameOf(sender)}` : '', ev === latestShown ? 'L' : '',
      `${age < 10 * 60000 ? 1 : 0}${age > PAGE_FOLD_AFTER ? 1 : 0}${age > CONFIRM_KEEP ? 1 : 0}`,
      unfolded.has(id) ? 'u' : '', pickerFor === id ? 'p' : '', failMenuFor === ev ? 'f' : '',
      rx ? [...rx].map(([e, r]) => `${e}${r.n}${r.mine || ''}`).join(',') : '',
      d.inMain ? (replyMap.get(id)?.count || 0) : '', debugSums.get(id) || '',
      mine ? fromWhere(ev) : '', (fixedHere.get(id) || []).join('|')];
    const to = content['m.relates_to']?.['m.in_reply_to']?.event_id;
    if (to) {
      const orig = room.findEventById(to) || farReplies.find((e) => e.getId() === to) || farRoots.get(to);
      const o = orig && typeof orig === 'object' ? orig : null;
      k.push(`q${to}`, prevId === to ? 'a' : '', o ? `${objId(d.edits.get(to) || o.getContent())}${nameOf(o.getSender())}` : String(orig || ''));
    }
    const ask = confirmAsk(ev);
    if (ask) k.push(`c${confirmState(ask.id)}`);
    if (d.inMain && !group && cronJob(ev) && briefs.has(id)) k.push(`b${rowKey(briefs.get(id), { ...d, inMain: false }, showTime, false, prevId, now) ?? `~${++objNext}`}`);
    return k.join(SEP);
  }

  let drawnOnce = false;
  // What is drawn, kept for the next opening (above), a moment after the last draw.
  let keepTimer = 0;
  const keepLogSoon = () => { if (isNew) return; clearTimeout(keepTimer); keepTimer = setTimeout(() => { if (alive && log.isConnected) keepLog(logKey(agent, threadId, group), log); }, 1500); };
  off.push(() => clearTimeout(keepTimer));
  let drawn = null;                          // what draw() last drew with, for growAnswer(): { edits, reactions, inMain, rows, list, shown }
  const drawStats = { full: 0, patched: 0, built: 0 };
  // The next draw builds every bubble (11 Dec): after Earlier messages, a reset of the timeline, a sync after a break, a
  // jump to a message; anything the keys cannot be trusted for.
  let fullNext = false;
  // Pinned to the newest message (23 Nov: on a desktop a chat opened short of the bottom, as images,
  // folds and the fade-in grew it after the first scroll): while pinned, anything that makes the log taller
  // keeps it at the bottom; scrolling up unpins it, coming back down pins it again.
  let pinned = true;
  // Opened at one message (#/chat/…?event=<id>: a tapped phone alert or Notifications item, 4 Dec): the chat goes
  // back through the room until that message is in it (jumpTo), shows it in the middle, lit for 2 s, and holds it there
  // while anything arrives or grows (no jump to the bottom) until the person scrolls, taps or writes.
  const jumpId = jumpEvent();
  let holding = null, flashUntil = 0;
  const heldEl = () => (holding ? log.querySelector(`[data-ev="${CSS.escape(holding)}"], [data-evs~="${CSS.escape(holding)}"]`) : null);
  const centreHeld = () => {
    const el = heldEl();
    if (!el) return;
    const top = el.getBoundingClientRect().top - log.getBoundingClientRect().top;
    // In the middle; one taller than the list starts at its top.
    log.scrollTop += top - Math.max(8, (log.clientHeight - el.offsetHeight) / 2);
  };
  const letGo = () => { if (!holding) return; holding = null; pinned = log.scrollHeight - log.scrollTop - log.clientHeight < 80; };
  for (const k of ['wheel', 'touchstart', 'pointerdown', 'keydown']) log.addEventListener(k, letGo, { passive: true });
  const toBottom = () => { if (holding) centreHeld(); else if (pinned) log.scrollTop = log.scrollHeight; };
  // Scrolled down from the top, the top edge fades (28 Nov: in the group the oldest line looked cut off under the header).
  log.addEventListener('scroll', () => { pinned = !holding && log.scrollHeight - log.scrollTop - log.clientHeight < 80; log.classList.toggle('fade-top', log.scrollTop > 4); }, { passive: true });
  log.addEventListener('load', toBottom, true);                       // an image or a video arriving
  const logGrows = new MutationObserver(() => requestAnimationFrame(toBottom));
  logGrows.observe(log, { childList: true, subtree: true });
  // The list's scroll bar width, so the message column's right edge meets the box's (app.css --sb, 28 Nov).
  const measureBar = () => log.closest('section.chat')?.style.setProperty('--sb', `${Math.max(0, log.offsetWidth - log.clientWidth)}px`);
  const logResize = new ResizeObserver(() => { measureBar(); toBottom(); });
  logResize.observe(log);
  off.push(() => { logGrows.disconnect(); logResize.disconnect(); });
  // The placeholder bubble for a recording being turned into words (voicing).
  const voicingTurn = () => h('div', { class: 'mx-turn me voicing' },
    h('div', { class: 'msg user' }, voiceBar(voicing), h('div', { class: 'mx-voice-words wait' }, 'Turning it into words…')));
  // One message drawn: what bubbleFor() needs from the row and from the draw it belongs to.
  function buildRow(r, d) {
    if (r.kind !== 'msg') {                      // an AI computer line or a day mark
      drawStats.built += 1;
      return h('div', { class: `mx-event ${r.kind}`, role: 'note', 'data-evs': r.evs || null }, h('span', {}, r.text));
    }
    prevShownId = r.prev;
    drawStats.built += 1;
    return bubbleFor(r.ev, d.edits, d.reactions, d.inMain, r.showTime, r.showName);
  }
  // Read: tell Matrix this chat has been read up to its newest message (as Element X does), so it
  // leaves Notifications here and on the phone (21 Nov). Only while the page is on screen.
  function markRead() {
    const newest = [...room.getLiveTimeline().getEvents()].reverse().find((e) => e.getId() && !e.getId().startsWith('~') && e.getSender() !== me);
    if (document.visibilityState === 'visible') clearRoom(room.roomId);   // its phone notification, if any (F37)
    if (newest && newest.getId() !== lastReceipt && document.visibilityState === 'visible') {
      lastReceipt = newest.getId();
      c.sendReadReceipt(newest).catch(() => { lastReceipt = null; });
    }
  }
  // What follows a draw of the messages: the "is thinking" line and what goes with it (Send or Stop, the pulse, the
  // debug details), and the read-out of how long the agent has been at it. Not drawing, so also run alone when only
  // typing changed.
  function afterDraw(shown) {
    // Still waiting for the agent when the newest message is yours.
    const last = shown[shown.length - 1];
    // (a conversation's title notice is not a message waiting for an answer)
    // Waiting for the agent: your newest readable message, under 15 minutes old, that is not a conversation's
    // opening (its title notice, or a message whose thread already has replies).
    const waitingOnAgent = !!(last && last.getSender() === me && last.status !== 'not_sent' && !last.isDecryptionFailure()
      && String(last.getContent().body || '').trim().toLowerCase() !== '/stop'      // a Stop is not a question waiting
      && last.getContent().msgtype !== 'm.notice' && !replyMap.has(last.getId()) && Date.now() - last.getTs() < 15 * 60000
      && (!group || (last.getContent()['m.mentions']?.user_ids || []).some((id) => agentIds.has(id))));
    const wasWorking = !thinkingRow.hidden;
    thinkingRow.hidden = !waitingOnAgent && !typing;
    syncWriting();
    syncWorking();
    syncSend();
    if (wasWorking && thinkingRow.hidden || !debugAsked) askDebug();
    if (wasWorking && thinkingRow.hidden) setTimeout(() => { if (alive) askProblems(); }, 1500);      // once its turn is written down
    else if (!problemsAt) askProblems();
    if (wasWorking !== !thinkingRow.hidden && shown.some((e) => e.getSender() === me && e.status === 'sent')) setTimeout(() => redraw(), 0);
    askedAt = waitingOnAgent ? last.getTs() : (typing ? askedAt || Date.now() : 0);
    progress();
  }
  // Every bubble built and the list laid out from nothing: the first draw, and the way back whenever the keyed draw
  // below meets something it did not expect.
  function drawAll(rows, d) {
    const older = threadId ? null : h('button', { type: 'button', class: 'linkish mx-older', onclick: async (e) => {
      e.target.textContent = 'Loading…'; await c.scrollback(room, 30); fullNext = true; draw(false);
    } }, 'Earlier messages');
    for (const r of rows) r.el = buildRow(r, d);
    confirmStates = null;
    const tail = voicing ? voicingTurn() : null;
    log.replaceChildren(...(older ? [older] : []), ...(rows.length ? rows.map((r) => r.el) : [none('Nothing said here yet.')]), ...(tail ? [tail] : []));
    return { older, voicingEl: tail };
  }
  // The keyed draw (11 Dec): a bubble whose key is the one it was drawn with stays the same element; the others are
  // built, and the list is put in order around them. The place being read stays where it is when something above it
  // grew or shrank (done here, not left to the browser: Safari on a phone does not keep it). Returns what drawAll()
  // returns, or null when the list is not as expected (the caller then draws everything).
  function patchLog(was, rows, d, stick, atBottom) {
    const older = threadId ? null : was.older;
    if (older && log.firstChild !== older) return null;
    for (const r of rows) {
      const o = was.rows.get(r.id);
      if (o && o.el && o.el.parentNode === log && r.key !== null && o.key === r.key && o.ev === r.ev) r.el = o.el;
    }
    let anchor = null, anchorTop = 0;
    if (!stick && !atBottom && !holding) {
      const top = log.getBoundingClientRect().top;
      for (const r of rows) if (r.el) { const b = r.el.getBoundingClientRect(); if (b.bottom > top) { anchor = r.el; anchorTop = b.top; break; } }
    }
    for (const r of rows) if (!r.el) r.el = buildRow(r, d);
    confirmStates = null;
    const tail = voicing ? (was.voicing === voicing && was.voicingEl ? was.voicingEl : voicingTurn()) : null;
    const keep = new Set(rows.map((r) => r.el));
    for (const n of [...log.childNodes]) if (n !== older && n !== tail && !keep.has(n)) n.remove();
    let at = older ? older.nextSibling : log.firstChild;
    for (const r of rows) { if (r.el === at) at = at.nextSibling; else log.insertBefore(r.el, at); }
    if (tail && log.lastChild !== tail) log.append(tail);
    if (log.childNodes.length !== (older ? 1 : 0) + rows.length + (tail ? 1 : 0)) return null;
    if (anchor && anchor.isConnected) { const moved = anchor.getBoundingClientRect().top - anchorTop; if (Math.abs(moved) >= 1) log.scrollTop += moved; }
    return { older, voicingEl: tail };
  }
  // (11 Dec) counted on the list itself for the screen checks (checks/chat_keeps_bubbles.mjs): draws of each kind, bubbles
  // built, and how long the last draw took.
  function noteDraw(t0) {
    log.dataset.drawFull = String(drawStats.full); log.dataset.drawPatched = String(drawStats.patched);
    log.dataset.drawBuilt = String(drawStats.built); log.dataset.drawMs = (performance.now() - t0).toFixed(1);
  }
  function draw(stick) {
    if (!room || !alive || choosing) return;
    const t0 = performance.now();
    if (!drawnOnce) { drawnOnce = true; if (log.classList.contains('mx-kept')) log.classList.remove('mx-kept'); else reveal(log); }
    keepLogSoon();
    const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
    const events = eventsNow();
    replyMap = threadReplies();
    drawLists();
    const edits = new Map(), reactions = new Map();
    // Reactions taken back (23 Nov: tapping his own 🔁 sent the take-back 13 times, each accepted,
    // and the chip stayed: in an encrypted room the library does not always mark the reaction as
    // redacted). So every redaction in the room counts, and your own counts at once (takenBack).
    const gone = new Set(takenBack);
    for (const ev of events) if (ev.getType() === 'm.room.redaction') {
      const id = ev.event?.redacts || ev.getContent()?.redacts || ev.getAssociatedId?.();
      if (id) gone.add(id);
    }
    for (const ev of events) {
      const rel = ev.getContent()['m.relates_to'] || ev.getWireContent()?.['m.relates_to'];
      if (ev.getType() === 'm.room.message' && ev.getContent()['m.new_content'] && rel?.rel_type === 'm.replace') edits.set(rel.event_id, ev.getContent()['m.new_content']);
      if (ev.getType() === 'm.reaction' && rel?.rel_type === 'm.annotation' && !ev.isRedacted() && !gone.has(ev.getId())) {
        // Per message: each emoji, how many, and your own reaction's id (so tapping it again takes it back).
        const map = reactions.get(rel.event_id) || new Map();
        const r = map.get(rel.key) || { n: 0, mine: null };
        r.n += 1; if (ev.getSender() === me && ev.getId() && !ev.getId().startsWith('~')) r.mine = ev.getId();
        map.set(rel.key, r); reactions.set(rel.event_id, map);
      }
    }
    const inMain = !threadId;
    const said = events.filter((ev) => (ev.getType() === 'm.room.message' || (ev.isEncrypted() && ev.isDecryptionFailure()))
      && !(ev.getContent()['m.relates_to']?.rel_type === 'm.replace') && !ev.isRedacted()
      && (!inMain || group || !ev.threadRootId || ev.threadRootId === ev.getId()));
    const shown = onceEach(said, edits);
    if (isNew) { drawn = null; log.replaceChildren(none('A new chat.')); return; }
    if (threadId) { const t = rootOf(threadId); convTitle.textContent = readable(t) ? titleOf(t) : keptTitles[threadId] || 'Conversation'; }
    latestShown = shown[shown.length - 1] || null;
    autoOpenChip(shown, edits);
    debugSums = sumsFor(shown);
    const d = { edits, reactions, inMain };
    confirmStates = confirmStatesOf(events);
    const now = Date.now();
    const seq = rowsOf(shown, group ? events.filter((ev) => ev.getType() === FOLLOW_TYPE && !ev.isRedacted?.()) : []);
    const rows = seq.map((it, i) => {
      if (it.kind === 'day') return { id: `day:${it.key}`, kind: 'day', ev: null, text: it.text, key: `day:${it.key}:${it.text}`, el: null };
      if (it.kind === 'ai') { const id = it.ev.getId() || ''; return { id, kind: 'ai', ev: it.ev, text: it.text, evs: it.evs, key: `ai:${id}:${it.text}`, el: null }; }
      const ev = it.ev;
      // An AI computer line or a day mark is a break: the run before it ends, the one after it starts again.
      const next = seq[i + 1] && seq[i + 1].kind === 'msg' ? seq[i + 1].ev : null;
      const showTime = !next || next.getSender() !== ev.getSender() || next.getTs() - ev.getTs() > 5 * 60000;
      // In a group, who said it: once at the start of each run of someone else's messages.
      const prev = seq[i - 1] && seq[i - 1].kind === 'msg' ? seq[i - 1].ev : null;
      const showName = !!group && ev.getSender() !== me && (!prev || cronJob(prev) || prev.getSender() !== ev.getSender() || ev.getTs() - prev.getTs() > 5 * 60000);
      const prevId = prev ? prev.getId() : null;
      return { id: ev.getId() || '', kind: 'msg', ev, showTime, showName, prev: prevId, key: rowKey(ev, d, showTime, showName, prevId, now), el: null };
    });
    // Anything out of the ordinary draws every bubble, as the page always did: a first draw, a list that was or is empty,
    // the same message twice, a list that is not as the last draw left it.
    const sig = drawSig(), was = drawn;
    let made = null;
    const full = fullNext || !was || !was.list || was.sig !== sig || !rows.length || !was.list.length || new Set(rows.map((r) => r.id)).size !== rows.length;
    fullNext = false;
    if (!full) { try { made = patchLog(was, rows, d, stick, atBottom); } catch (e) { made = null; } }
    if (made) drawStats.patched += 1; else { made = drawAll(rows, d); drawStats.full += 1; }
    drawn = { ...d, rows: new Map(rows.map((r) => [r.id, r])), list: rows, shown, sig, older: made.older, voicing, voicingEl: made.voicingEl };
    confirmStates = null;
    markRead();
    afterDraw(shown);
    noteDraw(t0);
    if (holding) {
      const el = heldEl();
      if (el && Date.now() < flashUntil) el.classList.add('flash', 'jumped');
      centreHeld(); requestAnimationFrame(toBottom);
    } else if (stick || atBottom) { pinned = true; log.scrollTop = log.scrollHeight; requestAnimationFrame(toBottom); }
  }

  // The message the chat was opened at (see jumpId above): back through the room, a page at a time, until it is
  // there; at most JUMP_EVENTS events or JUMP_MS. A reply inside a conversation opens that conversation at it.
  async function findBack(id) {
    const tl = () => room.getLiveTimeline().getEvents();
    const has = () => tl().some((e) => e.getId() === id);
    const start = Date.now();
    let still = 0;
    while (alive && !has()) {
      const n = tl().length;
      if (n >= JUMP_EVENTS || Date.now() - start > JUMP_MS) return false;
      try { await c.scrollback(room, 100); } catch (e) { return false; }
      if (tl().length === n && ++still >= 2) return false;          // the start of the room
    }
    return alive && has();
  }
  async function jumpTo(id) {
    const found = await findBack(id);
    if (!alive) return;
    // Its address loses ?event=, so a later visit (a reload) opens the chat as usual.
    try {
      const plain = location.hash.split('?')[0];
      history.replaceState(history.state, '', plain);
    } catch (e) { /* no history */ }
    const ev = found ? room.findEventById(id) : null;
    if (ev && !group && !threadId && ev.threadRootId && ev.threadRootId !== id) {
      // In a conversation (thread) of its own: open that one, at it. Not a scheduled message (a briefing), which the
      // main chat shows itself (briefs, filled by threadReplies).
      replyMap = threadReplies();
      if (briefs.get(ev.threadRootId) !== ev) {
        location.replace(`${main}/thread/${encodeURIComponent(ev.threadRootId)}?event=${encodeURIComponent(id)}`);
        return;
      }
    }
    unfolded.add(id);                                  // a long reply opens whole
    holding = found ? id : null;
    flashUntil = Date.now() + 2000;
    fullNext = true; draw(!found);
    if (!heldEl()) {
      holding = null; fullNext = true; draw(true);
      note.textContent = found ? 'That message is not shown in this chat.' : 'That message is further back than this chat goes: here are the newest.';
      setTimeout(() => { if (note.textContent.startsWith('That message')) note.textContent = ''; }, 8000);
      return;
    }
    setTimeout(() => { flashUntil = 0; log.querySelectorAll('.jumped').forEach((el) => el.classList.remove('flash', 'jumped')); }, 2000);
  }

  // ── still thinking (F33, 21 Nov: "something to show it's working and not stuck") ──────────
  // After a minute: how long since your message, and from the model guard how far the reply has got
  // ("about 900 words of thinking so far", "writing the answer"). The guard also cuts thinking that
  // goes round in circles, and hermes then asks again by itself.
  let askedAt = 0, progressTimer = null, lastProgress = 0;
  // ── debug details (10 Dec) ─────────────────────────────────────────────────────────────────
  // What Logos already counts of this agent's requests to the model (docs/debug-details.md): nothing is asked of the
  // agent or the model for it. Numbers and tool names for this agent only; never in a group.
  let debugTurns = [], debugSums = new Map(), debugAsked = false, debugTimers = [];
  const count = (n) => Number(n).toLocaleString('en-GB');
  const took = (s) => (s >= 60 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`);
  const KINDS = { person: 'message', speaker: 'speaker', scheduled: 'scheduled', sub: 'sub-agent' };
  function debugNow(d) {
    if (!d) return '';
    const size = d.est_tokens ? `~${count(d.est_tokens)}${d.window ? ` of ${count(d.window)}` : ''} tokens` : '';
    return [d.who ? KINDS[d.who] || 'message' : '', d.requests ? `request ${d.requests}` : '',
      d.state === 'waiting' ? `in line ${took(d.seconds || 0)}, ${d.ahead || 0} ahead` : d.state === 'tool' ? 'between requests' : `${d.state} ${took(d.seconds || 0)}`,
      size, d.waited_s >= 1 ? `waited ${took(d.waited_s)}` : '', d.tool ? `tool ${d.tool}` : ''].filter(Boolean).join(' · ');
  }
  function debugSum(t) {
    const tools = (t.tools || []).map((x) => (x.n > 1 ? `${x.name} ×${x.n}` : x.name)).join(', ');
    return [took(t.seconds), `${t.requests} request${t.requests === 1 ? '' : 's'}`, t.prompt_tokens != null ? `in ${count(t.prompt_tokens)}` : '',
      t.completion_tokens != null ? `out ${count(t.completion_tokens)}` : '', t.tok_s ? `${t.tok_s} tok/s` : '', tools ? `tools: ${tools}` : '',
      t.status || ''].filter(Boolean).join(' · ');
  }
  // Which answer a finished turn is shown under: this agent's last message from the turn's start to a minute and a
  // half after its end (an answer is posted once the model has finished; one written as it comes starts earlier),
  // and before the next turn began. A turn that fits no message on the page shows nowhere.
  function sumsFor(shown) {
    const out = new Map();
    if (!debugOn()) return out;
    let before = Infinity;
    for (const t of debugTurns) {                       // newest first
      let pick = null;
      for (const ev of shown) {
        const at = ev.getTs() / 1000;
        if (ev.getSender() === agent.matrix_id && !cronJob(ev) && at >= t.started - 5 && at <= Math.min(t.ended + 90, before)) pick = ev;
      }
      if (pick && !out.has(pick.getId())) out.set(pick.getId(), debugSum(t));
      before = t.started;
    }
    return out;
  }
  function keepDebug(q) {
    const turns = (q && q.debug && q.debug.turns) || [];
    if (JSON.stringify(turns) === JSON.stringify(debugTurns)) return;
    debugTurns = turns;
    if (alive) redraw();
  }
  // Asked when the chat opens and when a turn ends (twice: the guard may close its record a moment after the answer).
  function askDebug() {
    debugAsked = true;
    if (!debugOn()) return;
    debugTimers.forEach(clearTimeout);
    debugTimers = [300, 6000].map((ms) => setTimeout(() => {
      getJSON(`/api/v2/models/queue?agent=${encodeURIComponent(agent.name)}&debug=1`).then(keepDebug).catch(() => {});
    }, ms));
  }
  off.push(() => debugTimers.forEach(clearTimeout));
  function progress() {
    clearTimeout(progressTimer);
    if (thinkingRow.hidden || !askedAt) { thinkingMore.textContent = ''; debugLine.textContent = ''; return; }
    const debug = debugOn();
    const secs = (Date.now() - askedAt) / 1000;
    // From 10 s the model guard is asked what is happening: the model writes one reply at a time (4 Dec),
    // so a reply may be waiting its turn; the minutes are added from 1 min.
    // (with Debug details on, from the first second: the debug line only, until 10 s)
    const from = debug ? 1 : 10;
    if (secs < from) { progressTimer = setTimeout(progress, (from - secs) * 1000 + 50); return; }
    // How long so far, from 10 s (9 Dec: this line stands in for hermes's own "working" message, now off).
    const mins = Math.floor(secs / 60);
    const base = secs < 10 ? '' : mins ? ` · ${mins} min` : ` · ${Math.floor(secs / 10) * 10} s`;
    if (base && !thinkingMore.textContent.startsWith(base)) thinkingMore.textContent = base + thinkingMore.textContent.replace(/^ · \d+ (s|min)/, '');
    if (Date.now() - lastProgress > 4000) {
      lastProgress = Date.now();
      // This agent's own place in the model's line (9 Dec; the progress alone cannot tell whose reply waits).
      const own = group ? Promise.resolve(null) : getJSON(`/api/v2/models/queue?agent=${encodeURIComponent(agent.name)}${debug ? '&debug=1' : ''}`).catch(() => null);
      Promise.all([getJSON('/api/v2/models/progress'), own]).then(([p, q]) => {
        if (thinkingRow.hidden) return;
        if (debug && q && q.known) { debugLine.textContent = debugNow(q.debug && q.debug.now); keepDebug(q); }
        if (!base) return;
        const mineWaits = !!(q && q.known && !(q.running || []).length && (q.waiting || []).length);
        const people = (p.live || []).filter((r) => r.who === 'person');
        const line = (p.waiting || []).filter((r) => r.who === 'person');
        const busy = (p.live || []).find((r) => r.who !== 'person');
        let more = '';
        if (p.model_server_off) more = ' · the AI computer is off; the answer comes when it is back';
        else if (p.hold_until && p.hold_until * 1000 > Date.now()) more = ` · the model is being tested until ${clockTime(p.hold_until)}; the answer comes after`;
        else if (mineWaits) more = q.ahead ? ` · waiting its turn, ${q.ahead} ahead` : ' · waiting its turn';
        else if (!people.length && line.length && busy) {
          // No message is being answered and one is in line: this one is waiting its turn.
          more = busy.who === 'speaker' ? ' · waiting its turn: the model is answering at the house speaker'
            : ' · waiting its turn: the model is finishing a scheduled job';
        } else if (people.length === 1 && people[0].answer_chars > 0) more = ' · writing the answer';
        else if (people.length === 1 && people[0].thinking_chars > 0) {
          const words = Math.round(people[0].thinking_chars / 6 / 50) * 50;
          more = words ? ` · about ${words.toLocaleString()} words of thinking so far` : '';
        } else if (people.length > 1) more = ` · ${people.length} replies being written`;
        // One reply at a time: say how many wait, as it may be this one (the guard cannot tell whose).
        if (!mineWaits && people.length && line.length) more += line.length === 1 ? ' · 1 more reply waiting its turn' : ` · ${line.length} more replies waiting their turn`;
        // What the agent is doing, by the tool its turn last called ("checking the calendar", 9 Dec): the kind of
        // thing only; not once it writes the answer, and not while its reply waits for the model.
        const tool = q && q.known && !mineWaits && !p.model_server_off && !p.hold_until && !/writing the answer/.test(more) ? String(q.tool || '') : '';
        thinkingMore.textContent = base + (tool ? ` · ${tool}` : '') + more;
      }).catch(() => {});
    }
    progressTimer = setTimeout(progress, 5000);
  }
  off.push(() => clearTimeout(progressTimer));

  // ── live ───────────────────────────────────────────────────────────────────────────────────
  let typing = false, timer = null, due = false;
  const redraw = () => { clearTimeout(timer); due = true; timer = setTimeout(() => { due = false; draw(false); }, 60); };
  // An agent's message, or an edit of one, arriving now (not one from the room's past being read back): it is writing.
  const wrote = (ev, old) => {
    if (old || !ev || ev.getType?.() !== 'm.room.message' || !agentIds.has(ev.getSender?.()) || Date.now() - (ev.getTs?.() || 0) > 120000) return;
    const rel = ev.getContent()['m.relates_to'];
    writingAt = Date.now(); writingId = rel?.rel_type === 'm.replace' ? rel.event_id : ev.getId();
  };
  // An answer written into the chat as it comes (docs/streaming.md): the agent sends its first words, then edits that
  // message every second or two as more arrive. Only that message is drawn again, in its place: the rest of the page is
  // not rebuilt for it (a picture loading, words being selected, the place scrolled to), and no read receipt goes out
  // per edit (the next full draw sends one). False when it is anything else, or the page is about to be drawn anyway.
  function growAnswer(ev) {
    if (!alive || !room || !ev || ev.getType?.() !== 'm.room.message' || !agentIds.has(ev.getSender?.())) return false;
    const now = ev.getContent()['m.new_content'], rel = ev.getContent()['m.relates_to'];
    if (rel?.rel_type !== 'm.replace' || !now || now.msgtype !== 'm.text') return false;
    flowTo(rel.event_id, String(now.body || ''));
    if (due || !drawn) return false;
    const row = drawn.rows.get(rel.event_id);
    if (!row || row.kind !== 'msg' || row.ev.getSender() !== ev.getSender()) return false;
    const before = drawn.edits.get(rel.event_id);
    drawn.edits.set(rel.event_id, now);
    try { if (drawAnswer(rel.event_id)) return true; } catch (e) { fullNext = true; }
    if (before) drawn.edits.set(rel.event_id, before); else drawn.edits.delete(rel.event_id);
    return false;
  }
  // The one message drawn again in its place, as much of it as is due (revealed()). Its row keeps the new element and
  // the key it has now, so the next full draw leaves it as it is when nothing else about it changed (an answer being
  // written has no key, and is drawn at every draw until its words stop coming).
  function drawAnswer(id) {
    const row = drawn?.rows.get(id);
    if (!row || row.kind !== 'msg' || !row.el || row.el.parentNode !== log || !row.el.classList.contains('mx-turn') || cronJob(row.ev)) return false;
    const el = buildRow(row, drawn);
    row.el.replaceWith(el); row.el = el;
    row.key = rowKey(row.ev, drawn, row.showTime, row.showName, row.prev, Date.now());
    syncWriting();
    noteDraw(performance.now());
    return true;
  }
  // An edit still locked (an encrypted room hands it over twice: as it arrives, then unlocked): nothing to draw yet.
  const lockedEdit = (ev) => !!ev && ev.getType?.() === 'm.room.encrypted' && !ev.isDecryptionFailure?.() && agentIds.has(ev.getSender?.())
    && ev.getWireContent?.()?.['m.relates_to']?.rel_type === 'm.replace' && !!drawn?.rows.has(ev.getWireContent()['m.relates_to'].event_id);
  // A fresh answer from an agent: the AI computer is on, whatever the line said.
  const answered = (ev) => { if (!modelLine.hidden && ev && agentIds.has(ev.getSender?.()) && ev.getType?.() === 'm.room.message' && Date.now() - (ev.getTs?.() || 0) < 120000) showModel(true); };
  const onTimeline = (ev, r, old) => { if (room && r && r.roomId === room.roomId) { if (ev?.status) keepSent(ev); answered(ev); wrote(ev, old); if (!lockedEdit(ev) && !growAnswer(ev)) redraw(); } };
  const onDecrypted = (ev) => { if (room && ev.getRoomId() === room.roomId) { answered(ev); wrote(ev, false); if (!growAnswer(ev)) redraw(); } };
  const onTyping = (ev, member) => {
    if (!room || member.roomId !== room.roomId || !(group ? agentIds.has(member.userId) : member.userId === agent.matrix_id)) return;
    // Agents repeat "typing" every few seconds while they work: redraw only when it changes, or the chat
    // was rebuilt under the mouse the whole time (the ☺ flickered and could not be clicked).
    if (typing === member.typing) return;
    typing = member.typing; thinkingRow.hidden = !typing && thinkingRow.hidden; if (!typing) flowFinish(); syncWorking();
    // Typing changes no message (11 Dec): only the "is thinking" line and what goes with it. A message of yours the server
    // has ("sent") says "received" while the agent works, so then it is drawn (only that bubble changes).
    if (due || !drawn || drawn.list.some((r) => r.kind === 'msg' && r.ev.getSender() === me && r.ev.status === 'sent')) redraw(); else afterDraw(drawn.shown);
  };
  const onEcho = (ev) => { keepSent(ev); redraw(); };
  c.on(m.RoomEvent.Timeline, onTimeline); off.push(() => c.off(m.RoomEvent.Timeline, onTimeline));
  c.on(m.MatrixEventEvent.Decrypted, onDecrypted); off.push(() => c.off(m.MatrixEventEvent.Decrypted, onDecrypted));
  c.on(m.RoomMemberEvent.Typing, onTyping); off.push(() => c.off(m.RoomMemberEvent.Typing, onTyping));
  c.on(m.RoomEvent.LocalEchoUpdated, onEcho); off.push(() => c.off(m.RoomEvent.LocalEchoUpdated, onEcho));
  // A sync after a long gap starts the room's timeline afresh (the library's "limited" sync): draw the new one.
  const onReset = (r) => { if (room && r && r.roomId === room.roomId) { fullNext = true; redraw(); } };
  if (m.RoomEvent.TimelineReset) { c.on(m.RoomEvent.TimelineReset, onReset); off.push(() => c.off(m.RoomEvent.TimelineReset, onReset)); }

  // A group message for the agents picked above: their names first (as Element writes a mention) and
  // m.mentions, which is what hermes goes by. With none picked, only the people read it.
  // "@Name" typed (or picked from the @ list) asks that agent too: it stays where it was typed, as a pill.
  function groupMessage(text) {
    const esc = (n) => n.replace(/[.*+?^$()|[\]{}\\]/g, '\\$&');
    const atName = (a) => new RegExp(`(^|[^\\p{L}\\p{N}_@])@${esc(a.display_name)}(?![\\p{L}\\p{N}_])`, 'iu');
    const typed = inRoom().filter((a) => a.display_name && atName(a).test(text));
    const chips = inRoom().filter((a) => asking.has(a.matrix_id) && !typed.includes(a));
    const to = [...chips, ...typed];
    if (!to.length) return { msgtype: 'm.text', body: text, 'm.mentions': {} };
    const pill = (a) => `<a href="https://matrix.to/#/${escapeHtml(a.matrix_id)}">${escapeHtml(a.display_name)}</a>`;
    let html = escapeHtml(text);
    for (const a of typed) html = html.replace(new RegExp(`(^|[^\\p{L}\\p{N}_@])@${esc(escapeHtml(a.display_name))}(?![\\p{L}\\p{N}_])`, 'giu'), (m0, pre) => `${pre}${pill(a)}`);
    html = html.replace(/\n/g, '<br>');
    const lead = chips.length ? { body: `${chips.map((a) => a.display_name).join(', ')}: `, html: `${chips.map(pill).join(', ')}: ` } : { body: '', html: '' };
    return { msgtype: 'm.text', body: `${lead.body}${text}`, format: 'org.matrix.custom.html',
      formatted_body: `${lead.html}${html}`, 'm.mentions': { user_ids: to.map((a) => a.matrix_id) } };
  }

  // An agent's own chat that is really a shared room (no two-person chat with it, so pickRoom took a room you share
  // with it and others): the message asks the agent, which in a room answers only when @mentioned (4 Dec).
  const askThis = () => (!group && room && agent.matrix_id && room.getJoinedMemberCount() > 2
    ? { 'm.mentions': { user_ids: [agent.matrix_id] } } : {});

  async function sendText(text, spoken, fromQueue = false) {
    text = String(text || '').trim();
    // Only words that came from the box empty it (a voice message, or a question from Home, leaves what is typed there).
    const fromBox = !fromQueue && !!text && text === input.value.trim();
    if (!text) return;
    if (!live || (!fromQueue && queue.length)) {      // not connected yet, or others still waiting: after them, in order
      if (fromBox) { input.value = ''; grow(); draft.clear(); }
      enqueue({ text, spoken: spoken && spoken.seconds > 0 ? { seconds: spoken.seconds, wave: spoken.wave || [] } : null });
      syncSend(); flushQueue();
      return;
    }
    letGo();                                   // writing: back to the newest, as usual
    if (!room) { note.textContent = `No chat with ${agent.display_name} yet: press Start the conversation first.`; return; }
    // A voice message carries its length and shape beside the words (agents ignore it; Element X shows plain text).
    const extra = spoken && spoken.seconds > 0 ? { 'org.logos.voice': { seconds: spoken.seconds, wave: spoken.wave || [] } } : {};
    const quoting = replyTo;
    // The whole quote, "> Name: …" line by line: hermes reads it and tells the agent "[Replying to: "Name: …"]"
    // (28 Nov: with a cut quote an agent could not tell what "this" was). Not Matrix's "> <@user:server> …": the
    // Matrix library inside hermes (mautrix) strips that form before hermes sees it, so the agent got no quote.
    const fallback = (q) => (q.full || q.text).split('\n').map((l, i) => `> ${i ? '' : `${q.name || 'Someone'}: `}${l}`).join('\n');
    if (quoting) {
      extra['m.relates_to'] = { 'm.in_reply_to': { event_id: quoting.id } };
      text = `${fallback(quoting)}\n\n${text}`;
      if (quoting.part) extra['org.logos.quote'] = quoting.full;   // a reply to part of a message: the part, to show as its quote
      setReply(null);
    }
    if (fromBox) { input.value = ''; grow(); draft.clear(); }
    idle();
    note.textContent = '';
    try {
      if (isNew) {
        // The title as a notice (agents ignore notices), then the first message inside its thread.
        const r = await c.sendMessage(room.roomId, { msgtype: 'm.notice', body: TITLE_MARK + text.split('\n')[0].slice(0, 80) });
        await c.sendMessage(room.roomId, r.event_id, { msgtype: 'm.text', body: text, ...askThis() });
        if (alive) go(`${main}/thread/${encodeURIComponent(r.event_id)}`);
        return;
      }
      let sent = null;
      if (threadId) sent = await c.sendMessage(room.roomId, threadId, { msgtype: 'm.text', body: text, ...askThis(), ...extra });
      else if (group) {
        // The quote goes before the names in a group, so the agents' "@Name:" prefix stays first after it.
        const g = groupMessage(quoting ? stripReplyFallback(text) : text);
        if (quoting) g.body = `${fallback(quoting)}\n\n${g.body}`;
        // A reply to an agent's message asks that agent (as Element does: the replied-to sender in m.mentions).
        if (quoting && agentIds.has(quoting.sender)) {
          const ids = g['m.mentions'].user_ids || [];
          if (!ids.includes(quoting.sender)) g['m.mentions'] = { ...g['m.mentions'], user_ids: [...ids, quoting.sender] };
        }
        sent = await c.sendMessage(room.roomId, { ...g, ...extra });
      }
      else sent = await c.sendMessage(room.roomId, { msgtype: 'm.text', body: text, ...askThis(), ...extra });
      if (sent && sent.event_id) keepSent(room.findEventById?.(sent.event_id));
      tellMentions(sent && sent.event_id, text, quoting);
    } catch (e) {
      // The failed message stays in the chat with its ! (retried by itself, or held to retry), as in
      // Element X (23 Nov: a line of text and the words back in the box took the screen). Only if
      // it is not there is the text given back.
      if (!failedNow().some((ev) => String(ev.getContent().body || '') === text)) { note.textContent = `Not sent: ${e.message}`; if (fromBox || !input.value.trim()) { input.value = text; grow(); draft.save(); } }
    }
    draw(true);
  }
  // A chat someone muted but for mentions (chat-mute.js) still alerts them when this message names or answers them.
  // The message is encrypted, so Logos cannot read it: this page tells Logos whom it names (push.py handle_mentions),
  // only the people in this chat (not agents), never the words.
  function tellMentions(eventId, text, quoting) {
    if (!eventId || !room) return;
    const people = room.getMembers().filter((mb) => mb.membership === 'join' && mb.userId !== me && !agentIds.has(mb.userId));
    if (!people.length) return;
    const said = stripReplyFallback(String(text || ''));
    const esc = (n) => n.replace(/[.*+?^$()|[\]{}\\]/g, '\\$&');
    const named = (n) => !!n && n.length > 1 && new RegExp(`(^|[^\\p{L}\\p{N}_])@?${esc(n)}(?![\\p{L}\\p{N}_])`, 'iu').test(said);
    const users = people.filter((mb) => (quoting && quoting.sender === mb.userId) || named(mb.name) || named(mb.userId.slice(1).split(':')[0]))
      .map((mb) => mb.userId);
    if (users.length) api('/api/v2/push/mentions', { method: 'POST', body: { event_id: eventId, users } }).catch(() => {});
  }
  // ── messages that did not go: retry and delete ─────────────────────────────────────────────
  function failedNow() {
    if (!room) return [];
    const seen = new Set();
    return [...pendingOf(room), ...room.getLiveTimeline().getEvents()]
      .filter((ev) => ev.status === 'not_sent' && !seen.has(ev) && seen.add(ev));
  }
  const tries = new WeakMap();
  async function resend(ev) {
    tries.set(ev, (tries.get(ev) || 0) + 1);
    try { await c.resendEvent(ev, room); } catch (e) { /* still not sent: it keeps its ! */ }
    draw(false);
  }
  // By itself: when the connection comes back, and every 10 s while something waits (5 tries each).
  const retryAll = () => { for (const ev of failedNow()) if ((tries.get(ev) || 0) < 5) resend(ev); };
  // Syncing again after a break (mx.js kick or restart): redraw from the timeline as it now is (1 Dec: a message
  // that came in meanwhile must show without restarting the app), then retry what did not go.
  // Back on this page, or the marks changed on another device: the dots are worked out again.
  const seenBack = () => { if (alive && room && !group) drawLists(); };
  document.addEventListener('visibilitychange', seenBack); off.push(() => document.removeEventListener('visibilitychange', seenBack));
  if (m.RoomEvent?.AccountData) {
    const onSeen = (ev, r) => { if (r?.roomId === room?.roomId && ev?.getType?.() === SEEN) seenBack(); };
    c.on(m.RoomEvent.AccountData, onSeen); off.push(() => c.off(m.RoomEvent.AccountData, onSeen));
  }
  const onSync = (state, prev) => { if ((state === 'SYNCING' || state === 'PREPARED') && prev !== state && prev !== 'SYNCING') { fullNext = true; redraw(); if (prev) retryAll(); } };
  if (m.ClientEvent?.Sync) { c.on(m.ClientEvent.Sync, onSync); off.push(() => c.off(m.ClientEvent.Sync, onSync)); }
  const retryTimer = setInterval(() => { if (navigator.onLine !== false && failedNow().length) retryAll(); }, 10000);
  off.push(() => clearInterval(retryTimer));
  window.addEventListener('online', retryAll); off.push(() => window.removeEventListener('online', retryAll));
  let failMenuFor = null;
  function failMenu(ev) {
    return h('div', { class: 'mx-picker mx-failmenu', role: 'menu', 'aria-label': 'Not sent' },
      h('button', { type: 'button', role: 'menuitem', onclick: () => { failMenuFor = null; tries.delete(ev); resend(ev); } }, 'Send again'),
      h('button', { type: 'button', role: 'menuitem', class: 'danger-text', onclick: () => { failMenuFor = null; try { c.cancelPendingEvent(ev); } catch (e) { /* gone already */ } draw(false); } }, 'Delete'));
  }

  // Panel: the main conversation (threads arrive with M3), then old web chats for 30 days.
  // Last in the panel, folded, and only there when there are any (10 Dec: "can archive chats be either collapsed by
  // default or more usefully placed"): the heading stood open under the conversations, mostly over "None".
  const archive = h('div', { class: 'convs' });
  // 13 Dec: a row like the others, in words that say what they are (the chats from before the switch-over, read only).
  const archiveN = h('span', { class: 'conv-archive-n' });
  const archiveSum = h('summary', {}, h('span', {}, 'Earlier chats, read only'), archiveN);
  const archiveFold = h('details', { class: 'conv-archive', hidden: true }, archiveSum, archive);
  if (group) {
    // The group's panel (≡): who is in it, invite someone (a person of the household or an agent), leave the group.
    // The household's chat: its members follow the household (People), so no inviting, removing or leaving here.
    const hhChat = householdChatOf(allAgents, room.roomId);
    const memberBox = h('div', { class: 'convs' });
    const groupNote = h('p', { class: 'when', role: 'status' });
    // Remove (4 Dec): only for someone you have the power to remove (mayRemove), after a yes; an agent the room is set up
    // for (roomNeeds) needs the box ticked as well, and otherwise stays.
    const removeOne = async (mb, btn) => {
      const needed = roomNeeds(room, allAgents, mb.userId);
      const invited = mb.membership === 'invite';
      const answer = await ask(needed ? {
        title: `Remove ${mb.name} from this group?`, danger: true, yes: 'Remove',
        text: `${mb.name}'s reminders and answers for everyone here come to this group. Taken out, it stops answering here until invited again.`,
        check: `Yes, take ${mb.name} out of this group`,
      } : {
        title: invited ? `Cancel ${mb.name}'s invitation?` : `Remove ${mb.name} from this group?`, danger: true, yes: invited ? 'Cancel invitation' : 'Remove',
        text: invited ? 'They will not be able to join unless they are invited again.'
          : 'They stop seeing new messages here. They can come back only if someone invites them again.',
      });
      if (!answer || (needed && !answer.checked)) {
        if (needed && answer) groupNote.textContent = `${mb.name} stays: tick the box to take it out.`;
        return;
      }
      btn.disabled = true;
      try { await c.kick(room.roomId, mb.userId); groupNote.textContent = invited ? `${mb.name}'s invitation is cancelled.` : `${mb.name} is removed from this group.`; setTimeout(drawMembers, 800); }
      catch (err) {
        groupNote.textContent = /M_FORBIDDEN|403/.test(`${err.errcode} ${err.httpStatus} ${err.message}`)
          ? `${mb.name} could not be removed: you no longer have the power to remove people here.` : `${mb.name} could not be removed: ${err.message}`;
        btn.disabled = false;
      }
    };
    const drawMembers = () => memberBox.replaceChildren(...room.getMembers().filter((mb) => ['join', 'invite'].includes(mb.membership))
      .map((mb) => h('div', { class: 'conv-link group-member' },
        h('span', { class: 'group-member-who' },
          h('span', { class: 'conv-title' }, mb.userId === me ? `${mb.name} (you)` : mb.name),
          h('span', { class: 'when' }, agentIds.has(mb.userId) ? 'agent · answers when @mentioned or replied to' : mb.membership === 'invite' ? 'invited' : '')),
        !hhChat && mayRemove(room, me, mb.userId) ? h('button', { type: 'button', class: 'btn quiet small danger-text group-remove',
          'aria-label': `Remove ${mb.name}`, onclick: (e) => removeOne(mb, e.currentTarget) }, 'Remove') : null)));
    drawMembers();
    // The household's group: its household admins' levels, from your login when you have the power and the agent not.
    syncHouseholdLevels(c, room, allAgents).then((line) => {
      if (!alive) return;
      if (line) groupNote.textContent = line;
      drawMembers();
    }).catch(() => {});
    // Who reads what: an agent here sees only what asks it, unless the group says its agents follow it (group-follow.js).
    const follow = followRow(c, room, me, (line) => { groupNote.textContent = line; }, !!hhChat);
    if (m.RoomStateEvent?.Events) {
      const onState = (ev) => { if (ev?.getType?.() === FOLLOW_TYPE && ev.getRoomId?.() === room.roomId) follow.draw(); };
      c.on(m.RoomStateEvent.Events, onState); off.push(() => c.off(m.RoomStateEvent.Events, onState));
    }
    if (m.RoomEvent?.Timeline) {
      const onLine = (ev, r) => { if (r?.roomId === room.roomId && ev?.getType?.() === FOLLOW_TYPE) follow.draw(); };
      c.on(m.RoomEvent.Timeline, onLine); off.push(() => c.off(m.RoomEvent.Timeline, onLine));
    }
    const inviteBox = h('div', { class: 'group-invite', hidden: true });
    const inviteBtn = h('button', { type: 'button', class: 'btn quiet small', 'aria-expanded': 'false', onclick: async () => {
      if (!inviteBox.hidden) { inviteBox.hidden = true; inviteBtn.setAttribute('aria-expanded', 'false'); return; }
      inviteBox.hidden = false; inviteBtn.setAttribute('aria-expanded', 'true');
      inviteBox.replaceChildren(loading());
      const server = me.split(':').slice(1).join(':');
      const people = ((await getJSON('/api/v2/me/people').catch(() => ({ people: [] }))).people || [])
        .filter((p) => !p.is_you)                     // people who can sign in only (people_api.handle_names)
        .map((p) => ({ id: `@${p.username}:${server}`, name: p.display_name }));
      const inIt = (id) => ['join', 'invite'].includes(room.getMember(id)?.membership);
      const choices = [...people, ...allAgents.map((a) => ({ id: a.matrix_id, name: a.display_name, agent: true }))].filter((x) => !inIt(x.id));
      inviteBox.replaceChildren(...(choices.length ? choices.map((x) => h('button', { type: 'button', class: 'conv-link group-invite-pick', onclick: async (e) => {
        e.currentTarget.disabled = true;
        try { await c.invite(room.roomId, x.id); groupNote.textContent = `${x.name} is invited.`; e.currentTarget.remove(); setTimeout(drawMembers, 800); }
        catch (err) { groupNote.textContent = `${x.name} could not be invited: ${err.message}`; e.currentTarget.disabled = false; }
      } }, h('span', { class: 'conv-title' }, x.name), h('span', { class: 'when' }, x.agent ? 'agent · Invite' : 'Invite')))
        : [none('Everyone is in this group already.')]));
    } }, '+ Invite someone');
    let leaving = 0;
    const leaveBtn = h('button', { type: 'button', class: 'btn quiet small danger-text group-leave', onclick: async () => {
      if (Date.now() - leaving > 4000) { leaving = Date.now(); leaveBtn.textContent = 'Tap again to leave'; setTimeout(() => { if (leaveBtn.isConnected && Date.now() - leaving >= 4000) leaveBtn.textContent = 'Leave group'; }, 4100); return; }
      leaveBtn.disabled = true;
      try { await c.leave(room.roomId); go('#/chat'); }
      catch (err) { groupNote.textContent = `Could not leave: ${err.message}`; leaveBtn.disabled = false; }
    } }, 'Leave group');
    const whoTip = hhChat ? tip('who is in this chat', 'Everyone in the household, and its agent. It follows the Household page.') : null;
    sideBits.side.replaceChildren(sideBits.sideTop || '', h('h2', { class: 'label' }, hhChat ? 'In this chat' : 'In this group', whoTip ? whoTip.btn : null), whoTip ? whoTip.more : '', memberBox, follow.el,
      h('div', { class: 'group-actions' }, hhChat ? null : inviteBtn, hhChat ? null : inviteBox, groupNote,
        h('button', { type: 'button', class: 'btn quiet small group-mute', 'aria-haspopup': 'menu',
          onclick: (e) => openMuteMenu(e.currentTarget, room.roomId) }, icon(ICONS.bell), hhChat ? ' Notifications for this chat…' : ' Notifications for this group…'),
        hhChat ? null : leaveBtn));
  } else {
    // Where the conversations list goes (13 Dec): from 1100 px under this agent's row in the chats column (rail.js); else in the
    // chat's own panel, headed Chats (the column's head lines up with the chat's, 28 Nov: "the alignment sucks"). Placed
    // again when the column comes or goes (a narrower window, hidden, tucked for a side panel).
    const newChat = h('a', { href: `${main}/thread/new`, class: 'linkish mx-new', 'aria-label': 'New chat', title: 'New chat' }, '+ New chat');
    const placeList = () => {
      if (rail.shown() && rail.nest(main, [convList, newChat, archiveFold])) { sideBits.side.replaceChildren(sideBits.sideTop || ''); return; }
      sideBits.side.replaceChildren(sideBits.sideTop || '',
        h('div', { class: 'col-head' }, h('h2', { class: 'label' }, 'Chats'), newChat),
        convList,
        ...(sideBits.toggles || []), archiveFold);
    };
    placeList();
    window.addEventListener('logos:rail', placeList); off.push(() => window.removeEventListener('logos:rail', placeList));
  }
  if (!group) getJSON(`/api/v2/agents/${agent.name}/conversations`).then(({ conversations }) => {
    const since = Date.now() / 1000 - ARCHIVE_DAYS * 86400;
    const old = conversations.filter((x) => x.where === 'web' && (x.last_active || 0) >= since);
    archive.replaceChildren(...old.map((x) => h('a', { href: `#/chat/${agent.name}/${x.chat_id}`, class: 'conv-link' },
      h('span', { class: 'conv-title' }, x.title), h('span', { class: 'when' }, listWhen(x.last_active)))));
    archiveN.textContent = String(old.length);
    archiveFold.hidden = !old.length;
  }).catch(() => {});

  const threadsAsked = askThreads(); askReplies();      // the list and an opened conversation's messages: from the server, drawn when they come
  live = true; flushQueue();                 // what was sent while the chat connected goes now, in order
  // Enough history for 30 days of conversations (a few pages back at most).
  if (room) {
    for (let i = 0; i < 4; i++) {
      const first = room.getLiveTimeline().getEvents()[0];
      if (!first || first.getTs() < Date.now() - THREAD_DAYS * 86400000) break;
      try { await c.scrollback(room, 50); } catch (e) { break; }
    }
  }
  if (choosing) {
    const target = await chooseOpening(threadsAsked);
    choosing = false;
    // Moved only if the address is still the one opened and nothing has been touched; the address is replaced, not added to.
    if (target && alive && !engaged && location.hash.split('?')[0] === startHash) {
      visit.agent = agent.name;
      location.replace(`${main}/thread/${encodeURIComponent(target)}`);
      return () => { alive = false; for (const f of off) f(); };
    }
    if (onThisChat()) visit.agent = agent.name;
  }
  if (guessed && room && !engaged) {
    // Gone to on the device's word (a hint, an alert): if the room has no such conversation (its first message gone or redacted), Main.
    // Found in what the page holds: nothing is waited for. Otherwise the chat is drawn first and the server asked meanwhile.
    const gone = () => { const ev = room.findEventById(threadId); return !!(ev && ev.isRedacted && ev.isRedacted()); };
    const here = () => !!(room.findEventById(threadId) || threadReplies().has(threadId));
    if (gone() || !here()) {
      (async () => {
        await Promise.race([threadsAsked, engagedP]);
        replyMap = threadReplies();
        let found = !gone() && !!(room.findEventById(threadId) || listed.has(threadId) || replyMap.has(threadId));
        if (!found && !gone() && !engaged) { try { const ev = await c.fetchRoomEvent(room.roomId, threadId); found = !(ev && ev.unsigned && ev.unsigned.redacted_because); } catch (e) { found = false; } }
        if (!found && alive && !engaged && location.hash.split('?')[0] === startHash) location.replace(main);
      })().catch(() => {});
    }
  }
  if (input.value) grow();                    // kept words put back: the box at their height before the chat scrolls to its end
  if (jumpId && room) {
    // Further back than the page holds: the newest meanwhile, and a word on what it is doing.
    const here = room.getLiveTimeline().getEvents().some((e) => e.getId() === jumpId);
    if (!here) { draw(true); note.textContent = 'Going back to that message…'; }
    await jumpTo(jumpId);
    if (note.textContent === 'Going back to that message…') note.textContent = '';
  } else {
    draw(true);
    const was = room ? leftAt.get(`${room.roomId}|${threadId || ''}`) : null;
    const lastNow = room ? (eventsNow().at(-1) || null) : null;
    if (was && !was.atEnd && Date.now() - was.at < LEFT_KEEP && lastNow && lastNow.getId() === was.last) {
      pinned = false;
      const put = () => { log.scrollTop = Math.max(0, log.scrollHeight - log.clientHeight - was.fromEnd); };
      // The list can settle a few frames after it is drawn (13 Dec: 104 px shorter on the third frame, so the place
      // came back that far off): put it back while the height still changes, for half a second, until the person scrolls.
      let moved = false;
      const mine = () => { moved = true; };
      for (const ev of ['wheel', 'touchstart', 'keydown', 'pointerdown']) log.addEventListener(ev, mine, { once: true, passive: true });
      const until = performance.now() + 500;
      const keep = () => {
        if (moved || !log.isConnected) return;
        put();
        if (performance.now() < until) requestAnimationFrame(keep);
      };
      keep();
    }
  }
  off.unshift(() => {                        // first of the clean-up, while the list is still on the page
    if (!room || !log.isConnected || !log.clientHeight) return;
    const fromEnd = log.scrollHeight - log.scrollTop - log.clientHeight, last = eventsNow().at(-1);
    leftAt.set(`${room.roomId}|${threadId || ''}`, { fromEnd, atEnd: fromEnd < 80, at: Date.now(), last: last ? last.getId() : '' });
  });
  // Files dropped anywhere on the conversation, or pasted into the box (a screenshot), wait above the box like picked ones.
  const chatBox = root.querySelector('.chat');
  if (chatBox) off.push(dropZone(chatBox, addFiles));
  if (chatBox) chatBox.classList.toggle('with-people', !!group);      // people's chats keep bubbles (chat-page.css)
  input.addEventListener('paste', (e) => { const pasted = filesOf(e); if (pasted.length) { e.preventDefault(); addFiles(pasted); } });
  const asked = group ? null : takeAskFull(agent.name);       // a question asked on Home (spoken or typed)
  if (asked) sendText(asked.text, asked.voice);
  const dropped = group ? [] : takeFiles(agent.name);         // files dropped on this agent elsewhere (the Agents screen)
  if (dropped.length) addFiles(dropped);
  const drafted = group ? null : takeDraft(agent.name);       // words to finish, from the Calendar
  if (drafted) {
    // After any words already kept for this chat, not over them.
    input.value = input.value.trim() ? `${input.value.trimEnd()}\n\n${drafted}` : drafted;
    grow(); syncSend(); draft.save(); input.focus(); input.setSelectionRange(input.value.length, input.value.length);
  }
  if (room) voice.resume();                                              // words from a recording made before a reload
  focusIfKeyboard(input);
  return () => { alive = false; clearTimeout(timer); for (const f of off) f(); };
}
