// The desktop's side menu, each person's own (Greg, 3 Dec, with the phone's bottom bar): Home always first and Settings
// always last; the screens between them in your order; the ones you take out sit under More, just above Settings (it
// opens in place), so every screen can still be reached. What only whoever manages Logos uses stays as it is, under
// Manage. Chosen in Settings › Home › Sidebar or from Home's Edit (tab-bar-pick.js); kept with your login ("side_nav":
// the screens shown, in order) and in this browser, so the menu is right before sign-in has answered.
import { h, icon, ICONS } from './util.js';
import { getPref, setPref } from './prefs.js';

export const SIDE_SCREENS = ['chat', 'noticeboard', 'calendar', 'lists', 'brain', 'agents'];
const SIDE_COPY = 'logos-side-nav';

// The screens between Home and Settings, tidied: known ones, each once.
export function sideNav() {
  let list = getPref('side_nav', null);
  if (!Array.isArray(list)) { try { list = JSON.parse(localStorage.getItem(SIDE_COPY) || 'null'); } catch (e) { list = null; } }
  if (!Array.isArray(list)) return [...SIDE_SCREENS];
  return list.filter((t, i) => SIDE_SCREENS.includes(t) && list.indexOf(t) === i);
}

// Keep a new menu: in use at once (drawn again); resolves to whether it was kept.
export function setSideNav(list) {
  const shown = list.filter((t, i) => SIDE_SCREENS.includes(t) && list.indexOf(t) === i);
  try { localStorage.setItem(SIDE_COPY, JSON.stringify(shown)); } catch (e) { /* private window */ }
  const saved = setPref('side_nav', shown);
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
  for (const id of SIDE_SCREENS.filter((s) => !shown.includes(s))) { const a = links.querySelector(`a[data-view="${id}"]`); if (a) list.append(a); }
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
