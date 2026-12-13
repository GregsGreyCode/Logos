// The chats column (13 Dec): from 1100 px, every Agents screen (#/chat, an agent's chat, a group, a thread) has the
// same list on its left (rooms-list.js), kept in the app shell outside the view that route() throws away: it is not
// redrawn, does not fade in again and keeps its scroll place when you go from one chat to another. The open chat's
// row is lit, and the open agent's conversations sit under its row (nest, chat-mx.js). Under 1100 px, with no Matrix in
// this browser, or hidden by the person (⋯ › Chat · Hide chats), there is no column and each screen is as it was.
import { h, getJSON, besidePath } from './util.js';

const html = document.documentElement;
const BIG = window.matchMedia('(min-width: 1100px)');
const KEY = 'logos.rail', OLD_KEY = 'logos.side.wide';
let want = null;                              // the conversations asked for before their row is drawn
let aside = null, list = null, agentsKept = null, stamp = 0, ready = Promise.resolve(), nestEl = null, nestRoom = '', last = false;

// The chat's "closed" choice used to be the pinned column's (logos.side.wide); it is this one's now.
try { if (localStorage.getItem(OLD_KEY) === 'closed') localStorage.setItem(KEY, 'hidden'); localStorage.removeItem(OLD_KEY); } catch (e) { /* private window */ }
const kept = () => { try { return localStorage.getItem(KEY) === 'hidden'; } catch (e) { return false; } };
html.classList.toggle('rail-hidden', kept());

// `#/chat/gary/thread/x` is the row of `#/chat/gary`; a group is its own row; the Agents page and `?beside=` none.
export function roomPathOf(hash) {
  const m = String(hash).split('?')[0].match(/^#\/chat\/([^/]+)(\/group\/[^/]+)?/);
  return m && m[1] !== 'room' ? `#/chat/${m[1]}${m[2] || ''}` : null;
}
export const shown = () => BIG.matches && html.classList.contains('rail-on') && !html.classList.contains('rail-hidden') && !html.classList.contains('panel-tuck');
export const setHidden = (hide) => {
  try { if (hide) localStorage.setItem(KEY, 'hidden'); else localStorage.removeItem(KEY); } catch (e) { /* this visit only */ }
  html.classList.toggle('rail-hidden', !!hide);
};
export const whenReady = () => ready;

// Whoever turns the column on or off (the person, a side panel needing the room, the window's width) is heard by the
// chat, which moves the conversations list between the column and its own panel (chat-mx.js placeList).
// html.rail-shown is what the header's CSS reads (no ‹ and ▾ while it is on screen).
const tell = () => { const now = shown(); if (now !== last) { last = now; html.classList.toggle('rail-shown', now); window.dispatchEvent(new Event('logos:rail')); } };
new MutationObserver(tell).observe(html, { attributes: true, attributeFilter: ['class'] });
BIG.addEventListener('change', () => { sync(location.hash); tell(); });

const rowOf = (path) => (list && path ? list.rowOf(path) : null);
function place() {                            // the nest goes right after its agent's row, whenever the list is drawn again
  if (want && !nestRoom && rowOf(want.room)) { nest(want.room, want.nodes); return; }
  if (!nestEl || !nestRoom) return;
  const row = rowOf(nestRoom);
  if (row) row.after(nestEl); else nestEl.remove();
}
// The conversations of the open agent, under its row. Replaces any earlier nest in the same element, so switching threads
// of one agent does not flicker. False: no column (the chat then shows them in its own panel).
export function nest(roomPath, nodes) {
  if (!list || !shown()) return false;
  if (!rowOf(roomPath)) { want = { room: roomPath, nodes }; return true; }   // the list is not drawn yet: placed when it is
  want = null;
  if (!nestEl) nestEl = h('div', { class: 'rail-nest', role: 'group', 'aria-label': 'Conversations' });
  nestRoom = roomPath;
  nestEl.replaceChildren(...nodes);
  place();
  return true;
}
export function unnest() { want = null; if (nestEl) { nestEl.remove(); nestEl.replaceChildren(); } nestRoom = ''; }

// Only when the lit row is off screen (owner rule: the view moves only to point attention).
function lookAtLit() {
  const row = aside && aside.querySelector('a.void-group[aria-current="page"]');
  if (!row) return;
  const r = row.getBoundingClientRect(), a = aside.getBoundingClientRect();
  if (r.top < a.top || r.bottom > a.bottom) row.scrollIntoView({ block: 'nearest' });
}

async function agentsOf() {
  if (!agentsKept) agentsKept = getJSON('/api/v2/agents').then((d) => (d.agents || []).filter((a) => a.matrix_id)).catch(() => { agentsKept = null; return []; });
  return agentsKept;
}
async function build(agents) {
  if (list) return;
  const { roomsList } = await import('./rooms-list.js');
  if (list) return;
  list = roomsList(agents, { pageSize: Infinity, onDraw: place });
  aside.append(list.el);
  subscribe();
}
// Live counts: besides the 15 s refresh, a new message or a read marker redraws the list (debounced). Not waited for:
// the chat connection may be slow to come, and the column must not be.
async function subscribe() {
  try {
    const mx = await import('./mx.js');
    const [c, m] = await Promise.all([mx.get(), mx.sdk()]);
    let t = 0;
    const soon = () => { if (!t) t = setTimeout(() => { t = 0; if (html.classList.contains('rail-on')) list.refresh(); }, 500); };
    for (const ev of [m.RoomEvent?.Timeline, m.RoomEvent?.Receipt, m.RoomEvent?.AccountData]) if (ev) c.on(ev, soon);
  } catch (e) { /* the 15 s refresh still runs */ }
}
function setOn(on) {
  html.classList.toggle('rail-on', on);
  if (aside) aside.hidden = !on;
  if (list) list.setActive(on);
  if (!on) unnest();
}

// Called by route() for every hash change, before the old screen is cleaned up and the new one drawn.
export function sync(hash) {
  aside ||= document.getElementById('rooms-rail');
  if (!aside) return;
  const mine = ++stamp, room = roomPathOf(hash);
  const chat = /^#\/chat(\/|$|\?)/.test(hash);
  if (want && want.room !== room) want = null;
  if (nestEl && nestRoom && nestRoom !== room) unnest();   // another room: its conversations are not this one's
  if (!chat || !BIG.matches) { setOn(false); ready = Promise.resolve(); return; }   // under 1100 px the pages keep their own lists
  ready = (async () => {
    const mx = await import('./mx.js');
    const agents = mx.saved() ? await agentsOf() : [];
    if (mine !== stamp) return;
    if (!agents.length) { setOn(false); return; }
    await build(agents);
    if (mine !== stamp) return;
    setOn(true);
    list.setHere(room);
    requestAnimationFrame(lookAtLit);
  })();
}

// A plain click on a row keeps the chat beside the first one (#/chat/<row>?beside=…, 28 Nov).
document.addEventListener('click', (e) => {
  const a = e.target.closest?.('#rooms-rail a.void-group[href^="#/chat/"]');
  const beside = a && besidePath();
  if (!beside || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
  const to = a.getAttribute('href').split('?')[0];
  e.preventDefault();
  location.hash = `${to}${to.replace(/^#\/chat\//, '') === beside ? '' : `?beside=${beside}`}`;
});
