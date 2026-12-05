// Settings › Skills (30 Nov): what each agent taught itself, and the household's shared skills library
// (gateway/skills_library.py, docs/skills.md). Your own agents' skills open in full; whoever manages Logos also sees
// the other agents' skill names, never their text. Share runs the privacy check first: blocked says which rule on
// which line and lets you edit; passed shows the exact text for a last yes. Agents search the library before
// writing a skill of their own, and take a copy that is then theirs.
// One line a skill (3 Dec): its name in words ("Birthday management", not "birthday-management") and a short
// status; the line opens its own page with everything else (its id, who made it, its text) and its actions.
// Wanted (5 Dec, gateway/skills_wanted.py): what an agent said it had no tool and no skill for, one line each, first on
// the page when there is any; its own page has when and how many times, the agent's reason (its own people only), and
// Done / Dismiss.
// Skill store (5 Dec, gateway/skills_store.py, skill-store.js): a public catalogue people browse and add from; a line on
// this page opens it. A request an agent made for a store skill says so under Wanted and opens that skill there.
import { h, api, getJSON, when, loading, emptyState, ask } from './util.js';
import { setRow, intro, group, actionRow, openRow, blocks, block, slot } from './setting.js';
import { storePage, storeHref, STORE } from './skill-store.js';

const PATH = '/api/v2/skills';
const WANTED = `${PATH}/wanted`;
const HREF = '#/settings/skills';
let last = null;                                  // the list, kept for a skill's page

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
  if (kind === 'store') return 'Skill store';
  if (!name) return 'Skills';
  if (kind === 'wanted') return 'Wanted';
  return readable(kind === 'shared' ? name.replace(/-[0-9a-f]{6}$/, '') : name);
}

// Where a skill's own page goes back to on a phone: a store skill to the store, anything else to Skills.
export function skillBack(part) {
  const [kind, name] = decodeURIComponent(part || '').split('~');
  return kind === 'store' && name ? { back: STORE, backLabel: 'Skill store' } : { back: HREF, backLabel: 'Skills' };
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
// The row's one line: shared or from the library, and how many times it was loaded.
const statusOf = (s) => [s.shared_id ? 'Shared' : '', s.library_id ? 'From the library' : '', loadedOf(s)]
  .filter(Boolean).join(' · ');

const tags = (s) => [s.shared_id ? h('span', { class: 'chip-tag on' }, 'Shared') : null,
  s.library_id ? h('span', { class: 'chip-tag' }, 'From the library') : null].filter(Boolean);

export function skillsPage(body, part, wide) {
  let alive = true;
  const [kind, ...rest] = decodeURIComponent(part || '').split('~');
  const stop = () => { alive = false; };
  if (part && kind === 'store') { storePage(body, rest.join('~'), wide, () => alive); return stop; }
  if (part && kind === 'shared') { libraryOne(body, rest.join('~'), wide, () => alive); return stop; }
  if (part && kind === 'wanted') { wantedOne(body, rest.join('~'), wide, () => alive); return stop; }
  if (part && kind) { skillOne(body, kind, rest.join('~'), wide, () => alive); return stop; }
  const list = slot(loading('rows', 4));
  body.replaceChildren(blocks({ cls: 'skills', attrs: { 'aria-label': 'Skills' } },
    intro({ title: 'Skills', short: 'What the agents taught themselves, to do it again.',
      more: 'What the agents taught themselves, to do something again the same way. Share one and it goes into the household’s library: every agent looks there before writing a skill of its own.' }),
    ...list.nodes));
  Promise.all([getJSON(PATH), wantedList(), getJSON(`${PATH}/store?brief=1`).catch(() => null)])
    .then(([d, wanted, store]) => { if (alive) { last = d; draw(list, d, wanted, store); } })
    .catch(() => list.fill(h('p', { class: 'none' }, 'The skills could not be loaded just now.')));
  return stop;
}

// What the agents were missing; [] when it cannot be read (the page then shows the rest as before).
const wantedList = () => getJSON(WANTED).then((w) => (w && w.wanted) || []).catch(() => []);

function draw(list, d, wanted = [], store = null) {
  const lib = d.library || [];
  const libRows = lib.length ? lib.map((e) => openRow({ title: readable(e.name), href: sharedHref(e.id), cls: 'skill-row', attrs: { 'data-shared': e.id },
    short: [e.store ? `From the skill store, added by ${e.shared_by_name}` : `Shared by ${e.shared_by_name}`, e.household_name, day(e.shared_at)].filter(Boolean).join(' · ') }))
    : [h('p', { class: 'none' }, 'Nothing shared yet. Open one of your agents’ skills and press Share.')];
  const groups = (d.agents || []).map((a) => {
    const mine = (d.skills || []).filter((s) => s.agent === a.name);
    let rows;
    if ((d.unreadable || []).includes(a.name)) rows = [h('p', { class: 'none' }, `${a.display_name}’s skills could not be read just now.`)];
    else if (!mine.length) rows = [h('p', { class: 'none' }, 'No skills of its own yet.')];
    else {
      rows = mine.map((s) => (s.readable
        ? openRow({ title: readable(s.name), short: statusOf(s), href: skillHref(s.agent, s.name), cls: 'skill-row', attrs: { 'data-skill': `${s.agent}~${s.name}` } })
        : setRow({ title: readable(s.name), short: statusOf(s), cls: 'skill-row locked', attrs: { 'data-skill': `${s.agent}~${s.name}` } })));
    }
    return group(`${a.display_name}${a.yours ? '' : ' · names only'}`, { cls: 'skills-agent', label: a.display_name, attrs: { 'data-agent': a.name } }, ...rows);
  });
  const wantRows = wanted.map((w) => openRow({ title: w.what, href: wantedHref(w.id), cls: 'skill-row skill-wanted', attrs: { 'data-wanted': w.id },
    short: [w.agent_name, w.store ? 'from the store' : '', asked(w), w.again ? 'asked again' : ''].filter(Boolean).join(' · ') }));
  const want = wantRows.length ? [group('Wanted', { cls: 'skills-wanted', label: 'Wanted', note: 'What an agent was asked for and had no skill for.' }, ...wantRows)] : [];
  // The store: a line for everyone when one is set; when none is, only for who could set one up or add from it.
  const shop = store && (store.set || store.may_add) ? [group('', { cls: 'skills-store', label: 'Skill store' },
    openRow({ title: 'Skill store', href: STORE, cls: 'skill-row skills-store-row',
      short: store.set ? 'Browse skills other people published, and add one to your library.' : 'None set up yet.',
      value: store.set && store.count ? `${store.count}` : '' }))] : [];
  if (!groups.length && !lib.length && !want.length && !shop.length) {
    list.fill(emptyState({ icon: 'bulb', heading: 'No skills yet', text: 'An agent writes a skill when it works out how to do something it will do again.' }));
    return;
  }
  list.fill(...want, ...shop, group('Shared with the household', { cls: 'skills-library', label: 'Shared with the household' }, ...libRows), ...groups);
}

const backLink = (wide) => (wide ? h('a', { href: HREF, class: 'st-back skills-back' }, '‹ All skills') : null);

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
          if (r && r.ok) { last = null; location.hash = HREF; return; }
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
  body.replaceChildren(blocks(h('div', { class: 'skill-wrap' }, backLink(wide) || '', box)));
  const w = (await wantedList()).find((x) => x.id === id);
  if (!alive()) return;
  if (!w) { box.replaceChildren(h('p', { class: 'none' }, 'This request is not open any more.')); return; }
  const msg = h('p', { class: 'when', role: 'status' });
  async function settle(ev, how, question) {
    if (question && !await ask(question)) return;
    ev.target.disabled = true;
    const r = await api(`${WANTED}/${sub(id)}/${how}`, { method: 'POST', body: {} }).catch(() => null);
    if (r && r.ok) { location.hash = HREF; return; }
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
    h('p', { class: 'when wanted-note' }, w.store ? `${w.agent_name} found this in the skill store and asked for it. It saw the name and one line, not the skill; nothing was fetched or changed.`
      : `${w.agent_name} had no tool and no skill for this, and the household’s library had none. Nothing was fetched or changed.`),
    w.store ? group('', { label: 'In the store' }, openRow({ title: 'Open in the skill store', short: 'Read it there, then add it to your library or not.', href: storeHref(w.store), cls: 'skill-row wanted-open-store' })) : '',
    w.may_settle ? group('', { label: 'Settle' },
      actionRow({ title: 'Done', short: 'A skill or a tool covers it now.', label: 'Done', btnCls: 'wanted-done', onClick: (ev) => settle(ev, 'done') }),
      actionRow({ title: 'Dismiss', short: `Set it aside. ${w.agent_name} is told not to ask for it again.`, label: 'Dismiss', danger: true, btnCls: 'wanted-dismiss',
        onClick: (ev) => settle(ev, 'dismiss', { title: 'Dismiss this request?', text: 'It leaves this list. If the agent asks for the same thing again this month, it stays set aside.', yes: 'Dismiss', danger: true }) })) : '',
    msg);
}

// "2 shared": the row's value in Settings (no agent's home is read for it). "· 1 wanted" when an agent was missing one.
export async function skillsSummary() {
  const [d, w] = await Promise.all([getJSON(`${PATH}?brief=1`), getJSON(`${WANTED}?brief=1`).catch(() => null)]);
  const shared = d.library ? `${d.library} shared` : 'None shared yet';
  return w && w.open ? `${shared} · ${w.open} wanted` : shared;
}
