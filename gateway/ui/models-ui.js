// The Models page's shared pieces (13 Dec, chunk 4 of the Models plan): the panel (title, a muted sub-line, the ⓘ and actions at
// the right), the fold row that holds panels on a 12-column grid, a facts-grid cell and the alert row. Overview, Live and Manage
// all draw with these, so one look and one 44 px rule cover them. Names, reasons and addresses from the server only ever become text.
import { h } from './util.js';
import { tip } from './setting.js';
import { getPref, setPref } from './prefs.js';

// A panel on the grid. cols: 3..12 (md-cN). `acts`: buttons at the right (after the ⓘ). `hh`: a class for the header row.
// The sub-line sits beside the title, outside the h3, so holdPlace's key (the heading's words) stays when the figures change.
export function panel({ id, title, cols = 12, sub = '', why = null, acts = [], body = [], cls = '', label = title, hh = '' }) {
  const info = why ? tip(title, ...[why].flat()) : null;
  const subEl = h('span', { class: 'md-sub-i' }, sub);
  const actsEl = h('div', { class: 'md-acts' }, ...(info ? [info.btn] : []), ...acts.filter(Boolean));
  const node = h('section', { class: `md-panel md-c${cols}${cls ? ` ${cls}` : ''}`, 'data-panel': id, 'aria-label': label },
    h('div', { class: `md-hh${hh ? ` ${hh}` : ''}` }, h('div', { class: 'md-ht' }, h('h3', {}, title), subEl), actsEl), info ? info.more : null, ...body.filter(Boolean));
  return { node, info, acts: actsEl, setSub(t) { subEl.textContent = t || ''; } };
}

// Rows that fold (kept with the login in models_folded; the ids are the pref's keys). A row's panels draw again when it opens.
let folded = null;
export function group(id, word, panels, { label = null } = {}) {
  folded ||= new Set(getPref('models_folded', []) || []);
  const body = h('div', { class: 'md-grid' }, panels.filter(Boolean).map((p) => p.node));
  const btn = h('button', { type: 'button', class: 'md-fold', 'aria-controls': `md-${id}` });
  const node = h('section', { class: 'md-group', 'data-group': id, ...(label ? { 'aria-label': label } : {}) }, h('h2', {}, btn), body);
  body.id = `md-${id}`;
  const paint = () => { const f = folded.has(id); body.hidden = f; btn.setAttribute('aria-expanded', String(!f)); btn.replaceChildren(h('span', { class: 'md-chev', 'aria-hidden': 'true' }, f ? '›' : '⌄'), word); };
  btn.addEventListener('click', () => {
    if (folded.has(id)) folded.delete(id); else folded.add(id);
    setPref('models_folded', [...folded]).catch(() => {});
    paint();
    if (!body.hidden) for (const p of panels) if (p && p.chart && p.chart.draw) p.chart.draw();
  });
  paint();
  return node;
}

// One cell of a facts grid: a label, a figure, a short note. tone 'warn' for what needs attention.
export const fact = (label, value, note = null, tone = '') => h('div', { class: `m-fact${tone ? ` ${tone}` : ''}` },
  h('div', { class: 'l', title: label }, label), h('div', { class: 'v' }, ...[value].flat()), note ? h('div', { class: 'n' }, ...[note].flat()) : null);
export const unit = (u) => h('small', {}, ` ${u}`);

// A problem as a row: a bold short line, a short rest, an ⓘ with the how-to, an action (docs/ui-text.md).
export function alertRow({ lead, rest = '', why = null, action = null, level = 'warn' }) {
  const info = why ? tip(lead.replace(/[:.]$/, ''), why) : null;
  return h('div', { class: 'ml-alertbox' }, h('div', { class: `ml-alert${level === 'bad' ? ' bad' : ''}`, role: 'alert' },
    h('span', { class: 'ml-bang', 'aria-hidden': 'true' }, '!'), h('span', { class: 'visually-hidden' }, 'Problem: '),
    h('span', { class: 'ml-txt' }, h('b', {}, lead), rest ? ` ${rest}` : ''), ...(info ? [info.btn] : []), ...(action ? [action] : [])), info ? info.more : null);
}
