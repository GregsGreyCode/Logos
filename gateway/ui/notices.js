// One place for the page's own messages (2 Dec: "keep notifications to a top right or top left, in a place that
// looks good and doesn't cover other elements"): can't reach Logos (reach.js), Logos has been updated and the chat is open
// in another window (app.js). They used to sit across the top, each where it liked, over headers and buttons. Now they
// are cards in one stack: on a computer in the corner you choose (Settings › Notifications › On screen; top right unless
// you pick another), below the screen's header band and clear of the left menu and the chat's box; on a phone just under
// the top bar. The newest is on top; past three, the older ones fold into "+N more".
// 7 Dec ("place 'Logos is disconnected' and Tailscale errors to the bottom of the screen above the navbar on mobile"):
// on a phone a connection message (show(id, { low: true }): can't reach Logos) has a stack of its own at the bottom
// (and, the same day, "Logos was updated · See what's new" above it: low, rank 1),
// just above the tab bar, or above the chat's box when one is at the bottom, or the screen's edge when neither is there.
// The newest is nearest the bar; the page's content gets room under it so nothing is hidden. On a computer it stays in
// the one stack, as before.
import { getPref } from './prefs.js';

export const CORNERS = { tr: 'Top right', tl: 'Top left', br: 'Bottom right', bl: 'Bottom left' };
const MAX = 3;
const items = new Map();                 // id -> { el, where, low, n }
let stack = null, more = null, open = false, timer = null, low = null, made = 0;
const PHONE = '(max-width: 599px)';      // the phone layout: the tab bar at the bottom (app.css)
const phone = () => typeof window !== 'undefined' && window.matchMedia(PHONE).matches;

function root() {
  if (stack) return stack;
  stack = document.createElement('div');
  stack.className = 'screen-notes';
  stack.setAttribute('role', 'region');
  stack.setAttribute('aria-label', 'Messages from Logos');
  more = document.createElement('button');
  more.type = 'button';
  more.className = 'screen-note-more';
  more.hidden = true;
  more.addEventListener('click', () => { open = !open; draw(); });
  stack.append(more);
  setCorner();
  low = document.createElement('div');
  low.className = 'screen-notes screen-notes-low';
  low.setAttribute('role', 'region');
  low.setAttribute('aria-label', 'Connection');
  low.hidden = true;
  document.body.append(stack, low);
  return stack;
}

// Which corner, on a computer: your choice (notice_corner), or the one given (Settings, as you pick it).
export function setCorner(c = getPref('notice_corner', 'tr')) {
  if (!stack) return;
  stack.dataset.corner = c in CORNERS ? c : 'tr';
  place();
}

// show('update', { tone: 'calm', role: 'status', cls: 'update-bar', text: [nodes], actions: [{ label, onClick, quiet, aria }],
// dismiss: () => {}, where: () => bool }) adds the card, or changes the one already there (its place in the stack kept).
// tone: 'warn' (out of reach) or 'calm'. where: whether it belongs on the screen now (e.g. only on the chat's screens).
export function show(id, o = {}) {
  root();
  let it = items.get(id);
  if (!it) {
    const el = document.createElement('div');
    el.dataset.notice = id;
    it = { el, n: made += 1 };
    items.set(id, it);
    stack.prepend(el);                    // the newest on top (draw() moves a connection message to its own stack)
  }
  it.where = o.where || null;
  it.low = !!o.low;
  it.rank = o.rank || 0;                  // in the low stack: 0 nearest the bar (connection), higher above it
  const el = it.el;
  el.className = `screen-note screen-note-${o.tone || 'calm'}${o.cls ? ` ${o.cls}` : ''}`;
  el.setAttribute('role', o.role || 'status');
  const text = document.createElement('span');
  text.className = 'screen-note-text';
  text.append(...(o.text || []));
  const btns = (o.actions || []).map((a) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = `reach-again${a.quiet ? ' quiet' : ''}${a.cls ? ` ${a.cls}` : ''}`;
    b.textContent = a.label;
    if (a.aria) { b.setAttribute('aria-label', a.aria); b.title = a.aria; }
    b.addEventListener('click', (e) => a.onClick(e));
    return b;
  });
  if (o.dismiss) {
    const x = document.createElement('button');
    x.type = 'button';
    x.className = 'reach-again quiet screen-note-x';
    x.setAttribute('aria-label', o.dismissLabel || 'Dismiss');
    x.title = o.dismissLabel || 'Dismiss';
    x.textContent = '✕';
    x.addEventListener('click', () => { hide(id); o.dismiss(); });
    btns.push(x);
  }
  el.replaceChildren(text, ...btns);
  draw();
  return el;
}

export function hide(id) {
  const it = items.get(id);
  if (!it) return;
  // Keyboard focus on one of its buttons goes to the page, not lost with it.
  if (it.el.contains(document.activeElement)) document.activeElement.blur();
  it.el.remove();
  items.delete(id);
  draw();
}

export const has = (id) => items.has(id);

// Each card in its stack: a connection message on a phone in the low one, everything else in the corner one; newest first
// in each (the low stack is drawn bottom up, so first is nearest the bar; a connection message, rank 0, before the
// "Logos was updated" card, rank 1). Only moved when out of place, so a role=alert
// card is not put in again (and read out again) at every draw.
function sort() {
  const byAge = [...items.values()].sort((a, b) => b.n - a.n);
  const lowHere = phone();
  for (const [box, mine] of [[stack, byAge.filter((it) => !(it.low && lowHere))], [low, byAge.filter((it) => it.low && lowHere).sort((a, b) => a.rank - b.rank)]]) {
    const now = [...box.querySelectorAll(':scope > .screen-note')];
    if (now.length === mine.length && now.every((el, i) => el === mine[i].el)) continue;
    for (const it of mine) box.insertBefore(it.el, box === stack ? more : null);
  }
}

function draw() {
  if (!stack) return;
  sort();
  const lowShown = [...low.querySelectorAll(':scope > .screen-note')].filter((el) => {
    const it = items.get(el.dataset.notice);
    const on = !it.where || it.where();
    el.classList.toggle('screen-note-away', !on);
    el.hidden = false;
    return on;
  });
  low.hidden = !lowShown.length;
  const here = [...stack.querySelectorAll(':scope > .screen-note')].filter((el) => {
    const it = items.get(el.dataset.notice);
    const on = !it.where || it.where();
    el.classList.toggle('screen-note-away', !on);
    return on;
  });
  if (here.length <= MAX) open = false;
  // A warning (can't reach Logos) is never folded away.
  let shown = 0;
  for (const el of here) {
    el.hidden = !open && shown >= MAX && !el.classList.contains('screen-note-warn');
    if (!el.hidden) shown += 1;
  }
  const folded = here.length - shown;
  more.hidden = here.length <= MAX || (!open && !folded);
  more.textContent = open ? 'Show fewer' : `+${folded} more`;
  more.setAttribute('aria-expanded', String(open));
  stack.hidden = !here.length;
  clearInterval(timer);
  // While a card shows, its place is looked at now and then: a chat screen's box can come and go under it.
  if (here.length || lowShown.length) { place(); timer = setInterval(place, 2000); } else place();
}

// Clear of the left menu (its right edge) and, at the bottom, of a chat's box and the Home Ask bar: measured, as
// screens differ (the menu narrows on a smaller window; the chat's box is only on the chat's screens).
function place() {
  if (!stack) return;
  const nav = document.querySelector('.nav');
  const nb = nav && getComputedStyle(nav).display !== 'none' ? nav.getBoundingClientRect() : null;
  stack.style.setProperty('--note-left', `${Math.round(nb && nb.width ? nb.right : 0) + 16}px`);
  let bottom = 16;
  const vh = window.innerHeight;
  for (const el of document.querySelectorAll('#view form.composer, #view .chat-input, #view .composer')) {
    const b = el.getBoundingClientRect();
    if (b.width && b.height && b.bottom >= vh - 40 && b.top < vh) bottom = Math.max(bottom, Math.round(vh - b.top) + 12);
  }
  stack.style.setProperty('--note-bottom', `${bottom}px`);
  placeLow();
}

// The phone's connection stack: its foot just above the tab bar, or (no bar: another screen's, or the keyboard is up)
// above a chat's box at the bottom, else above the visible bottom edge. Its height is given to the page
// (--note-low-h on <html>, class notes-low) so the screen's content and a chat's messages get room under it.
function placeLow() {
  const doc = document.documentElement;
  if (!low || low.hidden) {
    if (doc.classList.contains('notes-low')) { doc.classList.remove('notes-low'); doc.style.removeProperty('--note-low-h'); }
    return;
  }
  const vh = window.innerHeight, vv = window.visualViewport;
  let floor = vv ? Math.min(vh, vv.height + vv.offsetTop) : vh, edge = true;
  const bar = document.querySelector('.tabbar');
  const bb = bar && getComputedStyle(bar).display !== 'none' ? bar.getBoundingClientRect() : null;
  if (bb && bb.height && bb.top < floor) { floor = bb.top; edge = false; }
  for (const el of document.querySelectorAll('#view form.composer, #view .chat-input, #view .composer')) {
    const b = el.getBoundingClientRect();
    if (b.width && b.height && b.bottom >= floor - 150 && b.top < floor) { floor = b.top; edge = false; }
  }
  const gap = 8;
  low.style.bottom = edge ? `calc(${Math.round(vh - floor) + gap}px + env(safe-area-inset-bottom, 0px))` : `${Math.round(vh - floor) + gap}px`;
  const h = `${Math.ceil(low.getBoundingClientRect().height) + gap * 2}px`;
  if (doc.style.getPropertyValue('--note-low-h') === h && doc.classList.contains('notes-low')) return;
  // A chat read to its end stays at its end with the room added.
  const ends = [...document.querySelectorAll('#view .chat .log')].filter((l) => l.scrollHeight - l.scrollTop - l.clientHeight < 40);
  doc.style.setProperty('--note-low-h', h);
  doc.classList.add('notes-low');
  for (const l of ends) l.scrollTop = l.scrollHeight;
}

if (typeof window !== 'undefined') {
  window.addEventListener('hashchange', () => { draw(); setTimeout(place, 400); });
  window.addEventListener('resize', () => place());
  // Into or out of the phone layout: a connection message changes stack.
  window.matchMedia(PHONE).addEventListener('change', () => draw());
  if (window.visualViewport) window.visualViewport.addEventListener('resize', () => requestAnimationFrame(placeLow));   // after app.js has hidden the bar or not
}
