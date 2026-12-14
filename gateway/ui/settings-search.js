// Settings search, every row deep (3 Dec: the search found pages, not the rows inside them, "That's not right").
// The rows come from settings-index.js, written from the pages themselves by tests/ui/checks/settings_index.mjs (which
// fails when a page has a row the index lacks), so pages drawn from answers (each agent's own page, the kinds of
// notification) are found without drawing them. A result is the row's title and its path ("Email › Calendar events from email");
// opening it opens that page scrolled to the row, briefly highlighted (reveal, called by each settings page).
// Matching: case and accents aside, every word of the search starts a word of the row (its title, short line, ⓘ
// explanation, section heading or page), or of a synonym.
import { ROWS } from './settings-index.js';

const FIND = 'logos.settings.find';

export const normal = (s) => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
  .replace(/[’']/g, '').replace(/[^a-z0-9]+/g, ' ').trim();

// A few words people use for what the pages call something else.
const SYNONYMS = {
  color: ['colour'], colour: ['color'], theme: ['look', 'mode'], dark: ['mode'], night: ['dark'], appearance: ['look'],
  alert: ['notification'], alerts: ['notifications'], notification: ['alert'], notifications: ['alerts'], push: ['alert', 'notification'],
  mail: ['email'], email: ['mail'], inbox: ['mailbox'], dnd: ['pause', 'quiet'], mute: ['pause', 'quiet'], quiet: ['pause'], silence: ['pause', 'quiet'],
  voice: ['speaker'], speaker: ['voice'], sound: ['speaker', 'voice'], wake: ['speaker'], ai: ['model'], llm: ['model'], memory: ['context', 'brain'],
  personality: ['soul'], soul: ['personality'], rename: ['name'], password: ['login', 'account'], logout: ['sign'], signout: ['sign'],
  phone: ['mobile'], mobile: ['phone'], update: ['updates'], upgrade: ['updates'], calendar: ['dates'], events: ['calendar', 'dates'],
  lights: ['quick'], family: ['household'], house: ['household'], restart: ['apply'], language: ['languages'],
};

const words = (text) => normal(text).split(' ').filter(Boolean);
const startsAny = (list, tok) => list.some((w) => w.startsWith(tok));

// The rows someone may see: the pages they have (`sections`: Settings' own list, {id, name, admin}; admin pages for
// whoever manages Logos), each agent's page once per agent they may change (`agents`: [{name, display_name}]), a
// row drawn at one width only (a phone's, a desktop's) at that width only, and a row for one admin capability (c: Logos
// health on Notifications) to whoever has it (`can`: capability -> bool; without it, whoever manages Logos), an admin
// page's rows the same way (7 Dec review: a household admin's Updates and Switches rows were left out). A row with
// "h" opens that address instead of its Settings page: Skills, a screen of its own since 5 Dec (its page stays listed
// in Settings for this).
export function entries({ sections = [], admin = false, can = null, agents = [], wide = true, rows = ROWS } = {}) {
  const out = [];
  const allowed = can || (() => admin);
  for (const r of rows) {
    const agent = r.p === 'agent';
    const page = agent ? { name: '' } : sections.find((s) => s.id === r.p);
    if (!page || (page.admin && !allowed(page.admin)) || (r.c && !allowed(r.c)) || (r.v === 'd' && !wide) || (r.v === 'p' && wide)) continue;
    for (const a of agent ? agents : [null]) {
      const name = a ? a.display_name || a.name : page.name;
      const fill = (s) => (a ? String(s || '').split('{agent}').join(name) : s || '');
      const href = a ? `#/agents/${encodeURIComponent(a.name)}/settings` : r.h || `#/settings/${r.p}`;
      const path = r.i ? [name] : [name, ...(r.u ? [fill(r.u)] : []), fill(r.t)];
      out.push({ title: r.i ? name : fill(r.t), path, href, intro: !!r.i, find: r.i ? '' : fill(r.t), under: r.u ? fill(r.u) : '',
        heading: fill(r.g), short: fill(r.s), more: fill(r.m), keep: fill(r.k) });
    }
  }
  return out;
}

// The rows that match, best first: a word in the title counts most, then the heading and page, the short line, ⓘ.
export function search(query, list, limit = 12) {
  const toks = words(query);
  if (!toks.length) return [];
  const scored = [];
  list.forEach((e, at) => {
    const fields = [[words(e.title), 8], [words([e.heading, e.under, ...e.path.slice(0, -1)].join(' ')), 4], [words(`${e.short} ${e.keep}`), 3], [words(e.more), 1]];
    let score = 0;
    for (const t of toks) {
      const alts = [t, ...(SYNONYMS[t] || [])];
      let best = 0;
      for (const [ws, weight] of fields) {
        const w = startsAny(ws, t) ? weight : alts.slice(1).some((x) => startsAny(ws, x)) ? weight / 2 : 0;
        if (w > best) best = w;
      }
      if (!best) return;
      score += best;
    }
    if (normal(e.title).startsWith(normal(query))) score += 4;          // the whole search starts the title
    if (e.intro) score += 1;                                             // a page itself, before its rows of the same words
    scored.push([score, at, e]);
  });
  return scored.sort((a, b) => b[0] - a[0] || a[1] - b[1]).slice(0, limit).map((x) => x[2]);
}

// Open a result: the page, then the row (reveal, once the page has drawn it).
export function open(entry) {
  try { sessionStorage.setItem(FIND, JSON.stringify({ href: entry.href, title: entry.find, under: entry.under, heading: entry.heading })); } catch (e) { /* the page alone */ }
  if (location.hash === entry.href) { reveal(document); return; }
  location.hash = entry.href;
}

const textOf = (row) => {
  const t = row.querySelector(':scope > .st-main .st-title');
  return normal(t ? t.textContent : '');
};

// Called by a settings page once it starts drawing: if a search result led here, wait for its row (pages fill in as
// their answers come), scroll it into the middle and highlight it for a moment.
export function reveal(root) {
  let want = null;
  try { want = JSON.parse(sessionStorage.getItem(FIND) || 'null'); } catch (e) { want = null; }
  if (!want || want.href !== location.hash) return;
  sessionStorage.removeItem(FIND);
  if (!want.title) return;
  const title = normal(want.title), under = normal(want.under);
  const end = Date.now() + 8000;
  const look = () => {
    const rows = [...root.querySelectorAll('.st-row')].filter((r) => !r.closest('.ask-layer, .st-panel, .set-index') && textOf(r) === title);
    // A line under another (a Home widget under its kind of notification): the one under that.
    const head = (r) => { let x = r.previousElementSibling; while (x && x.classList.contains('st-sub')) x = x.previousElementSibling; return x; };
    const row = (under && rows.find((r) => r.classList.contains('st-sub') && head(r) && textOf(head(r)) === under)) || rows[0];
    // A row behind a "More …" fold: open the fold first (13 Dec).
    const fold = row && row.closest('.st-fold-body');
    if (fold && fold.hidden && fold.previousElementSibling) fold.previousElementSibling.click();
    if (!row || !row.getClientRects().length) { if (Date.now() < end) setTimeout(look, 150); return; }
    row.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    row.classList.remove('st-found');
    void row.offsetWidth;                                                // the highlight again, if it was just shown
    row.classList.add('st-found');
    setTimeout(() => row.classList.remove('st-found'), 2600);
    const ctl = row.querySelector(':scope > .st-main .st-control input, :scope > .st-main .st-control select, :scope > .st-main .st-control button, :scope > .st-main .st-open');
    if (ctl) ctl.focus({ preventScroll: true });
  };
  setTimeout(look, 0);
}
