// Pages of a list (11 Dec: "Center the pagination", and one pager wherever a list grows): the one pager every list
// uses. Two arrows and "11–20 of 47" between them, centred under the list (pager.css); nothing when all fits on
// one page. A list keeps its own page number and draws its own rows:
//
//   const at = clampPage(page, rows.length, 10);
//   list.replaceChildren(...pageOf(rows, at, 10).map(row),
//     pager({ total: rows.length, size: 10, page: at, label: 'Sites', onPage: (p) => { page = p; draw(); } }));
//
// Changing page keeps the place (the rule of every Logos page): the arrow pressed stays under the thumb when the
// next page is shorter or longer, and the top of the list is brought back into view if that left it above the
// screen. The arrow keeps the keyboard's focus although the list (and this pager) is drawn again.
import { h } from './util.js';

// The page number that exists: 0 … last.
export const pageCount = (total, size = 10) => Math.max(1, Math.ceil((Number(total) || 0) / size));
export const clampPage = (page, total, size = 10) => Math.min(Math.max(0, Number(page) || 0), pageCount(total, size) - 1);
// The rows of one page.
export const pageOf = (rows, page, size = 10) => { const at = clampPage(page, rows.length, size); return rows.slice(at * size, (at + 1) * size); };
// "11–20 of 47"
export const pageWords = (total, page, size = 10) => { const at = clampPage(page, total, size);
  return `${(at * size + 1).toLocaleString()}–${Math.min(total, (at + 1) * size).toLocaleString()} of ${Number(total).toLocaleString()}`; };

let made = 0;
const scrollerOf = (el) => {
  for (let p = el && el.parentElement; p && p !== document.body; p = p.parentElement) {
    const o = getComputedStyle(p).overflowY;
    if ((o === 'auto' || o === 'scroll') && p.scrollHeight > p.clientHeight) return p;
  }
  return null;
};
const barHeight = () => { const b = document.querySelector('.topbar'); return b && b.getClientRects().length && getComputedStyle(b).position === 'sticky' ? b.getBoundingClientRect().height : 0; };

// `total` rows, `size` to a page, `page` from 0. `onPage(n)`: keep n and draw the list again (it may be async).
// `label` names the list for a screen reader ("Sites"); `names` the two arrows ("Newer", "Older" for a log, newest
// first). `key` tells this list's pager from another's on the same screen (the label when it is not given). `top`:
// the element whose top stays in view (or a function giving it); the pager's parent when not given.
export function pager({ total = 0, size = 10, page = 0, onPage, label = 'Pages', names = ['Previous page', 'Next page'], key = '', top = null } = {}) {
  const pages = pageCount(total, size), at = clampPage(page, total, size);
  const id = key || label || `p${++made}`;
  const el = h('nav', { class: 'pager', 'aria-label': label, 'data-pager': id, 'data-page': String(at), 'data-pages': String(pages) });
  el.hidden = pages < 2;
  const go = async (dir) => {
    const to = at + dir;
    if (to < 0 || to >= pages) return;
    const was = el.getBoundingClientRect().top, sc = scrollerOf(el), held = el.contains(document.activeElement);
    const anchorOf = (p) => (typeof top === 'function' ? top() : top) || (p && p.parentElement);
    await (onPage && onPage(to));
    const now = el.isConnected ? el : [...document.querySelectorAll('.pager')].find((p) => p.dataset.pager === id);
    if (!now) return;
    const by = (n) => { if (sc && sc.isConnected) sc.scrollTop += n; else window.scrollBy(0, n); };
    if (!now.hidden) { const moved = now.getBoundingClientRect().top - was; if (Math.abs(moved) >= 1) by(moved); }
    const anchor = anchorOf(now);
    if (anchor && anchor.isConnected) {
      const edge = sc ? sc.getBoundingClientRect().top : barHeight();
      const t = anchor.getBoundingClientRect().top;
      if (t < edge) by(t - edge - 8);
    }
    if (held) {
      const btn = now.querySelector(`.pager-btn[data-dir="${dir}"]:not([disabled])`) || now.querySelector('.pager-btn:not([disabled])');
      if (btn) btn.focus({ preventScroll: true });
    }
  };
  const arrow = (dir, glyph, name, off) => h('button', { type: 'button', class: 'btn quiet pager-btn', 'data-dir': String(dir), 'aria-label': name,
    ...(off ? { disabled: '' } : {}), onclick: () => go(dir) }, h('span', { 'aria-hidden': 'true' }, glyph));
  el.append(arrow(-1, '‹', names[0], at === 0),
    h('span', { class: 'pager-status', role: 'status' }, total ? pageWords(total, at, size) : ''),
    arrow(1, '›', names[1], at >= pages - 1));
  return el;
}
