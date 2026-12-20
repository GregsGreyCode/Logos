// F41 First-visit tips (23 Nov): the first time someone opens a screen, a small card or two on
// what can be done there. "Got it" (or Skip) remembers it with their login, so it never shows again on
// any device; Settings › Tips shows them all again.
//
// 6 Dec, after a review of every screen's gestures: the tips are kept in SETS, several to a screen.
//   - a screen's own set has the screen's name as its key ("home"): what a new person sees first;
//   - only: 'phone' | 'desktop' is a set for that kind of device alone. It is remembered apart from the screen's own,
//     so someone who met a screen on a computer still gets the phone's gestures the first time on a phone;
//   - later: true is a set for a later visit (the less pressing things), never together with the screen's own;
//   - news: true is for people who had already seen the screen's own set when it changed: the new or corrected
//     cards, once. A new person never gets it (their own set already says it) and it is marked seen with theirs.
// A step with must: true is only shown when what it points at is on the page (Lights on Home, an agent with a voice).
// 7 Dec: on a computer a card sits beside what it is about, with a small pointer, and that thing is ringed while the card
// is up (place()). `desk` is what a card with no `at` points at on a computer (last: true takes the last one on the page,
// the newest message). With nothing to point at, the card stays in the corner as before; a phone is as it was.
// deskText (and deskTitle) are a card's words on a computer, where they differ: a mouse clicks, right-clicks and drags,
// it does not tap, hold or swipe.
// chat: true is a set about talking to an agent (the Agents list, a chat, a group, Home's ask box): it waits for this
// device's chat to be connected.
// At most MAX_CARDS cards in one go: a set that does not fit waits for the next visit. Keys are only ever added:
// one taken away or renamed would show its cards again to everyone.
// Tips wait (they are not marked seen, so they show on the first visit after): while the person's set-up is unfinished
// (pref onboarded "todo"), while they have no agent to talk to (/api/v2/agents is empty), and, for a set with chat: true
// (what is about talking to an agent), while this device's chat is not connected (mx.saved(), the condition under which
// the chat shows "connect this device" or "needs HTTPS or localhost").
import { h, getJSON } from './util.js';
import { getPref, setPref } from './prefs.js';
import * as mx from './mx.js';

const MAX_CARDS = 4;

export const SETS = [
  // ---------------------------------------------------------------- Home
  { key: 'home', screen: 'home', chat: true, steps: [
    { title: 'Your day at a glance', text: 'Weather, your calendar, messages and lists. Tap anything to open it.', desk: '.home-widgets' },
    { title: 'Make it yours', deskText: 'Click Edit, top right, then drag a widget to move it. Point at a widget, or click it, for its controls: Compact or Full, and the bin.', text: 'Tap Edit Home, or press and hold a widget. Then tap a widget for its controls: up, down, Compact or Full, and the bin. Hold one to drag it.', at: '.home-edit-link, .home-edit-foot' },
    { title: 'Ask your agent', text: 'Type a question here, or tap the microphone and say it. It goes to your agent’s chat.', at: '.home-ask', must: true },
    { title: 'Dim with a slide', deskText: 'Click a room to switch it on or off. Drag along it to set how bright; it changes when you let go.', text: 'Tap a room to switch it on or off. Slide your finger along it to set how bright; it changes when you let go.', at: '.home-light', must: true },
  ] },
  { key: 'home.phone', screen: 'home', only: 'phone', steps: [
    { title: 'Pull down to refresh', text: 'At the top of a screen, pull down and let go to fetch what is new. It works everywhere except inside a chat.' },
    { title: 'Closing a panel', text: 'Swipe a panel down by its handle, tap outside it, or use your phone’s Back. If you typed something, it asks first.' },
  ] },
  { key: 'home.2', screen: 'home', news: true, steps: [
    { title: 'Dim with a slide', deskText: 'Click a room to switch it on or off. Drag along it to set how bright; it changes when you let go.', text: 'Tap a room to switch it on or off. Slide your finger along it to set how bright; it changes when you let go.', at: '.home-light', must: true },
  ] },
  // ---------------------------------------------------------------- Agents (the list of them)
  { key: 'agents', screen: 'agents', chat: true, steps: [
    { title: 'Your agents', text: 'Each circle is an agent. Its chats are in the list beside or under them.', at: '.void-field .agent-mark .mark-top' },
    { title: 'Speak to one', text: 'Tap an agent and talk. Tap the arrow and your words go to its chat.', at: '.void-field .agent-mark .mark-top', must: true },
    { title: 'Straight to its chat', text: 'Tap an agent twice, quickly, and its chat opens, to type or read.', at: '.void-field .agent-mark .mark-top' },
    { title: 'Groups', text: '+ New group starts a chat with other people and the household agent.', at: '.void-tab-groups, .void-new' },
  ] },
  { key: 'agents.more', screen: 'agents', chat: true, later: true, steps: [
    { title: 'Quiet a chat', deskText: 'Right-click a chat in this list to mute it for an hour, until morning, or unless you are mentioned.', text: 'Press and hold a chat in this list to mute it for an hour, until morning, or unless you are mentioned.', at: '.void-group:not([inert] *)', must: true },
  ] },
  { key: 'agents.3', screen: 'agents', chat: true, news: true, steps: [
    { title: 'Tap to talk', text: 'Tap an agent, talk, then tap the arrow to send.', at: '.void-field .agent-mark .mark-top' },
  ] },
  { key: 'agents.4', screen: 'agents', chat: true, news: true, steps: [
    { title: 'Straight to its chat', text: 'Tap an agent twice, quickly, and its chat opens, to type or read.', at: '.void-field .agent-mark .mark-top' },
  ] },
  // ---------------------------------------------------------------- A chat with an agent
  { key: 'chat', screen: 'chat', chat: true, steps: [
    { title: 'Type or speak', text: 'Write a message, or tap the microphone and talk. Tap the arrow to send it, or the bin to throw it away.', at: '.mic-btn' },
    { title: 'Tap a message', deskTitle: 'Click a message', deskText: 'Click a message, yours too, for emoji, Reply and Copy. Reply shows your agent which message you mean. ❓ asks it to explain more, 🔁 to try again.', text: 'Tap or hold a message, yours too, for emoji, Reply and Copy. Reply shows your agent which message you mean. ❓ asks it to explain more, 🔁 to try again.', desk: '.msg.tappable, .msg', last: true },
    { title: 'More under ⋯', text: 'The three dots open this agent’s Brain, Vault, Routines, Activity and Settings, and let you mute this chat.', at: '.agent-menu-dots' },
  ] },
  { key: 'chat.phone', screen: 'chat', chat: true, only: 'phone', steps: [
    { title: 'Back to everyone', text: 'Swipe right from the left side, or pinch, to return to all your agents. The ‹ does it too.', at: '.agent-back' },
  ] },
  { key: 'chat.more', screen: 'chat', chat: true, later: true, steps: [
    { title: 'Separate conversations', deskText: '+ New in your Chats list starts a new subject. Its first message is its title.', desk: '.mx-new', text: '+ New starts a conversation on one subject. Its first message becomes its title.', at: '.mx-chip.add, .mx-new' },
    { title: 'Stop an answer', text: 'While your agent is thinking and the box is empty, the send button becomes ■. Tap it to make the agent stop.', at: '.send-btn' },
    { title: 'Photos and files', text: 'The 📎 adds up to ten photos or files. They wait above the box. Add your message, then send them together.', at: '.mx-attach' },
  ] },
  { key: 'chat.2', screen: 'chat', chat: true, news: true, steps: [
    { title: 'Tap to record', text: 'A voice message is a tap, not a hold: tap the microphone, talk, then tap the arrow to send it.', at: '.mic-btn' },
    { title: 'Tap a message', deskTitle: 'Click a message', deskText: 'Click a message, yours too, for emoji, Reply and Copy. Reply shows your agent which message you mean. ❓ asks it to explain more, 🔁 to try again.', text: 'Tap or hold a message, yours too, for emoji, Reply and Copy. Reply shows your agent which message you mean. ❓ asks it to explain more, 🔁 to try again.', desk: '.msg.tappable, .msg', last: true },
    { title: 'More under ⋯', text: 'The three dots open this agent’s Brain, Vault, Routines, Activity and Settings, and let you mute this chat.', at: '.agent-menu-dots' },
  ] },
  // ---------------------------------------------------------------- A group chat
  { key: 'group', screen: 'group', chat: true, steps: [
    { title: 'Ask an agent', text: 'Agents here answer only when asked. Tap an agent’s @ chip by the message box, or type @ and pick it.', at: '.mx-ask-chip' },
  ] },
  // ---------------------------------------------------------------- Notifications
  { key: 'notifications', screen: 'notifications', steps: [
    { title: 'What happened', text: 'Messages, agent updates and changes, by day. Tap one to read it in full and mark it read; an Open button then takes you to the chat, page or event.', desk: '.feed-item' },
    { title: 'Needs you', text: 'What waits for your answer sits at the top. Answer on the card: Accept, Decline, or Reply to say it in your own words.', at: 'section[aria-label="Needs you"]' },
    { title: 'More', text: 'Under ⋯: Mark all read, and Notification settings, where each kind can be Alert (phone too), Quiet (here only) or Off.', at: '.nb-more-btn' },
  ] },
  { key: 'notifications.2', screen: 'notifications', news: true, steps: [
    { title: 'Open and answer', text: 'Tap a line and an Open button takes you to the chat, page or event. What waits for your answer sits at the top, to answer on the card.', at: 'section[aria-label="Needs you"]' },
  ] },
  // ---------------------------------------------------------------- An agent's routines
  { key: 'routines', screen: 'routines', steps: [
    { title: 'Routines', text: 'Everything your agents do on their own, and what happens when you say a phrase. Tap one to open it; its switch turns it off.', desk: '.rc-card' },
    { title: 'Make your own', text: 'Use New routine: a phrase and steps, like "tea time": wait 3 minutes, then say "Your teas are ready". Or a time, in your words.', desk: '.rc-new' },
  ] },
  // ---------------------------------------------------------------- Calendar
  { key: 'calendar', screen: 'calendar', steps: [
    { title: 'Tap a day', text: 'Tap a day to see it in full, add to it, or open an event to change or share it.', at: '.cal-day.today' },
    { title: 'Show, hide, colour', text: 'Tap a name to hide that calendar or bring it back. The pencil beside them changes colours and adds calendars of your own, like Travel.', at: '.cal-types', desk: '.cal-legend' },
  ] },
  { key: 'calendar.phone', screen: 'calendar', only: 'phone', steps: [
    { title: 'Change month', text: 'Swipe left or right across the month. To jump further, tap the month’s name at the top and pick one.', at: '.cal-title-btn' },
    { title: 'Move the + button', text: 'Hold the round + for a moment, then drag it wherever suits your thumb. It stays there, on every page that has one. Settings › Layout puts it back, or gives each page its own place.', at: '.cal-add' },
  ] },
  { key: 'calendar.desktop', screen: 'calendar', only: 'desktop', steps: [
    { title: 'Change month', deskText: 'Click the month’s name to pick another. ← and → change month; on a day, they move by day.', text: 'Tap the month’s name at the top to pick another month. The arrow keys move from day to day.', at: '.cal-title-btn' },
  ] },
  // ---------------------------------------------------------------- Lists
  { key: 'lists', screen: 'lists', steps: [
    { title: 'Open and fold', text: 'Tap a list’s name to open it or fold it away. Inside, tap an item’s words to change it, give it a date, or move it to another list.', at: '.list-toggle' },
    { title: 'Put them in order', deskText: 'Drag the dotted handle on a list, or its top, to move it. Inside a list, the small dots beside an item move that item.', text: 'Drag the dotted handle at the edge of a list to move it up or down. Inside a list, the small dots beside an item move that item.', at: '.list-handle' },
    { title: 'Pin to Home', text: 'The pin keeps a list on your Home screen, or takes it off. Only your Home changes. Share and Delete are at the foot of an open list.', at: '.list-home' },
  ] },
  // ---------------------------------------------------------------- Brain: its folders, and a page
  { key: 'brain', screen: 'brain', steps: [
    { title: 'Step in or peek', text: 'Tap a folder’s name to go inside it. Tap the small arrow beside it to see what is inside without leaving.', at: '.bt-chev', must: true },
    { title: 'Find a page', text: 'Type two letters or more. Pages with that name come first, then pages that mention it. ✕ clears the search.', at: '.bt-search' },
    { title: 'Keep pages close', text: 'Open a page or folder and tap the pin: it then sits under Pinned at the top of the brain. Recent holds the pages you opened last.', desk: '#bt-shelf-pinned, #bt-shelf-recent' },
  ] },
  { key: 'brainPage', screen: 'brainPage', steps: [
    { title: 'Ask, or edit', deskText: 'Type or say what to add and your agent files it. Edit lets you change the page yourself: it saves as you type; Done closes it.', text: 'Type or say what to add and your agent files it. Edit lets you change the page yourself: it saves as you type, Close when done.', at: '.bt-edit' },
    { title: 'Tick, fold, pin', text: 'Tap a to-do’s box to tick it right here. Tap a heading to fold it. The pin keeps this page at the top of the brain.', at: '.bt-pin', desk: '.doc-tools .bt-pin' },
    { title: 'Nothing is lost', deskText: 'In Edit, History shows the page as it was after each change, and brings an earlier one back.', text: 'In Edit, History of this page shows the page as it was after each change, and brings an earlier one back.', desk: '.bt-edit' },
  ] },
  // ---------------------------------------------------------------- An agent's Vault
  { key: 'vault', screen: 'vault', steps: [
    { title: 'Pin to keep', text: 'Files go after 90 days. Tap the pin on one to keep it for as long as you like. Deleted files can be brought back for 30 days.', at: '.file-pin' },
  ] },
  // ---------------------------------------------------------------- Settings (its list)
  { key: 'settings', screen: 'settings', steps: [
    { title: 'Search settings', text: 'Type a word, like "quiet" or "colour". It finds the page, and the exact line inside it.', at: '.set-search' },
    { title: 'Quiet for a while', text: 'In Notifications you can pause phone alerts for an hour or until morning, and choose which kinds may buzz your phone.', at: '.set-row[href="#/settings/notifications"]' },
  ] },
  { key: 'settings.phone', screen: 'settings', only: 'phone', steps: [
    { title: 'Choose your bottom bar', text: 'In Layout you pick which screens sit along the bottom of your phone and drag them into order. The rest stay under your initial.', at: '.set-row[href="#/settings/layout"]' },
    { title: 'Left-handed?', text: 'Layout › Phone hand puts the handles and Add buttons under your left thumb.', at: '.set-row[href="#/settings/layout"]' },
  ] },
  { key: 'settings.desktop', screen: 'settings', only: 'desktop', steps: [
    { title: 'From anywhere', text: 'Ctrl+K (or ⌘K) opens this search from any screen but a chat.', at: '.set-search' },
  ] },
];

// Each screen's own set, by its name (as it was before the sets: other code and the checks read it).
export const TIPS = Object.fromEntries(SETS.filter((s) => s.key === s.screen).map((s) => [s.key, s.steps]));
const ALL_KEYS = SETS.map((s) => s.key);

// Which tips belong to a screen (the router's name and the rest of the address).
export function keyFor(name, rest = []) {
  if (/\?edit$/.test(location.hash)) return null;                         // a page open in its editor: nothing over it
  if (name === 'home') return 'home';
  if (name === 'chat') return !rest[0] ? 'agents' : rest[1] === 'group' ? 'group' : 'chat';
  if (name === 'noticeboard') return rest[0] ? null : 'notifications';      // not on its log (30 Nov)
  // Routines (7 Dec: one page for every agent); an agent's own pages: Vault has a card of its own; Activity, Settings and
  // a routine's builder have none (6 Dec: they showed the Routines cards, which were then never seen on Routines).
  if (name === 'agents') return !rest[0] ? 'routines' : rest[1] === 'vault' ? 'vault' : null;
  if (name === 'calendar' || name === 'lists') return name;
  if (name === 'brain') return rest.length > 1 && rest[rest.length - 1] !== '' ? 'brainPage' : 'brain';
  if (name === 'settings') return rest[0] ? null : 'settings';
  return null;
}

const seen = () => { const v = getPref('tips_seen', []); return Array.isArray(v) ? v : []; };
const device = () => (window.matchMedia('(max-width: 599px)').matches ? 'phone' : 'desktop');
const shown = (sel, last = false) => {
  if (!sel) return null;
  const all = [...document.querySelectorAll(sel)].filter((el) => el.getClientRects().length);
  return (last ? all[all.length - 1] : all[0]) || null;
};
// Is this as round as it is wide (a border radius of half its width, in px or %)?
const isRound = (el) => {
  const r = getComputedStyle(el).borderTopLeftRadius, w = el.offsetWidth;
  return w > 0 && (r.endsWith('%') ? parseFloat(r) >= 50 : parseFloat(r) >= w / 2 - 1);
};
const wide = () => window.matchMedia('(min-width: 761px)').matches;      // as the card's own rule in app.css
const mouse = () => wide() && window.matchMedia('(hover: hover) and (pointer: fine)').matches;     // (a wide tablet is touched: it keeps the phone's words)
const SIDES = ['tip-below', 'tip-above', 'tip-right', 'tip-left', 'tip-inside'];
let card = null;

// On a computer: the card beside what it is about. Below it when there is room, else above, to its right, to its left;
// and for something larger than the window (a whole feed), inside its top right corner. Returns the side, or ''.
export function place(mine, at) {
  mine.classList.remove('tip-anchored', ...SIDES);
  mine.style.left = ''; mine.style.top = ''; mine.style.removeProperty('--tip-arrow');
  if (!at || !wide()) return '';
  mine.classList.add('tip-anchored');
  const r = at.getBoundingClientRect(), W = window.innerWidth, H = window.innerHeight;
  const cw = mine.offsetWidth, ch = mine.offsetHeight, G = 14, M = 12;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const big = r.width > cw * 1.5;                                    // a wide thing: the card under its start, not its middle
  const cx = big ? r.left + 32 : r.left + r.width / 2, cy = r.top + r.height / 2;
  const alongX = () => clamp(big ? r.left : cx - cw / 2, M, W - cw - M), alongY = () => clamp(cy - ch / 2, M, H - ch - M);
  let side, left, top;
  if (r.bottom + G + ch <= H - M && r.bottom >= 0) { side = 'below'; top = r.bottom + G; left = alongX(); }
  else if (r.top - G - ch >= M && r.top <= H) { side = 'above'; top = r.top - G - ch; left = alongX(); }
  else if (r.right + G + cw <= W - M) { side = 'right'; left = r.right + G; top = alongY(); }
  else if (r.left - G - cw >= M) { side = 'left'; left = r.left - G - cw; top = alongY(); }
  else { side = 'inside'; left = clamp(r.right - cw - 16, M, W - cw - M); top = clamp(r.top + 16, M, H - ch - M); }
  mine.style.left = `${Math.round(left)}px`; mine.style.top = `${Math.round(top)}px`;
  mine.style.setProperty('--tip-arrow', `${Math.round(side === 'below' || side === 'above' ? clamp(cx - left, 22, cw - 22) : clamp(cy - top, 20, ch - 20))}px`);
  mine.classList.add(`tip-${side}`);
  return side;
}

// The sets to show on this screen now, with their steps: {keys to remember, steps}.
// This device's chat is connected, or the person has no chat account to connect (matrix: their Matrix id, or '' for none).
export const chatOn = (matrix) => !matrix || !!mx.saved();
let hasAgent = false;
// Does this person have an agent to talk to? (A household member whose only agent is the household's has one.)
// Once yes, yes for this page; a failed look counts as no, and is asked again at the next screen.
async function agentThere() {
  if (hasAgent) return true;
  const d = await getJSON('/api/v2/agents').catch(() => null);
  hasAgent = !!(d && Array.isArray(d.agents) && d.agents.length);
  return hasAgent;
}
export const setUp = () => getPref('onboarded', '') !== 'todo';

export function due(screen, has = shown, chat = true) {
  const had = seen(), dev = device();
  const sets = SETS.filter((s) => s.screen === screen && !had.includes(s.key) && (!s.only || s.only === dev));
  const own = sets.find((s) => s.key === screen);
  if (!chat && own && own.chat) return { keys: [], steps: [] };     // the screen's own set waits, and nothing is shown before it
  if (!chat) sets.splice(0, sets.length, ...sets.filter((s) => !s.chat));
  const ownSeen = had.includes(screen) || !SETS.some((s) => s.key === screen);
  const order = (s) => (s.key === screen ? 0 : s.only ? 1 : s.news ? 2 : 3);      // corrections before the extras
  const keys = [], steps = [];
  for (const s of sets.sort((a, b) => order(a) - order(b))) {
    if (s.news && !ownSeen) continue;                  // a new person's own set already says it
    if (s.later && own) continue;                      // the less pressing things wait for a later visit
    const live = s.steps.filter((st) => !st.must || has(st.at));
    if (!live.length) continue;                        // nothing of it is on the page: perhaps another day
    if (steps.length && steps.length + live.length > MAX_CARDS) continue;
    keys.push(s.key); steps.push(...live);
  }
  // With a screen's own set go the news about it: the own set is the newest words.
  if (keys.includes(screen)) for (const s of SETS) if (s.screen === screen && s.news && !keys.includes(s.key)) keys.push(s.key);
  return { keys, steps };
}

export function hide() {
  if (!card) return;
  const leaving = card;
  card.remove(); card = null;
  if (leaving.unbind) leaving.unbind();
  for (const el of document.querySelectorAll('.tip-target')) el.classList.remove('tip-target', 'tip-round');
  document.documentElement.classList.remove('tip-still');
  if (leaving.onLeave) leaving.onLeave();
}

// Shown once the screen has drawn; a screen left before then shows nothing.
export function show(key, stillHere = () => true, matrix = '') {
  hide();
  if (!key || !SETS.some((s) => s.screen === key)) return;
  if (!setUp()) return;                                                    // the set-up first
  if (!due(key, () => true, chatOn(matrix)).keys.length) return;                           // nothing left to show here: no card, no timer
  let i = 0, steps = [], keys = [], saved = false, target = null, waiting = 0, was = '';
  const done = (all) => {
    if (saved) return;
    saved = true;
    setPref('tips_seen', all ? ALL_KEYS : [...new Set([...seen(), ...keys])]);
  };
  const title = h('strong', { class: 'tip-title' });
  const text = h('p', { class: 'tip-text' });
  const dots = h('span', { class: 'tip-dots', 'aria-hidden': 'true' });
  const next = h('button', { type: 'button', class: 'btn small' });
  const skip = h('button', { type: 'button', class: 'linkish tip-skip' }, 'Skip tips');
  const mine = h('aside', { class: 'tip-card', role: 'dialog', 'aria-label': 'Tip', 'aria-live': 'polite' },
    title, text, h('div', { class: 'tip-row' }, skip, dots, next));
  card = mine;
  // Leaving the screen on its last card is as good as "Got it": it was all read (6 Dec; before, only the button counted,
  // and someone who tapped what the last card pointed at got the whole set again next time).
  mine.onLeave = () => { if (steps.length && i === steps.length - 1) done(false); };
  const draw = () => {
    const s = steps[i];
    // A computer's own words: a card's deskText where the thing is done another way; otherwise a mouse clicks where a finger taps.
    const pc = mouse(), click = (w) => w.replace(/\bTap\b/g, 'Click').replace(/\btap\b/g, 'click');
    title.textContent = pc ? s.deskTitle || click(s.title) : s.title; text.textContent = pc ? s.deskText || click(s.text) : s.text;
    next.textContent = i < steps.length - 1 ? 'Next' : 'Got it';
    dots.replaceChildren(...steps.map((_, j) => h('span', { class: j === i ? 'on' : '' })));
    skip.style.visibility = i > 0 ? 'hidden' : '';
    point(true);
  };
  // What this card is about, as the page has it now: the first that shows (Edit Home is at the top on a desktop, at the
  // foot of Home on a phone), a computer's own target before the other.
  const find = () => { const s = steps[i]; return (wide() && shown(s.desk, s.last)) || shown(s.at, s.last); };
  const where = (el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round).join(' '); };
  // Ring it and put the card by it. bring: scroll it into view (when the card is first drawn, not when it is followed).
  const point = (bring) => {
    for (const el of document.querySelectorAll('.tip-target')) el.classList.remove('tip-target', 'tip-round');
    mine.classList.remove('tip-top');
    const at = find();
    target = at; was = at ? where(at) : '';
    // Floating things (the Agents page's marks) hold still while one is pointed at, so the ring stays on them.
    document.documentElement.classList.toggle('tip-still', !!at && !!at.closest('.void-field'));
    if (!at) { place(mine, null); return; }
    const round = isRound(at);                                          // read before the ring's own radius applies
    at.classList.add('tip-target');
    if (round) at.classList.add('tip-round');                           // a round thing (a button, an agent's circle) is ringed round
    // (something taller than the window, a whole feed, is not scrolled to its middle: its start is what is shown)
    if (bring && getComputedStyle(at).position !== 'fixed' && at.offsetHeight < window.innerHeight * 0.8) at.scrollIntoView({ block: 'center' });
    was = where(at);
    if (place(mine, at)) return;                                        // a computer: beside it
    // What the tip is about must not be under the card: then the card goes to the top instead.
    const r = at.getBoundingClientRect(), c = mine.getBoundingClientRect();
    if (r.bottom > c.top - 8 && r.top < c.bottom) mine.classList.add('tip-top');
  };
  // The page goes on changing after the card is up (7 Dec: a group's @ chips are drawn again when its people arrive, and
  // sit above the box or beside it as the window's width has it, so the card pointed at where the chip had been): a
  // few times a second, is the thing still there, and where? One drawn again is found again; one that moved is followed.
  const watch = setInterval(() => {
    if (card !== mine || !steps.length || !mine.isConnected) return;
    const now = find();
    if (now !== target || (now && where(now) !== was)) point(false);
  }, 250);
  // The page scrolls, or the window changes size: the card stays with what it is about.
  const follow = () => { if (waiting || !target) return; waiting = requestAnimationFrame(() => { waiting = 0; if (card === mine && target && target.isConnected) place(mine, target); }); };
  window.addEventListener('scroll', follow, true); window.addEventListener('resize', follow);
  mine.unbind = () => { clearInterval(watch); window.removeEventListener('scroll', follow, true); window.removeEventListener('resize', follow); };
  next.addEventListener('click', () => { if (i < steps.length - 1) { i += 1; draw(); } else { done(false); hide(); } });
  skip.addEventListener('click', () => { done(true); hide(); });
  const agent = agentThere();
  setTimeout(async () => {                 // after the screen has drawn and settled
    if (card !== mine) return;             // another screen's card by now: leave it be (6 Dec: this one's timer removed it)
    const yes = await agent;
    if (card !== mine) return;
    if (!stillHere() || !yes || !setUp()) { hide(); return; }
    ({ keys, steps } = due(key, shown, chatOn(matrix)));
    if (!steps.length) { mine.unbind(); card = null; return; }   // 7 Dec review: its watch and listeners went on for good
    document.body.append(mine); draw();
  }, 700);
}

export function reset() { return setPref('tips_seen', []); }
