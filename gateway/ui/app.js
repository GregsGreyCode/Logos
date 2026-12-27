// Logos dashboard shell: sign-in handling, theme, and a tiny hash router.
// No build step: plain ES modules served from /ui/.
// Only what the first screen needs loads with the app: Home, and the Calendar and Notifications it draws from (its
// Today and Month are the Calendar's own; the bell's number is Notifications'). Every other screen's script, with
// what only it uses, loads when it is first opened (5 Dec: a first open fetched every screen, about 700 kB), and
// quietly once the first screen is in (warmScreens, below), so it is usually there before it is asked for.
import { homeView } from './home.js';
import { calendarView, warmCalendar } from './calendar.js';
import { adoptPrefs, getPref } from './prefs.js';
import * as notices from './notices.js';
import { watch as watchAnswers } from './answers.js';
import { startAddress, startsOnChat, rememberOpensOn, OPENS_COPY } from './opens-on.js';
import { phoneTabs, rememberTabs, DEFAULT_TABS, TAB_SCREENS, hasAgents, setHasAgents, AGENTS_COPY } from './phone-layout.js';
import { drawSide, rememberSide } from './side-nav.js';
import * as tips from './tips.js';
import * as setupTour from './setup-tour.js';
import { wipe as wipeCache, owner as cacheOwner } from './cache.js';
import { noticeboardView, setBadge, setDots } from './noticeboard.js';
import * as whatsNew from './whats-new.js';
import { h, api, getJSON, ask, loginPath, working, aiState, labelTables, icon, ICONS, wouldLose, setViewer, isAdmin, can, roleWord, leaveSubpage, reloadFor, reloadWhenSafe, reloadedBecause, calendarApp } from './util.js';
import { adopt } from './appearance.js';
import * as mx from './mx.js';
import * as push from './push.js';
import * as reach from './reach.js';
import * as appLock from './app-lock.js';     // before the first request: a locked session is met by the lock screen
import { start as startColumnWidths } from './column-width.js';
import { start as startNavRail } from './nav-rail.js';
import * as rail from './rail.js';
startNavRail();                                  // the side menu as a rail of icons, opening over the page (nav-rail.js)
startColumnWidths();                              // the menu's and the chats list's chosen widths, before anything is drawn


const views = { home: homeView, calendar: calendarView, noticeboard: noticeboardView, vault: vaultView };
// The screens loaded when first opened: each its script, and the name it draws with (kept in `views` once in).
const later = (load) => () => Promise.all([load(), laterStyles()]).then(([view]) => view);
const LATER = {
  chat: later(() => import('./chat.js').then((m) => m.chatView)),
  lists: later(() => import('./lists.js').then((m) => m.listsView)),
  email: later(() => import('./email.js').then((m) => m.emailView)),     // 9 Dec: what waits for you: drafts to send, emails to answer
  brain: later(() => import('./brain.js').then((m) => m.brainView)),
  agents: later(() => import('./agents.js').then((m) => m.agentsView)),
  settings: later(() => import('./settings.js').then((m) => m.settingsView)),
  skills: later(() => import('./skills.js').then((m) => m.skillsView)),
  people: later(() => import('./people.js').then((m) => m.peopleView)),
  models: later(() => import('./models.js').then((m) => m.modelsView)),
  updates: later(() => import('./updates.js').then((m) => m.updatesView)),
  advisor: later(() => import('./advisor.js').then((m) => m.advisorView)),
  // The set-up's own pages (9 Dec; onboarding.js, setup-tour.js, docs/onboarding.md): full screen, no menus; opened by
  // itself for a new person (below, once their choices are known) and from Settings › Tips › Set up again.
  setup: later(() => import('./onboarding.js').then((m) => m.setupView)),
};
// The style sheets only those screens use (an agent's Activity and Vault, the Brain, Settings › Permissions and
// Households, People's admin actions) come with the first of them, each in the place it had in the page (before
// the sheet named beside it), so what overrides what is as before. Under the build's name, as the page's own are.
const LATER_STYLES = [['activity.css', 'whats-new.css'], ['households.css', 'whats-new.css'], ['files.css', 'whats-new.css'],
  ['brain.css', 'whats-new.css'], ['email.css', 'whats-new.css'], ['models.css', 'whats-new.css'], ['routines.css', 'whats-new.css'], ['advisor.css', 'whats-new.css'], ['onboarding.css', 'whats-new.css'], ['permissions.css', 'tab-bar-pick.css'], ['people-audit.css', 'tab-bar-pick.css']];
let stylesIn = null;
function laterStyles() {
  stylesIn = stylesIn || Promise.all(LATER_STYLES.map(([file, before]) => new Promise((done) => {
    const link = Object.assign(document.createElement('link'), { rel: 'stylesheet', href: new URL(`./${file}`, import.meta.url).href });
    link.onload = link.onerror = () => done();
    const at = document.querySelector(`link[rel="stylesheet"][href$="/${before}"]`) || document.querySelector('link[rel="stylesheet"][href*="/looks/"]');
    document.head.insertBefore(link, at);
  })));
  return stylesIn;
}
const root = document.getElementById('view');
let shownName = '';                // the screen on the page now (for a chat → chat switch, below)
let slideNext = null;               // 'left' or 'right': the next screen slides in (swipeTabs, below)
let cleanup = null;

const NAMES = { home: 'Home', chat: 'Agents', brain: 'Brain', calendar: 'Calendar', lists: 'Lists', noticeboard: 'Notifications', agents: 'Routines', models: 'Models',
  people: 'Household', updates: 'Updates', advisor: 'Claude Advisor', settings: 'Settings', vault: 'Vault', skills: 'Skills', email: 'Email', setup: 'Set up Logos' };
// Your initial, last in the phone's tab bar (29 Nov), lights up on the screens in the account panel that no tab
// lights (route, below): Settings and what only whoever manages Logos uses; Routines only when there is no Agents
// tab (which it lights, as it always has); since F51 (30 Nov) also a screen taken off the bar.

// The phone's tab bar (29 Nov), in order: since F51 (30 Nov) each person's own, chosen in Settings › Layout
// (phone-layout.js phoneTabs: Home first, up to five; Home, Agents, Calendar, Lists until changed). Each is a screen
// from NAMES with its icon; `also` are the screens that light it up too, unless they have a tab of their own. Your
// initial (the account panel) always comes last, after these; Notifications are the bell in the top bar. A screen
// taken off the bar gets a row in the account panel instead (Agents, Calendar, Lists; the others have one already).
const TAB_ALSO = { chat: 'brain agents' };
const PANEL_EXTRA = ['chat', 'calendar', 'lists', 'brain'];   // in the account panel only while off the bar (Brain 14 Dec: it had no way in)
let phoneTabList = DEFAULT_TABS;
function drawTabs(admin) {
  const tabs = phoneTabs(admin);
  phoneTabList = tabs;
  const bar = document.querySelector('.tabbar');
  const acct = document.getElementById('acct-btn');
  for (const a of bar.querySelectorAll('a')) a.remove();
  for (const name of tabs) {
    const a = h('a', { href: `#/${name}`, 'data-view': name, 'aria-label': NAMES[name], title: NAMES[name] }, icon(ICONS[TAB_SCREENS[name].icon]));
    const also = (TAB_ALSO[name] || '').split(' ').filter((s) => s && !tabs.includes(s));
    if (also.length) a.dataset.also = also.join(' ');
    bar.insertBefore(a, acct);
  }
  // The account panel: a row for each screen off the bar; a screen on the bar has no second row there.
  const sheet = document.getElementById('acct-sheet');
  for (const r of sheet.querySelectorAll('.sheet-row.extra')) r.remove();
  const before = sheet.querySelector('.sheet-row[data-view="agents"]');
  for (const name of PANEL_EXTRA.filter((s) => !tabs.includes(s) && (s !== 'brain' || hasAgents()))) {
    const row = h('a', { class: 'sheet-row extra', href: `#/${name}`, 'data-view': name }, icon(ICONS[TAB_SCREENS[name].icon]), NAMES[name]);
    row.addEventListener('click', dropSheet);
    sheet.insertBefore(row, before);
  }
  // People also for a household admin (people_view, the rule the People screen and its API use), as on a desktop.
  for (const r of sheet.querySelectorAll('.sheet-row[data-view]:not(.extra)')) {
    const allowed = admin || (r.dataset.view === 'people' && can('people_view'));
    // Skills (5 Dec): for whoever has agents, as on a desktop.
    r.hidden = tabs.includes(r.dataset.view) || (r.classList.contains('admin-only') && !allowed) || (r.classList.contains('agents-only') && !hasAgents());
  }
}
drawTabs(false);

// Where an old Files link, or #/vault/<agent>, goes now (null: nowhere else). The hash's ?… goes along.
function vaultLink(hash) {
  const [path, q] = hash.split('?');
  const tail = q !== undefined ? `?${q}` : '';
  let m = path.match(/^#\/agents\/([^/]+)\/files\/?$/);
  if (m) return `#/agents/${m[1]}/vault${tail}`;
  m = path.match(/^#\/(?:files|vault)\/([^/]+)\/?$/);
  if (m) return `#/agents/${m[1]}/vault${tail}`;
  return /^#\/files\/?$/.test(path) ? `#/vault${tail}` : null;
}
// #/vault on its own: your first agent's Vault.
async function vaultView(box) {
  const d = await getJSON('/api/v2/agents').catch(() => ({ agents: [] }));
  const a = (d.agents || [])[0];
  if (a && location.hash.split('?')[0].replace(/\/$/, '') === '#/vault') { location.replace(`#/agents/${encodeURIComponent(a.name)}/vault`); return null; }
  box.replaceChildren(h('div', { class: 'page' }, h('h1', {}, 'Vault'), h('div', { class: 'notice' }, 'You have no agent with a vault yet.')));
  return null;
}

function soon(name) {
  root.replaceChildren(h('div', { class: 'empty' },
    h('h1', {}, name[0].toUpperCase() + name.slice(1)),
    h('p', {}, 'This screen is not built yet.')));
}

// ── panels (phone): More and the account menu ────────────────────────────────
const scrim = document.getElementById('scrim');
let openSheet = null;            // { sheet, opener }
function closeSheet() {
  if (!openSheet) return;
  const { sheet, opener } = openSheet;
  openSheet = null;
  sheet.hidden = true; scrim.hidden = true;
  opener.setAttribute('aria-expanded', 'false');
  opener.focus();
}
function toggleSheet(opener, sheet) {
  if (openSheet) { const same = openSheet.sheet === sheet; closeSheet(); if (same) return; }
  sheet.hidden = false; scrim.hidden = false;
  opener.setAttribute('aria-expanded', 'true');
  openSheet = { sheet, opener };
  const first = sheet.querySelector('a:not([hidden]), button:not([hidden])');
  if (first) first.focus();
}
scrim.addEventListener('click', closeSheet);
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && openSheet) closeSheet(); });
// Ctrl/Cmd+K (28 Nov): the search at the top of Settings, from anywhere on a desktop but a chat.
document.addEventListener('keydown', (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 'k' || e.altKey || e.shiftKey) return;
  if (document.querySelector('.agent-bar.has-hotkey')) return;      // in a chat Ctrl+K switches agent (agents-void.js agentBar)
  e.preventDefault();
  const box = document.querySelector('.set-search input');
  if (box) { box.focus(); box.select(); return; }
  try { sessionStorage.setItem('logos.settings.search', '1'); } catch (err) { /* opens without focus */ }
  location.hash = '#/settings';
});
const acctBtn = document.getElementById('acct-btn');
acctBtn.addEventListener('click', () => toggleSheet(acctBtn, document.getElementById('acct-sheet')));
// A desktop: the same menu from your initial at the top right (30 Nov).
const acctDesk = document.getElementById('acct-btn-desk');
acctDesk.addEventListener('click', () => toggleSheet(acctDesk, document.getElementById('acct-sheet')));
// Leaving the screen (a link in the panel, the Back button) closes an open panel.
function dropSheet() {
  if (!openSheet) return;
  openSheet.sheet.hidden = true; scrim.hidden = true;
  openSheet.opener.setAttribute('aria-expanded', 'false');
  openSheet = null;
}
for (const a of document.querySelectorAll('.sheet a')) a.addEventListener('click', dropSheet);
// The tab bar sits at the bottom of what is actually visible. Some phone browsers place "bottom: 0" as if
// their address bar were already hidden, so on a short page (Home) the bar sat under the browser's own
// toolbar until you scrolled. The visual viewport says where the visible bottom is. When the on-screen
// keyboard is open the bar steps aside instead of riding on top of the keyboard.
const vv = window.visualViewport;
function placeTabbar() {
  if (!vv) return;
  const hidden = Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop));
  const keyboard = hidden > 150;
  document.documentElement.style.setProperty('--below-visible', `${keyboard ? 0 : hidden}px`);
  document.documentElement.classList.toggle('keyboard-open', keyboard);
}
if (vv) { vv.addEventListener('resize', placeTabbar); vv.addEventListener('scroll', placeTabbar); placeTabbar(); }

// Each row of the phone's panels gets its icon, then its words.
for (const row of document.querySelectorAll('.sheet-row[data-icon]')) row.prepend(icon(ICONS[row.dataset.icon]));
for (const link of document.querySelectorAll('.nav-links a[data-icon]')) link.prepend(icon(ICONS[link.dataset.icon]));
drawSide();         // the side menu in this browser's copy of your order (side-nav.js); again after sign-in

let visit = 0;
// A thin line along the top while a screen loads (22 Nov): only if it takes a moment, so a quick
// screen shows nothing; it runs ahead, then fills and fades when the screen is in.
const bar = document.body.appendChild(Object.assign(document.createElement('div'), { className: 'top-progress', ariaHidden: 'true' }));
let barTimer = null;
function progress(on) {
  clearTimeout(barTimer);
  if (on) { bar.className = 'top-progress'; barTimer = setTimeout(() => { bar.className = 'top-progress on'; }, 180); return; }
  if (bar.classList.contains('on')) { bar.className = 'top-progress on done'; barTimer = setTimeout(() => { bar.className = 'top-progress'; }, 450); }
}

// The tab bar's highlight glides to the tab you are on (and follows a swipe).
const glow = (() => {
  const tabbar = document.querySelector('.tabbar');
  if (!tabbar) return { place() {}, follow() {} };
  const el = tabbar.appendChild(Object.assign(document.createElement('span'), { className: 'tab-glow', ariaHidden: 'true' }));
  const tabs = () => [...tabbar.querySelectorAll('a')];
  const at = (i) => { const t = tabs()[i]; return t ? { x: t.offsetLeft, w: t.offsetWidth } : null; };
  const set = (x, w, instant) => { el.style.transition = instant ? 'none' : ''; el.style.width = `${w}px`; el.style.transform = `translateX(${x}px)`; };
  return {
    place() {
      const i = tabs().findIndex((a) => a.getAttribute('aria-current') === 'page');
      el.hidden = i < 0;
      const p = at(i); if (p) set(p.x, p.w);
    },
    follow(i, frac) {                     // frac: -1..1 of the way to the next tab, as the finger moves
      const p = at(i), q = at(i + Math.sign(frac));
      if (!p || !q || !frac) return;
      set(p.x + (q.x - p.x) * Math.abs(frac), p.w, true);
    },
  };
})();
window.addEventListener('resize', () => glow.place());

// The menus light up the screen you are on.
function lightTabs(name) {
  for (const a of document.querySelectorAll('.nav-links a, .tabbar a, .sheet a, .topbar-bell')) {
    const on = a.dataset.view === name || (a.closest('.tabbar') && (a.dataset.also || '').split(' ').includes(name));
    if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
  const tabLit = [...document.querySelectorAll('.tabbar a')].some((a) => a.getAttribute('aria-current') === 'page');
  const inPanel = [...document.querySelectorAll('#acct-sheet .sheet-row[data-view]')].some((r) => r.dataset.view === name && !r.hidden);
  if (!tabLit && inPanel) acctBtn.setAttribute('aria-current', 'page'); else acctBtn.removeAttribute('aria-current');
  glow.place();
}

// Where each screen was scrolled to (3 Dec: "keep you where you need to be"): a new screen starts at its top,
// and Back (the arrow, the phone's swipe, the browser's) returns to the place you left. Chats keep their own rule:
// they open at the newest message.
const placeOf = new Map();
let wentBack = false, shownHash = location.hash, stepAt = 0;
document.addEventListener('click', (e) => { if (e.target.closest?.('.topbar-back, .subpage-back')) wentBack = true; }, true);
window.addEventListener('scroll', () => { if (!document.documentElement.classList.contains('dialog-open')) placeOf.set(shownHash, window.scrollY); }, { passive: true });

async function route() {
  // Back: the browser's or the phone's (an earlier step in the history: each step is stamped with when it was
  // made, since a hash link and Back look alike to the page), or the screen's own back arrow
  let step = history.state && history.state.logosStep;
  if (!step) { step = Date.now(); try { history.replaceState({ ...(history.state || {}), logosStep: step }, ''); } catch (e) { /* no history */ } }
  const back = wentBack || (stepAt > 0 && step < stepAt); wentBack = false; stepAt = step;
  shownHash = location.hash;
  // The second chat beside a chat is gone (13 Dec): an old link's ?beside=… is dropped and the first chat opens.
  if (/[?&]beside=/.test(location.hash)) {
    const [p, qs] = location.hash.split('?'), q = new URLSearchParams(qs); q.delete('beside');
    history.replaceState(history.state, '', `${location.pathname}${location.search}${p}${q.toString() ? `?${q}` : ''}`);
    shownHash = location.hash;
  }
  rail.sync(location.hash);              // the chats column (13 Dec): kept across chats, outside the view below
  // Updates now lives in Settings (ST1); old links still work.
  if (location.hash.startsWith('#/updates')) { history.replaceState(null, '', '#/settings/updates'); }
  // Settings › Households is part of the Household page (10 Dec); old links still work.
  if (/^#\/settings\/households(\/|$)/.test(location.hash)) history.replaceState(history.state, '', '#/people');
  // Home connectors are on each household's page; old links still work.
  if (/^#\/settings\/connectors(\/|\?|$)/.test(location.hash)) history.replaceState(history.state, '', '#/people/_connectors/household');
  // Skills left Settings for a screen of its own (5 Dec); old links still work.
  if (/^#\/settings\/skills(\/|$)/.test(location.hash)) history.replaceState(history.state, '', location.hash.replace('#/settings/skills', '#/skills'));
  // Settings › Home is called Layout (5 Dec); old links still work.
  if (/^#\/settings\/home(\/|\?|$)/.test(location.hash)) history.replaceState(history.state, '', location.hash.replace('#/settings/home', '#/settings/layout'));
  // Settings › Quick commands is no longer a page (7 Dec): its commands are in Routines › When you say. A command's own
  // page (#/settings/quick/<id>, /new) stays.
  if (/^#\/settings\/quick\/?(\?.*)?$/.test(location.hash)) history.replaceState(history.state, '', '#/agents?section=said');
  // Files is called Vault (4 Dec); old links still work. #/vault/<agent> is that agent's Vault (#/vault alone: yours).
  const vaultTo = vaultLink(location.hash);
  if (vaultTo) history.replaceState(history.state, '', vaultTo);
  // Routines is one page for every agent (7 Dec): an agent's old Routines page is that page, filtered to the agent.
  const oldRoutines = location.hash.match(/^#\/agents\/([^/?]+)(?:\/routines)?\/?(?:\?.*)?$/);
  if (oldRoutines) history.replaceState(history.state, '', `#/agents?agent=${oldRoutines[1]}`);
  // #/routines is the Routines page's own name (13 Dec); #/agents is what it has always been called.
  if (/^#\/routines(\/?\?|\/?$)/.test(location.hash)) history.replaceState(history.state, '', location.hash.replace('#/routines', '#/agents').replace('#/agents/', '#/agents'));
  const [, name = 'home', ...rest] = location.hash.split('?')[0].split('/');
  const mine = ++visit;
  // One chat to another with the chats column beside it (13 Dec: "when you click another thread it refreshes in a
  // really ugly way, it should only be the chat that changes"): the old chat stays as it is, where it is, until the
  // new one has its messages, then gives way to it: no blank screen, no fade, nothing else moves.
  const chatToChat = name === 'chat' && shownName === 'chat' && !!rest[0] && !slideNext && document.documentElement.classList.contains('rail-shown');
  shownName = name;
  dropSheet();
  tips.hide();
  leaveSubpage();                        // a sub-page's back arrow leaves the top bar with it
  if (cleanup) { cleanup(); cleanup = null; }
  // One agent's Activity or Settings is part of that agent, like its Chat: Agents is lit, not Routines (30 Nov).
  lightTabs(name === 'agents' && ['activity', 'settings', 'vault', 'files'].includes(rest[1]) ? 'chat' : name);
  // The top bar names the screen only when the tab bar does not: the tabs on the bar (each person's own choice
  // since F51; Notifications moved to the bell on 29 Nov) are already lit up at the bottom (21 Nov).
  const tabbed = ['home', 'chat', 'brain', 'agents', 'noticeboard', 'calendar'].includes(name);
  // Inside one agent (its chat, brain or about): on a phone its own bar replaces the Logos bar.
  // (A routine's builder is not: it has the top bar, with its title and Save, like any page under another.)
  // Nor are the rules it follows, a page under its settings (rules.js).
  const agentPage = name === 'agents' && !!rest[0] && rest[1] !== 'routines' && !(rest[1] === 'settings' && rest[2]);
  document.documentElement.classList.toggle('in-agent', (name === 'chat' && !!rest[0]) || name === 'brain' || agentPage);
  // The set-up's own pages take the whole screen: no top bar, menu or tab bar (onboarding.css). Its stops at the
  // Settings pages, and the way back when it was left, are the bar of setup-tour.js (drawn below).
  document.documentElement.classList.toggle('in-setup', name === 'setup');
  // The top bar's middle (21-23 Nov): Home's date, and on the other two tabs their name, centred,
  // between the logo and your initial. Inside an agent its own bar takes over.
  // Every other screen too (23 Nov: "Settings" sat further in, behind a divider, than the others).
  const inAgent = (name === 'chat' && !!rest[0]) || name === 'brain' || agentPage;
  // (the full weekday again: the pencil left the top bar, 23 Nov; the month short on a narrow phone)
  const centred = name === 'home' ? new Date().toLocaleDateString([], { weekday: 'long', day: 'numeric', month: innerWidth < 390 ? 'short' : 'long' })
    : name === 'chat' && !rest[0] ? 'Agents' : name === 'noticeboard' ? 'Notifications' : !inAgent && NAMES[name] ? NAMES[name] : null;
  document.getElementById('screen-name').textContent = centred !== null ? centred : tabbed ? '' : (NAMES[name] || '');
  if (name === 'email') document.getElementById('screen-name').append(Object.assign(document.createElement('span'), { className: 'beta-tag', textContent: 'Beta' }));
  document.documentElement.classList.toggle('on-home', name === 'home');
  document.documentElement.classList.toggle('title-centred', centred !== null);
  document.documentElement.classList.toggle('screen-tabbed', tabbed);
  document.title = NAMES[name] ? `${NAMES[name]} · Logos` : 'Logos';
  if (!views[name] && !LATER[name]) return soon(name);
  // Each visit draws into its own box. A screen that is still loading when the person moves
  // on finishes into a box that is no longer on the page, instead of over the new screen.
  const box = document.createElement('div');
  box.className = name === 'chat' ? 'view-box view-fade' : 'view-box';   // chat screens fade in (smoother switching)
  if (slideNext) {
    // The old screen has just slid out. The new one stays hidden until it has drawn something, then
    // slides in (the box itself is display: contents, so the slide is on the main area).
    const dir = slideNext; slideNext = null;
    box.classList.remove('view-fade');
    root.classList.remove('slide-in-left', 'slide-in-right');
    root.style.transition = 'none'; root.style.transform = ''; root.style.willChange = ''; root.style.opacity = '0';
    const t0 = performance.now();
    const go = () => {
      if (!box.isConnected) return;
      if (!box.childElementCount && performance.now() - t0 < 400) { requestAnimationFrame(go); return; }
      root.style.opacity = '';
      root.classList.add(`slide-in-${dir}`);
      root.addEventListener('animationend', () => root.classList.remove(`slide-in-${dir}`), { once: true });
    };
    requestAnimationFrame(go);
  }
  let held = [];
  if (chatToChat && root.firstElementChild) {
    box.className = 'view-box';
    held = [...root.firstElementChild.children].map((el) => [el, el.getBoundingClientRect()]).filter(([, r]) => r.width && r.height).map(([el, r]) => {
      Object.assign(el.style, { position: 'fixed', left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px`, margin: '0', zIndex: '6', pointerEvents: 'none' });
      el.setAttribute('aria-hidden', 'true'); el.inert = true;
      return el;
    });
  }
  if (held.length) box.style.visibility = 'hidden';      // laid out and measured, but not seen through the old one
  root.replaceChildren(box, ...held);
  if (held.length) {
    const t0 = performance.now();
    const give = () => {
      const log = box.querySelector('.log');
      if (mine !== visit || (log && !log.querySelector(':scope > .loading')) || performance.now() - t0 > 1200) { held.forEach((el) => el.remove()); box.style.visibility = ''; return; }
      requestAnimationFrame(give);
    };
    requestAnimationFrame(give);
  }
  window.scrollTo(0, 0);                 // every screen starts at its top (Back puts it where it was, below)
  const was = back && name !== 'chat' ? placeOf.get(location.hash) || 0 : 0;
  progress(true);
  state.refresh = null;                  // a screen says here how to refresh itself (pull down); else it is drawn again
  if (!views[name]) {
    // Its first opening: its script comes first (the line along the top shows while it does).
    try { views[name] = await LATER[name](); } catch (e) {
      if (mine === visit) { progress(false); notLoaded(box); }
      return;
    }
    if (mine !== visit) return;
  }
  const done = await views[name](box, rest, state);
  if (mine === visit) progress(false);
  if (mine === visit && was > 0) {
    // Back: once the screen has drawn, to where it was; again a moment later, for what it loads after it draws
    const put = () => { if (mine === visit && Math.abs(window.scrollY - was) > 2 && window.scrollY < 4) window.scrollTo(0, was); };
    requestAnimationFrame(put); setTimeout(put, 350); setTimeout(put, 900);
  }
  if (mine === visit && !setupTour.busy()) tips.show(tips.keyFor(name, rest), () => mine === visit, state.me.matrix_id);    // F41: first visit only (not over the set-up walkthrough's bar)
  if (mine === visit) setupTour.draw();
  if (mine === visit) cleanup = done; else if (done) done();
  setTimeout(warmScreens, 1500);
}

// A screen's script could not be loaded: the server out of reach for a moment, or updated since this page loaded (its
// files are then the new version's, which do not fit the old: the page starts over on the new one, as after Reload).
async function notLoaded(box) {
  let now = '';
  try { now = ((await getJSON('/api/v2/me')).version || {}).commit || ''; } catch (e) { /* out of reach: say so below */ }
  if (now && loadedCommit && now !== loadedCommit && !wouldLose()) { updating = true; noteUpdate(false); reloadFor('update'); return; }
  box.replaceChildren(h('div', { class: 'empty' }, h('h1', {}, 'This screen did not load'),
    h('p', {}, 'Logos could not be reached just then.'),
    h('button', { type: 'button', class: 'btn', onclick: () => reloadFor('screen-retry') }, 'Try again')));
}

// Once the first screen is in, the other screens' scripts load quietly, one at a time while the phone is idle: the
// tabs on your bar first. Not on a connection set to save data (each then loads when opened).
let warmed = false;
function warmScreens() {
  if (warmed) return;
  warmed = true;
  if (navigator.connection && navigator.connection.saveData) return;
  const order = [...new Set([...phoneTabList, ...Object.keys(LATER)])].filter((n) => LATER[n] && !views[n]);
  const idle = (f) => (window.requestIdleCallback ? requestIdleCallback(f, { timeout: 2000 }) : setTimeout(f, 50));
  const next = () => {
    const name = order.shift();
    if (!name) return;
    if (views[name]) { next(); return; }
    LATER[name]().then((v) => { views[name] = views[name] || v; }).catch(() => {}).finally(() => idle(next));
  };
  idle(next);
}

const state = { me: null };
// Screens redraw their tables as data arrives; label the cells each time (used by the phone layout).
new MutationObserver(() => labelTables(root)).observe(root, { childList: true, subtree: true });


for (const b of document.querySelectorAll('.logout-btn')) b.addEventListener('click', async () => {
  // Chat stays connected on this device unless asked (4 Dec): your own phone should not need the chat password and
  // recovery key after every sign out. On a shared computer, tick the box (or Settings › Chats & devices › Disconnect).
  let dropChat = false;
  const how = getPref('signout_chat', 'ask');       // Settings › Chats & devices › When I sign out of Logos
  if (how === 'drop') dropChat = true;
  else if (how === 'ask' && mx.saved()) {
    const a = await ask({ title: 'Sign out of Logos?', yes: 'Sign out',
      text: 'Chat stays connected on this device, so signing back in will not need your chat password or recovery key. Settings › Chats & devices can stop this question.',
      check: 'Also disconnect chat on this device (do this on a shared computer)' });
    if (!a) return;
    dropChat = !!a.checked;
  }
  await wipeCache().catch(() => {});              // nothing of yours stays on a shared computer (23 Nov): the copies and their key
  try { localStorage.removeItem('logos-phone-tabs'); localStorage.removeItem(OPENS_COPY); localStorage.removeItem(AGENTS_COPY); } catch (e) { /* fine */ }
  if (dropChat) await mx.forget().catch(() => {}); else mx.rest();
  // The sign-in page asks for the fingerprint by itself on a device that has one; not straight after signing out.
  appLock.skipAuto();
  await api('/auth/logout', { method: 'POST' }).catch(() => {});
  location.href = loginPath();
});

// F37: a tapped notification opens its chat; with notifications on, keep the service worker current.
push.listen();
// The worker also keeps a copy of the app, so it opens and says why when the server is out of reach
// (sw.js), so it runs for everyone, with or without notifications.
if ('serviceWorker' in navigator && window.isSecureContext) push.worker().catch(() => {});

// A page that opens on a chat: the chat library loads meanwhile (mx.js warm), and the chat starts as soon as it is known
// whose it is (below), not once the chat's screen has drawn.
const onChat = () => /^#\/chat(\/|\?|$)/.test(location.hash) || (/^#?\/?$/.test(location.hash) && startsOnChat());
if (onChat()) mx.warm();
// Out of reach on opening (reach.js shows why): asked again until the server answers, each time for at most ME_MS (a
// request on a connection that died may never end), then the page starts over: what opened may be the kept copy of an
// older build. Not told by reach.onBack: that speaks only once its line has been up, and an app left to switch Tailscale
// on and come back to never heard, so the logo went on breathing until the app was closed. Started over for this a
// moment ago already: it goes on with the answer, so a slow connection does not start over for ever.
window.__logosUp = true;                         // the scripts are in: the page's own watch (app.html) ends
const ME_MS = 10000, ME_AGAIN_MS = 2000, STARTED_OVER = 'logos-started-over';
async function whoIsIt() {
  // For ms, or until the app comes back to the screen or online: what was asked before then may never be answered.
  const pause = (ms) => new Promise((ok) => {
    const go = () => { clearTimeout(t); document.removeEventListener('visibilitychange', seen); window.removeEventListener('online', go); ok(); };
    const seen = () => { if (document.visibilityState === 'visible') go(); };
    const t = setTimeout(go, ms);
    document.addEventListener('visibilitychange', seen); window.addEventListener('online', go);
  });
  for (let failed = false; ; failed = true) {
    try {
      const me = await Promise.race([getJSON('/api/v2/me'), pause(ME_MS).then(() => { throw Object.assign(new Error('slow'), { late: true }); })]);
      if (!failed) return me;
      let at = 0;
      try { at = Number(sessionStorage.getItem(STARTED_OVER)) || 0; sessionStorage.setItem(STARTED_OVER, String(Date.now())); } catch (e) { return me; }
      if (Date.now() - at < 120000) return me;
      reloadFor('back-online');
      return new Promise(() => {});
    } catch (e) {
      if (e.status && e.status < 500) throw e;
      if (e.message === 'signed out') return new Promise(() => {});      // on its way to the sign-in page
      reach.lost();
      if (!e.late) await pause(ME_AGAIN_MS);
    }
  }
}
state.me = await whoIsIt();
// Back after being out of reach: draw the screen again with fresh data (a chat keeps itself current,
// and redrawing it would lose what is being typed).
// Nor is a screen with something typed in it drawn again (its words would be put back, but not the cursor).
reach.onBack(() => { badge(); if (!location.hash.startsWith('#/chat') && !wouldLose()) route(); });
await cacheOwner(state.me.username);             // this person's copies (cache.js), read before any screen draws
setViewer(state.me);
// After a password sign-in on a phone that can: "Use your fingerprint next time?", once (signin.js). Only when
// Logos has passkeys set up; loaded only then.
setTimeout(() => appLock.start(), 600);          // this device's lock, if it has one (after the first screen has asked for its own)
if (state.me.passkeys) setTimeout(() => import('./signin.js').then((m) => m.offerAfterPassword(state.me)).catch(() => {}), 1200);
// The Calendar's months (this one and those either side) quietly, once the first screen has had its turn, so it opens at once.
setTimeout(() => { if (!location.hash.startsWith('#/calendar')) warmCalendar(); }, 400);
mx.bind(state.me.matrix_id);
if (onChat() && mx.saved()) mx.get().catch(() => {});
// An installed web app reopened from the recents list keeps running the code it loaded days ago (23 Nov:
// a phone still had the old chat, without the fixes made since). So when the app comes back to the screen,
// and every ten minutes, it asks which Logos the server runs; if that is not the one it loaded, it starts
// over, unless something would be lost (typing, a photo waiting, a message not sent): then it waits.
// 30 Nov ("a refresh every so often"): a page you are looking at is not started over under you. Coming back to
// Logos after a minute or more away, it starts over quietly; while you are on it, a small bar offers Reload instead.
const loadedCommit = (state.me.version || {}).commit || '';
const AWAY_MS = 60000;
let updating = false, hiddenAt = 0, updateShown = false;
// 4 Dec ("when a user hits update ... always a What's new page"): every start over for a newer Logos first notes the
// version this device ran and the screen (whats-new.js noteUpdate); asked for (Reload, Update now) opens What's new
// after it, by itself only a small card offering it.
const noteUpdate = (manual) => whatsNew.noteUpdate({ user: state.me.username, from: loadedCommit, manual });
{
  const after = whatsNew.afterLoad({ user: state.me.username, commit: loadedCommit });
  if (after.open) { try { history.pushState(null, '', after.open); } catch (e) { location.hash = after.open; } }
  else if (after.toast) setTimeout(() => whatsNew.updatedToast(after.toast), 1500);
}
// In the page's message stack (notices.js), with Reload and Later (✕: not offered again until the next start).
const showUpdateBar = () => {
  if (updateShown) return;
  updateShown = true;
  notices.show('update', { tone: 'calm', cls: 'update-bar', text: [h('strong', {}, 'Logos has been updated.'), ' Reload to get the new version.'],
    actions: [{ label: 'Reload', onClick: () => { updating = true; noteUpdate(true); reloadFor('update-tap'); } }], dismiss: () => {}, dismissLabel: 'Later' });
};
// The chat is open in another window on this computer (mx.js: one window runs it): say so, with Use here, and where
// it is when that can be told ("in the Logos app", "in another browser tab"). Only on the chat's screens (2 Dec);
// elsewhere Home's Messages says it in a quiet line. Gone once this window has the chat back (it starts over then).
const showElsewhere = () => notices.show('elsewhere', { tone: 'calm', cls: 'update-bar elsewhere-bar',
  where: () => location.hash.startsWith('#/chat'),
  text: [h('strong', {}, `${mx.elsewhereWords()}.`), ' Logos runs the chat in one window at a time.'],
  actions: [{ label: 'Use here', onClick: (e) => { e.target.disabled = true; mx.useHere(); } }] });
window.addEventListener('logos:chat-elsewhere', showElsewhere);
window.addEventListener('logos:chat-holder', () => { if (notices.has('elsewhere')) showElsewhere(); });
if (mx.elsewhere()) showElsewhere();
// 2 Dec: "Logos has been updated" may also be done by itself (Settings › Notifications › On screen: update_reload
// "auto"): the page starts over as soon as nothing would be lost (util.js reloadWhenSafe), and says so meanwhile.
const upToDate = async (returning = false) => {
  if (updating || !loadedCommit || document.visibilityState !== 'visible') return;
  let now = '';
  try { now = ((await getJSON('/api/v2/me')).version || {}).commit || ''; } catch (e) { return; }
  if (!now || now === loadedCommit) return;
  if (returning && !wouldLose()) { updating = true; noteUpdate(false); reloadFor('update'); return; }
  if (getPref('update_reload', 'ask') === 'auto') {
    noteUpdate(false);
    if (reloadWhenSafe('update')) { updating = true; return; }
  }
  showUpdateBar();
};
// Settings › Updates' Update now (any admin with `updates`, household admins too): the update was asked for, so once the new version runs the
// page starts over on What's new, as after Reload.
window.addEventListener('logos:update-started', () => noteUpdate(true));
window.addEventListener('logos:update-finished', async () => {
  if (updating || !loadedCommit) return;
  let now = '';
  try { now = ((await getJSON('/api/v2/me')).version || {}).commit || ''; } catch (e) { return; }
  if (!now || now === loadedCommit) return;
  updating = true; noteUpdate(true); reloadWhenSafe('update-tap');
});
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') { hiddenAt = Date.now(); return; }
  upToDate(!!hiddenAt && Date.now() - hiddenAt >= AWAY_MS);
});
setInterval(() => upToDate(false), 10 * 60000);
// After a reload the page made by itself, say why once, so the request log shows which kind it was.
{ const why = reloadedBecause(); if (why) fetch(`/api/v2/me?reloaded=${why}`, { credentials: 'same-origin' }).catch(() => {}); }
// Phone alerts that Chrome quietly swapped out are signed up again (push.js heal).
const healPush = () => push.heal().catch(() => {});
setTimeout(healPush, 3000);
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') healPush(); });
adopt(state.me);
adoptPrefs(state.me);
notices.setCorner();                   // your corner for the page's messages, now that your choices are known
// What's new after an update (1 Dec): the first visit of the day after one, once (whats-new.js).
import('./whats-new.js').then((w) => w.start()).catch(() => {});
const shown = state.me.display_name || state.me.username;
if (isAdmin()) for (const el of document.querySelectorAll('.admin-only')) el.hidden = false;
// People: a household admin opens it too, for their own household (people_view, 4 Dec).
else if (can('people_view')) for (const el of document.querySelectorAll('.admin-only[data-view="people"]')) el.hidden = false;
// F51: your own bottom bar, now that your choice (and whether you manage Logos) is known; again when Settings changes it.
drawTabs(isAdmin());
rememberTabs(isAdmin());
rememberOpensOn(isAdmin());
window.addEventListener('logos:phone-tabs', () => { drawTabs(isAdmin()); badge(); lightTabs(location.hash.split('?')[0].split('/')[1] || 'home'); });
// The side menu (3 Dec): your order, the rest under More; again when Settings changes it.
drawSide();
rememberSide();
window.addEventListener('logos:side-nav', () => drawSide());
// Skills is in the menus for whoever has agents (5 Dec): asked once signed in; the menus follow if that changed.
getJSON('/api/v2/agents').then((d) => {
  const yes = !!((d && d.agents) || []).length;
  if (yes === hasAgents()) return;
  setHasAgents(yes);
  rememberTabs(isAdmin()); rememberSide();
  // Everything that draws a menu follows (the menus here, Settings › Layout's small previews).
  window.dispatchEvent(new CustomEvent('logos:phone-tabs'));
  window.dispatchEvent(new CustomEvent('logos:side-nav'));
}).catch(() => {});
for (const el of document.querySelectorAll('.sheet-who .who')) el.textContent = shown;
for (const el of document.querySelectorAll('.sheet-who .role')) el.textContent = roleWord();
for (const el of document.querySelectorAll('.avatar')) el.textContent = (shown || '?').trim().charAt(0).toUpperCase();
for (const b of [acctBtn, acctDesk]) { b.setAttribute('aria-label', `Your account (${shown})`); b.title = `Your account (${shown})`; }
// Keep the "waiting on you" count in the menu current on every screen.
// The bell's number: what waits on you plus what is new (notify.js).
// And the menu's dots (11 Dec): the screens where something of that waits, and Email when it has something for you.
// ``arrived`` (22 Dec): the person has just come to this screen (opened it, or came back to the page), so what leads
// here is read and its phone alerts go (notify.js visited). Never on the minute's count: a page left open on a
// desk is not a person looking.
const badge = (arrived = false) => import('./notify.js').then(async (n) => {
  const f = await n.feed().catch(() => null);
  if (f && arrived === true && document.visibilityState === 'visible') await n.visited(f, location.hash).catch(() => {});
  const [c, mail] = await Promise.all([f ? n.countNew(f) : null, n.emailNeeds().catch(() => false)]);
  if (c) setBadge(c);
  setDots([...((c && c.screens) || []), ...(mail ? ['email'] : [])]);
}).catch(() => {});
badge(true);
setInterval(() => badge(), 60000);
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') badge(true); });
// Something was dealt with (a calendar suggestion added or discarded, a request answered): the number goes down at once,
// not on the next minute's count (2 Dec: "getting rid of notifications is super important ... clearing that annoying
// number"). And on every change of screen, so coming back from where it was dealt with shows it gone.
window.addEventListener('logos:notify-changed', () => badge());
window.addEventListener('hashchange', () => badge(true));
// The logo cycles while any of your agents is working, in Element X or on a scheduled job too.
// Checked every 10 seconds while this page is on screen.
const activity = async () => {
  if (document.visibilityState !== 'visible') return;
  try {
    const { working: names, model_up: up, testing_until: testing } = await getJSON('/api/v2/activity');
    working('agents', names.length > 0);
    aiState(up, null, testing || null);
    if (names.length) for (const el of document.querySelectorAll('.logo')) el.title = `Working: ${names.join(', ')}`;
  } catch (e) { /* the dashboard restarting: try again next time */ }
};
activity();
setInterval(activity, 10000);
document.addEventListener('visibilitychange', activity);
// A phone that slept (timers paused) or lost its connection asks again as soon as it is back (1 Dec: the
// "AI computer off" line stayed after the computer was on again).
window.addEventListener('online', activity);
window.addEventListener('pageshow', (e) => { if (e.persisted) activity(); });
window.addEventListener('hashchange', route);
// A new person (prefs `onboarded` "todo": written when their invitation was accepted, dashboard_api.start_onboarding)
// lands on the set-up instead of Home, until it is finished or skipped. Only Home is replaced: a link to
// somewhere else (a notification, the way back from connecting something) opens what it names, with the set-up's bar.
if (getPref('onboarded', '') === 'todo' && !calendarApp() && /^(#\/?(home\/?)?)?$/.test(location.hash.split('?')[0])) {
  try { history.replaceState(history.state, '', '#/setup'); } catch (e) { /* Home, with the card */ }
}
// A menu item always opens the top of its section (4 Dec: People took the admin back to the last person he had
// opened). The 23 Nov memory (each section reopening its last sub-page) is gone: the menus, the phone's bottom bar
// and its sheet are plain links to the section's start. Back still steps through where you were.

// Phone (21 Nov; 22 Nov: smoother): swipe between Home and Agents, the first two tabs (only while Agents is the
// second tab: F51 lets each person choose, 30 Nov). Notifications
// were the third until they moved to the bell, top right (29 Nov). (Not on to the Calendar or Lists: there
// a swipe moves a month or a week, or across the board.)
// The screen follows the finger one to one (and only stretches a little past the first and last tab);
// let go past about a third of the width, or with a flick, and it carries on off the screen while the
// next slides in from the side you swiped towards; otherwise it springs back. The tab bar's highlight
// follows the finger. Settings › Animations › Off stops the movement; Agent
// movement is only about the agents' marks. Inside an agent the swipe right goes back to all agents (chat-mx), not caught here.
const SWIPE_TABS = ['#/home', '#/chat'];
// A floating agent on the Agents screen that can be grabbed (its CSS sets touch-action: none): a slide that begins on it moves the
// circle, so the page neither swipes to another tab nor pulls to refresh under it.
const onFloater = (t) => { const m = t.closest && t.closest('.void-field .agent-mark'); return !!m && getComputedStyle(m).touchAction === 'none'; };
function swipeTabs(el) {
  let s = null, leaving = false;
  const where = () => {
    const [, name = 'home', ...rest] = location.hash.split('?')[0].split('/');
    if (name === 'home') return 0;
    if (name === 'chat' && !rest[0]) return 1;
    return -1;
  };
  const here = () => (phoneTabList[1] === 'chat' ? where() : -1);
  const phone = () => window.matchMedia('(max-width: 599px)').matches;
  // Settings › Animations (22 Nov: kept apart from the agents' movement).
  const motion = () => (document.documentElement.dataset.anim === 'off' ? 'still' : 'full');
  const reset = (animate) => {
    el.style.transition = animate ? 'transform .38s cubic-bezier(.2, 1.3, .4, 1), opacity .3s ease' : 'none';
    el.style.transform = ''; el.style.opacity = '';
    glow.place();
  };
  el.addEventListener('touchstart', (e) => {
    s = null;
    if (onFloater(e.target)) return;                  // a slide on a floating agent is a throw (agents-void.js)
    if (leaving || !phone() || e.touches.length !== 1 || here() < 0 || document.querySelector('.sheet:not([hidden])')) return;
    if (e.target.closest('textarea, input, select, [contenteditable], .mx-chips, .table-box, .md-table, pre, .tabs, .home-widgets.editing, .widget-handle, .list-handle, .item-handle, .home-light, .home-lights-sec, .home-lists-row.pager')) return;
    const t = e.touches[0];
    s = { x: t.clientX, y: t.clientY, at: here(), dx: 0, lock: null, v: 0, t: e.timeStamp, lx: t.clientX, panes: e.target.closest('.void-panes') };
  }, { passive: true });
  el.addEventListener('touchmove', (e) => {
    if (!s || e.touches.length !== 1) return;
    const t = e.touches[0];
    const dx = t.clientX - s.x, dy = t.clientY - s.y;
    if (!s.lock) {                                   // decide once: across (a swipe) or down (a scroll)
      if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
      s.lock = Math.abs(dx) > Math.abs(dy) * 1.2 ? 'x' : 'y';
    }
    if (s.lock !== 'x') return;
    if (s.panes?.dataset.swiping) { s = null; return; }   // the Agents/Groups tabs' list takes this swipe (rooms-list.js); at its ends it is ours
    const dt = Math.max(1, e.timeStamp - s.t);
    s.v = 0.8 * ((t.clientX - s.lx) / dt) + 0.2 * s.v;  // px per ms, smoothed
    s.t = e.timeStamp; s.lx = t.clientX; s.dx = dx;
    if (motion() === 'still') return;
    const next = s.at + (dx < 0 ? 1 : -1);
    const edge = next < 0 || next >= SWIPE_TABS.length;
    const w = el.clientWidth || window.innerWidth;
    const x = edge ? dx * 0.25 : dx;                 // a little stretch where there is nothing further
    el.style.transition = 'none'; el.style.willChange = 'transform, opacity';
    el.style.transform = `translateX(${x}px)`;
    el.style.opacity = String(1 - Math.min(Math.abs(x) / (w * 1.6), 0.35));
    if (!edge) glow.follow(s.at, -Math.max(-1, Math.min(1, dx / w)));
  }, { passive: true });
  const end = () => {
    if (!s) return;
    const { dx, v, at, lock } = s; s = null;
    if (lock !== 'x') return;
    const w = el.clientWidth || window.innerWidth;
    const next = at + (dx < 0 ? 1 : -1);
    const far = Math.abs(dx) > w * 0.3, flick = Math.abs(v) > 0.45 && Math.abs(dx) > 30 && Math.sign(v) === Math.sign(dx);
    if (next < 0 || next >= SWIPE_TABS.length || !(far || flick)) { reset(motion() !== 'still'); return; }
    leaving = true;
    slideNext = dx < 0 ? 'right' : 'left';
    const go = () => { leaving = false; location.hash = SWIPE_TABS[next]; };
    if (motion() === 'still') { go(); return; }
    // Carry on the way the finger went, as fast as it was going (a flick is quicker), then the next slides in.
    const ms = Math.max(110, Math.min(220, (w - Math.abs(dx)) / Math.max(Math.abs(v), 1.2)));
    el.style.transition = `transform ${ms}ms cubic-bezier(.3, .7, .4, 1), opacity ${ms}ms ease-out`;
    el.style.transform = `translateX(${dx < 0 ? -w : w}px)`; el.style.opacity = '0';
    setTimeout(go, ms - 10);
  };
  el.addEventListener('touchend', end, { passive: true });
  el.addEventListener('touchcancel', () => { if (s) { s = null; reset(true); } }, { passive: true });
}
swipeTabs(root);

// Pull down to refresh (23 Nov). On a phone, Chrome's own pull-to-refresh reloads the whole app and draws
// its spinner from the very top of the screen, over the top bar; it is switched off in CSS and this replaces it:
// at the top of a screen, pulling down brings a round spinner out from *under* the top bar; let go past
// the line and it spins while that screen asks for fresh data (state.refresh, else the screen is drawn again),
// then tucks away. Not in a chat (pulling down there scrolls back through the messages), not while something
// is being arranged, typed or slid.
const pull = (() => {
  const dot = h('div', { class: 'ptr', 'aria-hidden': 'true' }, h('div', { class: 'ptr-dot' }, icon(ICONS.refresh)));
  document.body.append(dot);
  const TRIGGER = 56, HOLD = 48, MAX = 88;
  const phone = () => window.matchMedia('(max-width: 599px)').matches;
  let s = null, running = false, buzzed = false;
  const show = (px, spin = false, settle = false) => {
    dot.style.setProperty('--pull', `${px}px`);
    dot.style.setProperty('--turn', `${px * 4}deg`);
    dot.classList.toggle('on', px > 0 || spin);
    dot.classList.toggle('spinning', spin);
    dot.classList.toggle('settling', settle);
    // The screen moves down with the finger, so the spinner has its own gap under the top bar.
    root.style.transition = settle ? 'transform .26s cubic-bezier(.2, .9, .3, 1)' : 'none';
    root.style.transform = px > 0 ? `translateY(${px}px)` : '';
    if (!px && settle) setTimeout(() => { root.style.transition = ''; }, 300);
  };
  const skip = (t) => !phone() || running || onFloater(t) || window.scrollY > 0 || document.documentElement.classList.contains('in-agent') || document.documentElement.classList.contains('in-setup')
    || document.documentElement.classList.contains('in-conv') || document.querySelector('.sheet:not([hidden]), .ask-layer, .home-widgets.editing')
    || (t.closest && t.closest('textarea, input, select, [contenteditable], .topbar, .tabbar, .widget-handle, .list-handle, .item-handle, .home-light, .home-lights-sec, .table-box, pre, .mx-chips'));
  document.addEventListener('touchstart', (e) => {
    s = null;
    if (e.touches.length !== 1 || skip(e.target)) return;
    s = { x: e.touches[0].clientX, y: e.touches[0].clientY, lock: null, px: 0 };
    buzzed = false;
  }, { passive: true });
  document.addEventListener('touchmove', (e) => {
    if (!s || e.touches.length !== 1) return;
    const dx = e.touches[0].clientX - s.x, dy = e.touches[0].clientY - s.y;
    if (!s.lock) {
      if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
      s.lock = dy > 0 && dy > Math.abs(dx) * 1.2 && window.scrollY <= 0 ? 'down' : 'no';
    }
    if (s.lock !== 'down') return;
    s.px = Math.min(MAX, Math.max(0, dy) * 0.55);          // the finger moves further than the spinner (it resists)
    if (!buzzed && s.px >= TRIGGER) { buzzed = true; try { navigator.vibrate && navigator.vibrate(8); } catch (err) { /* fine */ } }
    if (buzzed && s.px < TRIGGER) buzzed = false;
    show(s.px);
  }, { passive: true });
  const end = async () => {
    if (!s) return;
    const { lock, px } = s; s = null;
    if (lock !== 'down') return;
    if (px < TRIGGER) { show(0, false, true); return; }
    running = true;
    show(HOLD, true, true);
    const started = Date.now();
    try { await (state.refresh ? state.refresh() : route()); } catch (err) { /* the screen shows its own trouble */ }
    await new Promise((r) => setTimeout(r, Math.max(0, 700 - (Date.now() - started))));   // long enough to be seen
    show(0, false, true);
    running = false;
  };
  document.addEventListener('touchend', end, { passive: true });
  document.addEventListener('touchcancel', () => { if (s) { s = null; show(0, false, true); } }, { passive: true });
  return { show };
})();
watchAnswers();                        // what Logos answers on a page: a coloured card, on every screen (answers.js)
// Opened with no page in the address (a browser's plain address, the installed app's launch): your own start page, set
// before the first route so nothing else is shown first (opens-on.js). Links, reloads and the set-up are left alone.
{
  const to = startAddress(isAdmin(), { calendar: calendarApp() });
  if (to) { try { history.replaceState(history.state, '', `${location.pathname}${location.search}${to}`); } catch (e) { /* stays on Home */ } }
}
route();
