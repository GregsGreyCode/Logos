// A phone's round + button, moved where you want it (the Calendar's Add, a request, 6 Dec; every round +, 7 Dec: "all
// pluses should be"): hold the button, then drag it anywhere on the screen. Where you let go is kept with your login
// ("calendar_add_at", its name from when only the Calendar's moved: the button's centre as fractions of the screen's width
// and height) and is one place for every round +, so it is where your thumb expects it on each page and on your other
// phones too, in proportion. A tap still adds. Until moved, it sits where the style sheet puts it (Settings › Layout ›
// Phone hand picks the side); Settings › Layout puts it back. A computer's + is in the header row and never moves.
// Used by: calendar.js (.cal-add), routines-home.js (.rc-new).
import { getPref, setPref } from './prefs.js';

export const ADD_PREF = 'calendar_add_at';
const HOLD_MS = 450;          // how long a press is held before the button comes loose
const SLOP = 10;              // a finger that wanders further than this before then was not holding it
const EDGE = 8;               // the nearest it comes to the screen's sides and to the bars
const phone = () => window.matchMedia('(max-width: 599px)').matches;
const valid = (p) => !!p && typeof p === 'object' && [p.x, p.y].every((n) => typeof n === 'number' && n >= 0 && n <= 1);

// Where the button may be: inside the screen, under the top bar and over the bottom bar.
function bounds(btn) {
  const top = document.querySelector('.topbar'), bar = document.querySelector('.tabbar');
  const w = btn.offsetWidth || 56, hgt = btn.offsetHeight || 56;
  const minY = (top ? top.getBoundingClientRect().bottom : 0) + EDGE;
  const maxY = (bar && bar.getBoundingClientRect().height ? bar.getBoundingClientRect().top : window.innerHeight) - hgt - EDGE;
  return { minX: EDGE, maxX: Math.max(EDGE, window.innerWidth - w - EDGE), minY, maxY: Math.max(minY, maxY), w, hgt };
}
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

export function movableAdd(btn) {
  let at = valid(getPref(ADD_PREF, null)) ? getPref(ADD_PREF, null) : null;
  let press = null, timer = 0, moved = false;

  const put = (left, top) => {
    const b = bounds(btn);
    left = clamp(left, b.minX, b.maxX); top = clamp(top, b.minY, b.maxY);
    Object.assign(btn.style, { left: `${Math.round(left)}px`, top: `${Math.round(top)}px`, right: 'auto', bottom: 'auto' });
    return { left, top, b };
  };
  const place = () => {
    if (press && press.loose) return;
    if (!at || !phone()) { for (const k of ['left', 'top', 'right', 'bottom']) btn.style[k] = ''; btn.classList.toggle('placed', false); return; }
    const b = bounds(btn);
    put(at.x * window.innerWidth - b.w / 2, at.y * window.innerHeight - b.hgt / 2);
    btn.classList.add('placed');
  };
  const end = () => { clearTimeout(timer); btn.classList.remove('moving'); press = null; };

  const down = (e) => {
    if (!phone() || !e.isPrimary || (e.pointerType === 'mouse' && e.button !== 0)) return;
    const r = btn.getBoundingClientRect();
    press = { id: e.pointerId, x: e.clientX, y: e.clientY, dx: e.clientX - r.left, dy: e.clientY - r.top, loose: false };
    moved = false;
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (!press) return;
      press.loose = true; btn.classList.add('moving');
      try { btn.setPointerCapture(press.id); } catch (err) { /* the pointer has gone */ }
      try { if (navigator.vibrate) navigator.vibrate(12); } catch (err) { /* no buzz here */ }
    }, HOLD_MS);
  };
  const move = (e) => {
    if (!press || e.pointerId !== press.id) return;
    if (!press.loose) {
      if (Math.hypot(e.clientX - press.x, e.clientY - press.y) > SLOP) end();      // a swipe that began on it, not a hold
      return;
    }
    e.preventDefault();
    put(e.clientX - press.dx, e.clientY - press.dy);
    moved = true;
  };
  const up = (e) => {
    if (!press || e.pointerId !== press.id) return;
    const loose = press.loose;
    end();
    if (!loose) return;
    moved = true;                                    // held: the click that follows is not a tap, even if it never moved
    const r = btn.getBoundingClientRect();
    at = { x: Math.round(((r.left + r.width / 2) / window.innerWidth) * 1000) / 1000, y: Math.round(((r.top + r.height / 2) / window.innerHeight) * 1000) / 1000 };
    btn.classList.add('placed');
    setPref(ADD_PREF, at);
  };
  const cancel = (e) => { if (press && e.pointerId === press.id) { end(); place(); } };
  // The click a release makes after a hold must not open the form.
  const click = (e) => { if (moved) { moved = false; e.preventDefault(); e.stopImmediatePropagation(); } };
  // While it is loose the page's own swipes (between tabs, pull to refresh) stay still, and no menu comes up.
  const touch = (e) => { if (press && press.loose) { e.stopPropagation(); if (e.cancelable) e.preventDefault(); } };
  const menu = (e) => { if (press) e.preventDefault(); };

  btn.addEventListener('pointerdown', down);
  btn.addEventListener('pointermove', move);
  btn.addEventListener('pointerup', up);
  btn.addEventListener('pointercancel', cancel);
  btn.addEventListener('click', click, true);
  btn.addEventListener('touchmove', touch, { passive: false });
  btn.addEventListener('contextmenu', menu);
  window.addEventListener('resize', place);
  place();
  requestAnimationFrame(place);                      // once the bars have their sizes
  return () => { end(); window.removeEventListener('resize', place); };
}
