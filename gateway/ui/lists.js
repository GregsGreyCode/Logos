// One set of cards (4 Dec: "each list is its own card … a little circle that would show the owner"): the lists only
// you see and the household's are no longer two sections but one board in your one order, and each card says whose it is
// with a small round badge at its top left: your initial on a list only you see, a little house on the household's.
// The Lists screen (28 Nov): your personal lists (only you see them) and the shared ones (everyone in the household;
// also in the Home Assistant app where the lists are kept there, else Logos-kept prepared lists). Everything goes through your own agent's house key (/api/v2/lists, gateway/home.py), so the
// house service decides exactly as it does for the agent; while that agent is lowered, and for Delete and Make mine
// (which only it may do), Logos's own dashboard key is used instead. Add, tick, edit and remove items; make, move and delete lists.
// A wide screen (29 Nov: "in the home page we can move widgets but not the lists yet"): each section is a board of
// cards in columns, packed like Home's two columns, and the cards are dragged into your order by their handle (or the head
// of the card, with a mouse), or moved with the arrow keys on the handle. The order is yours, kept with your login (the
// "lists_order" pref) as Home keeps its widgets; a phone shows the lists in the same order, one under the other, and
// its handle drags a card up or down there too (2 Dec).
// The items (1 Dec: "drag or otherwise change the order of items in any list"): each item still to do has a grip
// at its left, dragged up or down with a finger or a mouse, or moved a place with the arrow keys; the new place is kept
// in the list itself (the house service's move_item, so the Home Assistant app and the agents see the same order).
// Folding (4 Dec: "stop us from having to scroll up and down across giant blocks"): each list folds to its head (name,
// how many are left, the house, the handle); which are open is yours, kept with your login ("lists_open"), so the screen
// opens as you left it. A list never opened is folded; one just made opens ready for its first item; one opened from
// Home is open for that visit. The pin on each list, yours or the household's, keeps it in your Home's Lists widget or
// takes it out ("lists_home"; nobody chose: every household list, no list of your own), and the order here is the
// order there. (A pin, not a house: the house says a list is the household's.)
import { h, api, getJSON, loading, emptyState, ask, dialog, formSheet, none, reveal, focusIfKeyboard, icon, ICONS } from './util.js';
import { getPref, setPref } from './prefs.js';
import { forget } from './cache.js';
import { movableAdd } from './add-move.js';
import { tip } from './setting.js';

// The badge's colour: as Calendar draws that calendar (calendar.js paletteFor): your pick, else the person's or Household's own.
function ownerColour(key, username) {
  const own = getPref('calendar_colours', {}) || {};
  if (/^#[0-9a-f]{6}$/i.test(own[key] || '')) return own[key];
  const cls = String(key === 'personal' ? username || '' : key).replace(/[^a-z0-9_-]/gi, '');
  return cls ? `var(--agent-${cls}, var(--${cls}, var(--accent)))` : 'var(--accent)';
}

const PATH = '/api/v2/lists';
const ORDER = 'lists_order';
const OPEN = 'lists_open';                     // the lists open here (their keys); any other is folded
const ON_HOME = 'lists_home';                  // { key: true | false }: in your Home's Lists widget or not, where you chose
const HOME_LISTS = '/api/v2/home/lists';       // Home's kept copy, asked again after the house is pressed
const ROW = 4, GAP = 20;                                  // the board's rows (px) and the gap under each card, as on Home
const CONTROLS = 'button, a, input, select, textarea, label, summary, form, .list-items, .list-done';

export async function listsView(root, rest, state) {
  const me = (state && state.me) || {};
  let alive = true, data = null, shown = false;
  let goTo = null;
  try { goTo = rest && rest[0] ? decodeURIComponent(rest[0]) : null; } catch (e) { /* a mangled address: just the Lists page */ }
  const wide = matchMedia('(min-width: 820px)');                     // the board, from an unfolded foldable up
  const msg = h('p', { class: 'when lists-msg', role: 'status' });
  // On a phone a round + over the bottom corner, as the Calendar's and Routines' (9 Dec: "It's currently not available
  // on the lists"), held and dragged the same way (add-move.js).
  const newBtn = h('button', { type: 'button', class: 'btn small lists-new', 'aria-label': 'New list' }, icon(ICONS.plus), h('span', { class: 'lists-new-word' }, 'New list'));
  const stillAdd = movableAdd(newBtn, 'lists');      // before the click below, so the release after a hold opens nothing
  newBtn.addEventListener('click', () => newList());
  const body = h('div', { class: 'lists-body' }, loading('cards', 2));
  // Who sees a list (the badges): behind an ⓘ beside the title, and New list at the header's end, as the Calendar's Add
  // (9 Dec: "why is new list on the right of the advice? and why is the advice not in an (i)"). A phone has no header
  // row: its ⓘ is on a slim row over the lists, and New list is the round +.
  const whose = h('p', { class: 'lists-whose' });
  const who = tip('who sees a list', whose);
  who.more.classList.add('lists-who-more');
  const band = h('header', { class: 'page-band' }, h('h1', {}, 'Lists'));
  const phoneMq = matchMedia('(max-width: 599px)');
  const headRow = h('div', { class: 'lists-sec-head' });
  const placeHead = () => { (phoneMq.matches ? headRow : band).append(who.btn, newBtn); };
  phoneMq.addEventListener('change', placeHead);
  placeHead();
  root.replaceChildren(h('div', { class: 'page lists-page' }, band,
    h('div', { class: 'lists-top' }, who.more, msg), body));

  async function load() {
    try { data = await getJSON(PATH); } catch (e) { data = { error: 'house_unavailable', lists: [] }; }
    if (alive) draw();
  }

  async function change(action, args, done = '') {
    msg.textContent = '';
    const r = await api(`${PATH}/${action}`, { method: 'POST', body: args }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok || out.error) {
      msg.textContent = out.message || 'That did not work just now: try again in a moment.';
      await load();
      return null;
    }
    await load();
    msg.textContent = out.note || done;
    return out;
  }

  const kindOf = (l) => (l.kind === 'personal' ? 'personal' : 'shared');
  // Who sees a household list, in words that hold for any number of people (4 Dec: not "you both"): the others by
  // name, from your household (the screen's ``others``), up to four; more, or none known, "everyone in the household".
  const ALL = 'everyone in the household';
  const others = () => {
    const o = (data && Array.isArray(data.others) ? data.others : []).filter(Boolean);
    return o.length && o.length <= 4 ? o : null;
  };
  const and = (o) => (o.length === 1 ? o[0] : `${o.slice(0, -1).join(', ')} and ${o[o.length - 1]}`);
  const them = () => (others() ? and(others()) : ALL);
  const us = () => (others() ? and(['you', ...others()]) : ALL);
  const usSee = () => (them() === ALL ? `${ALL} sees` : `${us()} see`);        // right for any number
  const cap = (t) => t.replace(/^./, (c) => c.toUpperCase());
  // Where the household's lists are kept: Home Assistant, or Logos itself (prepared lists, a household without it).
  const keptIn = () => (data && data.prepared ? 'Logos' : 'Home Assistant');
  const base = (l) => ({ list: l.name, kind: kindOf(l) });
  const keyOf = (l) => `${kindOf(l)}/${l.name}`;

  // ── Your order: the saved one first; a list not in it yet (new, or just shared) after the rest, as the house gives it ──
  function inOrder(lists) {
    const saved = getPref(ORDER, []);
    const at = new Map((Array.isArray(saved) ? saved : []).map((k, i) => [k, i]));
    return lists.map((l, i) => ({ l, i })).sort((a, b) => (at.get(keyOf(a.l)) ?? 1e6 + a.i) - (at.get(keyOf(b.l)) ?? 1e6 + b.i)).map((x) => x.l);
  }
  const orderNow = () => [...body.querySelectorAll('.list-card')].map((c) => c.dataset.key);

  // ── Folded or open, and on Home or not: yours, kept with your login. Lists that no longer exist are dropped as they are saved. ──
  const peeked = new Set();                      // open for this visit only (opened from Home on that list)
  const there = () => (data && !data.error && Array.isArray(data.lists) ? new Set(data.lists.map(keyOf)) : null);
  const openKeys = () => { const v = getPref(OPEN, []); return new Set(Array.isArray(v) ? v : []); };
  const isOpen = (l) => openKeys().has(keyOf(l)) || peeked.has(keyOf(l));
  async function keepOpen(key, on, quiet = false) {
    const set = openKeys(), now = there();
    if (on) set.add(key); else { set.delete(key); peeked.delete(key); }
    const next = [...set].filter((k) => k === key || !now || now.has(k));
    if (!(await setPref(OPEN, next)) && !quiet) msg.textContent = 'That could not be saved just now: this list opens as it was next time.';
  }
  const homeChoices = () => { const v = getPref(ON_HOME, {}); return v && typeof v === 'object' && !Array.isArray(v) ? v : {}; };
  const onHome = (l) => { const v = homeChoices()[keyOf(l)]; return typeof v === 'boolean' ? v : kindOf(l) === 'shared'; };
  async function keepOnHome(l, on) {
    const now = there(), key = keyOf(l);
    const next = Object.fromEntries(Object.entries(homeChoices()).filter(([k]) => k !== key && (!now || now.has(k))));
    next[key] = on;
    const ok = await setPref(ON_HOME, next);
    forget(HOME_LISTS);                          // Home asks again: a personal list comes only once it is chosen
    return ok;
  }
  async function keepOrder() {
    if (!(await setPref(ORDER, orderNow()))) msg.textContent = 'The new order could not be saved just now: try moving it again in a moment.';
  }

  // Packed (as Home's columns are): 4 px rows, each card spanning its height plus the gap, so a short card does not leave
  // a hole beside a long one. Reading order stays left to right, then down.
  function pack() {
    for (const el of body.querySelectorAll('.lists-board > .list-card')) {
      el.style.gridRowEnd = wide.matches ? `span ${Math.max(1, Math.ceil((el.getBoundingClientRect().height + GAP) / ROW))}` : '';
    }
  }
  const sizes = new ResizeObserver(() => requestAnimationFrame(pack));
  wide.addEventListener('change', pack);

  // One place earlier or later (the arrow keys on the handle); false at either end.
  function moveBy(el, by) {
    const sib = by < 0 ? el.previousElementSibling : el.nextElementSibling;
    if (!sib || !sib.classList.contains('list-card')) return false;
    if (by < 0) sib.before(el); else sib.after(el);
    pack();
    const cards = [...el.parentElement.children];
    msg.textContent = `${el.getAttribute('aria-label')}: ${cards.indexOf(el) + 1} of ${cards.length}.`;
    keepOrder();
    return true;
  }

  // Dragging (Home's way): the card follows the pointer and changes places with the card it is moved over, in its own
  // board, anywhere among the others, yours and the household's alike (whose it is changes only with Share or Make
  // mine, which ask first); the page scrolls near the
  // top or bottom. The click that ends a drag is swallowed: a drag never presses anything.
  let lifted = false;
  function drag(el, e) {
    const board = el.parentElement, pid = e.pointerId, r0 = el.getBoundingClientRect();
    const grab = { x: e.clientX - r0.left, y: e.clientY - r0.top }, was = orderNow().join('\n');
    lifted = true;
    el.classList.add('dragging');
    document.documentElement.classList.add('widget-moving');
    let last = e;
    const place = () => {
      el.style.transform = '';
      const r = el.getBoundingClientRect();
      el.style.transform = `translate(${last.clientX - grab.x - r.left}px, ${last.clientY - grab.y - r.top}px)`;
    };
    const move = (ev) => {
      if (ev.pointerId !== pid) return;
      ev.preventDefault();
      last = ev;
      const over = [...board.children].find((s) => s !== el && s.classList.contains('list-card') && (() => {
        const b = s.getBoundingClientRect(); return ev.clientX >= b.left && ev.clientX <= b.right && ev.clientY >= b.top && ev.clientY <= b.bottom;
      })());
      // Before or after the card it is over by which half the pointer is in: across the columns on a board, up or down
      // in one column (a phone). Swapping with any card it touched made a short card under a tall one flick back and
      // forth on every move (2 Dec: "lists can't be re-ordered"); by halves, a move never undoes itself.
      if (over) {
        const b = over.getBoundingClientRect(), cs = getComputedStyle(board);
        const cols = cs.display === 'grid' ? cs.gridTemplateColumns.split(' ').length : 1;
        const after = cols > 1 ? ev.clientX > b.left + b.width / 2 : ev.clientY > b.top + b.height / 2;
        if (after && over.nextElementSibling !== el) over.after(el);
        else if (!after && over.previousElementSibling !== el) over.before(el);
      }
      if (ev.clientY < 90) window.scrollBy(0, -12); else if (ev.clientY > window.innerHeight - 120) window.scrollBy(0, 12);
      place();
    };
    const up = (ev) => {
      if (ev.pointerId !== pid) return;
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
      lifted = false;
      el.classList.remove('dragging'); el.style.transform = '';
      document.documentElement.classList.remove('widget-moving');
      const eat = (c) => { c.preventDefault(); c.stopPropagation(); };
      window.addEventListener('click', eat, { capture: true, once: true });
      setTimeout(() => window.removeEventListener('click', eat, { capture: true }), 80);
      if (orderNow().join('\n') !== was) keepOrder();
    };
    window.addEventListener('pointermove', move, { passive: false }); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
    place();
  }
  // The handle picks the card up at once (finger or mouse), on a phone too (2 Dec); the head of the card does with
  // a mouse on a wide screen, once it moves a few pixels, so a plain click there still does what it did.
  body.addEventListener('pointerdown', (e) => {
    if (e.button > 0 || lifted) return;
    const el = e.target.closest('.lists-board > .list-card');
    if (!el) return;
    if (e.target.closest('.list-handle')) { e.preventDefault(); drag(el, e); return; }
    if (!wide.matches || e.pointerType !== 'mouse' || !e.target.closest('.list-head') || e.target.closest(CONTROLS)) return;
    const pid = e.pointerId, x0 = e.clientX, y0 = e.clientY;
    e.preventDefault();                                    // no words selected by a mouse drag
    const off = () => { window.removeEventListener('pointermove', watch); window.removeEventListener('pointerup', quit); };
    const watch = (m) => { if (m.pointerId === pid && Math.hypot(m.clientX - x0, m.clientY - y0) > 4) { off(); drag(el, { pointerId: pid, clientX: x0, clientY: y0 }); } };
    const quit = (u) => { if (u.pointerId === pid) off(); };
    window.addEventListener('pointermove', watch); window.addEventListener('pointerup', quit);
  });

  function newList() {
    const personal = !!(data && data.personal);
    const name = h('input', { id: 'list-new-name', type: 'text', maxlength: 40, autocomplete: 'off', placeholder: 'e.g. Video games' });
    const mine = h('input', { type: 'radio', name: 'list-kind', value: 'personal', checked: true });
    const ours = h('input', { type: 'radio', name: 'list-kind', value: 'shared' });
    const note = h('p', { class: 'when', role: 'status' });
    const d = dialog({ label: 'New list', form: true, cls: 'lists-dialog', onsubmit: async (e) => {
      e.preventDefault();
      const n = name.value.trim();
      if (!n) { note.textContent = 'Write a name first.'; name.focus(); return; }
      const shared = !personal || ours.checked;
      note.textContent = 'Making it…';
      const out = await change('create', { name: n, kind: shared ? 'shared' : 'personal' },
        shared ? `“${n}” is shared now: ${usSee()} it.` : `“${n}” is yours: only you see it.`);
      if (!out) { note.textContent = msg.textContent; return; }
      d.close();
      // It opens ready for its first item (4 Dec), and stays open until you fold it.
      const key = `${shared ? 'shared' : 'personal'}/${out.list || n}`;
      const said = msg.textContent;
      await keepOpen(key, true, true);
      draw();
      msg.textContent = said;
      setTimeout(() => {
        const el = body.querySelector(`.list-card[data-key="${CSS.escape(key)}"]`);
        if (!el) return;
        el.scrollIntoView({ block: 'nearest' });
        el.querySelector('.list-add input')?.focus({ preventScroll: true });
      }, 60);
    } },
    h('h2', {}, 'New list'),
    h('label', { for: 'list-new-name', class: 'field-label' }, 'Name'), name,
    personal ? h('fieldset', { class: 'lists-kind' }, h('legend', { class: 'field-label' }, 'Who is it for'),
      h('label', {}, mine, ' Just you: only you see it'), h('label', {}, ours, ' The household: everyone sees it')) : h('p', { class: 'when' }, 'Everyone in the household will see it.'),
    note,
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn' }, 'Make it'),
      h('button', { type: 'button', class: 'btn quiet', onclick: () => d.close() }, 'Cancel')));
    focusIfKeyboard(name);
  }

  async function move(l) {
    const toShared = kindOf(l) === 'personal';
    const yes = await ask(toShared
      ? { title: `Share “${l.name}”?`, text: `${cap(them())} will see it too, here and in Home Assistant. Its open items go with it; ticked ones are left out.`, yes: 'Share it' }
      : { title: `Make “${l.name}” just yours?`, text: 'Only you will see it. The others in the household no longer will: it leaves Home Assistant.', yes: 'Make it mine', danger: true });
    if (!yes) return;
    const wasOpen = isOpen(l), wasHome = onHome(l), oldKey = keyOf(l);
    const out = await change('move', { name: l.name, kind: kindOf(l), to: toShared ? 'shared' : 'personal' },
      toShared ? `“${l.name}” is shared now.` : `“${l.name}” is yours now.`);
    if (out && wasOpen) {                                  // it stays open where it went
      const said = msg.textContent;
      await keepOpen(`${toShared ? 'shared' : 'personal'}/${l.name}`, true, true);
      draw();
      msg.textContent = said;
    }
    // The pin goes with the list (4 Dec: "B"): on or off your Home as it was, whichever side it is on now. Only a
    // press of the pin changes that. (For the others in the household a list newly shared is as any shared one: on.)
    if (out) {
      const next = { ...homeChoices() };
      delete next[oldKey];
      next[`${toShared ? 'shared' : 'personal'}/${l.name}`] = wasHome;
      const said = msg.textContent;
      await setPref(ON_HOME, next);
      draw();
      msg.textContent = said;
    }
    if (out) forget(HOME_LISTS);
  }

  // A household list Home Assistant won't let go (4 Dec: its built-in shopping list, one renamed there, or no admin
  // login): no "Make mine", which would leave a copy beside it, but its items copied to a list of your own; it stays.
  async function copyMine(l) {
    const yes = await ask({ title: `Copy “${l.name}” to your lists?`,
      text: `${l.not_movable ? `It can't be made yours: ${l.not_movable}. ` : ''}Its items are copied to a list only you see; “${l.name}” stays as it is for ${us()}.`,
      yes: 'Copy it' });
    if (!yes) return;
    await change('move', { name: l.name, kind: 'shared', to: 'personal', copy: true }, `“${l.name}” is copied to your lists.`);
  }

  // Rename a list (9 Dec: "edit list titles (personal and shared lists)"): the pencil at the foot of the open card. The
  // same list under another name: its items, their order and what is ticked stay. What is yours about it goes with it
  // to the new name: open or folded, its place in your order, on your Home or not.
  function rename(l) {
    const input = h('input', { id: 'list-rename-name', type: 'text', maxlength: 40, autocomplete: 'off', value: l.name });
    formSheet({ title: 'Rename list', cls: 'lists-dialog', focus: input,
      body: [h('label', { for: 'list-rename-name', class: 'field-label' }, 'Name'), input],
      onSave: async () => {
        const n = input.value.trim().replace(/\s+/g, ' ');
        if (!n) { input.focus(); return 'Write a name first.'; }
        if (n === l.name) return true;
        const kind = kindOf(l), oldKey = keyOf(l), wasPeeked = peeked.has(oldKey);
        const open = openKeys(), order = getPref(ORDER, []), home = homeChoices();
        const out = await change('rename', { name: l.name, kind, new_name: n }, `“${l.name}” is “${n}” now.`);
        if (!out) return msg.textContent;
        const key = `${kind}/${out.list || n}`, said = msg.textContent;
        if (wasPeeked) { peeked.delete(oldKey); peeked.add(key); }
        if (open.has(oldKey)) { open.delete(oldKey); open.add(key); await setPref(OPEN, [...open]); }
        if (Array.isArray(order) && order.includes(oldKey)) await setPref(ORDER, order.map((k) => (k === oldKey ? key : k)));
        if (oldKey in home) { const { [oldKey]: on, ...rest } = home; await setPref(ON_HOME, { ...rest, [key]: on }); }
        forget(HOME_LISTS);
        draw();
        msg.textContent = said;
        return true;
      } });
  }

  // Delete a list (4 Dec: the household's too, Home Assistant's or Logos's own): it asks first, then Undo puts it back
  // with its items, their due dates and notes, ticked ones ticked. Whoever may change a household list may delete it,
  // as with its items; a list of your own only you (the house service gives you no one else's).
  async function remove(l) {
    const shared = kindOf(l) === 'shared';
    const n = l.items.length, what = n ? `with its ${n === 1 ? 'one item' : `${n} items`}` : 'empty as it is';
    const text = !shared ? `The list goes, ${what}. Only you saw it.`
      : `It goes for ${us()}, ${what}${keptIn() === 'Home Assistant' ? ', here and in the Home Assistant app' : ''}.`;
    const yes = await ask({ title: `Delete “${l.name}”?`, text: `${text} You can undo it straight after.`, yes: 'Delete', danger: true });
    if (!yes) return;
    const out = await change('delete', { name: l.name, kind: kindOf(l) }, '');
    if (!out) return;
    forget(HOME_LISTS);
    const undo = h('button', { type: 'button', class: 'linkish lists-undo', onclick: async () => { undo.disabled = true; await restore(l); } }, 'Undo');
    msg.replaceChildren(`“${l.name}” deleted. `, undo);
  }

  // Undo: the list made again, its items added in their order (with due dates and notes) and the ticked ones ticked.
  async function restore(l) {
    const kind = kindOf(l);
    const send = async (action, args) => {
      const r = await api(`${PATH}/${action}`, { method: 'POST', body: args }).catch(() => null);
      const out = r ? await r.json().catch(() => ({})) : {};
      return r && r.ok && !out.error ? out : null;
    };
    msg.textContent = `Putting “${l.name}” back…`;
    const made = await send('create', { name: l.name, kind });
    if (!made) { await load(); msg.textContent = `“${l.name}” could not be put back just now.`; return; }
    const name = made.list || l.name;
    let missed = 0;
    for (const i of l.items) {
      const ok = await send('add', { list: name, kind, item: i.text, due: i.due || '', details: i.details || '' })
        && (!i.done || await send('tick', { list: name, kind, item: i.text }));
      if (!ok) missed += 1;
    }
    forget(HOME_LISTS);
    await load();
    msg.textContent = missed ? `“${name}” is back, but ${missed} of its items could not be put back.` : `“${name}” is back.`;
  }

  // ── The order of the items ──
  // Where an item now sits, for the house: just after the item above it, or at the top.
  const placeOf = (li) => {
    const above = li.previousElementSibling;
    return above && above.dataset.text ? { after: above.dataset.text } : { to: 'top' };
  };
  async function reorder(l, li) {
    const text = li.dataset.text;
    await change('reorder', { ...base(l), item: text, ...placeOf(li) });
    const again = [...root.querySelectorAll(`.list-card[data-key="${CSS.escape(keyOf(l))}"] .item-handle`)]
      .find((b) => b.closest('.list-item')?.dataset.text === text);
    return again;
  }
  function itemMoveBy(l, li, by) {
    const sib = by < 0 ? li.previousElementSibling : li.nextElementSibling;
    if (!sib || !sib.dataset.text) return;
    if (by < 0) sib.before(li); else sib.after(li);
    li.querySelector('.item-handle')?.focus();
    const rows = [...li.parentElement.children];
    reorder(l, li).then((again) => {
      if (again) { again.focus(); msg.textContent = `${li.dataset.text}: ${rows.indexOf(li) + 1} of ${rows.length}.`; }
    });
  }
  // The row follows the pointer up and down and changes places with the row it passes the middle of; the page scrolls
  // near the top or bottom. Only within its own list. Let go: the house is told, if it moved.
  function itemDrag(l, li, e) {
    const ul = li.parentElement, pid = e.pointerId, was = [...ul.children].indexOf(li);
    const grab = e.clientY - li.getBoundingClientRect().top;          // where on the row it was picked up
    let last = e.clientY;
    li.classList.add('item-dragging');
    document.documentElement.classList.add('widget-moving');
    const place = () => {
      li.style.transform = '';
      li.style.transform = `translateY(${last - grab - li.getBoundingClientRect().top}px)`;
    };
    const move = (ev) => {
      if (ev.pointerId !== pid) return;
      ev.preventDefault();
      last = ev.clientY;
      for (const s of [...ul.children]) {
        if (s === li || !s.dataset.text) continue;
        const b = s.getBoundingClientRect(), mid = b.top + b.height / 2;
        const kids = [...ul.children], below = kids.indexOf(s) > kids.indexOf(li);
        if (below && last > mid) { s.after(li); } else if (!below && last < mid) { s.before(li); break; }
      }
      if (ev.clientY < 90) window.scrollBy(0, -12); else if (ev.clientY > window.innerHeight - 120) window.scrollBy(0, 12);
      place();
    };
    const up = (ev) => {
      if (ev.pointerId !== pid) return;
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
      li.classList.remove('item-dragging'); li.style.transform = '';
      document.documentElement.classList.remove('widget-moving');
      const eat = (c) => { c.preventDefault(); c.stopPropagation(); };
      window.addEventListener('click', eat, { capture: true, once: true });
      setTimeout(() => window.removeEventListener('click', eat, { capture: true }), 80);
      if ([...ul.children].indexOf(li) !== was) reorder(l, li);
    };
    window.addEventListener('pointermove', move, { passive: false }); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
  }

  // An item, in a form sheet (util.js; 3 Dec: Cancel and Save always in view, Save greyed until changed): its words,
  // and (4 Dec) its due date, its notes and the list it is on. Another list: added there (with its date and notes)
  // and taken off this one, as Home Assistant moves nothing between lists. A list that cannot hold dates or notes
  // says so, in the house service's words.
  function editItem(l, i) {
    const input = h('input', { type: 'text', id: 'list-edit-text', value: i.text, maxlength: 200, autocomplete: 'off' });
    const due = h('input', { type: 'date', id: 'list-edit-due', value: i.due || '' });
    const notes = h('textarea', { id: 'list-edit-notes', rows: 3, maxlength: 1000 }, i.details || '');
    const lists = (data && Array.isArray(data.lists) ? data.lists : []);
    const label = (x) => (kindOf(x) === 'personal' && lists.some((y) => y !== x && y.name === x.name) ? `${x.name} (yours)` : x.name);
    const where = h('select', { id: 'list-edit-list' }, ...lists.map((x) => h('option', { value: keyOf(x), selected: keyOf(x) === keyOf(l) ? '' : null }, label(x))));
    formSheet({ title: 'Edit item', cls: 'list-edit-sheet', focus: input,
      body: h('div', { class: 'st-form list-edit-form' },
        h('label', { for: 'list-edit-text', class: 'field-label' }, 'Item'), input,
        h('label', { for: 'list-edit-due', class: 'field-label' }, 'Due'), due,
        h('label', { for: 'list-edit-notes', class: 'field-label' }, 'Notes'), notes,
        lists.length > 1 ? [h('label', { for: 'list-edit-list', class: 'field-label' }, 'On the list'), where] : null),
      onSave: async () => {
        const t = input.value.trim();
        if (!t) { input.focus(); return 'Write something first.'; }
        const to = lists.find((x) => keyOf(x) === where.value) || l;
        if (keyOf(to) !== keyOf(l)) {
          const added = await change('add', { list: to.name, kind: kindOf(to), item: t, due: due.value, details: notes.value.trim() });
          if (!added) return msg.textContent;
          if (i.done) await change('tick', { list: to.name, kind: kindOf(to), item: t });
          return (await change('remove', { ...base(l), item: i.text }, `“${t}” is on ${to.name} now.`)) ? true : msg.textContent;
        }
        const what = { ...base(l), item: i.text };
        if (t !== i.text) what.new_title = t;
        if (due.value !== (i.due || '')) what.due = due.value;
        if (notes.value.trim() !== (i.details || '')) what.details = notes.value.trim();
        if (Object.keys(what).length === 3) return true;
        return (await change('change', what)) ? true : msg.textContent;
      } });
  }

  function itemRow(l, i, movable = false) {
    const box = h('button', { type: 'button', class: 'list-box', role: 'checkbox', 'aria-checked': String(!!i.done),
      'aria-label': i.done ? `Put back ${i.text}` : `Tick off ${i.text}` }, i.done ? icon(ICONS.check) : null);
    const grip = movable ? h('button', { type: 'button', class: 'item-handle', 'aria-label': `Move ${i.text}`,
      title: 'Drag to move · or the arrow keys', 'aria-describedby': 'lists-item-hint' }, '⠿')
      : h('span', { class: 'item-handle-space', 'aria-hidden': 'true' });   // the same place: alone on its list, or ticked
    // (2 Dec: every row's box and text start at the same place, with a grip or without)
    const row = h('li', { class: `list-item${i.done ? ' done' : ''}`, 'data-text': i.done ? null : i.text }, grip, box,
      h('button', { type: 'button', class: 'list-text', title: 'Edit', onclick: () => { msg.textContent = ''; editItem(l, i); } },
        h('span', {}, i.text),
        i.due || i.details ? h('span', { class: 'when block' }, [i.due && `Due ${i.due}`, i.details].filter(Boolean).join(' · ')) : null),
      h('button', { type: 'button', class: 'icon-btn list-remove', 'aria-label': `Remove ${i.text}`, title: 'Remove',
        onclick: (e) => { e.currentTarget.disabled = true; change('remove', { ...base(l), item: i.text }); } }, icon(ICONS.trash)));
    if (grip) {
      grip.addEventListener('pointerdown', (e) => { if (e.button > 0) return; e.preventDefault(); e.stopPropagation(); itemDrag(l, row, e); });
      grip.addEventListener('keydown', (e) => {
        const by = { ArrowUp: -1, ArrowDown: 1 }[e.key];
        if (!by) return;
        e.preventDefault();
        itemMoveBy(l, row, by);
      });
    }
    box.addEventListener('click', () => {
      box.disabled = true; row.classList.add('ticking'); box.setAttribute('aria-checked', String(!i.done));
      change(i.done ? 'untick' : 'tick', { ...base(l), item: i.text }, i.done ? `“${i.text}” is back on.` : '');
    });
    return row;
  }

  let cardNo = 0;
  // After an item is added (9 Dec: "the bottom of the list should still be visible", to keep adding): the page moves
  // down just enough that the end of the list is on screen, above a phone's tab bar: the whole foot of the card when
  // it fits with the Add box and the item just added, else the Add box. Never up, and nothing when it already shows.
  function showEnd(input) {
    const form = input.closest('.list-add'), el = input.closest('.list-card');
    if (!form || !el) return;
    const bar = document.querySelector('.tabbar'), barTop = bar && bar.getClientRects().length ? bar.getBoundingClientRect().top : innerHeight;
    const floor = Math.min(innerHeight, barTop) - 12, roof = 84 + 56;        // under the top bar, with room for the last item
    const box = form.getBoundingClientRect(), end = el.getBoundingClientRect().bottom;
    const to = end - box.top <= floor - roof ? end : box.bottom;
    if (to > floor) (document.scrollingElement || document.documentElement).scrollTop += Math.min(to - floor, Math.max(0, box.top - roof));
  }

  function card(l) {
    const open = l.items.filter((i) => !i.done), ticked = l.items.filter((i) => i.done);
    const input = h('input', { type: 'text', maxlength: 200, autocomplete: 'off', placeholder: 'Add an item', 'aria-label': `Add to ${l.name}` });
    const add = h('form', { class: 'list-add', onsubmit: async (e) => {
      e.preventDefault();
      const t = input.value.trim();
      if (!t) return;
      input.disabled = true;
      const out = await change('add', { ...base(l), item: t });
      const again = root.querySelector(`.list-card[data-key="${CSS.escape(`${kindOf(l)}/${l.name}`)}"] .list-add input`);
      if (out && again) { focusIfKeyboard(again); showEnd(again); }
    } }, input, h('button', { type: 'submit', class: 'btn small' }, 'Add'));
    const personal = kindOf(l) === 'personal';
    const handle = h('button', { type: 'button', class: 'list-handle', 'aria-label': `Move ${l.name}`,
      title: 'Drag to move · or the arrow keys', 'aria-describedby': 'lists-move-hint' }, '⠿');
    const key = keyOf(l), shownNow = isOpen(l);
    const bodyId = `list-body-${(cardNo += 1)}`;
    // Folded to its head or open: the name is the button (a thumb-sized target), with a chevron that turns.
    const inside = h('div', { class: 'list-body', id: bodyId, hidden: shownNow ? null : '' },
      open.length ? h('ul', { class: 'list-items' }, ...open.map((i) => itemRow(l, i, open.length > 1))) : none('Nothing on it.'),
      add,
      ticked.length ? h('details', { class: 'list-done' }, h('summary', {}, `Ticked (${ticked.length})`),
        h('ul', { class: 'list-items' }, ...ticked.map((i) => itemRow(l, i)))) : null);
    const fold = h('button', { type: 'button', class: 'list-toggle', 'aria-expanded': String(shownNow), 'aria-controls': bodyId,
      title: shownNow ? 'Fold this list' : 'Open this list',
      onclick: () => {
        const on = inside.hidden;                          // folded now: open it
        inside.hidden = !on;
        el.classList.toggle('folded', !on);
        fold.setAttribute('aria-expanded', String(on));
        fold.title = on ? 'Fold this list' : 'Open this list';
        msg.textContent = '';
        requestAnimationFrame(pack);
        keepOpen(key, on);
      } }, icon(ICONS.chevron), h('span', { class: 'list-name' }, l.name));
    // The pin (4 Dec): this list in your Home's Lists widget, or not. Yours alone: a household list you take off your
    // Home stays on everyone else's; a list of your own you put on is on your Home only. Its words ("On Home" / "Not on
    // Home") are at the foot of the open card, in its tooltip, and read out either way.
    const says = (on) => (on ? 'On Home' : 'Not on Home');
    const pinWords = h('span', { class: 'list-home-words' }, says(onHome(l)));
    // Two pins, one showing: in the head from 600 px up; on a phone at the foot of the open card with its words, so
    // the head has room for the name (app.css). A press of either sets both.
    const pins = [];
    const pinTitle = () => `${says(onHome(l))} · press to ${onHome(l) ? 'take it off' : 'put it on'} your Home`;
    const pin = (cls, ...more) => { const b = h('button', { type: 'button', class: `list-home${cls}`, 'aria-pressed': String(onHome(l)),
      'aria-label': `${l.name}: ${says(onHome(l))}`, title: pinTitle(),
      onclick: async () => {
        const on = !onHome(l);
        for (const x of pins) x.disabled = true;
        const ok = await keepOnHome(l, on);
        for (const x of pins) { x.disabled = false; x.setAttribute('aria-pressed', String(onHome(l))); x.setAttribute('aria-label', `${l.name}: ${says(onHome(l))}`); x.title = pinTitle(); }
        pinWords.textContent = footWords.textContent = says(onHome(l));
        msg.textContent = !ok ? 'That could not be saved just now: try again in a moment.'
          : on ? `“${l.name}” is on your Home now, in the Lists widget.` : `“${l.name}” is off your Home now. It stays here.`;
      } }, icon(ICONS.pin), ...more); pins.push(b); return b; };
    const footWords = h('span', {}, says(onHome(l)));
    const house = pin(''), footPin = pin(' list-home-foot', footWords);
    // Whose list (4 Dec): a small round badge at the card's top left, after the handle. Your initial: only you see it.
    // A little house: the household's, everyone sees it. (Another person's initial, should a list ever be shown that
    // is theirs: the house service gives you only your own, so today it is always yours or the household's.)
    const theirs = personal && l.owner && l.owner !== me.username ? String(l.owner_name || l.owner) : '';
    const whose = !personal ? (them() === ALL ? 'Household: everyone sees it' : `Household: ${us()} see it`) : theirs ? `${theirs}’s list` : 'Yours: only you see it';
    const person = theirs || me.display_name || me.username || '';
    const badge = h('span', { class: `list-owner ${personal ? 'person' : 'household'}`, role: 'img', 'aria-label': whose, title: whose,
      // Its colour is that calendar's on your Calendar (4 Dec): the one you picked there, else the person's own, else Household's.
      style: theirs ? null : `--owner: ${ownerColour(personal ? 'personal' : 'household', me.username)}` },
      personal ? (person.trim()[0] || '?').toUpperCase() : icon(ICONS.home));
    // The head never wraps: whose it is at the top left, the name (the fold button), how many are left, the pin, and
    // the handle outermost on the right, where a thumb holds a phone (4 Dec; on a phone, Settings › Layout › Phone hand:
    // Left puts it on the left: html.handles-left, app.css). Share / Make mine and Delete are at the foot of the open card.
    const foot = h('div', { class: 'list-foot' }, pinWords, footPin,
      !data.personal ? null
        : !personal && l.movable === false
          ? h('button', { type: 'button', class: 'btn small quiet list-copy', title: `Can't be made yours: ${l.not_movable || 'Home Assistant keeps it'}`,
            onclick: () => copyMine(l) }, 'Copy to mine')
          : h('button', { type: 'button', class: 'btn small quiet list-move', onclick: () => move(l) }, personal ? 'Share' : 'Make mine'),
      h('button', { type: 'button', class: 'icon-btn list-rename', 'aria-label': `Rename ${l.name}`, title: 'Rename the list',
        onclick: () => { msg.textContent = ''; rename(l); } }, icon(ICONS.pencil)),
      // Delete as a bin, like an item's (2 Dec: Share and the word Delete squeezed "Video games" onto two lines).
      // Every list has one (4 Dec): yours, and the household's wherever they are kept; it asks first, and Undo follows.
      h('button', { type: 'button', class: 'icon-btn list-delete', 'aria-label': `Delete ${l.name}`, title: 'Delete the list',
        onclick: () => remove(l) }, icon(ICONS.trash)));
    inside.append(foot);
    const el = h('section', { class: `card list-card${shownNow ? '' : ' folded'}`, 'data-key': key, 'aria-label': l.name },
      h('div', { class: 'list-head' }, badge,
        h('h3', {}, fold), h('span', { class: 'list-count', title: `${open.length} to do` }, String(open.length),
          h('span', { class: 'visually-hidden' }, ' to do')),
        h('span', { class: 'list-actions' }, house), handle),
      inside);
    handle.addEventListener('keydown', (e) => {
      const by = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[e.key];
      if (!by) return;
      e.preventDefault();
      if (moveBy(el, by)) handle.focus();
    });
    sizes.observe(el);
    return el;
  }

  function draw() {
    if (!alive || !data) return;
    const lists = Array.isArray(data.lists) ? data.lists : [];
    newBtn.hidden = !!data.error;
    if (data.error && !lists.length) {
      body.replaceChildren(data.error === 'no_lists'
        ? emptyState({ icon: 'check', heading: 'No lists here yet', text: 'The lists are not turned on yet.', action: { admin: true, label: 'Settings', href: '#/settings', ask: 'to turn the lists on' } })
        : emptyState({ icon: 'alert', heading: 'The lists could not be loaded', text: data.message || 'The house service did not answer.', action: { label: 'Try again', onclick: () => load() } }));
      return;
    }
    sizes.disconnect();                                   // the cards drawn now are watched again as they are made
    // Opened from a list on Home: that list is open for this visit, whatever was saved (and nothing saved changes).
    if (goTo) for (const l of lists) if (l.name === goTo) peeked.add(keyOf(l));
    // One board, the lists only you see and the household's together, in your order (4 Dec; before: two sections).
    const ordered = inOrder(lists);
    whose.textContent = data.personal ? 'Your initial: only you see it. The house: everyone does.' : `${cap(usSee())} these.`;
    const all = h('section', { class: 'lists-sec', 'aria-label': 'Your lists' },
      headRow,
      ...(data.note ? [h('p', { class: 'when lists-note' }, data.note)] : []),
      ...(ordered.length ? [h('div', { class: 'lists-board' }, ...ordered.map(card))]
        : [emptyState({ icon: 'list', heading: 'No lists yet', text: data.personal
          ? 'Make one with New list, or ask your agent.'
          : 'Make one with New list.' })]));
    // The page stays where it was over a redraw (9 Dec: "i add a new item and press enter the list ends up coming out
    // the screen"). Until the board is packed it is only a few pixels tall, so the browser pulled the page to its top
    // and the Add box, focused then, was left below the screen once the cards had their height: packed at once, and
    // the page put back where it was.
    const pageEl = document.scrollingElement || document.documentElement, pageAt = pageEl.scrollTop;
    body.replaceChildren(all,
      h('p', { id: 'lists-move-hint', class: 'visually-hidden' }, 'Arrow keys move the list earlier or later.'),
      h('p', { id: 'lists-item-hint', class: 'visually-hidden' }, 'Up and down arrow keys move the item.'));
    pack();
    if (shown && Math.abs(pageEl.scrollTop - pageAt) > 1) pageEl.scrollTop = pageAt;
    requestAnimationFrame(() => {
      pack();
      // Opened from a list on Home (#/lists/<its name>; 4 Dec): that list is the one in view, once.
      if (!goTo) return;
      const el = [...body.querySelectorAll('.list-card')].find((c) => c.getAttribute('aria-label') === goTo);
      goTo = null;
      if (el) { el.scrollIntoView({ block: 'start' }); el.classList.add('list-arrived'); setTimeout(() => el.classList.remove('list-arrived'), 1600); }
    });
    if (!shown) { shown = true; reveal(body); }
  }

  if (state) state.refresh = load;                    // pulling down (app.js)
  await load();
  return () => { alive = false; phoneMq.removeEventListener('change', placeHead); stillAdd(); sizes.disconnect(); wide.removeEventListener('change', pack); };
}
