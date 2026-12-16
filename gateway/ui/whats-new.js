// What's new (1 Dec: "every new version push should bring up an update pop-up when a user accesses Logos for
// the first time that morning"). The server (gateway/whats_new.py) knows, per person, the version they were last
// shown and whether today's look already happened; this page asks it on opening, on coming back to the screen and
// now and then while open (a deploy overnight, the app left open), and shows the sheet when it says so: in plain
// words, by day, "Got it" to mark it seen, "See everything" for Settings › What's new (a calendar of the last year).
// Never over something open (a pop-up, the account panel, first-visit tips), never while a text field has the focus:
// it waits for those to end. Settings › Notifications › Show what's new after updates turns it off.
//
// After an update (4 Dec: "when a user hits update in Logos they should always be provided with a What's new page"):
// before the page starts over for a newer Logos, app.js notes here (noteUpdate) the version this device ran, the screen
// it was on and whether the person asked for it (Reload on "Logos has been updated", Update now in Settings › Updates).
// On the next start (afterLoad), a version that changed opens Settings › What's new?since=<old> when they asked, with
// "New since your last update" at the top and Done back to that screen; when it happened by itself (coming back after
// a while, the reload-by-itself choice, the app opened again later) only a small "Logos was updated" card offers it.
// Kept per person on this device (localStorage), so each person on each device sees it once per update.
import { h, api, getJSON, dialog, loading, emptyState } from './util.js';
import { getPref, setPref } from './prefs.js';
import * as notices from './notices.js';
import { setRow, toggle, intro, group, blocks, block } from './setting.js';

const CHECK_EVERY = 15 * 60000;          // while the app stays open
const AT_MOST = 5 * 60000;               // coming back to the screen asks again after this long
const WAIT = 1500;                       // waiting for typing or another pop-up to end, checked this often

const zone = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { return ''; } };
const withZone = (path, more = {}) => {
  const q = new URLSearchParams({ ...(zone() ? { tz: zone() } : {}), ...more }).toString();
  return q ? `${path}?${q}` : path;
};

// ── after an update ──
const UPDATE_KEY = 'logos-update';                 // {user, from, route, manual, at}: the reload about to happen
const BACK_KEY = 'logos.whatsnew.back';            // where Done goes back to (this tab)
const VERSION_KEY = (user) => `logos-version:${user}`;   // the version this person last ran on this device
const KEEP_MS = 30 * 60000;                        // Update now: the new version may take a while to start
const SINCE = /^[0-9a-f]{7,40}$/;
const store = (k, v) => { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } };
const read = (k) => { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } };

// Just before the page starts over for a newer Logos (or Update now was tapped): what this device ran and where it was.
export function noteUpdate({ user, from, manual }) {
  if (!user || !from) return;
  const had = read(UPDATE_KEY);
  // A request already noted (Update now, then the reload) stays one; a later reload by itself does not undo it.
  const kept = !!(had && had.manual && had.user === user && had.from === from && Date.now() - had.at < KEEP_MS);
  store(UPDATE_KEY, { user, from, route: (kept ? had.route : location.hash) || '#/home', manual: manual || kept, at: Date.now() });
}

// Where What's new's Done (and the phone's back arrow) goes: the screen before the update, when it came from one.
export function returnRoute() {
  try { return sessionStorage.getItem(BACK_KEY) || ''; } catch (e) { return ''; }
}
export const sinceOf = (hash = location.hash) => {
  const v = new URLSearchParams(hash.split('?')[1] || '').get('since') || '';
  return SINCE.test(v) ? v : '';
};
export const pageFor = (from) => `#/settings/whatsnew?since=${encodeURIComponent(from)}`;
const rememberBack = (route) => { try { sessionStorage.setItem(BACK_KEY, route || '#/home'); } catch (e) { /* none */ } };

// On start, once the person and the running version are known: {open: hash} to show What's new now, {toast: old
// version} for the small card, or {}.
export function afterLoad({ user, commit }) {
  if (!user || !commit) return {};
  const rec = read(UPDATE_KEY);
  let last = '';
  try { last = localStorage.getItem(VERSION_KEY(user)) || ''; localStorage.setItem(VERSION_KEY(user), commit); } catch (e) { /* private mode */ }
  const mine = rec && rec.user === user && SINCE.test(rec.from || '') && Date.now() - (rec.at || 0) < KEEP_MS;
  if (mine && rec.from === commit && rec.manual) return {};            // Update now still running: kept for the reload after it
  store(UPDATE_KEY, null);
  if (mine && rec.from !== commit) {
    if (rec.manual) { rememberBack(rec.route); return { open: pageFor(rec.from) }; }
    return { toast: rec.from };
  }
  return last && SINCE.test(last) && last !== commit ? { toast: last } : {};
}

// "Logos was updated · See what's new": a small card in the page's message stack (notices.js), never in the way.
let toastTimer = null;
export function updatedToast(from) {
  clearTimeout(toastTimer);
  // On a phone at the bottom, above the tab bar and above a connection message (low, rank 1; 7 Dec).
  notices.show('updated', { tone: 'calm', low: true, rank: 1, cls: 'update-bar updated-note', text: [h('strong', {}, 'Logos was updated.')],
    actions: [{ label: "See what's new", cls: 'updated-see', onClick: () => {
      notices.hide('updated'); rememberBack(location.hash); location.hash = pageFor(from); } }],
    dismiss: () => clearTimeout(toastTimer), dismissLabel: 'Dismiss' });
  toastTimer = setTimeout(() => notices.hide('updated'), 30000);
}
const post = (path, body = {}) => api(withZone(path), { method: 'POST', body }).catch(() => null);

let pending = null, open = null, asked = 0, waiting = null;

// Typing (any focused text field), or something already open over the page.
export function busy() {
  const a = document.activeElement;
  if (a && a !== document.body && (a.isContentEditable || a.matches('textarea, select, input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]):not([type=range]):not([type=color])'))) return true;
  if (document.documentElement.classList.contains('dialog-open')) return true;
  if (document.documentElement.classList.contains('in-setup')) return true;      // the first-run setup (onboarding.js): after it
  return !!document.querySelector('.sheet:not([hidden]), .tip-card, .mx-view, [role="menu"]:not([hidden])');
}

// Details (4 Dec, for whoever manages Logos): under a plain line, a closed "Details" button opening the commits behind
// it as written, short id and title, each a link to the commit. Lines written for a whole day (the notes, the day's
// post) share one, under the last of them. The server sends `details` (one per line, or null) to the admin only.
let foldId = 0;
function detailsFold(d) {
  const id = `wn-det-${++foldId}`;
  const many = (d.covers || 1) > 1;
  const list = h('ul', { class: 'wn-commits', id, hidden: true },
    ...d.commits.map((c) => h('li', {},
      c.url ? h('a', { href: c.url, target: '_blank', rel: 'noopener noreferrer', class: 'wn-sha', 'aria-label': `Commit ${c.sha} on GitHub` }, h('code', {}, c.sha))
        : h('code', { class: 'wn-sha' }, c.sha),
      h('span', { class: 'wn-commit-title' }, c.title))));
  const btn = h('button', { type: 'button', class: 'wn-details', 'aria-expanded': 'false', 'aria-controls': id,
    'aria-label': many ? `Details of the ${d.covers} lines above` : 'Details',
    onclick: () => { list.hidden = !list.hidden; btn.setAttribute('aria-expanded', String(!list.hidden)); } },
  'Details', h('span', { class: 'wn-chev', 'aria-hidden': 'true' }, '›'));
  return h('div', { class: 'wn-fold' }, btn, list);
}

function lines(groups, more, { details = false, names = true } = {}) {
  return [
    ...groups.map((g) => h('section', { class: 'wn-day', 'aria-label': g.label },
      names ? h('h3', { class: 'wn-day-name' }, g.label) : '',
      h('ul', { class: 'wn-items' }, ...g.items.map((t, i) => {
        const d = details && Array.isArray(g.details) ? g.details[i] : null;
        return h('li', {}, t, d && (d.commits || []).length ? detailsFold(d) : '');
      })))),
    more ? h('p', { class: 'when wn-more' }, `and ${more} more`) : '',
  ];
}

// The sheet (a bottom sheet on a phone, a dialog in the middle of a desktop: util.js dialog()).
export function showSheet(data) {
  if (open) return open;
  notices.hide('updated');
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
    h('p', { class: 'when wn-lead' }, 'Logos was updated.'),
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
  if (location.hash.startsWith('#/settings/whatsnew')) return;        // already reading it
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

// ── the calendar (15 Dec: "a calendar a little like GitHub's heat map where you can click on a day") ──
// A year of weeks, one column each (Monday at the top), one square a day, darker the more changed that day. A day
// with changes is a button: it shows that day's lines under the calendar (and Details, for whoever manages Logos).
// Days are plain dates as the server counts them (the person's time zone), handled here as UTC so none shifts.
const DAY = 86400000;
const dateOf = (iso) => new Date(`${iso}T00:00:00Z`);
const isoOf = (date) => date.toISOString().slice(0, 10);
const fmt = (iso, opts) => dateOf(iso).toLocaleDateString(undefined, { timeZone: 'UTC', ...opts });
const LEVELS = 4;
// Busy days here run from a handful of changes to a hundred: the square root keeps the quiet ones apart.
export const levelOf = (count, most) => (count > 0 ? Math.max(1, Math.ceil(LEVELS * Math.sqrt(count / Math.max(most, 1)))) : 0);

function calendar({ first, today, weeks, counts, onPick }) {
  const most = Math.max(1, ...counts.values());
  const grid = h('div', { class: 'wn-grid' });
  const wds = ['Mon', 'Wed', 'Fri'].map((name, i) => h('span', { class: 'wn-wd', 'aria-hidden': 'true', style: `grid-row:${2 + i * 2}` }, name));
  grid.append(...wds);
  const cells = new Map();
  const placed = [];                                // [node, week]: every square and month name, to show the weeks in view
  const start = dateOf(first).getTime();
  for (let w = 0; w < weeks; w++) {
    for (let d = 0; d < 7; d++) {
      const iso = isoOf(new Date(start + (w * 7 + d) * DAY));
      if (iso > today) break;
      if (iso.endsWith('-01')) placed.push([h('span', { class: 'wn-month', 'aria-hidden': 'true' }, fmt(iso, { month: 'short' })), w]);
      const n = counts.get(iso) || 0;
      const cell = n ? h('button', { type: 'button', class: 'wn-cell', 'data-level': String(levelOf(n, most)), 'data-day': iso, tabindex: '-1',
        'aria-pressed': 'false', title: `${fmt(iso, { weekday: 'short', day: 'numeric', month: 'short' })}: ${n} change${n === 1 ? '' : 's'}`,
        'aria-label': `${fmt(iso, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}: ${n} change${n === 1 ? '' : 's'}`,
        onclick: () => onPick(iso) })
        : h('span', { class: 'wn-cell', 'data-level': '0', 'aria-hidden': 'true' });
      cell.style.gridRow = String(d + 2);
      cell.dataset.w = String(w);
      if (n) cells.set(iso, cell);
      placed.push([cell, w]);
    }
  }
  grid.append(...placed.map(([n]) => n));
  const days = [...cells.keys()];                   // oldest first
  // Never wider than the page, nothing to scroll sideways (15 Dec: "I don't want to scroll across it"): as many weeks
  // as fit at a size worth looking at (a finger's on a phone), the newest first, spread over the whole width; two
  // arrows turn to the weeks before and after when the year does not fit.
  let shown = weeks, end = weeks - 1;
  const turn = (by) => { end = Math.max(shown - 1, Math.min(weeks - 1, end + by * shown)); layout(); };
  const earlier = h('button', { type: 'button', class: 'btn quiet small wn-step wn-turn', 'aria-label': 'Earlier weeks', onclick: () => turn(-1) }, '‹');
  const later = h('button', { type: 'button', class: 'btn quiet small wn-step wn-turn', 'aria-label': 'Later weeks', onclick: () => turn(1) }, '›');
  const pager = h('div', { class: 'wn-steps wn-pager', hidden: true }, earlier, later);
  const legend = h('div', { class: 'wn-legend', 'aria-hidden': 'true' }, 'Less',
    ...[0, 1, 2, 3, 4].map((l) => h('span', { class: 'wn-cell', 'data-level': String(l) })), 'More');
  const node = h('div', { class: 'wn-cal', role: 'group', 'aria-label': 'Changes by day, the last year' }, grid, h('div', { class: 'wn-cal-foot' }, pager, legend));
  function layout() {
    const wide = node.clientWidth;
    const desk = window.matchMedia('(min-width: 871px)').matches;
    if (wide) {
      const gap = desk ? 3 : 4, least = desk ? 10 : 22;
      const names = wds[0].offsetWidth ? wds[0].offsetWidth + gap : 0;
      shown = Math.max(4, Math.min(weeks, Math.floor((wide - names + gap) / (least + gap))));
    }
    end = Math.max(shown - 1, Math.min(weeks - 1, end));
    const from = end - shown + 1;
    grid.style.setProperty('--weeks', String(shown));
    for (const [n, w] of placed) {
      const month = n.classList.contains('wn-month');
      const out = w < from || w > end || (month && end - w + 1 < (desk ? 3 : 1));     // a month's name needs the room to be read
      n.hidden = out;
      if (!out) n.style.gridColumn = month ? `${w - from + 2} / span ${Math.min(4, end - w + 1)}` : String(w - from + 2);
    }
    pager.hidden = shown >= weeks;
    earlier.disabled = from <= 0;
    later.disabled = end >= weeks - 1;
  }
  const reveal = (cell) => {                        // the weeks turn to the one a chosen day is in
    if (!cell || !cell.hidden) return;
    const w = Number(cell.dataset.w);
    end = w > end ? w : w + shown - 1;
    layout();
  };
  // One stop for the Tab key; the arrows go from one day with changes to the next.
  grid.addEventListener('keydown', (e) => {
    const at = days.indexOf(e.target.dataset && e.target.dataset.day);
    const to = { ArrowLeft: at - 1, ArrowUp: at - 1, ArrowRight: at + 1, ArrowDown: at + 1, Home: 0, End: days.length - 1 }[e.key];
    if (at < 0 || to === undefined) return;
    e.preventDefault();
    const next = cells.get(days[Math.max(0, Math.min(days.length - 1, to))]);
    for (const c of cells.values()) c.tabIndex = c === next ? 0 : -1;
    reveal(next);
    next.focus();
  });
  const select = (iso) => {
    const stop = cells.has(iso) ? iso : days[days.length - 1];
    for (const [day, c] of cells) { c.setAttribute('aria-pressed', String(day === iso)); c.tabIndex = day === stop ? 0 : -1; }
    reveal(cells.get(iso));
  };
  layout();
  if (window.ResizeObserver) new ResizeObserver(() => layout()).observe(node);
  return { node, days, select };
}

// The calendar and, under it, the chosen day: its name between two arrows (the day with changes before, and after),
// then its lines. A day's lines are asked for once (?day=), and kept while the page is open.
const FIRST = 10;
function history(d, { picked = null } = {}) {
  const counts = new Map((d.calendar || []).map((x) => [x.day, x.count]));
  const got = new Map((d.groups || []).map((g) => [g.day, g]));
  let now = '';
  const name = h('h2', { class: 'wn-day-title' });
  const sum = h('span', { class: 'when wn-day-sum' });
  const step = (by) => { const i = cal.days.indexOf(now) + by; if (now && cal.days[i]) pick(cal.days[i]); };
  const arrow = (by, label, sign) => h('button', { type: 'button', class: 'btn quiet small wn-step', 'aria-label': label, onclick: () => step(by) }, sign);
  const older = arrow(-1, 'The day with changes before this one', '‹'), newer = arrow(1, 'The day with changes after this one', '›');
  const out = h('div', { class: 'wn-body wn-day-lines' });
  const view = h('section', { class: 'wn-day-view', 'aria-live': 'polite', hidden: true }, h('div', { class: 'wn-day-head' }, name, sum, h('div', { class: 'wn-steps' }, older, newer)), out);
  const show = (iso, g) => {
    if (now !== iso) return;
    name.textContent = (g && g.label) || fmt(iso, { weekday: 'long', day: 'numeric', month: 'long' });
    if (!g) { out.replaceChildren(h('p', { class: 'when wn-small' }, 'Could not load this day. Try again in a moment.')); return; }
    // A busy day (thirty lines and more) opens on its first ones, the rest one tap away: what is under it stays near.
    const all = g.items.length;
    const first = all > FIRST + 3 ? { ...g, items: g.items.slice(0, FIRST), ...(g.details ? { details: g.details.slice(0, FIRST) } : {}) } : g;
    const rest = first === g ? '' : h('button', { type: 'button', class: 'btn quiet small wn-all-day',
      onclick: () => out.replaceChildren(...lines([g], 0, { details: true, names: false })) }, `Show all ${all}`);
    out.replaceChildren(...lines([first], 0, { details: true, names: false }), rest);
  };
  async function pick(iso) {
    now = iso;
    view.hidden = false;
    cal.select(iso);
    const i = cal.days.indexOf(iso);
    older.disabled = i <= 0;
    newer.disabled = i < 0 || i >= cal.days.length - 1;
    const n = counts.get(iso) || 0;
    sum.textContent = n ? `${n} change${n === 1 ? '' : 's'}` : '';
    if (got.has(iso)) { show(iso, got.get(iso)); return; }
    name.textContent = fmt(iso, { weekday: 'long', day: 'numeric', month: 'long' });
    out.replaceChildren(loading('rows', 3));
    let g = null;
    try { g = ((await getJSON(withZone('/api/v2/whats-new/history', { day: iso }))).groups || [])[0] || null; } catch (e) { g = null; }
    if (g) got.set(iso, g);
    show(iso, g);
  }
  const cal = calendar({ first: d.first, today: d.today, weeks: d.weeks || 53, counts, onPick: pick });
  const node = h('div', { class: 'wn-page wn-span st-content' }, cal.node, view);
  if (picked && counts.has(picked)) pick(picked); else cal.select('');
  return node;
}

// Settings › What's new: the last year as a calendar, a day's changes at a time, the same words, for everyone. One
// line at the top (3 Dec); the changes are content (.st-content), not settings, and come first: the calendar, then
// the day picked, short enough (a busy day opens on its first lines) that the switch and the tips under them stay
// near (15 Dec: "much more space friendly"; the switch was first while the page was 30 days long). It opens on the
// newest day with changes.
// After an update (#/settings/whatsnew?since=<the version before>): the calendar, no day chosen yet, then "New since
// your last update", highlighted, with "Small fixes and improvements" when nothing there is worth a line, and Done back
// to where the person was.
export function whatsNewPage(body, extra = null) {
  let alive = true;
  const since = sinceOf();
  const back = since ? returnRoute() : '';
  const top = () => (since ? null : intro({ title: "What's new", short: 'Pick a day to see what changed.' }));
  const done = () => { try { sessionStorage.removeItem(BACK_KEY); } catch (e) { /* none */ } location.hash = back || '#/home'; };
  const sw = showSwitch();
  // The tips and the set-up, once more (11 Dec: they had a page of their own, for two rows); not after an update.
  const more = !since && extra ? extra() : [];
  body.replaceChildren(blocks({ cls: 'wn-blocks' }, top(), loading('rows', 4), sw, ...more));
  getJSON(withZone('/api/v2/whats-new/history', since ? { since } : {})).then((d) => {
    if (!alive) return;
    const any = !!(d && d.first && d.today && (d.calendar || []).length);
    const fresh = (d && d.fresh) || [];
    const freshBlock = since ? h('div', { class: 'wn-fresh wn-span st-content' }, h('div', { class: 'wn-fresh-head' },
      h('h2', { class: 'wn-fresh-title' }, 'New since your last update'),
      back ? h('button', { type: 'button', class: 'btn small wn-done', 'aria-label': 'Done: back to where you were', onclick: done }, 'Done') : ''),
    fresh.length ? h('div', { class: 'wn-body' }, ...lines(fresh, 0, { details: true })) : h('p', { class: 'wn-small' }, 'Small fixes and improvements.')) : '';
    // Read: the morning sheet need not say it again (whats_new.py: this version is seen).
    if (since && d && d.commit) post('/api/v2/whats-new/seen', { commit: d.commit });
    // The calendar first, then what is new since the last update, then the switch (16 Dec: "put the new update pill
    // underneath the calendar and above After updates").
    body.replaceChildren(blocks({ cls: 'wn-blocks' }, top(),
      any ? history(d, { picked: since ? null : ((d.groups || [])[0] || {}).day })
        : since ? '' : block('', emptyState({ icon: 'update', heading: 'Nothing new lately', text: 'Changes to Logos show here after each update.' })),
      freshBlock, sw, ...more));
  }).catch(() => {
    if (alive) body.replaceChildren(blocks(...more, emptyState({ icon: 'update', heading: 'Could not load what changed', text: 'Try again in a moment.' })));
  });
  return () => { alive = false; };
}

// Settings › Notifications (and the top of Settings › What's new): the pop-up after updates, on or off. A group of
// its own, under its heading.
export function showSwitch({ title = 'After updates' } = {}) {
  const note = h('p', { class: 'when appearance-note', role: 'status' });
  return group(title, { label: "What's new", cls: 'wn-switch', after: note },
    setRow({ title: "Show what's new after updates", short: 'Once a day, the first time you open Logos after an update.', labelFor: 'wn-on',
      control: toggle({ id: 'wn-on', label: "Show what's new after updates", checked: getPref('whats_new', 'on') !== 'off',
        onChange: async (on) => { note.textContent = (await setPref('whats_new', on ? 'on' : 'off'))
          ? 'Saved: it follows you to your other devices.' : 'Used here, but could not be saved just now.'; } }) }));
}
