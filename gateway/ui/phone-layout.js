// Home on a phone (28 Nov): "Same as computer" (the desktop's widgets, at its sizes, in its order down then across), or
// "Separate": a list of its own (which widgets, their order, Compact or Full each), kept with your login (the "widget_phone"
// pref: [{id, size}]). Switching to Separate the first time starts from what the phone showed; switching back keeps the list,
// so switching again brings it back. The phone's layout is the one below 1100 px, where the desktop grid stops (home-grid.js).
// Home's Edit and Settings › Layout both switch it.
import { getPref, setPref } from './prefs.js';

export const PHONE_MAX = 1099;              // px: below the desktop grid
// Everyone starts with the admin's own arrangement (23 Nov), then moves things as they like.
// Ask (2 Dec: "the ask the agent bar should just be a widget") last, where the fixed Ask bar used to be.
export const DEFAULT_WIDGETS = ['weather', 'calendar', 'messages', 'next', 'lists', 'lights', 'coming', 'ask'];
// Widgets that come in one size only: no Compact/Full switch (Ask's box is the same whatever the size).
export const ONE_SIZE = new Set(['ask']);

// Separate unless chosen otherwise (2 Dec: "make sure both are unique as default"): a change on one never moves the other.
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
  if (ONE_SIZE.has(id)) return 'full';
  return v === 'compact' || v === 'full' ? v : id === 'lists' ? 'compact' : 'full';
}
// Ask became a widget (2 Dec). A list chosen before then gets it once, at its end (the desktop's and a phone's own), where
// the fixed Ask bar was; the "widgets_ask" pref says it was done, so taking Ask off later keeps it off. Resolves to whether
// anything was added (Home then places it full width at the bottom).
export async function addAskOnce() {
  if (getPref('widgets_ask', false)) return false;
  let added = false;
  const w = getPref('widgets', null);
  const jobs = [];
  if (Array.isArray(w) && !w.includes('ask')) {
    jobs.push(setPref('widgets', [...desktopOrder(), 'ask']), setPref('widgets_v2', true));
    added = true;
  }
  const own = ownList();
  if (own && !own.some((i) => i.id === 'ask')) { jobs.push(saveOwn([...own, { id: 'ask', size: 'full' }])); added = true; }
  jobs.push(setPref('widgets_ask', true));
  await Promise.all(jobs).catch(() => {});
  return added;
}
// What a phone shows with the same layout as the desktop.
export const clonedList = () => desktopOrder().map((id) => ({ id, size: desktopSize(id) }));

// The phone's own list, or null if it never had one.
export function ownList() {
  const l = getPref('widget_phone', null);
  return Array.isArray(l) ? l.filter((i) => i && typeof i.id === 'string' && (i.size === 'compact' || i.size === 'full'))
    .map((i) => (ONE_SIZE.has(i.id) ? { id: i.id, size: 'full' } : i)) : null;
}
// What the phone shows with its own layout: its list, or, before it has one, the desktop's as it is now.
export const phoneList = () => ownList() || clonedList();
export const saveOwn = (list) => setPref('widget_phone', list.map(({ id, size }) => ({ id, size })));

// Switch. The first time to Separate, the phone's list starts as a copy of what it shows now. In use at once (both prefs are
// set before anything is sent); resolves to whether it was kept.
export function setPhoneMode(mode) {
  addAskOnce();                 // a copy of a list from before Ask was a widget has it too (Settings › Layout, before Home is opened)
  const copy = mode === 'own' && !ownList() ? saveOwn(clonedList()) : Promise.resolve(true);
  const set = setPref('phone_layout', mode === 'own' ? 'own' : 'same');
  return Promise.all([copy, set]).then((r) => r.every(Boolean));
}

// F51 (29-30 Nov): the phone's bottom bar, each person's own choice in Settings › Layout ("phone_tabs": screen ids in
// order). Home always comes first; up to five tabs, then your initial (the account panel). A screen not on the bar is
// reachable from the account panel (app.js). People, Models and Claude Advisor only for whoever manages Logos; Skills
// (5 Dec) only for whoever has agents (`agents`), as Settings' Skills row was.
export const DEFAULT_TABS = ['home', 'chat', 'calendar', 'lists'];
export const MAX_TABS = 5;
export const TAB_SCREENS = {
  home: { name: 'Home', icon: 'home' }, chat: { name: 'Agents', icon: 'agents' }, calendar: { name: 'Calendar', icon: 'calendar' },
  lists: { name: 'Lists', icon: 'list' }, brain: { name: 'Brain', icon: 'doc' }, agents: { name: 'Routines', icon: 'clock' },
  noticeboard: { name: 'Notifications', icon: 'bell' }, settings: { name: 'Settings', icon: 'gear' },
  people: { name: 'Household', icon: 'people', admin: true }, models: { name: 'Models', icon: 'chip', admin: true },
  advisor: { name: 'Claude Advisor', icon: 'shield' }, skills: { name: 'Skills', icon: 'store', agents: true },
  email: { name: 'Email', icon: 'mail' },
};
const TABS_COPY = 'logos-phone-tabs';           // this browser's copy, so the bar is right before sign-in has answered
// Whether this person has agents (app.js asks after sign-in), kept in this browser too, so Skills is in the menus at once.
export const AGENTS_COPY = 'logos-has-agents';
let withAgents = (() => { try { return localStorage.getItem(AGENTS_COPY) === '1'; } catch (e) { return false; } })();
export const hasAgents = () => withAgents;
export function setHasAgents(yes) {
  withAgents = !!yes;
  try { localStorage.setItem(AGENTS_COPY, withAgents ? '1' : '0'); } catch (e) { /* private window */ }
}
// A screen this person can open: whoever manages Logos for the admin ones, whoever has agents for Skills.
export const mayOpen = (id, admin) => !!TAB_SCREENS[id] && (admin || !TAB_SCREENS[id].admin) && (!TAB_SCREENS[id].agents || withAgents);

// The bar's screens, tidied: Home first, each once, only screens this person can open, at most five.
export function phoneTabs(admin = true) {
  let list = getPref('phone_tabs', null);
  if (!Array.isArray(list)) { try { list = JSON.parse(localStorage.getItem(TABS_COPY) || 'null'); } catch (e) { list = null; } }
  if (!Array.isArray(list)) list = DEFAULT_TABS;
  const ok = list.filter((t, i) => t !== 'home' && list.indexOf(t) === i && mayOpen(t, admin));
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
