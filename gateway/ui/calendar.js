// Calendar (a request, 27 Nov; a full app, 27 Nov): the household's calendars at a glance. A month and a
// list (2 Dec: Week and Day went; a day opens in a card over the month), each calendar in its own colour with a
// switch to hide it, today marked; tap a day for its events, an event for all of it. Only the calendars the signed-in person may read, read as Home reads them (one call per
// range shown, kept five minutes on this device). Adding, moving and cancelling go through the person's own agent,
// with its rights. With an editor key the changes go straight to the calendar service: their own, Household, Other and
// the household people's calendars, a series as a whole. Without such an
// agent, "Ask your agent" puts the words in its chat instead.
//   #/calendar                         this month
//   #/calendar/<month|list>/<YYYY-MM-DD>[/<event id>]
//   #/calendar/day/<YYYY-MM-DD>[/<event id>]    the month with that day's card open (Home links here); an old
//                                                #/calendar/week/... is the month
import { h, api, getJSON, none, loading, icon, ICONS, reveal, focusIfKeyboard, ask, dialog, formSheet, sheet } from './util.js';
import { group, setRow, choice, toggle, openRow, actionRow, tip } from './setting.js';
import { peek, keep, forget, forgetWhere } from './cache.js';
import { draftFor } from './home.js';
import { getPref, setPref } from './prefs.js';
import { installHint } from './calendar-app.js';
import { movableAdd } from './add-move.js';
import { energyMonth, energyKept, energyAround, forgetEnergy, formPart, energySettings, saveEnergy, RULE_WORDS, TAG_WORDS, TAGS, barRows, barAt, barShows, checkinRow } from './energy.js';

const MIN = 60000;
const VIEWS = [['month', 'Month'], ['list', 'List']];
// How far the list looks ahead from the day shown (2 Dec: a choice, kept with your login): 2 or 4 weeks, or
// 3 months; four weeks unless chosen.
const SPANS = { '2w': { days: 14, words: '2 weeks' }, '4w': { days: 28, words: '4 weeks' }, '3m': { months: 3, words: '3 months' } };
const SPAN_PREF = 'calendar_list';
const spanOf = (k) => (SPANS[k] ? k : '4w');
// The day n spans on from d: n whole months (the same date, or the month's last), else n times the days.
const spanOn = (d, k, n) => {
  const s = SPANS[spanOf(k)];
  if (!s.months) return add(d, n * s.days);
  const m = d.getMonth() + n * s.months, last = new Date(d.getFullYear(), m + 1, 0).getDate();
  return new Date(d.getFullYear(), m, Math.min(d.getDate(), last));
};
const HIDDEN_KEY = 'logos-cal-hidden';    // calendars switched off, on this device (before F53: moved to your login)
const VIEW_KEY = 'logos-cal-view';
const FALLBACK = ['#8b5cf6', '#0891b2', '#e11d48', '#ca8a04', '#64748b'];

// ── dates, always local: "2026-11-27" ──────────────────────────────────────────────────────────
const pad = (n) => String(n).padStart(2, '0');
export const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const parse = (s) => { const [y, m, d] = String(s).slice(0, 10).split('-').map(Number); return new Date(y, (m || 1) - 1, d || 1); };
const add = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const monday = (d) => add(d, -((d.getDay() + 6) % 7));
const validDay = (s) => /^\d{4}-\d{2}-\d{2}$/.test(s || '') && !Number.isNaN(parse(s).getTime());
const dayWords = (d, opts = { weekday: 'long', day: 'numeric', month: 'long' }) => d.toLocaleDateString([], opts);
const timeOf = (s) => String(s || '').slice(11, 16);

// The first and last day a view shows (both included); the list's as far as its span.
export function rangeOf(view, day, span = '4w') {
  const d = parse(day);
  if (view === 'month') {
    const first = new Date(d.getFullYear(), d.getMonth(), 1), last = new Date(d.getFullYear(), d.getMonth() + 1, 0);
    return [monday(first), add(monday(last), 6)];
  }
  return [d, add(spanOn(d, span, 1), -1)];
}
const urlOf = ([a, b]) => `/api/v2/calendar?start=${iso(a)}&end=${iso(b)}`;
// What is fetched is always whole months as the month view shows them (28 Nov: "takes a long time to open from day
// to month"): a list takes the months its days are in (two to four for three months), so switching views never waits. Home's Month widget asks for the same, so the two share what is kept.
const monthOf = (d) => new Date(d.getFullYear(), d.getMonth(), 1);
const monthsFor = (view, day, span) => {
  const b = rangeOf(view, day, span)[1];
  const out = [monthOf(parse(day))];
  if (view === 'list') while (out[out.length - 1] < monthOf(b)) { const m = out[out.length - 1]; out.push(new Date(m.getFullYear(), m.getMonth() + 1, 1)); }
  return out.map((m) => urlOf(rangeOf('month', iso(m))));
};
// Several months' answers as one: events once each (a repeating one once per start), busy times once each.
function merged(list) {
  if (list.length === 1) return list[0];
  const bad = list.find((d) => !d || d.error);
  if (bad) return bad;
  const seen = new Set(), key = (e) => `${e.id || e.title}|${e.start}`;
  const events = [], busy = [];
  for (const d of list) {
    for (const e of d.events || []) if (!seen.has(key(e))) { seen.add(key(e)); events.push(e); }
    for (const b of d.busy || []) { const k = `busy|${b.who}|${b.busy_from}`; if (!seen.has(k)) { seen.add(k); busy.push(b); } }
  }
  return { ...list[0], start: list[0].start, end: list[list.length - 1].end, events, busy };
}

// The days an event covers: an all-day one ends the day before its end; a timed one ending at midnight, the day before.
export function daysOf(e) {
  const start = parse(e.start);
  let end = e.end ? parse(e.end) : start;
  if (e.all_day && e.end) end = add(end, -1);
  else if (e.end && timeOf(e.end) === '00:00' && iso(end) > iso(start)) end = add(end, -1);
  if (end < start) end = start;
  const out = [];
  for (let d = start, i = 0; d <= end && i < 62; d = add(d, 1), i++) out.push(iso(d));
  return out;
}

// Whose calendar an event is in, said the same way wherever it shows (28 Nov: "it would be obvious because it
// says Calendar Sam"): "Your calendar", "Household", "Sam's calendar". Someone else's is never offered to change.
// The calendars a person may change from this screen: their own, Household and Other (yellow, 29 Nov).
const CHANGEABLE_KEYS = ['personal', 'household', 'other'];
// A person's further calendars of their own (3 Dec; the server says which: extra): each goes by its own name, never
// "<name>'s calendar", and asks no kind of plan (it counts in no energy budget).
const extraNames = new Map();
const noEnergy = (key) => NO_ENERGY.includes(key) || extraNames.has(key);
export function ownerOf(key, name) {
  if (extraNames.has(key)) return extraNames.get(key);
  if (key === 'personal') return 'Your calendar';
  if (key === 'household') return 'Household';
  if (key === 'other') return 'Other';
  if (key === 'birthdays') return 'Birthdays';
  if (key === 'anniversaries') return 'Anniversaries';
  const n = String(name || key || '').replace(/\s*\(.*\)\s*$/, '');
  return n ? `${n}'s calendar` : 'Calendar';
}

// Each calendar's colour: the one you picked for it (29 Nov: "people can make the calendar look however they
// want"; kept with your login, only your screen changes), else the person's own (or their agent's) colour,
// Household's, else one of a few spare ones.
const COLOURS = 'calendar_colours';
const HEX = /^#[0-9a-f]{6}$/i;
const picked = () => { const v = getPref(COLOURS, {}); return v && typeof v === 'object' ? v : {}; };
function paletteFor(d, me) {
  const out = {}, own = picked();
  extraNames.clear();
  for (const c of d.calendars || []) if (c.extra) extraNames.set(c.key, c.name);
  (d.calendars || []).forEach((c, i) => {
    const cls = String(c.key === 'personal' ? me : c.key).replace(/[^a-z0-9_-]/gi, '');
    const mine = HEX.test(own[c.key] || '') ? own[c.key] : '';
    out[c.key] = { cls: mine || c.extra ? '' : cls, colour: mine || (c.extra && HEX.test(c.colour || '') ? c.colour : `var(--agent-${cls}, var(--${cls}, ${FALLBACK[i % FALLBACK.length]}))`),
      name: c.key === 'personal' ? 'Yours' : c.name, owner: ownerOf(c.key, c.name) };
  });
  return out;
}
// Home's dots (4 Dec: an event type showed grey in Coming up): the same colours as this screen, from
// the same list, so a colour you picked, an event type's own colour and any type added later are right there too.
// `listed` is what Home's calendar answers carry; without it (an older answer kept on the device) the calendar's class.
export function dotFor(listed, me, e, tag = 'span') {
  const key = e.calendar || '';
  const p = Array.isArray(listed) ? paletteFor({ calendars: listed }, me)[key] : null;
  const cls = String(key === 'personal' ? me || '' : key).replace(/[^a-z0-9_-]/gi, '');
  return h(tag, { class: `dot ${p ? p.cls : cls}`, style: p ? `background:${p.colour}` : null, 'aria-hidden': 'true' });
}
const palOf = (pal, e) => pal[e.calendar] || { cls: '', colour: 'var(--muted)', name: e.who || e.calendar, owner: ownerOf(e.calendar, e.who || e.calendar) };
// Desktop (a mouse, a window wide enough for names in the month): a click on a day opens it; on a phone a tap picks it.
const desktop = () => window.matchMedia('(pointer: fine) and (min-width: 600px)').matches;
const still = () => document.documentElement.dataset.anim === 'off';
// A new event's time: the next whole hour today, else 09:00; an hour long.
// The words of the event form (2 Dec): "Every year on the 10th of Dec", "30 mins before", "1 hour before".
const ordinal = (n) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th'}`;
const WEEKDAY = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const MONTH3 = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export function repeatWords(kind, day) {
  const [y, m, d] = String(day || '').split('-').map(Number);
  if (kind === 'daily') return 'Every day';
  if (kind === 'weekly') return d && m ? `Every week on ${WEEKDAY[new Date(Date.UTC(y, m - 1, d)).getUTCDay()]}` : 'Every week';
  if (kind === 'monthly') return d ? `Every month on the ${ordinal(d)}` : 'Every month';
  if (kind === 'yearly') return d && m ? `Every year on the ${ordinal(d)} of ${MONTH3[m - 1]}` : 'Every year';
  if (kind === 'custom') return 'Custom…';
  return "Don't repeat";
}
// "Every 3 months", "Every week": a repeating event's own words, with its "every so many" (4 Dec).
const UNIT = { daily: 'day', weekly: 'week', monthly: 'month', yearly: 'year' };
export function everyWords(rule, n) {
  if (!UNIT[rule]) return 'Yes';
  return n > 1 ? `Every ${n} ${UNIT[rule]}s` : `Every ${UNIT[rule]}`;
}
export function alertWords(min) {
  if (min === null || min === undefined) return 'No alert';
  if (min === 0) return 'At the start';
  if (min >= 60 && min % 60 === 0) return `${min / 60} hour${min === 60 ? '' : 's'} before`;
  return `${min} min${min === 1 ? '' : 's'} before`;
}
const ALERT_CHOICES = [10, 30, 60];
// A private event (an event of your own calendar, ticked "Private"): the others of the household see only that you are
// busy. A small lock beside its title for you; they get a "Busy" block from the server, never the event.
const LOCK = ['M7 11V8a5 5 0 0 1 10 0v3', 'M6 11h12v9H6z'];
const lockMark = (e) => (e && e.private ? h('span', { class: 'cal-ev-lock', 'aria-label': 'Private: ', title: 'Private' }, icon(LOCK)) : null);
const FORM_ICONS = {
  pin: ['M12 21s-6-5.3-6-10a6 6 0 1 1 12 0c0 4.7-6 10-6 10z', 'M12 9.5a1.5 1.5 0 1 1 0 3 1.5 1.5 0 0 1 0-3z'],
  repeat: ['M17 3l3 3-3 3', 'M4 12V10a4 4 0 0 1 4-4h12', 'M7 21l-3-3 3-3', 'M20 12v2a4 4 0 0 1-4 4H4'],
  note: ['M6 3h9l3 3v15H6z', 'M9 10h6', 'M9 14h6', 'M9 18h4'],
  arrow: ['M5 12h14', 'M13 6l6 6-6 6'],
};

// A new start time moves the end with it, keeping the event's length (2 Dec: 11:00 → 14:30 left the end at
// 12:00, so the event was saved ending the next day). The length is from the start before the change, an end at or
// before it counting as the next morning; no end, or one on a later day, is left as it is. "HH:MM" in and out.
export function endAfterNewStart(oldFrom, newFrom, to) {
  const m = (t) => { const x = /^(\d{2}):(\d{2})/.exec(t || ''); return x ? +x[1] * 60 + +x[2] : null; };
  const a = m(oldFrom), b = m(newFrom), c = m(to);
  if (b === null) return to;
  let len = a === null || c === null ? 60 : c - a;
  if (len <= 0) len += 1440;
  const e = (b + len) % 1440;
  return `${pad(Math.floor(e / 60))}:${pad(e % 60)}`;
}

// The last day once the first day moves: as many days after it as before; the same day when there was no later one.
export function endDayAfterNewStart(oldStart, newStart, end) {
  if (!validDay(newStart)) return end;
  const days = validDay(oldStart) && validDay(end) && end > oldStart ? Math.round((parse(end) - parse(oldStart)) / 864e5) : 0;
  return iso(add(parse(newStart), days));
}

function defaultTimes(onDay, today) {
  if (onDay !== today) return ['09:00', '10:00'];
  const h0 = Math.min(new Date().getHours() + 1, 23);
  return [`${pad(h0)}:00`, h0 === 23 ? '23:59' : `${pad(h0 + 1)}:00`];
}
const CLOSE_ICON = ['M6 6l12 12', 'M18 6L6 18'];

// Events of a range by day, with busy times (what some agents see of others) as "Busy", in time order.
function byDay(d, hidden) {
  const map = new Map();
  const nameKey = Object.fromEntries((d.calendars || []).map((c) => [c.name, c.key]));
  const all = [...(d.events || []).map((e) => ({ ...e })),
    ...(d.busy || []).map((b, i) => ({ id: `busy-${i}`, title: 'Busy', busy: true, start: b.busy_from, end: b.busy_until,
      calendar: nameKey[b.who] || b.who, who: b.who, read_only: true }))];
  for (const e of all) {
    if (hidden.has(e.calendar)) continue;
    for (const day of daysOf(e)) { if (!map.has(day)) map.set(day, []); map.get(day).push(e); }
  }
  for (const list of map.values()) list.sort((a, b) => (b.all_day ? 1 : 0) - (a.all_day ? 1 : 0) || String(a.start).localeCompare(String(b.start)) || String(a.title).localeCompare(String(b.title)));
  return map;
}

// The calendars switched off are kept with your login (F53: "calendar_hidden"), so they follow you between devices and
// the morning briefing skips them too. What this browser kept before is moved there once, then forgotten here.
const HIDDEN = 'calendar_hidden';
const keyOk = (k) => typeof k === 'string' && /^[a-z0-9_-]{1,40}$/.test(k);
function loadHidden() {
  const saved = getPref(HIDDEN, null);
  if (Array.isArray(saved)) return new Set(saved.filter(keyOk));
  let old = [];
  try { old = JSON.parse(localStorage.getItem(HIDDEN_KEY) || '[]'); } catch (e) { /* none */ }
  old = Array.isArray(old) ? [...new Set(old.filter(keyOk))].slice(0, 40) : [];
  if (old.length) {
    setPref(HIDDEN, old).then((ok) => { if (ok) { try { localStorage.removeItem(HIDDEN_KEY); } catch (e) { /* private window */ } } });
  }
  return new Set(old);
}
function saveHidden(set) { setPref(HIDDEN, [...set].filter(keyOk).slice(0, 40)); }

// "10:30–11:30", "All day", or for a timed event over several days "from 22:00".
function whenShort(e, day) {
  if (e.all_day) return 'All day';
  if (e.reminder) return timeOf(e.start);           // a reminder is a moment, not a span (2 Dec)
  const s = String(e.start).slice(0, 10), en = String(e.end || e.start).slice(0, 10);
  if (day && s !== day) return en === day ? `until ${timeOf(e.end)}` : 'All day';
  if (en !== s) return `from ${timeOf(e.start)}`;
  return e.end && timeOf(e.end) !== timeOf(e.start) ? `${timeOf(e.start)}–${timeOf(e.end)}` : timeOf(e.start);
}
function whenLong(e) {
  const s = parse(e.start), days = daysOf(e), last = parse(days[days.length - 1]);
  if (e.all_day) return days.length > 1 ? `${dayWords(s)} to ${dayWords(last)}, all day` : `${dayWords(s)}, all day`;
  if (days.length > 1) return `${dayWords(s)} ${timeOf(e.start)} to ${dayWords(parse(e.end))} ${timeOf(e.end)}`;
  return `${dayWords(s)}, ${whenShort(e)}`;
}
// The household's yearly days, each in its own calendar and changed as one (F53; 30 Nov: anniversaries are
// not birthdays): which calendar, its marker's field in an event, the year's field, and its words.
const YEARLY = {
  birthdays: { field: 'birthday', year: 'born', one: 'birthday', ask: 'Whose birthday', day: 'Birthday',
    noYear: 'Year of birth not known', empty: 'Say whose birthday it is.', said: (n) => `${n}'s birthday` },
  anniversaries: { field: 'anniversary', year: 'since', one: 'anniversary', ask: 'What anniversary', day: 'Date',
    noYear: 'Year not known', empty: 'Say what the anniversary is.', said: (n) => `“${n}”`, hint: "e.g. Mum and Dad's wedding" },
};
// The yearly kind an event is (its calendar's, when this service marked it), else null.
// Never counted in the energy budget, so no kind of plan asked or shown (2 Dec): Other, birthdays, anniversaries.
const NO_ENERGY = ['other', 'birthdays', 'anniversaries'];
const yearlyOf = (e) => { const y = e && YEARLY[e.calendar]; return y && e[y.field] ? y : null; };
// A birthday in a phone's month (5 Dec: "🎂" and a name of four words left the cake alone on its line): whether an
// event is one, and its title for a month's small cell: the first name only, then the cake ("Sam 🎂": 5 Dec); the whole name stays
// in the lists and where it is opened.
const isBirthday = (e) => yearlyOf(e) === YEARLY.birthdays;
// It comes as [the name, the cake]: the cake is kept apart so it always shows, after the name (5 Dec: on a phone
// with a wider emoji the cake went to a third line, which was cut).
const shortBirthday = (e) => { const n = String(e.birthday || '').trim(), t = String(e.title || '');
  const s = n ? t.replace(n, n.split(/\s+/)[0]) : t, m = s.match(/^🎂\s*(.+)$/u);
  return m ? [m[1], '🎂'] : [s, '']; };
// Its year: a birthday's "Born 6 December 1986" and "40 that day"; an anniversary's "Since 6 December 1986" and
// "40 years that day".
function bornOf(e) {
  const k = yearlyOf(e), y = k && Number(e[k.year]);
  if (!y) return null;
  const s = parse(e.start), age = s.getFullYear() - y, ann = k.one === 'anniversary';
  if (age < 0) return null;
  return { label: ann ? 'Since' : 'Born', ageLabel: ann ? 'Years' : 'Age',
           date: new Date(y, s.getMonth(), s.getDate()).toLocaleDateString([], { day: 'numeric', month: 'long', year: 'numeric' }),
           age: age === 0 ? (ann ? 'The first one' : 'Born that day') : ann ? `${age} year${age === 1 ? '' : 's'} that day` : `${age} that day` };
}
// Sharing an event (29 Nov): words anyone can read, and the same event as an .ics file a calendar app adds.
// The times are the reader's own local times, written "floating" so the event lands at that hour on the other phone.
function shareText(e) {
  return [e.title || '(no title)', whenLong(e), e.location ? `Where: ${e.location}` : '', e.notes ? `\n${e.notes}` : '']
    .filter(Boolean).join('\n');
}
function icsOf(e) {
  const esc = (t) => String(t || '').replace(/\\/g, '\\\\').replace(/\n/g, '\\n').replace(/([,;])/g, '\\$1');
  const d = (s) => String(s).slice(0, 10).replace(/-/g, '');
  const t = (s) => `${d(s)}T${timeOf(s).replace(':', '')}00`;
  const end = e.end || e.start;
  const when = e.all_day
    ? [`DTSTART;VALUE=DATE:${d(e.start)}`, `DTEND;VALUE=DATE:${e.end ? d(end) : d(iso(add(parse(e.start), 1)))}`]
    : [`DTSTART:${t(e.start)}`, `DTEND:${t(end)}`];
  const now = new Date().toISOString().replace(/[-:]/g, '').slice(0, 15) + 'Z';
  return ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Logos//Calendar//EN', 'METHOD:PUBLISH', 'BEGIN:VEVENT',
    `UID:${(e.id || '').split('/').pop().replace(/\.ics$/, '') || now}-shared`, `DTSTAMP:${now}`, ...when, `SUMMARY:${esc(e.title)}`,
    e.location ? `LOCATION:${esc(e.location)}` : '', e.notes ? `DESCRIPTION:${esc(e.notes)}` : '',
    'END:VEVENT', 'END:VCALENDAR'].filter(Boolean).join('\r\n') + '\r\n';
}
const icsName = (e) => `${(e.title || 'event').replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '').slice(0, 40) || 'event'}.ics`;
// The phone's share sheet with the words and the file; else (most desktops) the words copied and the file offered.
async function shareEvent(e, msg, row) {
  const text = shareText(e), file = new File([icsOf(e)], icsName(e), { type: 'text/calendar' });
  if (navigator.share) {
    const withFile = { title: e.title, text, files: [file] };
    try {
      await navigator.share(navigator.canShare && navigator.canShare(withFile) ? withFile : { title: e.title, text });
      return;
    } catch (err) { if (err && err.name === 'AbortError') return; }   // closed the sheet: nothing more to do
  }
  let copied = false;
  try { await navigator.clipboard.writeText(text); copied = true; } catch (err) { /* not allowed here */ }
  const url = URL.createObjectURL(file);
  row.querySelector('.cal-ics')?.remove();
  row.append(h('a', { class: 'btn quiet cal-ics', href: url, download: file.name }, 'Download .ics'));
  msg.textContent = copied ? 'The event is copied: paste it anywhere. Or download it for a calendar app.'
    : 'Download it for a calendar app.';
}
// A location that is a web address shows as a short link, never the whole address (as words only inside
// an event's own button, where a link cannot go: the event in full has it).
function placeOf(loc, plain = false) {
  if (!loc) return null;
  const url = String(loc).match(/https?:\/\/\S+/);
  if (!url) return h('span', {}, loc);
  const rest = String(loc).replace(url[0], '').replace(/[\s,·-]+$/, '').trim();
  const word = /maps|goo\.gl/.test(url[0]) ? 'Map' : 'Link';
  if (plain) return h('span', {}, rest || word);
  return h('span', {}, rest ? `${rest} · ` : '', h('a', { href: url[0], target: '_blank', rel: 'noopener' }, word));
}
// Directions and Share on an event (10 Dec): the icon before the word on a desktop, the icon alone on a phone
// (calendar.css hides the word from the eye only: it stays the button's name).
const act = (name, word) => [icon(ICONS[name]), h('span', { class: 'cal-act-word' }, word)];
// Where Directions take you: the place's words, without a web address in them (a map link has its own "Map").
// None when the location is only a web address.
export function directionsTo(loc) {
  return String(loc || '').replace(/https?:\/\/\S+/g, ' ').replace(/\s+/g, ' ').replace(/^[\s,·-]+|[\s,·-]+$/g, '').trim();
}
// The Directions link (an agent's request, 3 Dec): for an event with a time still to come, Google Maps opens set to
// "Arrive by" that time, so it says when to leave. Maps' documented link (api=1) has no time, so this is the form its
// own pages use: 6e1 is arrive by, 8j the time on the clock there, written as if it were UTC (seen to work on Maps'
// web pages, 4 Dec). All day, already started or no clock time: the plain documented link. None without a place.
export function directionsLink(e, now = new Date()) {
  const dest = directionsTo(e && e.location);
  if (!dest) return null;
  const plain = `https://www.google.com/maps/dir/?api=1&destination=${encodeURIComponent(dest)}`;
  const m = !e.all_day && String(e.start || '').match(/^(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)/);
  if (!m) return plain;
  const [y, mo, d, hh, mm] = m.slice(1).map(Number);
  if (new Date(y, mo - 1, d, hh, mm) <= now) return plain;
  return `https://www.google.com/maps/dir//${encodeURIComponent(dest)}/data=!4m5!4m4!2m3!6e1!7e2!8j${Date.UTC(y, mo - 1, d, hh, mm) / 1000}`;
}

// Each range asked for once at a time: what the screen shows and what it fetches ahead share one call.
const inflight = new Map();
function fetchRange(url) {
  if (!inflight.has(url)) {
    inflight.set(url, getJSON(url).then((d) => { if (d && !d.error) keep(url, d); return d; })
      .finally(() => inflight.delete(url)));
  }
  return inflight.get(url);
}

// A month small (Home's Month widget; beside the list): its days as links to that day (its card over the month), or to
// the list from it, dots for what is on, today and the picked day marked.
function miniMonth(d, map, pal, { today, picked = '', to = 'day' }) {
  const [a, b] = rangeOf('month', iso(d));
  const cells = [];
  for (let x = a; x <= b; x = add(x, 1)) {
    const key = iso(x), evs = map.get(key) || [];
    cells.push(h('a', { class: `cal-mini-day${x.getMonth() !== d.getMonth() ? ' other' : ''}${key === today ? ' today' : ''}${key === picked ? ' picked' : ''}`,
      href: `#/calendar/${to}/${key}`,
      'aria-label': `${dayWords(x)}: ${evs.length || 'nothing'}${evs.length ? ` event${evs.length > 1 ? 's' : ''}` : ' on'}`, 'aria-current': key === today ? 'date' : null },
    h('span', { class: 'cal-num' }, String(x.getDate())),
    h('span', { class: 'cal-dots', 'aria-hidden': 'true' }, evs.slice(0, 3).map((e) => h('span', { class: 'dot', style: `background:${(pal[e.calendar] || {}).colour || 'var(--muted)'}` })))));
  }
  const heads = Array.from({ length: 7 }, (_, i) => h('span', { class: 'cal-dow', 'aria-hidden': 'true' }, add(a, i).toLocaleDateString([], { weekday: 'narrow' })));
  return [h('a', { class: 'cal-mini-title', href: `#/calendar/month/${iso(d)}` }, d.toLocaleDateString([], { month: 'long', year: 'numeric' })),
    h('div', { class: 'cal-mini' }, heads, cells)];
}

// The months either side of one that this device has no fresh copy of, nearest first, a few at a time (the Calendar
// keeps six either side: 2 Dec, so paging and the month picker draw at once).
function aheadOf(d, span = 2) {
  const urls = [];
  for (let n = 0; n <= span; n++) for (const s of n ? [n, -n] : [0]) {
    const url = urlOf(rangeOf('month', iso(new Date(d.getFullYear(), d.getMonth() + s, 1))));
    const k = peek(url);
    if (!k || Date.now() - k.t >= 5 * MIN) urls.push(url);
  }
  const next = () => { const url = urls.shift(); if (url) fetchRange(url).catch(() => { /* asked again when shown */ }).then(next); };
  for (let i = 0; i < 3; i++) next();
}
// This month and the ones either side, fetched quietly soon after the app opens, so the Calendar opens at once.
export function warmCalendar() { aheadOf(new Date(), 1); }

export async function calendarView(root, rest, state) {
  let alive = true;
  const me = (state.me && state.me.username) || '';
  const today = iso(new Date());
  let [view, day, openId] = rest;
  // #/calendar/drafts (30 Nov: a calendar suggestion in Notifications opens straight on them): the usual
  // Calendar, with the drafts brought into view once they are in.
  let toDrafts = view === 'drafts';
  if (toDrafts) [view, day, openId] = [];
  // A day's address (Home's links, an old bookmark) is the month with that day's card open; an old week's, the month.
  let cardDay = view === 'day' && validDay(day) ? day : '';
  if (view === 'day' || view === 'week') view = 'month';
  let pickedView = null;
  try { pickedView = localStorage.getItem(VIEW_KEY); } catch (e) { /* none */ }
  if (!VIEWS.some(([k]) => k === view)) view = VIEWS.some(([k]) => k === pickedView) ? pickedView : 'month';
  if (!validDay(day)) day = today;
  openId = openId ? decodeURIComponent(openId) : '';
  let selected = day;                   // the day picked in the month (its card's, while one is open)
  let focusDay = '';                    // a day to give the focus to once the month is drawn (the arrow keys)
  let data = null, asked = 0;
  let energy = null;                    // F52: your load a week this month, when your energy budget is on
  const ym = (d) => iso(d).slice(0, 7);
  // The weeks' load for the month shown; drawn again when it comes. Off: nothing shows.
  async function loadEnergy(fresh = false) {
    const month = ym(parse(day));
    const d = await energyMonth(month, fresh);
    if (!alive || month !== ym(parse(day))) return;
    const next = d && d.on ? d : null;
    if (next && !people.length) energySettings().then((st) => { people = (st && st.members) || []; });
    if (JSON.stringify(next) !== JSON.stringify(energy)) { energy = next; draw(); }
  }
  let people = [];                      // who may go to a household event: its people
  const members = () => people;
  const weekOf = (key) => (energy ? (energy.weeks || []).find((w) => w.from <= key && key <= w.to) : null);
  // Days kept free (an event that says "rest"), striped: yours, whether or not the budget is on.
  const restDays = () => new Set((data && data.events || []).filter((e) => e.energy === 'rest' && e.calendar === 'personal').flatMap(daysOf));
  const hidden = loadHidden();

  // The period shown is the heading, and a button: it opens the date picker (28 Nov: one control fewer in the bar).
  // Its arrows sit on it, "‹ November 2026 ›", and say what they step by; Today is a button of its own (28 Nov:
  // "Today and the arrows don't make a lot of sense").
  const titleText = h('span', { class: 'cal-title-text', 'aria-live': 'polite' });
  const holdWidth = {};
  const prev = h('button', { type: 'button', class: 'btn quiet small cal-step', 'data-step': '-1' }, icon(['M15 6l-6 6 6 6']));
  const next = h('button', { type: 'button', class: 'btn quiet small cal-step', 'data-step': '1' }, icon(ICONS.chevron));
  const todayBtn = h('button', { type: 'button', class: 'btn quiet small cal-today' }, 'Today');
  // Go to a date: Logos's own picker, centred under the month's name and kept on the screen (30 Nov: the
  // browser's own one opened off to the left). The month view picks a month (a year at a time); the others a day.
  const titleBtn = h('button', { type: 'button', class: 'cal-title-btn', title: 'Go to a date', 'aria-haspopup': 'dialog', 'aria-expanded': 'false' },
    titleText);                         // no arrow after it (16 Dec: "it's obvious you can click on it to change the date")
  const jump = h('div', { class: 'cal-jump card', role: 'dialog', 'aria-label': 'Go to a date', hidden: true });
  const title = h('h2', { class: 'cal-title' }, titleBtn);   // (the picker goes on the body while open: the top bar
                                                              // it sits in on a phone would carry it along)
  let jumpAt = null;                    // { y, m, mode: 'months' | 'days' } while open
  const closeJump = (focusBack = false) => {
    if (!jumpAt) return;
    jumpAt = null; jump.hidden = true; jump.remove(); titleBtn.setAttribute('aria-expanded', 'false');
    document.removeEventListener('pointerdown', outside, true); window.removeEventListener('resize', placeJump);
    if (focusBack) titleBtn.focus({ preventScroll: true });
  };
  function outside(ev) { if (!jump.contains(ev.target) && !titleBtn.contains(ev.target)) closeJump(); }
  function placeJump() {
    if (!jumpAt) return;
    const r = titleBtn.getBoundingClientRect(), w = jump.offsetWidth, vw = document.documentElement.clientWidth;
    const left = Math.max(8, Math.min(vw - w - 8, r.left + r.width / 2 - w / 2));
    jump.style.left = `${Math.round(left)}px`; jump.style.top = `${Math.round(r.bottom + 6)}px`;
  }
  const goDay = (key) => { closeJump(true); if (validDay(key)) { day = key; selected = key; load(); } };
  function drawJump() {
    const { y, m, mode } = jumpAt, cur = parse(day);
    const step = (n) => h('button', { type: 'button', class: 'btn quiet small cal-step', 'aria-label': n < 0 ? (mode === 'months' ? 'Previous year' : 'Previous month') : (mode === 'months' ? 'Next year' : 'Next month'),
      onclick: () => { if (mode === 'months') jumpAt.y += n; else { const d = new Date(jumpAt.y, jumpAt.m + n, 1); jumpAt.y = d.getFullYear(); jumpAt.m = d.getMonth(); } drawJump(); } },
      icon(n < 0 ? ['M15 6l-6 6 6 6'] : ICONS.chevron));
    const head = mode === 'months' ? h('strong', { class: 'cal-jump-head' }, String(y))
      : h('button', { type: 'button', class: 'linkish cal-jump-head', title: 'Pick a month', onclick: () => { jumpAt.mode = 'months'; drawJump(); } },
        new Date(y, m, 1).toLocaleDateString([], { month: 'long', year: 'numeric' }));
    let body;
    if (mode === 'months') {
      body = h('div', { class: 'cal-jump-months' }, Array.from({ length: 12 }, (_, i) => h('button', { type: 'button',
        class: `cal-jump-cell${y === cur.getFullYear() && i === cur.getMonth() ? ' on' : ''}${y === new Date().getFullYear() && i === new Date().getMonth() ? ' now' : ''}`,
        onclick: () => {
          if (view === 'month') goDay(iso(new Date(y, i, Math.min(cur.getDate(), new Date(y, i + 1, 0).getDate()))));
          else { jumpAt.m = i; jumpAt.mode = 'days'; drawJump(); }
        } }, new Date(y, i, 1).toLocaleDateString([], { month: 'short' }))));
    } else {
      const first = new Date(y, m, 1), lead = (first.getDay() + 6) % 7, n = new Date(y, m + 1, 0).getDate();
      const heads = Array.from({ length: 7 }, (_, i) => h('span', { class: 'cal-dow', 'aria-hidden': 'true' }, add(add(first, -lead), i).toLocaleDateString([], { weekday: 'narrow' })));
      body = h('div', { class: 'cal-jump-days' }, heads, Array.from({ length: lead }, () => h('span')),
        Array.from({ length: n }, (_, i) => { const k = iso(new Date(y, m, i + 1));
          return h('button', { type: 'button', class: `cal-jump-cell${k === day ? ' on' : ''}${k === today ? ' now' : ''}`, 'aria-label': dayWords(parse(k)), onclick: () => goDay(k) }, String(i + 1)); }));
    }
    jump.replaceChildren(h('div', { class: 'cal-jump-bar' }, step(-1), head, step(1)), body,
      h('div', { class: 'cal-jump-foot' }, h('button', { type: 'button', class: 'btn quiet small', onclick: () => goDay(today) }, 'Today')));
    placeJump();
  }
  titleBtn.addEventListener('click', () => {
    if (jumpAt) { closeJump(); return; }
    const cur = parse(day);
    jumpAt = { y: cur.getFullYear(), m: cur.getMonth(), mode: view === 'month' ? 'months' : 'days' };
    document.body.append(jump); jump.hidden = false; titleBtn.setAttribute('aria-expanded', 'true');
    drawJump();
    document.addEventListener('pointerdown', outside, true); window.addEventListener('resize', placeJump);
    const on = jump.querySelector('.cal-jump-cell.on') || jump.querySelector('.cal-jump-cell');
    if (on) on.focus({ preventScroll: true });
  });
  jump.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeJump(true); } });
  const tabs = h('div', { class: 'tabs cal-views', role: 'tablist', 'aria-label': 'Show' },
    VIEWS.map(([k, label]) => h('button', { type: 'button', role: 'tab', 'data-view': k, 'aria-selected': String(k === view) }, label)));
  const addBtn = h('button', { type: 'button', class: 'btn small cal-add', 'aria-label': 'Add an event' }, icon(ICONS.plus), 'Add');
  // The list's span, beside its range (2 Dec): 2 weeks · 4 weeks · 3 months, kept with your login.
  let span = spanOf(getPref(SPAN_PREF, '4w'));
  const spanSel = h('div', { class: 'tabs cal-span', role: 'radiogroup', 'aria-label': 'How far ahead', hidden: true },
    Object.entries(SPANS).map(([k, s]) => h('button', { type: 'button', role: 'radio', 'data-span': k, 'aria-checked': String(k === span) }, s.words)));
  for (const b of spanSel.children) b.addEventListener('click', () => {
    if (b.dataset.span === span) return;
    span = b.dataset.span; setPref(SPAN_PREF, span); load();
  });
  const legend = h('div', { class: 'cal-legend', role: 'group', 'aria-label': 'Calendars shown' });
  // The calendars are one row that scrolls sideways at every width (3 Dec), faded at an edge with more beyond it.
  const fadeKey = () => {
    const more = legend.scrollWidth > legend.clientWidth + 1;
    legend.classList.toggle('more-left', more && legend.scrollLeft > 1);
    legend.classList.toggle('more-right', more && legend.scrollLeft + legend.clientWidth < legend.scrollWidth - 1);
  };
  legend.addEventListener('scroll', fadeKey, { passive: true });
  const body = h('div', { class: 'cal-body' }, loading('rows', 5));
  const note = h('p', { class: 'when cal-note', role: 'status' });
  const nav = h('div', { class: 'cal-nav' }, prev, title, next);
  // The calendar's own settings (9 Dec: "they really should be able to do it just from the calendar page itself"):
  // where the week's energy bar sits and the budget's main numbers, here; the rest a tap away.
  const setBtn = h('button', { type: 'button', class: 'icon-btn cal-set', 'aria-label': 'Calendar settings', title: 'Calendar settings', onclick: () => calSettings() }, icon(ICONS.gear));
  const tools = h('div', { class: 'cal-tools' }, todayBtn, tabs, setBtn, addBtn);
  const bar = h('div', { class: 'cal-bar' }, nav, tools);
  // One design at every width (3 Dec: "inconsistent looking on fold and mobile"): a header row with
  // ‹ December 2026 ›, the views and Add; under it the calendars, one row that scrolls sideways; then what is said and
  // the drafts; then the month or the list. Wider than a phone the header row is the title band (the side bar already
  // names the screen, so "Calendar" is there only for a screen reader); on a phone ‹ December 2026 › is in the top bar
  // and the row under it has the views and Add.
  // Event types (the gear) sits after the calendars, outside their sideways row (5 Dec): inside it, four names of
  // ordinary length pushed it past a phone's edge, under the fade, and nothing showed it was there.
  const typesBtn = h('button', { type: 'button', class: 'cal-chip cal-colours cal-types', title: 'Event types: add, edit, delete', 'aria-label': 'Event types: add, edit, delete',
    onclick: (ev) => colours(palNow, ev.currentTarget) }, icon(ICONS.pencil));   // a pencil (9 Dec): the one gear is the calendar's settings, which lead here too
  // On a phone the settings gear sits at the end of the calendars' row (Month · List keeps the whole row above).
  const setBtnPhone = h('button', { type: 'button', class: 'cal-chip cal-set-phone', 'aria-label': 'Calendar settings', title: 'Calendar settings', onclick: () => calSettings() }, icon(ICONS.gear));
  const keyRow = h('div', { class: 'cal-keyrow' }, legend, typesBtn, setBtnPhone);
  const keySize = new ResizeObserver(fadeKey);
  keySize.observe(legend);
  // Draft events (C6): what an agent found in a screenshot, a photo, a forwarded message or an email, to add or throw
  // away here. Above the calendar, only when there is something.
  const draftsBox = h('section', { class: 'cal-drafts', id: 'cal-drafts', 'aria-label': 'Drafts to add', tabindex: '-1', hidden: true });
  // What was added without asking (this week's, with Undo; the senders trusted to) is in Calendar settings, the gear
  // (16 Dec: two folded lines under the calendar were not needed there), kept here from the last look.
  let addedNow = { auto: [], trusted: [], after: 3 };
  const band = h('header', { class: 'page-band cal-band' }, h('h1', { class: 'visually-hidden' }, 'Calendar'));
  // Entered as the Calendar app (/calendar) in a browser: the offer to install it (calendar-app.js); else nothing.
  const page = h('div', { class: 'page calendar' }, band, bar, keyRow, note, installHint(), draftsBox, body);
  root.replaceChildren(page);
  // On a phone "‹ November 2026 ›" takes the top bar's middle, where "Calendar" was (29 Nov), so Month · Week ·
  // Day · List and the month itself move up a row. Back in the page's own bar on a wider screen, and when you leave.
  const phone = window.matchMedia('(max-width: 599px)');
  const placeNav = () => {
    const top = document.querySelector('.topbar'), bell = top && top.querySelector('.topbar-bell');
    const up = alive && phone.matches && !!top;
    document.documentElement.classList.toggle('cal-nav-up', up);
    if (up) { if (nav.parentElement !== top) top.insertBefore(nav, bell); } else if (phone.matches && nav.parentElement !== bar) bar.prepend(nav);
    if (phone.matches) {
      if (tools.parentElement !== bar) bar.append(tools);
      bar.hidden = false;
    } else {
      if (nav.parentElement !== band) band.append(nav);
      if (tools.parentElement !== band) band.append(tools);
      bar.hidden = true;
    }
  };
  const onPhone = () => { placeNav(); draw(); };
  phone.addEventListener('change', onPhone);
  placeNav();

  const range = () => rangeOf(view, day, span);
  const keepAddress = () => {
    const want = `#/calendar/${view}/${day}`;
    if (location.hash !== want) history.replaceState(null, '', want);
  };

  // What the arrows step by, for their labels: "Previous month", "Next 4 weeks", "Next 3 months".
  const unit = () => (view === 'list' ? SPANS[span].words : view);
  function drawTitle() {
    const [a, b] = range(), d = parse(day);
    const yr = (x) => (x.getFullYear() !== new Date().getFullYear() ? { year: 'numeric' } : {});
    // "November 2026", "30 Nov – 27 Dec", "2 Dec – 1 Mar 2027" (a year only when not this one): short enough for a
    // 320 px phone, three months too.
    const fromTo = () => (a.getMonth() === b.getMonth()
      ? `${a.getDate()}–${b.toLocaleDateString([], { day: 'numeric', month: 'short', ...yr(b) })}`
      : `${a.toLocaleDateString([], { day: 'numeric', month: 'short', ...yr(a) })} – ${b.toLocaleDateString([], { day: 'numeric', month: 'short', ...yr(b) })}`);
    titleText.textContent = view === 'month' ? d.toLocaleDateString([], { month: 'long', year: 'numeric' }) : fromTo();
    // The arrows stay where they are from month to month (30 Nov), hugging the name (3 Dec): the name keeps
    // the width of the year's longest month, centred in it.
    try {
      const f = getComputedStyle(titleText), c = (holdWidth.c ||= document.createElement('canvas').getContext('2d'));
      c.font = `${f.fontWeight} ${f.fontSize} ${f.fontFamily}`;
      // Every year alike (4 Dec): its digits as the font's widest digit, so a font whose digits differ in width
      // (CI's) does not move the arrows a few pixels from 2026 to 2027.
      const digit = [...'0123456789'].reduce((w, x) => (c.measureText(x).width > c.measureText(w).width ? x : w), '0');
      const widest = view === 'month' ? Math.max(...Array.from({ length: 12 }, (_, m) =>
        c.measureText(new Date(d.getFullYear(), m, 1).toLocaleDateString([], { month: 'long', year: 'numeric' })
          .replace(/\d/g, digit)).width)) : 0;
      titleText.style.minWidth = widest ? `${Math.ceil(widest) + 2}px` : '';
    } catch (e) { /* no canvas: as it is */ }
    for (const [btn, word] of [[prev, 'Previous'], [next, 'Next']]) { btn.setAttribute('aria-label', `${word} ${unit()}`); btn.title = `${word} ${unit()}`; }
    for (const t of tabs.children) t.setAttribute('aria-selected', String(t.dataset.view === view));
    spanSel.hidden = view !== 'list';
    for (const o of spanSel.children) o.setAttribute('aria-checked', String(o.dataset.span === span));
    // A month has today in it when it is today's month: not when today is only one of next month's first days at the
    // foot of the grid (on 1 December, November's grid ends on 6 December, and Today was hidden there).
    todayBtn.disabled = view === 'month' ? day.slice(0, 7) === today.slice(0, 7)
      : iso(range()[0]) <= today && today <= iso(range()[1]);
    todayBtn.title = todayBtn.disabled ? `This ${view === 'list' ? 'list' : view} has today in it` : 'Go to today';
  }

  let palNow = null;                             // the colours and names as last drawn (the event types pop-up reads them)
  function drawLegend(pal) {
    palNow = pal;
    const cals = (data && data.calendars) || [];
    legend.hidden = !cals.length;
    legend.replaceChildren(...cals.map((c) => {
      const p = pal[c.key];
      const b = h('button', { type: 'button', class: 'cal-chip', 'aria-pressed': String(!hidden.has(c.key)), style: `--cal:${p.colour}`,
        title: hidden.has(c.key) ? `Show ${p.name}` : `Hide ${p.name}` },
      h('span', { class: `dot ${p.cls}`, 'aria-hidden': 'true' }), p.name, c.busy_only ? h('span', { class: 'when' }, ' (busy times)') : null);
      b.addEventListener('click', () => {
        if (hidden.has(c.key)) hidden.delete(c.key); else hidden.add(c.key);
        saveHidden(hidden); draw();
      });
      return b;
    }));
    keyRow.hidden = legend.hidden;
    requestAnimationFrame(fadeKey);
  }

  // Event types (3 Dec: "a settings button that opens a pop-up: add a new event type, edit an event type,
  // delete an event type"). What she calls an event type is each chip here: a calendar. One you add has a name, a
  // colour and the people of your household who have access (they see it and change its events); only you rename
  // it, change who has access, or delete it, and deleting asks whether its events move to another type or go with
  // it. A colour is your own pick on your screen, for every type, as the Colours button it replaces did (
  // 29 Nov), saved with your login; Reset brings back the usual ones.
  function colours(pal, opener) {
    const cals = (data && data.calendars) || [];
    const own = { ...picked() };
    const resolved = (c) => {                    // what the colour is now, as #rrggbb, for the picker to start from
      const probe = h('span', { style: `color:${((palNow || pal)[c.key] || {}).colour || 'gray'};position:absolute;opacity:0` });
      document.body.append(probe);
      const m = getComputedStyle(probe).color.match(/\d+/g) || [128, 128, 128];
      probe.remove();
      return '#' + m.slice(0, 3).map((n) => Number(n).toString(16).padStart(2, '0')).join('');
    };
    const msg = h('p', { class: 'when', role: 'status' });
    const save = async (next) => {
      if (!(await setPref(COLOURS, next))) { msg.textContent = 'Your colours could not be saved just now: try again in a moment.'; return; }
      msg.textContent = ''; draw();
    };
    let types = null;                            // { types: [{key, name, colour, owner, mine, shared_with}], people: [{username, name}] }
    let busy = false;
    const addBox = h('div', {}), editBox = h('div', { class: 'cal-colour-list' }), delBox = h('div', {});
    const nameOf = (c) => ((palNow || pal)[c.key] || {}).name || c.name;
    const mineOf = (key) => ((types && types.types) || []).find((t) => t.key === key && t.mine) || null;
    // Who has access (4 Dec): one row per other person of your household, each with one choice: No access, <Name>
    // and their agent (their own agent has it too, for them only), or <Name>. A new type starts with no one; picking
    // someone lands first on "and their agent". Someone with no agent of their own: No access or <Name>. Editing shows
    // each person as they are (an old share is the person only). You always have it.
    const accessList = (id, chosen, agentsToo = []) => h('fieldset', { class: 'cal-type-access' }, h('legend', {}, 'Who has access'),
      h('p', { class: 'when cal-type-you' }, 'You, always.'),
      ...((types && types.people) || []).slice(1).map((p) => {
        const now = !chosen.includes(p.username) ? 'none' : agentsToo.includes(p.username) && p.agent !== false ? 'agent' : 'person';
        const sid = `${id}-${p.username}`;
        const opt = (value, text) => h('option', { value, selected: now === value ? '' : null }, text);
        const pick = h('select', { id: sid, class: 'cal-type-level', 'data-person': p.username },
          opt('none', 'No access'), p.agent === false ? null : opt('agent', `${p.name} and their agent`), opt('person', p.name));
        return h('div', { class: 'cal-type-person-row' }, h('label', { class: 'cal-type-person', for: sid }, p.name), pick);
      }));
    const levelsIn = (box) => [...box.querySelectorAll('.cal-type-level')].map((s) => [s.dataset.person, s.value]);
    const chosenIn = (box) => levelsIn(box).filter(([, v]) => v !== 'none').map(([u]) => u);
    const agentsIn = (box) => levelsIn(box).filter(([, v]) => v === 'agent').map(([u]) => u);
    // One change sent; the pop-up and the calendar behind it are drawn again from what the server then says.
    async function send(what, body, done) {
      if (busy) return null;
      busy = true; msg.textContent = 'Saving…';
      let r = null;
      try { r = await (await api(`/api/v2/calendar/types/${what}`, { method: 'POST', body })).json(); }
      catch (e) { busy = false; msg.textContent = 'That could not be saved just now: try again in a moment.'; return null; }
      busy = false;
      if (!r || r.error) { msg.textContent = (r && r.message) || 'That could not be saved just now.'; return null; }
      if (body.events === 'count') { msg.textContent = ''; return r; }
      if (r && r.types) types = { types: r.types, people: r.people || (types && types.people) || [] };
      await changed(done);
      msg.textContent = done;
      drawAll();
      return r;
    }
    function drawAdd() {
      if (!types) { addBox.replaceChildren(h('p', { class: 'when' }, types === null ? 'Loading…' : 'Event types cannot be added just now.')); return; }
      const name = h('input', { type: 'text', id: 'cal-type-name', maxlength: '40', placeholder: 'e.g. Travel', autocomplete: 'off' });
      const colour = h('input', { type: 'color', id: 'cal-type-colour', value: '#0ea5e9', 'aria-label': 'Its colour' });
      const access = accessList('cal-type-new', []);
      const go = h('button', { type: 'button', class: 'btn', id: 'cal-type-add' }, 'Add');
      go.addEventListener('click', async () => {
        if (!name.value.trim()) { msg.textContent = 'Give it a name.'; name.focus(); return; }
        const r = await send('save', { name: name.value.trim(), colour: colour.value.toLowerCase(), shared_with: chosenIn(addBox), agents_too: agentsIn(addBox) }, `${name.value.trim()} is added.`);
        if (r && r.key && own[r.key]) { delete own[r.key]; save({ ...own }); }
      });
      addBox.replaceChildren(h('div', { class: 'cal-type-line' }, colour, h('label', { class: 'visually-hidden', for: 'cal-type-name' }, 'Its name'), name), access, h('div', { class: 'row' }, go));
    }
    let editing = '';
    function drawEdit() {
      const now = (data && data.calendars) || cals;
      editBox.replaceChildren(...now.map((c) => {
        const input = h('input', { type: 'color', id: `cal-col-${c.key}`, value: own[c.key] || resolved(c) });
        input.addEventListener('change', () => { own[c.key] = input.value.toLowerCase(); save({ ...own }); });
        const t = mineOf(c.key);
        const row = h('label', { class: 'cal-colour-row', for: `cal-col-${c.key}` }, input, h('span', {}, nameOf(c)));
        if (!t) return row;
        const open = editing === c.key;
        const edit = h('button', { type: 'button', class: 'btn quiet cal-type-edit', 'aria-expanded': String(open), onclick: () => { editing = open ? '' : c.key; drawEdit(); } }, open ? 'Close' : 'Edit');
        const wrap = h('div', { class: 'cal-type-own', 'data-key': c.key }, h('div', { class: 'cal-type-line' }, row, edit));
        if (open) {
          const name = h('input', { type: 'text', maxlength: '40', value: t.name, 'aria-label': 'Its name', autocomplete: 'off' });
          const go = h('button', { type: 'button', class: 'btn' }, 'Save');
          go.addEventListener('click', async () => {
            if (!name.value.trim()) { msg.textContent = 'Give it a name.'; name.focus(); return; }
            if (await send('save', { key: c.key, name: name.value.trim(), shared_with: chosenIn(wrap), agents_too: agentsIn(wrap) }, `${name.value.trim()} is saved.`)) editing = '';
            drawEdit();
          });
          wrap.append(h('div', { class: 'cal-type-form' }, name, accessList(`cal-type-${c.key}`, t.shared_with || [], t.agents_too || []), h('div', { class: 'row' }, go)));
        }
        return wrap;
      }));
    }
    let deleting = '';
    function drawDelete(count = 0) {
      const mine = ((types && types.types) || []).filter((t) => t.mine);
      if (!types) { delBox.replaceChildren(h('p', { class: 'when' }, types === null ? 'Loading…' : 'Event types cannot be deleted just now.')); return; }
      if (!mine.length) { delBox.replaceChildren(h('p', { class: 'when' }, 'Only the ones you added can be deleted: you have added none yet.')); return; }
      delBox.replaceChildren(...mine.map((t) => {
        const wrap = h('div', { class: 'cal-type-own', 'data-key': t.key }, h('div', { class: 'cal-type-line' }, h('span', { class: 'cal-type-name' }, t.name),
          h('button', { type: 'button', class: `btn quiet cal-type-del${deleting === t.key ? '' : ' danger-text'}`, onclick: async () => {
            if (deleting === t.key) { deleting = ''; drawDelete(); return; }
            const n = await send('delete', { key: t.key, events: 'count' });
            if (!n) return;
            deleting = t.key; drawDelete(n.events || 0);
          } }, deleting === t.key ? 'Keep it' : 'Delete')));
        return wrap;
      }));
      const t = mine.find((x) => x.key === deleting);
      if (!t) return;
      const wrap = delBox.querySelector(`[data-key="${CSS.escape(t.key)}"]`);
      const others = ((data && data.calendars) || []).filter((c) => c.key !== t.key && (data.can_change || []).includes(c.key) && !YEARLY[c.key]);
      const to = h('select', { 'aria-label': 'Move its events to' }, others.map((c) => h('option', { value: c.key }, nameOf(c))));
      const gone = (what) => send('delete', what, `${t.name} is deleted.`).then((r) => { if (r) deleting = ''; drawDelete(); });
      wrap.append(h('div', { class: 'cal-type-form' },
        h('p', {}, count ? `${t.name} has ${count} event${count === 1 ? '' : 's'}. What happens to ${count === 1 ? 'it' : 'them'}?` : `${t.name} has no events.`),
        count && others.length ? h('div', { class: 'cal-type-line' }, h('span', {}, 'Move to'), to,
          h('button', { type: 'button', class: 'btn cal-type-move', onclick: () => gone({ key: t.key, events: 'move', to: to.value }) }, 'Move and delete the type')) : null,
        h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn danger cal-type-gone', onclick: () => gone({ key: t.key, events: 'delete' }) },
          count ? `Delete the type and its ${count} event${count === 1 ? '' : 's'}` : 'Delete the type'))));
    }
    // First only the three choices (3 Dec: "initially just add, edit and delete; a click opens that part");
    // each part has a way back to them.
    let mode = '';
    const PARTS = { add: ['Add a new event type', addBox], edit: ['Edit an event type', editBox], delete: ['Delete an event type', delBox] };
    const bodyBox = h('div', { class: 'cal-types-body' });
    const reset = h('button', { type: 'button', class: 'btn quiet', onclick: async () => {
      for (const k of Object.keys(own)) delete own[k];
      await save({});
      drawEdit();
    } }, 'Reset colours');
    function drawAll() {
      drawAdd(); drawEdit(); drawDelete();
      if (!mode) {
        bodyBox.replaceChildren(h('div', { class: 'cal-types-menu' }, Object.entries(PARTS).map(([k, [title]]) =>
          h('button', { type: 'button', class: 'btn quiet cal-types-pick', 'data-part': k, onclick: () => { mode = k; msg.textContent = ''; drawAll(); focusIfKeyboard(bodyBox.querySelector('input, button.cal-type-del')); } },
            h('span', {}, title), h('span', { 'aria-hidden': 'true' }, '›')))));
        return;
      }
      const [title, box] = PARTS[mode];
      bodyBox.replaceChildren(...[
        h('button', { type: 'button', class: 'btn quiet cal-types-back', onclick: () => { mode = ''; editing = ''; deleting = ''; msg.textContent = ''; drawAll(); } }, '‹ Back'),
        h('h3', {}, title),
        mode === 'edit' ? h('p', { class: 'when' }, 'A colour changes only your screen.') : null,
        box, mode === 'edit' ? h('div', { class: 'row' }, reset) : null].filter(Boolean));
    }
    const d = dialog({ label: 'Event types', cls: 'cal-colours-panel cal-types-panel', opener },
      h('h2', {}, 'Event types'), bodyBox, msg,
      h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn', onclick: () => d.close() }, 'Done')));
    drawAll();
    getJSON('/api/v2/calendar/types').then((t) => { types = t && Array.isArray(t.types) ? t : false; drawAll(); }).catch(() => { types = false; drawAll(); });
  }

  // One event: its time, colour and title, whose, and (in the Day view, where there is room: 27 Nov) where and
  // its notes. Every word shows: titles wrap, nothing is cut short.
  const eventRow = (e, pal, dayIso, full = false) => {
    const p = palOf(pal, e);
    return h('button', { type: 'button', class: `cal-event${full ? ' full' : ''}${e.all_day ? ' all-day' : ''}${e.busy ? ' busy' : ''}`, style: `--cal:${p.colour}`,
      'data-id': e.id || '', onclick: (ev) => { ev.stopPropagation(); details(e, ev.currentTarget); } },
    h('span', { class: 'cal-ev-time' }, whenShort(e, dayIso)),
    h('span', { class: `dot ${p.cls}`, 'aria-hidden': 'true' }),
    h('span', { class: 'cal-ev-main' },
      h('span', { class: 'cal-ev-title' }, e.reminder ? h('span', { class: 'cal-ev-bell', 'aria-label': 'Reminder: ' }, icon(ICONS.bell)) : null, lockMark(e),
        e.busy ? `Busy · ${e.who}` : e.title || '(no title)'),
      h('span', { class: 'cal-ev-who' }, p.owner),
      full && e.location ? h('span', { class: 'cal-ev-where' }, placeOf(e.location, true)) : null,
      full && e.notes ? h('span', { class: 'cal-ev-notes' }, e.notes) : null));
  };
  const dayList = (events, pal, dayIso, empty = 'Nothing on.', full = false) => (events && events.length
    ? h('div', { class: 'cal-list' }, events.map((e) => eventRow(e, pal, dayIso, full))) : none(empty));

  // A day, over the month (2 Dec: no Week, Day or Open day; "everything from the month"). On a desktop a card
  // grows out of the day clicked, beside it, the month blurred behind; on a phone the sheet from the bottom (
  // 30 Nov), the month blurred behind it too. It has the date, the week's load when the energy budget is on, the day's
  // events in full (a tap opens one over it), Add, Keep free, and ‹ › (or a swipe on a phone) to the day before or
  // after without closing. Escape or a click outside closes it, and the focus goes back to its day in the month.
  let card = null;                     // the day open: { key, fill(map), close }
  function dayCard(key0, from) {
    if (card) card.close();
    // The card beside its day wherever there is room for it (3 Dec: the same on a Fold as on a desktop); a phone's
    // sheet otherwise.
    const desk = window.matchMedia('(min-width: 600px)').matches;
    let key = key0;
    const step1 = (n) => h('button', { type: 'button', class: 'cal-x cal-card-step', 'data-step': String(n),
      'aria-label': n < 0 ? 'Previous day' : 'Next day', title: n < 0 ? 'Previous day' : 'Next day', onclick: () => go(n) },
    icon(n < 0 ? ['M15 6l-6 6 6 6'] : ICONS.chevron));
    const head = h('h2', { 'aria-live': 'polite' });
    const x = h('button', { type: 'button', class: 'cal-x', 'aria-label': 'Close', title: 'Close', onclick: () => close() }, icon(CLOSE_ICON));
    const plus = h('button', { type: 'button', class: 'btn small cal-card-add' }, icon(ICONS.plus), 'Add');
    const free = h('button', { type: 'button', class: 'btn quiet small cal-card-free' }, 'Keep free');
    const week = h('div', { class: 'cal-card-week' });
    const list = h('div', { class: 'cal-popup-list' });
    const cellOf = (k) => root.querySelector(`.cal-day[data-day="${k}"]`);
    const d = dialog({ label: dayWords(parse(key)), cls: `cal-panel cal-day-popup${desk ? ' cal-daycard' : ''}`, opener: null,
      onClose: () => { if (card === me_) card = null; const c = cellOf(key); if (c && alive) c.focus({ preventScroll: true }); } },
    h('div', { class: 'cal-panel-head cal-card-head' }, step1(-1), h('div', { class: 'cal-panel-title' }, head), step1(1), x),
    h('div', { class: 'cal-card-acts' }, plus, free), week, list);
    const { layer: box, panel, close } = d;
    box.classList.add('cal-layer', 'cal-blur');
    const fill = (map) => {
      const dd = parse(key);
      head.textContent = key === today ? `Today · ${dayWords(dd, { day: 'numeric', month: 'long' })}` : dayWords(dd);
      panel.setAttribute('aria-label', dayWords(dd));
      const addWords = `Add on ${dayWords(dd, { weekday: 'short', day: 'numeric' })}`;
      plus.setAttribute('aria-label', addWords); plus.title = addWords;
      free.hidden = !energy || !(data && (data.can_change || []).includes('personal'));
      week.replaceChildren(weekLine(key) || '');
      const [a, b] = range();
      const here = data && !data.error && view === 'month' && iso(a) <= key && key <= iso(b);
      list.replaceChildren(here ? dayList((map || byDay(data, hidden)).get(key), paletteFor(data, me), key, 'Nothing on.', true)
        : loading('rows', 2));
    };
    // The day before or after: the month behind follows (and moves on a month when the day leaves it).
    function go(n) {
      key = iso(add(parse(key), n)); selected = key;
      if (!still()) list.animate([{ transform: `translateX(${n * 24}px)`, opacity: 0.2 }, { transform: 'none', opacity: 1 }], { duration: 180, easing: 'cubic-bezier(.2, .8, .2, 1)' });
      if (ym(parse(key)) !== ym(parse(day))) { day = key; fill(); load(); } else { draw(); fill(); }
      if (desk) place(false);
    }
    plus.addEventListener('click', () => { const k = key; close(); editor(null, k, cellOf(k)); });
    free.addEventListener('click', () => { const k = key; close(); editor(null, k, cellOf(k), 'rest'); });
    // On a phone a sideways swipe on the sheet steps the day (a swipe down still closes it).
    let s = null;
    panel.addEventListener('touchstart', (e) => { s = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null; }, { passive: true });
    panel.addEventListener('touchend', (e) => {
      if (!s) return;
      const t = e.changedTouches[0], dx = t.clientX - s.x, dy = t.clientY - s.y; s = null;
      if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) go(dx < 0 ? 1 : -1);
    }, { passive: true });
    // Beside the day on a desktop: to its right, else its left, kept on the screen; it grows out of the day.
    const at = from && from.getBoundingClientRect ? from.getBoundingClientRect() : null;
    function place(first) {
      if (!at) return;
      const vw = document.documentElement.clientWidth, vh = window.innerHeight, w = panel.offsetWidth, ht = panel.offsetHeight;
      let left = at.right + 10;
      if (left + w > vw - 8) left = at.left - 10 - w;
      left = Math.max(8, Math.min(vw - w - 8, left));
      const top = first ? Math.max(8, Math.min(vh - ht - 8, at.top)) : Math.max(8, Math.min(vh - ht - 8, parseFloat(panel.style.top) || at.top));
      panel.style.left = `${Math.round(left)}px`; panel.style.top = `${Math.round(top)}px`;
      if (first) panel.style.transformOrigin = `${Math.round(at.left + at.width / 2 - left)}px ${Math.round(at.top + at.height / 2 - top)}px`;
    }
    const me_ = { get key() { return key; }, fill, close, panel };
    card = me_;
    fill();
    if (desk) {
      place(true);
      panel.animate(still() ? [{ opacity: 0 }, { opacity: 1 }] : [{ transform: 'scale(.55)', opacity: 0 }, { transform: 'none', opacity: 1 }],
        { duration: 200, easing: 'cubic-bezier(.2, .8, .2, 1)' });
    }
    focusIfKeyboard(plus);
    return me_;
  }

  // F52: a week's load as a strip along the bottom of its row: each day holds its seventh of the bar, so the seven make
  // one; amber when over. Sunday's carries the words for a screen reader (and a pointer's tooltip); no "1/3" on the
  // month itself (3 Dec: it read as a count of events).
  // 9 Dec: the bar counts outings against the week's budget, or the weekday evenings still free (each person's
  // choice); a week marked as time off is drawn hatched, with nothing counted.
  const weekSays = (w) => {
    if (!w) return null;
    if ((w.off_days || []).length === 7) return { fill: 0, cls: ' off', words: 'This week: time off, not counted' };
    const part = (w.off_days || []).length ? ` (${w.off_days.length} day${w.off_days.length === 1 ? '' : 's'} off, not counted)` : '';
    if (barShows() === 'evenings') {
      const free = w.free_evenings ?? 0, aim = w.evenings_aim;
      return { fill: free / 5, cls: w.evenings_short ? ' over' : '',
        words: `This week: ${free} of 5 weekday evenings free${aim != null ? (w.evenings_short ? `, you keep ${aim}` : '') : ''}${part}` };
    }
    if (w.budget == null) return null;
    return { fill: Math.min(1, w.outings / Math.max(1, w.budget)), cls: w.over ? ' over' : w.full ? ' full' : '',
      words: `This week: ${w.said} of ${w.budget} outings${w.over ? ', over your budget' : w.full ? ', full' : ''}${part}` };
  };
  // Too much while an event type with a lower budget is on (9 Dec): the week is over, and says which days.
  const weekSaysAll = (w) => {
    const say = weekSays(w);
    return say && w.during ? { ...say, cls: ' over', words: `${say.words}. ${w.during}` } : say;
  };
  const strip = (w, col) => {
    const say = weekSaysAll(w);
    if (!say) return null;
    const fill = Math.max(0, Math.min(1, say.fill * 7 - col));
    const last = col === 6;
    return h('span', { class: `en-strip${barAt() === 'above' ? ' above' : ''}${say.cls}`, 'data-shows': barShows(), ...(last ? { role: 'img', 'aria-label': say.words, title: say.words } : { 'aria-hidden': 'true' }) },
      h('span', { class: 'en-strip-fill', style: `width:${Math.round(fill * 100)}%` }));
  };
  // Where the week's bar is drawn (9 Dec, each person's own): below the week (as it began), above it, or not at all.
  async function calSettings() {
    const st = energy ? await energySettings(true) : null;
    const said = h('p', { class: 'when cal-set-said', role: 'status' });
    const put = async (payload, words) => {
      said.textContent = 'Saving…';
      const r = await saveEnergy(payload);
      said.textContent = r.ok ? words : r.message;
      if (r.ok) { forgetEnergy(); loadEnergy(true); }
    };
    const rule = (k, opts) => {
      const r = st.rules[k], w = RULE_WORDS[k], lim = (st.limits || {})[k] || [0, 9];
      const nums = Array.from({ length: Math.max(0, lim[1] - lim[0] + 1) }, (_, i) => lim[0] + i);
      return setRow({ title: w.name, short: opts || '', cls: 'cal-set-rule', attrs: { 'data-rule': k },
        control: choice({ name: `cal-set-${k}`, id: `cal-set-${k}`, label: w.name, value: r.on ? String(r.n) : 'off',
          onPick: (v) => put({ settings: { rules: { [k]: v === 'off' ? { on: false } : { on: true, n: Number(v) } } } }, `${w.name}: ${v === 'off' ? 'off' : w.unit(Number(v))}.`),
          options: [{ value: 'off', label: 'Off' }, ...nums.map((n) => ({ value: String(n), label: w.unit(n) }))] }) });
    };
    const [bar, shows] = barRows({ said, redraw: draw });
    // Fewer outings while one of your own event types is on (9 Dec: days of lower energy, a busy spell at work).
    let during = st ? { ...(st.during || {}) } : {};
    const typeRows = ((st && st.types) || []).map((t) => setRow({ title: t.name, cls: 'cal-set-during', attrs: { 'data-type': t.key },
      control: choice({ name: `cal-during-${t.key}`, id: `cal-during-${t.key}`, label: `Outings during ${t.name}`, value: t.key in during ? String(during[t.key]) : 'usual',
        onPick: async (v) => {
          const next = { ...during };
          if (v === 'usual') delete next[t.key]; else next[t.key] = Number(v);
          said.textContent = 'Saving…';
          const r = await saveEnergy({ settings: { during: next } });
          said.textContent = r.ok ? (v === 'usual' ? `${t.name}: your usual budget.` : `During ${t.name}: ${v === '0' ? 'no outings' : `at most ${v}`}.`) : r.message;
          if (r.ok) { during = next; forgetEnergy(); loadEnergy(true); }
        },
        options: [{ value: 'usual', label: 'Usual budget' }, { value: '0', label: 'No outings' }, ...[1, 2, 3, 4, 5].map((n) => ({ value: String(n), label: `At most ${n}` }))] }) }));
    const duringGroup = typeRows.length ? group('Fewer outings during', { cls: 'cal-set-during-group' }, ...typeRows) : '';
    // Time off the budget: days that are not counted (a holiday, visitors).
    const dayWords = (k) => new Date(`${k}T12:00:00`).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' });
    const offList = h('div', { class: 'st-list cal-set-off-list' });
    let off = st ? [...(st.off || [])] : [];
    const putOff = async (next, words) => {
      said.textContent = 'Saving…';
      const r = await saveEnergy({ settings: { off: next } });
      said.textContent = r.ok ? words : r.message;
      if (!r.ok) return false;
      off = next; drawOff(); forgetEnergy(); loadEnergy(true);
      return true;
    };
    const from = h('input', { type: 'date', id: 'cal-off-from', 'aria-label': 'Time off: first day' });
    const to = h('input', { type: 'date', id: 'cal-off-to', 'aria-label': 'Time off: last day' });
    from.addEventListener('change', () => { if (from.value && (!to.value || to.value < from.value)) to.value = from.value; });
    const addOff = h('button', { type: 'button', class: 'btn small', id: 'cal-off-add', onclick: async () => {
      if (!from.value || !to.value) { said.textContent = 'Choose the first and the last day.'; return; }
      if (to.value < from.value) { said.textContent = 'The last day is before the first.'; return; }
      if (await putOff([...off, { from: from.value, to: to.value }], 'Those days are not counted.')) { from.value = ''; to.value = ''; }
    } }, 'Add');
    function drawOff() {
      offList.replaceChildren(...off.map((o) => actionRow({ title: o.from === o.to ? dayWords(o.from) : `${dayWords(o.from)} – ${dayWords(o.to)}`, label: 'Remove', cls: 'cal-set-off',
        onClick: () => putOff(off.filter((x) => x !== o), 'Counted again.') })),
        h('div', { class: 'st-row cal-off-new' }, h('span', { class: 'cal-off-dates' }, from, h('span', { class: 'when', 'aria-hidden': 'true' }, 'to'), to), addOff));
    }
    drawOff();
    const offGroup = h('section', { class: 'st-group cal-set-off-group', 'aria-label': 'Days not counted' },
      h('h2', { class: 'st-h' }, 'Days not counted'), offList);
    // The senders whose events from email go straight in (what was added is in History, with Undo).
    const trustRows = addedNow.trusted.map((a) => { const row = actionRow({ title: a, label: 'Ask first again', cls: 'cal-set-trusted',
      onClick: () => draftDo('/api/v2/calendar/senders/forget', { address: a }, () => {
        const words = `Events from ${a} will be asked about again.`;
        said.textContent = words; row.remove(); return words; }) }); return row; });
    const close = sheet({ title: 'Calendar settings', body: h('div', { class: 'cal-settings st-form' },
      st && st.on ? group('Energy budget', { cls: 'cal-set-energy' }, bar, shows, ...Object.keys(RULE_WORDS).filter((k) => st.rules[k]).map((k) => rule(k)),
        checkinRow({ id: 'cal-set-checkin', checked: !!st.checkin, put }),
        openRow({ title: 'All energy settings', short: 'What each kind of plan costs you, and more', onOpen: () => { close(); location.hash = '#/settings/calendar'; } }))
        : group('Energy budget', { cls: 'cal-set-energy' }, openRow({ title: 'Energy budget', value: 'Off', short: 'The calendar says when plans pile up.', onOpen: () => { close(); location.hash = '#/settings/calendar'; } })),
      st && st.on ? duringGroup : '',
      st && st.on ? offGroup : '',
      group('Calendars', { cls: 'cal-set-cals' }, openRow({ title: 'Event types and colours', short: 'Add, edit or delete a type; choose each colour', cls: 'cal-set-types',
        onOpen: (e) => { const opener = setBtn; close(); colours(palNow, opener); } }),
      openRow({ title: 'History', short: 'What was added, changed or removed, and by whom', cls: 'cal-set-history',
        onOpen: () => { close(); showHistory(); } })),
      trustRows.length ? group('Senders added without asking', { cls: 'cal-set-senders' }, ...trustRows) : '',
      said) });
  }
  // History (16 Dec: "a history menu of things that have happened to each calendar"): what was added, changed, moved
  // or removed in the calendars this person sees, newest first, by day, with who did it; one calendar at a time with
  // the chips. An event that email added without asking keeps its Undo here for a week (it stood under the calendar).
  const HIST_WORDS = { added: 'Added', changed: 'Changed', moved_in: 'Moved in', moved_out: 'Moved out', removed: 'Removed' };
  const histWhen = (t) => { t = String(t || '');
    if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(t)) return `${dayWords(parse(t))}, ${timeOf(t)}`;
    if (/^\d{4}-\d{2}-\d{2}$/.test(t)) return dayWords(parse(t));
    const md = /^(\d{2})-(\d{2})$/.exec(t);
    return md ? new Date(2000, Number(md[1]) - 1, Number(md[2])).toLocaleDateString([], { day: 'numeric', month: 'long' }) : t; };
  const histWas = (x) => { const w = x.was || {}, out = [];
    if (w.from) out.push(`From ${w.from}`);
    if (w.to) out.push(`To ${w.to}`);
    const was = [w.title ? `“${w.title}”` : '', w.start ? histWhen(w.start) : '', w.end ? `until ${histWhen(w.end)}` : '',
      'location' in w ? (w.location ? `at ${w.location}` : 'no place') : ''].filter(Boolean);
    if (was.length) out.push(`Was ${was.join(', ')}`);
    return out.join(' · '); };
  function showHistory() {
    let cal = '', rows = [], more = false, names = null, open = true;
    const said = h('p', { class: 'when cal-hist-said', role: 'status' });
    const chips = h('div', { class: 'cal-hist-cals', role: 'group', 'aria-label': 'Which calendar' });
    const list = h('div', { class: 'cal-hist-list' }, loading('rows', 4));
    const close = sheet({ title: 'Calendar history', body: h('div', { class: 'cal-history' }, chips, list, said), onClose: () => { open = false; } });
    const nameOf = (x) => ownerOf(x.calendar, x.shows);
    const undo = (x) => draftDo(`/api/v2/calendar/drafts/${x.draft}/undo`, {}, (o) => {
      const words = `“${x.title}” is taken out${o.untrusted ? `; ${o.untrusted} is asked about again` : ''}.`;
      addedNow = { ...addedNow, auto: addedNow.auto.filter((d) => d.id !== x.draft) };      // undone: no second Undo
      said.textContent = words; fetchMore(true); return words; });
    const row = (x) => { const canUndo = x.action === 'added' && x.draft && addedNow.auto.some((d) => d.id === x.draft);
      const el = h('li', { class: `cal-hist-row cal-hist-${x.action}`, 'data-id': String(x.id) },
        h('div', { class: 'cal-hist-what' },
          h('span', { class: 'cal-hist-line' }, h('span', { class: 'cal-hist-verb' }, HIST_WORDS[x.action] || 'Changed'), ' ', h('strong', {}, x.title || '(no title)')),
          h('span', { class: 'when' }, [histWhen(x.start), cal ? '' : nameOf(x)].filter(Boolean).join(' · ')),
          histWas(x) || x.note ? h('span', { class: 'when cal-hist-was' }, [histWas(x), x.note ? x.note[0].toUpperCase() + x.note.slice(1) : ''].filter(Boolean).join(' · ')) : null,
          h('span', { class: 'when cal-hist-by' }, `${x.by} · ${timeOf(x.at)}`)),
        canUndo ? h('button', { type: 'button', class: 'btn small quiet cal-hist-undo', onclick: () => undo(x) }, 'Undo') : null);
      return el; };
    const draw = () => {
      if (!rows.length) { list.replaceChildren(none(cal ? 'Nothing has changed in this calendar lately.' : 'Nothing has changed lately.')); return; }
      const days = new Map();
      for (const x of rows) { const k = x.at.slice(0, 10); if (!days.has(k)) days.set(k, []); days.get(k).push(x); }
      list.replaceChildren(...[...days].map(([k, xs]) => h('section', { class: 'cal-hist-day', 'aria-label': dayWords(parse(k)) },
        h('h3', { class: 'label' }, dayWords(parse(k))), h('ul', {}, xs.map(row)))),
        more ? h('button', { type: 'button', class: 'btn small quiet cal-hist-more', onclick: () => fetchMore(false) }, 'Earlier') : '');
    };
    const drawChips = () => chips.replaceChildren(...(names && names.size > 1 ? [['', 'All'], ...names] : []).map(([k, n]) =>
      h('button', { type: 'button', class: 'cal-hist-chip', 'aria-pressed': String(k === cal), onclick: () => { cal = k; drawChips(); fetchMore(true); } }, n)));
    async function fetchMore(fresh) {
      const q = new URLSearchParams({ ...(cal ? { calendar: cal } : {}), ...(!fresh && rows.length ? { before: String(rows[rows.length - 1].id) } : {}) }).toString();
      const d = await getJSON(`/api/v2/calendar/history${q ? `?${q}` : ''}`).catch(() => null);
      if (!open || !alive) return;
      if (!d || d.error) { if (fresh) list.replaceChildren(none((d && d.message) || 'The history could not be read just now.')); return; }
      rows = fresh ? (d.history || []) : [...rows, ...(d.history || [])];
      more = !!d.more;
      if (names === null) { names = new Map(rows.map((x) => [x.calendar, nameOf(x)])); drawChips(); }
      draw();
    }
    fetchMore(true);
    return close;
  }
  const weekLine = (key) => {
    const say = weekSaysAll(weekOf(key));
    return say ? h('p', { class: `en-week-line${say.cls}` }, say.words) : null;
  };

  function drawMonth(map, pal) {
    const [a, b] = range(), month = parse(day).getMonth();
    if (card) card.fill(map);
    const heads = Array.from({ length: 7 }, (_, i) => h('span', { class: 'cal-dow', 'aria-hidden': 'true' },
      add(a, i).toLocaleDateString([], { weekday: 'short' })));
    const cells = [];
    const rest = restDays();
    // Events over several days are one bar across them (28 Nov: "so it's clear when someone is travelling or
    // friends are staying over"): each keeps one row ("lane") through a week, on top; the day's own events below.
    const lanesOf = new Map();          // week start -> Map(event -> lane)
    for (let w = a; w <= b; w = add(w, 7)) {
      const lanes = new Map(), used = [];          // used[lane] = Set of days taken
      const seen = new Set();
      for (let i = 0; i < 7; i++) for (const e of map.get(iso(add(w, i))) || []) {
        if (seen.has(e) || daysOf(e).length < 2) continue;
        seen.add(e);
      }
      const spans = [...seen].sort((x, y) => String(x.start).localeCompare(String(y.start)) || daysOf(y).length - daysOf(x).length);
      for (const e of spans) {
        const days = daysOf(e);
        let lane = 0;
        while (used[lane] && days.some((k) => used[lane].has(k))) lane++;
        (used[lane] ||= new Set()); days.forEach((k) => used[lane].add(k));
        lanes.set(e, lane);
      }
      lanesOf.set(iso(w), lanes);
    }
    const SHOWN = 3;
    // An event over several days is one bar per week row (B\u00e9la, 30 Nov: no breaks at each day's edge): drawn in the
    // day where it starts that week, as wide as its days there; the days after keep its lane free under it. Rounded
    // only where it really starts and ends, flat where it goes on into the next week; its title once per row.
    const barOf = (e, i, key, col) => {
      const days = daysOf(e), here = days.filter((k) => k >= key).slice(0, 7 - col);
      const words = e.busy ? 'Busy' : e.title || '(no title)';
      const dim = here.every((k) => parse(k).getMonth() !== month);
      return h('span', { class: `cal-pill span${e.all_day ? ' all-day' : ''}${key === days[0] ? ' starts' : ''}${here[here.length - 1] === days[days.length - 1] ? ' ends' : ''}${dim ? ' dim' : ''}`,
        'data-i': String(i), 'data-days': String(here.length), title: words,
        style: `--cal:${(pal[e.calendar] || {}).colour || 'var(--muted)'};--n:${here.length}` },
      h('span', { class: 'cal-span-text' }, lockMark(e), words));
    };
    // A day's own event; above a bar's lane it keeps to one line, so the bars stay in line across the days.
    // One rule at every width (3 Dec): the title, up to two lines; where the day is wide enough (calendar.css,
    // 105 px) its time is a small prefix on the first line, held to the title's first word so it is never on a line
    // of its own; a narrower day shows the title only.
    const pillOf = (e, i, key, oneLine) => {
      const timed = !e.all_day && timeOf(e.start) && String(e.start).slice(0, 10) === key;
      // A birthday (4 Dec): both its whole title and the one with the first name; calendar.css shows the short one,
      // where the days are narrow (a phone).
      const bday = isBirthday(e) && !e.busy;
      return h('span', { class: `cal-pill${e.all_day ? ' all-day' : ''}${oneLine ? ' lane' : ''}${bday ? ' bday' : ''}`,
        'data-i': String(i), title: e.busy ? 'Busy' : e.title, style: `--cal:${(pal[e.calendar] || {}).colour || 'var(--muted)'}` },
        timed ? h('span', { class: 'cal-ev-time' }, `${timeOf(e.start)}\u00a0`) : null,
        bday ? h('span', { class: 'cal-pill-title' }, h('span', { class: 'cal-bday-full' }, e.title || '(no title)'), ((name, cake) => h('span', { class: 'cal-bday-short' },
          h('span', { class: 'cal-bday-name' }, name || '(no title)'), cake ? h('span', { class: 'cal-bday-cake' }, cake) : null))(...shortBirthday(e)))
          : h('span', { class: 'cal-pill-title' }, lockMark(e), e.busy ? 'Busy' : e.title || '(no title)'));
    };
    const chipsOf = (evs, key, weekStart, col) => {
      const lanes = lanesOf.get(weekStart) || new Map();
      const slots = [];
      for (const e of evs) if (lanes.has(e)) slots[lanes.get(e)] = e;
      const rest = evs.filter((e) => !lanes.has(e));
      const out = [];
      for (let l = 0; l < slots.length; l++) out.push(slots[l] || null);
      for (const e of rest) { const gap = out.indexOf(null); if (gap >= 0) out[gap] = e; else out.push(e); }
      const shown = out.slice(0, SHOWN);
      while (shown.length && shown[shown.length - 1] === null) shown.pop();
      const hiddenCount = evs.length - shown.filter(Boolean).length;
      let lastBar = -1;
      shown.forEach((e, l) => { if (e && lanes.has(e)) lastBar = l; });
      return [h('span', { class: 'cal-chips', 'aria-hidden': 'true' }, shown.map((e, l) => {
        if (!e) return h('span', { class: 'cal-pill gap' });
        if (!lanes.has(e)) return pillOf(e, evs.indexOf(e), key, l < lastBar);
        return key === daysOf(e)[0] || col === 0 ? barOf(e, evs.indexOf(e), key, col) : h('span', { class: 'cal-pill gap' });
      })),
        hiddenCount > 0 ? h('span', { class: 'cal-more' }, `+${hiddenCount} more`) : null];
    };
    let n = 0;
    for (let d = a; d <= b; d = add(d, 1), n++) {
      const key = iso(d), evs = map.get(key) || [];
      const col = n % 7, weekStart = iso(add(d, -col));
      const words = dayWords(d);
      // A day is a cell, not a button, so it can hold its "+" (28 Nov: on a desktop, a click on a day opens it, its
      // "+" adds an event on it). Enter or Space on it does what a click does.
      const plus = h('button', { type: 'button', class: 'cal-day-add', 'aria-label': `Add an event on ${words}`, title: `Add on ${dayWords(d, { weekday: 'short', day: 'numeric', month: 'short' })}` }, icon(ICONS.plus));
      const wk = weekOf(key);
      const cell = h('div', { role: 'gridcell', tabindex: '0', class: `cal-day${d.getMonth() !== month ? ' other' : ''}${key === today ? ' today' : ''}${key === selected ? ' picked' : ''}${rest.has(key) ? ' rest' : ''}`,
        'data-day': key, 'aria-label': `${words}: ${evs.length ? `${evs.length} event${evs.length > 1 ? 's' : ''}` : 'nothing on'}`,
        'aria-current': key === today ? 'date' : null, 'aria-selected': String(key === selected) },
      h('span', { class: 'cal-num' }, String(d.getDate())),
      h('span', { class: 'cal-dots', 'aria-hidden': 'true' }, evs.slice(0, 4).map((e) => h('span', { class: `dot ${(pal[e.calendar] || {}).cls || ''}`, style: `background:${(pal[e.calendar] || {}).colour || 'var(--muted)'}` }))),
      ...chipsOf(evs, key, weekStart, col), plus, wk && barAt() !== 'off' ? strip(wk, col) : null);
      plus.addEventListener('click', (ev) => { ev.stopPropagation(); editor(null, key, plus); });
      plus.addEventListener('keydown', (ev) => ev.stopPropagation());
      // A click (a tap) on a day opens it in a card over the month (2 Dec); on a desktop a click on an event in
      // the day opens that event. Enter or Space on the day does what a click does; the arrow keys go from day to day.
      const pick = (ev) => {
        const pill = ev && ev.target.closest && ev.target.closest('.cal-pill[data-i]');
        if (desktop() && pill) { details(evs[Number(pill.dataset.i)], cell); return; }    // an event in the cell opens that event
        const from = cell.getBoundingClientRect();
        selected = key;
        if (d.getMonth() !== month) { day = key; load(); } else draw();
        dayCard(key, { getBoundingClientRect: () => from });
      };
      cell.addEventListener('click', pick);
      cell.addEventListener('keydown', (ev) => {
        if (ev.target !== cell || ev.altKey || ev.ctrlKey || ev.metaKey) return;
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(null); return; }
        const by = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[ev.key];
        if (!by) return;
        ev.preventDefault(); ev.stopPropagation();
        const to = iso(add(d, by)), there = root.querySelector(`.cal-day[data-day="${to}"]`);
        if (there) { there.focus(); return; }
        focusDay = to; day = to; load();                  // off the grid: the month it is in, the focus on it
      });
      cells.push(cell);
    }
    const grid = h('div', { class: 'cal-month', role: 'grid', 'aria-label': titleText.textContent }, heads, cells);
    swipe(grid);
    // The month has the whole width (2 Dec: no list beside it); the calendars are above it (3 Dec).
    return h('div', { class: 'cal-month-wrap' }, h('div', { class: 'cal-month-main' }, grid));
  }

  // The list: the days with something on, four weeks from the day shown; a day's name opens it over the month.
  function drawList(days, map, pal) {
    const out = [], rest = restDays();
    for (const d of days) {
      const key = iso(d), evs = map.get(key) || [];
      if (!evs.length) continue;
      out.push(h('section', { class: `cal-col${key === today ? ' today' : ''}${rest.has(key) ? ' rest' : ''}`, 'data-day': key, 'aria-label': dayWords(d) },
        h('a', { class: 'cal-col-head', href: `#/calendar/day/${key}` },
          h('span', { class: 'cal-col-dow' }, key === today ? 'Today' : d.toLocaleDateString([], { weekday: 'short' })),
          h('span', { class: 'cal-col-num' }, d.toLocaleDateString([], { day: 'numeric', month: 'long' }))),
        dayList(evs, pal, key)));
    }
    if (!out.length) out.push(none(`Nothing in the ${SPANS[span].words} from ${dayWords(parse(day), { day: 'numeric', month: 'long' })}.`));
    return h('div', { class: 'cal-agenda' }, out);
  }

  function draw() {
    if (!alive) return;
    drawTitle();
    if (!data) return;
    if (data.error) {
      legend.hidden = true; keyRow.hidden = true;
      body.replaceChildren(h('div', { class: 'card cal-trouble' },
        h('p', {}, data.error === 'no_calendar' ? 'There is no calendar for you yet.' : 'The calendar could not be read just now.'),
        data.error === 'no_calendar' ? h('p', { class: 'when' }, 'Whoever manages Logos can give you one.')
          : h('button', { type: 'button', class: 'btn quiet small', onclick: () => load(true) }, 'Try again')));
      return;
    }
    const pal = paletteFor(data, me), map = byDay(data, hidden);
    drawLegend(pal);
    const [a, b] = range();
    const days = []; for (let d = a; d <= b; d = add(d, 1)) days.push(d);
    // A redraw keeps the place: what had the focus has it again.
    const act = document.activeElement;
    const had = focusDay ? `.cal-day[data-day="${focusDay}"]` : act && body.contains(act)
      ? (act.classList.contains('cal-day-add') && act.parentElement.dataset.day ? `[data-day="${act.parentElement.dataset.day}"] .cal-day-add`
        : act.dataset.day ? `[data-day="${act.dataset.day}"]` : act.dataset.id ? `[data-id="${CSS.escape(act.dataset.id)}"]` : '') : '';
    focusDay = '';
    // List on a wide screen (28 Nov: "the placement of everything isn't very good"): the words in a readable
    // column, and beside them the month to jump about in, with the key under it.
    // The list's span first over its days (2 weeks · 4 weeks · 3 months), at every width.
    const aside = (el) => h('div', { class: 'cal-split' }, h('div', { class: 'cal-list-main' }, spanSel, el),
      h('aside', { class: 'cal-aside', 'aria-label': 'Month' }, h('div', { class: 'cal-aside-month card' }, miniMonth(parse(day), map, pal, { today, picked: day, to: 'list' }))));
    body.dataset.drawn = `${view}/${day}`;
    body.replaceChildren(view === 'month' ? drawMonth(map, pal) : aside(drawList(days, map, pal)));
    addBtn.hidden = false;
    if (had) { const el = body.querySelector(had); if (el) el.focus({ preventScroll: true }); }
  }

  // Fast (27 Nov): what this device kept draws at once; a fresh copy (when the kept one is older than five
  // minutes, or there is none) replaces it in place only if something changed; with nothing kept, a light
  // placeholder. Once drawn, the range before and after are fetched quietly, so Earlier and Later are instant.
  async function load(fresh = false) {
    keepAddress();
    const mine = ++asked, urls = monthsFor(view, day, span);
    if (fresh) urls.forEach(forget);
    if (view !== 'month') selected = day;
    else if (selected < iso(range()[0]) || selected > iso(range()[1]) || parse(selected).getMonth() !== parse(day).getMonth()) selected = day;
    drawTitle();
    const kept = urls.map(peek);
    const whole = kept.every(Boolean);
    const ek = energyKept(ym(parse(day)));             // the month's load bars, when kept, drawn with it
    if (ek !== undefined) energy = ek && ek.on ? ek : null;
    if (whole) { data = merged(kept.map((k) => k.v)); draw(); }
    else if (!fresh || !data) {
      data = null;
      body.dataset.drawn = '';
      body.replaceChildren(h('div', { class: 'cal-wait' }, loading(view === 'month' ? 'card' : 'rows', view === 'month' ? 1 : 4)));
    }
    if (!whole || kept.some((k) => Date.now() - k.t >= 5 * MIN)) {
      let d;
      try { d = merged(await Promise.all(urls.map(fetchRange))); } catch (e) { d = whole ? null : { error: 'calendar_unavailable' }; }
      if (!alive || mine !== asked) return;
      if (d && !(whole && JSON.stringify(d) === JSON.stringify(data))) {
        const wasWaiting = !data;
        data = d; draw();
        if (wasWaiting) reveal(body.firstElementChild);
      }
    }
    if (!alive || mine !== asked) return;
    if (cardDay && data && !data.error && view === 'month') {     // opened at one day (from Home)
      const k = cardDay; cardDay = '';
      dayCard(k, root.querySelector(`.cal-day[data-day="${k}"]`));
    }
    if (openId && data) {        // opened at one event (from Home): over its day's card when it came with one
      const btn = (card && card.panel.querySelector(`[data-id="${CSS.escape(openId)}"]`)) || body.querySelector(`[data-id="${CSS.escape(openId)}"]`);
      const e = [...(data.events || [])].find((x) => x.id === openId);
      openId = '';
      if (e) details(e, btn);
    }
    if (data && !data.error) { loadEnergy(fresh); ahead(); }
  }
  // Six months either side of the one shown (2 Dec), their events and their load bars, if this device has no
  // fresh copy of them: Earlier and Later, the month picker, and a day stepped over a month's end are drawn from what
  // is here. The window follows as you page; a change forgets them (changed()), and they are asked again.
  function ahead() { aheadOf(parse(day), 6); energyAround(ym(parse(day)), 6); }

  const stepped = (n) => {
    const d = parse(day);
    return iso(view === 'month' ? new Date(d.getFullYear(), d.getMonth() + n, 1) : spanOn(d, span, n));
  };
  const step = (n) => {
    day = stepped(n);
    if (view === 'month') selected = parse(today).getMonth() === parse(day).getMonth() && parse(today).getFullYear() === parse(day).getFullYear() ? today : day;
    load();
  };
  prev.addEventListener('click', () => step(-1));
  next.addEventListener('click', () => step(1));
  todayBtn.addEventListener('click', () => { day = today; selected = today; load(); });
  const scrolled = () => closeJump();
  window.addEventListener('scroll', scrolled, { passive: true });
  for (const t of tabs.children) t.addEventListener('click', () => {
    view = t.dataset.view;
    if (view !== 'month') day = selected || day;
    try { localStorage.setItem(VIEW_KEY, view); } catch (e) { /* fine */ }
    load();
  });
  // On a phone, held and dragged, the round Add goes where you leave it (6 Dec; add-move.js): before the click
  // below, so the release after a hold adds nothing.
  const stillAdd = movableAdd(addBtn, 'calendar');
  addBtn.addEventListener('click', () => editor(null, view === 'month' ? selected : day, addBtn));
  // On a phone, a swipe across the month moves to the next or the last one.
  function swipe(el) {
    let s = null;
    el.addEventListener('touchstart', (e) => { s = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null; }, { passive: true });
    el.addEventListener('touchend', (e) => {
      if (!s) return;
      const t = e.changedTouches[0], dx = t.clientX - s.x, dy = t.clientY - s.y; s = null;
      if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) step(dx < 0 ? 1 : -1);
    }, { passive: true });
  }
  const onKey = (e) => {
    if (e.target.closest('input, textarea, select, .ask-layer')) return;
    if (e.key === 'ArrowLeft' && e.altKey === false && !e.ctrlKey && !e.metaKey && document.activeElement === document.body) step(-1);
    if (e.key === 'ArrowRight' && !e.ctrlKey && !e.metaKey && document.activeElement === document.body) step(1);
  };
  document.addEventListener('keydown', onKey);

  // A birthday or anniversary repeats every year but is changed as one (30 Nov); any other repeating event is
  // changed or cancelled here as a whole series (2 Dec: one made wrongly could not be fixed at all).
  const canChange = (e) => !!(data && (data.can_change || []).includes(e.calendar) && !e.read_only && !e.busy);
  const series = (e) => !!(e && e.repeats && !yearlyOf(e));
  async function changed(what) {
    forgetWhere('/api/v2/calendar?'); forget('/api/v2/home/coming'); forgetEnergy();
    note.textContent = what;
    await load(true);
  }
  async function send(action, payload) {
    const r = await api(`/api/v2/calendar/${action}`, { method: 'POST', body: payload }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    return r && r.ok && !d.error ? { ok: true, d } : { ok: false, message: d.message || 'The calendar could not be reached just now.' };
  }

  // ── A panel: an event in full, or the form ──────────────────────────────────────────────────
  // Its title, and in the top-right corner the one way to close it, ✕ (28 Nov: "the close button is weird").
  // Escape, a tap outside it, or on a phone a swipe down close it too: Logos's one dialog (util.js, 28 Nov).
  function layer(label, opener, ...head) {
    const x = h('button', { type: 'button', class: 'cal-x', 'aria-label': 'Close', title: 'Close', onclick: () => close() }, icon(CLOSE_ICON));
    const { layer: box, panel, close } = dialog({ label, cls: 'cal-panel', opener },
      h('div', { class: 'cal-panel-head' }, h('div', { class: 'cal-panel-title' }, head), x));
    box.classList.add('cal-layer');
    return { panel, close };
  }
  // F52: an event added on a phone has no word on what it takes, so it counts as an outing, a guess; one tap says.
  function guessFix(e, msg, close) {
    if (!energy || !e.energy_guessed || !canChange(e) || e.repeats || noEnergy(e.calendar)) return null;
    return h('div', { class: 'en-fix', role: 'group', 'aria-label': 'What it really is' },
      h('p', { class: 'when' }, 'Counted as an outing: a guess. What kind of plan is it?'),
      h('div', { class: 'en-fix-row' }, TAGS.map(([v, words]) => h('button', { type: 'button', class: 'btn quiet small', 'data-tag': v, onclick: async () => {
        const r = await send('update', { id: e.id, energy: v });
        if (!r.ok) { msg.textContent = r.message; return; }
        close();
        changed(`“${e.title}”: ${TAG_WORDS[v].toLowerCase()}.${r.d && r.d.energy_warning ? ` Heads up: ${r.d.energy_warning}.` : ''}`);
      } }, words))));
  }

  function details(e, opener) {
    const pal = paletteFor(data, me), p = palOf(pal, e);
    const { panel, close } = layer(e.title || 'Event', opener,
      h('span', { class: `dot ${p.cls}`, style: `background:${p.colour}`, 'aria-hidden': 'true' }), h('h2', {}, lockMark(e), e.busy ? 'Busy' : e.title || '(no title)'));
    // Someone else's calendar needs no saying more than whose it is: it simply has no Change or Cancel.
    const why = e.busy ? `Only the time ${e.who} is busy is shared.`
      : CHANGEABLE_KEYS.includes(e.calendar) && !canChange(e) ? 'To change it, ask your agent.' : '';
    const msg = h('p', { class: 'when', role: 'status' });
    const btns = [];
    if (canChange(e)) {
      btns.push(h('button', { type: 'button', class: 'btn', onclick: () => { close(); editor(e, null, opener); } }, 'Change'));
      const bd = yearlyOf(e), nm = bd ? e[bd.field] : '';
      btns.push(h('button', { type: 'button', class: 'btn danger', onclick: async () => {
        if (!(await ask(bd ? { title: `Remove this ${bd.one}?`, text: `${bd.said(nm)} comes off ${ownerOf(e.calendar)} for everyone, every year.`, yes: `Remove ${bd.one}`, danger: true }
          : series(e) ? { title: 'Cancel every one?', text: `“${e.title}” comes off ${e.calendar === 'personal' ? 'your calendar' : p.owner} for everyone, every time it repeats.`, yes: 'Cancel them all', danger: true }
          : { title: e.reminder ? 'Delete this reminder?' : 'Cancel this event?', text: `“${e.title}” comes off ${e.calendar === 'personal' ? 'your calendar' : p.owner} for everyone.`, yes: e.reminder ? 'Delete reminder' : 'Cancel event', danger: true }))) return;
        const r = await send('cancel', { id: e.id });
        if (!r.ok) { msg.textContent = r.message; return; }
        close(); changed(bd ? `${bd.said(nm)} is removed.` : `“${e.title}” is ${e.reminder ? 'deleted' : 'cancelled'}.`);
      } }, bd ? `Remove ${bd.one}` : e.reminder ? 'Delete reminder' : 'Cancel event'));
    }
    // Directions (an agent's request, 30 Nov): Google Maps to the place, in a new tab (on a phone, the Maps app). Only a
    // link the person taps; nothing goes to Google from here.
    // Before a timed event, Maps opens on "Arrive by" its start (3 Dec).
    const route = e.busy ? null : directionsLink(e);
    if (route) {
      btns.push(h('a', { class: 'btn quiet cal-act cal-directions', href: route, target: '_blank', rel: 'noopener', title: 'Directions' }, act('directions', 'Directions')));
    }
    if (!e.busy) btns.push(h('button', { type: 'button', class: 'btn quiet cal-act cal-share', title: 'Share', onclick: (ev) => shareEvent(e, msg, ev.currentTarget.parentNode) }, act('share', 'Share')));
    if (!canChange(e) && !e.busy && data.agent && !(data.can_change || []).length) {
      btns.push(h('a', { class: 'btn quiet', href: `#/chat/${data.agent}`, onclick: () => draftFor(data.agent, `About “${e.title}” on ${dayWords(parse(e.start))}: `) }, 'Ask your agent'));
    }
    panel.append(...[
      h('dl', { class: 'cal-facts' },
        h('dt', {}, e.reminder ? 'Reminder' : 'When'), h('dd', {}, whenLong(e)),
        e.alert != null && !e.reminder ? [h('dt', {}, 'Alert'), h('dd', {}, alertWords(e.alert))] : null,
        e.reminder && e.alert ? [h('dt', {}, 'Alert'), h('dd', {}, alertWords(e.alert))] : null,
        h('dt', {}, 'Calendar'), h('dd', { class: 'cal-owner' }, p.owner),
        e.private ? [h('dt', {}, 'Private'), h('dd', { class: 'cal-private' }, 'Others see only that you are busy')] : null,
        // Who added a Household or Other event (3 Dec): an agent changes it only with that person's OK.
        e.added_by_name ? [h('dt', {}, 'Added by'), h('dd', { class: 'cal-added-by' }, e.added_by_name)] : null,
        e.location ? [h('dt', {}, 'Where'), h('dd', {}, placeOf(e.location))] : null,
        // A birthday with its year (30 Nov): the date of birth in full and the age that day; an anniversary since
        // when and how many years; without a year, neither.
        bornOf(e) ? [h('dt', {}, bornOf(e).label), h('dd', {}, bornOf(e).date), h('dt', {}, bornOf(e).ageLabel), h('dd', {}, bornOf(e).age)] : null,
        energy && e.energy && !e.busy && !noEnergy(e.calendar) ? [h('dt', {}, 'Energy'), h('dd', { class: 'cal-energy' }, `${TAG_WORDS[e.energy] || e.energy}${e.energy_guessed ? ' (a guess)' : ''}`)] : null,
        series(e) ? [h('dt', {}, 'Repeats'), h('dd', {}, everyWords(e.rule, e.every || 1))] : null,
        yearlyOf(e) && !bornOf(e) ? [h('dt', {}, 'Repeats'), h('dd', {}, 'Every year')] : null,
        e.notes ? [h('dt', {}, 'Notes'), h('dd', { class: 'cal-notes' }, e.notes)] : null),
      why ? h('p', { class: 'when' }, why) : null, guessFix(e, msg, close), msg,
      btns.length ? h('div', { class: 'row' }, btns) : null].filter(Boolean));
    focusIfKeyboard(panel.querySelector('.row button, .row a') || panel.querySelector('.cal-x'));
  }

  // ── Add or change one ──────────────────────────────────────────────────────────────────────
  // Only ever the calendars this person can change: theirs, the household's, and (30 Nov) the own calendars of
  // the other people in their household. The calendar service decides which; can_change says.
  function editor(e, onDay, opener, kind = 'event') {
    if (!data || data.error) return;
    const all_ = data.can_change || [];
    if (!all_.length) {                        // no agent of their own with their calendar: the words go to its chat
      if (!data.agent) { note.textContent = 'There is no agent to add it for you.'; return; }
      draftFor(data.agent, `Add an event on ${dayWords(parse(onDay || day))}: `);
      location.hash = `#/chat/${data.agent}`;
      return;
    }
    // A birthday stays a birthday, an anniversary an anniversary; an event never becomes either (30 Nov:
    // birthdays from the Calendar screen; 30 Nov: anniversaries in their own calendar).
    const y0 = yearlyOf(e), bday0 = !!y0;
    const can = e ? all_.filter((k) => (bday0 ? k === e.calendar : !YEARLY[k])) : all_;
    const title0 = bday0 ? e[y0.field] : e ? e.title : '';
    // An event or a reminder (2 Dec): + opens an event, with a switch at the top for a reminder (a title, a day
    // and time, repeat and the calendar; never counted in the energy budget). A reminder stays a reminder when changed.
    let rem = !!(e && e.reminder);
    // Keep days free (2 Dec: from Settings to here): a third kind when your energy budget is on; days only,
    // in your own calendar, as a rest day the budget keeps clear.
    let rest = !e && kind === 'rest' && !!energy;
    const headOf = () => (bday0 ? `Change ${y0.one}` : e ? (rem ? 'Change reminder' : 'Change event') : rest ? 'Keep days free' : rem ? 'Add a reminder' : 'Add an event');
    const head0 = headOf();
    let headEl = null, close = null;      // the form sheet's, once it is open (below)
    const allDay0 = e ? !!e.all_day : false;
    const md0 = e ? String(e.start).slice(5, 10) : '';
    const startDay = bday0 ? (e[y0.year] ? `${e[y0.year]}-${md0}` : String(e.start).slice(0, 10)) : e ? String(e.start).slice(0, 10) : onDay || day;
    const [from0, to0] = defaultTimes(startDay, today);
    const endDay = e && !bday0 ? (e.all_day ? iso(add(parse(e.end || e.start), e.end ? -1 : 0)) : String(e.end || e.start).slice(0, 10)) : startDay;
    const f = {
      title: h('input', { type: 'text', id: 'cal-f-title', maxlength: '200', required: true, value: title0, autocomplete: 'off', placeholder: 'Title', 'aria-label': 'Title' }),
      calendar: h('select', { id: 'cal-f-cal', 'aria-label': 'Calendar', disabled: can.length < 2 ? true : null },
        can.map((k) => h('option', { value: k, selected: e ? e.calendar === k : k === 'personal' ? true : null },
          ownerOf(k, ((data.calendars || []).find((c) => c.key === k) || {}).name)))),
      allDay: h('input', { type: 'checkbox', id: 'cal-f-allday', checked: allDay0 ? true : null }),
      noYear: h('input', { type: 'checkbox', id: 'cal-f-noyear', checked: bday0 && !e[y0.year] ? true : null }),
      date: h('input', { type: 'date', id: 'cal-f-date', required: true, value: startDay, 'aria-label': 'Starts on' }),
      from: h('input', { type: 'time', id: 'cal-f-from', value: e && !e.all_day ? timeOf(e.start) : from0, 'aria-label': 'Starts at' }),
      to: h('input', { type: 'time', id: 'cal-f-to', value: e && !e.all_day ? timeOf(e.end) : to0, 'aria-label': 'Ends at' }),
      endDate: h('input', { type: 'date', id: 'cal-f-enddate', value: endDay, 'aria-label': 'Ends on' }),
      location: h('input', { type: 'text', id: 'cal-f-where', maxlength: '300', value: e ? e.location || '' : '', autocomplete: 'off', placeholder: 'Location', 'aria-label': 'Location' }),
      notes: h('textarea', { id: 'cal-f-notes', rows: '3', maxlength: '1000', placeholder: 'Notes', 'aria-label': 'Notes' }, e ? e.notes || '' : ''),
      // Any event, in any calendar you may change, can repeat every week (2 Dec), month or year (1 Dec). A
      // repeating one is changed here as a whole (2 Dec); a birthday or anniversary has its own calendar instead.
      repeat: h('select', { id: 'cal-f-repeat', 'aria-label': 'Repeat' },
        h('option', { value: '' }, "Don't repeat"),
        series(e) && e.rule === 'daily' ? h('option', { value: 'daily' }, 'Every day') : null, h('option', { value: 'weekly' }, 'Every week'),
        h('option', { value: 'monthly' }, 'Every month'),
        h('option', { value: 'yearly' }, 'Every year'),
        h('option', { value: 'custom' }, 'Custom…')),
      // Custom (4 Dec): every so many days, weeks, months or years ("every 3 months")
      everyNum: h('input', { type: 'number', id: 'cal-f-every-n', min: '1', max: '99', value: '2', inputmode: 'numeric', 'aria-label': 'Every how many' }),
      everyUnit: h('select', { id: 'cal-f-every-unit', 'aria-label': 'Days, weeks, months or years' },
        ...Object.entries(UNIT).map(([k, w]) => h('option', { value: k }, `${w}s`))),
      // An alert on the phone before it starts (2 Dec): off by default; 10 min, 30 min, 1 hour or your own.
      alert: h('input', { type: 'checkbox', id: 'cal-f-alert', role: 'switch', checked: e && e.alert != null ? true : null }),
      // min 0 (4 Dec): "At the start" is 0, what every reminder has; with min 1 the browser held the form back for a
      // field out of sight, and Save did nothing at all (a reminder could not be changed)
      alertNum: h('input', { type: 'number', id: 'cal-f-alert-n', min: '0', max: '999', value: '5', inputmode: 'numeric', 'aria-label': 'How many' }),
      alertUnit: h('select', { id: 'cal-f-alert-unit', 'aria-label': 'Minutes or hours' },
        h('option', { value: '1' }, 'minutes'), h('option', { value: '60' }, 'hours')),
    };
    const alert0 = e && e.alert != null ? Number(e.alert) : null;
    const alertPick = h('div', { class: 'cal-alert-pick', role: 'radiogroup', 'aria-label': 'When to alert', hidden: true },
      ...[...ALERT_CHOICES.map((m) => [String(m), alertWords(m).replace(' before', '').replace('mins', 'min')]), ['custom', 'Custom']]
        .map(([v, words]) => h('label', { class: 'chip cal-alert-chip' },
          h('input', { type: 'radio', name: 'cal-f-alert-when', value: v, class: 'visually-hidden' }), words)));
    const custom = h('div', { class: 'cal-alert-custom', hidden: true }, f.alertNum, f.alertUnit, h('span', { class: 'when' }, 'before'));
    const choice = () => (alertPick.querySelector('input:checked') || {}).value || '';
    const pickAlert = (v) => { for (const r of alertPick.querySelectorAll('input')) r.checked = r.value === v; };
    if (alert0 !== null && ALERT_CHOICES.includes(alert0)) pickAlert(String(alert0));
    else if (alert0 !== null) {
      pickAlert('custom');
      const hours = alert0 >= 60 && alert0 % 60 === 0;
      f.alertNum.value = String(hours ? alert0 / 60 : alert0); f.alertUnit.value = hours ? '60' : '1';
    } else pickAlert('30');
    const alertValue = () => {
      if (!f.alert.checked) return null;
      if (choice() !== 'custom') return Number(choice() || 30);
      const n = Math.max(0, Math.min(999, parseInt(f.alertNum.value, 10) || 0));
      return n * Number(f.alertUnit.value || 1);
    };
    const alertSaid = h('span', { class: 'cal-alert-words' });
    const syncAlert = () => {
      alertPick.hidden = !f.alert.checked;
      custom.hidden = !f.alert.checked || choice() !== 'custom';
      alertSaid.textContent = f.alert.checked ? alertWords(alertValue()) : 'Alert';
      for (const l of alertPick.querySelectorAll('label')) l.classList.toggle('on', l.querySelector('input').checked);
    };
    for (const el of [f.alert, f.alertNum, f.alertUnit]) el.addEventListener('input', syncAlert);
    f.alert.addEventListener('change', syncAlert);
    alertPick.addEventListener('change', syncAlert);
    const repeatSay = () => {
      for (const o of f.repeat.options) o.textContent = repeatWords(o.value, f.date.value);
    };
    // The form as an agent laid it out (2 Dec): no labels over the fields but placeholders and an icon at the left of
    // each line; the calendar with All day beside it; the start (day, time) → the end (day, time). A birthday or an
    // anniversary keeps its own labelled fields ("Whose birthday", the date, "Year of birth not known").
    const line = (ico, ...kids) => h('div', { class: 'cal-line' }, h('span', { class: 'cal-line-ico', 'aria-hidden': 'true' }, icon(ico)), ...kids);
    const kindBtn = (v, words) => h('button', { type: 'button', class: 'chip cal-kind-btn', role: 'radio', 'data-kind': v,
      onclick: () => { rem = v === 'reminder'; rest = v === 'rest'; sync(); if (part) part.changed(); } }, words);
    const kinds = e ? null : h('div', { class: 'cal-kind', role: 'radiogroup', 'aria-label': 'What to add' },
      kindBtn('event', 'Event'), kindBtn('reminder', 'Reminder'), energy ? kindBtn('rest', 'Keep free') : null);
    const restSaid = h('p', { class: 'when cal-rest-said', hidden: true },
      'You are told if something lands on it.');
    const titleWord = h('span', { class: 'cal-yearly-only' });
    const titleLabel = h('label', { class: 'field-label cal-title-label', for: 'cal-f-title' }, titleWord, f.title);
    const dayWord = h('span', {}, 'Day');
    const dayLabel = h('label', { class: 'field-label', for: 'cal-f-date' }, dayWord);
    const startCol = h('div', { class: 'cal-when-col' }, f.date, f.from);
    const endCol = h('div', { class: 'cal-when-col' }, f.endDate, f.to);
    const arrow = h('span', { class: 'cal-when-arrow', 'aria-hidden': 'true' }, icon(FORM_ICONS.arrow));
    const whenLine = line(ICONS.clock, h('div', { class: 'cal-when' }, startCol, arrow, endCol));
    const times = { set hidden(v) { f.from.hidden = v; f.to.hidden = v; } };     // the times go for an all-day event
    const ends = endCol;
    const endWord = { set textContent(v) { f.endDate.setAttribute('aria-label', v); } };
    const allDayRow = h('label', { class: 'cal-check', for: 'cal-f-allday' }, f.allDay, 'All day');
    const noYearWord = h('span', {}, 'Year of birth not known');
    const noYearRow = h('label', { class: 'cal-check', for: 'cal-f-noyear' }, f.noYear, noYearWord);
    // How it repeats, as "monthly:3": the choice in the list, or Custom with its number and unit. One that repeats
    // every 3 months opens as Custom, 3, months (4 Dec: it read "Every month").
    const everyN = () => Math.max(1, Math.min(99, parseInt(f.everyNum.value, 10) || 1));
    const repeatNow = () => (f.repeat.value === 'custom' ? `${f.everyUnit.value}:${everyN()}` : f.repeat.value ? `${f.repeat.value}:1` : '');
    if (series(e) && (e.every || 1) > 1 && UNIT[e.rule]) { f.repeat.value = 'custom'; f.everyNum.value = String(e.every); f.everyUnit.value = e.rule; }
    else if (series(e)) f.repeat.value = e.rule || '';
    const rule0 = series(e) ? repeatNow() : '';
    const everyRow = h('div', { class: 'cal-alert-custom cal-every', hidden: true }, h('span', { class: 'when' }, 'Every'), f.everyNum, f.everyUnit);
    const syncEvery = () => {
      everyRow.hidden = f.repeat.value !== 'custom';
      for (const o of f.everyUnit.options) o.textContent = UNIT[o.value] + (everyN() === 1 ? '' : 's');
    };
    for (const el of [f.repeat, f.everyNum]) el.addEventListener('input', syncEvery);
    f.repeat.addEventListener('change', syncEvery);
    const repeatNote = h('span', { class: 'when cal-repeat-note', hidden: !series(e) }, 'A change here is made to every one.');
    const repeats = line(FORM_ICONS.repeat, h('div', { class: 'cal-line-body' }, f.repeat, everyRow, repeatNote));
    const alerts = line(ICONS.bell, h('div', { class: 'cal-line-body' },
      h('label', { class: 'cal-check cal-alert-toggle', for: 'cal-f-alert' }, f.alert, alertSaid), alertPick, custom));
    const where = line(FORM_ICONS.pin, f.location);
    // Private (an event of your own calendar only: in Household, Other and Birthdays an event is for everyone, and an
    // event type has its own people): the others of the household see a "Busy" block, nothing else.
    const private0 = !!(e && e.private);
    f.private = h('input', { type: 'checkbox', id: 'cal-f-private', checked: private0 ? true : null });
    const privTip = tip('Private', 'Others see only that you are busy.');
    const privateRow = line(LOCK, h('div', { class: 'cal-line-body' },
      h('div', { class: 'cal-private-line' }, h('label', { class: 'cal-check', for: 'cal-f-private' }, f.private, 'Private'), privTip.btn), privTip.more));
    const notes = line(FORM_ICONS.note, f.notes);
    const yearly = () => YEARLY[f.calendar.value] || null;
    const isBday = () => !!yearly();
    const sync = () => {
      const b = isBday(), y = yearly();
      titleWord.textContent = y ? y.ask : '';
      titleWord.hidden = !b;
      f.title.placeholder = y ? y.hint || '' : 'Title';
      dayWord.textContent = y ? y.day : 'Day';
      if (y) noYearWord.textContent = y.noYear;
      if (b && f.date.parentNode !== dayLabel) dayLabel.append(f.date);
      if (!b && f.date.parentNode !== startCol) startCol.prepend(f.date);
      for (const el of [allDayRow, where, notes, repeats, alerts, whenLine]) el.hidden = b;
      dayLabel.hidden = !b;
      noYearRow.hidden = !b;
      times.hidden = b || f.allDay.checked;
      // A reminder: its day and time only; no end, all day, place, notes or alert (it rings at its time). Its calendar
      // is yours, another person's of the household, Household or Other: never Birthdays or Anniversaries (2 Dec).
      for (const o of f.calendar.options) { const no = rem && !!YEARLY[o.value]; o.hidden = no; o.disabled = no; }
      if (rem && YEARLY[f.calendar.value]) { f.calendar.value = can.includes('personal') ? 'personal' : can.find((k) => !YEARLY[k]) || ''; return sync(); }
      const r = rem && !b;
      if (r) { f.from.hidden = false; f.to.hidden = true; }
      endCol.hidden = r; arrow.hidden = r;
      for (const el of [allDayRow, where, notes, alerts]) if (r) el.hidden = true;
      privateRow.hidden = b || r || rest || f.calendar.value !== 'personal';
      if (part) part.el.hidden = b || r || noEnergy(f.calendar.value);
      // Keep free: a title (Rest day unless given), its first and last day; nothing else, in your own calendar.
      restSaid.hidden = !rest;
      if (rest) {
        if (f.calendar.value !== 'personal' && can.includes('personal')) f.calendar.value = 'personal';
        f.calendar.hidden = true; f.from.hidden = true; f.to.hidden = true; endCol.hidden = false; arrow.hidden = false;
        for (const el of [allDayRow, where, notes, repeats, alerts, privateRow]) el.hidden = true;
        if (part) part.el.hidden = true;
        f.title.placeholder = 'Rest day';
        f.endDate.setAttribute('aria-label', 'Last day');
      } else f.calendar.hidden = false;
      f.title.required = !rest;
      const kindNow = rest ? 'rest' : rem ? 'reminder' : 'event';
      if (kinds) for (const k of kinds.children) { const on = k.dataset.kind === kindNow; k.classList.toggle('on', on); k.setAttribute('aria-checked', String(on)); }
      if (headEl) headEl.textContent = headOf();
      if (!rest) endWord.textContent = f.allDay.checked ? 'Last day' : 'Ends on';
      repeatSay();
      syncEvery();
      syncAlert();
    };
    // F52: with your energy budget on, what kind of plan it is (kept in the event), and a warning
    // before saving when it would go over. Never for a birthday or an anniversary; never stops a save.
    const when = () => {
      if (rem) return { start: `${f.date.value} ${f.from.value || '09:00'}` };
      const all = f.allDay.checked;
      const last = validDay(f.endDate.value) && f.endDate.value > f.date.value ? f.endDate.value : f.date.value;
      const toDay = last === f.date.value && f.to.value && f.to.value <= (f.from.value || '') ? iso(add(parse(f.date.value), 1)) : last;
      const out = { start: all ? f.date.value : `${f.date.value} ${f.from.value || '09:00'}`, end: all ? last : `${toDay} ${f.to.value || f.from.value}` };
      if (!all && !f.to.value && last === f.date.value) delete out.end;
      return out;
    };
    const part = energy && !bday0 ? formPart({ e,
      check: async (v) => {
        if (isBday() || rem || !validDay(f.date.value)) return null;
        const body = { calendar: f.calendar.value, ...when(), energy: v.energy, ...(e ? { id: e.id } : {}) };
        const r = await api('/api/v2/calendar/energy/check', { method: 'POST', body }).catch(() => null);
        return r && r.ok ? r.json().catch(() => null) : null;
      } }) : null;
    // Switching kind: a timed event starts and ends on its first day unless another end day is picked.
    f.allDay.addEventListener('change', () => { if (!f.allDay.checked) f.endDate.value = f.date.value; sync(); });
    f.calendar.addEventListener('change', sync);
    // A new first day moves the last day with it, so the event stays as long as it was (4 Dec: 23rd to 25th, start moved
    // to the 21st, ends the 23rd; one day stays one day). Typing a date fires this at each digit: every valid step moves the end.
    let dateWas = f.date.value;
    f.date.addEventListener('change', () => {
      if (!validDay(f.date.value)) return;
      f.endDate.value = endDayAfterNewStart(dateWas, f.date.value, f.endDate.value);
      dateWas = f.date.value; repeatSay();
    });
    let fromWas = f.from.value;
    f.from.addEventListener('change', () => {
      const sameDay = !validDay(f.endDate.value) || f.endDate.value <= f.date.value;
      if (f.from.value && f.to.value && sameDay) f.to.value = endAfterNewStart(fromWas, f.from.value, f.to.value);
      // Ending on a later day: the end moves by as much as the start did, over midnight to the next or the previous day (4 Dec).
      else if (f.from.value && f.to.value && fromWas) {
        const mins = (t) => +t.slice(0, 2) * 60 + +t.slice(3, 5);
        const end = mins(f.to.value) + mins(f.from.value) - mins(fromWas), over = Math.floor(end / 1440), t = end - over * 1440;
        if (over) f.endDate.value = iso(add(parse(f.endDate.value), over));
        f.to.value = `${pad(Math.floor(t / 60))}:${pad(t % 60)}`;
      }
      if (f.from.value) fromWas = f.from.value;
    });
    if (part) {
      for (const el of [f.calendar, f.allDay, f.date, f.from, f.to, f.endDate]) el.addEventListener('change', () => { part.el.hidden = isBday() || rem || rest || noEnergy(f.calendar.value); part.changed(); });
      part.changed();
    }
    const msg = h('p', { class: 'when', role: 'status' });
    sync();
    // A form sheet (util.js; 3 Dec): Cancel and Save (Add) always in view, on top on a phone and bottom right on a
    // desktop. A change: Save greyed until something changed. A new one: Add as soon as it has a title (a free day needs
    // none). Closing with changes asks first.
    const submit = async () => {
      const all = f.allDay.checked, b = isBday();
      const y = yearly();
      if (rest) {
        const a = f.date.value, z = f.endDate.value && f.endDate.value >= a ? f.endDate.value : a;
        if (!validDay(a)) { msg.textContent = 'Pick a day.'; return false; }
        msg.textContent = 'Saving…';
        const rr = await api('/api/v2/calendar/energy/rest', { method: 'POST', body: { start: a, end: z, title: f.title.value.trim() } }).catch(() => null);
        const d = rr ? await rr.json().catch(() => ({})) : {};
        if (!rr || !rr.ok || d.error) { msg.textContent = d.message || 'That did not save just now.'; return false; }
        close(); day = a; selected = day;
        changed(`Kept free: ${a === z ? a : `${a} to ${z}`}. It is in your calendar, striped.`);
        return true;
      }
      if (!f.title.value.trim()) { msg.textContent = y ? y.empty : 'Give it a title.'; return false; }
      if (!validDay(f.date.value)) { msg.textContent = 'Pick a day.'; return false; }
      let payload;
      if (b) {
        payload = { title: f.title.value.trim(), start: f.noYear.checked ? f.date.value.slice(5) : f.date.value };
      } else {
        // Timed: a "To" at or before "From" on the same day is the next morning (a late evening out).
        payload = rem ? { title: f.title.value.trim(), ...when(), ...(e ? {} : { reminder: 'true' }) }
          : { title: f.title.value.trim(), location: f.location.value.trim(), notes: f.notes.value.trim(), ...when() };
        // A series: its rule is sent only when changed (so its days and end are kept), "none" to stop it repeating,
        // and which one was opened, so the others move with it (2 Dec).
        const [kind, n] = repeatNow().split(':');
        if (series(e)) {
          if (repeatNow() !== rule0) payload.repeat = kind || 'none';
          payload.occurrence = e.start;
        } else if (kind) payload.repeat = kind;
        if (payload.repeat && payload.repeat !== 'none' && Number(n) > 1) payload.every = n;
        // Sent only when it changed: an alert set on a phone (one Logos does not read) is never wiped by a save here.
        const al = alertValue();
        if (!rem && al !== (e ? alert0 : null)) payload.alert = al === null ? 'none' : String(al);
        // Private: only in your own calendar, and only when it changed. Moving a private event to another calendar makes it
        // public there, so that is asked first, never done quietly.
        if (!rem) {
          if (f.calendar.value === 'personal') { if (f.private.checked !== private0) payload.private = f.private.checked ? 'true' : 'false'; }
          else if (private0 && e && f.calendar.value !== e.calendar) {
            const where = ownerOf(f.calendar.value);
            if (!(await ask({ title: 'Make it public?', text: `This makes it visible to everyone who sees ${where}.`, yes: 'Move it' }))) return false;
            payload.private = 'false';
          }
        }
        if (part && !rem && !noEnergy(f.calendar.value)) {
          const v = part.value();
          if (v.energy && (part.touched() || !e)) payload.energy = v.energy;
        }
      }
      if (e) { payload.id = e.id; if (f.calendar.value !== e.calendar) payload.calendar = f.calendar.value; } else payload.calendar = f.calendar.value;
      msg.textContent = e ? 'Saving…' : 'Adding…';
      const r = await send(e ? 'update' : 'add', payload);
      if (!r.ok) { msg.textContent = r.message; return false; }
      // Private is kept only when the calendar's answer says so (an older service, during an update, saves without it).
      const kept = payload.private !== 'true' || !!(r.d && ((r.d.added || r.d.updated || {}).private));
      close();
      if (!b) { day = f.date.value; selected = day; }
      const rep = r.d && ((r.d.added || r.d.updated || {}).repeats);
      const heads = (rep ? ` It repeats ${rep}.` : '') + (r.d && r.d.energy_warning ? ` Heads up: ${r.d.energy_warning}.` : '');
      changed((b ? `${y.said(payload.title)} is in ${ownerOf(f.calendar.value)}.`
        : e ? (payload.calendar ? `“${payload.title}” is in ${payload.calendar === 'personal' ? 'your calendar' : ownerOf(payload.calendar)} now.` : `“${payload.title}” is changed.`) : `“${payload.title}” is in ${f.calendar.value === 'personal' ? 'your calendar' : ownerOf(f.calendar.value)}.`) + heads + (kept ? '' : ' It is NOT private: the calendar is updating. Open it and tick Private again in a minute.'));
      return true;
    };
    const kind0 = rest ? 'rest' : rem ? 'reminder' : 'event';
    const fs = formSheet({ title: head0, save: e ? 'Save' : 'Add', cls: 'cal-panel cal-editor', opener: opener || addBtn,
      body: h('div', { class: 'cal-form' }, kinds, restSaid, titleLabel,
        h('div', { class: 'cal-form-row cal-cal-row' }, f.calendar, allDayRow),
        dayLabel, noYearRow,
        whenLine, where, repeats, alerts, privateRow, part ? part.el : null, notes,
        part ? part.warn : null, msg),
      ready: e ? null : () => rest || !!f.title.value.trim(),
      changed: () => (rest ? 'rest' : rem ? 'reminder' : 'event') !== kind0 || !!(part && part.touched()),
      onSave: submit });
    close = fs.close;
    headEl = fs.panel.querySelector('.fs-head h2');
    // Kind and energy buttons change no field: Save is looked at again after them.
    fs.panel.addEventListener('click', () => setTimeout(fs.refresh, 0));
    focusIfKeyboard(f.title);
  }

  // ── Drafts (C6) ──────────────────────────────────────────────────────────────────────────────────────────
  async function loadDrafts() {
    const d = await getJSON('/api/v2/calendar/drafts').catch(() => null);
    if (!alive) return;
    if (!d || d.error) { draftsBox.hidden = true; return; }
    drawDrafts(d);
    if (toDrafts) {
      toDrafts = false;
      if (draftsBox.hidden) note.textContent = 'Nothing is waiting to be added.';
      else { draftsBox.scrollIntoView({ block: 'start', behavior: 'smooth' }); draftsBox.focus({ preventScroll: true }); }
    }
  }
  async function draftDo(path, body, done) {
    const r = await api(path, { method: 'POST', body: body || {} }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok || out.error) { note.textContent = out.message || 'The calendar could not be reached just now.'; return; }
    await changed(done(out));
    loadDrafts();
    window.dispatchEvent(new Event('logos:notify-changed'));     // the bell's number at once
  }
  function drawDrafts(d) {
    const open = d.drafts || [], auto = d.added_on_their_own || [], trusted = d.trusted_senders || [];
    const from = (x) => [x.source, x.sender].filter(Boolean).join(' · ');
    // A change (4 Dec): a later email moves an event already in the calendar, and you did not let such changes in on
    // their own (Settings › Email): the new time, the old one under it, and Change / Discard.
    const card = (x) => h('div', { class: `cal-draft card${x.replaces ? ' cal-draft-change' : ''}`, 'data-draft': x.id },
      h('div', { class: 'cal-draft-what' },
        h('strong', {}, x.replaces ? `Change “${x.title}”?` : x.title),
        h('span', { class: 'when' }, `${x.replaces ? 'Now ' : ''}${whenLong({ ...x, end: x.end || '' })} · ${ownerOf(x.calendar)}`),
        x.replaces && x.was && x.was.start ? h('span', { class: 'when cal-draft-was' }, `Was ${whenLong({ ...x, start: x.was.start, end: x.was.end || '' })}`,
          x.was.location && x.was.location !== x.location ? [', ', placeOf(x.was.location)] : null) : null,
        x.location ? h('span', { class: 'when' }, placeOf(x.location)) : null,
        from(x) ? h('span', { class: 'when cal-draft-from' }, `From ${from(x)}`) : null),
      h('div', { class: 'row' },
        h('button', { type: 'button', class: 'btn small', onclick: () => draftDo(`/api/v2/calendar/drafts/${x.id}/accept`, {},
          (o) => o.note || `“${x.title}” is in ${x.calendar === 'personal' ? 'your calendar' : ownerOf(x.calendar)}.`) }, x.replaces ? 'Change it' : 'Add'),
        h('button', { type: 'button', class: 'btn small quiet', onclick: () => draftDo(`/api/v2/calendar/drafts/${x.id}/discard`, {},
          () => `“${x.title}” is thrown away.`) }, 'Discard')));
    draftsBox.replaceChildren(...[
      open.length ? h('h2', { class: 'label' }, (() => { const word = open.every((x) => x.replaces) ? 'To change?' : 'To add?';
        return open.length === 1 ? word : `${word} (${open.length})`; })()) : null,
      ...open.map(card),
    ].filter(Boolean));
    addedNow = { auto, trusted, after: d.trust_after || 3 };
    draftsBox.hidden = !draftsBox.childElementCount;
  }

  state.refresh = () => { loadDrafts(); return load(true); };
  loadDrafts();
  await load();
  return () => { alive = false; stillAdd(); closeJump(); window.removeEventListener('scroll', scrolled); phone.removeEventListener('change', onPhone); keySize.disconnect(); placeNav(); document.removeEventListener('keydown', onKey); if (card) card.close(); for (const l of document.querySelectorAll('.cal-layer')) l.remove(); };
}

// ── Home's Month widget (27 Nov): this month small; a tap opens the Calendar. Full: today's events under it;
// Compact: the month and its dots only. A size change redraws from what is on screen, asking nothing again. ──
export function monthWidget({ compact = () => false } = {}) {
  const box = h('div', { class: 'cal-mini-box' });      // its placeholder only once it is on Home
  const sec = h('section', { class: 'home-month', 'aria-label': 'Month' },
    h('h2', { class: 'label' }, h('a', { class: 'label-link', href: '#/calendar' }, 'Month')), box);
  let me = '', last = null;
  function draw(d) {
    last = d;
    if (!d || d.error) { box.replaceChildren(none(d && d.error === 'no_calendar' ? 'No calendar yet.' : 'The calendar could not be read just now.')); return; }
    const small = compact();
    const now = new Date(), today = iso(now);
    const pal = paletteFor(d, me), map = byDay(d, loadHidden());
    const todays = map.get(today) || [];
    box.replaceChildren(...[
      ...miniMonth(now, map, pal, { today }),
      small ? null : h('h3', { class: 'sub-label' }, 'Today'),
      small ? null : todays.length ? h('div', { class: 'home-list home-agenda' }, todays.slice(0, 4).map((e) => h('a', { class: 'home-row home-line', href: `#/calendar/day/${today}/${encodeURIComponent(e.id || '')}` },
        h('span', { class: 'home-time' }, e.all_day || String(e.start).slice(0, 10) !== today ? 'All day' : timeOf(e.start)),
        h('span', { class: 'dot', style: `background:${(pal[e.calendar] || {}).colour || 'var(--muted)'}`, 'aria-hidden': 'true' }),
        h('span', { class: 'home-title' }, e.busy ? 'Busy' : e.title),
        h('span', { class: 'home-meta' }, e.busy ? e.who : palOf(pal, e).owner)))) : none('Nothing today.')].filter(Boolean));
  }
  return {
    sec,
    show(username) {
      me = username || me;
      if (!box.childElementCount) box.replaceChildren(loading('rows', 3));
      const url = urlOf(rangeOf('month', iso(new Date()))), k = peek(url);
      if (k) draw(k.v);
      if (k && Date.now() - k.t < 5 * MIN) return Promise.resolve();
      return fetchRange(url).then((d) => { if (!k || JSON.stringify(d) !== JSON.stringify(k.v)) draw(d); })
        .catch(() => { if (!k) draw({ error: 'calendar_unavailable' }); }); },
    // Drawn again from what it last had (the size switch); asks only if it has nothing yet.
    redraw() { if (last) draw(last); else this.show(); },
  };
}
