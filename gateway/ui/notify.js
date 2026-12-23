// Notifications (21 Nov): one feed for what happened while you were elsewhere.
//   * from the server (/api/v2/notifications): brain pages your agents changed, the AI computer going off
//     and back on, and its other kinds (requests, sites, timers, calendar suggestions, birthdays, widget problems…),
//     and when you last looked (seen_until, kept with your login);
//   * from the Advisor: questions waiting for your yes, and budget asks;
//   * from the noticeboard: a shared change an agent asked for that was made (14 Dec: as the change itself; what the agents
//     only asked and told each other stays in Agent conversations, never here);
//   * from Matrix, in this browser: your agents' messages you have not read yet (briefings, replies,
//     reminders), so the count clears when you read them here or in another Matrix app.
// "New" is anything after the last time you opened Notifications; an unread message stays new until read.
//
// Every item has a type (21 Nov), so what needs you stands apart from what merely happened:
//   needs    something for you to do: a request, an Advisor question or budget ask, two copies of a page;
//   problem  something wrong right now: the AI computer off, an agent not running;
//   message  your agent wrote to you and you have not read it;
//   update   what happened: brain changes, a shared change that was made, an outage that is over.
// Only the first three count on the bell; updates are there when you look.
export const TYPES = { needs: 'Needs you', problem: 'Problem', message: 'Message', update: 'Update' };
// The AI computer being off is not something to do (23 Nov: his PC is often off on purpose): it shows
// in the day's list, red while still off, but not under Needs you or on the bell. An agent that should be
// running and is not still is.
export const urgent = (i) => i.type === 'needs' || (i.type === 'problem' && i.kind !== 'ai');
import { getJSON, api, noteTitle } from './util.js';
import * as mx from './mx.js';

const DAYS = 7;
const CRON_ROOT = /^Hermes\s+[—–-]\s+\S+\s*$/;

// Your agents' messages you have not read: after your read receipt and after your own last message.
export async function unreadFromAgents(agents) {
  const c = mx.saved() ? await mx.ready().catch(() => null) : null;
  if (!c) return [];
  const me = c.getUserId();
  const since = Date.now() - DAYS * 86400000;
  const out = [];
  for (const a of agents.filter((x) => x.matrix_id)) {
    const rooms = c.getRooms().filter((r) => r.getMyMembership() === 'join' && r.getMember(a.matrix_id)?.membership === 'join');
    for (const room of rooms) {
      const evs = room.getLiveTimeline().getEvents();
      const readId = room.getEventReadUpTo(me);
      let from = 0;
      evs.forEach((e, i) => { if (e.getId() === readId || e.getSender() === me) from = i + 1; });
      for (const e of evs.slice(from)) {
        if (e.getSender() !== a.matrix_id || e.getType() !== 'm.room.message' || e.getTs() < since) continue;
        // An edit of a message is not a message (9 Dec: an answer written into the chat as it comes is one message
        // edited every second or two, docs/streaming.md; each edit was listed as unread, "* " and all). The message
        // itself is listed once, saying what it says now.
        if ((e.getContent()['m.relates_to'] || e.getWireContent?.()?.['m.relates_to'])?.rel_type === 'm.replace') continue;
        const body = String(mx.latestText(evs, e) ?? e.getContent()?.body ?? '');
        if (e.getContent().msgtype === 'm.notice' || !body || CRON_ROOT.test(body)) continue;
        const root = e.threadRootId && e.threadRootId !== e.getId() ? e.threadRootId : null;
        // A group (F36): its name first, and the link opens the group.
        const inGroup = room.getJoinedMemberCount() > 2;
        out.push({ id: `mx:${e.getId()}`, kind: 'chat', type: 'message', ts: e.getTs() / 1000, unread: true, agent: a.name, who: a.display_name,
          room: room.roomId, event: e.getId(), speaker: !!e.getContent()['org.logos.speaker'],      // logos-speaker-chat's late answer
          title: inGroup ? `${(a.household && a.home_room === room.roomId && a.household_name) || room.name || 'Group'} · ${a.display_name}` : a.display_name, text: body.replace(/\s+/g, ' ').slice(0, 1500),     // whole, to read when opened
          // …at that very message (?event=, chat-mx.js jumpTo; 4 Dec): the chat scrolls to it and lights it.
          link: `${inGroup ? `#/chat/${a.name}/group/${encodeURIComponent(room.roomId)}`
            : root ? `#/chat/${a.name}/thread/${encodeURIComponent(root)}` : `#/chat/${a.name}`}?event=${encodeURIComponent(e.getId())}` });
      }
    }
  }
  return out;
}

// Brain changes, one row per day for all the agents (22 Nov: they were most of the feed, one row
// per agent). The time is when the brain was saved (on the hour), so only the day is shown. A daily
// note's title is its date: say so in words. A page's summary loses its "Last changed 2026-…" tail.
const dayKey = (ts) => new Date(ts * 1000).toDateString();
const pageTitle = noteTitle;
export const cleanSummary = (t) => String(t || '').replace(/\s*·?\s*Last (changed|updated)\s+\d{4}-\d{2}-\d{2}[^.·]*\.?/gi, '').trim();
export function brainByDay(items) {
  const groups = new Map(), rest = [];
  for (const i of items) {
    if (i.kind !== 'brain') { rest.push(i); continue; }
    const k = dayKey(i.ts);
    const g = groups.get(k) || { ...i, id: `brain:${k}`, pages: [], ts: 0 };
    g.pages.push(i); g.ts = Math.max(g.ts, i.ts);
    groups.set(k, g);
  }
  for (const g of groups.values()) {
    const n = g.pages.length;
    const agents = [...new Set(g.pages.map((p) => p.agent))];
    const one = agents.length === 1;
    g.who = one ? g.pages[0].who : '';
    g.source = one ? `${g.pages[0].who}'s brain` : 'Brains';
    g.title = n === 1 ? pageTitle(g.pages[0].title) : `${n} pages changed`;
    g.text = n === 1 ? cleanSummary(g.pages[0].text) : g.pages.map((p) => pageTitle(p.title)).join(', ');
    g.link = n === 1 ? g.pages[0].link : one ? `#/brain/${agents[0]}` : '#/brain';
    g.dayOnly = true;
    rest.push(g);
  }
  return rest;
}

// The AI computer's off periods (16 Dec): the server sends one line a day ("ai-day:<date>", its spans in `spans`),
// kept in place as the day goes on: "AI computer was off 3 times · 5.2 h in all", each span when the row is opened.
// One still going on is its own live line (a problem, red). Older-shaped items (an off and an on event each, from
// before 16 Dec) are still paired into one row: "AI computer was off · 16:06–18:05 (2 h)" (22 Nov).
const hm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const span = (s) => (s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : `${Math.round(s / 360) / 10} h`.replace('.0 h', ' h'));
const between = (a, b) => `${dayKey(a) === dayKey(b) ? '' : `${new Date(a * 1000).toLocaleDateString([], { weekday: 'short' })} `}${hm(a)}–${hm(b)} (${span(b - a)})`;
export function aiDay(i) {
  const spans = (i.spans || []).filter((x) => Array.isArray(x) && x.length === 2 && x[1] >= x[0]);
  if (!spans.length) return { ...i, dayOnly: true };
  const total = spans.reduce((n, [a, b]) => n + (b - a), 0);
  const one = spans.length === 1;
  return { ...i, dayOnly: true, up: true, title: one ? 'AI computer was off' : `AI computer was off ${spans.length} times`,
    text: one ? between(...spans[0]) : `${span(total)} in all`, detail: one ? '' : spans.map(([a, b]) => between(a, b)).join(', ') };
}
export function outages(items) {
  const ai = items.filter((i) => i.kind === 'ai' && !i.spans).sort((a, b) => a.ts - b.ts);
  const out = items.filter((i) => !ai.includes(i)).map((i) => (i.kind === 'ai' && i.spans ? aiDay(i) : i));
  for (let k = 0; k < ai.length; k++) {
    const e = ai[k], next = ai[k + 1];
    if (!e.up && next && next.up) {
      out.push({ ...next, id: `ai:${e.ts}`, type: 'update', up: true, dayOnly: true, title: 'AI computer was off', text: between(e.ts, next.ts) });
      k += 1;
    } else if (!e.up) out.push(e);                  // still off (or its return is older than the week)
  }
  return out;
}

// A shared change that was made (14 Dec). Notifications shows what is for the person and what changed in their household,
// never agents talking among themselves: of the noticeboard, only a shared_change request its agent answered "accepted"
// (it answers so once the change is made, docs/noticeboard.md; "declined" when it could not) is shown, as the change
// itself ("Household calendar: bin days added"), with who asked under it, opening where the change is: the household
// calendar, the shared lists or the household brain, as the request or its answer names them, else its entry in the log.
// Questions, reminders, news, replies, declines and expired requests stay in Agent conversations only.
const PLACES = [
  { re: /\bcalendars?\b/i, name: 'Household calendar', link: () => '#/calendar', go: 'Open the calendar' },
  { re: /\blists?\b/i, name: 'Shared list', link: () => '#/lists', go: 'Open the lists' },
  { re: /\bbrain\b/i, name: 'Household brain', link: (m) => `#/brain/${encodeURIComponent(m.to)}`, go: 'Open the brain' },
];
const PAST = { add: 'added', put: 'added', remove: 'removed', delete: 'deleted', move: 'moved', change: 'changed', update: 'updated',
  rename: 'renamed', set: 'set', mark: 'marked', cancel: 'cancelled', create: 'created' };
const WHERE = /\s+(?:to|in|into|on|onto|from|off)\s+(?:the\s+|our\s+)?(?:household|shared|family|house)?\s*(?:'s\s+)?(?:[a-z-]+\s+)?(?:calendar|list|brain)\b/i;
export function changeWords(text) {
  const t = String(text || '').replace(/\s+/g, ' ').trim().replace(/^[^:]{1,40}\b(?:proposes|asks|suggests|wants)\b[^:]{0,20}:\s*/i, '').replace(/^(?:please|could you|can you)\s+/i, '').replace(/[.!?]+$/, '');
  const short = t.replace(WHERE, '').replace(/\s+(?:please)$/i, '').trim();
  const m = short.match(/^([a-z]+)\s+(.+)$/i);
  if (m && PAST[m[1].toLowerCase()]) return `${m[2].replace(/^the\s+/i, '')} ${PAST[m[1].toLowerCase()]}`;
  return short || t;
}
export function sharedChange(m) {
  if (!m || m.kind !== 'shared_change' || m.status !== 'accepted') return null;
  const place = PLACES.find((p) => p.re.test(m.text || '')) || PLACES.find((p) => p.re.test(m.answer || ''));
  return { id: `nb:${m.id}`, kind: 'shared', type: 'update', ts: m.answered_at || m.ts || 0,      // when it was made
    title: `${place ? place.name : 'Household'}: ${changeWords(m.text)}`,
    text: [`Asked by ${m.from_name}`, m.answer].filter(Boolean).join(' · '),
    link: place ? place.link(m) : `#/noticeboard/log?m=${m.id}`, go: place ? place.go : 'Open the log' };
}

// Everything for the feed, newest first, each marked new or not.
export async function feed() {
  const [server, nb, agents, adv, people] = await Promise.all([
    getJSON('/api/v2/notifications').catch(() => ({ items: [], seen_until: 0 })),
    getJSON('/api/v2/noticeboard').catch(() => ({ waiting: [], log: [] })),
    getJSON('/api/v2/agents').then((d) => d.agents || []).catch(() => []),
    getJSON('/api/v2/advisor').catch(() => null),                 // not set up: nothing from it
    getJSON('/api/v2/me/people').catch(() => ({ people: [] })),
  ]);
  const nameOf = Object.fromEntries((people.people || []).map((p) => [p.username, p.display_name]));
  const agentName = Object.fromEntries(agents.map((a) => [a.name, a.display_name]));
  // The Advisor: questions waiting for your yes, and people asking for more budget.
  const advisor = adv ? [
    ...(adv.pending || []).map((p) => ({ id: `adv:${p.id}`, kind: 'advisor', type: 'needs', ts: p.created, title: `${agentName[p.agent] || p.agent} wants to ask Claude`,
      text: p.question, link: '#/advisor' })),
    ...Object.entries(adv.everyone || {}).flatMap(([who, info]) => (info.requests || []).map((q) => ({ id: `budget:${q.id}`, kind: 'budget', type: 'needs',
      ts: q.created || Date.now() / 1000, title: `${nameOf[who] || who} asks for more Advisor budget`, text: q.reason, link: '#/advisor' }))),
  ] : [];
  const seen = Number(server.seen_until || 0);
  const read = new Set(server.read_ids || []);
  const since = Date.now() / 1000 - DAYS * 86400;
  // Agents talking among themselves is not a notification (14 Dec): only a shared change that was made shows, as the change.
  const changes = (nb.log || []).map(sharedChange).filter((i) => i && i.ts >= since);
  // Settings › Notifications (30 Nov): the server leaves out the kinds switched off; these are read here.
  // An exchange at the house speaker posted in the chat follows its own line, At the house speaker (2 Dec).
  const hidden = new Set(server.hidden || []);
  const chats = hidden.has('agent_messages') && hidden.has('speaker_chat') ? []
    : (await unreadFromAgents(agents).catch(() => [])).filter((i) => !hidden.has(i.speaker ? 'speaker_chat' : 'agent_messages'));
  const items = [...advisor, ...chats, ...brainByDay(outages(server.items || [])), ...changes].sort((a, b) => b.ts - a.ts)
    // Mark all read (8 Dec) holds for unread chat messages too: before, an unread one stayed new whatever was marked.
    .map((i) => ({ ...i, fresh: !read.has(i.id) && i.ts > seen }));
  return { items, waiting: nb.waiting || [], seen, read, alerts: server.alerts || [] };
}

// The number on the bell: what waits on you, plus your agents' messages you have not read. New updates get a ring on the
// screen but no number (they need nothing from you). Split, so the badge can say what it counts.
export async function countNew(f = null) {
  const { items, waiting } = f || await feed();
  const needs = waiting.length + items.filter(urgent).length;
  const fresh = items.filter((i) => !urgent(i) && i.type === 'message' && i.fresh);
  // The menu's dots (11 Dec): the screens where what the bell counts is waiting (an unread message from an agent is on
  // Agents, a question for Claude on Claude Advisor…). Notifications itself has the number.
  const screens = [...new Set([...items.filter(urgent), ...fresh].map((i) => (String(i.link || '').match(/^#\/([a-z-]+)/) || [])[1]).filter((s) => s && s !== 'noticeboard' && s !== 'notifications'))];
  if (screens.includes('chat')) screens.push('agents');        // an agent's unread answer: on Agents too, where its chat opens from
  return { needs, messages: fresh.length, total: needs + fresh.length, screens };
}

// Email's dot (11 Dec): something on the Email page needs you (a draft that waits, an email that may need a reply):
// what its "Needs you" counts. False without a mailbox, or when it could not be asked.
export async function emailNeeds() {
  const [outbox, inbox] = await Promise.all(['/api/v2/mail/outbox', '/api/v2/mail/inbox'].map((u) => getJSON(u).catch(() => null)));
  const open = ((outbox && outbox.drafts) || []).filter((x) => x.state !== 'sent');
  const keys = new Set(open.map((x) => x.key));
  return open.some((x) => !x.answered) || ((inbox && inbox.conversations) || []).some((c) => c.suggestion !== 'no' && !keys.has(c.draft));
}

// Seen where it is (22 Dec): the screen now open is where these lead, so they are read without a visit to
// Notifications, and their phone alerts are taken back (push.py handle_looked). Not what needs an answer (that
// stays until it is dealt with) nor a chat message (read in the chat itself). Notifications has its own.
const screenOf = (link) => { let t = String(link || ''); try { t = decodeURIComponent(t); } catch (e) { /* as it is */ }
  const [p, q = ''] = t.split('?'); return [p.replace(/\/+$/, ''), q]; };
export function leadsHere(link, at) {
  const [lp, lq] = screenOf(link), [ap, aq] = screenOf(at);
  return lp.startsWith('#/') && !/^#\/(noticeboard|notifications)$/.test(lp) && lp === ap && (!lq || lq === aq);
}
export async function visited(f, at) {
  if (/^#\/(noticeboard|notifications)(\/|\?|$)/.test(at) || !/^#\/./.test(at)) return 0;
  const seen = f.items.filter((i) => i.fresh && !urgent(i) && i.kind !== 'chat' && leadsHere(i.link, at));
  for (const i of seen) i.fresh = false;
  import('./push.js').then((p) => p.clearAt((link) => leadsHere(link, at))).catch(() => {});
  await Promise.all([
    seen.length ? api('/api/v2/notifications/read', { method: 'POST', body: { ids: seen.slice(0, 100).map((i) => i.id) } }).catch(() => {}) : null,
    // (asked only when an alert still out leads here: most screens send nothing)
    (f.alerts || []).some((link) => leadsHere(link, at)) ? api('/api/v2/push/looked', { method: 'POST', body: { at } }).catch(() => {}) : null]);
  return seen.length;
}

export const markSeen = () => api('/api/v2/notifications/seen', { method: 'POST' }).catch(() => {});

// One notification read (a tap, 22 Nov). A chat message is also marked read in Matrix, up to it, so
// it clears in the chat, on the phone and in another Matrix app too.
export async function markRead(item) {
  const done = api('/api/v2/notifications/read', { method: 'POST', body: { ids: [item.id] } }).catch(() => {});
  if (item.kind === 'chat' && item.room && item.event) {
    try {
      const c = await mx.get();
      const ev = c.getRoom(item.room)?.findEventById(item.event);
      if (ev) await c.sendReadReceipt(ev);
    } catch (e) { /* the server keeps it read for Logos anyway */ }
  }
  await done;
}
// Everything read (8 Dec): the chat messages among ``items`` are also marked read in Matrix, up to the newest of each
// room, so they clear in the chat and on the phone as a tap does.
export async function markAllRead(items = []) {
  const done = api('/api/v2/notifications/read', { method: 'POST', body: { all: true } }).catch(() => {});
  const last = {};
  for (const i of items) if (i.kind === 'chat' && i.room && i.event && (!last[i.room] || i.ts > last[i.room].ts)) last[i.room] = i;
  if (Object.keys(last).length) {
    try {
      const c = await mx.get();
      await Promise.all(Object.values(last).map((i) => {
        const ev = c.getRoom(i.room)?.findEventById(i.event);
        return ev ? c.sendReadReceipt(ev).catch(() => {}) : null;
      }));
    } catch (e) { /* the server keeps them read for Logos anyway */ }
  }
  await done;
}
