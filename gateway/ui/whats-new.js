// What's new (Greg, 1 Dec: "every new version push should bring up an update pop-up when a user accesses Logos for
// the first time that morning"). The server (gateway/whats_new.py) knows, per person, the version they were last
// shown and whether today's look already happened; this page asks it on opening, on coming back to the screen and
// now and then while open (a deploy overnight, the app left open), and shows the sheet when it says so: in plain
// words, by day, "Got it" to mark it seen, "See everything" for Settings › What's new (the last 30 days).
// Never over something open (a pop-up, the account panel, first-visit tips), never while a text field has the focus:
// it waits for those to end. Settings › Notifications › Show what's new after updates turns it off.
import { h, api, getJSON, dialog, loading, emptyState } from './util.js';
import { getPref, setPref } from './prefs.js';
import { setRow, toggle, intro, group, blocks, block } from './setting.js';

const CHECK_EVERY = 15 * 60000;          // while the app stays open
const AT_MOST = 5 * 60000;               // coming back to the screen asks again after this long
const WAIT = 1500;                       // waiting for typing or another pop-up to end, checked this often

const zone = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { return ''; } };
const withZone = (path) => (zone() ? `${path}?tz=${encodeURIComponent(zone())}` : path);
const post = (path, body = {}) => api(withZone(path), { method: 'POST', body }).catch(() => null);

let pending = null, open = null, asked = 0, waiting = null;

// Typing (any focused text field), or something already open over the page.
export function busy() {
  const a = document.activeElement;
  if (a && a !== document.body && (a.isContentEditable || a.matches('textarea, select, input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]):not([type=range]):not([type=color])'))) return true;
  if (document.documentElement.classList.contains('dialog-open')) return true;
  return !!document.querySelector('.sheet:not([hidden]), .tip-card, .mx-view, [role="menu"]:not([hidden])');
}

function lines(groups, more) {
  return [
    ...groups.map((g) => h('section', { class: 'wn-day', 'aria-label': g.label },
      h('h3', { class: 'wn-day-name' }, g.label),
      h('ul', { class: 'wn-items' }, ...g.items.map((t) => h('li', {}, t))))),
    more ? h('p', { class: 'when wn-more' }, `and ${more} more`) : '',
  ];
}

// The sheet (a bottom sheet on a phone, a dialog in the middle of a desktop: util.js dialog()).
export function showSheet(data) {
  if (open) return open;
  post('/api/v2/whats-new/shown');
  let gone = false;
  const done = (then) => {
    if (gone) return;
    gone = true;
    post('/api/v2/whats-new/seen', { commit: data.commit || '' });
    if (then) location.hash = then;
  };
  const d = dialog({ label: "What's new in Logos", cls: 'wn-panel', onClose: () => { open = null; done(); } },
    h('h2', { class: 'wn-title' }, "What's new in Logos"),
    h('p', { class: 'when wn-lead' }, 'Logos was updated. Here is what changed.'),
    h('div', { class: 'wn-body' }, ...lines(data.groups || [], data.more || 0)),
    h('div', { class: 'row wn-actions' },
      h('button', { type: 'button', class: 'btn wn-ok', onclick: () => d.close() }, 'Got it'),
      h('button', { type: 'button', class: 'btn quiet wn-all', onclick: () => { done('#/settings/whatsnew'); d.close(); } }, 'See everything')));
  open = d;
  return d;
}

function whenFree() {
  clearTimeout(waiting);
  if (!pending) return;
  if (busy() || document.visibilityState !== 'visible') { waiting = setTimeout(whenFree, WAIT); return; }
  const d = pending;
  pending = null;
  showSheet(d);
}

export async function check(force = false) {
  if (open || pending || document.visibilityState !== 'visible') return;
  if (!force && Date.now() - asked < AT_MOST) return;
  asked = Date.now();
  let d = null;
  try { d = await getJSON(withZone('/api/v2/whats-new')); } catch (e) { return; }
  if (!d || !d.show || !(d.groups || []).length) return;
  pending = d;
  whenFree();
}

// From app.js, once the person is known.
export function start() {
  setTimeout(() => check(true), 1200);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') check(); });
  setInterval(() => check(true), CHECK_EVERY);
}

// Settings › What's new: the last 30 days, the same words, for everyone. One line at the top (Greg, 3 Dec); the days'
// changes are content (.st-content), not settings; the switch is a row at the foot, as on every Settings page.
export function whatsNewPage(body) {
  let alive = true;
  const top = () => intro({ title: "What's new", short: 'What changed in Logos over the last 30 days.' });
  body.replaceChildren(blocks(top(), loading('rows', 4)));
  getJSON(withZone('/api/v2/whats-new/history')).then((d) => {
    if (!alive) return;
    const groups = (d && d.groups) || [];
    body.replaceChildren(blocks(top(),
      groups.length ? block('wn-body wn-page st-content', ...lines(groups, 0))
        : block('', emptyState({ icon: 'update', heading: 'Nothing new lately', text: 'Changes to Logos show here after each update.' })),
      showSwitch()));
  }).catch(() => {
    if (alive) body.replaceChildren(blocks(emptyState({ icon: 'update', heading: 'Could not load what changed', text: 'Try again in a moment.' })));
  });
  return () => { alive = false; };
}

// Settings › Notifications (and the foot of Settings › What's new): the pop-up after updates, on or off. A group of
// its own, under its heading.
export function showSwitch({ title = 'After updates' } = {}) {
  const note = h('p', { class: 'when appearance-note', role: 'status' });
  return group(title, { label: "What's new", cls: 'wn-switch', after: note },
    setRow({ title: "Show what's new after updates", short: 'Once a day, the first time you open Logos after an update.', labelFor: 'wn-on',
      control: toggle({ id: 'wn-on', label: "Show what's new after updates", checked: getPref('whats_new', 'on') !== 'off',
        onChange: async (on) => { note.textContent = (await setPref('whats_new', on ? 'on' : 'off'))
          ? 'Saved: it follows you to your other devices.' : 'Used here, but could not be saved just now.'; } }) }));
}
