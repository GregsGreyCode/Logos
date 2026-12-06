// Home (S6.11): the first screen. What needs you, today's calendar, what the agents did, and an
// ask box that hands the question to Chat.
import * as G from './home-grid.js';
import { swr, forget, peek, clearAll } from './cache.js';
import { widget as homelabWidget, BAND, setupSheet } from './widgets.js';
import { createRecorder } from './voice.js';
import * as mx from './mx.js';
import { h, api, getJSON, when, none, loading, aiState, reveal, icon, ICONS, newLineKey, isAdmin, sheet } from './util.js';
import { getPref, setPref } from './prefs.js';
import { phoneMode, setPhoneMode, desktopOrder, desktopSize, ownList, phoneList, saveOwn, clonedList, PHONE_MAX, ONE_SIZE, addAskOnce } from './phone-layout.js';
import { requestCard, typing } from './noticeboard.js';
import { unreadFromAgents } from './notify.js';
import { monthWidget, ownerOf, dotFor } from './calendar.js';
import { keepDraft } from './drafts.js';

const DAY = { weekday: 'long', day: 'numeric', month: 'long' };
const ASK_KEY = 'logos-ask';           // Chat picks the question up from here and sends it
const SEEN_KEY = 'logos-home-last';    // the last Home seen on this device, drawn at once while the new one loads

// An event on Home opens the Calendar at its day, with it open (27 Nov).
const calHref = (e) => `#/calendar/day/${String(e.start || '').slice(0, 10)}${e.id ? `/${encodeURIComponent(e.id)}` : ''}`;
// "2026-11-19 10:30" -> "10:30"; an all-day event shows "All day".
const timeOf = (e) => (e.all_day ? 'All day' : String(e.start || '').slice(11, 16));

export async function homeView(root, rest, state) {
  let alive = true, timer = null, painted = false;
  const doing = {};
  const opened = {};                 // which requests Home shows unfolded, kept across repaints
  const waitingBox = h('div', { class: 'stack home-waiting' }, loading());
  const todayBox = h('div', { class: 'home-days' }, loading('rows', 4));
  const statusWords = h('p', { class: 'when home-status', hidden: true, id: 'home-status-words' });
  const waitingLabel = h('h2', { class: 'label' }, 'Waiting on you');
  // Hidden until it is known that something waits: usually nothing does, so no placeholder that then vanishes.
  const waitingSec = h('section', { 'aria-label': 'Waiting on you', hidden: true }, waitingLabel, waitingBox);
  // 22 Nov: the figures (agents working, AI speed, queue) left Home; they are for whoever runs
  // Logos (Models), not for the day. In their place, what helps every person as much as the admin: what is next,
  // and the messages from your agents and groups you have not read.
  const nextUp = h('div', { class: 'home-next', hidden: true });
  const msgBox = h('div', { class: 'home-msgs' });
  const msgSec = h('section', { class: 'home-messages', 'aria-label': 'Messages', hidden: true },
    h('h2', { class: 'label' }, 'Messages'), msgBox);
  let msgRows = [];
  async function showMessages() {
    let items = [];
    try {
      const agents = (await getJSON('/api/v2/agents')).agents || [];
      items = (await unreadFromAgents(agents)).sort((a, b) => b.ts - a.ts);
    } catch (e) { return; }
    if (!alive) return;
    // One row per chat (its newest unread message), at most three.
    const seen = new Set();
    msgRows = items.filter((i) => { const k = i.link.split('?')[0]; return !seen.has(k) && seen.add(k); }).slice(0, 3);
    drawMessages();
  }
  // Compact: who and when, without the message's first words.
  function drawMessages() {
    const compact = compactOf('messages');
    // The chat open in another window (mx.js): a quiet line here instead of the bar, which is for the chat's screens (2 Dec).
    const away = mx.elsewhere() ? h('p', { class: 'when home-msg-elsewhere', role: 'status' }, `${mx.elsewhereWords()} · `,
      h('button', { type: 'button', class: 'linkish', onclick: (e) => { e.target.disabled = true; mx.useHere(); } }, 'Use here')) : null;
    msgSec.hidden = !msgRows.length && !away;
    msgBox.replaceChildren(...msgRows.map((i) => h('a', { class: 'home-msg', href: i.link },
      h('span', { class: 'home-msg-head' }, h('strong', {}, i.title), h('span', { class: 'when' }, when(i.ts))),
      compact ? null : h('span', { class: 'home-msg-text' }, i.text))), ...(away ? [away] : []));
  }
  // "Next · 15:00 Call Jo · in 40 min": the next timed event today, while it is still to come.
  // Compact (28 Nov: it showed "null" and was not a good compact version) is one line: the event's calendar colour,
  // the time, the title (cut short with … if it must be) and how long in a word ("40 min"). When today has nothing more,
  // Compact says what is next instead of disappearing: tomorrow's first event ("Tomorrow 09:00 Standup"), else "Nothing
  // more today". Full keeps its own look and stays out of the way when nothing is coming.
  function showNext(today) {
    const now = new Date();
    const events = today && !today.error && Array.isArray(today.events) ? today.events : [];
    const at = (e) => new Date(String(e.start).replace(' ', 'T'));
    const next = events.filter((e) => !e.all_day && String(e.start).startsWith(today.date))
      .map((e) => ({ e, at: at(e) })).filter((x) => x.at > now)
      .sort((a, b) => a.at - b.at)[0];
    const compact = compactOf('next');
    nextUp.classList.toggle('compact', compact);
    const dot = (e) => dotFor(today && today.listed, (data && data.me) || '', e);
    if (!next) {
      const tomorrow = compact && today && !today.error ? events.filter((e) => !String(e.start).startsWith(today.date) && at(e) > now)
        .sort((a, b) => String(a.start).localeCompare(String(b.start)))[0] : null;
      nextUp.hidden = !compact || !today || !!today.error;
      if (nextUp.hidden) return;
      nextUp.replaceChildren(...(tomorrow
        ? [dot(tomorrow), h('span', { class: 'home-next-what' }, h('span', { class: 'when' }, 'Tomorrow'), ' ', h('strong', {}, timeOf(tomorrow)), ' ', tomorrow.title || '')]
        : [h('span', { class: 'home-next-what when' }, 'Nothing more today')]));
      return;
    }
    nextUp.hidden = false;
    const mins = Math.round((next.at - now) / 60000);
    const inWords = mins < 60 ? `in ${mins} min` : mins < 120 ? 'in an hour' : `in ${Math.round(mins / 60)} hours`;
    if (compact) {
      nextUp.replaceChildren(dot(next.e), h('span', { class: 'home-next-what' }, h('strong', {}, timeOf(next.e)), ' ', next.e.title || ''),
        h('span', { class: 'when' }, inWords.replace(/^in /, '').replace('an hour', '1 h').replace(/ hours$/, ' h')));
      return;
    }
    nextUp.replaceChildren(h('span', { class: 'label' }, 'Next'), h('strong', {}, `${timeOf(next.e)} ${next.e.title || ''}`), h('span', { class: 'when' }, inWords));
  }

  let data = null;

  // The lists you keep on Home (4 Dec; before: every shared list): chosen on the Lists screen with the pin on
  // each list, a personal list of yours too (on your Home only), in the order of that screen ("lists_order"). Nobody
  // chose: every shared list, as before. Each list, how many things are on it, and the first few.
  // A list on Home opens the Lists page on that list, on a phone and a desktop alike (4 Dec: before, the phone went
  // to the Home Assistant app and the desktop to the copy in the Brain).
  const listHref = (l) => `#/lists/${encodeURIComponent(l.name)}`;
  const listsNote = h('p', { class: 'when home-lists-note', role: 'status' });
  const listsBox = h('div', { class: 'home-lists-row' }, loading('tiles', 2));
  // A phone, Full, more than one list (4 Dec: three lists one under another took most of Home): one list at a time,
  // a swipe left or right for the next, a dot for each, in the order of your Lists screen. It opens on the first;
  // while Home is open it stays on the one you swiped to.
  const listsDots = h('div', { class: 'home-lists-dots', hidden: '' });
  let listAt = null, listCards = [], listSettle = 0;
  const listPaged = () => listsBox.classList.contains('pager');
  function listShown(i, name) {                 // the dots, and the box as tall as the list in view (not the tallest)
    if (name !== undefined) listAt = name;
    [...listsDots.children].forEach((d, k) => d.setAttribute('aria-current', String(k === i)));
    const c = listCards[i];
    if (c && c.offsetHeight) listsBox.style.height = `${c.offsetHeight}px`;
  }
  listsBox.addEventListener('scroll', () => {
    if (!listPaged() || !listsBox.clientWidth) return;
    const i = Math.max(0, Math.min(listCards.length - 1, Math.round(listsBox.scrollLeft / listsBox.clientWidth)));
    clearTimeout(listSettle);
    listSettle = setTimeout(() => { if (alive && listPaged() && listCards[i]) listShown(i, listCards[i].getAttribute('aria-label')); }, 80);
  }, { passive: true });
  const listsSec = h('section', { class: 'home-lists', 'aria-label': 'Lists' },
    // The label opens the Lists screen (28 Nov): your own lists and the shared ones, to change.
    h('h2', { class: 'label' }, h('a', { class: 'label-link', href: '#/lists' }, 'Lists')), listsBox, listsDots, listsNote);
  // The lists as they are now in Home Assistant (23 Nov: "more of an image of the to-do list rather than an
  // actual to-do list"): read live, and in Full an item can be ticked off. If Home Assistant cannot be reached, the
  // copy the household agent keeps (refreshed every 15 minutes) is shown instead, to read only.
  const LIVE = '/api/v2/home/lists';
  const showLists = () => swr(LIVE, 60 * 1000, drawLive, { error: 'x' });            // kept 1 minute
  const showListsCopy = () => swr('/api/v2/agents/household/brain/page?path=lists.md', 5 * 60000, drawLists, null);
  function drawLive(d) {
    if (!alive) return;
    if (!d || d.error || !Array.isArray(d.lists)) { showListsCopy(); return; }
    listsLive = true;
    listsOffered = typeof d.offered === 'number' ? d.offered : d.lists.length;
    drawListsData(d.lists.map((l) => ({ name: l.name, id: l.id, kind: l.kind === 'personal' ? 'personal' : 'shared',
      items: (l.items || []).map((i) => ({ text: i.text, due: i.due || '' })) })));
  }
  // Yours to choose (the Lists screen): which lists, and in what order. The server answers that way already; done here
  // too, from the options kept with your login, so a change made on the Lists screen shows at once from the kept copy.
  let listsOffered = 0;
  const listKey = (l) => `${l.kind === 'personal' ? 'personal' : 'shared'}/${l.name}`;
  function listsChosen(lists) {
    const chosen = getPref('lists_home', {}), order = getPref('lists_order', []);
    const said = (l) => (chosen && typeof chosen === 'object' ? chosen[listKey(l)] : undefined);
    const at = new Map((Array.isArray(order) ? order : []).map((k, i) => [k, i]));
    return lists.filter((l) => (typeof said(l) === 'boolean' ? said(l) : l.kind !== 'personal'))
      .map((l, i) => ({ l, i })).sort((a, b) => (at.get(listKey(a.l)) ?? 1e6 + a.i) - (at.get(listKey(b.l)) ?? 1e6 + b.i)).map((x) => x.l);
  }
  let listsData = null, listsLive = false;     // what is drawn, so changing the size or ticking redraws without asking again
  // Every widget comes Compact or Full (23 Nov for Lists; 24 Nov: every widget), chosen in Edit, each person's own.
  // Each decides what Compact leaves out. A widget nobody has chosen for stays as it always looked: Lists compact, the rest full.
  const SIZES = [['compact', 'Compact'], ['full', 'Full']];
  // A phone with a layout of its own (28 Nov; phone-layout.js) keeps its own sizes too: below the desktop grid, Home
  // shows and edits that list, and the desktop's is left alone (and the other way round).
  const phoneScreen = matchMedia(`(max-width: ${PHONE_MAX}px)`);
  const phoneOwn = () => phoneScreen.matches && phoneMode() === 'own';
  addAskOnce();                 // Ask became a widget (2 Dec): an older list gets it once, at its end (in use at once)
  // A phone with its own layout and no list yet keeps what it first shows (the desktop's then), so a later change on the
  // desktop does not move it.
  if (phoneOwn() && !ownList()) saveOwn(clonedList());
  const sizeOf = (id) => { if (phoneOwn()) { const it = phoneList().find((i) => i.id === id); if (it) return it.size; } return desktopSize(id); };
  const compactOf = (id) => sizeOf(id) === 'compact';
  function drawLists(page) {              // the copy in the brain: the same lists, to read
    if (!alive || !page || !page.text) return;
    listsLive = false;
    const lists = [];
    for (const line of String(page.text).split('\n')) {
      const head = line.match(/^##\s+(.+)/);
      if (head) { lists.push({ name: head[1].trim(), items: [], id: '', kind: 'shared' }); continue; }
      const id = line.match(/^<!--\s*(todo\.[\w-]+)\s*-->/);
      if (id && lists.length) { lists[lists.length - 1].id = id[1]; continue; }
      const item = line.match(/^- \[ \]\s+(.+)/);
      if (item && lists.length) {
        const due = item[1].match(/\s*\(due ([^)]*)\)\s*$/);
        lists[lists.length - 1].items.push({ text: item[1].replace(/\s*\(due [^)]*\)\s*$/, '').trim(), due: due ? due[1].trim() : '' });
      }
    }
    listsOffered = lists.length;
    drawListsData(lists);
  }
  // Ticking off: the item is struck through at once, then Home Assistant is asked; if it says no, it comes back with
  // the reason. When it worked the item leaves the list, with Undo for a few seconds (the house service puts a ticked
  // item back when it is added again).
  let undoTimer = null;
  // A shared list as before; a personal one of yours through the Lists screen's own way (your own agent's key).
  const tickCall = (l, i, done) => (l.kind === 'personal'
    ? api(`/api/v2/lists/${done ? 'tick' : 'untick'}`, { method: 'POST', body: { list: l.name, kind: 'personal', item: i.text } })
    : api('/api/v2/home/lists/tick', { method: 'POST', body: { list: l.name, item: i.text, done } })).catch(() => null);
  async function tickOff(l, i, row, box) {
    row.classList.add('ticking'); box.setAttribute('aria-checked', 'true'); box.disabled = true;
    listsNote.replaceChildren();
    const r = await tickCall(l, i, true);
    const d = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok || d.error) {
      row.classList.remove('ticking'); box.setAttribute('aria-checked', 'false'); box.disabled = false;
      listsNote.textContent = d.message ? `Could not tick it off: ${d.message}` : 'Could not tick it off just now: the lists did not answer.';
      return;
    }
    forget(LIVE);
    setTimeout(() => { l.items = l.items.filter((x) => x !== i); if (alive) drawListsData(listsData); }, 400);
    clearTimeout(undoTimer);
    listsNote.replaceChildren(`Ticked off “${i.text}” · `, h('button', { type: 'button', class: 'linkish', onclick: async () => {
      listsNote.textContent = 'Putting it back…';
      const u = await tickCall(l, i, false);
      forget(LIVE);
      listsNote.textContent = u && u.ok ? '' : 'Could not put it back just now.';
      showLists();
    } }, 'Undo'));
    undoTimer = setTimeout(() => listsNote.replaceChildren(), 7000);
  }
  function drawListsData(lists) {
    if (!alive) return;
    listsData = lists;
    const mine = listsChosen(lists);
    const shown = mine.filter((l) => l.items.length);
    listsSec.hidden = !lists.length && !listsOffered;
    const phone = window.matchMedia('(max-width: 599px)').matches;
    const full = sizeOf('lists') === 'full';
    listsBox.classList.toggle('full', full);
    const href = listHref;
    // Full (23 Nov: "wants to see more"): every list as a card with its things one under another and when each
    // is due, up to 12 each, then how many more. Live, each has a box to tick it off.
    const MORE = 12;
    const fullCard = (l) => h('section', { class: 'home-list-card full', 'aria-label': l.name },
      h('a', { class: 'home-list-head', href: href(l), title: `Open ${l.name} in Lists` },
        h('strong', {}, l.name), h('span', { class: 'home-list-count' }, String(l.items.length))),
      h('ul', { class: 'home-list-all' }, ...l.items.slice(0, MORE).map((i) => {
        const box = listsLive ? h('button', { type: 'button', class: 'home-list-box tick', role: 'checkbox', 'aria-checked': 'false', 'aria-label': `Tick off ${i.text}` })
          : h('span', { class: 'home-list-box', 'aria-hidden': 'true' });
        const row = h('li', {}, box, h('span', { class: 'home-list-text' }, i.text), i.due ? h('span', { class: 'home-list-due' }, i.due) : null);
        if (listsLive) box.addEventListener('click', () => tickOff(l, i, row, box));
        return row;
      })),
      l.items.length > MORE ? h('a', { class: 'home-list-more', href: href(l) }, `+${l.items.length - MORE} more`) : null);
    const tile = (l) => h('a', { class: 'home-list-card', href: href(l), title: `Open ${l.name} in Lists` },
      h('span', { class: 'home-list-head' }, h('strong', {}, l.name), h('span', { class: 'home-list-count' }, String(l.items.length))),
      h('span', { class: 'home-list-items' }, l.items.slice(0, 3).map((i) => i.text).join(' · ') + (l.items.length > 3 ? ` · +${l.items.length - 3}` : '')));
    const paged = phone && full && shown.length > 1;
    listsBox.classList.toggle('pager', paged);
    listsDots.hidden = !paged;
    if (!paged) {
      listCards = []; listsBox.style.height = ''; listsDots.replaceChildren();
      // None chosen for Home (each taken off with its pin): say where to choose, not that there are none.
      const choose = h('p', { class: 'when home-lists-choose' }, h('a', { href: '#/lists' }, 'Choose lists for Home on the Lists screen'), '.');
      listsBox.replaceChildren(...(shown.length ? shown.map(full ? fullCard : tile) : [mine.length ? none('Every list is empty.') : choose]));
      return;
    }
    // It opens on the first list of your order; while Home is open, on the one you swiped to.
    const at = Math.max(0, listAt === null ? 0 : shown.findIndex((l) => l.name === listAt));
    listCards = shown.map(fullCard);
    const go = (i, smooth) => listsBox.scrollTo({ left: listCards[i].offsetLeft - listsBox.offsetLeft, behavior: smooth ? 'smooth' : 'instant' });
    listsDots.replaceChildren(...shown.map((l, i) => h('button', { type: 'button', 'aria-label': `Show ${l.name}`, title: l.name, onclick: () => go(i, true) })));
    listsBox.replaceChildren(...listCards);
    const place = () => { if (!alive || !listPaged()) return; listsBox.style.height = ''; go(at, false); listShown(at); };
    place();
    if (!listCards[at].offsetHeight) requestAnimationFrame(place);          // not laid out yet (Home still being put together)
  }

  function showToday(today) {
    if (!today || today.error) {
      todayBox.replaceChildren(h('p', { class: 'when' }, today && today.error === 'no_calendar'
        ? 'Your agent has no calendar yet.' : 'The calendar could not be read just now.'));
      return;
    }
    const day = today.date;
    const rows = [...today.events.map((e) => ({ ...e, kind: 'event' })),
      ...today.busy.map((b) => ({ start: b.busy_from, end: b.busy_until, title: 'Busy', who: b.who, kind: 'busy' }))]
      .sort((a, b) => String(a.start).localeCompare(String(b.start)));
    const todays = rows.filter((e) => String(e.start).startsWith(day));
    const later = rows.filter((e) => !String(e.start).startsWith(day));
    const whose = (e) => (e.kind === 'busy' ? e.who
      : ownerOf(e.calendar, (today.calendars || {})[e.calendar]));
    // A location that is a web address (a Maps link) shows as a short link, never the whole address:
    // one long unbreakable address made the whole page wider than a phone (21 Nov).
    const place = (loc) => {
      if (!loc) return null;
      const url = String(loc).match(/https?:\/\/\S+/);
      if (!url) return ` · ${loc}`;
      const label = /maps|goo\.gl/.test(url[0]) ? 'Map' : 'Link';
      const rest = String(loc).replace(url[0], '').replace(/[\s,·-]+$/, '').trim();
      return h('span', {}, ` · ${rest ? `${rest} · ` : ''}`, h('a', { href: url[0], target: '_blank', rel: 'noopener' }, label));
    };
    // One line an event (22 Nov): the time, its colour dot, the title, then whose and where at the
    // end. Today's that are over are dimmed.
    const now = new Date();
    const over = (e) => !e.all_day && String(e.start).startsWith(day) && new Date(String(e.end || e.start).replace(' ', 'T')) < now;
    const row = (e) => h('div', { class: `home-row home-line${over(e) ? ' over' : ''}`, role: 'link', tabindex: '0', 'data-href': calHref(e) },
      h('span', { class: 'home-time' }, timeOf(e)),
      dotFor(today.listed, data.me, e),
      h('span', { class: 'home-title' }, e.title),
      h('span', { class: 'home-meta' }, whose(e), place(e.location)));
    // One list, Today then Tomorrow (22 Nov: no longer side by side, which left half the width
    // empty whenever one day had more on than the other).
    const part = (label, list, empty, on) => [h('h3', { class: 'sub-label' }, h('span', { class: 'label-link', role: 'link', tabindex: '0', 'data-href': `#/calendar/day/${on}` }, label)),
      ...(list.length ? list.map(row) : [none(empty)])];
    const tomorrow = (() => { const t = new Date(`${day}T12:00:00`); t.setDate(t.getDate() + 1); return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; })();
    // Compact: today only, what is still to come, without whose and where.
    if (compactOf('calendar')) {
      const ahead = todays.filter((e) => !over(e));
      todayBox.replaceChildren(h('div', { class: 'home-list home-agenda compact' }, ...part('Today', ahead,
        todays.length ? 'Nothing more today.' : 'Nothing today.', day)));
      return;
    }
    todayBox.replaceChildren(h('div', { class: 'home-list home-agenda' },
      ...part('Today', todays, 'Nothing today.', day), ...part('Tomorrow', later.slice(0, 6), 'Nothing yet.', tomorrow)));
  }


  // ── Home is yours to arrange (22 Nov): widgets in your order, dragged into place in Edit ──
  const WIDGETS = { next: 'Next', weather: 'Weather', calendar: 'Calendar', messages: 'Messages', coming: 'Coming up', lights: 'Lights', lists: 'Lists', month: 'Month', ask: 'Ask' };
  // As tall as their content, whatever is dragged: only their width changes (Ask's box).
  const CONTENT_H = new Set(['ask']);
  // Everyone starts with the admin's own arrangement (23 Nov), then moves things as they like (phone-layout.js DEFAULT_WIDGETS).
  // A phone with its own layout shows its own list.
  const chosen = () => (phoneOwn() ? phoneList().map((i) => i.id) : desktopOrder()).filter((x) => x in WIDGETS);
  const on = (id) => chosen().includes(id);
  // Weather: one card, now and today, then tomorrow (Open-Meteo, through Logos; only the place's rounded position goes out).
  const SKY = (c) => (c === 0 ? ['☀️', 'Clear'] : c <= 2 ? ['⛅', 'Partly cloudy'] : c === 3 ? ['☁️', 'Cloudy'] : c <= 48 ? ['🌫️', 'Fog']
    : c <= 57 ? ['🌦️', 'Drizzle'] : c <= 67 ? ['🌧️', 'Rain'] : c <= 77 ? ['🌨️', 'Snow'] : c <= 82 ? ['🌦️', 'Showers']
      : c <= 86 ? ['🌨️', 'Snow showers'] : ['⛈️', 'Thunder']);
  const deg = (t) => (t === null || t === undefined ? '–' : `${Math.round(t)}°`);
  const weatherBox = h('div', { class: 'home-weather' }, loading('rows', 1));
  const weatherSec = h('section', { class: 'home-weather-sec', 'aria-label': 'Weather' }, weatherBox);
  const MIN = 60000;
  const showWeather = () => swr('/api/v2/weather', 30 * MIN, drawWeather, { error: 'weather_unavailable' });   // kept 30 minutes
  // More than one place (24 Nov): a row each, in your order, each with its own now and tomorrow. Full: now, today's
  // high and low and rain, then tomorrow. Compact: now and tomorrow's high, one line a place.
  let weatherData = null;
  const shortName = (n) => String(n || '').split(',')[0];
  function placeRow(p, compact) {
    const name = shortName(p.place);
    if (p.error || !p.now) {
      return h('div', { class: 'home-weather-place failed' }, h('span', { class: 'home-weather-text' },
        h('span', {}, h('strong', {}, name), ' · could not be read just now')));
    }
    const [icon, words] = SKY(p.now.code);
    const [tIcon, tWords] = SKY(p.tomorrow.code);
    const now = h('span', { class: 'home-weather-now' }, h('span', { class: 'home-weather-icon', 'aria-hidden': 'true' }, icon), h('strong', {}, deg(p.now.temp)));
    if (compact) {
      return h('div', { class: 'home-weather-place compact', 'aria-label': `${name}: ${words}, ${deg(p.now.temp)}; tomorrow ${tWords.toLowerCase()}, ${deg(p.tomorrow.high)}` }, now,
        h('span', { class: 'home-weather-name' }, name),
        h('span', { class: 'when home-weather-tomorrow' }, `Tomorrow `, h('span', { 'aria-hidden': 'true' }, tIcon), ` ${deg(p.tomorrow.high)}`));
    }
    return h('div', { class: 'home-weather-place' }, now,
      h('span', { class: 'home-weather-text' },
        h('span', {}, h('strong', { class: 'home-weather-name' }, name), ` · ${words} · today ${deg(p.today.high)} / ${deg(p.today.low)}${p.today.rain ? ` · ${p.today.rain}% rain` : ''}`),
        h('span', { class: 'when' }, `Tomorrow ${tIcon} ${tWords.toLowerCase()} ${deg(p.tomorrow.high)} / ${deg(p.tomorrow.low)}${p.tomorrow.rain ? ` · ${p.tomorrow.rain}% rain` : ''}`)));
  }
  function drawWeather(w) {
    if (!alive) return;
    weatherData = w;
    const places = Array.isArray(w.places) ? w.places : w.error === 'no_place' ? [] : [w];     // an older server: one place
    weatherBox.classList.toggle('many', places.length > 1);
    if (!places.length) { weatherBox.replaceChildren(h('div', { class: 'home-place-first' }, h('p', { class: 'when' }, 'Weather: which town?'), placePicker(addPlace))); return; }
    if (places.length === 1 && w.error && !w.now) { weatherBox.replaceChildren(h('p', { class: 'when' }, `The weather could not be read just now${w.place ? ` for ${w.place}` : ''}.`)); return; }
    weatherBox.replaceChildren(...places.map((p) => placeRow(p, compactOf('weather'))));
  }

  // Lights: each room, lit or not; a tap switches it (on if all off, else off), and All off.
  const lightsBox = h('div', { class: 'home-lights' }, loading('tiles', 4));
  const lightsNote = h('p', { class: 'when', role: 'status' });
  const lightsSec = h('section', { class: 'home-lights-sec', 'aria-label': 'Lights' },
    h('div', { class: 'home-sec-head' }, h('h2', { class: 'label' }, 'Lights'),
      h('button', { type: 'button', class: 'linkish', onclick: () => switchLights(['everything'], false) }, 'All off')), lightsBox, lightsNote);
  // `colour`: {rgb: [r, g, b]} or {kelvin} (the colour sheet below). Answers the problem in words, or ''.
  // Nothing waits for the house (4 Dec: the widget went grey after each change and a new brightness could not be
  // chosen until the lights answered). Each room keeps one request going; anything asked meanwhile replaces what is
  // waiting (the latest wins) and is sent when it answers. The pills are drawn again from the answer only when nothing
  // is waiting and no finger is on a pill, so a slide is never undone under it.
  const lightJobs = new Map();
  let lightsHeld = 0;                                         // pills under a finger
  let lightsLast = null;                                      // an answer that came while one was
  async function sendLights({ targets, value, brightness, colour }) {
    const r = await api('/api/v2/home/lights', { method: 'POST', body: { targets, on: value, ...(brightness ? { brightness } : {}), ...(colour || {}) } }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    return { problem: !r || !r.ok ? (d.message || 'The lights did not answer just now.') : '', d };
  }
  function switchLights(targets, value, brightness, colour) {
    lightsNote.textContent = '';
    const key = targets.join('|');
    const job = { targets, value, brightness, colour };
    const q = lightJobs.get(key);
    if (q) { q.next = job; return q.done; }
    const run = { next: null };
    lightJobs.set(key, run);
    run.done = (async () => {
      let out = { problem: '', d: {} }, j = job;
      while (j) { run.next = null; out = await sendLights(j); j = run.next; }
      lightJobs.delete(key);
      if (out.problem) lightsNote.textContent = out.problem;
      if (!lightJobs.size) {
        const d = out.d.rooms ? out.d : await getJSON('/api/v2/home/lights').catch(() => ({}));
        if (lightsHeld) lightsLast = d; else drawLights(d);
      }
      return out.problem;
    })();
    return run.done;
  }
  function lightsLetGo() {                                    // a finger left a pill: draw what came meanwhile
    lightsHeld = Math.max(0, lightsHeld - 1);
    if (!lightsHeld && lightsLast && !lightJobs.size) { const d = lightsLast; lightsLast = null; drawLights(d); }
  }

  // Colour (4 Dec): a room whose lights can take a colour or a warm-to-cool white has a small round button on its pill,
  // showing the colour it is now; it opens a sheet of swatches (a bottom sheet on a phone). Colours reach only the lights
  // that take one, whites the ones that take a white (the server leaves the others as they are); a white-only room or
  // light is offered the whites alone. With more than one such light, the sheet also asks which: the room or one of them.
  const WHITES = [{ name: 'Warm', kelvin: 2700 }, { name: 'Neutral', kelvin: 4000 }, { name: 'Cool', kelvin: 6500 }];
  const COLOURS = [{ name: 'Red', rgb: [255, 0, 0] }, { name: 'Orange', rgb: [255, 110, 0] }, { name: 'Amber', rgb: [255, 170, 0] },
    { name: 'Green', rgb: [0, 220, 60] }, { name: 'Teal', rgb: [0, 200, 180] }, { name: 'Blue', rgb: [0, 70, 255] },
    { name: 'Purple', rgb: [150, 40, 255] }, { name: 'Pink', rgb: [255, 60, 170] }];
  const WHITE_RGB = [[2000, [255, 137, 14]], [2700, [255, 169, 87]], [4000, [255, 209, 163]], [6500, [250, 250, 255]]];
  function kelvinRgb(k) {                                     // roughly how a white looks, for the swatch and the dot
    const at = WHITE_RGB.findIndex(([w]) => w >= k);
    const i = at < 1 ? (at === 0 ? 1 : WHITE_RGB.length - 1) : at;
    const [[k0, a], [k1, b]] = [WHITE_RGB[i - 1], WHITE_RGB[i]];
    const t = Math.max(0, Math.min(1, (k - k0) / (k1 - k0)));
    return a.map((c, n) => Math.round(c + (b[n] - c) * t));
  }
  const css = (rgb) => `rgb(${rgb.join(' ')})`;
  const nowRgb = (now) => (now && now.rgb ? now.rgb : now && now.kelvin ? kelvinRgb(now.kelvin) : null);
  // The swatch nearest what the light shows now (if near enough), to mark it.
  function nearest(now) {
    if (!now) return null;
    if (now.kelvin) return WHITES.reduce((m, w) => (Math.abs(w.kelvin - now.kelvin) < Math.abs(m.kelvin - now.kelvin) ? w : m)).name;
    const d = (a, b) => a.reduce((s, c, n) => s + (c - b[n]) ** 2, 0);
    const best = COLOURS.reduce((m, c) => (d(c.rgb, now.rgb) < d(m.rgb, now.rgb) ? c : m));
    return d(best.rgb, now.rgb) < 3 * 70 ** 2 ? best.name : null;
  }
  function colourSheet(room) {
    const lights = room.lights || [];
    let which = '';                                          // '' = the whole room, else one light's name
    const note = h('p', { class: 'when home-colour-note', role: 'status' });
    const grid = h('div', { class: 'home-colour-swatches', role: 'group', 'aria-label': 'Colours' });
    const canOf = () => (which ? (lights.find((l) => l.name === which) || {}).can : room.can);
    const nowOf = () => (which ? (() => { const l = lights.find((x) => x.name === which) || {}; return l.on && (l.rgb || l.kelvin) ? l : null; })() : room.on ? room.now : null);
    const draw = () => {
      const can = canOf(), marked = nearest(nowOf());
      const mixed = !which && lights.some((l) => l.can !== 'colour') && can === 'colour';
      const names = (ls) => new Intl.ListFormat('en', { type: 'conjunction' }).format(ls.map((l) => l.name));
      note.textContent = mixed ? `Colours change ${names(lights.filter((l) => l.can === 'colour'))}; whites change ${names(lights)}.` : '';
      grid.replaceChildren(...[...WHITES, ...(can === 'colour' ? COLOURS : [])].map((s) => h('button', {
        type: 'button', class: `home-colour-swatch${s.kelvin ? ' white' : ''}`, 'aria-pressed': String(s.name === marked), 'data-swatch': s.name,
        onclick: async () => {
          for (const b of grid.querySelectorAll('button')) b.setAttribute('aria-pressed', String(b === grid.querySelector(`[data-swatch="${s.name}"]`)));
          note.textContent = '';
          const problem = await switchLights([which || room.room], true, null, s.kelvin ? { kelvin: s.kelvin } : { rgb: s.rgb });
          if (problem) note.textContent = problem;
          else {                                             // what it shows now, until the next read
            const set = s.kelvin ? { kelvin: s.kelvin } : { rgb: s.rgb };
            for (const l of lights) if ((!which || l.name === which) && (l.can === 'colour' || s.kelvin)) { delete l.rgb; delete l.kelvin; Object.assign(l, set, { on: true }); }
            room.now = set; room.on = room.on || 1;
          }
        } },
      h('span', { class: 'home-colour-dot', style: `background: ${css(s.kelvin ? kelvinRgb(s.kelvin) : s.rgb)}`, 'aria-hidden': 'true' }),
      h('span', { class: 'home-colour-name' }, s.name))));
    };
    const pick = lights.length > 1 ? h('div', { class: 'settings-choices st-options home-colour-which', role: 'radiogroup', 'aria-label': 'Which lights' },
      [{ name: '', label: 'The whole room', sub: room.of > lights.length ? `The ${lights.length} of its ${room.of} lights that can change` : `${lights.length} lights` }, ...lights.map((l) => ({ name: l.name, label: l.name, sub: l.can === 'colour' ? 'Colours and whites' : 'Whites' }))]
        .map((o) => h('label', { class: 'st-option' },
          h('input', { type: 'radio', name: 'home-colour-which', value: o.name, checked: o.name === which ? '' : null, onchange: () => { which = o.name; draw(); } }),
          h('span', { class: 'st-option-text' }, h('strong', {}, o.label), h('span', { class: 'when block' }, o.sub)),
          h('span', { class: 'st-tick', 'aria-hidden': 'true' }, '✓')))) : null;
    draw();
    // Scenes (6 Dec): the room's saved scenes lead the sheet; one tap sets it. A room with scenes and no colour has
    // the scenes alone.
    const scenes = room.scenes || [];
    const sceneNote = h('p', { class: 'when home-colour-note', role: 'status' });
    // A long list (more than SCENES_SHOWN) leads with the scenes set lately in this room, by anyone, newest first, and
    // keeps the rest behind "All N scenes". With nothing set lately yet, or a short list, every scene is shown.
    const SCENES_SHOWN = 6;
    const recent = (room.recent || []).filter((n) => scenes.includes(n)).slice(0, SCENES_SHOWN);
    const folded = scenes.length > SCENES_SHOWN && recent.length > 0;
    const sceneButton = (name) => h('button', {
      type: 'button', class: 'home-scene', 'aria-pressed': 'false', 'data-scene': name,
      onclick: async (e) => {
        const b = e.currentTarget;
        sceneNote.textContent = ''; lightsNote.textContent = '';
        for (const x of sceneBox.querySelectorAll('button')) x.setAttribute('aria-pressed', String(x === b));
        const r = await api('/api/v2/home/lights', { method: 'POST', body: { scene: name, room: room.room } }).catch(() => null);
        const d = r ? await r.json().catch(() => ({})) : {};
        if (!r || !r.ok) { b.setAttribute('aria-pressed', 'false'); sceneNote.textContent = d.message || 'The lights did not answer just now.'; return; }
        for (const x of grid.querySelectorAll('button')) x.setAttribute('aria-pressed', 'false');   // the scene chose the colours
        if (alive && d.rooms) { if (lightsHeld) lightsLast = d; else drawLights(d); }
      } }, name);
    const sceneBox = scenes.length ? h('div', { class: 'home-scenes', role: 'group', 'aria-label': 'Scenes' }, (folded ? recent : scenes).map(sceneButton)) : null;
    if (folded) {
      sceneBox.append(h('button', { type: 'button', class: 'home-scene home-scene-all', 'aria-expanded': 'false',
        onclick: () => {                                      // the rest, after the ones already shown (nothing moves under a finger)
          const all = sceneBox.querySelector('.home-scene-all');
          all.replaceWith(...scenes.filter((n) => !recent.includes(n)).map(sceneButton));
          const first = sceneBox.children[recent.length]; if (first) first.focus();
        } }, `All ${scenes.length} scenes`));
    }
    const can = room.can === 'colour' || room.can === 'white';
    const head = (t) => (scenes.length && can ? h('h3', { class: 'label home-sheet-label' }, t) : null);
    sheet({ title: scenes.length ? room.room : `${room.room}: colour`,
      body: [...(scenes.length ? [head('Scenes'), sceneBox, sceneNote] : []), ...(can ? [head('Colour'), grid, note, pick] : [])] });
  }
  let lightsData = null;
  // Compact: smaller pills with the room's name only (how bright still shows as the fill).
  function drawLights(d) {
    lightsData = d;
    lightsBox.classList.toggle('compact', compactOf('lights'));
    if (!d || d.error || !d.rooms) { lightsBox.replaceChildren(h('p', { class: 'when' }, d && d.error === 'no_house' ? 'No agent here can work the lights.' : 'The lights could not be read just now.')); return; }
    // Each room is a pill (23 Nov): a tap switches it; sliding along it sets how bright, the pill
    // filling as the finger moves (from off too), set when let go. Up and down still scrolls the page.
    lightsBox.replaceChildren(...d.rooms.map((r) => {
      const level = r.on ? (r.brightness || 100) : 0;
      const fill = h('span', { class: 'home-light-fill', 'aria-hidden': 'true' });
      const words = h('span', { class: 'when' }, r.on ? (r.brightness ? `${r.brightness}%` : `${r.on} of ${r.of} on`) : 'off');
      const tile = h('div', { class: `home-light${r.on ? ' lit' : ''}`, role: 'slider', tabindex: '0', 'aria-label': `${r.room} brightness`,
        'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(level), 'aria-valuetext': r.on ? `${level}%` : 'off',
        title: 'Tap to switch, slide to dim or brighten' },
      fill, h('span', { class: 'home-light-name' }, r.room), words);
      const show = (pct) => { fill.style.width = `${pct}%`; tile.classList.toggle('lit', pct > 0); words.textContent = pct ? `${pct}%` : 'off';
        tile.setAttribute('aria-valuenow', String(pct)); tile.setAttribute('aria-valuetext', pct ? `${pct}%` : 'off'); };
      fill.style.width = `${level}%`;
      let g = null;
      tile.addEventListener('pointerdown', (e) => {
        if (e.button > 0) return;
        g = { id: e.pointerId, x: e.clientX, y: e.clientY, sliding: false, pct: level, rect: tile.getBoundingClientRect() };
        lightsHeld += 1; g.held = true;
      });
      tile.addEventListener('pointermove', (e) => {
        if (!g || e.pointerId !== g.id) return;
        const dx = e.clientX - g.x, dy = e.clientY - g.y;
        if (!g.sliding) {
          if (Math.abs(dy) > 10 && Math.abs(dy) > Math.abs(dx)) { g = null; lightsLetGo(); return; }      // a scroll
          if (Math.abs(dx) < 8) return;
          g.sliding = true; tile.classList.add('sliding');
          try { tile.setPointerCapture(e.pointerId); } catch (err) { /* fine */ }
        }
        g.pct = Math.max(0, Math.min(100, Math.round(((e.clientX - g.rect.left) / g.rect.width) * 100)));
        show(g.pct);
      });
      const end = (e) => {
        if (!g || e.pointerId !== g.id) return;
        const was = g; g = null; tile.classList.remove('sliding');
        // A tap switches it as it shows now (a slide moments ago may not be drawn back from the house yet).
        const lit = Number(tile.getAttribute('aria-valuenow')) > 0;
        if (!was.sliding) { show(lit ? 0 : (r.brightness || 100)); switchLights([r.room], !lit); }
        else if (was.pct === 0) switchLights([r.room], false);
        else switchLights([r.room], true, Math.max(1, was.pct));
        lightsLetGo();
      };
      tile.addEventListener('pointerup', end);
      tile.addEventListener('pointercancel', () => { if (g) lightsLetGo(); g = null; tile.classList.remove('sliding'); show(level); });
      tile.addEventListener('keydown', (e) => {                                            // keyboard: arrows, Enter
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); const lit = Number(tile.getAttribute('aria-valuenow')) > 0; show(lit ? 0 : (r.brightness || 100)); switchLights([r.room], !lit); return; }
        const step = { ArrowRight: 10, ArrowUp: 10, ArrowLeft: -10, ArrowDown: -10 }[e.key];
        if (!step) return;
        e.preventDefault();
        const pct = Math.max(0, Math.min(100, (Number(tile.getAttribute('aria-valuenow')) || 0) + step));
        show(pct);
        clearTimeout(tile._t); tile._t = setTimeout(() => (pct ? switchLights([r.room], true, pct) : switchLights([r.room], false)), 500);
      });
      const can = r.can === 'colour' || r.can === 'white', scenes = (r.scenes || []).length > 0;
      if (!can && !scenes) return tile;
      // The colour button: beside the pill (not in it, so a tap on it never switches the room), showing its colour now.
      // It opens the room's sheet: its scenes (6 Dec) and its colours. A room with scenes and no colour has it too.
      const shown = can && r.on ? nowRgb(r.now) : null;
      const what = can && scenes ? 'scenes and colour' : can ? 'colour' : 'scenes';
      tile.classList.add('has-colour');
      return h('div', { class: 'home-light-cell' }, tile,
        h('button', { type: 'button', class: `home-light-colour ${shown ? 'now' : can ? r.can : 'scenes'}`, 'aria-label': `${r.room} ${what}`,
          title: what[0].toUpperCase() + what.slice(1), style: shown ? `background: ${css(shown)}` : null, onclick: () => colourSheet(r) }));
    }));
  }
  const showLights = () => swr('/api/v2/home/lights', 0, (d) => { if (alive) drawLights(d); }, { error: 'x' });   // kept, but always asked again

  // Coming up: the next two weeks from tomorrow, one line each (all-day ones, like birthdays, too). From tomorrow
  // (4 Dec), so a day is never half shown; an event already under way is listed on the first day shown.
  const comingBox = h('div', { class: 'home-list home-agenda' }, loading('rows', 3));
  const comingSec = h('section', { class: 'home-coming', 'aria-label': 'Coming up' },
    h('h2', { class: 'label' }, h('a', { class: 'label-link', href: '#/calendar/list' }, 'Coming up')), comingBox);
  const showComing = () => swr('/api/v2/home/coming', 5 * MIN, drawComing, { error: 'x' });   // kept 5 minutes
  let comingData = null;
  // Compact: the next three, without whose.
  function drawComing(d) {
    if (!alive) return;
    comingData = d;
    if (d.error) { comingBox.replaceChildren(h('p', { class: 'when' }, d.error === 'no_calendar' ? 'No calendar yet.' : 'The calendar could not be read just now.')); return; }
    const compact = compactOf('coming');
    const from = String(d.from || '');
    const under = (e) => String(e.start).slice(0, 10) < from;                 // began before the first day shown
    const at = (e) => (under(e) ? from : String(e.start));
    const events = (d.events || []).slice().sort((a, b) => at(a).localeCompare(at(b))).slice(0, compact ? 3 : 8);
    const day = (e) => new Date(`${at(e).slice(0, 10)}T12:00:00`).toLocaleDateString([], { weekday: 'short', day: 'numeric' });
    const whose = (e) => ownerOf(e.calendar, (d.calendars || {})[e.calendar]);
    comingBox.replaceChildren(...(events.length ? events.map((e) => h('div', { class: 'home-row home-line', role: 'link', tabindex: '0', 'data-href': calHref(e) },
      h('span', { class: 'home-time' }, day(e)),
      dotFor(d.listed, data.me, e),
      h('span', { class: 'home-title' }, `${e.all_day || under(e) ? '' : `${String(e.start).slice(11, 16)} `}${e.title}`),
      compact ? null : h('span', { class: 'home-meta' }, whose(e)))) : [none('Nothing in the next two weeks.')]));
  }

  // Weather's places, chosen in the widget itself: found by name, kept with your login, in the order you put them
  // (24 Nov). Someone who chose one town before keeps it, as the first.
  const MAX_PLACES = 8;
  const myPlaces = () => {
    const list = getPref('weather_places', null);
    if (Array.isArray(list)) return list;
    const one = getPref('weather_place', null);
    return one ? [one] : [];
  };
  async function savePlaces(list) {
    await setPref('weather_places', list);
    forget('/api/v2/weather'); showWeather();
  }
  const samePlace = (a, b) => Math.round(a.lat * 100) === Math.round(b.lat * 100) && Math.round(a.lon * 100) === Math.round(b.lon * 100);
  async function addPlace(pl) {
    const list = myPlaces();
    if (list.some((x) => samePlace(x, pl)) || list.length >= MAX_PLACES) return;
    await savePlaces([...list, pl]);
  }
  function placePicker(onPick) {
    const q = h('input', { type: 'search', placeholder: 'Town or city', autocomplete: 'off', 'aria-label': 'Town or city for the weather' });
    const found = h('div', { class: 'home-places' });
    const find = async () => {
      found.replaceChildren(h('p', { class: 'when' }, 'Looking…'));
      const r = await getJSON(`/api/v2/weather/places?q=${encodeURIComponent(q.value.trim())}`).catch(() => ({ places: [] }));
      found.replaceChildren(...((r.places || []).length ? r.places.map((pl) => h('button', { type: 'button', class: 'btn quiet small', onclick: async () => {
        await onPick(pl); q.value = ''; found.replaceChildren();
      } }, pl.name)) : [h('p', { class: 'when' }, 'No place by that name.')]));
    };
    return h('div', { class: 'home-place' },
      h('form', { class: 'row', onsubmit: (e) => { e.preventDefault(); find(); } }, q, h('button', { type: 'submit', class: 'btn quiet small' }, 'Find')),
      found, h('p', { class: 'when' }, 'Only each town\'s position, to about a kilometre, goes to the weather service.'));
  }
  // Edit › Places: your places in order, each moved up or down or taken off, and another found by name.
  function placesEditor() {
    const box = h('div', { class: 'home-place home-places-edit', 'aria-label': 'Weather places' });
    const draw = () => {
      const list = myPlaces();
      // The list is changed at once (setPref keeps it straight away), saved in the background.
      const change = (l) => { savePlaces(l); draw(); };
      const move = (i, by) => { const l = [...list]; const [x] = l.splice(i, 1); l.splice(i + by, 0, x); change(l); };
      const row = (pl, i) => h('li', { class: 'home-place-row' },
        h('span', { class: 'home-place-name' }, pl.name),
        h('button', { type: 'button', class: 'place-btn', 'aria-label': `Move ${shortName(pl.name)} up`, title: 'Up', disabled: i === 0, onclick: () => move(i, -1) }, '↑'),
        h('button', { type: 'button', class: 'place-btn', 'aria-label': `Move ${shortName(pl.name)} down`, title: 'Down', disabled: i === list.length - 1, onclick: () => move(i, 1) }, '↓'),
        h('button', { type: 'button', class: 'place-btn remove', 'aria-label': `Take ${shortName(pl.name)} off`, title: 'Take off', onclick: () => change(list.filter((_, j) => j !== i)) }, '✕'));
      const rows = h('ol', { class: 'home-place-list' }, ...list.map(row));
      box.replaceChildren(h('span', { class: 'label' }, list.length ? `Places · ${list.length}` : 'Places'), rows,
        list.length >= MAX_PLACES ? h('p', { class: 'when' }, `Up to ${MAX_PLACES} places.`) : placePicker(async (pl) => { await addPlace(pl); draw(); }));
    };
    draw();
    return box;
  }

  // ── Edit: drag a widget by its handle (finger or mouse), ✕ takes it off, Add puts one back ──────
  const nextSec = h('section', { class: 'home-next-sec', 'aria-label': 'Next' }, nextUp);
  const calSec = h('section', { 'aria-label': 'Calendar', class: 'home-cal' }, h('h2', { class: 'visually-hidden' }, 'Calendar'), todayBox);
  const month = monthWidget({ compact: () => compactOf('month') });   // the Calendar's own widget (calendar.js)
  // Ask (2 Dec: "the ask the agent bar should just be a widget"): the box that asks your agent, placed like the others.
  const askSec = h('section', { class: 'home-ask-sec', 'aria-label': 'Ask' });
  const SECS = { next: nextSec, weather: weatherSec, calendar: calSec, messages: msgSec, coming: comingSec, lights: lightsSec, lists: listsSec, month: month.sec, ask: askSec };
  for (const [id, el] of Object.entries(SECS)) { el.dataset.widget = id; el.classList.add('home-widget'); }
  const board = h('div', { class: 'home-widgets' });
  // A wide screen (23 Nov): two columns that each pack up on their own, still in your order
  // (left, right, left…), instead of rows that leave a gap under the shorter widget. Each widget spans
  // as many 4 px grid rows as it is tall; repacked whenever one changes size or the order changes.
  const wide = matchMedia('(min-width: 820px)');   // two columns from an unfolded foldable up
  // ── The desktop grid (F49): widgets placed and sized anywhere on 12 columns (home-grid.js) ──
  const grid = (() => {
    const mq = matchMedia('(min-width: 1100px)');
    let layout = { ...(getPref('widget_grid', {}) || {}) };
    // What was arranged, and the board width it was arranged at. On a different width (a window made narrower or wider,
    // another screen) Home shows it tidied for that width, without saving (30 Nov: "the widgets don't dynamically
    // auto tidy up to new widths"); back at the width it was arranged at, it is exactly as arranged. Arranging at the
    // new width saves that.
    let saved = { ...layout }, savedAt = getPref('widget_grid_width', 0) || 0;
    const editExtra = new Map();      // id → px its edit bar adds while editing (a fixed-height widget only)
    // Ask with no place of its own yet (new, or put back) stays the whole width below everything, as the other widgets load
    // and grow, until it is moved, resized or tidied, which gives it one.
    const placedNow = new Set();
    const atBottom = (id) => id === 'ask' && !saved[id] && !placedNow.has(id);
    const shown = (el) => !el.classList.contains('off') && getComputedStyle(el).display !== 'none';
    const widgets = () => [...board.children].filter((el) => el.dataset.widget && shown(el));
    const api = {
      on: () => mq.matches,
      off() {
        if (!board.classList.contains('free')) return;
        board.classList.remove('free');
        for (const el of board.children) { el.style.gridColumn = ''; el.style.gridRow = ''; el.style.height = ''; el.style.overflow = ''; }
      },
      // Place every shown widget; `movingId` keeps the place it was given while the others make room.
      apply(movingId = null) {
        if (!mq.matches) return api.off();
        board.classList.add('free');
        const els = widgets();
        const width = board.getBoundingClientRect().width || 900;
        const items = els.map((el) => {
          const id = el.dataset.widget;
          // Never smaller than its own minimum for the size it is (a saved place from before, or Compact turned Full)
          const c = layout[id] && !(atBottom(id) && id !== movingId) ? G.atLeast(layout[id], id, sizeOf(id), width) : null;
          // A stretched height belongs to the size it was stretched at (`hs`, 30 Nov: Agents today kept an older, taller
          // height on load, a gap under it until switched to Full and back). One saved before `hs` existed counts only for Full.
          const keepH = c && c.h && !CONTENT_H.has(id) && (c.hs ? c.hs === sizeOf(id) : sizeOf(id) !== 'compact');
          // Ask with no place yet (new, or put back): the whole width, below everything, where the Ask bar used to be
          const bottom = !c && atBottom(id);
          const w = c ? c.w : bottom ? G.COLS : Math.max(G.defaultWidth(window.innerWidth), G.minCols(id, sizeOf(id), width)), fixed = keepH ? c.h : 0;
          if (!fixed) el.style.height = '';
          // While editing, a fixed height grows by what its edit bar adds (2 Dec: at its smallest, Lights looked as if it
          // would scroll in Edit, yet fitted after Done), so the content shows as it will; the saved height stays the content's.
          const px = fixed ? G.pxFor(fixed) + (editExtra.get(id) || 0) : 0;
          return { id, x: c ? c.x : null, y: c ? c.y : 0, w, fixed, px, bottom, h: fixed ? G.rowsFor(px) : G.rowsFor(el.getBoundingClientRect().height) };
        });
        for (const it of G.compact(items, movingId)) {
          const src = items.find((i) => i.id === it.id), el = els.find((e) => e.dataset.widget === it.id);
          layout[it.id] = { x: it.x, y: it.y, w: it.w, h: src.fixed, ...(src.fixed ? { hs: sizeOf(it.id) } : {}) };
          el.style.gridColumn = `${it.x + 1} / span ${it.w}`;
          el.style.gridRow = `${it.y + 1} / span ${it.h}`;
          if (src.fixed) { el.style.height = `${src.px}px`; el.style.overflow = 'auto'; } else { el.style.overflow = ''; }
        }
        requestAnimationFrame(() => api.syncGrips());
      },
      // The resize corners live in a layer of their own above the board (not inside the widgets: a stretched widget scrolls
      // inside itself and would clip its own corner), each sitting on its widget's bottom-right corner.
      syncGrips() {
        const host = board.parentElement;
        let layer = host.querySelector(':scope > .grip-layer');
        if (!layer) { layer = h('div', { class: 'grip-layer' }); host.append(layer); }
        if (!editing || !mq.matches) { layer.replaceChildren(); return; }
        const hr = host.getBoundingClientRect();
        const want = widgets();
        for (const g of [...layer.children]) if (!want.some((el) => el.dataset.widget === g.dataset.widget)) g.remove();
        for (const el of want) {
          const id = el.dataset.widget;
          let g = layer.querySelector(`[data-widget="${id}"]`);
          if (!g) {
            g = h('button', { type: 'button', class: 'widget-grip', 'data-widget': id, 'aria-label': `Resize ${WIDGETS[id]}`,
              title: 'Drag to resize · double-click: fit its content (Alt+arrows with the handle)' });
            g.addEventListener('pointerdown', (e) => api.resize(SECS[id], e));
            g.addEventListener('dblclick', () => api.fit(SECS[id]));
            layer.append(g);
          }
          const r = el.getBoundingClientRect();
          g.style.left = `${r.right - hr.left - 10}px`; g.style.top = `${r.bottom - hr.top - 10}px`;
        }
      },
      // While a widget is moved or resized (24 Nov): a ghost outline where it will land, and guides where its edges line
      // up with another widget's (or the board's). In a layer of their own over the board, like the corners.
      guide(id) {
        const host = board.parentElement;
        let layer = host.querySelector(':scope > .guide-layer');
        if (!layer) { layer = h('div', { class: 'guide-layer', 'aria-hidden': 'true' }); host.append(layer); }
        if (!id) { layer.replaceChildren(); layer.hidden = true; return; }
        layer.hidden = false;
        const hr = host.getBoundingClientRect(), b = board.getBoundingClientRect(), m = G.metrics(b.width);
        const ox = b.left - hr.left, oy = b.top - hr.top;
        const el = SECS[id], prev = el.style.transform;
        el.style.transform = '';
        const slot = el.getBoundingClientRect();                     // where it lands: its place in the grid, before it is moved
        el.style.transform = prev;
        const items = widgets().map((w) => { const c = layout[w.dataset.widget]; return { id: w.dataset.widget, x: c.x, y: c.y, w: c.w, h: c.h || G.rowsFor(w.getBoundingClientRect().height) }; });
        const me = items.find((i) => i.id === id);
        const lines = G.guides(items, me);
        const colX = (e) => ox + (e === 0 ? 0 : e === G.COLS ? b.width : e * m.stepX - G.GAPX / 2);
        const span = Math.max(b.height, slot.bottom - b.top);
        const ghost = h('div', { class: 'grid-ghost', style: `left:${slot.left - hr.left}px;top:${slot.top - hr.top}px;width:${slot.width}px;height:${slot.height}px` });
        const cols = Array.from({ length: G.COLS }, (_, k) => h('div', { class: 'grid-col', style: `left:${ox + k * m.stepX}px;top:${oy}px;width:${m.col}px;height:${span}px` }));
        layer.replaceChildren(...cols, ghost,
          ...lines.cols.map((e) => h('div', { class: 'snap-guide v', 'data-col': String(e), style: `left:${colX(e) - 1}px;top:${oy}px;height:${span}px` })),
          ...lines.rows.map((r) => h('div', { class: 'snap-guide h', 'data-row': String(r), style: `top:${oy + r * G.ROWU - (r ? G.GAPV / 2 : 0) - 1}px;left:${ox}px;width:${b.width}px` })));
      },
      // Tidy up: everything packed neatly, the order kept (home-grid.js tidy).
      // Twice: the widths first (a widget as tall as its content is taller or shorter at its new width), then the places with
      // the heights they have now.
      tidy(keep = true) {
        const els = widgets(), width = board.getBoundingClientRect().width || 900, track = G.defaultWidth(window.innerWidth);
        if (keep) for (const el of els) placedNow.add(el.dataset.widget);
        const ids = G.readingOrder(layout, els.map((e) => e.dataset.widget));
        const items = () => ids.map((id) => {
          const c = layout[id] || { w: track, h: 0 };
          return { id, w: c.w, min: G.minCols(id, sizeOf(id), width), h: c.h || G.rowsFor(SECS[id].getBoundingClientRect().height) };
        });
        const place = () => { for (const t of G.tidy(items(), track)) layout[t.id] = { ...(layout[t.id] || { h: 0 }), x: t.x, y: t.y, w: t.w }; api.apply(); };
        place();
        requestAnimationFrame(() => { place(); if (keep) api.persist(); });
      },
      // The board changed width: as arranged, unless a widget would be under its minimum here; then tidied for this width.
      refit() {
        const width = Math.round(board.getBoundingClientRect().width);
        if (!mq.matches || !width || board.querySelector('.dragging, .resizing')) return;
        if (!savedAt) { savedAt = width; return; }                 // arranged before widths were kept: this is its width
        // As arranged (or, with nothing arranged, placed afresh: twice, the second time with the heights at this width)
        const asArranged = () => { layout = { ...saved }; api.apply(); };
        // At another width the arrangement is kept as well (2 Dec: "on desktop I don't think my home ever stays the same"):
        // the 12 columns stretch with the board, so it is the same picture. Only when a widget would be squeezed under its
        // minimum at this width is it all tidied for this width instead (not saved).
        const squeezed = Object.entries(saved).some(([id, c]) => SECS[id] && c.w < G.minCols(id, sizeOf(id), width));
        if (Math.abs(width - savedAt) < 48 || !Object.keys(saved).length || !squeezed) { asArranged(); requestAnimationFrame(asArranged); return; }
        layout = { ...saved };
        api.tidy(false);
      },
      forget(id) { delete layout[id]; placedNow.delete(id); },
      // Edit starts or ends: each fixed-height widget's content height before its edit bar went in, then what the bar added.
      contentHeights: () => new Map(widgets().filter((el) => el.style.height).map((el) => [el.dataset.widget, el.scrollHeight])),
      editing(before) {
        editExtra.clear();
        if (before) for (const el of widgets()) { const b = before.get(el.dataset.widget); if (b !== undefined) editExtra.set(el.dataset.widget, Math.max(0, el.scrollHeight - b)); }
        if (mq.matches) api.apply();
      },
      reset() { layout = {}; saved = {}; placedNow.clear(); savedAt = Math.round(board.getBoundingClientRect().width); setPref('widget_grid', {}).catch(() => {}); api.apply(); },
      layout: () => layout,
      persist() {
        const ids = widgets().map((e) => e.dataset.widget);
        saved = G.clean(layout, ids);
        savedAt = Math.round(board.getBoundingClientRect().width) || savedAt;
        setPref('widget_grid', saved).catch(() => {});
        setPref('widget_grid_width', savedAt).catch(() => {});
        const order = G.readingOrder(layout, ids);                         // the phone's order follows what was arranged here
        if (order.join() !== ids.join()) for (const id of order) board.append(SECS[id]);      // moved only when it changed: a moved element loses a double-click
        return save(orderNow());
      },
      move(el, e) {
        e.preventDefault();
        const id = el.dataset.widget, r0 = el.getBoundingClientRect(), grab = { x: e.clientX - r0.left, y: e.clientY - r0.top }, pid = e.pointerId;
        placedNow.add(id);
        el.classList.add('dragging');
        let last = e;
        const follow = () => {
          el.style.transform = '';
          const r = el.getBoundingClientRect();
          el.style.transform = `translate(${last.clientX - grab.x - r.left}px, ${last.clientY - grab.y - r.top}px)`;
        };
        const move = (ev) => {
          if (ev.pointerId !== pid) return;
          ev.preventDefault(); last = ev;
          const b = board.getBoundingClientRect(), m = G.metrics(b.width), c = layout[id];
          const at = G.cellAt(m, ev.clientX - grab.x - b.left, ev.clientY - grab.y - b.top, c.w);
          layout[id] = { ...c, x: at.x, y: at.y };
          api.apply(id); follow(); api.guide(id);
          if (ev.clientY < 90) window.scrollBy(0, -12); else if (ev.clientY > window.innerHeight - 160) window.scrollBy(0, 12);
        };
        const up = (ev) => {
          if (ev.pointerId !== pid) return;
          window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
          el.classList.remove('dragging'); el.style.transform = ''; api.guide(null);
          api.apply(); api.persist();
        };
        window.addEventListener('pointermove', move, { passive: false }); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
      },
      resize(el, e) {
        e.preventDefault(); e.stopPropagation();
        const id = el.dataset.widget, r0 = el.getBoundingClientRect(), pid = e.pointerId;
        placedNow.add(id);
        el.classList.add('resizing');
        const move = (ev) => {
          if (ev.pointerId !== pid) return;
          ev.preventDefault();
          const b = board.getBoundingClientRect(), m = G.metrics(b.width), c = layout[id];
          const w = Math.max(G.minCols(id, sizeOf(id), b.width), Math.min(G.COLS - c.x, Math.round((ev.clientX - r0.left + G.GAPX) / m.stepX)));
          const h = CONTENT_H.has(id) ? 0 : Math.max(G.minRows(id, sizeOf(id)), G.rowsFor(ev.clientY - r0.top - (editExtra.get(id) || 0)));
          layout[id] = { ...c, w, h, ...(h ? { hs: sizeOf(id) } : {}) };
          api.apply(id); api.guide(id);
        };
        const up = (ev) => {
          if (ev.pointerId !== pid) return;
          window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
          el.classList.remove('resizing'); api.guide(null); api.apply(); api.persist();
        };
        window.addEventListener('pointermove', move, { passive: false }); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
      },
      fit(el) { const id = typeof el === 'string' ? el : el.dataset.widget, c = layout[id]; if (c) { layout[id] = { ...c, h: 0 }; api.apply(); api.persist(); } },
      // Keyboard: arrows move it a column or a row-step; with Alt they resize it.
      key(el, e) {
        const id = el.dataset.widget, c = layout[id];
        if (!c || !['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key)) return false;
        e.preventDefault();
        placedNow.add(id);
        const dx = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0, dy = e.key === 'ArrowDown' ? 4 : e.key === 'ArrowUp' ? -4 : 0;
        if (e.altKey && CONTENT_H.has(id)) layout[id] = { ...c, w: Math.max(G.minCols(id, sizeOf(id), board.getBoundingClientRect().width), Math.min(G.COLS - c.x, c.w + dx)), h: 0 };
        else if (e.altKey) {
          const rows = c.h || G.rowsFor(el.getBoundingClientRect().height);
          layout[id] = { ...c, w: Math.max(G.minCols(id, sizeOf(id), board.getBoundingClientRect().width), Math.min(G.COLS - c.x, c.w + dx)), h: dy ? Math.max(G.minRows(id, sizeOf(id)), rows + dy) : c.h, ...(dy ? { hs: sizeOf(id) } : {}) };
        } else layout[id] = { ...c, x: Math.max(0, Math.min(G.COLS - c.w, c.x + dx)), y: Math.max(0, c.y + dy) };
        api.apply(id); api.persist();
        return true;
      },
    };
    mq.addEventListener('change', () => api.apply());
    let lastW = 0, refitT = 0;
    new ResizeObserver(() => {
      const w = Math.round(board.getBoundingClientRect().width);
      if (!w || w === lastW) return;
      lastW = w;
      clearTimeout(refitT); refitT = setTimeout(api.refit, 150);
    }).observe(board);
    return api;
  })();
  const ROW = 4, GAP = 22;
  const pack = () => {
    if (grid.on()) { grid.apply(); return; }              // a desktop: the free grid places everything
    grid.off();
    for (const el of board.children) {
      if (!wide.matches || getComputedStyle(el).display === 'none') { el.style.gridRowEnd = ''; continue; }   // packed while editing too
      el.style.gridRowEnd = `span ${Math.max(1, Math.ceil((el.getBoundingClientRect().height + GAP) / ROW))}`;
    }
  };
  const sizes = new ResizeObserver(() => requestAnimationFrame(pack));
  new MutationObserver(() => { for (const el of board.children) sizes.observe(el); requestAnimationFrame(pack); })
    .observe(board, { childList: true, attributes: true, attributeFilter: ['hidden', 'class'], subtree: false });
  wide.addEventListener('change', pack);
  let editing = false;
  const tray = h('div', { class: 'home-tray', hidden: true });
  // Edit, at the right of Home's title band (28 Nov: "the edit pen should maybe be in a better position"): where the
  // other screens keep their actions (Notifications' Mark all read) and where Home Assistant has Edit dashboard. On a phone
  // the date is in the top bar, so the band is a slim row with only Edit at its right (23 Nov: not in the top bar).
  // A pencil and the word, so it says what it does. While arranging it is Done, in the same place, with Tidy up and Reset
  // layout beside it on a desktop; the band stays at the top as you scroll (wide screens).
  const editBtn = h('button', { type: 'button', class: 'home-edit-link', 'aria-label': 'Edit Home', title: 'Arrange Home',
    onclick: () => setEditing(!editing) });
  const drawEditBtn = () => editBtn.replaceChildren(...(editing ? ['Done'] : [icon(ICONS.pencil), h('span', { class: 'home-edit-words' }, 'Edit')]));
  drawEditBtn();
  // On a phone Edit is at the foot of Home instead, centred under the last widget (29 Nov: at the top right it was
  // awkward to reach); while arranging, Done is the bar at the bottom and stays at the top too.
  const editFoot = h('button', { type: 'button', class: 'home-edit-foot', onclick: () => setEditing(true) }, icon(ICONS.pencil), 'Edit Home');
  // Navbar… (3 Dec): while arranging, the menu too: a phone's bottom bar, or the side menu elsewhere (tab-bar-pick.js).
  const navLink = h('button', { type: 'button', class: 'linkish small home-nav-link', hidden: true, title: 'Change the menu',
    onclick: () => import('./tab-bar-pick.js').then((m) => m.openNavEditor(matchMedia('(max-width: 599px)').matches ? 'bottom' : 'side', isAdmin())) }, 'Navbar…');
  const headTools = h('span', { class: 'home-grid-tools', hidden: true },
    h('button', { type: 'button', class: 'btn quiet small home-tidy', title: 'Pack everything neatly, in the same order', onclick: () => grid.tidy() }, 'Tidy up'),
    h('button', { type: 'button', class: 'linkish small home-reset', onclick: () => grid.reset() }, 'Reset layout'));
  const SHOW = { next: () => { showNext(data && data.today); nextSec.hidden = nextUp.hidden; }, weather: () => showWeather(), messages: () => showMessages(), coming: () => showComing(),
    lights: () => showLights(), lists: () => showLists(), calendar: () => {}, month: () => month.show(state && state.me && state.me.username), ask: () => {} };
  // Drawn again from what is already here, when its size changes: nothing is asked again.
  const REDRAW = { next: () => { showNext(data && data.today); nextSec.hidden = nextUp.hidden; }, weather: () => weatherData && drawWeather(weatherData), calendar: () => data && showToday(data.today),
    messages: () => drawMessages(), coming: () => comingData && drawComing(comingData), lights: () => lightsData && drawLights(lightsData),
    lists: () => listsData && drawListsData(listsData),
    month: () => month.redraw(), ask: () => {} };
  const markSize = (id) => { const el = SECS[id]; if (el) { el.classList.toggle('size-compact', compactOf(id)); el.classList.toggle('size-full', !compactOf(id)); } };

  function applyWidgets() {
    const order = chosen();
    for (const [id, w] of Object.entries(BANDS)) { w.el.hidden = !order.includes(id); bandPlace.draw(id); }       // the sign: on or off, in its place
    // In your order, then the ones not on Home, kept out of sight after the rest. Only what is out of place is moved: a
    // moved element loses its focus (Ask's box while you type, when Home is drawn again every minute).
    const want = [...order.filter((id) => SECS[id]), ...Object.keys(SECS).filter((id) => !order.includes(id))].map((id) => SECS[id]);
    want.forEach((el, i) => { if (board.children[i] !== el) board.insertBefore(el, board.children[i] || null); });
    for (const [id, el] of Object.entries(SECS)) {
      markSize(id);
      el.classList.toggle('off', !order.includes(id));
    }
    drawTray();
  }
  // 1 Dec: an order set on the phone changed the desktop too (and back). The first change made on a phone gives it
  // a layout of its own, from what it shows now; the desktop is left as it was. "Same as desktop" puts it back.
  function ownFromNow() {
    if (!phoneScreen.matches || phoneMode() === 'own') return;
    saveOwn(clonedList());
    setPref('phone_layout', 'own');
    drawPhoneSeg();
    phoneNote.textContent = 'This phone now has a separate layout; the computer\'s is unchanged.';
  }
  async function save(order) {
    ownFromNow();
    if (phoneOwn()) return saveOwn(order.map((id) => ({ id, size: sizeOf(id) })));       // the phone's own list; the desktop's untouched
    await setPref('widgets', order);
    if (!getPref('widgets_v2', false)) await setPref('widgets_v2', true).catch(() => {});
  }
  const orderNow = () => [...[...board.children].filter((el) => !el.classList.contains('off')).map((el) => el.dataset.widget),
    ...Object.keys(BANDS).filter(on)];            // the sign is chosen the same way, though it is not on the board
  // F42: the homelab widgets the server offers (gateway/widgets.py), added to the ones above. One that
  // is not set up is offered only to whoever can set it up.
  const KINDS = {};
  // The Las Vegas sign lives in the title band, between the date and the pencil (wide screens), not on the board.
  const bandSlot = h('div', { class: 'home-band' });
  const BANDS = {};
  // Where the sign sits and how wide it is (2 Dec: "choose where the centre is in that section between the date and the
  // Edit button, and how wide it is, by pulling on either side and it opening equally"). Kept per person as fractions of the
  // free space (`band_place`: {id: {c: centre, w: width}}), so a narrower or wider window keeps it in proportion. Never over
  // the date or the buttons, never narrower than a readable stretch of its text (with its Set up… and ✕ while arranging);
  // near one end the nearer side limits the width. Not set: as before, centred, at most 820 px.
  const bandPlace = (() => {
    const KEY = 'band_place';
    const all = () => { const v = getPref(KEY, {}); return v && typeof v === 'object' && !Array.isArray(v) ? v : {}; };
    const saved = (id) => { const p = all()[id]; return p && Number.isFinite(p.c) && Number.isFinite(p.w) ? p : null; };
    const now = {};                 // id → {c, w}: what is shown (the saved place, or where it is being moved to)
    const W = () => bandSlot.clientWidth;
    // The narrowest it may be: about 12 letters of its text, and its controls while arranging
    const minPx = (el) => {
      const em = parseFloat(getComputedStyle(el.querySelector('.mq-item') || el).fontSize) || 15;
      const bar = el.querySelector(':scope > .band-bar');
      return Math.round(em * 12 + (bar ? bar.getBoundingClientRect().width : 0));
    };
    // Fractions → pixels in the free space, clamped
    function fit(el, c, w) {
      const total = W(), min = Math.min(total, minPx(el));
      c = Math.min(1 - min / 2 / total, Math.max(min / 2 / total, c));
      const half = Math.max(min / 2, Math.min((w * total) / 2, c * total, (1 - c) * total));
      return { left: c * total - half, width: 2 * half, c, w: (2 * half) / total };
    }
    function draw(id) {
      const el = BANDS[id]?.el, p = now[id] || saved(id);
      if (!el) return;
      if (!p || !W()) { el.classList.remove('placed'); el.style.marginLeft = el.style.width = ''; return; }
      const f = fit(el, p.c, p.w);
      el.classList.add('placed');
      el.style.marginLeft = `${f.left.toFixed(1)}px`; el.style.width = `${f.width.toFixed(1)}px`;
    }
    // Where it is now, as fractions (also when nothing is saved: its default place)
    function current(el) {
      const s = bandSlot.getBoundingClientRect(), r = el.getBoundingClientRect();
      return { c: (r.left + r.width / 2 - s.left) / s.width, w: r.width / s.width };
    }
    let saveT = 0;
    function keep(id, el, p, later = false) {
      const f = fit(el, p.c, p.w), v = { c: +f.c.toFixed(4), w: +Math.min(1, f.w).toFixed(4) };
      now[id] = v; draw(id);
      clearTimeout(saveT);
      const go = () => setPref(KEY, { ...all(), [id]: v }).catch(() => {});
      if (later) saveT = setTimeout(go, 300); else go();
    }
    // Dragging the sign moves its centre; dragging one of its edges opens or closes both sides alike, about the centre.
    function press(id, el, e, edge) {
      if (e.button > 0) return;
      e.preventDefault(); e.stopPropagation();
      const pid = e.pointerId, x0 = e.clientX, start = current(el), total = W(), s = bandSlot.getBoundingClientRect();
      el.classList.add(edge ? 'sizing' : 'moving');
      const move = (m) => {
        if (m.pointerId !== pid) return;
        m.preventDefault();
        if (edge) { const half = Math.abs(m.clientX - (s.left + start.c * total)); now[id] = { c: start.c, w: (2 * half) / total }; }
        else now[id] = { c: start.c + (m.clientX - x0) / total, w: start.w };
        draw(id);
      };
      const up = (u) => {
        if (u.pointerId !== pid) return;
        window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
        el.classList.remove('sizing', 'moving');
        if (now[id]) keep(id, el, now[id]);
      };
      window.addEventListener('pointermove', move, { passive: false }); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
    }
    // The keyboard: ←/→ move it, Alt+←/→ (or −/+) make it narrower or wider
    function key(id, el, e) {
      if (e.target !== el) return;
      const total = W(), p = current(el);
      const wider = e.key === '+' || e.key === '=' || (e.altKey && e.key === 'ArrowRight');
      const narrower = e.key === '-' || e.key === '_' || (e.altKey && e.key === 'ArrowLeft');
      if (wider || narrower) p.w += ((wider ? 1 : -1) * 40) / total;
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') p.c += ((e.key === 'ArrowRight' ? 1 : -1) * (e.shiftKey ? 80 : 20)) / total;
      else return;
      e.preventDefault();
      keep(id, el, p, true);
    }
    // While arranging: an edge to pull on each side, the sign itself to move, and the keys
    function arrange(id, el, on) {
      el.querySelectorAll(':scope > .band-edge').forEach((x) => x.remove());
      el.onpointerdown = el.onkeydown = null;
      if (!on) { el.removeAttribute('tabindex'); el.removeAttribute('aria-label'); el.removeAttribute('role'); el.title = ''; return; }
      const edge = (side) => {
        const g = h('span', { class: `band-edge ${side}`, 'aria-hidden': 'true', title: 'Drag to make it wider or narrower (both sides alike)' });
        g.addEventListener('pointerdown', (e) => press(id, el, e, side));
        return g;
      };
      el.append(edge('left'), edge('right'));
      el.tabIndex = 0;
      el.setAttribute('role', 'group');
      el.setAttribute('aria-label', `${WIDGETS[id]}: arrow keys move it, Alt+arrow keys or plus and minus make it wider or narrower`);
      el.title = 'Drag to move · pull either side to make it wider or narrower';
      el.onpointerdown = (e) => { if (!e.target.closest('button, a, input, .band-bar, .band-edge')) press(id, el, e, null); };
      el.onkeydown = (e) => key(id, el, e);
    }
    new ResizeObserver(() => { for (const id of Object.keys(BANDS)) draw(id); }).observe(bandSlot);
    return { draw, arrange };
  })();
  function addKinds(list) {
    for (const k of list || []) {
      KINDS[k.id] = k;
      if (SECS[k.id] || BANDS[k.id]) continue;
      const w = homelabWidget(k, { onChange: () => drawTray(), compact: () => compactOf(k.id) });
      if (BAND.has(k.id)) {
        BANDS[k.id] = w; WIDGETS[k.id] = k.name; SHOW[k.id] = w.show;
        w.el.dataset.widget = k.id; w.el.classList.add('home-band-widget');
        bandSlot.append(w.el);
        continue;
      }
      WIDGETS[k.id] = k.name;
      SECS[k.id] = w.el;
      SHOW[k.id] = w.show;
      REDRAW[k.id] = w.redraw;
      w.el.dataset.widget = k.id; w.el.classList.add('home-widget');
    }
  }
  function drawTray() {
    const hidden = Object.keys(WIDGETS).filter((id) => !on(id) && (!KINDS[id] || KINDS[id].set_up || KINDS[id].can_set_up));
    headTools.hidden = !editing || !grid.on();         // Tidy up and Reset layout: the desktop grid's, beside Done
    tray.replaceChildren(h('span', { class: 'label' }, hidden.length ? 'Add' : 'Every widget is on Home'),
      ...hidden.map((id) => h('button', { type: 'button', class: 'chip home-add', onclick: async () => {
        save([...orderNow(), id]); applyWidgets(); decorate(); SHOW[id](); grid.apply();
      } }, `+ ${WIDGETS[id]}`)));
  }
  // Compact or Full, in the widget's bar while arranging; kept with your login, redrawn at once. On a desktop the widget
  // is then as tall as its new content (29 Nov: Next turned Compact kept Full's height, a gap under it), and as
  // wide as the new size's minimum if it was narrower.
  function sizeSwitch(id) {
    if (ONE_SIZE.has(id)) return null;                 // one size only (Ask)
    const now = sizeOf(id);
    return h('div', { class: 'widget-size', role: 'group', 'aria-label': `${WIDGETS[id]} size` }, ...SIZES.map(([k, label]) => h('button', {
      type: 'button', class: k === now ? 'on' : '', 'aria-pressed': String(k === now), onclick: () => {
        if (k === sizeOf(id)) return;
        ownFromNow();
        if (phoneOwn()) saveOwn(orderNow().map((x) => ({ id: x, size: x === id ? k : sizeOf(x) })));
        else setPref('widget_sizes', { ...(getPref('widget_sizes', {}) || {}), [id]: k });     // kept in the background; the page at once
        markSize(id); REDRAW[id]?.(); decorate();
        if (grid.on()) { grid.apply(id); grid.fit(id); grid.persist(); }
      } }, label)));
  }
  // Set up… (2 Dec: "some widgets you can set up in the edit, some you can't"): every widget with something to set up
  // has it, the same word in the same place, whether it is a band across the top or a widget in the grid (a homelab one
  // in the grid had none). Weather's is its places.
  function setUp(id) {
    const k = KINDS[id];
    if (!k || !k.can_set_up) return null;
    return h('button', { type: 'button', class: 'linkish small widget-setup', title: `Set up ${WIDGETS[id] || k.name}`,
      onclick: () => setupSheet(k, () => { forget(`/api/v2/widgets/${id}`); SHOW[id]?.(); }) }, 'Set up…');
  }
  function decorate() {
    for (const [id, w] of Object.entries(BANDS)) {
      w.el.querySelector(':scope > .widget-bar')?.remove();
      bandPlace.arrange(id, w.el, editing && on(id));
      if (!editing || !on(id)) { bandPlace.draw(id); continue; }
      w.el.prepend(h('div', { class: 'widget-bar band-bar' },
        setUp(id),
        h('button', { type: 'button', class: 'widget-remove', 'aria-label': `Take ${WIDGETS[id]} off Home`, title: 'Take off Home', onclick: async () => {
          save(orderNow().filter((x) => x !== id)); applyWidgets(); decorate();      // at once; kept in the background (24 Nov: it took a second)
        } }, icon(ICONS.trash))));
      bandPlace.draw(id);                              // its controls may need it a little wider
    }
    // A phone (the list, not the desktop grid) shows Edit as a true preview too (2 Dec): each widget as after Done, a name
    // tag on its outline, and its controls in a pill over its top edge only once it is tapped (or a control has the focus).
    const pill = !grid.on();
    if (picked && (!editing || !pill || picked.classList.contains('off'))) pick(null);
    for (const [id, el] of Object.entries(SECS)) {
      el.querySelector(':scope > .widget-bar')?.remove();
      el.querySelector(':scope > .widget-tag')?.remove();
      if (!editing) continue;
      const barId = `widget-bar-${id}`;
      // The tag is a button for the keyboard: Enter shows or hides the widget's controls (a tap anywhere on the widget does)
      if (pill) el.prepend(h('button', { type: 'button', class: 'widget-name widget-tag', 'aria-expanded': String(picked === el), 'aria-controls': barId,
        'aria-label': `${WIDGETS[id]}: its controls`, onclick: () => pick(picked === el ? null : el) }, WIDGETS[id]));
      const handle = h('button', { type: 'button', class: 'widget-handle', 'aria-label': `Move ${WIDGETS[id]}`, title: 'Drag to move' }, '⠿');
      handle.addEventListener('pointerdown', (e) => (grid.on() ? grid.move(el, e) : drag(el, e)));
      handle.addEventListener('keydown', (e) => {                         // keyboard: arrows move it
        if (grid.on()) { if (grid.key(el, e)) handle.focus(); return; }
        if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
        e.preventDefault();
        if (moveBy(el, e.key === 'ArrowUp' ? -1 : 1)) handle.focus();
      });
      // On the phone's list, Up and Down too (28 Nov): moving without dragging.
      const step = (up) => h('button', { type: 'button', class: 'widget-step', 'aria-label': `Move ${WIDGETS[id]} ${up ? 'up' : 'down'}`, title: up ? 'Move up' : 'Move down',
        onclick: (e) => { const b = e.currentTarget; if (moveBy(el, up ? -1 : 1)) b.focus(); } }, up ? '↑' : '↓');
      const bar = h('div', { class: pill ? 'widget-bar widget-pill' : 'widget-bar', id: barId },
        pill ? null : handle, pill ? null : h('span', { class: 'widget-name' }, WIDGETS[id]),       // a phone: a long press anywhere moves it, and Up/Down
        pill ? h('span', { class: 'widget-steps' }, step(true), step(false)) : null,
        sizeSwitch(id),
        // Its phone alerts, in Settings › Notifications (30 Nov): a widget that can raise a problem.
        KINDS[id]?.alerts ? h('a', { class: 'linkish small widget-alerts', href: `#/settings/notifications/${id}` }, 'Alerts…') : null,
        id === 'weather' ? h('button', { type: 'button', class: 'linkish small widget-setup', title: 'Which places it shows', 'aria-expanded': String(!!el.querySelector('.home-places-edit')), onclick: (e) => {
          const open = el.querySelector('.home-places-edit');
          if (open) open.remove(); else el.querySelector('.widget-bar').after(placesEditor());
          e.currentTarget.setAttribute('aria-expanded', String(!open));
        } }, 'Set up…') : setUp(id),
        h('button', { type: 'button', class: 'widget-remove', 'aria-label': `Take ${WIDGETS[id]} off Home`, title: 'Take off Home', onclick: async () => {
          ownFromNow();
          if (phoneOwn()) { save(orderNow().filter((w) => w !== id)); applyWidgets(); decorate(); return; }   // the phone's own list only
          grid.forget(id); save(orderNow().filter((w) => w !== id)); applyWidgets(); decorate(); grid.apply(); grid.persist();   // the page first, the saving after
        } }, icon(ICONS.trash)));
      if (pill) el.querySelector(':scope > .widget-tag').after(bar); else el.prepend(bar);
    }
  }
  // The widget whose controls show on a phone: one at a time; a tap on another moves it, a tap on nothing (or Done) clears it.
  let picked = null;
  function pick(el) {
    if (picked && picked !== el) picked.classList.remove('picked');
    picked = el && el.isConnected ? el : null;
    picked?.classList.add('picked');
    for (const t of board.querySelectorAll(':scope > .home-widget > .widget-tag')) t.setAttribute('aria-expanded', String(t.parentElement === picked));
  }
  const pickable = () => editing && !grid.on();
  board.addEventListener('click', (e) => {
    if (!pickable() || e.target.closest(CONTROLS)) return;
    const el = e.target.closest('.home-widget');
    if (el && el.parentElement === board) pick(el);
  });
  board.addEventListener('focusin', (e) => {                // the keyboard: a widget is picked as the focus comes into it
    if (!pickable()) return;
    const el = e.target.closest('.home-widget');
    if (el && el.parentElement === board && el !== picked) pick(el);
  });
  // (the path as it was when clicked: a control that redraws its widget's bar is no longer in the page by the time the click
  // gets here)
  const unpick = (e) => { if (picked && !e.composedPath().some((n) => n.parentElement === board)) pick(null); };
  document.addEventListener('click', unpick);
  // One place up or down the phone's list; false at either end.
  function moveBy(el, by) {
    const sib = by < 0 ? el.previousElementSibling : el.nextElementSibling;
    if (!sib || sib.classList.contains('off')) return false;
    if (by < 0) sib.before(el); else sib.after(el);
    save(orderNow());
    return true;
  }
  // Phone layout (28 Nov): "Same as computer" or "Separate" (5 Dec words), in the edit bar on a phone (and in
  // Settings › Layout). Home redraws at once on a phone; on a desktop nothing there changes.
  const phoneSeg = h('div', { class: 'home-phone-mode', role: 'group', 'aria-label': 'Phone layout', hidden: true },
    h('span', { class: 'home-phone-label' }, 'Phone layout:'),
    h('span', { class: 'widget-size' }, ...[['same', 'Same as computer'], ['own', 'Separate']].map(([k, label]) => h('button', {
      type: 'button', 'data-mode': k, title: k === 'own' ? 'The phone has its own widgets, order and sizes' : 'The phone shows the computer\'s widgets, in its order',
      onclick: () => { if (phoneMode() === k) return; setPhoneMode(k); phoneNote.textContent = ''; drawPhoneSeg(); if (phoneScreen.matches) relayout(); } }, label))),
    h('span', { class: 'home-phone-note', role: 'status' }));
  const phoneNote = phoneSeg.querySelector('.home-phone-note');
  // On a phone only (2 Dec: on a desktop it changed nothing you could see); Settings › Layout has it everywhere.
  const drawPhoneSeg = () => {
    phoneSeg.hidden = !editing || !phoneScreen.matches;
    for (const b of phoneSeg.querySelectorAll('button')) { const on = b.dataset.mode === phoneMode(); b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); }
  };
  // The phone's list or the desktop's: again, as it should be now (the switch, or the window across 1100 px).
  function relayout() {
    applyWidgets();
    if (editing) decorate();
    REDRAW.calendar();
    for (const id of chosen()) if (id !== 'calendar' && SHOW[id]) SHOW[id]();
    requestAnimationFrame(pack);
  }
  phoneScreen.addEventListener('change', () => { if (alive) drawPhoneSeg(); if (alive && phoneMode() === 'own') relayout(); else if (alive && editing) decorate(); });
  function setEditing(v) {
    editing = v;
    requestAnimationFrame(() => requestAnimationFrame(() => grid.syncGrips()));
    board.classList.toggle('editing', v);
    tray.hidden = !v;
    navLink.hidden = !v;
    drawEditBtn();
    editBtn.setAttribute('aria-label', v ? 'Done arranging' : 'Edit Home'); editBtn.title = v ? 'Done' : 'Arrange Home';
    editBtn.classList.toggle('done', v);
    editFoot.hidden = v;
    if (!v) pick(null);
    askForm.inert = v;                                  // the Ask box is a preview while arranging: nothing to type in or press
    if (!v) for (const el of board.querySelectorAll('.home-places-edit')) el.remove();
    const before = v && grid.on() ? grid.contentHeights() : null;
    decorate(); drawTray(); drawPhoneSeg();
    if (grid.on()) grid.editing(before);
    // Done (2 Dec: "when people click done the homepage fills upwards"): the edit bars and the Add row gone, Home
    // packs up again and goes back to its top, smoothly (at once for someone who asked for less motion).
    if (!v) { requestAnimationFrame(pack); toTop(); }
  }
  function toTop() {
    const still = document.documentElement.dataset.anim === 'off' || matchMedia('(prefers-reduced-motion: reduce)').matches;
    const behavior = still ? 'auto' : 'smooth';
    for (let el = root.parentElement; el && el !== document.body; el = el.parentElement) if (el.scrollTop > 0) el.scrollTo({ top: 0, behavior });
    if (window.scrollY > 0) window.scrollTo({ top: 0, behavior });
  }
  // The calendar lines open the Calendar (27 Nov). They are not links, so a long press on one still starts Edit;
  // while arranging, a tap does nothing.
  const follow = (e) => {
    const el = e.target.closest('[data-href]');
    if (!el || e.target.closest('a') || board.classList.contains('editing')) return;
    if (e.type === 'keydown' && e.key !== 'Enter') return;
    location.hash = el.dataset.href;
  };
  board.addEventListener('click', follow);
  board.addEventListener('keydown', follow);
  // A long press on a widget also starts Edit (as a phone's home screen does).
  let pressT = null;
  board.addEventListener('pointerdown', (e) => {
    if (editing || e.pointerType === 'mouse' || e.target.closest('a, button, input, textarea')) return;
    const x = e.clientX, y = e.clientY;
    pressT = setTimeout(() => { navigator.vibrate?.(10); setEditing(true); }, 550);
    const cancel = (ev) => { if (!ev || ev.type !== 'pointermove' || Math.hypot(ev.clientX - x, ev.clientY - y) > 10) { clearTimeout(pressT); off(); } };
    const off = () => { board.removeEventListener('pointermove', cancel); board.removeEventListener('pointerup', cancel); board.removeEventListener('pointercancel', cancel); };
    board.addEventListener('pointermove', cancel); board.addEventListener('pointerup', cancel); board.addEventListener('pointercancel', cancel);
  });

  // While arranging, the whole widget picks up, not only its handle (28 Nov: "we should be able to grab it from almost
  // anywhere in its boundary"). Its own controls stay controls: Compact/Full, Places and its editor, ✕, any button, link or
  // box (the resize corner is in a layer of its own). A mouse picks it up once it moves a few pixels (a plain click moves
  // nothing); a finger after a short press without moving, so a swipe over Home still scrolls the page. While one is held,
  // the page does not scroll under the finger, and the click that ends a drag is swallowed: a drag never presses anything.
  const CONTROLS = 'button, a, input, select, textarea, label, [contenteditable], .widget-size, .home-place';
  const LIFT_MS = 380, TOUCH_SLOP = 10, MOUSE_SLOP = 4;
  let lifted = false;
  board.addEventListener('touchmove', (e) => { if (lifted && e.cancelable) e.preventDefault(); }, { passive: false });
  board.addEventListener('contextmenu', (e) => { if (editing && !e.target.closest(CONTROLS)) e.preventDefault(); });   // a long press: no menu
  board.addEventListener('pointerdown', (e) => {
    if (!editing || e.button > 0 || lifted || e.target.closest(CONTROLS)) return;
    const el = e.target.closest('.home-widget');
    if (!el || el.parentElement !== board) return;
    const touch = e.pointerType === 'touch', pid = e.pointerId, x0 = e.clientX, y0 = e.clientY;
    if (!touch) e.preventDefault();                       // no words selected by a mouse drag
    let timer = null;
    const off = () => {
      clearTimeout(timer);
      window.removeEventListener('pointermove', watch); window.removeEventListener('pointerup', quit); window.removeEventListener('pointercancel', quit);
    };
    const lift = () => {
      off();
      lifted = true;
      el.classList.add('lifted');
      document.documentElement.classList.add('widget-moving');
      if (touch) navigator.vibrate?.(10);
      // Picked up where it was first touched: the widget keeps the same spot under the pointer.
      (grid.on() ? grid.move : drag)(el, { pointerId: pid, clientX: x0, clientY: y0, preventDefault() {}, stopPropagation() {} });
      const end = (u) => {
        if (u.pointerId !== pid) return;
        window.removeEventListener('pointerup', end); window.removeEventListener('pointercancel', end);
        lifted = false;
        el.classList.remove('lifted');
        document.documentElement.classList.remove('widget-moving');
        const eat = (c) => { c.preventDefault(); c.stopPropagation(); };
        window.addEventListener('click', eat, { capture: true, once: true });
        setTimeout(() => window.removeEventListener('click', eat, { capture: true }), 80);
      };
      window.addEventListener('pointerup', end); window.addEventListener('pointercancel', end);
    };
    const watch = (m) => {
      if (m.pointerId !== pid) return;
      const far = Math.hypot(m.clientX - x0, m.clientY - y0);
      if (touch) { if (far > TOUCH_SLOP) off(); }          // moved before the press was long enough: a scroll
      else if (far > MOUSE_SLOP) lift();
    };
    const quit = (u) => { if (u.pointerId === pid) off(); };
    if (touch) timer = setTimeout(lift, LIFT_MS);
    window.addEventListener('pointermove', watch); window.addEventListener('pointerup', quit); window.addEventListener('pointercancel', quit);
  });

  // Dragging: the widget follows the pointer; it swaps places with the widget it is moved over (a list on a
  // phone, two columns on a wide screen), and the page scrolls when the pointer nears the top or bottom.
  function drag(el, e) {
    e.preventDefault();
    // Listened for on the window: moving the widget in the page would end a pointer capture on its handle.
    const id = e.pointerId;
    const r0 = el.getBoundingClientRect();
    const grab = { x: e.clientX - r0.left, y: e.clientY - r0.top };
    el.classList.add('dragging');
    let last = e;
    const place = () => {
      el.style.transform = '';
      const r = el.getBoundingClientRect();
      el.style.transform = `translate(${last.clientX - grab.x - r.left}px, ${last.clientY - grab.y - r.top}px)`;
    };
    const move = (ev) => {
      if (ev.pointerId !== id) return;
      ev.preventDefault();
      last = ev;
      const over = [...board.children].find((s) => s !== el && !s.classList.contains('off') && (() => {
        const b = s.getBoundingClientRect(); return ev.clientX >= b.left && ev.clientX <= b.right && ev.clientY >= b.top && ev.clientY <= b.bottom;
      })());
      if (over) {
        const kids = [...board.children];
        if (kids.indexOf(over) > kids.indexOf(el)) over.after(el); else over.before(el);
      }
      if (ev.clientY < 90) window.scrollBy(0, -12); else if (ev.clientY > window.innerHeight - 160) window.scrollBy(0, 12);
      place();
    };
    const up = (ev) => {
      if (ev.pointerId !== id) return;
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
      el.classList.remove('dragging'); el.style.transform = '';
      save(orderNow());
    };
    window.addEventListener('pointermove', move, { passive: false }); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
  }

  async function load() {
    let nb = { waiting: [], log: [] };
    try {
      [data, nb] = await Promise.all([getJSON('/api/v2/home'), getJSON('/api/v2/noticeboard').catch(() => nb)]);
    } catch (e) {
      if (alive) { statusWords.textContent = 'Home could not be loaded just now.'; statusWords.hidden = false; }
      return;
    }
    if (!alive) return;
    try { localStorage.setItem(SEEN_KEY, JSON.stringify({ day: new Date().toDateString(), data, nb })); } catch (e) { /* full or private */ }
    const first = !painted;
    paint(nb);
    painted = true;
    // From the cache: it brightens as the fresh data replaces it. From nothing: the content fades in.
    if (board.classList.contains('stale')) board.classList.remove('stale');
    else if (first) reveal(board);
  }

  // The last Home seen today on this device, drawn at once; load() replaces it a moment later.
  function fromLast() {
    try {
      const last = JSON.parse(localStorage.getItem(SEEN_KEY) || 'null');
      if (!last || last.day !== new Date().toDateString() || !last.data || !last.data.agent) return;
      data = last.data;
      paint(last.nb || { waiting: [], log: [] });
      painted = true;
      board.classList.add('stale');            // the last Home seen, quietly, until the fresh one is in
    } catch (e) { /* nothing kept */ }
  }

  function paint(nb) {
    if (!data.agent) {
      root.replaceChildren(h('div', { class: 'empty' }, h('h1', {}, 'No agent yet'),
        h('p', {}, 'No agent is set up for your account.')));
      return;
    }
    // Whether the AI computer is on shows on the logo now, on every screen (21 Nov).
    aiState(data.model_up, data.model_off_since);
    waitingLabel.textContent = nb.waiting.length ? `Waiting on you · ${nb.waiting.length}` : 'Waiting on you';
    // Not under an answer being typed (1 Dec): the cards wait for the next look (the words are kept anyway, drafts.js).
    if (!typing(waitingBox)) waitingBox.replaceChildren(...(nb.waiting.length ? nb.waiting.map((m) => requestCard(m, doing, load, { open: !!opened[m.id], onToggle: (v) => { opened[m.id] = v; } }))
      : [none('Nothing is waiting on you.')]));
    showToday(data.today);
    showNext(data.today);
    nextSec.hidden = nextUp.hidden;
    applyWidgets();
    if (editing) decorate();
    // "Since yesterday" lives in Notifications now (21 Nov).
    waitingSec.hidden = !nb.waiting.length;
    for (const id of chosen()) if (id !== 'next' && SHOW[id]) SHOW[id]();
    ask.placeholder = `Ask ${data.agent.display_name}…`;
    voice.mic.hidden = !data.agent.voice;                     // an agent without voice has no microphone
  }

  // The ask box: the question goes to Chat, which sends it in a new conversation.
  // The ask box (23 Nov: it took you somewhere that was not your agent). It is the chat's own composer now: a
  // box that grows, the microphone (tap to start, tap to finish), and Ask, which opens your agent's real chat and
  // sends the question there.
  const ask = h('textarea', { id: 'home-ask', rows: '1', placeholder: 'Ask your agent…', autocomplete: 'off', enterkeyhint: 'send' });
  const askNote = h('p', { class: 'when mx-note home-ask-note', role: 'status' });
  const askGrow = () => { ask.style.height = 'auto'; ask.style.height = `${Math.min(ask.scrollHeight + 2, 132)}px`; };
  const say = (t) => { askNote.replaceChildren(typeof t === 'string' ? document.createTextNode(t) : t); };
  const voice = createRecorder({ agent: () => (data && data.agent ? data.agent.name : ''), say,
    // A recording is sent as soon as its words are ready, as a voice message (see voice.js), to your agent's chat.
    onWords: (text, meta) => { ask.value = text; submitAsk(meta); } });
  const submitAsk = (spoken) => {
    const text = ask.value.trim();
    if (!text || !data || !data.agent) return;
    try { sessionStorage.setItem(ASK_KEY, JSON.stringify({ agent: data.agent.name, text, voice: spoken && spoken.seconds > 0 ? spoken : null })); } catch (err) { /* sent below anyway */ }
    askDraft.clear();
    // An agent on Matrix is asked in its own chat (#/chat/<agent>); the old web chat is a read-only archive now.
    location.hash = data.agent.matrix && mx.saved() ? `#/chat/${data.agent.name}` : `#/chat/${data.agent.name}/${Math.random().toString(36).slice(2, 12)}`;
  };
  const askForm = h('form', { class: 'home-ask', onsubmit: (e) => { e.preventDefault(); submitAsk(); } },
    h('label', { for: 'home-ask', class: 'sr' }, 'Ask your agent'), ask, voice.mic,
    h('button', { type: 'submit', class: 'btn ask-go', 'aria-label': 'Ask' }, h('span', { class: 'btn-words' }, 'Ask'), icon(ICONS.send)),
    voice.bar, askNote);
  askSec.append(askForm);
  ask.addEventListener('input', askGrow);
  const askDraft = keepDraft(ask, 'home-ask');                 // kept as it is typed (drafts.js), put back on the next Home
  // Shift+Enter or Alt+Enter: a new line (2 Dec); Enter asks.
  ask.addEventListener('keydown', (e) => { if (!newLineKey(e) && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submitAsk(); } });
  voice.resume();

  root.replaceChildren(h('div', { class: 'page home' },
    h('header', { class: 'home-head' },
      h('div', { class: 'home-date-row' }, h('h1', { class: 'home-date' }, new Date().toLocaleDateString([], DAY)), bandSlot, phoneSeg, navLink, headTools, editBtn), statusWords),
    tray,                                        // the widgets to add, at the top while arranging (2 Dec), above the widgets
    waitingSec,
    board,
    editFoot));
  addKinds((peek('/api/v2/widgets') || {}).v?.widgets);     // known from last time: in place at once
  applyWidgets();
  // #/home?edit=1 (5 Dec, Settings › Layout › Arrange Home): Home opens in its Edit; the link is then plain #/home again,
  // so going back or reloading shows Home as usual.
  if (new URLSearchParams(location.hash.split('?')[1] || '').has('edit')) {
    history.replaceState(history.state, '', '#/home');
    setEditing(true);
  }
  swr('/api/v2/widgets', 5 * MIN, (d) => {
    if (!alive || !d || d.error) return;
    const fresh = (d.widgets || []).filter((k) => !SECS[k.id]);
    addKinds(d.widgets);
    if (fresh.length) { applyWidgets(); if (editing) decorate(); for (const k of fresh) if (on(k.id)) SHOW[k.id](); }
  }, null);

  // Pulling down (app.js): everything kept is let go, and Home asks again (widgets included).
  if (state) state.refresh = async () => { clearAll(); await load(); };
  fromLast();
  await load();
  // The Agents tab, ready before the swipe (its script too: it loads when first needed, app.js).
  setTimeout(() => { if (alive) import('./chat.js').then((c) => c.warmAgents()).catch(() => {}); }, 300);
  timer = setInterval(() => { if (document.visibilityState === 'visible') load(); }, 60000);
  if (ask.value) askGrow();
  return () => { alive = false; clearInterval(timer); editBtn.remove(); voice.destroy(); askDraft.stop(); document.removeEventListener('click', unpick); };
}

// Chat calls this when it opens: a question asked on Home, still to be sent.
// Hand a question, typed or spoken, to the agent's chat, which sends it when it opens (Home's Ask, a recording on the
// Agents screen). voice: {seconds, wave} when it was spoken.
export function handOver(agent, text, voice) {
  try { sessionStorage.setItem(ASK_KEY, JSON.stringify({ agent, text, voice: voice && voice.seconds > 0 ? voice : null })); } catch (e) { /* sent below anyway */ }
}
// Words put in the agent's message box, not sent: the person finishes them (the Calendar's "Ask your agent", 27 Nov).
export function draftFor(agent, text) {
  try { sessionStorage.setItem(ASK_KEY, JSON.stringify({ agent, text, draft: true })); } catch (e) { /* nothing then */ }
}
export function takeDraft(agent) {
  try {
    const v = JSON.parse(sessionStorage.getItem(ASK_KEY) || 'null');
    if (v && v.draft && v.agent === agent && v.text) { sessionStorage.removeItem(ASK_KEY); return v.text; }
  } catch (e) { /* nothing waiting */ }
  return null;
}
// The same, with the voice message's length and shape when it was spoken: {text, voice}.
export function takeAskFull(agent) {
  try {
    const v = JSON.parse(sessionStorage.getItem(ASK_KEY) || 'null');
    if (v && !v.draft && v.agent === agent && v.text) { sessionStorage.removeItem(ASK_KEY); return { text: v.text, voice: v.voice || null }; }
  } catch (e) { /* nothing waiting */ }
  return null;
}
export function takeAsk(agent) {
  try {
    const v = JSON.parse(sessionStorage.getItem(ASK_KEY) || 'null');
    if (v && !v.draft && v.agent === agent && v.text) { sessionStorage.removeItem(ASK_KEY); return v.text; }
  } catch (e) { /* nothing waiting */ }
  return null;
}
