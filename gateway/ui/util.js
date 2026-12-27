// Small helpers shared by every screen.
import * as reach from './reach.js';
import { flushDrafts } from './drafts.js';

// "Alex's agent" -> "Alex's", "Household agent" -> "Household": for a phone's narrow switches.
export const shortName = (name) => String(name || '').replace(/\s+agent$/i, '') || name;

// The full name for wide screens and the short one for phones; CSS shows one of the two.
export function agentLabel(name) {
  return [h('span', { class: 'name-full' }, name), h('span', { class: 'name-short', 'aria-hidden': 'true' }, shortName(name))];
}

// The household agent by its own name (4 Dec: the household calls it by the name it was given in Agents › Settings,
// never a fixed "Home"): its display name from /api/v2/agents (`household: true`), asked at most every 30 s.
// householdAgentName() resolves to it ('' when there is none); hhName() is a word for a sentence drawn at once, "the
// household agent" (or "The ..." with cap) until the name is in.
let hhAsked = null, hhAt = 0;
export function householdAgentName() {
  if (!hhAsked || Date.now() - hhAt > 30000) {
    hhAt = Date.now();
    hhAsked = getJSON('/api/v2/agents').then((d) => {
      const a = (d.agents || []).find((x) => x.household);         // yours: the one of your household
      return a ? String(a.display_name || '') : '';
    }).catch(() => { hhAsked = null; return ''; });
  }
  return hhAsked;
}
export function hhName(cap = false) {
  const el = h('span', { class: 'hh-agent-name' }, cap ? 'The household agent' : 'the household agent');
  householdAgentName().then((n) => { if (n) el.textContent = n; });
  return el;
}

// SVG icons (h() makes HTML elements, which cannot draw SVG).
export function icon(paths) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('class', 'icon');
  for (const d of paths) {
    const p = document.createElementNS(ns, 'path');
    p.setAttribute('d', d);
    svg.append(p);
  }
  return svg;
}

// A few shared icon shapes (24-unit stroke paths), for buttons whose words are too long on a phone.
export const ICONS = {
  clip: ['M21 11.5l-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l9.2-9.2a3.7 3.7 0 0 1 5.2 5.2l-9.2 9.2a1.8 1.8 0 0 1-2.6-2.6l8.5-8.5'],
  file: ['M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z', 'M14 3v5h5', 'M9 13h6M9 17h6'],
  send: ['M5 12h14', 'M13 6l6 6-6 6'],
  // An event's Directions and Share (10 Dec): the turn arrow in a diamond, as map apps draw it, and the three joined dots.
  directions: ['M12 2.5l9.5 9.5-9.5 9.5L2.5 12z', 'M9 15v-3a1.5 1.5 0 0 1 1.5-1.5H15', 'M13 8.5l2 2-2 2'],
  share: ['M18 2.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5z', 'M6 9.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5z', 'M18 16.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5z', 'M8.2 10.8l7.6-4.5', 'M8.2 13.2l7.6 4.5'],
  external: ['M14 4h6v6', 'M20 4l-9 9', 'M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5'],
  lock: ['M6 11h12v9H6z', 'M8 11V8a4 4 0 0 1 8 0v3'],
  eye: ['M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z', 'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z'],
  eyeOff: ['M3 3l18 18', 'M10.6 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3.2 4.2', 'M6.6 6.6C3.8 8.4 2 12 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6'],
  mic: ['M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z', 'M5 11a7 7 0 0 0 14 0', 'M12 18v3'],
  home: ['M4 11l8-6 8 6v8H4z', 'M10 19v-5h4v5'],
  chat: ['M4 5h16v11H9l-5 4z'],
  doc: ['M5 4h10l4 4v12H5z', 'M9 12h6M9 16h6'],
  bell: ['M6 9a6 6 0 0 1 12 0c0 6 2 7 2 7H4s2-1 2-7', 'M10 20a2 2 0 0 0 4 0'],
  clock: ['M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18', 'M12 7v5l3 2'],
  calendar: ['M4 6h16v14H4z', 'M4 10h16', 'M8 3v5M16 3v5'],
  pencil: ['M4 20h4L19 9l-4-4L4 16z', 'M13.5 6.5l4 4'],
  plus: ['M12 5v14', 'M5 12h14'],
  check: ['M5 12l5 5 9-10'],
  list: ['M9 6h11', 'M9 12h11', 'M9 18h11', 'M4.5 6h.01', 'M4.5 12h.01', 'M4.5 18h.01'],
  agents: ['M12 3l8 4.5v9L12 21l-8-4.5v-9z', 'M12 12l8-4.5', 'M12 12v9', 'M12 12L4 7.5'],
  shield: ['M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z', 'M8.5 12l2.5 2.5 4.5-5'],
  chip: ['M7 7h10v10H7z', 'M10 3v4', 'M14 3v4', 'M10 17v4', 'M14 17v4', 'M3 10h4', 'M3 14h4', 'M17 10h4', 'M17 14h4'],
  people: ['M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z', 'M2 21v-1a6 6 0 0 1 12 0v1', 'M16 3.5a4 4 0 0 1 0 7', 'M22 21v-1a6 6 0 0 0-4-5.6'],
  gear: ['M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z', 'M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z'],
  logout: ['M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4', 'M16 17l5-5-5-5', 'M21 12H9'],
  chart: ['M5 20V11', 'M12 20V4', 'M19 20v-6'],
  archive: ['M3 4h18v4H3z', 'M5 8v11a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8', 'M10 12h4'],
  pulse: ['M3 12h4l3-7 4 14 3-7h4'],
  refresh: ['M20 11a8 8 0 1 0-2.3 5.7', 'M20 4v7h-7'],
  stop: ['M7 7h10v10H7z'],
  next: ['M6 5.5v13l9.5-6.5z', 'M18 6v12'],
  previous: ['M18 5.5v13L8.5 12z', 'M6 6v12'],
  pause: ['M9 6v12', 'M15 6v12'],
  play: ['M8 5.5v13l10.5-6.5z'],
  layout: ['M4 4h16v16H4z', 'M4 9h16', 'M9 9v11'],         // a page's parts: a bar along the top, a side menu (Settings › Layout, 5 Dec)
  close: ['M6 6l12 12', 'M18 6L6 18'],
  trash: ['M5 7h14', 'M10 7V4h4v3', 'M7 7l1 13h8l1-13'],
  // Settings rows (F45)
  palette: ['M12 3a9 9 0 0 0 0 18c1.1 0 1.8-.8 1.8-1.7 0-.5-.2-.9-.5-1.2-.3-.3-.5-.7-.5-1.2 0-.9.8-1.7 1.8-1.7H17a4 4 0 0 0 4-4c0-4.6-4-8.2-9-8.2z',
    'M7.5 11.5h.01', 'M10 7.5h.01', 'M14.5 7.5h.01', 'M17 11h.01'],
  mail: ['M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z', 'M3.5 6.5l8.5 6 8.5-6'],
  speaker: ['M4 9h4l5-4v14l-5-4H4z', 'M16.5 8.5a5 5 0 0 1 0 7', 'M19 6a8.5 8.5 0 0 1 0 12'],
  play: ['M8 5l11 7-11 7z'],
  plug: ['M9 3v5', 'M15 3v5', 'M6 8h12v4a6 6 0 0 1-12 0z', 'M12 18v3'],
  bulb: ['M9 18h6', 'M10 21h4', 'M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z'],
  update: ['M12 4v11', 'M7.5 10.5L12 15l4.5-4.5', 'M5 20h14'],
  user: ['M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z', 'M4 21v-1a7 7 0 0 1 16 0v1'],
  chevron: ['M9 6l6 6-6 6'],
  // A pin (4 Dec): a list kept on Home. The house is whose list it is (the household's), so this is not a house.
  pin: ['M12 17v5', 'M9 10.8a2 2 0 0 1-1.1 1.8l-1.8.9A2 2 0 0 0 5 15.2V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.8a2 2 0 0 0-1.1-1.7l-1.8-.9a2 2 0 0 1-1.1-1.8V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z'],
  back: ['M19 12H5', 'M11 6l-6 6 6 6'],
  search: ['M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z', 'M20 20l-4-4'],
  store: ['M5 8h14l-1.2 12H6.2z', 'M9 11V7a3 3 0 0 1 6 0v4'],          // a shopping bag: Skills, the agents' store (5 Dec)
  globe: ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z', 'M3 12h18', 'M12 3c2.5 2.5 3.8 5.5 3.8 9s-1.3 6.5-3.8 9c-2.5-2.5-3.8-5.5-3.8-9S9.5 5.5 12 3z'],
  alert: ['M12 4l9 16H3z', 'M12 10v4', 'M12 17h.01'],
  advisor: ['M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z', 'M18.5 15.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z'],
};

// On a phone a table becomes a list of small blocks; each cell is labelled with its column.
export function labelTables(root) {
  for (const table of root.querySelectorAll('table')) {
    const heads = [...table.querySelectorAll('thead th')].map((th) => th.textContent.trim());
    for (const row of table.querySelectorAll('tbody tr')) {
      [...row.children].forEach((td, i) => { if (heads[i] && !td.dataset.label) td.dataset.label = heads[i]; });
    }
  }
}

// The Logos mark is grey at rest and cycles through colours while an agent is working.
const busy = new Set();
export function working(who, on) {
  if (on) busy.add(who); else busy.delete(who);
  for (const el of document.querySelectorAll('.logo')) el.classList.toggle('busy', busy.size > 0);
}
// The logo says whether the AI computer is on (21 Nov): in colour when it is, grey when it is off,
// cycling while an agent works. up: true, false, or null (no agent uses a local model: shown as on).
// "14:00" from epoch seconds, in the device's own clock style ("02:00 PM" or "14:00"): the one clock formatter, used
// by when() too, so a time reads the same in the chat, the lists and the logo.
export const clockTime = (epoch) => new Date(epoch * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
// What a model test on its own means for everyone else (11 Dec): the agents wait until it ends. One wording, for
// the chat's line and the list of what needs attention.
export const testingWords = (until) => `Being tested until ${clockTime(until)}. Messages will be answered after.`;
let aiLast = { up: null, testing: null };
// The last word on the AI computer: { up, testing } (testing: epoch seconds the model is held for a model test until, or null).
export const aiNow = () => ({ up: aiLast.up, testing: aiLast.testing && aiLast.testing * 1000 > Date.now() ? aiLast.testing : null });
// testing: the model is held for a model test until then (epoch seconds; null: not held). The agents wait.
export function aiState(up, offSince = null, testing = null) {
  const off = up === false;
  testing = testing && testing * 1000 > Date.now() ? testing : null;
  aiLast = { up, testing };
  document.documentElement.classList.toggle('ai-off', off);
  const at = offSince ? new Date(offSince * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
  const words = off ? `AI computer off${at ? ` since ${at}` : ''} · replies when it's back`
    : testing ? `Model being tested until ${clockTime(testing)} · replies after` : 'AI computer on';
  for (const el of document.querySelectorAll('.logo')) {
    el.dataset.ai = words;
    if (!el.classList.contains('busy')) el.title = words;
  }
  for (const a of document.querySelectorAll('.logo-link')) a.title = `Logos · Home · ${words}`;
  // A chat's "AI computer off" line listens (chat-mx.js), so it goes when the logo's own check says the computer is back.
  try { window.dispatchEvent(new CustomEvent('logos-ai', { detail: { up, testing } })); } catch (e) { /* an old browser: the line asks by itself */ }
}
// "Nothing here" is always the same quiet line: no box, no table, no logo.
export const none = (text) => h('p', { class: 'none' }, text);
// Loading (22 Nov): the shape of what is coming, softly shimmering, instead of "Loading…": rows (a
// list), cards, bubbles (a chat), tiles or a card. It fades in only if the wait is noticeable, so a quick
// answer never flashes it. Screen readers hear "Loading".
const W = [72, 54, 86, 64, 78, 48];
const SHAPES = {
  rows: (i) => h('div', { class: 'sk-row' }, h('span', { class: 'sk sk-dot' }),
    h('span', { class: 'sk-lines' }, h('span', { class: 'sk sk-line', style: `width:${W[i % 6]}%` }), h('span', { class: 'sk sk-line thin', style: `width:${W[(i + 3) % 6] - 18}%` }))),
  cards: (i) => h('div', { class: 'sk sk-card' }, h('span', { class: 'sk-in', style: `width:${W[i % 6] - 20}%` }), h('span', { class: 'sk-in thin', style: `width:${W[(i + 2) % 6]}%` })),
  bubbles: (i) => h('div', { class: `sk sk-bubble${i % 2 ? ' me' : ''}`, style: `width:${W[i % 6]}%;height:${i % 3 ? 44 : 68}px` }),
  tiles: () => h('div', { class: 'sk sk-tile' }),
  card: () => h('div', { class: 'sk sk-card tall' }),
};
export const loading = (shape = 'rows', n = 3) => h('div', { class: `loading sk-${shape}`, role: 'status', 'aria-label': 'Loading' },
  ...Array.from({ length: n }, (_, i) => (SHAPES[shape] || SHAPES.rows)(i)));

// The first real content after a wait fades in, rather than appearing all at once.
export function reveal(el) {
  if (!el) return;
  // (Not "reveal": that class is the password box with its eye, display: flex; it laid a fading list out
  // in a row for half a second, 23 Nov.)
  el.classList.remove('fade-up');
  void el.offsetWidth;                         // restart the animation
  el.classList.add('fade-up');
  setTimeout(() => el.classList.remove('fade-up'), 600);
}

// Put the cursor in a text box only where there is a real keyboard: on a phone, focusing it pops the
// on-screen keyboard up before the person has chosen to type.
export function focusIfKeyboard(el) {
  if (el && window.matchMedia('(hover: hover) and (pointer: fine)').matches) el.focus();
}

// Enter sends a chat message only where there is a real keyboard (1 Dec, via an agent: on the phone Enter sent
// half-written messages): on a touch screen Enter makes a new line and only the Send button sends. Shift+Enter and
// Alt+Enter are always a new line (2 Dec); Enter while a word is still being composed (IME) never sends.
export const enterSends = () => window.matchMedia('(hover: hover) and (pointer: fine)').matches;
export const isSendKey = (e) => e.key === 'Enter' && !e.shiftKey && !e.altKey && !e.isComposing && enterSends();
// The keydown of a message box: Alt+Enter puts a new line in (browsers do not, as they do for Shift+Enter); a send
// key calls send. True when it handled the key.
export function newLineKey(e) {
  if (e.key !== 'Enter' || e.isComposing || !e.altKey || e.ctrlKey || e.metaKey) return false;
  e.preventDefault();
  const t = e.target;
  t.setRangeText('\n', t.selectionStart, t.selectionEnd, 'end');
  t.dispatchEvent(new Event('input', { bubbles: true }));
  return true;
}
export function messageKey(e, send) {
  if (newLineKey(e)) return true;
  if (isSendKey(e)) { e.preventDefault(); send(); return true; }
  return false;
}

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c != null) el.append(c.nodeType ? c : document.createTextNode(c));
  return el;
}

export function csrf() {
  const m = document.cookie.match(/(?:^|; )csrf_token=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : '';
}

// Whether the page may reload itself now without losing anything: nothing typed, no photo waiting, no
// message that has not gone (the Matrix library does not keep those across a reload).
// Every reload the page makes by itself goes through here (30 Nov: "logos in prod has a refresh every so often"):
// the reason is kept for a moment, and the next page tells the server once (reloadedBecause), so the dashboard's
// request log says which kind it was: update, chat-stall, chat-push or back-online.
const RELOAD_KEY = 'logos-reloaded';
export function reloadFor(reason) {
  flushDrafts();                                  // whatever is typed is kept (drafts.js), even when the person asked for it
  try { localStorage.setItem(RELOAD_KEY, JSON.stringify({ reason, at: Date.now() })); } catch (e) { /* private mode */ }
  location.reload();
}

// A reload the page wants by itself, put off while it would lose anything (1 Dec: the page started over while he
// was typing): it happens once the words are sent or cleared and nothing has focus, checked whenever that may have
// changed and every 5 s. `still()` says whether it is still wanted by then (e.g. the chat caught up meanwhile).
// Returns true if it reloaded at once.
let pendingReload = null;
export function reloadWhenSafe(reason, still = () => true) {
  if (!wouldLose()) { reloadFor(reason); return true; }
  if (pendingReload) { pendingReload.reason = reason; pendingReload.still = still; return false; }
  const p = pendingReload = { reason, still };
  const check = () => setTimeout(() => {
    if (pendingReload !== p) return;
    if (!p.still()) { done(); return; }
    if (!wouldLose()) { done(); reloadFor(p.reason); }
  }, 0);
  const EVENTS = [['focusout', document], ['input', document], ['submit', document], ['visibilitychange', document], ['hashchange', window]];
  const timer = setInterval(check, 5000);
  function done() { pendingReload = null; clearInterval(timer); for (const [ev, t] of EVENTS) t.removeEventListener(ev, check, true); }
  for (const [ev, t] of EVENTS) t.addEventListener(ev, check, true);
  return false;
}
export const reloadPending = () => (pendingReload ? pendingReload.reason : '');

// Screens may add their own "something would be lost" (a chat: a message still sending).
const holds = new Set();
export function holdReload(f) { holds.add(f); return () => holds.delete(f); }
// Whether the chat is in the middle of something (a message still sending): it is not handed to another window then (mx.js).
export function held() {
  for (const f of holds) { try { if (f()) return true; } catch (e) { /* a screen's trouble stays its own */ } }
  return typeof document !== 'undefined' && !!document.querySelector('.mx-pending-item');
}
export function reloadedBecause() {
  try {
    const r = JSON.parse(localStorage.getItem(RELOAD_KEY) || 'null');
    localStorage.removeItem(RELOAD_KEY);
    return r && Date.now() - r.at < 120000 ? String(r.reason).replace(/[^a-z-]/g, '') : '';
  } catch (e) { return ''; }
}

let lastKey = 0;
if (typeof document !== 'undefined') for (const ev of ['keydown', 'input', 'compositionupdate']) document.addEventListener(ev, () => { lastKey = Date.now(); }, true);
const touchOnly = () => { try { return !window.matchMedia('(hover: hover) and (pointer: fine)').matches; } catch (e) { return true; } };
const TEXTY = 'textarea, input:not([type]), input[type="text"], input[type="search"], input[type="email"], input[type="url"], input[type="tel"], input[type="number"], input[type="password"], [contenteditable=""], [contenteditable="true"]';
export function wouldLose() {
  const typed = [...document.querySelectorAll('textarea, input[type="text"], input[type="search"]')].some((el) => el.value && el.value.trim());
  // In the middle of typing, even before the first letter (on a phone the keyboard is up): not now. On a computer a chat's
  // box has the cursor all the time (it is put there for you), so there it counts only within two minutes of a key.
  const a = document.activeElement;
  const focused = !!a && a !== document.body && !!a.matches && a.matches(TEXTY) && !a.disabled && !a.readOnly
    && (touchOnly() || Date.now() - lastKey < 120000);
  let held = false;
  for (const f of holds) { try { if (f()) { held = true; break; } } catch (e) { /* a screen's trouble stays its own */ } }
  return typed || focused || held || !!document.querySelector('.mx-pending-item, .msg.failed, .ask-layer, .w-setup');
}

// One refresh at a time (F34). The dashboard asks for several things at once, so when the 15-minute
// access token runs out they all get 401 together. Each used to call /auth/refresh with the same
// refresh token: the first rotated it, the others were refused and sent the page to /login, which
// cancelled the first one's reply, so its new cookie was never stored and the person had to sign in
// again (seen on a phone on 21 Nov). Now every 401 waits for the same refresh.
// Every request waits on it, so it is given REFRESH_MS: one hanging on a connection that died (Wi-Fi to mobile data)
// held them all until the app was closed. It is not cut, only no longer waited for: an answer that comes late still
// brings its new cookie.
const REFRESH_MS = 12000;
let refreshing = null;
export function refreshSession() {
  if (!refreshing) {
    const asked = fetch('/auth/refresh', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': csrf() } })
      .then((r) => r.ok).catch(() => false);
    refreshing = Promise.race([asked, new Promise((ok) => setTimeout(() => ok(false), REFRESH_MS))])
      .finally(() => { setTimeout(() => { refreshing = null; }, 2000); });
  }
  return refreshing;
}

// The app lock (app-lock.js, 5 Dec): the server answers 423 to a session it has locked. The lock screen is put up
// (once, whoever asked), and the request is made again when the fingerprint has been given. app-lock.js sets this.
let lockGate = null;
export function setLockGate(fn) { lockGate = fn; }

// fetch with the session cookie; refreshes an expired session once, else goes to the login page.
// The first screen's data, asked for by the page itself before the app's scripts are in (gateway/html/app.html, 17 Dec:
// /api/v2/me went out 2.5 s into a phone's cold start, after a hundred scripts). Each answer is taken once, by the
// first plain GET of that address within EARLY_MS; an answer that is not a 200 is dropped and asked again as usual (a
// session to renew: the usual way handles it).
const EARLY_MS = 15000;
const SLOW_MS = 8000;
function early(path, opts) {
  const kept = typeof window !== 'undefined' && window.__logosEarly && window.__logosEarly[path];
  if (!kept || (opts.method && opts.method !== 'GET') || opts.body !== undefined || opts.signal) return null;
  delete window.__logosEarly[path];
  if (Date.now() - kept.at > EARLY_MS) return null;
  return kept.r.then((r) => (r && r.status === 200 ? r : null), () => null);
}

export async function api(path, opts = {}, retried = false) {
  const got = early(path, opts);
  if (got) { const r = await got; if (r) { reach.ok(); return r; } }
  const headers = { ...(opts.headers || {}) };
  // opts.body is sent as JSON; opts.raw (a Blob, with its own Content-Type header) is sent as it is.
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
  if (opts.method && opts.method !== 'GET') headers['X-CSRF-Token'] = csrf();
  let r;
  // No answer yet after SLOW_MS: the connection may have died without an error, so reach.js looks for itself.
  const slow = opts.raw === undefined ? setTimeout(() => reach.lost(), SLOW_MS) : null;
  try {
    r = await fetch(path, { ...opts, headers, credentials: 'same-origin',
      body: opts.raw !== undefined ? opts.raw : (opts.body !== undefined ? JSON.stringify(opts.body) : undefined) });
  } catch (e) {
    // No answer at all (not even an error): the server is out of reach, e.g. Tailscale off (reach.js).
    if (!(opts.signal && opts.signal.aborted)) reach.lost();
    throw e;
  } finally { clearTimeout(slow); }
  reach.ok();
  if (r.status === 423 && lockGate) {
    const why = await r.clone().json().catch(() => ({}));
    if (why.error === 'locked') { await lockGate(why); return api(path, opts, retried); }
  }
  if (r.status === 401) {
    // A refresh that finished just before this 401 arrived also counts: try once more either way.
    if (!retried) { await refreshSession(); return api(path, opts, true); }
    location.href = loginPath();
    throw new Error('signed out');
  }
  return r;
}

export async function getJSON(path) {
  const r = await api(path);
  if (!r.ok) throw Object.assign(new Error(`HTTP ${r.status}`), { status: r.status });
  return r.json();
}

// When something happened, the same everywhere: "19:54" today, "Yesterday 18:02", then the weekday,
// then the date.
export function when(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000), now = new Date();
  const days = Math.floor((new Date(now.toDateString()) - new Date(d.toDateString())) / 86400000);
  const time = clockTime(ts);
  if (days === 0) return time;            // today: the time alone, everywhere (22 Nov)
  if (days === 1) return `Yesterday ${time}`;
  if (days < 7) return d.toLocaleDateString([], { weekday: 'long' });
  return d.toLocaleDateString([], { day: 'numeric', month: 'short' });
}

// A list's time (chats lists, 13 Dec): the time today, else just the date ("12 Dec"), so it never crowds the name.
export function listWhen(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  if (d.toDateString() === new Date().toDateString()) return clockTime(ts);
  return d.toLocaleDateString([], { day: 'numeric', month: 'short' });
}

// A daily note's title is its date: shown as "Notes of 21 Nov" everywhere (Brain, Notifications).
export const noteTitle = (t) => (/^\d{4}-\d{2}-\d{2}$/.test(String(t))
  ? `Notes of ${new Date(`${t}T12:00:00`).toLocaleDateString([], { day: 'numeric', month: 'short' })}` : t);

// One dialog for every small task: add, confirm, pick (Home Assistant review, rec. 8; 28 Nov). In the
// middle of the screen on a wide one; a sheet from the bottom at 870 px wide or less, or 500 px tall or
// less, with a handle to pull it down. Either way it sits on top of the page you were on. It closes with
// Escape, a tap outside it, or (as a sheet) a swipe down; Tab stays inside it, and when it closes the
// focus goes back to what opened it. `form` makes the panel a <form> (Enter sends it). Returns
// { layer, panel, close }; close() runs onClose once.
export const SHEET_MEDIA = '(max-width: 870px), (max-height: 500px)';
const openDialogs = [];
// The phone's Back (30 Nov: the Android swipe in from the edge) closes the pop-up on top, not the screen
// under it: each pop-up asks the browser for that with a CloseWatcher (Chrome on Android; no history entries, so
// nothing to undo when a pop-up closes and the app moves on in the same step). Where there is none, Back leaves
// the screen as before; either way, leaving the screen closes every pop-up, so none is left behind holding the
// page still (html.dialog-open: the Calendar would not scroll).
window.addEventListener('hashchange', () => {
  for (const d of [...openDialogs].reverse()) d.close();
});
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
const stillMotion = () => document.documentElement.dataset.anim === 'off';
// `beforeClose` (a form with unsaved changes, formSheet below): asked before Escape, a tap outside, a swipe down or the
// phone's Back closes it; it answers true (close) or false (stay), at once or as a promise. close() itself always closes.
export function dialog({ label, form = false, cls = '', onsubmit = null, onClose = null, beforeClose = null, opener = document.activeElement }, ...children) {
  const grip = h('div', { class: 'dialog-grip', 'aria-hidden': 'true' });
  const panel = h(form ? 'form' : 'div', { class: `ask-panel${cls ? ` ${cls}` : ''}`, role: 'dialog', 'aria-modal': 'true',
    'aria-label': label, tabindex: '-1', onsubmit }, grip, ...children);
  const scrim = h('div', { class: 'ask-scrim' });
  const layer = h('div', { class: 'ask-layer' }, scrim, panel);
  const me = { layer, panel };
  let closed = false, watcher = null, asking = false;
  // The on-screen keyboard (3 Dec: a Save hidden behind it): a phone's browser shrinks only the visual viewport,
  // so the layer is fitted to what is visible, and a sheet sits on top of the keyboard, its buttons in view.
  const vv = window.visualViewport;
  const fit = () => {
    const v = window.visualViewport;
    if (!v) return;
    const top = Math.max(0, Math.round(v.offsetTop));
    const kb = Math.max(0, Math.round(window.innerHeight - v.height - v.offsetTop));
    layer.style.setProperty('--vv-top', `${kb > 0 ? top : 0}px`);
    layer.style.setProperty('--kb', `${kb}px`);
    layer.classList.toggle('kb-open', kb > 0);
  };
  if (vv) { vv.addEventListener('resize', fit); vv.addEventListener('scroll', fit); fit(); }
  const close = () => {
    if (closed) return;
    closed = true;
    if (watcher) { const w = watcher; watcher = null; try { w.destroy(); } catch (e) { /* gone already */ } }
    if (vv) { vv.removeEventListener('resize', fit); vv.removeEventListener('scroll', fit); }
    layer.remove();
    openDialogs.splice(openDialogs.indexOf(me), 1);
    document.removeEventListener('keydown', key, true);
    document.removeEventListener('focusin', keepIn);
    if (!openDialogs.length) { document.documentElement.classList.remove('dialog-open'); document.documentElement.style.removeProperty('--page-at'); holdPlace(); }
    if (opener && opener.isConnected && opener !== document.body) opener.focus({ preventScroll: true });
    if (onClose) onClose();
  };
  me.close = close;
  // Closing by a gesture (Escape, outside, swipe, Back, Cancel): beforeClose may keep it open.
  const watch = () => {
    if (typeof window.CloseWatcher !== 'function' || watcher || closed) return;
    try { watcher = new window.CloseWatcher(); watcher.onclose = () => { watcher = null; attempt(); }; } catch (e) { watcher = null; }
  };
  async function attempt() {
    if (closed || asking) return;
    if (beforeClose) {
      asking = true;
      let ok = false;
      try { ok = await beforeClose(); } finally { asking = false; }
      if (!ok) { panel.style.transform = ''; watch(); return; }
    }
    close();
  }
  me.attempt = attempt;
  const top = () => openDialogs[openDialogs.length - 1] === me;
  const stops = () => [...panel.querySelectorAll(FOCUSABLE)].filter((el) => el.getClientRects().length);
  function key(e) {
    if (!top()) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); attempt(); return; }
    if (e.key !== 'Tab') return;
    const all = stops();
    if (!all.length) { e.preventDefault(); panel.focus(); return; }
    const i = all.indexOf(document.activeElement);
    if (e.shiftKey && i <= 0) { e.preventDefault(); all[all.length - 1].focus(); }
    else if (!e.shiftKey && (i === -1 || i === all.length - 1)) { e.preventDefault(); all[0].focus(); }
  }
  function keepIn(e) { if (top() && !panel.contains(e.target)) panel.focus({ preventScroll: true }); }
  scrim.addEventListener('click', () => attempt());
  // A swipe down closes the sheet: from its handle or title at any time, from the rest once whatever
  // scrolls inside it is at its top. A short pull springs back.
  let drag = null;
  panel.addEventListener('touchstart', (e) => {
    drag = null;
    if (e.touches.length !== 1 || !window.matchMedia(SHEET_MEDIA).matches || e.target.closest('input, textarea, select')) return;
    let s = e.target;
    while (s && s !== panel && !(s.scrollHeight > s.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(s).overflowY))) s = s.parentElement;
    if (s === panel && !(panel.scrollHeight > panel.clientHeight + 1)) s = null;
    drag = { y: e.touches[0].clientY, t: Date.now(), dy: 0, scroller: s, on: false };
  }, { passive: true });
  panel.addEventListener('touchmove', (e) => {
    if (!drag) return;
    const dy = e.touches[0].clientY - drag.y;
    if (!drag.on) {
      if (dy < 8) { if (dy < -8) drag = null; return; }
      if (drag.scroller && drag.scroller.scrollTop > 0) { drag = null; return; }
      drag.on = true; panel.classList.add('dragging');
    }
    drag.dy = Math.max(0, dy);
    panel.style.transform = `translateY(${drag.dy}px)`;
    e.preventDefault();
  }, { passive: false });
  const release = () => {
    if (!drag || !drag.on) { drag = null; return; }
    const { dy, t } = drag; drag = null;
    panel.classList.remove('dragging');
    const fast = dy > 30 && dy / Math.max(1, Date.now() - t) > 0.6;
    if (dy > Math.min(100, panel.offsetHeight / 3) || fast) {
      if (beforeClose) { panel.style.transform = ''; attempt(); return; }     // asks first: the sheet springs back
      if (stillMotion()) { close(); return; }
      panel.style.transform = 'translateY(100%)';
      setTimeout(close, 180);
    } else panel.style.transform = '';
  };
  panel.addEventListener('touchend', release, { passive: true });
  panel.addEventListener('touchcancel', release, { passive: true });
  openDialogs.push(me);
  watch();
  document.addEventListener('keydown', key, true);
  document.addEventListener('focusin', keepIn);
  // Where the page was (3 Dec: a choice in Settings opened its sheet and the page jumped to the top): stopping
  // the page from scrolling under a dialog sets it back to the top on a phone, so it is put back where it was.
  const pageAt = (document.scrollingElement || document.documentElement).scrollTop;
  const holdPlace = () => { const s = document.scrollingElement || document.documentElement; if (Math.abs(s.scrollTop - pageAt) > 1) s.scrollTop = pageAt; };
  if (!document.documentElement.classList.contains('dialog-open'))
    document.documentElement.style.setProperty('--page-at', `${-pageAt}px`);       // the page held still, where it was
  document.documentElement.classList.add('dialog-open');
  document.body.append(layer);
  panel.focus({ preventScroll: true });
  return me;
}

// Asking before something that cannot be undone, or for a password, in Logos's own sheet (22 Nov:
// not the browser's grey boxes, whose password prompt showed what was typed). Resolves to true (or the
// password typed) when confirmed, null when cancelled.
// The Calendar app (4 Dec): the same dashboard entered at /calendar, installable on its own (assets/calendar.webmanifest).
// The page says so itself (http_api.py sets LOGOS_ENTRY); its sign-in page is inside its own address, so signing in
// again stays in that app.
export const calendarApp = () => window.LOGOS_ENTRY === 'calendar';
// On a host of its own (LOGOS_CALENDAR_HOST, calendar_app.py) the app is that host's root: the plain /login is inside it.
export const loginPath = () => (calendarApp() && !window.LOGOS_ENTRY_ROOT ? '/calendar/login' : '/login');
// Opened from the home screen or app drawer as an installed app (not in a browser tab).
export function installed() {
  try { return matchMedia('(display-mode: standalone)').matches || matchMedia('(display-mode: window-controls-overlay)').matches || navigator.standalone === true; }
  catch (e) { return false; }
}

// ``text`` may be a list: one paragraph each. ``check``: a tick box under the text (off unless ``checked``); the answer is then { checked } instead of true.
export function ask({ title, text = '', yes = 'OK', no = 'Cancel', danger = false, password = '', cls = '', check = '', checked = false }) {
  return new Promise((done) => {
    const pw = password ? h('input', { type: 'password', id: 'ask-pw', autocomplete: 'current-password' }) : null;
    const msg = h('p', { class: 'when', role: 'status' });
    const box = check ? h('input', { type: 'checkbox', id: 'ask-check' }) : null;
    if (box) box.checked = !!checked;
    let answer = null;
    const d = dialog({ label: title, form: true, cls, onClose: () => done(answer), onsubmit: (e) => {
      e.preventDefault();
      if (pw && !pw.value) { msg.textContent = 'Enter the password to go on.'; return; }
      answer = pw ? pw.value : box ? { checked: box.checked } : true;
      d.close();
    } },
    h('h2', {}, title), ...[text].flat().filter(Boolean).map((t) => h('p', {}, t)),
    box ? h('label', { class: 'ask-check', for: 'ask-check' }, box, ' ', check) : null,
    pw ? h('label', { for: 'ask-pw', class: 'field-label' }, password) : null, pw ? revealable(pw) : null, msg,
    h('div', { class: 'row' }, h('button', { type: 'submit', class: `btn${danger ? ' danger' : ''}` }, yes),
      h('button', { type: 'button', class: 'btn quiet ask-no', onclick: () => d.close() }, no)));
    if (pw) focusIfKeyboard(pw);
  });
}

// A small, safe Markdown subset: everything is escaped by building DOM nodes, never innerHTML.
// Inline: `code`, **bold**, *italic* / _italic_, ~~struck~~, [text](url), [[Page]] / [[Page|label]], ![alt](url).
// Links (Brain phase 1, 4 Dec): `opts.link(kind, target, label)` may return the node for a page link ("wiki" for
// [[…]], "md" for a relative [text](path)); without it, or when it returns null, a page link is its words. Web
// links (http, https, mailto) open in a new tab with an ↗; any other scheme (obsidian:, file:, javascript:) stays
// text. Images are never loaded (no beacons from notes): an image is a link to it, or its words.
const INLINE = /(`[^`]+`)|(!?\[\[[^\[\]\n]+\]\])|(!?\[[^\]\n]*\]\(\s*<?(?:[^)<>\n]+?\.md(?:#[^)\s]*)?|[^)\s>]+)>?(?:\s+"[^"]*")?\s*\))|(\*\*[^*\n]+\*\*|__[^_\n]+__)|(\*[^*\s][^*\n]*\*|(?<![\w\\])_[^_\s][^_\n]*_(?![\w]))|(~~[^~\n]+~~)/g;
const WEB = /^(https?:|mailto:)/i;
function webLink(href, label) {
  return h('a', { href, target: '_blank', rel: 'noopener noreferrer', class: 'md-ext' }, label, h('span', { 'aria-hidden': 'true' }, ' ↗'),
    h('span', { class: 'sr' }, ' (opens in a new tab)'));
}
// A link to a Settings page, as an agent hands one on ("[Settings › Spotify](#/settings/spotify)", gateway/agent_setup.py
// PAGES; a test holds the two together). Only these pages, written exactly so: any other "#" address stays plain words.
export const SETTINGS_LINK = /^#\/settings\/(spotify|email|calendar|notifications|voice|signin)$/;
// The link an agent gives after saving a draft in your mailbox (13 Dec, gateway/mail_connect.py handle_open): Logos
// sends you on to your mail app (the Gmail or Outlook app on a phone, the web page elsewhere). Only exactly this shape.
// A phone opens it in place, so Chrome may hand it to the app; elsewhere in a new tab, like any web page.
export const MAIL_OPEN_LINK = /^\/mail\/open\?box=[0-9a-f]{8}$/;
const onPhone = () => /Android|iPhone|iPad|iPod/.test(navigator.userAgent || '');
// A restaurant booking link as Logos's own web reader builds it (gateway/web_service.py table_link): a restaurant's page
// on OpenTable with the party and time in its address. Only exactly this shape gets the Book card; the time and the
// number shown come from the address itself, never from the words the model put on the link.
export const TABLE_LINK = /^https:\/\/(www\.)?opentable\.(co\.uk|ie|com)\/(r\/[a-z0-9-]{3,120}|restaurant\/profile\/\d{1,9})\/?\?/;
export function tableOf(href) {
  if (!TABLE_LINK.test(href)) return null;
  let u;
  try { u = new URL(href); } catch (e) { return null; }
  const party = /^\d{1,2}$/.test(u.searchParams.get('covers') || '') ? Number(u.searchParams.get('covers')) : 0;
  const m = (u.searchParams.get('dateTime') || '').match(/^(\d{4})-(\d\d)-(\d\d)T([01]\d|2[0-3]):([0-5]\d)$/);
  if (!m || party < 1 || party > 20) return null;
  const day = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  if (day.getMonth() !== Number(m[2]) - 1 || day.getDate() !== Number(m[3])) return null;
  const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return { party, time: `${m[4]}:${m[5]}`, day: `${DAYS[day.getDay()]} ${day.getDate()} ${MONTHS[day.getMonth()]}` };
}
function tableCard(href, words, t) {
  const place = String(words || '').replace(/^\s*Book\b.*?\bat\s+/i, '').trim() || 'OpenTable';
  return h('a', { href, target: '_blank', rel: 'noopener noreferrer', class: 'md-booking' },
    h('span', { class: 'md-booking-book' }, `Book ${t.time} · ${t.day} · ${t.party} ${t.party === 1 ? 'person' : 'people'}`),
    h('span', { class: 'md-booking-where' }, `${place} · OpenTable `, h('span', { 'aria-hidden': 'true' }, '↗')),
    h('span', { class: 'sr' }, ' (opens OpenTable in a new tab)'));
}
// A Buy link as Logos's web reader hands one on (gateway/web_service.py find_product): "#/buy/of_<24 hex>", an offer the
// reader holds. Only exactly this shape gets the card, and everything on it comes from Logos's own record of the offer
// (GET /api/v2/shop/offers/<id>), never from the words the model put on the link.
export const OFFER_LINK = /^#\/buy\/(of_[0-9a-f]{24})$/;
function offerLine(cls, text) { return h('div', { class: cls }, text); }

// Pictures of an offer (13 Dec). They come from Logos's own proxy (GET /api/v2/shop/offers/<id>/img/<n>?w=), through api()
// so the session and CSRF rules apply, and are shown from a blob: address; a remote address is never set as a src.
// Each is fetched once (IMGS keeps the promise, 80 at most, the oldest let go). The box has its size before the picture
// arrives, so a late picture never moves the chat. A picture that fails leaves the box empty and hidden from readers.
// An entry is let go only once its picture has arrived and no <img> shows it; one that is shown stays (the map may run a
// little over 80 until it is not), so a visible picture is never revoked. A let-go picture is fetched again (usually from
// the browser's own cache) if it is wanted again.
const IMGS = new Map();
const IMG_URL = new Map();                              // src -> its blob: address, once it has arrived
function imgShown(u) { return [...document.images].some((i) => i.src === u); }
function shopBlob(src) {
  if (!IMGS.has(src)) {
    const p = api(src).then((r) => (r.ok ? r.blob() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((b) => { const u = URL.createObjectURL(b); IMG_URL.set(src, u); return u; });
    IMGS.set(src, p);
    p.catch(() => { if (IMGS.get(src) === p) IMGS.delete(src); });
    if (IMGS.size > 80) {
      for (const old of [...IMGS.keys()]) {
        if (IMGS.size <= 80) break;
        const u = IMG_URL.get(old);
        if (!u || old === src || imgShown(u)) continue;
        IMGS.delete(old); IMG_URL.delete(old);
        URL.revokeObjectURL(u);
      }
    }
  }
  return IMGS.get(src);
}
// Fetched ahead of need, quietly (a failure is not shown; the picture is asked for again when it is really wanted).
const shopWarm = (src) => { if (src) shopBlob(src).catch(() => {}); };
const whenIdle = (fn) => ('requestIdleCallback' in window ? window.requestIdleCallback(fn, { timeout: 3000 }) : setTimeout(fn, 200));
const bigWidth = () => (window.devicePixelRatio > 1 ? 960 : 480);
function shopSet(box, src, alt) {
  const img = box.firstChild;
  box.dataset.want = src;
  shopBlob(src).then((u) => {
    if (box.dataset.want !== src) return;
    img.src = u;
    img.alt = alt || '';
    box.classList.add('has-pic');
    box.removeAttribute('aria-hidden');
  }, () => {
    if (box.dataset.want !== src) return;
    img.removeAttribute('src');
    box.classList.remove('has-pic');
    box.setAttribute('aria-hidden', 'true');
  });
}
export function shopImage(src, alt, cls, size) {
  const img = h('img', { alt: '', decoding: 'async', width: size || null, height: size || null });
  const box = h('div', { class: `${cls} shop-pic`, 'aria-hidden': 'true' }, img);
  if (src) shopSet(box, src, alt);
  box.swap = (s, a) => shopSet(box, s, a);
  return box;
}

// What the card shows is kept for a minute, so a redraw of the chat shows it at once and asks nothing.
const CARDS = new Map();
export function cardFor(id) {
  const c = CARDS.get(id);
  if (c && Date.now() - c.at < 60000) return c;
  const p = getJSON('/api/v2/shop/offers/' + id);
  const entry = { at: Date.now(), p, o: null };
  CARDS.set(id, entry);
  p.then((o) => { entry.o = o; }, () => {});
  p.catch(() => { if (CARDS.get(id) === entry) CARDS.delete(id); });
  return entry;
}
export const imgUrl = (id, n, w) => `/api/v2/shop/offers/${id}/img/${n}?w=${w}`;
function offerFill(box, id, o, opts = {}) {
  if (o.expired) return box.replaceChildren(offerLine('md-offer-line', 'This offer has expired. Ask again.'));
  const kids = [h('div', { class: 'md-offer-name' }, o.name + (o.variant && !o.name.toLowerCase().includes(o.variant.trim().toLowerCase()) ? ` · ${o.variant}` : ''))];
  const price = o.stale && o.checked ? `${o.price} at ${o.checked}` : o.price;
  kids.push(h('div', { class: 'md-offer-price' }, price, o.list_price ? [' ', h('s', {}, o.list_price)] : null, ` · ${o.shop}`));
  kids.push(offerLine('md-offer-ship', o.delivery));
  const meta = [o.rating, o.choices].filter(Boolean).join(' · ');
  if (meta) kids.push(offerLine('md-offer-meta', meta));
  if (o.warning) kids.push(offerLine('md-offer-warn', o.warning));
  if (!o.available) kids.push(offerLine('md-offer-gone', 'Sold out now'));
  else if (o.held) kids.push(offerLine('md-offer-held', o.held));
  // A tap here is not a tap on the message (that opens its actions). opts.onOffers(ids, id) (the side panel, 13 Dec) may take
  // a tap on one of two or more cards, and answers true when it has; otherwise the sheet opens as before.
  const open = () => { const ids = offersOf(box, id); if (!(opts.onOffers && ids.length > 1 && opts.onOffers(ids, id))) offerSheet(id, ids); };
  const main = h('div', { class: `md-offer-main${o.thumb ? '' : ' nopic'}`, role: 'button', tabindex: '0', 'aria-haspopup': 'dialog',
    onclick: (e) => { e.stopPropagation(); open(); }, onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } } },
    o.thumb ? shopImage(imgUrl(id, o.image || 0, 160), '', 'md-offer-pic', 64) : null,
    h('div', { class: 'md-offer-text' }, ...kids));
  const more = h('button', { type: 'button', class: 'md-offer-more', 'aria-haspopup': 'dialog', onclick: open }, 'Details');
  box.replaceChildren(main, more);
  warmCard(box, id);
}
// The sheet's first big picture is fetched once the card is on (or near) the screen and the browser is idle: at most three
// cards of a message, so opening Details finds it already here.
function warmCard(box, id) {
  if (!('IntersectionObserver' in window) || box.dataset.warm) return;
  box.dataset.warm = '1';
  const io = new IntersectionObserver((es) => {
    if (!es.some((e) => e.isIntersecting)) return;
    io.disconnect();
    whenIdle(() => {
      const root = box.closest('.msg') || box.parentElement;
      if (!root || !box.isConnected || +(root.dataset.warmed || 0) >= 3) return;
      root.dataset.warmed = String(+(root.dataset.warmed || 0) + 1);
      shopWarm(`${imgUrl(id, 0, bigWidth())}`);
    });
  }, { rootMargin: '600px 0px 600px 0px' });
  io.observe(box);
}

// The shop's address is asked for and opened by the tap itself (12 Dec): on Android the installed app keeps every address
// of its own inside the app, so a plain link to /shop/go reloaded Logos instead of reaching the shop. `body` says which
// choice and where ({variant, to}). If the browser blocks the new tab, the button holds the address and a second tap opens it.
// `say` shows an error; without it the button is replaced by the line.
export async function offerOpen(e, a, id, body = null, say = null) {
  e.preventDefault();
  const go = (url) => window.open(url, '_blank', 'noopener,noreferrer');
  if (a.dataset.shop) return go(a.dataset.shop);
  if (a.dataset.busy) return;
  a.dataset.busy = '1';
  const fail = (text) => { if (say) say(text); else a.replaceWith(offerLine('md-offer-line', text)); };
  try {
    const r = await api(`/api/v2/shop/offers/${id}/open`, { method: 'POST', ...(body ? { body } : {}) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !/^https:\/\//i.test(d.url || '')) return fail(d.error || 'The shop could not be reached. Try again in a few minutes.');
    a.dataset.shop = d.url;
    go(d.url);
  } catch (err) {
    fail('The shop could not be reached. Try again in a few minutes.');
  } finally { delete a.dataset.busy; }
}

function offersOf(box, id) {
  const msg = box.closest('.msg') || box.parentElement;
  const filled = (cards) => [...new Set(cards.filter((b) => b.querySelector('.md-offer-main')).map((b) => b.dataset.offer))];
  // A reply in sections ("Earrings:", then its cards; "Brooches:", then its cards) compares the tapped card's own section (13 Dec).
  const mine = msg ? offerSections(msg).find((cs) => cs.includes(box)) : null;
  const all = msg ? [...msg.querySelectorAll('.md-offer[data-offer]')] : [];
  const ids = mine && filled(mine).length > 1 ? filled(mine) : filled(all);
  if (!ids.includes(id)) return [id];
  return compareSix(ids, id);
}
// The offer cards of a message, by section: a heading, or a paragraph that is only bold text ("**Earrings:**"),
// starts a new one. One section when the reply has none.
export function offerSections(msg) {
  const head = (el) => /^H[1-6]$/.test(el.tagName) || (el.tagName === 'P' && el.children.length === 1
    && el.firstElementChild.tagName === 'STRONG' && el.textContent.trim() === el.firstElementChild.textContent.trim());
  const out = [];
  let cur = [];
  for (const el of msg.children) {
    if (head(el)) { if (cur.length) out.push(cur); cur = []; continue; }
    cur.push(...(el.matches('.md-offer[data-offer]') ? [el] : el.querySelectorAll('.md-offer[data-offer]')));
  }
  if (cur.length) out.push(cur);
  return out;
}
// A Compare holds at most 6 offers (panel_kinds.py): the 6 around the one tapped, in the reply's order.
export function compareSix(ids, id = ids[0]) {
  if (ids.length <= 6) return ids;
  const at = Math.max(0, Math.min(ids.indexOf(id) - 2, ids.length - 6));
  return ids.slice(at, at + 6);
}
const smooth = () => (stillMotion() ? 'auto' : 'smooth');
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
// Pictures not yet near the screen are not fetched (13 Dec): each slide loads when it is within one slide of the view.
function lazyStrip(strip, items) {
  const load = (it) => { if (!it.on) { it.on = true; it.pic.swap(it.src, it.alt); } };
  if (!('IntersectionObserver' in window)) return items.forEach(load);
  const io = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) load(items[+e.target.dataset.n]); }),
    { root: strip, rootMargin: '0px 50% 0px 50%' });
  items.forEach((it) => io.observe(it.slide));
}
// Which page a snapped strip is on, kept up to date as it scrolls.
function pager(strip, n, onPage) {
  let raf = 0, cur = 0;
  const at = () => clamp(Math.round(strip.scrollLeft / Math.max(1, strip.clientWidth)), 0, n - 1);
  strip.addEventListener('scroll', () => {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => { const i = at(); if (i !== cur) { cur = i; onPage(i); } });
  }, { passive: true });
  return { page: () => cur, go: (i) => { i = clamp(i, 0, n - 1); strip.scrollTo({ left: i * strip.clientWidth, behavior: smooth() }); } };
}
// The sheet's pictures: one per view, swiped (CSS scroll-snap), "2 / 5" and arrows on a desktop. A tap opens the viewer.
function gallery(imgs, big, open, onPage) {
  const n = imgs.length;
  const strip = h('div', { class: 'shop-strip', role: 'group', 'aria-roledescription': 'carousel', 'aria-label': 'Pictures', tabindex: n > 1 ? '0' : null });
  const items = imgs.map((im, i) => {
    const pic = shopImage(null, '', 'shop-slide-pic', null);
    const slide = h('button', { type: 'button', class: 'shop-slide', 'data-n': i, 'aria-label': `Picture ${i + 1} of ${n}${im.alt ? `: ${im.alt}` : ''}. Open full screen`,
      onclick: () => open(i) }, pic);
    return { slide, pic, src: `${im.src}?w=${big}`, alt: im.alt || '' };
  });
  strip.append(...items.map((x) => x.slide));
  const count = h('div', { class: 'shop-count', 'aria-hidden': 'true' }, `1 / ${n}`);
  const prev = h('button', { type: 'button', class: 'shop-arrow prev', 'aria-label': 'Previous picture', disabled: '', onclick: () => pg.go(pg.page() - 1) }, '‹');
  const next = h('button', { type: 'button', class: 'shop-arrow next', 'aria-label': 'Next picture', onclick: () => pg.go(pg.page() + 1) }, '›');
  const pg = pager(strip, n, (i) => {
    count.textContent = `${i + 1} / ${n}`;
    prev.disabled = i === 0; next.disabled = i === n - 1;
    around(i);
    onPage(i);
  });
  strip.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); pg.go(pg.page() + (e.key === 'ArrowLeft' ? -1 : 1)); }
  });
  lazyStrip(strip, items);
  const around = (i) => { for (const k of [i + 1, i - 1]) if (items[k]) shopWarm(items[k].src); };
  around(0);
  const root = h('div', { class: 'shop-gallery' }, strip, ...(n > 1 ? [count, prev, next] : []));
  root.go = pg.go;
  return root;
}
// The full-screen viewer (13 Dec): over everything, dark, swipe between pictures; pinch or double-tap (a click with a mouse)
// zooms, a zoomed picture is dragged about; ✕, Escape, Back (dialog() watches it) or a swipe down closes it.
function photoViewer(imgs, start) {
  const n = imgs.length;
  let cur = clamp(start, 0, n - 1);
  const zoom = { s: 1, x: 0, y: 0 };
  const strip = h('div', { class: 'shop-vstrip' });
  const items = imgs.map((im, i) => {
    const pic = shopImage(null, '', 'shop-vpic', null);
    return { slide: h('div', { class: 'shop-vslide', 'data-n': i }, pic), pic, src: `${im.src}?w=960`, alt: im.alt || `Picture ${i + 1}` };
  });
  strip.append(...items.map((x) => x.slide));
  const count = h('div', { class: 'shop-vcount', role: 'status' }, `${cur + 1} / ${n}`);
  const apply = () => {
    const W = strip.clientWidth, H = strip.clientHeight;
    zoom.x = clamp(zoom.x, -(zoom.s - 1) * W / 2, (zoom.s - 1) * W / 2);
    zoom.y = clamp(zoom.y, -(zoom.s - 1) * H / 2, (zoom.s - 1) * H / 2);
    items[cur].pic.style.transform = zoom.s === 1 ? '' : `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.s})`;
    strip.classList.toggle('zoomed', zoom.s > 1);
  };
  const reset = () => { zoom.s = 1; zoom.x = zoom.y = 0; items.forEach((it) => { it.pic.style.transform = ''; }); strip.classList.remove('zoomed'); };
  const zoomAt = (s, px, py) => {                      // px, py: the point to keep still, from the middle of the stage
    s = clamp(s, 1, 4);
    const k = s / zoom.s;
    zoom.x = px - (px - zoom.x) * k; zoom.y = py - (py - zoom.y) * k; zoom.s = s;
    if (s === 1) zoom.x = zoom.y = 0;
    apply();
  };
  const centre = (x, y) => { const r = strip.getBoundingClientRect(); return [x - r.left - r.width / 2, y - r.top - r.height / 2]; };
  const toggle = (x, y) => { const [px, py] = centre(x, y); zoomAt(zoom.s > 1 ? 1 : 2.5, px, py); };
  const around = () => { for (const k of [cur + 1, cur - 1]) if (items[k]) shopWarm(items[k].src); };
  const pg = pager(strip, n, (i) => { reset(); cur = i; count.textContent = `${i + 1} / ${n}`; prev.disabled = i === 0; next.disabled = i === n - 1; around(); });
  const prev = h('button', { type: 'button', class: 'shop-varrow prev', 'aria-label': 'Previous picture', onclick: () => pg.go(cur - 1) }, '‹');
  const next = h('button', { type: 'button', class: 'shop-varrow next', 'aria-label': 'Next picture', onclick: () => pg.go(cur + 1) }, '›');
  prev.disabled = cur === 0; next.disabled = cur === n - 1;
  const ptrs = new Map();
  let pinch = null, moved = false, tap = { at: 0, x: 0, y: 0 };
  const dist = ([a, b]) => Math.hypot(a.x - b.x, a.y - b.y);
  strip.addEventListener('pointerdown', (e) => {
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (ptrs.size === 1) moved = false;
    if (ptrs.size === 2) pinch = { d: dist([...ptrs.values()]) || 1, s: zoom.s };
  });
  strip.addEventListener('pointermove', (e) => {
    const p = ptrs.get(e.pointerId);
    if (!p) return;
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    p.x = e.clientX; p.y = e.clientY;
    if (pinch && ptrs.size >= 2) {
      const [a, b] = [...ptrs.values()];
      const [px, py] = centre((a.x + b.x) / 2, (a.y + b.y) / 2);
      moved = true;
      zoomAt(pinch.s * dist([a, b]) / pinch.d, px, py);
    } else if (zoom.s > 1 && ptrs.size === 1 && (e.pointerType !== 'mouse' || e.buttons)) {
      if (Math.abs(dx) + Math.abs(dy) > 0 && (moved || Math.hypot(dx, dy) > 1)) moved = true;
      zoom.x += dx; zoom.y += dy; apply();
    }
  });
  const up = (e) => {
    if (!ptrs.delete(e.pointerId)) return;
    if (pinch && ptrs.size < 2) { pinch = null; if (zoom.s < 1.05) zoomAt(1, 0, 0); }
    if (e.type !== 'pointerup' || moved || ptrs.size) return;
    if (e.pointerType === 'mouse') { toggle(e.clientX, e.clientY); return; }          // a desktop: one click zooms
    const now = Date.now();
    if (now - tap.at < 350 && Math.hypot(e.clientX - tap.x, e.clientY - tap.y) < 40) { tap.at = 0; toggle(e.clientX, e.clientY); } else tap = { at: now, x: e.clientX, y: e.clientY };
  };
  strip.addEventListener('pointerup', up); strip.addEventListener('pointercancel', up);
  // A swipe down closes the viewer (dialog() does that on a phone); sideways, two fingers or a zoomed picture are the viewer's own.
  let axis = null, from = null;
  const own = (e) => e.touches.length > 1 || zoom.s > 1 || axis === 'x';
  strip.addEventListener('touchstart', (e) => { axis = null; from = e.touches[0]; if (own(e)) e.stopPropagation(); }, { passive: true });
  strip.addEventListener('touchmove', (e) => {
    if (!axis && from) {
      const dx = e.touches[0].clientX - from.clientX, dy = e.touches[0].clientY - from.clientY;
      if (Math.max(Math.abs(dx), Math.abs(dy)) > 8) axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y';
    }
    if (own(e)) { e.stopPropagation(); if (zoom.s > 1 || e.touches.length > 1) e.preventDefault(); }
  }, { passive: false });
  strip.addEventListener('touchend', (e) => { if (zoom.s > 1 || axis === 'x') e.stopPropagation(); }, { passive: true });
  const d = dialog({ label: 'Pictures', cls: 'shop-viewer', onClose: () => document.removeEventListener('keydown', onKey, true) },
    strip, count, h('button', { type: 'button', class: 'shop-vclose', 'aria-label': 'Close', onclick: () => d.close() }, '✕'),
    ...(n > 1 ? [prev, next] : []));
  d.layer.classList.add('shop-viewer-layer');
  function onKey(e) {
    if (openDialogs[openDialogs.length - 1] !== d) return;
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); e.stopPropagation(); pg.go(cur + (e.key === 'ArrowLeft' ? -1 : 1)); }
  }
  document.addEventListener('keydown', onKey, true);
  strip.scrollLeft = cur * strip.clientWidth;
  lazyStrip(strip, items);
  around();
  return d;
}

// The sheet (13 Dec): pictures, choices and the shop's own words, and Buy only here. Everything from the shop goes in as
// text. A choice asks the reader for that variant (POST choose); Buy and See it name the variant they were shown.
// ``ids``: the offers of the same message in card order: "‹ 2 of 3 ›" and a sideways swipe on the info move between them.
let sheetOpen = null;
const POLICY_WORDS = { refund_policy: 'Returns policy', shipping_policy: 'Shipping policy', terms_of_service: 'Terms of sale' };
function stars(r) {
  if (!r) return '';
  if (typeof r === 'string') return r;
  return r.value ? `${r.value} ★${r.count ? ` (${r.count})` : ''}` : '';
}
export function offerSheet(id, ids = [id]) {
  if (sheetOpen) return;
  let at = Math.max(0, ids.indexOf(id)), ticket = 0;
  const body = h('div', { class: 'shop-sheet' });
  const step = (by) => { if (ids[at + by]) { at += by; load(); } };
  const count = h('span', { class: 'shop-nav-count', role: 'status' });
  const prev = h('button', { type: 'button', class: 'shop-nav-btn', 'aria-label': 'Previous offer', onclick: () => step(-1) }, '‹');
  const next = h('button', { type: 'button', class: 'shop-nav-btn', 'aria-label': 'Next offer', onclick: () => step(1) }, '›');
  const nav = ids.length > 1 ? h('div', { class: 'shop-nav' }, prev, count, next) : null;
  const close = sheet({ title: 'Details', body, foot: nav, onClose: () => { sheetOpen = null; ticket++; } });
  sheetOpen = close;
  function load() {
    const me = ++ticket, cur = ids[at];
    body.replaceChildren(offerLine('md-offer-line', 'Loading…'));
    delete body.dataset.busy;
    body.parentElement.scrollTop = 0;
    close.setTitle('Details');
    count.textContent = `${at + 1} of ${ids.length}`;
    prev.disabled = at === 0; next.disabled = at === ids.length - 1;
    getJSON(`/api/v2/shop/offers/${cur}/detail`).then((d) => {
      if (me !== ticket) return;
      if (d.expired) return body.replaceChildren(offerLine('md-offer-line', 'This offer has expired. Ask again.'));
      close.setTitle(d.name || 'Details');
      fillSheet(body, cur, d);
      whenIdle(() => { if (me === ticket) for (const k of [at + 1, at - 1]) if (ids[k]) shopWarm(imgUrl(ids[k], 0, bigWidth())); });
    }).catch((e) => { if (me === ticket) body.replaceChildren(offerLine('md-offer-line', e && e.status === 404 ? 'This offer has expired. Ask again.' : 'Could not load this offer.')); });
  }
  if (nav) {                                           // a sideways swipe on the info (not on the pictures) moves to the next offer
    let t0 = null;
    body.addEventListener('touchstart', (e) => {
      const t = e.touches[0];
      t0 = e.touches.length === 1 && !e.target.closest('.shop-gallery, .shop-thumbs') ? { x: t.clientX, y: t.clientY, at: Date.now() } : null;
    }, { passive: true });
    body.addEventListener('touchend', (e) => {
      const from = t0; t0 = null;
      const t = e.changedTouches[0];
      if (!from || !t) return;
      const dx = t.clientX - from.x, dy = t.clientY - from.y;
      if (Math.abs(dx) > 60 && Math.abs(dx) > 1.7 * Math.abs(dy) && Date.now() - from.at < 900) step(dx < 0 ? 1 : -1);
    }, { passive: true });
  }
  load();
}
function fillSheet(body, id, d) {
  const imgs = (d.images || []).slice(0, 6);
  const big = bigWidth();
  let v = d.variant || {};
  const sel = new Map();                                  // option name -> chosen label
  const opts = d.options || [];
  const named = v.options || v.selected || d.selected;
  for (const o of opts) {
    const hit = Array.isArray(named) ? (named.find((x) => x.name === o.name) || {}).label
      : o.values.map((x) => x.label).find((l) => String(v.label || '').split(/\s*[\/·,]\s*/).includes(l));
    if (hit) sel.set(o.name, hit);
  }
  const msg = h('div', { class: 'shop-msg', role: 'status' });
  const say = (t) => { msg.textContent = t || ''; };
  const thumbs = [];
  const mark = (n) => thumbs.forEach((t, i) => t.setAttribute('aria-pressed', i === n ? 'true' : 'false'));
  const main = imgs.length ? gallery(imgs, big, (i) => photoViewer(imgs, i), mark) : null;
  const show = (n) => { if (main && imgs[n]) main.go(n); };
  if (imgs.length > 1) imgs.forEach((im, n) => {
    const t = h('button', { type: 'button', class: 'shop-thumb', 'aria-label': `Picture ${n + 1} of ${imgs.length}`, 'aria-pressed': n === 0 ? 'true' : 'false',
      onclick: () => show(n) }, shopImage(`${im.src}?w=160`, '', 'shop-thumb-pic', 48));
    thumbs.push(t);
  });
  const head = d.rating ? h('div', { class: 'shop-head' }, offerLine('md-offer-meta', stars(d.rating))) : null;
  const facts = h('div', { class: 'shop-facts' });
  const buy = h('button', { type: 'button', class: 'btn shop-buy' });
  const see = h('button', { type: 'button', class: 'btn quiet shop-see' });
  const drawFacts = () => {
    facts.replaceChildren(...[
      h('div', { class: 'shop-price' }, h('strong', {}, v.stale && v.checked ? `${v.price} at ${v.checked}` : v.price),
        v.list_price ? [' ', h('s', {}, v.list_price)] : null, ` · ${d.shop}`),
      !v.available ? offerLine('md-offer-gone', 'Sold out now') : v.running_low ? offerLine('md-offer-warn', 'Only a few left') : null,
      v.delivery ? offerLine('md-offer-ship', v.delivery) : null,
      d.held && v.available ? offerLine('md-offer-held', d.held) : null].filter(Boolean));
    const canBuy = !!v.buy && v.available !== false && !d.held;
    buy.hidden = !canBuy;
    buy.textContent = `${v.link === 'checkout' ? 'Buy' : 'View'} at ${d.shop} ↗`;
    see.hidden = !(d.page && v.link !== 'shop_page');
    see.textContent = `See it at ${d.shop} ↗`;
    delete buy.dataset.shop; delete see.dataset.shop;
  };
  buy.addEventListener('click', (e) => offerOpen(e, buy, id, { variant: v.key, to: 'checkout' }, say));
  see.addEventListener('click', (e) => offerOpen(e, see, id, { variant: v.key, to: 'page' }, say));
  const chips = [];
  const paint = () => chips.forEach((c) => {
    c.btn.setAttribute('aria-pressed', sel.get(c.opt) === c.label ? 'true' : 'false');
    c.btn.disabled = c.gone || !!body.dataset.busy;
    c.sr.hidden = !c.gone;
  });
  const groups = opts.slice(0, 3).map((o) => h('fieldset', { class: 'shop-opt' }, h('legend', {}, o.name),
    h('div', { class: 'shop-chips' }, ...o.values.slice(0, 30).map((val) => {
      const sr = h('span', { class: 'sr' }, ' (not available)');
      const btn = h('button', { type: 'button', class: 'shop-chip', 'aria-pressed': 'false' }, val.label, sr);
      const c = { opt: o.name, label: val.label, btn, sr, gone: val.available === false };
      chips.push(c);
      btn.addEventListener('click', async () => {
        if (body.dataset.busy || sel.get(o.name) === val.label) return;
        const next = new Map(sel); next.set(o.name, val.label);
        body.dataset.busy = '1'; say(''); paint();
        try {
          const r = await api(`/api/v2/shop/offers/${id}/choose`, { method: 'POST', body: { selected: [...next].map(([name, label]) => ({ name, label })) } });
          const a = await r.json().catch(() => ({}));
          if (!r.ok || !a.variant) { say(a.error || 'Could not check that choice. Try again.'); return; }
          v = a.variant;
          next.forEach((l, n) => sel.set(n, l));
          const flags = a.options || [];
          for (const c2 of chips) {
            const f = flags.find((x) => x.name === c2.opt);
            const fv = f && (f.values || []).find((x) => x.label === c2.label);
            if (fv) c2.gone = fv.available === false;
          }
          drawFacts();
          if (Number.isInteger(v.image) && imgs[v.image]) show(v.image);
        } catch (err) { say('Could not check that choice. Try again.'); } finally { delete body.dataset.busy; paint(); }
      });
      return btn;
    }))));
  paint();
  const shopWords = h('div', { class: 'shop-words' });
  if ((d.features || []).length || d.description) shopWords.append(h('h3', { class: 'shop-sub' }, 'From the shop'));
  if ((d.features || []).length) shopWords.append(h('ul', { class: 'shop-features' }, ...d.features.slice(0, 5).map((f) => h('li', {}, f))));
  for (const para of String(d.description || '').split(/\n\s*\n/)) if (para.trim()) shopWords.append(h('p', {}, para.trim()));
  drawFacts();
  const policies = (d.policies || []).filter((k) => POLICY_WORDS[k]).map((k) => {
    const b = h('button', { type: 'button', class: 'btn quiet shop-policy' }, `${POLICY_WORDS[k]} ↗`);
    b.addEventListener('click', (e) => offerOpen(e, b, id, { to: `policy:${k}` }, say));
    return b;
  });
  // Two boxes (pictures | info, the info scrolling above the pinned buttons): a desktop puts them side by side, a phone
  // flattens them (display: contents) into the one column it always had.
  body.replaceChildren(
    h('div', { class: 'shop-pics' }, ...[main, thumbs.length ? h('div', { class: 'shop-thumbs' }, ...thumbs) : null].filter(Boolean)),
    h('div', { class: 'shop-info' },
      h('div', { class: 'shop-scroll' }, ...[head, facts, ...groups,
        ...(d.warnings || []).slice(0, 3).map((w) => offerLine('md-offer-warn', w)), shopWords,
        policies.length ? h('div', { class: 'shop-policies' }, ...policies) : null,
        offerLine('md-offer-note', "You check and pay on the shop's page.")].filter(Boolean)),
      h('div', { class: 'shop-actions' }, msg, buy, see)));
}
function offerCard(id, opts = {}) {
  const box = h('div', { class: 'md-offer', 'data-offer': id }, offerLine('md-offer-line', 'Checking price…'));
  const c = cardFor(id);
  if (c.o) { offerFill(box, id, c.o, opts); return box; }          // shown before the first paint: a redraw does not flash
  c.p.then((o) => offerFill(box, id, o, opts)).catch((e) => {
    box.replaceChildren(offerLine('md-offer-line', e && e.status === 404 ? 'This offer has expired. Ask again.' : 'Could not check this offer.'));
  });
  return box;
}
function inline(text, opts = {}) {
  const out = [];
  let last = 0, m;
  const re = new RegExp(INLINE.source, 'g');
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    if (m[1]) out.push(h('code', {}, t.slice(1, -1)));
    else if (m[2]) {
      const image = t[0] === '!';
      const inner = t.slice(image ? 3 : 2, -2);
      const [target, label] = inner.split('|');
      const words = (label || target.split('#')[0].split('/').pop()).trim() || target;
      const node = !image && opts.link ? opts.link('wiki', target.trim(), words) : null;
      out.push(node || words);
    } else if (m[3]) {
      const image = t[0] === '!';
      const mm = t.match(/^!?\[([^\]]*)\]\(\s*<?([^)<>\n]+?\.md(?:#[^)\s]*)?|[^)\s>]+)>?/);
      const words = mm[1] || (image ? 'image' : mm[2]);
      const href = mm[2];
      const table = !image && tableOf(href);
      const offerId = !image && (href.match(OFFER_LINK) || [])[1];
      if (offerId) out.push(offerCard(offerId, opts));
      else if (table) out.push(tableCard(href, mm[1], table));
      else if (WEB.test(href)) out.push(webLink(href, image ? `${words} (picture)` : inline(words, opts)));
      else if (!image && SETTINGS_LINK.test(href)) out.push(h('a', { href, class: 'md-settings' }, words));
      else if (!image && MAIL_OPEN_LINK.test(href)) out.push(h('a', { href, class: 'md-mail-open', ...(onPhone() ? {} : { target: '_blank', rel: 'noopener' }) }, words));
      else if (!image && !/^[a-z][a-z0-9+.-]*:/i.test(href) && !href.startsWith('#') && opts.link) {
        let target = href;
        try { target = decodeURIComponent(href); } catch (e) { /* as written */ }
        out.push(opts.link('md', target, words) || words);
      } else out.push(words);
    } else if (m[4]) out.push(h('strong', {}, ...inline(t.slice(2, -2), opts)));
    else if (m[5]) out.push(h('em', {}, ...inline(t.slice(1, -1), opts)));
    else if (m[6]) out.push(h('s', {}, ...inline(t.slice(2, -2), opts)));
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const LIST_ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const TABLE_ROW = /^\s*\|.*\|\s*$/;
// One list item: a to-do ("- [ ] thing", "- [x] thing") or words.
function listItem(body, opts) {
  const todo = body.match(/^\[( |x|X)\]\s+(.*)$/);
  if (!todo) return h('li', {}, ...inline(body, opts));
  const done = todo[1] !== ' ';
  return h('li', { class: `todo${done ? ' done' : ''}` },
    h('span', { class: 'box', role: 'img', 'aria-label': done ? 'Done' : 'To do' }, done ? '☑' : '☐'), ' ', ...inline(todo[2], opts));
}

function blocks(text, opts) {
  const nodes = [];
  const lines = text.split('\n');
  let p = null;            // the paragraph being written (its lines joined by line breaks)
  let stack = [];          // the lists being written: [{ indent, el, li }]
  const endPara = () => { p = null; };
  const endLists = () => { stack = []; };
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (!l.trim()) { endPara(); endLists(); continue; }
    // A table: rows of |cells|, the second row the |---| line under the header.
    if (TABLE_ROW.test(l) && i + 1 < lines.length && TABLE_ROW.test(lines[i + 1]) && /^[\s|:-]+$/.test(lines[i + 1])) {
      endPara(); endLists();
      const rows = [];
      while (i < lines.length && TABLE_ROW.test(lines[i])) rows.push(lines[i++]);
      i--;
      const cells = (r) => r.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
      nodes.push(h('div', { class: 'md-table' }, h('table', {},
        h('thead', {}, h('tr', {}, cells(rows[0]).map((c) => h('th', {}, inline(c, opts))))),
        h('tbody', {}, rows.slice(2).map((r) => h('tr', {}, cells(r).map((c) => h('td', {}, inline(c, opts)))))))));
      continue;
    }
    const hm = l.match(/^(#{1,6})\s+(.*)$/);
    if (hm) {
      endPara(); endLists();
      nodes.push(h(hm[1].length === 1 ? 'h2' : hm[1].length === 2 ? 'h3' : 'h4', {}, inline(hm[2], opts)));
      continue;
    }
    if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(l)) { endPara(); endLists(); nodes.push(h('hr')); continue; }
    if (/^\s{0,3}>/.test(l)) {
      endPara(); endLists();
      const quoted = [];
      while (i < lines.length && /^\s{0,3}>/.test(lines[i])) quoted.push(lines[i++].replace(/^\s{0,3}>\s?/, ''));
      i--;
      nodes.push(h('blockquote', {}, ...blocks(quoted.join('\n'), opts)));
      continue;
    }
    const li = l.match(LIST_ITEM);
    if (li) {
      endPara();
      const indent = li[1].replace(/\t/g, '    ').length;
      const tag = /\d/.test(li[2]) ? 'ol' : 'ul';
      while (stack.length && stack[stack.length - 1].indent > indent) stack.pop();
      let top = stack[stack.length - 1];
      if (top && top.indent === indent && top.el.tagName.toLowerCase() !== tag) { stack.pop(); top = stack[stack.length - 1]; }
      if (!top || indent > top.indent) {
        // A new list: at the top, or nested in the item above (two spaces or more further in)
        const el = h(tag);
        if (top && top.li) top.li.append(el); else nodes.push(el);
        stack.push({ indent, el, li: null });
        top = stack[stack.length - 1];
      }
      top.li = listItem(li[3], opts);
      top.el.append(top.li);
      continue;
    }
    if (stack.length && /^\s+\S/.test(l)) {
      // An indented line under a list item belongs to it
      const top = stack[stack.length - 1];
      if (top.li) { top.li.append(h('br'), ...inline(l.trim(), opts)); continue; }
    }
    endLists();
    if (!p) { p = h('p', {}); nodes.push(p); } else p.append(h('br'));
    p.append(...inline(l, opts));
  }
  return nodes;
}

export function markdown(text, opts = {}) {
  const nodes = [];
  // HTML comments are notes for programs (the lists copy says which Home Assistant list is which); not shown.
  text = String(text).replace(/<!--[\s\S]*?-->\n?/g, '');
  const parts = text.split(/```[^\n]*\n?/);
  parts.forEach((part, i) => {
    if (i % 2) { nodes.push(h('pre', {}, h('code', {}, part.replace(/\n$/, '')))); return; }
    nodes.push(...blocks(part, opts));
  });
  return nodes;
}

// A model id as people say it: "qwen/qwen3.6-35b-a3b" -> "Qwen 3.6 35B A3B". The id stays in the tooltip.
export function modelName(id) {
  if (!id) return '';
  const base = String(id).split('/').pop().replace(/\.gguf$/i, '');
  const UPPER = new Set(['gpt', 'oss', 'it', 'moe', 'vl', 'gguf', 'mlx']);
  return base.split(/[- ]+/).filter(Boolean).map((t, i) => {
    if (i === 0) { const m = t.match(/^([a-z]+)(\d[\d.]*)$/i); if (m) return `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}`; }
    if (UPPER.has(t.toLowerCase())) return t.toUpperCase();
    if (/^[a-z]?\d+(\.\d+)?[bkm]$/i.test(t) || /^q\d/i.test(t)) return t.toUpperCase();
    return t[0].toUpperCase() + t.slice(1);
  }).join(' ');
}

// A password box with a show/hide button beside it.
export function revealable(input) {
  const btn = h('button', { type: 'button', class: 'reveal-btn', 'aria-label': 'Show password', title: 'Show password',
    onclick: () => {
      const show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      btn.setAttribute('aria-label', show ? 'Hide password' : 'Show password'); btn.title = btn.getAttribute('aria-label');
      btn.replaceChildren(icon(show ? ICONS.eyeOff : ICONS.eye));
    } }, icon(ICONS.eye));
  return h('div', { class: 'reveal' }, input, btn);
}

// Who is looking (app.js sets it once /api/v2/me answers): what they may do as an admin, and who manages Logos.
// /api/v2/me lists the person's admin capabilities (gateway/auth/rbac.py ADMIN; docs/roles.md): every one for whoever
// manages Logos, none for anyone else. The role is only a fallback for a server that does not list them yet.
// A household admin (docs/roles.md) has the household capabilities for their own households only:
// /api/v2/me's household_capabilities {household id: [capability, ...]}. isAdmin() stays "manages Logos".
let viewer = { admin: false, admins: [], can: new Set(), households: {} };
export function setViewer(me) {
  me = me || {};
  const caps = Array.isArray(me.admin_capabilities) ? me.admin_capabilities : null;
  const admin = caps ? caps.length > 0 : me.role === 'admin';
  const households = {};
  for (const [hid, list] of Object.entries(me.household_capabilities || {})) households[hid] = new Set(list || []);
  viewer = { admin, admins: me.admins || [], can: new Set(caps || []), all: !caps && admin, households };
}
export const isAdmin = () => viewer.admin;
// One admin capability, by its name in gateway/auth/rbac.py ("updates", "people", ...). `household`: for a household
// capability, the household it is about (the agent's or person's, as a page got it from the server); without one, a
// household admin has it only if they have it for some household. The server checks again either way.
export const can = (capability, household = null) => viewer.all || viewer.can.has(capability)
  || (household ? !!(viewer.households[household] && viewer.households[household].has(capability))
    : Object.values(viewer.households).some((s) => s.has(capability)));
// The households this person is a household admin of (not whoever manages Logos, who manages every one).
export const householdAdminOf = () => Object.keys(viewer.households);
// What this person is, in a word, wherever their name card shows it (account panel, Settings): one place (4 Dec).
export const roleWord = () => (viewer.admin ? 'Logos admin' : householdAdminOf().length ? 'Household admin' : 'Member');
// The name to ask, for someone who cannot change it themselves: the first person who manages Logos.
export const adminName = () => viewer.admins[0] || 'whoever manages Logos';

// An empty or blocked page (28 Nov, after Home Assistant's ha-empty-state): an icon, what is going on, and
// one way on that suits who is looking. `action` {label, href | onclick, admin}: with admin true only
// whoever manages Logos gets the button; anyone else is told whom to ask ("Ask Alex") instead.
export function emptyState({ icon: glyph = 'bulb', heading, text = '', action = null }) {
  let foot = null;
  if (action && action.admin && !viewer.admin) {
    foot = h('p', { class: 'empty-ask' }, `Ask ${adminName()}${action.ask ? ` ${action.ask}` : ''}.`);
  } else if (action && action.href) {
    foot = h('a', { class: 'btn', href: action.href }, action.label);
  } else if (action && action.onclick) {
    foot = h('button', { type: 'button', class: 'btn', onclick: action.onclick }, action.label);
  }
  return h('div', { class: 'empty-state', role: 'status' },
    h('span', { class: 'empty-icon', 'aria-hidden': 'true' }, icon(ICONS[glyph] || ICONS.bulb)),
    heading ? h('h3', { class: 'empty-heading' }, heading) : null,
    text ? h('p', { class: 'when' }, text) : null, foot);
}

// One header for a page under another (28 Nov, after Home Assistant's hass-subpage): the back arrow and
// the page's name. On a phone both go into the top bar (in place of the logo), so nothing is repeated
// under it; on a desktop they head the page. Returns the desktop header; app.js clears the top bar on
// every route change.
export function subpage({ title, back, backLabel }) {
  const name = document.getElementById('screen-name');
  if (name) name.textContent = title;
  const bar = document.querySelector('.topbar');
  if (bar) {
    for (const old of bar.querySelectorAll('.topbar-back')) old.remove();
    bar.prepend(h('a', { href: back, class: 'topbar-back', 'aria-label': `Back to ${backLabel}`, title: `Back to ${backLabel}` }, icon(ICONS.back)));
    document.documentElement.classList.add('has-back', 'title-centred');
  }
  return h('header', { class: 'subpage-head' },
    h('a', { href: back, class: 'subpage-back', 'aria-label': `Back to ${backLabel}`, title: `Back to ${backLabel}` }, icon(ICONS.back)),
    h('h1', {}, title));
}
export function leaveSubpage() {
  for (const old of document.querySelectorAll('.topbar .topbar-back')) old.remove();
  document.documentElement.classList.remove('has-back');
}

// A list to pick from (the voice picker): the dialog above, with its title and ✕ on top and `body`
// scrolling under them (28 Nov). Returns close().
export function sheet({ title, body, onClose = null, extra = null, foot = null }) {
  const h2 = h('h2', {}, title);
  const head = h('div', { class: 'pick-head' }, h2,
    h('button', { type: 'button', class: 'icon-btn pick-close', 'aria-label': 'Close', onclick: () => d.close() }, '✕'));
  // ``extra``: a row under the title; ``foot``: a row under the body, outside its scroll (the shop sheet's "‹ 1 of 3 ›",
  // 12 Dec: at the bottom, under the buttons, where a thumb is). The returned close() has setTitle(text).
  const d = dialog({ label: title, cls: 'pick-panel', onClose },
    ...(extra ? [head, extra] : [head]),
    h('div', { class: 'pick-body' }, ...[body].flat()), ...(foot ? [foot] : []));
  d.close.setTitle = (t) => { h2.textContent = t; h2.title = t; };
  return d.close;
}

// Before typed changes are lost (a form sheet closed, an editor cancelled): true to drop them.
export async function discardChanges() {
  return !!(await ask({ title: 'Discard changes?', text: 'What you changed here is not saved.', yes: 'Discard', no: 'Keep editing', danger: true, cls: 'fs-discard' }));
}

// A form in a pop-up: a name, a password, a word, an event (3 Dec: "users need to be able to see that there is
// a save button. most users on mobile will need to be aware of that."). One shape everywhere:
//   - a phone: Cancel · the title · Save across the top of the sheet, so Save is in view without scrolling and, with the
//     on-screen keyboard up, the sheet sits on top of the keyboard (dialog() fits it to what is visible);
//   - a desktop: the title on top, Cancel and Save at the bottom right;
//   - Save is the primary button, greyed until something changed; Enter in a field saves;
//   - closing with typed changes not saved (Cancel, Escape, a tap outside, a swipe down, Back) asks "Discard changes?"
//     (Keep editing / Discard).
// `body`: the fields (and anything else under them, such as a Remove row). `onSave({ msg, close })`: true closes the
// sheet; a string stays open and shows it; anything else stays open. `changed()`: more to count as a change than the
// fields' values (a colour picked with buttons). `fresh`: a new thing (Add): Save is on as soon as it may be sent, so
// `ready()` says when. Returns { close, panel, msg, save, refresh, reset } (close() closes without asking).
export function formSheet({ title, body, save = 'Save', cancel = 'Cancel', onSave, onClose = null, changed = null, opener = document.activeElement,
  ready = null, cls = '', danger = false, focus = null, label = null }) {
  const msg = h('p', { class: 'when fs-msg', role: 'status' });
  const saveBtn = h('button', { type: 'submit', class: `btn fs-save${danger ? ' danger' : ''}`, disabled: '' }, save);
  const cancelBtn = h('button', { type: 'button', class: 'btn quiet fs-cancel' }, cancel);
  const bodyEl = h('div', { class: 'pick-body fs-body' }, ...[body].flat().filter((x) => x != null && x !== false), msg);
  const fields = () => [...bodyEl.querySelectorAll('input, textarea, select')]
    .filter((el) => !['hidden', 'file', 'button', 'submit'].includes(el.type) && !el.closest('[data-fs-ignore]'));
  const snap = () => JSON.stringify(fields().map((el) => (el.type === 'checkbox' || el.type === 'radio' ? el.checked : el.value)));
  let first = '', busy = false;
  const isDirty = () => snap() !== first || !!(changed && changed());
  const refresh = () => {
    const may = ready ? ready() : isDirty();
    saveBtn.disabled = busy || !may;
    saveBtn.setAttribute('aria-disabled', String(saveBtn.disabled));
  };
  const d = dialog({ label: label || title, form: true, cls: `pick-panel form-sheet${cls ? ` ${cls}` : ''}`, onClose, opener,
    beforeClose: async () => {
      if (busy || !isDirty()) return true;
      return discardChanges();
    },
    onsubmit: async (e) => {
      e.preventDefault();
      if (busy || saveBtn.disabled) return;
      busy = true; refresh();
      saveBtn.setAttribute('aria-busy', 'true');
      let out = null;
      try { out = await onSave({ msg, close: d.close }); } catch (err) { out = 'That did not save just now.'; }
      busy = false;
      saveBtn.removeAttribute('aria-busy');
      if (out === true) { d.close(); return; }
      if (typeof out === 'string') msg.textContent = out;
      refresh();
    } },
  h('div', { class: 'fs-head' }, h('h2', {}, title)), bodyEl, h('div', { class: 'fs-actions' }, cancelBtn, saveBtn));
  cancelBtn.addEventListener('click', () => d.attempt());
  // A field the browser will not accept holds the form back; one out of sight gives no sign at all (4 Dec: Save "did
  // nothing" on a reminder). Say so in the sheet, naming the field, so Save never fails silently.
  d.panel.addEventListener('invalid', (e) => {
    const el = e.target;
    if (el && el.getClientRects && !el.getClientRects().length) msg.textContent = `This could not be saved: “${el.getAttribute('aria-label') || el.name || el.id || 'a field'}” is not right (${el.validationMessage || 'not valid'}).`;
  }, true);
  d.panel.addEventListener('input', refresh);
  d.panel.addEventListener('change', refresh);
  first = snap();
  refresh();
  if (focus) setTimeout(() => { if (focus.isConnected) focus.focus(); }, 0);
  return { close: d.close, panel: d.panel, msg, save: saveBtn, refresh, reset: () => { first = snap(); refresh(); } };
}
