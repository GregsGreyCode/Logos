// Skills (30 Nov; its own screen since 5 Dec, "should probably be available as its own marketplace icon in the
// navbar"): #/skills, in the side menu and on offer for the phone's bottom bar to whoever has agents (the rule
// Settings' Skills row had). Three parts, switched at the top: Store (the skill store, skill-store.js: first when one
// is set up), In your home (the household's shared skills library, gateway/skills_library.py, and what each agent
// taught itself) and Wanted (gateway/skills_wanted.py). docs/skills.md.
// Your own agents' skills open in full; whoever manages Logos also sees the other agents' skill names, never their
// text. Share runs the privacy check first: blocked says which rule on which line and lets you edit; passed shows the
// exact text for a last yes. Agents search the library before writing a skill of their own, and take a copy that is
// then theirs. Each skill, request and store skill opens its own page (#/skills/<kind>~<id>), with its actions.
// Old links (#/settings/skills/…) land here (app.js).
import { h, api, getJSON, when, loading, emptyState, ask, subpage, isAdmin } from './util.js';
import { setRow, group, actionRow, openRow, blocks, tip } from './setting.js';
import { storePage, storeHref, STORE, tile, shortAbout } from './skill-store.js';

const PATH = '/api/v2/skills';
const WANTED = `${PATH}/wanted`;
export const HREF = '#/skills';
const HOME = `${HREF}/home`;
const WANTS = `${HREF}/wanted`;
const PARTS = { store: 'Store', home: 'In your home', wanted: 'Wanted' };
const WIDE = '(min-width: 600px)';                // the side menu, not the phone's top bar: a page's own back link
let last = null;                                  // the list, kept for a skill's page
let shop = null;                                  // the store in brief ({set, may_add, count}), kept for the switcher
let wantedN = null;                               // how many requests are open, kept for the switcher

const day = (ts) => (ts ? when(ts) : '');
const sub = (s) => encodeURIComponent(s);
export const skillHref = (agent, name) => `${HREF}/${sub(`${agent}~${name}`)}`;
const sharedHref = (id) => `${HREF}/${sub(`shared~${id}`)}`;
const wantedHref = (id) => `${HREF}/${sub(`wanted~${id}`)}`;
const asked = (w) => [w.count > 1 ? `${w.count}×` : '', `${w.count > 1 ? 'last ' : ''}${day(w.last_at)}`].filter(Boolean).join(', ');

// "birthday-management" → "Birthday management": a skill's name as people read it (its id stays on its page).
export function readable(name) {
  const t = String(name || '').replace(/[-_]+/g, ' ').replace(/\s+/g, ' ').trim();
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : '';
}

// The skill's name in words, from the address's last part: the phone's top bar shows it.
export function skillTitle(part) {
  const [kind, name] = decodeURIComponent(part || '').split('~');
  if (kind === 'store') return 'Skill store';                 // its page has the skill's name, large
  if (!name) return PARTS[kind] || 'Skills';
  if (kind === 'wanted') return 'Wanted';
  return readable(kind === 'shared' ? name.replace(/-[0-9a-f]{6}$/, '') : name);
}

// Where a page of one goes back to: a store skill to the store, a request to Wanted, a skill to In your home.
export function skillBack(part) {
  const [kind] = decodeURIComponent(part || '').split('~');
  if (kind === 'store') return { back: STORE, backLabel: 'Skill store' };
  if (kind === 'wanted') return { back: WANTS, backLabel: 'Wanted' };
  return { back: HOME, backLabel: 'In your home' };
}

// Facts, not judgements (3 Dec): how many times and when, from the agent's chat history and hermes's own
// records (gateway/skills_library.py facts()).
const times = (n, last) => `${n}×${n && last ? `, last ${day(last)}` : ''}`;
const loadedOf = (s) => (s.loads ? `loaded ${times(s.loads, s.used)}` : 'not loaded yet');
function madeOf(s, who) {
  const by = { agent: `by ${who} in a chat`, curator: 'by the background curator', user: 'by hand' }[s.made_by];
  return [by, day(s.made), s.made_from && `from ${s.made_from} conversation${s.made_from === 1 ? '' : 's'}`]
    .filter(Boolean).join(', ');
}
const tags = (s) => [s.shared_id ? h('span', { class: 'chip-tag on' }, 'Shared') : null,
  s.library_id ? h('span', { class: 'chip-tag' }, 'From the library') : null].filter(Boolean);

// The screen. #/skills opens on the Store when one is set up, else on In your home; #/skills/store, /home and /wanted
// open that part; #/skills/<kind>~<id> a page of one.
export function skillsView(root, rest) {
  let alive = true;
  const isAlive = () => alive;
  const stop = () => { alive = false; };
  const part = (rest && rest[0]) || '';
  let kind = '', more = [];
  try { [kind, ...more] = decodeURIComponent(part).split('~'); } catch (e) { kind = ''; }
  const wide = matchMedia(WIDE).matches;
  if (more.length) {
    if (!wide) subpage({ title: skillTitle(part), ...skillBack(part) });
    const body = h('div', { class: 'skills-one-body' }, loading('rows', 3));
    root.replaceChildren(h('div', { class: 'page skills-screen skills-page-one' }, body));
    const id = more.join('~');
    if (kind === 'store') storePage(body, id, wide, isAlive);
    else if (kind === 'shared') libraryOne(body, id, wide, isAlive);
    else if (kind === 'wanted') wantedOne(body, id, wide, isAlive);
    else skillOne(body, kind, id, wide, isAlive);
    return stop;
  }
  const tabs = h('div', { class: 'tabs skills-tabs', role: 'tablist', 'aria-label': 'Skills' });
  const pane = h('div', { class: 'skills-pane', role: 'tabpanel' }, loading('cards', 3));
  root.replaceChildren(h('div', { class: 'page skills-screen' }, h('header', { class: 'page-band' }, h('h1', {}, 'Skills')), tabs, pane));

  let shown = null;
  const choose = () => (PARTS[kind] ? kind : shop && shop.set ? 'store' : 'home');
  function drawTabs() {
    const on = choose();
    const list = [...(shop && shop.set ? ['store'] : []), 'home', 'wanted'];
    if (!list.includes(on)) list.unshift(on);                        // #/skills/store with none set: says so there
    tabs.replaceChildren(...list.map((t) => h('button', { type: 'button', role: 'tab', class: `skills-tab skills-tab-${t}`, 'data-part': t,
      'aria-selected': String(t === on), tabindex: t === on ? '0' : '-1', 'aria-controls': 'skills-pane',
      onclick: () => { if (t !== on) location.hash = `${HREF}/${t}`; },
      onkeydown: (e) => {
        const i = list.indexOf(t) + (e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0);
        if (i !== list.indexOf(t) && list[i]) { e.preventDefault(); location.hash = `${HREF}/${list[i]}`; }
      } }, PARTS[t], t === 'wanted' && wantedN ? h('span', { class: 'skills-tab-n', 'aria-label': `${wantedN} open` }, String(wantedN)) : null)));
    pane.id = 'skills-pane';
    pane.setAttribute('aria-label', PARTS[on]);
    if (on === shown) return;
    shown = on;
    if (on === 'store') storePage(pane, '', wide, isAlive);
    else if (on === 'home') homePart(pane, isAlive);
    else wantedPart(pane, isAlive);
  }
  const brief = () => Promise.all([
    getJSON(`${PATH}/store?brief=1`).then((s) => { shop = s; }).catch(() => { if (!shop) shop = { set: false }; }),
    getJSON(`${WANTED}?brief=1`).then((w) => { wantedN = (w && w.open) || 0; }).catch(() => {}),
  ]);
  // Known from before: at once, then again with what changed. Else as soon as the store and Wanted have answered.
  if (shop && wantedN !== null) { drawTabs(); brief().then(() => { if (alive) drawTabs(); }); } else brief().then(() => { if (alive) drawTabs(); });
  return stop;
}

// What the agents were missing; [] when it cannot be read (the page then shows the rest as before).
const wantedList = () => getJSON(WANTED).then((w) => (w && w.wanted) || []).catch(() => []);

// A card for a skill in the house: its tile, its name in words, one line; it opens the skill's own page (a skill another
// person's agent made, names only, is not a link).
function homeCard({ name, by, about, href, chips, attrs }) {
  const kids = [h('span', { class: 'store-card-top' }, tile({ name: readable(name), slug: name }),
    h('span', { class: 'store-card-head' }, h('strong', { class: 'store-card-name' }, readable(name)), h('span', { class: 'when store-card-by' }, by))),
  h('span', { class: 'store-card-about', title: about && shortAbout(about) !== about ? about : null }, about ? shortAbout(about) : 'No description.'),
  h('span', { class: 'store-card-foot' }, ...chips)];      // always there, so a card without tags is as tall as one with
  const card = href ? h('a', { class: 'store-card skill-card', href, ...attrs }, ...kids) : h('div', { class: 'store-card skill-card locked', ...attrs }, ...kids);
  return h('div', { role: 'listitem', class: 'store-cell' }, card);
}
const grid = (label, cards) => h('div', { class: 'store-grid skills-grid', role: 'list', 'aria-label': label }, ...cards);
const chip = (words, on = false, cls = '') => h('span', { class: `chip-tag${on ? ' on' : ''}${cls ? ` ${cls}` : ''}` }, words);

// In your home: the household's shared skills, then each agent's own, as cards.
function homePart(pane, alive) {
  pane.replaceChildren(loading('cards', 3));
  getJSON(PATH).then((d) => { if (alive()) { last = d; drawHome(pane, d); } })
    .catch(() => { if (alive()) pane.replaceChildren(h('p', { class: 'none' }, 'The skills could not be loaded just now.')); });
}

function drawHome(pane, d) {
  const lib = d.library || [];
  // The line that explains a section is behind its ⓘ (7 Dec), not under every heading.
  const head = (title, note, cls) => {
    const t = note ? tip(title, note) : null;
    return h('header', { class: `skills-sec-head${cls ? ` ${cls}` : ''}` }, h('h2', {}, title, t ? ' ' : null, t ? t.btn : null), t ? t.more : null);
  };
  // No store: a short line on where one comes from (the details for whoever manages Logos).
  const storeTip = tip('the skill store', 'A store is a catalogue of skills other people published, to read and add here.',
    isAdmin() ? 'To set one up, give Logos its address: docs/skills.md, “The skill store”.' : 'Whoever manages Logos can set one up.');
  const noStore = shop && !shop.set ? h('div', { class: 'skills-no-store', role: 'note' },
    h('strong', {}, 'No skill store yet.'), ' ', storeTip.btn, storeTip.more) : null;
  const libCards = lib.map((e) => homeCard({ name: e.name, href: sharedHref(e.id), attrs: { 'data-shared': e.id }, about: e.description,
    by: [e.store ? `From the skill store, added by ${e.shared_by_name}` : `Shared by ${e.shared_by_name}`, e.household_name, day(e.shared_at)].filter(Boolean).join(' · '),
    chips: [e.store ? chip('From the store') : chip('Shared', true)] }));
  const library = h('section', { class: 'skills-sec skills-library', 'aria-label': 'Shared with the household' },
    head('Shared with the household', 'Every agent here looks in these before writing a skill of its own.'),
    libCards.length ? grid('Shared with the household', libCards) : h('p', { class: 'none' }, 'Nothing shared yet. Open one of your agents’ skills and press Share.'));
  const agents = (d.agents || []).map((a) => {
    const mine = (d.skills || []).filter((s) => s.agent === a.name);
    let body;
    if ((d.unreadable || []).includes(a.name)) body = h('p', { class: 'none' }, `${a.display_name}’s skills could not be read just now.`);
    else if (!mine.length) body = h('p', { class: 'none' }, 'No skills of its own yet.');
    else {
      body = grid(a.display_name, mine.map((s) => homeCard({ name: s.name, href: s.readable ? skillHref(s.agent, s.name) : null, about: s.description,
        attrs: { 'data-skill': `${s.agent}~${s.name}` }, by: loadedOf(s), chips: tags(s) })));
    }
    return h('section', { class: 'skills-sec skills-agent', 'aria-label': a.display_name, 'data-agent': a.name },
      head(`${a.display_name}${a.yours ? '' : ' · names only'}`, a.yours ? 'What it taught itself, to do something again the same way.' : 'Another person’s agent: its skills’ names, not their text.'), body);
  });
  if (!(d.agents || []).length && !lib.length) {
    pane.replaceChildren(...[noStore, emptyState({ icon: 'bulb', heading: 'No skills yet', text: 'An agent writes a skill when it works out how to do something it will do again.' })].filter(Boolean));
    return;
  }
  pane.replaceChildren(h('div', { class: 'skills-home' }, ...[noStore, library, ...agents].filter(Boolean)));
}

// Wanted: what an agent was asked for and had no skill for, one line each.
function wantedPart(pane, alive) {
  pane.replaceChildren(loading('rows', 3));
  wantedList().then((wanted) => {
    if (!alive()) return;
    wantedN = wanted.length;
    const n = document.querySelector('.skills-tab-wanted .skills-tab-n');
    if (n && !wanted.length) n.remove();
    if (!wanted.length) {
      pane.replaceChildren(emptyState({ icon: 'bulb', heading: 'Nothing wanted', text: 'What an agent is asked for and has no skill for shows here.' }));
      return;
    }
    pane.replaceChildren(blocks(group('Wanted', { cls: 'skills-wanted', label: 'Wanted', note: 'What an agent was asked for and had no skill for.' },
      ...wanted.map((w) => openRow({ title: w.what, href: wantedHref(w.id), cls: 'skill-row skill-wanted', attrs: { 'data-wanted': w.id },
        short: [w.agent_name, w.store ? 'from the store' : '', asked(w), w.again ? 'asked again' : ''].filter(Boolean).join(' · ') })))));
  });
}

// On a page of one at a desktop: back to the part it came from (a phone has the top bar's arrow).
const backLink = (wide, to = HOME, words = 'In your home') => (wide ? h('a', { href: to, class: 'st-back skills-back' }, `‹ ${words}`) : null);

async function listing() {
  if (!last) last = await getJSON(PATH).catch(() => null);
  return last;
}

// One of your own agents' skills: its text, and Share.
async function skillOne(body, agent, name, wide, alive) {
  const box = h('section', { class: 'skill-one', 'aria-label': readable(name) }, loading('rows', 3));
  body.replaceChildren(blocks(h('div', { class: 'skill-wrap' }, backLink(wide) || '', box)));
  const [d, got] = await Promise.all([listing(), getJSON(`${PATH}/text?agent=${sub(agent)}&name=${sub(name)}`).catch(() => null)]);
  if (!alive()) return;
  if (!got) { box.replaceChildren(h('p', { class: 'none' }, 'This skill could not be opened.')); return; }
  const s = ((d && d.skills) || []).find((x) => x.agent === agent && x.name === name) || {};
  const who = (((d && d.agents) || []).find((a) => a.name === agent) || {}).display_name || agent;
  const msg = h('p', { class: 'when', role: 'status' });
  const flow = h('div', { class: 'skill-flow st-form' });
  const text = h('pre', { class: 'skill-text' }, got.text);
  const files = got.files.length ? h('p', { class: 'when' }, `It also has ${got.files.length} file${got.files.length === 1 ? '' : 's'} (${got.files.slice(0, 3).join(', ')}${got.files.length > 3 ? '…' : ''}): only the text above is shared.`) : null;
  const share = actionRow({ title: 'Share', short: 'Into the household’s library, after a privacy check.', label: s.shared_id ? 'Share again' : 'Share',
    btnCls: 'skill-share', onClick: () => check(null) });
  const shareBtn = share.button;
  const actions = group('', { label: 'Share' }, share,
    s.shared_id ? openRow({ title: 'In the library', short: 'The shared copy', href: sharedHref(s.shared_id), cls: 'skill-in-library' }) : null);
  box.replaceChildren(h('h2', { class: 'skill-name' }, readable(name), ...tags(s)),
    group('', { label: 'About this skill' },
      setRow({ title: 'Agent', short: who }), setRow({ title: 'Id', short: name, cls: 'skill-id' }),
      setRow({ title: 'Made', short: madeOf(s, who) || '—', cls: 'skill-made' }),
      setRow({ title: 'Loaded', short: s.loads ? times(s.loads, s.used) : 'not yet', cls: 'skill-loaded' }),
      setRow({ title: 'Changed', short: s.changes ? times(s.changes, s.changed) : 'not since it was made', cls: 'skill-changed' })),
    h('div', { class: 'st-content skill-content' }, s.description ? h('p', {}, s.description) : '', text, files || ''),
    actions, flow, msg);
  // From Notifications' "Share with the household" (?share=1): the usual Share starts at once, the check and the exact text as ever.
  const offered = /[?&]share=1(&|$)/.test(location.hash.split('#').pop());
  if (offered) history.replaceState(history.state, '', location.hash.replace(/[?&]share=1/, ''));

  async function post(path, payload) {
    const r = await api(path, { method: 'POST', body: payload }).catch(() => null);
    return { ok: !!(r && r.ok), status: r ? r.status : 0, out: r ? await r.json().catch(() => ({})) : {} };
  }
  function idle() { flow.replaceChildren(); actions.hidden = false; text.hidden = false; }

  async function check(edited) {
    actions.hidden = true;
    msg.textContent = 'Checking it for anything private…';
    const { ok, out } = await post(`${PATH}/check`, { agent, name, ...(edited != null ? { text: edited } : {}) });
    if (!alive()) return;
    msg.textContent = '';
    if (!ok) { msg.textContent = out.message || 'The check could not run just now. Nothing was shared.'; idle(); return; }
    if (out.problems.length) blocked(out.text, out.problems); else passed(out.text);
  }

  function blocked(current, problems) {
    text.hidden = true;
    const editor = h('textarea', { class: 'skill-edit', 'aria-label': 'The text to share', rows: 14, spellcheck: 'false' });
    editor.value = current;
    flow.replaceChildren(problems.length ? h('div', { class: 'skill-blocked', role: 'alert' },
      h('strong', {}, 'Not shared: it has something private in it.'),
      h('ul', { class: 'skill-problems' }, ...problems.map((p) => h('li', {}, p.line ? `Line ${p.line}: ${p.rule}` : `Somewhere: ${p.rule}`)))) : '',
    h('p', { class: 'when' }, `${problems.length ? 'Change it below' : 'Change what is shared'} and check again. This changes only what is shared, not ${who}’s own skill.`),
    editor,
    h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn', onclick: () => check(editor.value) }, 'Check again'),
      h('button', { type: 'button', class: 'btn quiet', onclick: idle }, 'Cancel')));
    const first = problems.find((p) => p.line);
    if (first) {
      const at = current.split('\n').slice(0, first.line - 1).join('\n').length + (first.line > 1 ? 1 : 0);
      setTimeout(() => { editor.focus(); editor.setSelectionRange(at, at + (current.split('\n')[first.line - 1] || '').length); }, 0);
    }
  }

  function passed(final) {
    text.hidden = true;
    flow.replaceChildren(h('div', { class: 'skill-passed' },
      h('strong', {}, 'Nothing private found. This exact text goes into the household’s library:'),
      h('p', { class: 'when' }, 'Every agent here can find it and take a copy. Copies stay with them even if you unshare it later.')),
    h('pre', { class: 'skill-text skill-final' }, final),
    h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn skill-confirm', onclick: async (ev) => {
      ev.target.disabled = true;
      const { ok, status, out } = await post(`${PATH}/share`, { agent, name, text: final });
      if (!alive()) return;
      if (status === 422 && out.problems) { blocked(final, out.problems); return; }
      if (!ok) { msg.textContent = out.message || 'It was not shared just now.'; ev.target.disabled = false; return; }
      last = null;
      msg.textContent = out.unchanged ? 'The library already has this exact text.' : `Shared${out.version > 1 ? ` as version ${out.version}` : ''}. Every agent here can find it now.`;
      s.shared_id = out.id;
      shareBtn.textContent = 'Share again';
      idle();
    } }, 'Share'),
    h('button', { type: 'button', class: 'btn quiet', onclick: () => blocked(final, []) }, 'Edit'),
    h('button', { type: 'button', class: 'btn quiet', onclick: idle }, 'Cancel')));
  }
  if (offered) check(null);
}

// A skill in the library: its text, and Unshare for who shared it (or whoever manages Logos).
function libraryOne(body, id, wide, alive) {
  const box = h('section', { class: 'skill-one', 'aria-label': 'Shared skill' }, loading('rows', 3));
  body.replaceChildren(blocks(h('div', { class: 'skill-wrap' }, backLink(wide) || '', box)));
  Promise.all([listing(), getJSON(`${PATH}/library/${sub(id)}`).catch(() => null)]).then(([d, got]) => {
    if (!alive()) return;
    if (!got) { box.replaceChildren(h('p', { class: 'none' }, 'This skill is not in the library any more.')); return; }
    const e = ((d && d.library) || []).find((x) => x.id === id) || {};
    const msg = h('p', { class: 'when', role: 'status' });
    box.replaceChildren(h('h2', { class: 'skill-name' }, readable(got.name), h('span', { class: 'chip-tag on' }, 'Shared')),
      group('', { label: 'About this skill' },
        got.store ? setRow({ title: 'From the skill store', short: [`Added by ${e.shared_by_name || got.shared_by}`, got.store_author ? `published by ${got.store_author}` : ''].filter(Boolean).join(' · '), cls: 'skill-by' })
          : setRow({ title: 'Shared by', short: `${e.shared_by_name || got.shared_by} from ${e.from_agent_name || got.from_agent}`, cls: 'skill-by' }),
        setRow({ title: 'Id', short: got.name, cls: 'skill-id' }),
        setRow({ title: 'History', short: [day(got.shared_at), `version ${got.version || 1}`, (e.taken || []).length ? `taken by ${e.taken.length}` : 'not taken yet'].filter(Boolean).join(' · ') })),
      h('div', { class: 'st-content skill-content' },
        got.description ? h('p', {}, got.description) : '',
        h('pre', { class: 'skill-text' }, got.text)),
      e.may_unshare ? group('', { label: 'Unshare' }, actionRow({ title: 'Unshare', short: 'Agents that took a copy keep theirs.', label: 'Unshare', danger: true,
        btnCls: 'skill-unshare', onClick: async (ev) => {
          if (!await ask({ title: `Take ${readable(got.name)} out of the library?`, text: 'Agents that already took a copy keep theirs.', yes: 'Unshare', danger: true })) return;
          ev.target.disabled = true;
          const r = await api(`${PATH}/library/${sub(id)}/unshare`, { method: 'POST', body: {} }).catch(() => null);
          if (r && r.ok) { last = null; location.hash = HOME; return; }
          const out = r ? await r.json().catch(() => ({})) : {};
          msg.textContent = out.message || 'It could not be taken out just now.';
          ev.target.disabled = false;
        } })) : '',
      msg);
  });
}

// One wanted request: what, which agent, when and how many times, the agent's reason, and Done / Dismiss.
async function wantedOne(body, id, wide, alive) {
  const box = h('section', { class: 'skill-one wanted-one', 'aria-label': 'Wanted' }, loading('rows', 3));
  body.replaceChildren(blocks(h('div', { class: 'skill-wrap' }, backLink(wide, WANTS, 'Wanted') || '', box)));
  const w = (await wantedList()).find((x) => x.id === id);
  if (!alive()) return;
  if (!w) { box.replaceChildren(h('p', { class: 'none' }, 'This request is not open any more.')); return; }
  const msg = h('p', { class: 'when', role: 'status' });
  async function settle(ev, how, question) {
    if (question && !await ask(question)) return;
    ev.target.disabled = true;
    const r = await api(`${WANTED}/${sub(id)}/${how}`, { method: 'POST', body: {} }).catch(() => null);
    if (r && r.ok) { wantedN = null; location.hash = WANTS; return; }
    const out = r ? await r.json().catch(() => ({})) : {};
    msg.textContent = out.message || 'That could not be done just now.';
    ev.target.disabled = false;
  }
  box.replaceChildren(h('h2', { class: 'skill-name wanted-what' }, w.what, w.store ? h('span', { class: 'chip-tag on wanted-store' }, 'From the store') : '',
    w.again ? h('span', { class: 'chip-tag' }, 'Asked again') : ''),
    group('', { label: 'About this request' },
      setRow({ title: 'Agent', short: w.agent_name, cls: 'wanted-agent' }),
      setRow({ title: 'Asked', short: w.count > 1 ? `${w.count}×, first ${day(w.first_at)}, last ${day(w.last_at)}` : day(w.first_at), cls: 'wanted-asked' }),
      w.again ? setRow({ title: 'Asked again', short: 'It came up again after it was marked done.', cls: 'wanted-again' }) : null),
    w.why ? h('div', { class: 'st-content skill-content wanted-why' }, h('p', {}, w.why)) : '',
    // What the agent saw and did stays in view (privacy): one line.
    h('p', { class: 'when wanted-note' }, w.store ? `${w.agent_name} found this in the skill store and saw only its name and one line. Nothing was fetched.`
      : 'Nothing was fetched or changed.'),
    w.store ? group('', { label: 'In the store' }, openRow({ title: 'Open in the skill store', short: 'Read it before you add it.', href: storeHref(w.store), cls: 'skill-row wanted-open-store' })) : '',
    w.may_settle ? group('', { label: 'Settle' },
      actionRow({ title: 'Done', short: 'A skill or a tool covers it now.', label: 'Done', btnCls: 'wanted-done', onClick: (ev) => settle(ev, 'done') }),
      actionRow({ title: 'Dismiss', short: `Set it aside. ${w.agent_name} is told not to ask for it again.`, label: 'Dismiss', danger: true, btnCls: 'wanted-dismiss',
        onClick: (ev) => settle(ev, 'dismiss', { title: 'Dismiss this request?', text: 'It leaves this list. If the agent asks for the same thing again this month, it stays set aside.', yes: 'Dismiss', danger: true }) })) : '',
    msg);
}

// "2 shared": the value on Settings' Skills row (no agent's home is read for it). "· 1 wanted" when an agent was missing one.
export async function skillsSummary() {
  const [d, w] = await Promise.all([getJSON(`${PATH}?brief=1`), getJSON(`${WANTED}?brief=1`).catch(() => null)]);
  const shared = d.library ? `${d.library} shared` : 'None shared yet';
  return w && w.open ? `${shared} · ${w.open} wanted` : shared;
}
