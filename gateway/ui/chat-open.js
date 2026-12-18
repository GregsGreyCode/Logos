// Where an agent's chat opens when the address names no conversation, known before the chat library has started.
// Two kept copies, both sealed with the device's other copies (cache.js, seal.js) and read into memory as the page opens, so
// an opening reads them with no wait:
//   - `chat.open.<agent>`: per agent, its room, the conversation holding the newest unread message (or none) and when that was
//     last worked out, written by the live chat (`keepHint`);
//   - `alert:<room>`: per chat room, the newest chat alert: its time and the conversation it is in (the push says:
//     gateway/push.py conversation_of), written by the service worker (sw.js) and by the page when the worker tells it.
// So on opening (`openingSignal`):
//   - no alert since the hint: the hint still holds: Main, or the one conversation to go to;
//   - an alert since, naming its conversation: that conversation (the newest alert is the newest unread message);
//   - an alert since, naming none (or none that can be used): not known: the chat decides from the live room (chat-mx.js chooseOpening);
//   - a thread of a scheduled message nobody answered is listed as Main by the chat (chat-mx.js briefs) but is a thread to the push: an
//     alert for its first reply opens that thread, which shows the scheduled message and the reply;
//   - no way to know (alerts not delivered to this device, nothing kept): the feature is not active, Main opens
//     from its device copy as it always did, and the dots show what is unread.
import { peek, keep, reload } from './cache.js';
import { muteOf } from './chat-mute.js';

// The agent whose chat is on screen, across switches between its conversations (set once the chat has been opened, cleared
// when the person leaves it). A plain address is an opening only when this is not already that agent: Main, tapped or
// reached by Back from another conversation, is a switch by hand and stays Main.
export const visit = { agent: null, guess: null };      // guess: a conversation gone to on the device's word, to be looked for in the live room

const HINT = (agent) => `chat.open.${agent}`;
const ALERT = (room) => `alert:${room}`;
const REFRESH = 20000;                     // an unchanged answer is stamped again after this long, at most
// A conversation as the alerts and the hint name it: "main", or a thread's first-message id. Anything else tells nothing.
export const validConv = (v) => typeof v === 'string' && (v === 'main' || /^\$[^\s/]{1,255}$/.test(v));

// `key`: the conversation with the newest unread message (a thread's id), or null (Main, or nothing unread).
export function keepHint(agent, room, key, now_ = false) {
  const was = (peek(HINT(agent)) || {}).v;
  const now = Date.now();
  if (!now_ && was && was.room === room && was.key === key && now - was.at < REFRESH) return;
  keep(HINT(agent), { room, key, at: now });
}

// The service worker notes alerts in the sealed store while no page is reading it; what it noted since the page opened is
// read in when the page is on screen again, and told to the page as it happens (a window being open or not).
if (typeof navigator !== 'undefined' && navigator.serviceWorker) {
  navigator.serviceWorker.addEventListener('message', (e) => {
    const d = e.data;
    if (d && d.type === 'logos-alert' && typeof d.room === 'string' && typeof d.at === 'number') keep(ALERT(d.room), { at: d.at, conv: d.conv ?? null });
  });
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') reload('alert:'); });
  reload('alert:');
}

const pushOn = () => typeof Notification !== 'undefined' && Notification.permission === 'granted' && 'serviceWorker' in navigator;

// { state: 'main' | 'thread' | 'unknown', key }
export function openingSignal(agent) {
  const h = (peek(HINT(agent)) || {}).v;
  if (!h || !h.room || typeof h.at !== 'number' || !pushOn()) return { state: 'main' };
  if (muteOf(h.room)) return { state: 'main' };
  const hinted = validConv(h.key) && h.key !== 'main' ? { state: 'thread', key: h.key } : { state: 'main' };
  const alert = (peek(ALERT(h.room)) || {}).v;
  if (!alert || !(Number(alert.at) > h.at)) return hinted;     // no alert since the hint
  if (alert.conv === 'main') return { state: 'main' };
  return validConv(alert.conv) ? { state: 'thread', key: alert.conv } : { state: 'unknown' };
}
