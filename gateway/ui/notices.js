// One place for the page's own messages (Greg, 2 Dec: "keep notifications to a top right or top left, in a place that
// looks good and doesn't cover other elements"): can't reach Logos (reach.js), Logos has been updated and the chat is open
// in another window (app.js). They used to sit across the top, each where it liked, over headers and buttons. Now they
// are cards in one stack: on a computer in the corner you choose (Settings › Notifications › On screen; top right unless
// you pick another), below the screen's header band and clear of the left menu and the chat's box; on a phone just under
// the top bar. The newest is on top; past three, the older ones fold into "+N more".
import { getPref } from './prefs.js';

export const CORNERS = { tr: 'Top right', tl: 'Top left', br: 'Bottom right', bl: 'Bottom left' };
const MAX = 3;
const items = new Map();                 // id -> { el, where }
let stack = null, more = null, open = false, timer = null;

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
  document.body.append(stack);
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
    it = { el };
    items.set(id, it);
    stack.prepend(el);                    // the newest on top
  }
  it.where = o.where || null;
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

function draw() {
  if (!stack) return;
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
  if (here.length) { place(); timer = setInterval(place, 2000); }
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
}

if (typeof window !== 'undefined') {
  window.addEventListener('hashchange', () => { draw(); setTimeout(place, 400); });
  window.addEventListener('resize', () => place());
}
