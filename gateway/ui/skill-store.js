// Skills › Store (5 Dec; gateway/skills_store.py, docs/skills.md; its own screen since 5 Dec, skills.js): a public catalogue of skills,
// laid out as a store: a search box, a chip per category, a grid of cards (an icon, the name, one line, who
// published it, "In your library" when it is). A card opens the skill's own page: the whole text to read first,
// every line that looks like a command, a link or contact with something outside listed above it, and "Add to home
// library" (a household admin or whoever manages Logos; it asks first, and only the exact text that was read is
// added). Everyone in the household can browse. Agents never add: they ask, under Wanted on the Skills page.
import { h, api, getJSON, loading, emptyState, ask } from './util.js';

const PATH = '/api/v2/skills/store';
const SKILLS = '#/skills';
export const STORE = `${SKILLS}/store`;
export const storeHref = (slug) => `${SKILLS}/${encodeURIComponent(`store~${slug}`)}`;
const title = (c) => (c ? c.charAt(0).toUpperCase() + c.slice(1) : '');
let kept = null;                                  // the catalogue as last read, for a card's page and coming back
let view = { q: '', cat: '' };                    // what was searched and picked, kept while moving in and out of a skill
let fromOne = false;                              // the last store page shown was a skill's: coming back keeps the search

// The tile: the skill's emoji, or its first letter on a colour worked out from its name (the same one every time).
export function tile(s, big = false) {
  let n = 0;
  for (const c of s.slug || s.name || '') n = (n * 31 + c.charCodeAt(0)) % 8;
  return h('span', { class: `store-tile${big ? ' big' : ''}${s.icon ? ' emoji' : ''}`, 'aria-hidden': 'true', 'data-hue': String(n) },
    s.icon || (s.name || '?').trim().charAt(0).toUpperCase());
}
const byline = (s) => (s.author ? `by ${s.author}` : 'No author given');

// A card's description is one short line (7 Dec: long ones made the cards different sizes, or were cut mid-word by
// the box). Agents are told to write it so (souls/_shared/skills.md); one that is longer shows its first sentence when
// that fits, else as many whole words as do. The whole description is on the skill's own page.
export const ABOUT_MAX = 70;
export function shortAbout(text) {
  const t = String(text || '').replace(/\s+/g, ' ').trim();
  if (t.length <= ABOUT_MAX) return t;
  const first = (t.match(/^.*?[.!?](?=\s|$)/) || [''])[0];
  if (first && first.length <= ABOUT_MAX) return first;
  const cut = t.slice(0, ABOUT_MAX - 1);
  return `${cut.slice(0, Math.max(cut.lastIndexOf(' '), 20)).replace(/[\s,;:.\-]+$/, '')}…`;
}

function card(s) {
  return h('a', { class: 'store-card', href: storeHref(s.slug), 'data-slug': s.slug },
    h('span', { class: 'store-card-top' }, tile(s),
      h('span', { class: 'store-card-head' }, h('strong', { class: 'store-card-name' }, s.name), h('span', { class: 'when store-card-by' }, byline(s)))),
    h('span', { class: 'store-card-about', title: s.description && shortAbout(s.description) !== s.description ? s.description : null }, s.description ? shortAbout(s.description) : 'No description.'),
    h('span', { class: 'store-card-foot' }, h('span', { class: 'chip-tag store-cat' }, title(s.category)),
      s.in_library ? h('span', { class: 'chip-tag on store-have' }, 'In your library') : null));
}

function matches(s, words) {
  const hay = `${s.name} ${s.description} ${s.category} ${s.author} ${s.slug}`.toLowerCase();
  return words.every((w) => hay.includes(w));
}

export function storePage(body, slug, wide, alive) {
  if (slug) { fromOne = true; return storeOne(body, slug, wide, alive); }
  if (!fromOne) view = { q: '', cat: '' };
  fromOne = false;
  const grid = h('div', { class: 'store-grid', role: 'list', 'aria-label': 'Skills in the store' }, loading('rows', 3));
  const chips = h('div', { class: 'store-chips', role: 'group', 'aria-label': 'Categories' });
  const count = h('p', { class: 'when store-count', role: 'status' });
  const search = h('input', { type: 'search', class: 'store-search', placeholder: 'Search skills', 'aria-label': 'Search the skill store', autocomplete: 'off', enterkeyhint: 'search' });
  search.value = view.q;
  const tools = h('div', { class: 'store-tools' }, search, chips);
  const name = h('span', { class: 'when store-from' });
  const page = h('section', { class: 'skill-store', 'aria-label': 'Skill store' },
    h('header', { class: 'store-hero' },
      h('div', { class: 'store-hero-text' }, h('h2', { class: 'store-title' }, 'Skill store'), name,
        h('p', { class: 'store-lead' }, 'Skills other people published. Read one before you add it: your agents will follow what it says.'))),
    tools, count, grid);
  body.replaceChildren(page);

  function draw(d) {
    const all = d.skills || [];
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    if (view.cat && !(d.categories || []).some((c) => c.name === view.cat)) view.cat = '';
    const found = all.filter((s) => matches(s, words));
    const shown = found.filter((s) => !view.cat || s.category === view.cat);
    const chip = (label, value, n) => h('button', { type: 'button', class: `store-chip${view.cat === value ? ' on' : ''}`, 'aria-pressed': String(view.cat === value), 'data-cat': value,
      onclick: () => { view.cat = value; draw(d); } }, label, h('span', { class: 'store-chip-n' }, String(n)));
    chips.replaceChildren(chip('All', '', found.length), ...(d.categories || []).map((c) => chip(title(c.name), c.name, found.filter((s) => s.category === c.name).length)));
    count.textContent = words.length || view.cat ? `${shown.length} of ${all.length} skill${all.length === 1 ? '' : 's'}` : `${all.length} skill${all.length === 1 ? '' : 's'}`;
    if (!shown.length) {
      grid.replaceChildren(h('div', { class: 'store-none' }, emptyState({ icon: 'search', heading: 'No skills match',
        text: words.length ? `Nothing in the store matches “${search.value.trim()}”${view.cat ? ` in ${title(view.cat)}` : ''}.` : 'Nothing in this category.' })));
      return;
    }
    grid.replaceChildren(...shown.map((s) => h('div', { role: 'listitem', class: 'store-cell' }, card(s))));
  }

  function fill(d) {
    if (!alive()) return;
    if (!d) { tools.hidden = true; grid.replaceChildren(h('p', { class: 'none' }, 'The skill store could not be loaded just now.')); return; }
    if (!d.set) {
      tools.hidden = true; count.hidden = true;
      grid.replaceChildren(h('div', { class: 'store-none' }, emptyState({ icon: 'bulb', heading: 'No skill store is set up',
        text: d.may_add ? d.how : 'Whoever manages Logos can set one up. Until then, your agents use the skills they write and the ones shared in your household.' })));
      return;
    }
    name.textContent = d.name || '';
    if (d.error) {
      tools.hidden = true; count.hidden = true;
      grid.replaceChildren(h('div', { class: 'store-none' }, emptyState({ icon: 'bulb', heading: 'The store could not be read', text: d.error,
        action: { label: 'Try again', onclick: () => { grid.replaceChildren(loading('rows', 3)); getJSON(`${PATH}?fresh=1`).then(fill).catch(() => fill(null)); } } })));
      return;
    }
    tools.hidden = false; count.hidden = false;
    kept = d;
    search.oninput = () => { view.q = search.value; draw(d); };
    draw(d);
  }
  if (kept) fill(kept);                           // at once on coming back from a skill; then whatever changed
  getJSON(PATH).then(fill).catch(() => { if (!kept) fill(null); });
  return undefined;
}

// One skill: read it, see what to look at, add it.
async function storeOne(body, slug, wide, alive) {
  const box = h('section', { class: 'skill-store store-one', 'aria-label': 'Skill from the store' }, loading('rows', 4));
  body.replaceChildren(box);
  const back = wide ? h('a', { href: STORE, class: 'st-back skills-back' }, '‹ Skill store') : null;
  let got = null;
  try { got = await getJSON(`${PATH}/${encodeURIComponent(slug)}`); } catch (e) { got = null; }
  if (!alive()) return;
  if (!got || !got.slug) {
    box.replaceChildren(...[back, h('p', { class: 'none' }, (got && got.message) || 'This skill could not be opened. The store may not have it any more.')].filter(Boolean));
    return;
  }
  const msg = h('p', { class: 'when store-msg', role: 'status' });
  const facts = [byline(got), title(got.category), got.version ? `version ${got.version}` : '', got.updated ? `updated ${got.updated}` : ''].filter(Boolean).join(' · ');
  const lines = got.text.split('\n').length;
  const state = h('div', { class: 'store-state' });
  const problems = got.problems || [];
  const warns = got.warnings || [];

  function drawState() {
    const have = got.in_library;
    const kids = [];
    if (have) kids.push(h('span', { class: 'chip-tag on store-have' }, 'In your library'));
    if (problems.length) kids.push(h('span', { class: 'when store-cannot' }, 'It cannot be added as it is: see below.'));
    else if (got.may_add && !(have && got.library_same)) {
      kids.push(h('button', { type: 'button', class: 'btn store-add', onclick: add }, have ? 'Update in home library' : 'Add to home library'));
    } else if (!got.may_add && !have) kids.push(h('span', { class: 'when store-ask' }, 'Your household’s admin, or whoever manages Logos, can add it.'));
    if (have) kids.push(h('a', { class: 'store-open-lib', href: `${SKILLS}/${encodeURIComponent(`shared~${have}`)}` }, 'Open the library’s copy'));
    state.replaceChildren(...kids);
  }

  async function add(ev) {
    const n = warns.length;
    const yes = await ask({ title: `Add ${got.name} to the home library?`,
      text: `Every agent in your household can then find it and take a copy, and will follow what it says. ${n ? `There ${n === 1 ? 'is 1 line' : `are ${n} lines`} to look at first, listed above the text.` : 'Nothing in it looked like a command, a link or contact with something outside.'}`,
      yes: 'Add', check: 'I have read the whole skill' });
    if (!yes || !alive()) return;
    if (!yes.checked) { msg.textContent = 'Not added: read the whole skill first, then tick the box.'; return; }
    ev.target.disabled = true;
    msg.textContent = 'Checking it and adding it…';
    const r = await api(`${PATH}/${encodeURIComponent(slug)}/add`, { method: 'POST', body: { sha: got.sha } }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!alive()) return;
    if (r && r.ok && out.ok) {
      got.in_library = out.id; got.library_same = true; kept = null;
      msg.textContent = `${out.unchanged ? 'The library already had this exact text.' : 'Added to the home library.'} Your agents can find it now${out.closed ? `, and ${out.closed === 1 ? 'the request for it is' : `${out.closed} requests for it are`} closed` : ''}.`;
      drawState();
      return;
    }
    ev.target.disabled = false;
    if (r && r.status === 422 && out.problems) {
      problems.splice(0, problems.length, ...out.problems);
      msg.textContent = '';
      draw();
      return;
    }
    msg.textContent = out.message || 'It could not be added just now.';
  }

  function draw() {
    drawState();
    box.replaceChildren(...[back,
      h('header', { class: 'store-hero one' }, tile(got, true),
        h('div', { class: 'store-hero-text' }, h('h2', { class: 'store-title' }, got.name), h('span', { class: 'when store-facts' }, facts),
          got.description ? h('p', { class: 'store-lead' }, got.description) : null, state)),
      msg,
      problems.length ? h('div', { class: 'skill-blocked store-problems', role: 'alert' },
        h('strong', {}, 'This skill cannot be added as it is.'),
        h('ul', { class: 'skill-problems' }, ...problems.map((p) => h('li', {}, p.line ? `Line ${p.line}: ${p.rule}` : `Somewhere: ${p.rule}`)))) : null,
      h('section', { class: `store-look${warns.length ? ' some' : ''}`, 'aria-label': 'Before you add it' },
        h('h3', { class: 'store-h' }, 'Before you add it'),
        h('p', { class: 'store-look-lead' }, 'A skill is a set of instructions your agents will follow, written by someone outside your household. Read all of it.'),
        warns.length ? h('p', { class: 'store-look-n' }, `${warns.length === 1 ? '1 line looks' : `${warns.length} lines look`} like a command, a link, or contact with something outside:`) : null,
        warns.length ? h('ul', { class: 'store-warns' }, ...warns.map((w) => h('li', { class: `store-warn ${w.kind}` },
          h('span', { class: 'store-warn-what' }, `Line ${w.line} · ${w.what}`), h('code', { class: 'store-warn-text' }, w.text))))
          : h('p', { class: 'store-look-none' }, 'Nothing in it looks like a command, a link, or contact with something outside. That is a check for words, not a promise: read it anyway.')),
      h('section', { class: 'store-text', 'aria-label': 'The skill' },
        h('h3', { class: 'store-h' }, 'The whole skill', h('span', { class: 'when store-lines' }, `${lines} line${lines === 1 ? '' : 's'}`)),
        h('pre', { class: 'skill-text store-pre' }, got.text))].filter(Boolean));
  }
  draw();
}
