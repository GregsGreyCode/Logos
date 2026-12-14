// One way to draw a setting, for every page of Settings (2 Dec: "progressive disclosure"). A row is its title,
// at most one short line, and the control on the right; the longer explanation is the row's "more":
//   - on a desktop that can point (1100 px and wider), a side panel beside the page shows the "more" of the row the
//     pointer is on, or that has the keyboard focus (as a game's settings screen); with neither, the page's intro, or
//     the last row shown;
//   - on a phone, or a screen without a pointer, an ⓘ button on the row opens it in place (never on hover alone).
// What must never be folded away (privacy and recording, costs, warnings, what cannot be undone, why a choice cannot
// be switched off) is passed as `keep`: a line that is always shown. Screen readers get the short line, the kept
// lines and the "more" as the control's description (aria-describedby), wherever the "more" is drawn.
// Choices (2 Dec: "pill options ... don't look all that good in a settings menu"): on/off is a switch; a choice
// of two or more is a dropdown on a desktop ("Title …… [Quiet ▾]") and, on a phone, a button with the value that
// opens a sheet of the options, each with its short line, the current one ticked.
import { h, sheet } from './util.js';

export const PANEL_MEDIA = '(min-width: 1100px) and (hover: hover)';
const TOUCH_MEDIA = '(hover: none), (max-width: 819px)';
let seq = 0;
const uid = (p) => `${p}-${++seq}`;
const nodes = (x) => (x == null || x === '' ? [] : [x].flat().filter((n) => n != null && n !== '')
  .map((n) => (typeof n === 'string' ? h('p', {}, n) : n)));
const CONTROLS = 'input, select, textarea, button:not(.st-info), [role="switch"]';

// Every control of the row (not those of a row inside it) described by the row's short line, kept lines and more.
function describe(row) {
  const ids = [...row.querySelectorAll(':scope > .st-main .st-short, :scope > .st-main .st-keep, :scope > .st-more')].map((e) => e.id).filter(Boolean);
  if (!ids.length) return;
  for (const c of row.querySelectorAll(CONTROLS)) {
    if (c.closest('.st-row') !== row || c.dataset.stDescribed) continue;
    const had = (c.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean);
    c.setAttribute('aria-describedby', [...new Set([...had, ...ids])].join(' '));
    c.dataset.stDescribed = '1';
  }
}
function keepDescribing(row) {
  describe(row);
  new MutationObserver(() => describe(row)).observe(row, { childList: true, subtree: true });
}

function infoButton(more, title) {
  const btn = h('button', { type: 'button', class: 'st-info', 'aria-expanded': 'false', 'aria-controls': more.id,
    'aria-label': `More about ${title || 'this'}`, title: 'More about this' }, h('span', { 'aria-hidden': 'true' }, 'i'));
  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const row = btn.closest('.st-row');
    const panel = row && row.closest('.st-scope') && row.closest('.st-scope').stPanel;
    if (panel && panel.on()) { panel.show(row, true); return; }      // a desktop: the side panel
    const open = more.hidden;
    more.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
  });
  return btn;
}

// The words of a row: the title with ⓘ beside it (or, with no title, the short line with ⓘ), then the short line and
// the lines that always stay.
function textBox({ title = '', titleEl = null, short, keep, labelFor, info }) {
  const t = titleEl || (title ? (labelFor ? h('label', { for: labelFor, class: 'st-title' }, title) : h('strong', { class: 'st-title' }, title)) : null);
  const s = short ? h('span', { class: 'when st-short', id: uid('st-short') }, short) : null;
  const ks = [keep].flat().filter(Boolean).map((k) => h('span', { class: 'when st-keep', id: uid('st-keep') }, k));
  const head = t ? h('div', { class: 'st-head' }, t, info) : h('div', { class: 'st-head' }, s, info);
  return h('div', { class: 'st-text' }, head, t ? s : null, ...ks);
}

// An ⓘ on its own, for a page that is not made of setting rows (Skills, the Model PC card; 7 Dec): the button, and
// the words it opens in place. `{ btn, more }`: put the button beside the heading and `more` under it.
export function tip(title, ...lines) {
  const more = h('div', { class: 'st-more when st-tip', id: uid('st-more'), hidden: true, 'data-title': title }, ...nodes(lines.filter(Boolean)));
  const btn = h('button', { type: 'button', class: 'st-info', 'aria-expanded': 'false', 'aria-controls': more.id,
    'aria-label': `More about ${title || 'this'}`, title: 'More about this', 'data-fs-ignore': '' }, h('span', { 'aria-hidden': 'true' }, 'i'));
  btn.addEventListener('click', (e) => {
    e.preventDefault(); e.stopPropagation();
    more.hidden = !more.hidden;
    btn.setAttribute('aria-expanded', String(!more.hidden));
  });
  return { btn, more };
}

// One setting: { title, short, keep, more, control, after, labelFor, cls, attrs }.
export function setRow({ title = '', short = '', keep = [], more = null, control = null, after = [], labelFor = null, cls = '', attrs = {} }) {
  const row = h('div', { class: `st-row${cls ? ` ${cls}` : ''}`, ...attrs });
  // A title given as a node (its words, then a tag such as Preview): the name is its first words, never "[object …]".
  const name = typeof title === 'string' ? title : ((title && title.firstChild && title.firstChild.textContent) || (title && title.textContent) || '');
  const moreEl = nodes(more).length ? h('div', { class: 'st-more when', id: uid('st-more'), hidden: true, 'data-title': name }, ...nodes(more)) : null;
  const main = h('div', { class: 'st-main' }, textBox({ title, short, keep, labelFor, info: moreEl ? infoButton(moreEl, name) : null }),
    control ? h('div', { class: 'st-control' }, control) : null);
  row.append(main, ...(moreEl ? [moreEl] : []), ...[after].flat().filter(Boolean));
  // A phone: the whole row opens its choice, as in a phone's own settings.
  const pick = control && (control.classList && control.classList.contains('st-pick') ? control : null);
  if (pick) main.addEventListener('click', (e) => { if (!e.target.closest('button, a, input, select, label')) pick.click(); });
  keepDescribing(row);
  return row;
}

// The same for a section that is already drawn: its heading becomes the row's title, with the short line, the kept
// lines and ⓘ beside it; `more` goes under them. Controls added later are described too.
export function explain(section, { short = '', keep = [], more = null, title = '', head: given = null } = {}) {
  section.classList.add('st-row', 'st-section');
  const head = given || section.querySelector(':scope > h2, :scope > h3');      // given: a card's own head (its title and a tag)
  const name = title || (head ? (head.querySelector('h2, h3') || head).textContent : section.getAttribute('aria-label') || '');
  const moreEl = nodes(more).length ? h('div', { class: 'st-more when', id: uid('st-more'), hidden: true, 'data-title': name }, ...nodes(more)) : null;
  const holder = h('span');
  const main = h('div', { class: 'st-main' }, textBox({ titleEl: head ? holder : null, short, keep, info: moreEl ? infoButton(moreEl, name) : null }));
  if (head) { head.replaceWith(main); head.classList.add('st-title'); holder.replaceWith(head); } else section.prepend(main);
  if (moreEl) main.after(moreEl);
  keepDescribing(section);
  return section;
}

// The page's own introduction (3 Dec): one line at the top, "More ›" opening the rest in place, on every screen.
// Lines that must stay (privacy, safety, cost) are kept in view. On a desktop the side panel shows it first too.
export function intro({ short = '', keep = [], more = null, title = '' }) {
  const row = setRow({ short, keep, cls: 'st-intro', attrs: { 'data-st-title': title } });     // the title: for the side panel only
  const words = nodes(more);
  if (!words.length) return row;
  const moreEl = h('div', { class: 'st-more st-intro-more', id: uid('st-more'), hidden: true, 'data-title': title }, ...words);
  const btn = h('button', { type: 'button', class: 'st-more-btn', 'aria-expanded': 'false', 'aria-controls': moreEl.id }, 'More ›');
  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const panel = row.closest('.st-scope') && row.closest('.st-scope').stPanel;
    if (panel && panel.on()) { panel.show(row, true); return; }        // a desktop: the side panel
    const open = moreEl.hidden;
    moreEl.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    btn.textContent = open ? 'Less' : 'More ›';
  });
  (row.querySelector('.st-short') || row.querySelector('.st-head')).append(' ', btn);
  row.append(moreEl);
  keepDescribing(row);
  return row;
}

// A group of rows under one heading, between hairlines (every page the same: 3 Dec). The title may be empty;
// an options object may come first: { label, cls, attrs, note (one short line under the heading, or a line that must
// stay: privacy, safety), list (a list element of its own, filled later; it gets .st-list), after (status lines) }.
export function group(title, ...rows) {
  const first = rows[0];
  const opts = first && !(first instanceof Node) && !Array.isArray(first) && typeof first === 'object' ? rows.shift() : {};
  const list = opts.list || h('div', {});
  list.classList.add('st-list');
  list.append(...rows.flat().filter(Boolean));
  const sec = h('section', { class: `st-group${opts.cls ? ` ${opts.cls}` : ''}`, 'aria-label': opts.label || title || null, ...(opts.attrs || {}) },
    title ? h('h2', { class: 'st-h' }, title) : null, opts.note ? h('p', { class: 'when st-hnote' }, opts.note) : null,
    list, ...[opts.after || []].flat().filter(Boolean));
  sec.list = list;
  return sec;
}

// The page itself (3 Dec: "we should always take advantage of more screen space"): one container whose children
// are the page's blocks, in reading order. A block is a group (group() above) or anything else made a block with
// block() (a recorder, a walk-through, content that is not a setting); the page's intro, a search over the page and the
// status lines span the top or the foot. On a phone and a laptop the blocks sit one under the other; on a wide desktop
// (setting.css) they flow into two or three columns, top to bottom then the next column, a block never split nor wider
// than a column. Options may come first: { cls, attrs }.
export function blocks(...kids) {
  const first = kids[0];
  const opts = first && !(first instanceof Node) && !Array.isArray(first) && typeof first === 'object' ? kids.shift() : {};
  const el = h('div', { class: `st-blocks${opts.cls ? ` ${opts.cls}` : ''}`, ...(opts.attrs || {}) });
  el.append(...kids.flat().filter((n) => n != null && n !== '' && n !== false));
  return el;
}
// Anything that is not a group, made one block of the page (it moves to a column as a whole).
export function block(cls, ...kids) {
  return h('div', { class: `st-block${cls ? ` ${cls}` : ''}` }, ...kids.flat().filter((n) => n != null && n !== ''));
}
// A place among a page's blocks that is filled later, and again (the groups of each agent, once they are known): its
// nodes sit directly in the page's container, between the blocks before and after it. Put .nodes where it goes;
// .fill(...nodes) replaces what it holds (a loading placeholder at first).
export function slot(...initial) {
  const anchor = document.createComment('st-slot');
  let now = [];
  const s = {
    get nodes() { return [anchor, ...now]; },
    fill(...kids) {
      for (const n of now) n.remove();
      now = kids.flat().filter((n) => n != null && n !== '' && n !== false);
      anchor.after(...now);
      return s;
    },
    get held() { return now; },
  };
  now = initial.flat().filter((n) => n != null && n !== '');
  return s;
}

// A small button on the right of a row, for an action ("Send a test", "Turn off"); danger: red words, last on the page.
export function button(label, onClick, { danger = false, cls = '', attrs = {} } = {}) {
  const b = h('button', { type: 'button', class: `btn quiet small st-btn${danger ? ' st-danger' : ''}${cls ? ` ${cls}` : ''}`, ...attrs }, label);
  if (onClick) b.addEventListener('click', onClick);
  return b;
}
export function actionRow({ title, short = '', keep = [], more = null, label, onClick, danger = false, cls = '', attrs = {}, btnCls = '', btnAttrs = {} }) {
  const b = button(label, onClick, { danger, cls: btnCls, attrs: btnAttrs });
  const row = setRow({ title, short, keep, more, cls: `st-action${cls ? ` ${cls}` : ''}`, attrs, control: b });
  row.button = b;
  return row;
}

// One line of a list (a skill, a device, a mailbox): its name and a short status, the whole line opening its details
// (a page: href; or a sheet: onOpen), › on the right. Long words are cut to one line.
export function openRow({ title, short = '', value = '', href = null, onOpen = null, cls = '', attrs = {}, label = '' }) {
  const inner = [h('span', { class: 'st-text' }, h('span', { class: 'st-head' }, h('strong', { class: 'st-title st-clip' }, title)),
    short ? h('span', { class: 'when st-short st-clip' }, short) : null),
  value ? h('span', { class: 'st-value st-clip' }, value) : null,
  h('span', { class: 'st-caret', 'aria-hidden': 'true' }, '›')];
  const a = href ? h('a', { href, class: 'st-main st-open', 'aria-label': label || null }, ...inner)
    : h('button', { type: 'button', class: 'st-main st-open', 'aria-label': label || null, 'aria-haspopup': 'dialog' }, ...inner);
  if (onOpen) a.addEventListener('click', (e) => { e.preventDefault(); onOpen(e); });
  return h('div', { class: `st-row st-link${cls ? ` ${cls}` : ''}`, ...attrs }, a);
}

// The value with ›, opening a sheet (phone) or a dialog (desktop) with what is set there (two times, a name).
export function valueButton({ value, label, onOpen, cls = '', disabled = false }) {
  const shown = h('span', { class: 'st-pick-value' }, value);
  const btn = h('button', { type: 'button', class: `st-pick st-pick-open${cls ? ` ${cls}` : ''}`, 'aria-haspopup': 'dialog', 'aria-label': `${label}: ${value}`, disabled: disabled ? '' : null },
    shown, h('span', { class: 'st-pick-caret', 'aria-hidden': 'true' }, '›'));
  btn.setValue = (v) => { shown.textContent = v; btn.setAttribute('aria-label', `${label}: ${v}`); };
  btn.addEventListener('click', () => { btn.focus({ preventScroll: true }); onOpen(btn); });
  return btn;
}

// The side panel beside a page (desktop), and the page's scope that feeds it. `layout` gets .st-panel-on while the
// screen is wide enough and can point.
export function sidePanel(scope, layout) {
  const mq = matchMedia(PANEL_MEDIA);
  const panel = h('aside', { class: 'st-panel', 'aria-hidden': 'true' });
  let current = null;
  const rowOf = (el) => {
    let r = el && el.closest ? el.closest('.st-row') : null;
    while (r && !r.querySelector(':scope > .st-more')) r = r.parentElement && r.parentElement.closest('.st-row');
    return r && scope.contains(r) ? r : null;
  };
  const strip = (n) => { const c = n.cloneNode(true); if (c.removeAttribute) c.removeAttribute('id'); for (const x of c.querySelectorAll ? c.querySelectorAll('[id]') : []) x.removeAttribute('id'); return c; };
  // Shown only after an ⓘ press (13 Dec): never an idle panel, and no third column while it is empty.
  function hide() {
    current = null;
    for (const r of scope.querySelectorAll('.st-row.st-current')) r.classList.remove('st-current');
    for (const b of scope.querySelectorAll('.st-info[aria-expanded="true"], .st-more-btn[aria-expanded="true"]')) b.setAttribute('aria-expanded', 'false');
    panel.replaceChildren(); layout.classList.remove('st-panel-open');
  }
  function show(row, force = false) {
    if (!mq.matches || !row) return;
    if (row === current && force && layout.classList.contains('st-panel-open')) { hide(); return; }     // ⓘ again closes it
    const more = row.querySelector(':scope > .st-more');
    if (!more) return;
    hide();
    current = row;
    row.classList.add('st-current');
    const info = row.querySelector(':scope > .st-main .st-info, :scope > .st-main .st-more-btn');
    if (info) info.setAttribute('aria-expanded', 'true');
    const title = more.dataset.title || row.dataset.stTitle || '';
    panel.replaceChildren(...(title ? [h('h2', { class: 'st-panel-title' }, title)] : []), ...[...more.childNodes].map(strip));
    layout.classList.add('st-panel-open');
  }
  const flip = () => {
    if (!layout.isConnected && panel.isConnected === false && started) { mq.removeEventListener('change', flip); return; }      // the page has gone
    layout.classList.toggle('st-panel-on', mq.matches); if (!mq.matches) hide();
  };
  let started = false;
  queueMicrotask(() => { started = true; });
  // The panel closes when its row goes from the page (a redraw).
  new MutationObserver(() => { if (current && !current.isConnected) hide(); }).observe(scope, { childList: true, subtree: true });
  mq.addEventListener('change', flip);
  scope.classList.add('st-scope');
  scope.stPanel = { on: () => mq.matches, show, hide };
  flip();
  return panel;
}

// A fold (13 Dec, density): one quiet button that opens what is behind it; the rarer things start closed. `key`: this
// device remembers how it was left.
export function foldMore(label, kids, { key = '' } = {}) {
  const body = h('div', { class: 'st-fold-body', hidden: true }, ...[kids].flat().filter(Boolean));
  const btn = h('button', { type: 'button', class: 'btn quiet st-fold', 'aria-expanded': 'false' }, `${label} ›`);
  const set = (open, keep) => {
    body.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    btn.textContent = `${label} ${open ? '‹' : '›'}`;
    if (key && keep) { try { localStorage.setItem(key, open ? '1' : ''); } catch (e) { /* this visit only */ } }
  };
  btn.addEventListener('click', () => set(body.hidden, true));
  if (key) { try { if (localStorage.getItem(key) === '1') set(true, false); } catch (e) { /* closed */ } }
  return { btn, body, open: () => { if (body.hidden) set(true, false); } };
}

// On or off: a switch. Returns the <label class="switch">; its checkbox is .input.
export function toggle({ id = uid('st-switch'), label, checked = false, disabled = false, onChange }) {
  const input = h('input', { type: 'checkbox', role: 'switch', id, checked: checked ? '' : null, disabled: disabled ? '' : null, 'aria-label': label });
  if (onChange) input.addEventListener('change', (e) => onChange(e.target.checked, e));
  const el = h('label', { class: 'switch' }, input, h('span', { class: 'switch-track', 'aria-hidden': 'true' }));
  el.input = input;
  return el;
}

// A person's own switch that Settings › Permissions has overruled (4 Dec: "whatever's more clear"): it shows off
// and greyed, with one line under it in its row saying where it was turned off. The line is tied to the switch
// (aria-describedby) and the switch is disabled, so a screen reader says both. What the person chose (`value`) is not
// touched: it is only not shown, and shows again once nothing overrules it. One helper for every such switch.
//   overrule(sw, true)                          off, greyed, the line under it
//   overrule(sw, false, { value, disabled })    as the person left it (disabled: any other reason it cannot be changed)
// Returns whether it is overruled.
export const OVERRULED = 'Turned off in Settings › Permissions by an admin.';
export function overrule(sw, on, { value = false, disabled = false, text = OVERRULED } = {}) {
  const input = sw.input;
  const row = sw.closest('.st-row');
  let note = row && row.querySelector(':scope > .st-overruled');
  const described = () => (input.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean);
  if (on) {
    if (!note && row) { note = h('p', { class: 'st-overruled', id: uid('st-overruled') }); row.append(note); }
    if (note) {
      note.textContent = text; note.hidden = false;
      input.setAttribute('aria-describedby', [...new Set([...described(), note.id])].join(' '));
    }
    sw.classList.add('overruled');
    input.checked = false; input.disabled = true;
    return true;
  }
  if (note) {
    note.hidden = true; note.textContent = '';
    const left = described().filter((id) => id !== note.id);
    if (left.length) input.setAttribute('aria-describedby', left.join(' ')); else input.removeAttribute('aria-describedby');
  }
  sw.classList.remove('overruled');
  input.checked = !!value; input.disabled = !!disabled;
  return false;
}

// What Logos answers on a page after you did something (10 Dec: grey small print "hinting nothing ... that this is
// important information"). A card in a colour that says what kind of answer it is, drawn in with a short pulse each
// time it speaks, and brought into view if it is off the screen. el.say(text, tone): 'good' (it worked), 'bad' (it
// did not, or needs something of you), 'wait' (in progress: stays small print), '' (plain news).
export function answer(cls = '') {
  const el = h('p', { class: `st-answer ${cls}`.trim(), role: 'status' });
  el.say = (text, tone = '') => {
    el.textContent = text || ''; el.dataset.tone = tone;
    if (!text || tone === 'wait') return;
    el.classList.remove('arrive'); void el.offsetWidth; el.classList.add('arrive');
    requestAnimationFrame(() => { const r = el.getBoundingClientRect(); if (r.height && (r.top < 0 || r.bottom > innerHeight)) el.scrollIntoView({ block: 'center', behavior: 'smooth' }); });
  };
  return el;
}

// A choice of two or more: options [{ value, label, short }]. A desktop: a <select>. A phone: a button with the value,
// opening a sheet of radios. Either way .setValue(v) changes what it shows, without onPick.
export function choice({ name, label, options, value, onPick, id = null, disabled = false }) {
  const find = (v) => options.find((o) => o.value === v) || options[0];
  // An option may bring a small picture (o.pic(): a node), as the corner a message appears in: beside the dropdown for
  // the one chosen, and beside each option in the phone's sheet.
  const pics = options.some((o) => o.pic);
  if (!matchMedia(TOUCH_MEDIA).matches) {
    const sel = h('select', { class: 'st-select', name, id, disabled: disabled ? '' : null, 'aria-label': label, 'data-choice': name },
      options.map((o) => h('option', { value: o.value, selected: o.value === value ? '' : null, title: o.short || null }, o.label)));
    const pic = pics ? h('span', { class: 'st-pic', 'aria-hidden': 'true' }) : null;
    const paintPic = () => { if (pic) pic.replaceChildren(find(sel.value).pic ? find(sel.value).pic() : ''); };
    sel.addEventListener('change', () => { paintPic(); onPick(sel.value); });
    sel.setValue = (v) => { sel.value = v; paintPic(); };
    paintPic();
    if (!pic) return sel;
    const both = h('span', { class: 'st-with-pic' }, pic, sel);
    both.setValue = sel.setValue;
    return both;
  }
  let now = value;
  const shown = h('span', { class: 'st-pick-value' });
  const btn = h('button', { type: 'button', class: 'st-pick', id: id ? `${id}-pick` : null, disabled: disabled ? '' : null, 'aria-haspopup': 'dialog', 'data-choice': name, 'data-value': now },
    shown, h('span', { class: 'st-pick-caret', 'aria-hidden': 'true' }, '›'));
  const paint = () => { shown.textContent = find(now).label; btn.dataset.value = now; btn.setAttribute('aria-label', `${label}: ${find(now).label}`); };
  paint();
  btn.setValue = (v) => { now = v; paint(); };
  btn.addEventListener('click', () => {
    btn.focus({ preventScroll: true });          // the sheet gives the focus back to it when it closes
    let close = null;
    const list = h('div', { class: 'settings-choices st-options', role: 'radiogroup', 'aria-label': label },
      // The one ticked already: choosing it again just closes the sheet.
      options.map((o) => h('label', { class: 'st-option', onclick: () => { if (o.value === now && close) setTimeout(close, 0); } },
        h('input', { type: 'radio', name: `${name}-sheet`, value: o.value, checked: o.value === now ? '' : null,
          onchange: () => { now = o.value; paint(); onPick(o.value); if (close) close(); } }),
        o.pic ? h('span', { class: 'st-pic', 'aria-hidden': 'true' }, o.pic()) : '',
        // An option may show itself (o.sample(): a node), as each way your own messages can look (10 Dec: "see the
        // appearance per option" without closing the list): then the picture says it, in place of the short words.
        h('span', { class: 'st-option-text' }, h('strong', {}, o.label),
          o.sample ? h('span', { class: 'st-sample', 'aria-hidden': 'true' }, o.sample()) : o.short ? h('span', { class: 'when block' }, o.short) : ''),
        h('span', { class: 'st-tick', 'aria-hidden': 'true' }, '✓'))));
    close = sheet({ title: label, body: list });
    const on = list.querySelector('input:checked');
    if (on) on.focus({ preventScroll: true });
  });
  return btn;
}

// A page in a few parts (3 Dec: Settings › Your voice): a row of tabs over the page's blocks, one part shown at a
// time; on a phone the row scrolls sideways. On a wide desktop (setting.css, 1500 px and wider) the row goes and every
// part is a block of its own, in the page's columns, under its own heading. parts: [{ id, name, kids }]; each part is
// returned as a block (.st-pane) to put among the page's blocks after .el. select(id) shows one; onChange(id) is told.
export function tabs({ label, parts, value = null, onChange = null }) {
  const key = uid('st-tab');
  const now = { id: value || parts[0].id };
  const btns = new Map(), panes = new Map();
  const el = h('div', { class: 'st-tabs', role: 'tablist', 'aria-label': label });
  for (const p of parts) {
    const b = h('button', { type: 'button', role: 'tab', class: 'st-tab', id: `${key}-${p.id}`, 'aria-controls': `${key}-${p.id}-pane`, 'data-tab': p.id }, p.name);
    b.addEventListener('click', () => select(p.id, true));
    btns.set(p.id, b); el.append(b);
    panes.set(p.id, block(`st-pane st-pane-${p.id}`, h('h2', { class: 'st-pane-h' }, p.name), ...[p.kids].flat()));
    const pane = panes.get(p.id);
    pane.id = `${key}-${p.id}-pane`; pane.setAttribute('role', 'tabpanel'); pane.setAttribute('aria-labelledby', b.id); pane.dataset.tab = p.id;
  }
  // Arrow keys move along the row (the tabs pattern): Home and End to either end.
  el.addEventListener('keydown', (e) => {
    const ids = [...btns.keys()], i = ids.indexOf(now.id);
    const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: ids.length - 1 }[e.key];
    if (to == null) return;
    e.preventDefault();
    const id = ids[(to + ids.length) % ids.length];
    select(id, true); btns.get(id).focus();
  });
  function select(id, told = false) {
    if (!btns.has(id)) return;
    now.id = id;
    for (const [k, b] of btns) {
      const on = k === id;
      b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1;
      panes.get(k).classList.toggle('st-pane-off', !on);
    }
    btns.get(id).scrollIntoView({ block: 'nearest', inline: 'nearest' });
    if (told && onChange) onChange(id);
  }
  select(now.id);
  return { el, panes: [...panes.values()], pane: (id) => panes.get(id), select, get value() { return now.id; } };
}
