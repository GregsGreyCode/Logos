// The chats column (13 Dec): from 1100 px, every Agents screen (#/chat, an agent's chat, a group, a thread) has the
// same list on its left (rooms-list.js), kept in the app shell outside the view that route() throws away: it is not
// redrawn, does not fade in again and keeps its scroll place when you go from one chat to another. The open chat's
// row is lit, and the open agent's conversations sit under its row (nest, chat-mx.js). Under 1100 px, with no Matrix in
// this browser, or hidden by the person (⋯ › Chat · Hide chats), there is no column and each screen is as it was.
import { h, getJSON } from './util.js';

const html = document.documentElement;
const BIG = window.matchMedia('(min-width: 1100px)');
const KEY = 'logos.rail', OLD_KEY = 'logos.side.wide';
let want = null;                              // the conversations asked for before their row is drawn
let nestWait = 0;
let aside = null, list = null, agentsKept = null, stamp = 0, ready = Promise.resolve(), nestEl = null, nestRoom = '', last = false;
let actsEl = null, actsRoom = '', wantActs = null;     // the open chat's ⋯ and panel buttons, on its lit row

// The chat's "closed" choice used to be the pinned column's (logos.side.wide); it is this one's now.
try { if (localStorage.getItem(OLD_KEY) === 'closed') localStorage.setItem(KEY, 'hidden'); localStorage.removeItem(OLD_KEY); } catch (e) { /* private window */ }
const kept = () => { try { return localStorage.getItem(KEY) === 'hidden'; } catch (e) { return false; } };
html.classList.toggle('rail-hidden', kept());

// `#/chat/gary/thread/x` is the row of `#/chat/gary`; a group is its own row; the Agents page none.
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
  if (wantActs && !actsRoom && rowOf(wantActs.room)) { hang(wantActs.room, wantActs.nodes); }
  else if (actsEl && actsRoom) { const r = rowOf(actsRoom); if (r) r.append(actsEl); else actsEl.remove(); }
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
  // Another thread of the same agent (14 Dec: "when I jump between threads the dropdown reloads"): the new chat's list
  // starts empty and fills a moment later; the one on screen stays until it has its rows, then gives way in one step.
  const fresh = nodes[0];
  if (nestRoom === roomPath && nestEl.childElementCount && fresh && !fresh.childElementCount) {
    const mine = ++nestWait;
    const swap = () => {
      if (mine !== nestWait || nestRoom !== roomPath) return;
      obs.disconnect();
      // "Earlier chats" (14 Dec: "refreshes as well"): it is shown once its own list has come, often after the rows; the
      // same agent has the same earlier chats, so the new one shows straight away as the old one was, count and fold.
      const was = nestEl.querySelector(':scope > .conv-archive'), now = nodes.find((n) => n?.classList?.contains('conv-archive'));
      if (was && now && !was.hidden && now.hidden) {
        const n = now.querySelector('.conv-archive-n'), o = was.querySelector('.conv-archive-n');
        if (n && o && !n.textContent) n.textContent = o.textContent;
        now.hidden = false;
        now.open = was.open;
      }
      nestEl.replaceChildren(...nodes); place();
    };
    const obs = new MutationObserver(() => { if (fresh.childElementCount) swap(); });
    obs.observe(fresh, { childList: true });
    setTimeout(swap, 1500);
    return true;
  }
  nestWait++;
  nestRoom = roomPath;
  nestEl.replaceChildren(...nodes);
  place();
  return true;
}
export function unnest() { want = null; if (nestEl) { nestEl.remove(); nestEl.replaceChildren(); } nestRoom = ''; }

// The open chat's own buttons (its ⋯ menu, the side panel's button) on its lit row, since the chat has no top bar while the
// column shows (13 Dec). The chat lends the nodes and takes them back (chat-mx.js placeActs). False: no column.
export function hang(roomPath, nodes) {
  if (!list || !shown()) return false;
  if (!rowOf(roomPath)) { wantActs = { room: roomPath, nodes }; return true; }
  wantActs = null;
  if (!actsEl) { actsEl = h('div', { class: 'rail-acts' }); actsEl.addEventListener('toggle', onMenu, true); }
  actsRoom = roomPath;
  actsEl.replaceChildren(...nodes);
  place();
  return true;
}
export function unhang() { wantActs = null; if (actsEl) { actsEl.remove(); actsEl.replaceChildren(); } actsRoom = ''; }
// A menu opened from the column pops out beside its button, fixed to the window (the column scrolls and would cut it short).
function onMenu(e) {
  const d = e.target;
  if (!d.matches?.('details.agent-menu')) return;
  // The column's frosted blur makes it the frame a "fixed" menu is drawn in, and the column cuts it at its edge
  // (13 Dec: the ⋯ menu was cut by the chat): no blur while a menu is open, so the window is the frame.
  if (aside) aside.classList.toggle('rail-menu-open', !!(actsEl && actsEl.querySelector('details.agent-menu[open]')));
  if (!d.open) return;
  const lst = d.querySelector('.agent-menu-list'), b = d.getBoundingClientRect();
  if (!lst) return;
  lst.style.cssText = 'position:fixed;right:auto;bottom:auto;top:0;left:0';
  const r = lst.getBoundingClientRect(), W = window.innerWidth, H = window.innerHeight;
  const left = Math.min(Math.max(8, b.left), W - r.width - 8), top = b.bottom + r.height + 8 > H ? Math.max(8, b.top - r.height - 6) : b.bottom + 6;
  lst.style.left = `${left}px`; lst.style.top = `${top}px`;
  const got = lst.getBoundingClientRect();                  // an ancestor's filter can make "fixed" relative to itself: correct by the difference
  if (Math.abs(got.left - left) > 1 || Math.abs(got.top - top) > 1) { lst.style.left = `${left - (got.left - left)}px`; lst.style.top = `${top - (got.top - top)}px`; }
}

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
  list = roomsList(agents, { pageSize: Infinity, onDraw: place, headLink: true });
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
  if (!on) { unnest(); unhang(); }
}

// Called by route() for every hash change, before the old screen is cleaned up and the new one drawn.
export function sync(hash) {
  aside ||= document.getElementById('rooms-rail');
  if (!aside) return;
  const mine = ++stamp, room = roomPathOf(hash);
  const chat = /^#\/chat(\/|$|\?)/.test(hash);
  if (want && want.room !== room) want = null;
  if (wantActs && wantActs.room !== room) wantActs = null;
  if (actsEl && actsRoom && actsRoom !== room) unhang();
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
    list.setHere(room || (/^#\/chat\/?(\?|$)/.test(hash) ? '#/chat' : null));
    requestAnimationFrame(lookAtLit);
  })();
}
