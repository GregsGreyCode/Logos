// Muting one chat (1 Dec): an agent's chat or a group, for an hour, eight hours, until your morning, or until you
// turn it back on; or only when you are mentioned (your name in it, or an answer to you). Kept with your login
// (chat_mutes in your options, notify_prefs.py), so every phone of yours is quiet; Logos's own phone alerts follow it
// (push.py handle_notify). It is about that chat's message alerts only: what reaches Notifications (a request waiting
// on you, say) follows Settings › Notifications.
// From the ⋯ menu at the right of an agent's chat (5 Dec; the header's bell shows only while the chat is muted), a
// group's panel, or a long press (right click) on the chat in the Chats list.
import { h, icon, ICONS } from './util.js';
import { getPref, setPref, MORNING_DEFAULT } from './prefs.js';

export const BELL_OFF = [...ICONS.bell, 'M3 3l18 18'];
const KEY = 'chat_mutes';
const now = () => Date.now() / 1000;

function all() {
  const v = getPref(KEY, {});
  return v && typeof v === 'object' && !Array.isArray(v) ? v : {};
}
// How this chat is muted now: { mode: 'all'|'mentions', until } (until 0: until turned back on), or null.
export function muteOf(roomId) {
  const v = roomId ? all()[roomId] : null;
  if (!v || !['all', 'mentions'].includes(v.mode)) return null;
  return v.until && v.until <= now() ? null : v;
}
const listeners = new Set();
export function onMuteChange(f) { listeners.add(f); return () => listeners.delete(f); }
// Mute (mode, until) or unmute (mode null). Mutes whose time is up are dropped as it is saved.
export async function setMute(roomId, mode, until = 0) {
  const next = {};
  for (const [k, v] of Object.entries(all())) if (v && (!v.until || v.until > now())) next[k] = v;
  if (mode) next[roomId] = { mode, until: Math.round(until) || 0 }; else delete next[roomId];
  const ok = await setPref(KEY, next);
  for (const f of listeners) { try { f(roomId); } catch (e) { /* one screen's trouble stays its own */ } }
  return ok;
}

// "Muted until 07:00", "Muted until tomorrow 07:00", "Muted", "Only when you're mentioned".
export function muteWords(m) {
  if (!m) return '';
  let when = '';
  if (m.until) {
    const d = new Date(m.until * 1000);
    const t = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    when = d.toDateString() === new Date().toDateString() ? ` until ${t}` : ` until ${d.toLocaleDateString([], { weekday: 'long' })} ${t}`;
  }
  return m.mode === 'mentions' ? `Only when you're mentioned${when}` : `Muted${when}`;
}

// The small bell with a line through it, beside a muted chat's name.
export const mutedMark = (roomId) => {
  const m = muteOf(roomId);
  return m ? h('span', { class: 'chat-muted', title: muteWords(m), 'aria-label': muteWords(m) }, icon(BELL_OFF)) : null;
};

async function tomorrowMorning() {
  const { morning } = await import('./settings.js');            // your morning, weekdays and weekends apart
  return morning({ weekday: getPref('morning_time', MORNING_DEFAULT), weekend: getPref('morning_time_weekend', MORNING_DEFAULT) });
}

// The menu itself: the choices, or Unmute when muted.
export function muteMenu(roomId, done = () => {}) {
  const m = muteOf(roomId);
  const pick = (label, fn, cls = '') => h('button', { type: 'button', role: 'menuitem', class: `mute-item${cls}`, onclick: async (e) => {
    e.preventDefault(); e.stopPropagation();
    await fn(); done();
  } }, label);
  const small = h('p', { class: 'when mute-small' }, 'Only this chat\'s messages. Requests and other things that need you still '
    + 'come through Notifications, as set in Settings › Notifications.');
  if (m) {
    return h('div', { class: 'mute-menu', role: 'menu', 'aria-label': 'Notifications for this chat' },
      h('p', { class: 'mute-now' }, icon(BELL_OFF), muteWords(m)),
      pick('Unmute', () => setMute(roomId, null)),
      m.mode === 'all' ? pick('Only when I\'m mentioned instead', () => setMute(roomId, 'mentions', m.until)) : pick('Mute all of it instead', () => setMute(roomId, 'all', m.until)),
      small);
  }
  const H = 3600;
  return h('div', { class: 'mute-menu', role: 'menu', 'aria-label': 'Notifications for this chat' },
    h('p', { class: 'label' }, 'Mute this chat'),
    pick('For 1 hour', () => setMute(roomId, 'all', now() + H)),
    pick('For 8 hours', () => setMute(roomId, 'all', now() + 8 * H)),
    pick('Until tomorrow morning', async () => setMute(roomId, 'all', await tomorrowMorning())),
    pick('Until I turn it back on', () => setMute(roomId, 'all', 0)),
    pick('Only when I\'m mentioned', () => setMute(roomId, 'mentions', 0), ' mute-mentions'),
    h('p', { class: 'when mute-small' }, 'Mentioned: your name in a message, or an answer to one of yours.'),
    small);
}

// The menu as a small pop-up beside `anchor` (a chat's bell, or a row of the Chats list); away on a tap outside or Esc.
let openPop = null;
export function openMuteMenu(anchor, roomId) {
  closeMuteMenu();
  const pop = h('div', { class: 'mute-pop' });
  pop.append(muteMenu(roomId, closeMuteMenu));
  document.body.append(pop);
  const r = anchor.getBoundingClientRect();
  const w = Math.min(300, window.innerWidth - 16);
  pop.style.width = `${w}px`;
  pop.style.left = `${Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8))}px`;
  const below = r.bottom + 6, hgt = pop.offsetHeight;
  pop.style.top = `${below + hgt < window.innerHeight - 8 ? below : Math.max(8, r.top - hgt - 6)}px`;
  const away = (e) => { if (!pop.contains(e.target) && e.target !== anchor && !anchor.contains(e.target)) closeMuteMenu(); };
  const esc = (e) => { if (e.key === 'Escape') closeMuteMenu(); };
  setTimeout(() => { document.addEventListener('pointerdown', away, true); document.addEventListener('keydown', esc); }, 0);
  openPop = { pop, off: () => { document.removeEventListener('pointerdown', away, true); document.removeEventListener('keydown', esc); } };
  const first = pop.querySelector('button');
  if (first) first.focus({ preventScroll: true });
}
export function closeMuteMenu() { if (openPop) { openPop.off(); openPop.pop.remove(); openPop = null; } }

// The chat header's bell: a plain bell, or the bell with a line through it while muted.
export function muteButton(roomId, { onlyWhenMuted = false } = {}) {
  const btn = h('button', { type: 'button', class: 'btn quiet small chat-mute-btn', 'aria-haspopup': 'menu' });
  const draw = () => {
    const m = muteOf(roomId);
    btn.replaceChildren(icon(m ? BELL_OFF : ICONS.bell));
    btn.classList.toggle('muted', !!m);
    btn.hidden = onlyWhenMuted && !m;
    const words = m ? `${muteWords(m)}: change or unmute` : 'Mute this chat';
    btn.setAttribute('aria-label', words); btn.title = words;
  };
  btn.addEventListener('click', (e) => { e.preventDefault(); if (openPop) closeMuteMenu(); else openMuteMenu(btn, roomId); });
  draw();
  const stop = onMuteChange((r) => { if (r === roomId) draw(); });
  // A timed mute that ends while the chat is open: the bell comes back.
  const timer = setInterval(draw, 60000);
  return { el: btn, stop: () => { stop(); clearInterval(timer); } };
}

// A long press (touch) or right click on a row of the Chats list opens the menu for that chat.
export function muteOnHold(el, roomId) {
  if (!roomId) return;
  let t = null, fired = false;
  el.addEventListener('contextmenu', (e) => { e.preventDefault(); openMuteMenu(el, roomId); });
  el.addEventListener('touchstart', () => { fired = false; clearTimeout(t); t = setTimeout(() => { fired = true; try { navigator.vibrate && navigator.vibrate(8); } catch (e) { /* fine */ } openMuteMenu(el, roomId); }, 550); }, { passive: true });
  for (const ev of ['touchend', 'touchmove', 'touchcancel']) el.addEventListener(ev, () => clearTimeout(t), { passive: true });
  el.addEventListener('click', (e) => { if (fired) { e.preventDefault(); fired = false; } }, true);
}
