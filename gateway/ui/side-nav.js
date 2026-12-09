// The desktop's side menu, each person's own (3 Dec, with the phone's bottom bar): Home always first and Settings
// always last; the screens between them in your order; the ones you take out sit under More, just above Settings (it
// opens in place), so every screen can still be reached. What only whoever manages Logos uses stays as it is, under
// Manage. Chosen in Settings › Layout › Sidebar or from Home's Edit (tab-bar-pick.js); kept with your login ("side_nav":
// the screens shown, in order) and in this browser, so the menu is right before sign-in has answered.
// Skills (5 Dec) joined the menu for whoever has agents: a menu chosen before then gets it once, at its end (the
// "side_nav_skills" pref says it was done, so taking it out later keeps it out). Email (9 Dec) likewise ("side_nav_email").
import { h, icon, ICONS } from './util.js';
import { getPref, setPref } from './prefs.js';
import { hasAgents } from './phone-layout.js';

export const SIDE_SCREENS = ['chat', 'noticeboard', 'email', 'calendar', 'lists', 'brain', 'agents', 'skills'];
// The ones this person can open: Skills only with agents.
export const sideScreens = () => SIDE_SCREENS.filter((s) => s !== 'skills' || hasAgents());
const SIDE_COPY = 'logos-side-nav';

// The screens between Home and Settings, tidied: known ones, each once.
export function sideNav() {
  let list = getPref('side_nav', null);
  if (!Array.isArray(list)) { try { list = JSON.parse(localStorage.getItem(SIDE_COPY) || 'null'); } catch (e) { list = null; } }
  const can = sideScreens();
  if (!Array.isArray(list)) return can;
  if (!list.includes('skills') && !getPref('side_nav_skills', false)) list = [...list, 'skills'];
  // Email (9 Dec) the same way: once, after Notifications (or at the end).
  if (!list.includes('email') && !getPref('side_nav_email', false)) { const at = list.indexOf('noticeboard'); list = at < 0 ? [...list, 'email'] : [...list.slice(0, at + 1), 'email', ...list.slice(at + 1)]; }
  return list.filter((t, i) => can.includes(t) && list.indexOf(t) === i);
}

// Keep a new menu: in use at once (drawn again); resolves to whether it was kept.
export function setSideNav(list) {
  const shown = list.filter((t, i) => SIDE_SCREENS.includes(t) && list.indexOf(t) === i);
  try { localStorage.setItem(SIDE_COPY, JSON.stringify(shown)); } catch (e) { /* private window */ }
  const saved = setPref('side_nav', shown);
  setPref('side_nav_skills', true);
  setPref('side_nav_email', true);
  window.dispatchEvent(new CustomEvent('logos:side-nav'));
  return saved;
}
export function rememberSide() {
  try { localStorage.setItem(SIDE_COPY, JSON.stringify(sideNav())); } catch (e) { /* private window */ }
}

// The side menu in your order, the rest under More. The links are moved, not drawn again: their icons, counts and the
// screen lit up stay as they are.
export function drawSide() {
  const links = document.querySelector('.nav-links');
  if (!links) return;
  const settings = links.querySelector('a[data-view="settings"]');
  let more = links.querySelector('.nav-more');
  if (!more) {
    const list = h('div', { class: 'nav-more-list', id: 'nav-more-list', hidden: true });
    const btn = h('button', { type: 'button', class: 'nav-more-btn', 'aria-expanded': 'false', 'aria-controls': 'nav-more-list' },
      icon(ICONS.chevron), h('span', { class: 'nav-label' }, 'More'));
    btn.addEventListener('click', () => openMore(list.hidden));
    more = h('div', { class: 'nav-more' }, btn, list);
    window.addEventListener('hashchange', () => openHere());
  }
  const list = more.querySelector('.nav-more-list');
  const shown = sideNav();
  for (const id of shown) { const a = links.querySelector(`a[data-view="${id}"]`); if (a) links.insertBefore(a, settings); }
  links.insertBefore(more, settings);
  // Claude Advisor (7 Dec, everyone's): after your own screens, not among the ones you order.
  const adv = links.querySelector('a[data-view="advisor"]'); if (adv) links.insertBefore(adv, more);
  const can = sideScreens();
  for (const id of can.filter((s) => !shown.includes(s))) { const a = links.querySelector(`a[data-view="${id}"]`); if (a) list.append(a); }
  // A screen this person cannot open (Skills without agents) is not shown anywhere.
  for (const id of SIDE_SCREENS) { const a = links.querySelector(`a[data-view="${id}"]`); if (a) a.hidden = !can.includes(id); }
  more.hidden = !list.children.length;
  if (more.hidden) openMore(false);
  openHere();
}
function openMore(open) {
  const more = document.querySelector('.nav-more');
  if (!more) return;
  more.querySelector('.nav-more-list').hidden = !open;
  more.querySelector('.nav-more-btn').setAttribute('aria-expanded', String(open));
  more.classList.toggle('open', open);
}
// On a screen that is under More, More is open, so the screen you are on shows in the menu.
function openHere() {
  const here = location.hash.split('?')[0].split('/')[1] || 'home';
  const list = document.querySelector('.nav-more-list');
  if (list && list.querySelector(`a[data-view="${here}"]`)) openMore(true);
}
