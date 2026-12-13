// The Compare panel (13 Dec, docs/panels.md): one column per offer, side by side, rows lined up (picture, name, price,
// delivery, rating, choices, a warning, a note). What is stored is only the offers' ids (and a note and the suggested
// one); every column is drawn from Logos's own record of its offer (cardFor), as the chat's card is, and its pictures come
// from Logos's own proxy. The rows line up through a subgrid: each column is one grid item spanning all rows.
import { h, cardFor, imgUrl, shopImage, offerOpen, offerSheet, icon, ICONS } from './util.js';

const ROWS = ['pic', 'name', 'price', 'ship', 'rating', 'choices', 'warn', 'note', 'act'];
const LABELS = { price: 'Price', ship: 'Delivery', rating: 'Rating', choices: 'Choices', warn: 'Heads up', note: 'Note' };
export const KIND_ICON = ['M4 5h6v14H4z', 'M14 5h6v14h-6z'];

// The same edits as gateway/panel_kinds.py, applied to the copy on screen while the person's own are on their way.
export function applyOps(data, ops) {
  const d = JSON.parse(JSON.stringify(data));
  let title = null;
  for (const op of ops) {
    const o = (d.offers || []).find((x) => x.id === op.id);
    if (op.op === 'set' && o) {
      if ('note' in op) { if (op.note) o.note = op.note; else delete o.note; }
      if ('pick' in op) { for (const x of d.offers) delete x.pick; if (op.pick) o.pick = true; }
    } else if (op.op === 'del' && o && d.offers.length > 1) {
      d.offers = d.offers.filter((x) => x.id !== op.id);
    } else if (op.op === 'title') title = op.title;
  }
  return { data: d, title };
}

const expiredLine = () => h('div', { class: 'pc-gone' }, 'This offer has expired. Ask again.');

export function compareView({ data, edit, say }) {
  const grid = h('div', { class: 'pc-grid' });
  const labels = h('div', { class: 'pc-labels', 'aria-hidden': 'true' },
    ...ROWS.map((r, i) => h('div', { class: `pc-label r-${r}`, style: `grid-row: ${i + 1}`, 'data-row': r }, LABELS[r] || '')));
  const scroll = h('div', { class: 'pc-scroll' }, grid);
  const el = h('div', { class: 'pc' }, scroll);
  const cols = new Map();           // offer id -> { el, cells, o }
  let cur = data;

  const cell = (r) => h('div', { class: `pc-cell r-${r}`, style: `grid-row: ${ROWS.indexOf(r) + 1}`, 'data-row': r });
  function make(id) {
    const cells = Object.fromEntries(ROWS.map((r) => [r, cell(r)]));
    const colEl = h('section', { class: 'pc-col', 'data-offer': id, 'aria-label': 'Offer' }, ...ROWS.map((r) => cells[r]));
    const col = { id, el: colEl, cells, o: null };
    const c = cardFor(id);
    const draw = (o) => { col.o = o; fillCol(col, o); sync(); };
    if (c.o) draw(c.o);
    else {
      cells.name.replaceChildren(h('div', { class: 'pc-line' }, 'Checking price…'));
      c.p.then(draw).catch((e) => { col.o = { expired: true, failed: !(e && e.status === 404) }; fillCol(col, col.o); sync(); });
    }
    return col;
  }
  function fillCol(col, o) {
    const { cells, id } = col;
    for (const r of ROWS) cells[r].replaceChildren();
    const many = (cur.offers || []).length > 1;
    const gone = (text) => cells.name.replaceChildren(h('div', { class: 'pc-gone' }, text));
    const rm = many ? h('button', { type: 'button', class: 'pc-remove', 'aria-label': 'Remove from the comparison', title: 'Remove',
      onclick: () => edit([{ op: 'del', id }]) }, icon(ICONS.close)) : null;
    col.rm = rm;
    if (o.expired) {
      gone(o.failed ? 'Could not check this offer.' : 'This offer has expired. Ask again.');
      if (rm) cells.pic.append(rm);
      return;
    }
    const full = o.name + (o.variant && !o.name.toLowerCase().includes(o.variant.trim().toLowerCase()) ? ` · ${o.variant}` : '');
    if (o.thumb) cells.pic.append(shopImage(imgUrl(id, o.image || 0, 480), o.name, 'pc-pic', null));
    else cells.pic.append(h('div', { class: 'pc-pic nopic', 'aria-hidden': 'true' }));
    if (rm) cells.pic.append(rm);
    cells.name.append(h('div', { class: 'pc-name' }, full), h('div', { class: 'pc-shop' }, o.shop));
    cells.price.append(h('span', { class: 'pc-price' }, o.stale && o.checked ? `${o.price} at ${o.checked}` : o.price), ...(o.list_price ? [' ', h('s', {}, o.list_price)] : []));
    if (o.delivery) cells.ship.append(o.delivery);
    if (o.rating) cells.rating.append(o.rating);
    if (o.choices) cells.choices.append(o.choices);
    const warn = !o.available ? 'Sold out now' : o.held || o.warning || '';
    if (warn) cells.warn.append(warn);
    const input = h('input', { type: 'text', class: 'pc-note', maxlength: '120', placeholder: 'Add a note', 'aria-label': 'Note on this offer',
      oninput: () => edit([{ op: 'set', id, note: input.value.trim() }]) });
    col.input = input;
    cells.note.append(input);
    const msg = h('div', { class: 'pc-say', role: 'status' });
    const sayHere = (t) => { msg.textContent = t; };
    const buy = o.buy === false ? null : h('button', { type: 'button', class: 'btn pc-buy', onclick: (e) => offerOpen(e, buy, id, { to: 'checkout' }, sayHere) },
      'Buy at shop ', h('span', { 'aria-hidden': 'true' }, '↗'));
    const see = h('button', { type: 'button', class: 'btn quiet pc-see', onclick: (e) => offerOpen(e, see, id, { to: 'page' }, sayHere) },
      'See it ', h('span', { 'aria-hidden': 'true' }, '↗'));
    const more = h('button', { type: 'button', class: 'btn quiet pc-more', 'aria-haspopup': 'dialog', onclick: () => offerSheet(id, (cur.offers || []).map((x) => x.id)) }, 'Details');
    cells.act.append(...[buy, see, more, msg].filter(Boolean));
    paint(col);
  }
  // What the stored copy says about a column: its note and whether it is the suggested one.
  function paint(col) {
    const item = (cur.offers || []).find((x) => x.id === col.id) || {};
    const picked = !!item.pick;
    col.el.classList.toggle('pick', picked);
    const name = col.cells.name;
    const tag = name.querySelector('.pc-suggested');
    if (picked && !tag) name.prepend(h('span', { class: 'pc-suggested' }, 'Suggested'));
    else if (!picked && tag) tag.remove();
    if (col.input && document.activeElement !== col.input && col.input.value !== (item.note || '')) col.input.value = item.note || '';
  }
  // A row nobody has anything in is not drawn (its label goes with it).
  function sync() {
    for (const r of ROWS) {
      const used = [...cols.values()].some((c) => c.cells[r].childNodes.length > 0);
      for (const n of [...grid.querySelectorAll(`.pc-cell.r-${r}`), labels.querySelector(`.r-${r}`)]) n.hidden = !used;
    }
    labels.querySelector('.r-pic').hidden = true;
    labels.querySelector('.r-name').hidden = true;
    labels.querySelector('.r-act').hidden = true;
  }
  function update(next) {
    cur = next;
    const ids = (next.offers || []).map((o) => o.id);
    for (const [id, col] of cols) if (!ids.includes(id)) { col.el.remove(); cols.delete(id); }
    for (const id of ids) {
      if (!cols.has(id)) cols.set(id, make(id));
      const col = cols.get(id);
      if (col.o && !!col.rm !== (ids.length > 1)) fillCol(col, col.o);       // the last column cannot be removed
    }
    // order as stored; a column only moves when it is out of place
    ids.forEach((id, i) => { const c = cols.get(id).el; if (grid.children[i + 1] !== c) grid.insertBefore(c, grid.children[i + 1] || null); });
    grid.style.setProperty('--n', String(ids.length));
    for (const col of cols.values()) paint(col);
    sync();
  }
  grid.append(labels);
  update(data);
  return {
    el, update, scroller: scroll,
    // brings a column into view (the one a tapped card was)
    focus(id) {
      const c = cols.get(id); if (!c) return;
      const left = c.el.offsetLeft - labels.offsetWidth - 8;
      scroll.scrollTo({ left: Math.max(0, left) });
      c.el.classList.add('flash'); setTimeout(() => c.el.classList.remove('flash'), 1400);
    },
    flash(ids) {
      for (const id of ids) { const c = cols.get(id); if (!c) continue; c.el.classList.add('flash'); setTimeout(() => c.el.classList.remove('flash'), 1400); }
    },
    ids: () => [...cols.keys()],
  };
}
