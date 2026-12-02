// Home on a phone (Greg, 28 Nov): "Same as desktop" (the desktop's widgets, at its sizes, in its order down then across), or
// "Its own": a list of its own (which widgets, their order, Compact or Full each), kept with your login (the "widget_phone"
// pref: [{id, size}]). Switching to Its own the first time starts from what the phone showed; switching back keeps the list,
// so switching again brings it back. The phone's layout is the one below 1100 px, where the desktop grid stops (home-grid.js).
// Home's Edit and Settings › Home both switch it.
import { getPref, setPref } from './prefs.js';

export const PHONE_MAX = 1099;              // px: below the desktop grid
// Everyone starts with Greg's own arrangement (23 Nov), then moves things as they like.
export const DEFAULT_WIDGETS = ['weather', 'calendar', 'messages', 'next', 'lists', 'lights', 'coming'];

// Its own unless chosen otherwise (Greg, 2 Dec: "make sure both are unique as default"): a change on one never moves the other.
export const phoneMode = () => (getPref('phone_layout', 'own') === 'same' ? 'same' : 'own');

// The desktop's list: its widgets in order (the phone's order when the layout is the same).
export function desktopOrder() {
  const w = getPref('widgets', null);
  if (!Array.isArray(w)) return DEFAULT_WIDGETS;
  // Chosen before the calendar became a widget: it stays, after Next.
  if (!w.includes('calendar') && !getPref('widgets_v2', false)) { const i = w.indexOf('next'); return [...w.slice(0, i + 1), 'calendar', ...w.slice(i + 1)]; }
  return w;
}
export function desktopSize(id) {
  const v = (getPref('widget_sizes', {}) || {})[id];
  return v === 'compact' || v === 'full' ? v : id === 'lists' ? 'compact' : 'full';
}
// What a phone shows with the same layout as the desktop.
export const clonedList = () => desktopOrder().map((id) => ({ id, size: desktopSize(id) }));

// The phone's own list, or null if it never had one.
export function ownList() {
  const l = getPref('widget_phone', null);
  return Array.isArray(l) ? l.filter((i) => i && typeof i.id === 'string' && (i.size === 'compact' || i.size === 'full')) : null;
}
// What the phone shows with its own layout: its list, or, before it has one, the desktop's as it is now.
export const phoneList = () => ownList() || clonedList();
export const saveOwn = (list) => setPref('widget_phone', list.map(({ id, size }) => ({ id, size })));

// Switch. The first time to Its own, the phone's list starts as a copy of what it shows now. In use at once (both prefs are
// set before anything is sent); resolves to whether it was kept.
export function setPhoneMode(mode) {
  const copy = mode === 'own' && !ownList() ? saveOwn(clonedList()) : Promise.resolve(true);
  const set = setPref('phone_layout', mode === 'own' ? 'own' : 'same');
  return Promise.all([copy, set]).then((r) => r.every(Boolean));
}

// F51 (Greg, 29-30 Nov): the phone's bottom bar, each person's own choice in Settings › Home ("phone_tabs": screen ids in
// order). Home always comes first; up to five tabs, then your initial (the account panel). A screen not on the bar is
// reachable from the account panel (app.js). People, Models and Claude Advisor only for whoever manages Logos.
export const DEFAULT_TABS = ['home', 'chat', 'calendar', 'lists'];
export const MAX_TABS = 5;
export const TAB_SCREENS = {
  home: { name: 'Home', icon: 'home' }, chat: { name: 'Agents', icon: 'agents' }, calendar: { name: 'Calendar', icon: 'calendar' },
  lists: { name: 'Lists', icon: 'listCard' }, brain: { name: 'Brain', icon: 'doc' }, agents: { name: 'Routines', icon: 'clock' },
  noticeboard: { name: 'Notifications', icon: 'bell' }, settings: { name: 'Settings', icon: 'gear' },
  people: { name: 'People', icon: 'people', admin: true }, models: { name: 'Models', icon: 'chip', admin: true },
  advisor: { name: 'Claude Advisor', icon: 'shield', admin: true },
};
const TABS_COPY = 'logos-phone-tabs';           // this browser's copy, so the bar is right before sign-in has answered

// The bar's screens, tidied: Home first, each once, only screens this person can open, at most five.
export function phoneTabs(admin = true) {
  let list = getPref('phone_tabs', null);
  if (!Array.isArray(list)) { try { list = JSON.parse(localStorage.getItem(TABS_COPY) || 'null'); } catch (e) { list = null; } }
  if (!Array.isArray(list)) list = DEFAULT_TABS;
  const ok = list.filter((t, i) => TAB_SCREENS[t] && t !== 'home' && list.indexOf(t) === i && (admin || !TAB_SCREENS[t].admin));
  const tabs = ['home', ...ok].slice(0, MAX_TABS);
  return tabs.length >= 2 ? tabs : DEFAULT_TABS;
}

// Keep a new bar (Home put first): in use at once (app.js draws it again); resolves to whether it was kept.
export function setPhoneTabs(list) {
  const tabs = ['home', ...list.filter((t) => t !== 'home')].slice(0, MAX_TABS);
  try { localStorage.setItem(TABS_COPY, JSON.stringify(tabs)); } catch (e) { /* private window */ }
  const saved = setPref('phone_tabs', tabs);
  window.dispatchEvent(new CustomEvent('logos:phone-tabs'));
  return saved;
}
// After sign-in: this browser's copy follows the login's choice.
export function rememberTabs(admin) {
  try { localStorage.setItem(TABS_COPY, JSON.stringify(phoneTabs(admin))); } catch (e) { /* private window */ }
}
