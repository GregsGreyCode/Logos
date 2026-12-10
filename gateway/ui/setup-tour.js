// The set-up (9 Dec): one walk through what a person chooses for themselves, in one list of steps (STEPS, below).
// Two kinds of step, one after the other, counted together ("Step 4 of 12"):
//   - a page of its own, the whole screen (page: true; drawn by onboarding.js at #/setup/<id>): Welcome, connecting
//     this device to the chats, the agent as a file, and Done at the end;
//   - a stop at a real Settings page (#/settings/<id>), with a small bar that says where they are and takes them on.
//     Nothing is asked twice and nothing is a copy: the page saves each choice itself, as it always does.
// It began as two things made the same day (a full-screen first run, and this walk with its bar); 10 Dec they are one.
//
// - A new person gets it by itself (prefs onboarded "todo", written by the server when their account is first used;
//   app.js opens #/setup instead of Home). Nobody else is offered it.
// - Settings › Tips › "Set up again" starts it for anyone, from its first step. Run this way it writes nothing of
//   its own: only a row the person changes is saved, by that row.
// - Where someone is: for this tab in sessionStorage (the step, and the steps this person has); for a new person
//   also with their login (pref onboard_step), so another device, or the next day, resumes there.
// - Leaving Settings on the way does not end it: the bar stays, and "Back to this step" returns. A new person who
//   has left it (another tab, a link) gets "Set-up is not finished · Continue" in the same bar.
// - It ends at Done ("done"), or with Leave / Skip for now ("skipped"); both only recorded for a new person.
import { h, calendarApp } from './util.js';
import { getPref, setPref } from './prefs.js';

export const STEPS = [
  { id: 'welcome', page: true, name: 'Welcome' },
  { id: 'chats', page: true, name: 'Chats on this device' },
  { id: 'file', page: true, name: 'Your agent as a file' },
  { id: 'appearance', name: 'Appearance', say: 'How Logos looks' },
  { id: 'layout', name: 'Layout', say: 'Your menu and Home' },
  { id: 'notifications', name: 'Notifications', say: 'What alerts your phone' },
  { id: 'account', name: 'Your account', say: 'What your agent shows while it thinks' },
  { id: 'signin', name: 'Sign-in', say: 'Fingerprint, face and the app lock' },
  { id: 'email', name: 'Email', say: 'Your mailbox, if you want your agent to read it' },
  { id: 'spotify', name: 'Spotify', say: 'Music at the speaker, from your account' },
  { id: 'calendar', name: 'Calendar', say: 'When plans pile up' },
  { id: 'voice', name: 'Your voice', say: 'Your voice at the house speaker' },
  { id: 'speaker', name: 'Speaker', say: 'What the speaker may say aloud' },
  { id: 'done', page: true, name: 'You’re set' },
];
const KEY = 'logos_setup_tour';
let visible = () => true;       // settings.js says which Settings pages this person can open (use())
let bar = null, later = false;

export const use = (fn) => { visible = fn; };
// The Settings pages of the walk that this person has.
export const stops = () => STEPS.filter((s) => !s.page && visible(s.id)).map((s) => s.id);
export const hrefOf = (id) => ((STEPS.find((s) => s.id === id) || {}).page ? `#/setup/${id}` : `#/settings/${id}`);
// A new person, still on their first run: only then is anything about the walk written.
export const firstRun = () => getPref('onboarded', '') === 'todo';

function read() {
  try {
    const v = JSON.parse(sessionStorage.getItem(KEY) || 'null');
    return v && typeof v.at === 'string' && Array.isArray(v.ids) ? v : null;
  } catch (e) { return null; }
}
const keep = (v) => { try { if (v === null) sessionStorage.removeItem(KEY); else sessionStorage.setItem(KEY, JSON.stringify(v)); } catch (e) { /* private mode: the walk lasts the page */ } };
export const running = () => read() !== null;
// This run's steps, in order, and where it is: { steps: [{id, name, say, page}], i }.
export function where() {
  const st = read();
  if (!st) return null;
  const steps = st.ids.map((id) => STEPS.find((s) => s.id === id)).filter(Boolean);
  return steps.length ? { steps, i: Math.max(0, steps.findIndex((s) => s.id === st.at)) } : null;
}

// Start a run with these steps (onboarding.js works out which this person has), at one of them.
export function begin(ids, at) { keep({ ids, at: ids.includes(at) ? at : ids[0] }); }
// Now on this step (the screen is already there, or is being opened by the caller).
export function mark(id) {
  const st = read();
  if (!st || st.at === id) return;
  keep({ ...st, at: id });
  // Remembered with their login, for a new person. Done is not a place to resume: reaching it ends the first run.
  if (firstRun() && id !== 'done') setPref('onboard_step', id).catch(() => {});
}
export function go(id) { mark(id); location.hash = hrefOf(id); draw(); }
// The run is over: "done" at its last step, "skipped" when left. Only a new person's answer is kept.
export function end(how) {
  keep(null);
  if (firstRun()) setPref('onboarded', how === 'done' ? 'done' : 'skipped').catch(() => {});
  draw();
}

const inSetup = () => (location.hash || '').split('?')[0].startsWith('#/setup');
// A new person away from the set-up with no run in this tab: the bar offers the way back (until ✕, for this visit).
const unfinished = () => firstRun() && !running() && !inSetup() && !later && !calendarApp();
// While the bar is up the first-visit tips wait (app.js): they sit in the same corner.
export const busy = () => running() || unfinished();

export function draw() {
  const hash = (location.hash || '#/home').split('?')[0];
  const w = where();
  let parts = null;
  const btn = (label, cls, fn) => h('button', { type: 'button', class: `btn small ${cls}`, onclick: fn }, label);
  if (w && !inSetup()) {
    const { steps, i } = w, step = steps[i];
    const here = !step.page && hash.startsWith(`#/settings/${step.id}`);
    parts = [h('div', { class: 'tour-where' }, h('span', { class: 'tour-count' }, `Step ${i + 1} of ${steps.length}`), h('strong', { class: 'tour-name' }, step.name),
      step.say ? h('span', { class: 'when tour-say' }, step.say) : null),
    h('div', { class: 'tour-acts' },
      here ? (i > 0 ? btn('Back', 'quiet tour-back', () => go(steps[i - 1].id)) : null) : btn('Back to this step', 'quiet tour-return', () => go(step.id)),
      here && i < steps.length - 1 ? btn('Next', 'tour-next', () => go(steps[i + 1].id)) : null,
      h('button', { type: 'button', class: 'linkish small tour-leave', onclick: () => end('left') }, firstRun() ? 'Skip for now' : 'Leave'))];
  } else if (unfinished()) {
    parts = [h('div', { class: 'tour-where' }, h('strong', { class: 'tour-name' }, 'Set-up is not finished')),
      h('div', { class: 'tour-acts' }, btn('Continue', 'tour-continue', () => { location.hash = '#/setup'; }),
        h('button', { type: 'button', class: 'linkish small tour-later', 'aria-label': 'Later', title: 'Later', onclick: () => { later = true; draw(); } }, '✕'))];
  }
  if (!parts) { if (bar) { bar.remove(); bar = null; } document.body.classList.remove('touring'); return; }
  if (!bar) { bar = h('aside', { class: 'tour-bar', 'aria-label': 'Set-up' }); document.body.append(bar); }
  bar.replaceChildren(...parts.filter(Boolean));
  document.body.classList.add('touring');
}
window.addEventListener('hashchange', () => requestAnimationFrame(draw));
