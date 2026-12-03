// Settings › Home › Bottom bar and Sidebar (F51; Greg, 3 Dec: the bottom bar's row "doesn't look great until you tap and
// it opens the pop-up"). Each row shows the menu itself, small: the phone's bottom bar (the chosen screens' icons in
// order, each with a short name, then your initial) or the desktop's side menu (Home, your screens, More, Settings).
// Tapping it (or the row) opens the editor, the same on a phone (a sheet) and a desktop (a dialog): the same small menu
// at the top, following every change; the screens in the menu (Home first and Settings last, locked; the others dragged
// by their handle to reorder, or moved with the arrow keys or the small ↑/↓, each taken out with −); then "More screens"
// (the rest), each put in with + while there is room. Every change is kept at once (the real menu follows), Reset to
// default at the bottom. Home's Edit opens the same editors ("Navbar…"): the bar on a phone, the side menu elsewhere.
import { h, icon, ICONS, sheet } from './util.js';
import { setRow } from './setting.js';
import { phoneTabs, setPhoneTabs, DEFAULT_TABS, MAX_TABS, TAB_SCREENS } from './phone-layout.js';
import { sideNav, setSideNav, SIDE_SCREENS } from './side-nav.js';

// Short names under the icons, where the screen's own name is too long for a tab.
const SHORT = { noticeboard: 'Notices', advisor: 'Advisor' };
const GRIP = ['M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01'];
const nameOf = (id) => TAB_SCREENS[id].name;
const iconOf = (id) => icon(ICONS[TAB_SCREENS[id].icon]);
const initial = () => ((document.getElementById('avatar') || {}).textContent || '').trim() || '?';
const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
const SAVED = 'Saved: it follows you to your other devices.';

// The phone's bar, small: a tab for each screen and your initial last.
function drawBar(el, movable) {
  el.replaceChildren(...['home', ...movable].map((id) => h('span', { class: 'bar-prev-tab', 'data-tab': id },
    iconOf(id), h('span', { class: 'bar-prev-name' }, SHORT[id] || nameOf(id)))),
  h('span', { class: 'bar-prev-tab bar-prev-me' }, h('span', { class: 'avatar' }, initial()), h('span', { class: 'bar-prev-name' }, 'You')));
}
// The side menu, small: Home, your screens, More (when something is under it), Settings. Not what is under Manage,
// which cannot be changed here (the editor says so).
function drawSide(el, movable) {
  const item = (id, cls = '') => h('span', { class: `side-prev-item${cls}`, 'data-tab': id }, iconOf(id), h('span', {}, nameOf(id)));
  const hidden = SIDE_SCREENS.length - movable.length;
  el.replaceChildren(item('home'), ...movable.map((id) => item(id)),
    ...(hidden ? [h('span', { class: 'side-prev-item more', 'data-tab': 'more' }, icon(ICONS.chevron), h('span', {}, `More (${hidden})`))] : []),
    item('settings'));
}

// What each menu is.
const KINDS = {
  bottom: {
    title: 'Bottom bar', cls: 'tab-bar', listName: 'On the bar', head: ['home'], tail: [], max: MAX_TABS - 1, min: 1,
    short: 'On a phone: the screens along the bottom.',
    more: `On a phone, in this order: Home first, then up to ${MAX_TABS - 1} more, then your initial. The other screens are under your initial.`,
    topWords: 'Your phone’s bar, left to right. Your initial is always last.',
    restWords: 'Under your initial.',
    screens: (admin) => Object.keys(TAB_SCREENS).filter((s) => s !== 'home' && (admin || !TAB_SCREENS[s].admin)),
    read: (admin) => phoneTabs(admin).slice(1),
    save: (l) => setPhoneTabs(['home', ...l]),
    defaults: () => DEFAULT_TABS.slice(1),
    event: 'logos:phone-tabs', draw: drawBar, says: (l) => `${['home', ...l].map(nameOf).join(', ')}, then your initial`,
  },
  side: {
    title: 'Sidebar', cls: 'side-nav', listName: 'In the sidebar', head: ['home'], tail: ['settings'], max: Infinity, min: 0,
    short: 'On a computer or tablet: the menu on the left.',
    more: 'On a computer or tablet: Home first and Settings last, your screens between them in your order. The ones you take out are under More, just above Settings.',
    topWords: 'Your side menu, top to bottom.',
    restWords: 'Under More, just above Settings.',
    screens: () => [...SIDE_SCREENS],
    read: () => sideNav(),
    save: (l) => setSideNav(l),
    defaults: () => [...SIDE_SCREENS],
    event: 'logos:side-nav', draw: drawSide,
    says: (l) => `${['home', ...l].map(nameOf).join(', ')}${l.length < SIDE_SCREENS.length ? ', More' : ''}, Settings`,
  },
};

// The editor: a sheet on a phone, a dialog on a desktop.
export function openNavEditor(kind, admin) {
  const K = KINDS[kind];
  const screens = K.screens(admin);
  const top = h('div', { class: `${kind === 'side' ? 'side-prev' : 'bar-prev'} big`, 'aria-hidden': 'true' });
  const onList = h('ol', { class: 'nav-edit-list on', 'aria-label': K.listName });
  const rest = h('ul', { class: 'nav-edit-list rest', 'aria-label': 'More screens' });
  const full = h('p', { class: 'when nav-edit-full' });
  const reset = h('button', { type: 'button', class: 'btn quiet nav-edit-reset' }, 'Reset to default');
  const note = h('p', { class: 'when appearance-note nav-edit-note', role: 'status' });
  const live = h('p', { class: 'visually-hidden', 'aria-live': 'polite' });
  let list = K.read(admin);

  const change = (next, focus, words) => {
    list = next.slice(0, K.max);
    const p = K.save(list);
    note.textContent = '';
    Promise.resolve(p).then((ok) => { note.textContent = ok ? SAVED : 'Used here, but could not be saved just now.'; });
    draw();
    if (words) live.textContent = words;
    const el = focus && focus();
    if (el) el.focus();
  };
  const gripOf = (id) => () => onList.querySelector(`[data-id="${id}"] .nav-edit-grip`);
  const place = (id, l) => `${nameOf(id)}: place ${l.indexOf(id) + 1} of ${l.length}`;
  const move = (id, by) => {
    const l = [...list], i = l.indexOf(id), j = i + by;
    if (j < 0 || j >= l.length) return;
    l.splice(i, 1); l.splice(j, 0, id);
    change(l, gripOf(id), place(id, l));
  };

  const locked = (id, words) => h('li', { class: 'nav-edit-row locked', 'data-id': id },
    h('span', { class: 'nav-edit-lock', title: words }, icon(ICONS.lock)), iconOf(id),
    h('span', { class: 'nav-edit-name' }, nameOf(id)), h('span', { class: 'when nav-edit-tag' }, words));
  function chosenRow(id, i) {
    const name = nameOf(id);
    const grip = h('button', { type: 'button', class: 'nav-edit-grip', 'aria-label': `Move ${name}: drag, or use the up and down arrow keys`,
      title: 'Drag to move' }, icon(GRIP));
    grip.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); move(id, e.key === 'ArrowUp' ? -1 : 1); }
    });
    grip.addEventListener('pointerdown', (e) => dragRow(e, id));
    // Not the sheet's swipe-down-to-close: this finger moves a row.
    for (const t of ['touchstart', 'touchmove']) grip.addEventListener(t, (e) => e.stopPropagation(), { passive: true });
    const keep = list.length <= K.min;        // a bar of Home alone is no bar: the last screen beside it stays
    return h('li', { class: 'nav-edit-row', 'data-id': id }, grip, iconOf(id), h('span', { class: 'nav-edit-name' }, name),
      h('button', { type: 'button', class: 'place-btn small', 'aria-label': `Move ${name} up`, title: 'Up', disabled: i === 0, onclick: () => move(id, -1) }, '↑'),
      h('button', { type: 'button', class: 'place-btn small', 'aria-label': `Move ${name} down`, title: 'Down', disabled: i === list.length - 1, onclick: () => move(id, 1) }, '↓'),
      h('button', { type: 'button', class: 'nav-edit-act remove', 'aria-label': `Take ${name} out`, title: keep ? 'One screen besides Home stays' : 'Take out',
        disabled: keep, onclick: () => change(list.filter((t) => t !== id),
          () => rest.querySelector(`[data-id="${id}"] .nav-edit-act`), `${name} is under ${kind === 'side' ? 'More' : 'your initial'} now`) }, '−'));
  }
  function restRow(id) {
    const name = nameOf(id), isFull = list.length >= K.max;
    return h('li', { class: 'nav-edit-row', 'data-id': id }, iconOf(id), h('span', { class: 'nav-edit-name' }, name),
      h('button', { type: 'button', class: 'nav-edit-act add', 'aria-label': `Put ${name} in`, title: isFull ? 'Full' : 'Put in',
        disabled: isFull, onclick: () => change([...list, id], gripOf(id), `${name} is in now`) }, '+'));
  }
  const restSec = h('section', { class: 'nav-edit-sec' }, h('h3', { class: 'nav-edit-head' }, 'More screens'),
    h('p', { class: 'when nav-edit-sub' }, K.restWords), rest);
  function draw() {
    K.draw(top, list);
    onList.replaceChildren(...K.head.map((id) => locked(id, 'Always first')), ...list.map(chosenRow), ...K.tail.map((id) => locked(id, 'Always last')));
    const off = screens.filter((s) => !list.includes(s));
    rest.replaceChildren(...off.map(restRow));
    restSec.hidden = !off.length;
    const isFull = list.length >= K.max;
    full.hidden = K.max === Infinity;
    full.textContent = isFull ? `Full: ${K.max} + Home. Remove one first.` : `Room for ${K.max - list.length} more.`;
    full.classList.toggle('is-full', isFull);
    reset.disabled = same(list, K.defaults().filter((t) => screens.includes(t)));
  }

  // Drag by the handle (mouse, pen or finger): the row follows the pointer; passing the middle of another row swaps
  // places; the small menu above follows; let go and it is kept.
  function dragRow(e, id) {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    e.preventDefault();
    const li = onList.querySelector(`[data-id="${id}"]`);
    const pid = e.pointerId;                 // followed on the window: moving the row would drop a capture on its handle
    const startY = e.clientY, startTop = li.offsetTop;
    li.classList.add('dragging'); onList.classList.add('sorting');
    const order = () => [...onList.children].filter((c) => !c.classList.contains('locked')).map((c) => c.dataset.id);
    const moveTo = (ev) => {
      if (ev.pointerId !== pid) return;
      ev.preventDefault();
      const y = ev.clientY;
      for (const other of onList.children) {
        if (other === li || other.classList.contains('locked')) continue;
        const r = other.getBoundingClientRect(), mid = r.top + r.height / 2;
        const after = li.compareDocumentPosition(other) & Node.DOCUMENT_POSITION_FOLLOWING;
        if (after && y > mid) { other.after(li); break; }
        if (!after && y < mid) { other.before(li); break; }
      }
      li.style.transform = `translateY(${y - startY - (li.offsetTop - startTop)}px)`;
      K.draw(top, order());
    };
    const done = (ev) => {
      if (ev.pointerId !== pid) return;
      window.removeEventListener('pointermove', moveTo);
      window.removeEventListener('pointerup', done);
      window.removeEventListener('pointercancel', done);
      li.classList.remove('dragging'); onList.classList.remove('sorting'); li.style.transform = '';
      const next = order();
      if (!same(next, list)) change(next, gripOf(id), place(id, next));
    };
    window.addEventListener('pointermove', moveTo, { passive: false });
    window.addEventListener('pointerup', done);
    window.addEventListener('pointercancel', done);
  }

  reset.addEventListener('click', () => change(K.defaults().filter((t) => screens.includes(t)), () => reset, 'Back to the usual menu'));
  draw();
  sheet({ title: K.title, body: [
    h('div', { class: `nav-edit-top nav-edit-top-${kind}` }, top, h('p', { class: 'when' }, K.topWords)),
    h('section', { class: 'nav-edit-sec' }, h('h3', { class: 'nav-edit-head' }, K.listName), onList, full),
    restSec,
    kind === 'side' && admin ? h('p', { class: 'when' }, 'People, Models and Claude Advisor stay under Manage.') : null,
    h('div', { class: 'nav-edit-foot' }, reset, note), live].filter(Boolean) });
}

// A row of Settings › Home: the menu, small, opening its editor.
function navRow(kind, admin) {
  const K = KINDS[kind];
  const mini = h('span', { class: kind === 'side' ? 'side-prev' : 'bar-prev', 'aria-hidden': 'true' });
  const btn = h('button', { type: 'button', class: `nav-prev-btn st-picker ${K.cls}-pick`, 'aria-haspopup': 'dialog' },
    mini, h('span', { class: 'st-pick-caret', 'aria-hidden': 'true' }, '›'));
  const show = () => { const l = K.read(admin); K.draw(mini, l); btn.setAttribute('aria-label', `${K.title}: ${K.says(l)}. Change`); };
  show();
  btn.addEventListener('click', () => openNavEditor(kind, admin));
  const follow = () => { if (!btn.isConnected) { window.removeEventListener(K.event, follow); return; } show(); };
  window.addEventListener(K.event, follow);
  const row = setRow({ title: K.title, short: K.short, cls: `${K.cls}-row nav-pick-row`, control: btn, more: K.more });
  row.querySelector('.st-main').addEventListener('click', (e) => { if (!e.target.closest('button, a, input, select, label')) openNavEditor(kind, admin); });
  return row;
}
export const tabBarRow = (admin) => navRow('bottom', admin);
export const sideBarRow = (admin) => navRow('side', admin);
