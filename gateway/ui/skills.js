// Settings › Skills (30 Nov): what each agent taught itself, and the household's shared skills library
// (gateway/skills_library.py, docs/skills.md). Your own agents' skills open in full; whoever manages Logos also sees
// the other agents' skill names, never their text. Share runs the privacy check first: blocked says which rule on
// which line and lets you edit; passed shows the exact text for a last yes. Agents search the library before
// writing a skill of their own, and take a copy that is then theirs.
// One line a skill (Greg, 3 Dec): its name in words ("Birthday management", not "birthday-management") and a short
// status; the line opens its own page with everything else (its id, who made it, its text) and its actions.
import { h, api, getJSON, when, loading, emptyState, ask } from './util.js';
import { setRow, intro, group, actionRow, openRow } from './setting.js';

const PATH = '/api/v2/skills';
const HREF = '#/settings/skills';
let last = null;                                  // the list, kept for a skill's page

const day = (ts) => (ts ? when(ts) : '');
const sub = (s) => encodeURIComponent(s);
export const skillHref = (agent, name) => `${HREF}/${sub(`${agent}~${name}`)}`;
const sharedHref = (id) => `${HREF}/${sub(`shared~${id}`)}`;

// "birthday-management" → "Birthday management": a skill's name as people read it (its id stays on its page).
export function readable(name) {
  const t = String(name || '').replace(/[-_]+/g, ' ').replace(/\s+/g, ' ').trim();
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : '';
}

// The skill's name in words, from the address's last part: the phone's top bar shows it.
export function skillTitle(part) {
  const [kind, name] = decodeURIComponent(part || '').split('~');
  if (!name) return 'Skills';
  return readable(kind === 'shared' ? name.replace(/-[0-9a-f]{6}$/, '') : name);
}

// Facts, not judgements (Greg, 3 Dec): how many times and when, from the agent's chat history and hermes's own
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
  if (part && kind === 'shared') { libraryOne(body, rest.join('~'), wide, () => alive); return stop; }
  if (part && kind) { skillOne(body, kind, rest.join('~'), wide, () => alive); return stop; }
  const list = h('div', { class: 'skills-list' }, loading('rows', 4));
  body.replaceChildren(h('section', { 'aria-label': 'Skills', class: 'skills' },
    intro({ title: 'Skills', short: 'What the agents taught themselves, to do it again.',
      more: 'What the agents taught themselves, to do something again the same way. Share one and it goes into the household’s library: every agent looks there before writing a skill of its own.' }),
    list));
  getJSON(PATH).then((d) => { if (alive) { last = d; draw(list, d); } })
    .catch(() => list.replaceChildren(h('p', { class: 'none' }, 'The skills could not be loaded just now.')));
  return stop;
}

function draw(list, d) {
  const lib = d.library || [];
  const libRows = lib.length ? lib.map((e) => openRow({ title: readable(e.name), href: sharedHref(e.id), cls: 'skill-row', attrs: { 'data-shared': e.id },
    short: [`Shared by ${e.shared_by_name}`, day(e.shared_at)].filter(Boolean).join(' · ') }))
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
  if (!groups.length && !lib.length) {
    list.replaceChildren(emptyState({ icon: 'bulb', heading: 'No skills yet', text: 'An agent writes a skill when it works out how to do something it will do again.' }));
    return;
  }
  list.replaceChildren(group('Shared with the household', { cls: 'skills-library', label: 'Shared with the household' }, ...libRows), ...groups);
}

const backLink = (wide) => (wide ? h('a', { href: HREF, class: 'st-back skills-back' }, '‹ All skills') : null);

async function listing() {
  if (!last) last = await getJSON(PATH).catch(() => null);
  return last;
}

// One of your own agents' skills: its text, and Share.
async function skillOne(body, agent, name, wide, alive) {
  const box = h('section', { class: 'skill-one', 'aria-label': readable(name) }, loading('rows', 3));
  body.replaceChildren(h('div', { class: 'skill-wrap' }, backLink(wide) || '', box));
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
  body.replaceChildren(h('div', { class: 'skill-wrap' }, backLink(wide) || '', box));
  Promise.all([listing(), getJSON(`${PATH}/library/${sub(id)}`).catch(() => null)]).then(([d, got]) => {
    if (!alive()) return;
    if (!got) { box.replaceChildren(h('p', { class: 'none' }, 'This skill is not in the library any more.')); return; }
    const e = ((d && d.library) || []).find((x) => x.id === id) || {};
    const msg = h('p', { class: 'when', role: 'status' });
    box.replaceChildren(h('h2', { class: 'skill-name' }, readable(got.name), h('span', { class: 'chip-tag on' }, 'Shared')),
      group('', { label: 'About this skill' },
        setRow({ title: 'Shared by', short: `${e.shared_by_name || got.shared_by} from ${e.from_agent_name || got.from_agent}`, cls: 'skill-by' }),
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

// "2 shared": the row's value in Settings (no agent's home is read for it).
export async function skillsSummary() {
  const d = await getJSON(`${PATH}?brief=1`);
  return d.library ? `${d.library} shared` : 'None shared yet';
}
