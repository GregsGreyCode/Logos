// The set-up walkthrough (9 Dec, the owner: "a button in the settings to go through the onboarding again … so that
// people can go through the choices"). Logos had first-visit tips (tips.js: what a screen does) and no walk through
// what a person chooses for themselves. This is that walk: the Settings pages that hold a person's own choices, one
// after another, each the real page (nothing is asked twice, nothing is a copy), with a small bar that says where
// they are and takes them on.
//
// - A new person (no tip seen yet, and never offered) is offered it once on Home: Start, or Not now. Either answer is
//   kept with their login (the "setup_tour" pref), so it is never offered again on any device.
// - Settings › Tips › "Set-up walkthrough" starts it again, for anyone, any time.
// - Where they are is kept for this tab only (sessionStorage): closing the tab leaves the walk; the choices already
//   made are saved as they were made, by the pages themselves.
// - Leaving Settings while on the walk does not end it: the bar stays, and "Back to step" returns.
import { h } from './util.js';
import { getPref, setPref } from './prefs.js';

// The pages, in the order a person meets them. One absent for this person (not theirs to see) is skipped.
export const STEPS = [
  { id: 'appearance', name: 'Appearance', say: 'How Logos looks' },
  { id: 'layout', name: 'Layout', say: 'Your menu and Home' },
  { id: 'notifications', name: 'Notifications', say: 'What alerts your phone' },
  { id: 'signin', name: 'Sign-in', say: 'Fingerprint, face and the app lock' },
  { id: 'email', name: 'Email', say: 'Your mailbox, if you want your agent to read it' },
  { id: 'calendar', name: 'Calendar', say: 'Your calendar' },
  { id: 'voice', name: 'Your voice', say: 'Your voice at the house speaker' },
  { id: 'speaker', name: 'Speaker', say: 'What the speaker may say aloud' },
];
const KEY = 'logos_setup_tour';
let pages = () => STEPS;        // settings.js gives the person's own (use())
let bar = null;

export const use = (fn) => { pages = fn; };
const at = () => { try { const v = sessionStorage.getItem(KEY); return v === null ? null : v; } catch (e) { return null; } };
const keep = (v) => { try { if (v === null) sessionStorage.removeItem(KEY); else sessionStorage.setItem(KEY, v); } catch (e) { /* private mode: the walk lasts the page */ } };
export const running = () => at() !== null;

function go(id) { keep(id); location.hash = `#/settings/${id}`; draw(); }
export function start() { const p = pages(); if (!p.length) return false; setPref('setup_tour', 'started').catch(() => {}); go(p[0].id); return true; }
function end(how) { keep(null); setPref('setup_tour', how).catch(() => {}); draw(); if (how === 'done') location.hash = '#/home'; }

// Offered once, to a new person only: someone who has seen a tip already knows their way round.
const offer = () => getPref('setup_tour', '') === '' && !(getPref('tips_seen', []) || []).length;
// While it is offered or under way the first-visit tips wait (app.js): they sit in the same corner.
const onHome = () => /^#?\/?(home)?$/.test((location.hash || '').replace(/^#/, '').replace(/^\//, '')) ;
export const busy = () => running() || (offer() && onHome());

export function draw() {
  const hash = location.hash || '#/home';
  const p = pages(), cur = at();
  let parts = null;
  if (cur !== null && p.length) {
    const i = Math.max(0, p.findIndex((s) => s.id === cur)), step = p[i];
    const here = hash.split('?')[0].startsWith(`#/settings/${step.id}`);
    const btn = (label, cls, fn, attrs = {}) => h('button', { type: 'button', class: `btn small ${cls}`, onclick: fn, ...attrs }, label);
    parts = [h('div', { class: 'tour-where' }, h('span', { class: 'tour-count' }, `Step ${i + 1} of ${p.length}`), h('strong', { class: 'tour-name' }, step.name),
      h('span', { class: 'when tour-say' }, step.say)),
    h('div', { class: 'tour-acts' },
      here ? (i > 0 ? btn('Back', 'quiet tour-back', () => go(p[i - 1].id)) : null) : btn('Back to this step', 'quiet tour-return', () => go(step.id)),
      here ? (i < p.length - 1 ? btn('Next', 'tour-next', () => go(p[i + 1].id)) : btn('Done', 'tour-done', () => end('done'))) : null,
      h('button', { type: 'button', class: 'linkish small tour-leave', onclick: () => end('left') }, 'Leave'))];
  } else if (onHome() && offer()) {
    parts = [h('div', { class: 'tour-where' }, h('strong', { class: 'tour-name' }, 'Set up Logos your way'), h('span', { class: 'when tour-say' }, `${p.length} short pages of your own choices`)),
      h('div', { class: 'tour-acts' }, h('button', { type: 'button', class: 'btn small tour-start', onclick: start }, 'Start'),
        h('button', { type: 'button', class: 'linkish small tour-later', onclick: () => end('later') }, 'Not now'))];
  }
  if (!parts) { if (bar) { bar.remove(); bar = null; } document.body.classList.remove('touring'); return; }
  if (!bar) { bar = h('aside', { class: 'tour-bar', 'aria-label': 'Set-up walkthrough' }); document.body.append(bar); }
  bar.replaceChildren(...parts.filter(Boolean));
  document.body.classList.add('touring');
}
window.addEventListener('hashchange', () => requestAnimationFrame(draw));
