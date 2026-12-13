// Routines (7 Dec, from the owner's phone): "When I go to a routine page I expect to be able to create routines,
// assess which ones exist so far and edit them if I need. Going to the routines page of a specific agent seems like the
// wrong way round." So one page with every routine the person may see, across agents, grouped by how it starts ("When
// you say", "At a time"), with a filter by agent; one New routine button; each routine a card that says what it does,
// who does it and how its last run went, its switch on the right, and a tap opens it.
// Whose routines: the Activity timeline's rule, decided by the server (GET /api/v2/routines, gateway/routines_api.py
// handle_all): your own agent's, the household agent's, and other people's only as an admin, then read only and
// without anything they chose (names, phrases, words). Changes go through each agent's own routes, as before.
// The spoken ones open in the builder (routines.js); a timed one opens in a sheet: a built-in one's times, or how to
// change one you asked the agent for. Old addresses (#/agents/<agent>) come here filtered to that agent (app.js).
// 7 Dec, from the phone ("When you say and At a time should be collapsible or better searchable on mobile"): a search
// over every card's words (name, phrase, time, what it does, who), and each group folds to its heading and count; how
// you left them is kept on this device. A search opens both and hides a group with nothing that matches. The phone's
// round + moves where you hold and drag it, as the Calendar's (add-move.js).
// 7 Dec: a routine someone asked the agent for opens in a sheet to change: its name, when, what it does, Run now,
// Pause, Delete (it said "ask the agent" before). The household agent's routines are changed only by a household admin
// (``editable`` from the server, which checks each change again: dashboard_api.may_change_routines); its other people
// see them, read only.
// 7 Dec ("an easy way for users to see what the automatically understood commands that Logos can achieve are ... user
// modifiable"): a third group between the two, Ready-made (it said Built in until 7 Dec): what the agent does at once
// by itself and the household's own wordings of it (built-in.js). It is the household's, so the agent filter leaves it
// as it is. #/agents?section=ready-made (or the older section=built-in) opens the page there.
// 7 Dec: the household's quick commands are rows of When you say, whose "Household"; #/agents?section=said opens the
// page there (Settings' "Commands and wordings" row and a command's own page link to it). The page never says "quick command".
// 7 Dec ("listing it out on desktop looks awful with all these pills"): on a wide screen each section is one list of
// rows in columns (switch, name, when, what it does, whose agent, last run), no pills; on a phone the cards stay, with
// whose and the last run as one muted line. Logos's upkeep jobs fold away at the end of At a time.
// 13 Dec (the redesign in docs/routines.md): tabs Routines / Ready-made / History; one Whose select in place of the chips;
// every routine of every kind one sentence (what starts it, the steps, the agent's step last), its state from the last
// three runs, Test (Run now for a timed one); an alert row for failures a later good run hides; History of every run.
// 10 Dec: "Posts in" on each job that says something in its person's chat (in the sheet a tap opens): the main chat, a
// conversation of that chat by its title, or a new one with a title. It was asked of the agent before. Changed at
// once (POST …/jobs/<id>/place), for an agent with one person's chat; docs/agent-jobs.md "Where a job speaks".
import { h, api, getJSON, loading, emptyState, ask, formSheet, sheet, icon, ICONS } from './util.js';
import { toggle, setRow, valueButton } from './setting.js';
import { builderHref, takeSaved, chipText, stepIcon, testRoutine, dayTime, DAYS } from './routines.js';
import { movableAdd } from './add-move.js';
import { builtInItems, quickItems, understoodUrl } from './built-in.js';
import { heardSheet, leftSheet } from './quick-commands.js';

export { dayTime };
// The jobs behind each built-in routine (gateway/routines_api.py BUILT_IN_JOBS), and every job that is part of one:
// those are shown as the built-in card, not again on their own.
const BUILT_IN_JOBS = { briefing: ['morning-briefing', 'morning-briefing-weekend'], digest: ['weekly-digest'], changes: ['changes-daily', 'changes-week'] };
// Every job of a built-in routine that says something (the briefing's, and the plain one sent when it failed): "Posts
// in" moves them together.
const BUILT_IN_SPEAKS = { briefing: ['morning-briefing', 'morning-briefing-weekend', 'morning-briefing-check', 'morning-briefing-weekend-check'],
  digest: ['weekly-digest'], changes: ['changes-daily', 'changes-week', 'changes-check'] };
const PART_OF_BUILT_IN = new Set(['morning-briefing', 'morning-briefing-check', 'morning-briefing-weekend',
  'morning-briefing-weekend-check', 'weekly-digest', 'changes-daily', 'changes-week', 'changes-check']);

// ── times, always 24-hour (7 Dec: "07:00", "10am" and "next 10:00" were on one screen) ──────────────

const two = (n) => String(n).padStart(2, '0');
// "10am", "6:30 pm" -> "10:00", "18:30".
const h24 = (s) => s.replace(/\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?\b/gi, (_, hr, mn, ap) =>
  `${two((Number(hr) % 12) + (ap.toLowerCase() === 'p' ? 12 : 0))}:${mn || '00'}`);
// When a job runs, in words: Logos's own as cron, the agent's own as it wrote them ("every day at 10am").
export function schedule(s) {
  s = String(s || '').trim();
  if (/^once at /.test(s)) { const d = new Date(s.slice(8).replace(' ', 'T')); return Number.isNaN(d.getTime()) ? h24(s) : `Once, ${dayTime(d)}`; }
  const m = s.match(/^(\S+) (\S+) \* \* (\S+)$/);
  if (!m) {
    const t = h24(s).replace(/^every day at /i, 'Daily ').replace(/^every weekday at /i, 'Weekdays ')
      .replace(/^every (sun|mon|tues|wednes|thurs|fri|satur)day at /i, (_, d) => `${d.charAt(0).toUpperCase()}${d.slice(1).toLowerCase()}days `);
    return t.charAt(0).toUpperCase() + t.slice(1);
  }
  const [, min, hour, dow] = m;
  if (min === '*' && hour === '*') return 'Every minute';
  if (/^\*\/\d+$/.test(min) && hour === '*') return `Every ${min.slice(2)} minutes`;
  // An agent's own minutes (its time slot, gateway/agent_slots.py): "5,20,35,50" is every 15 minutes from :05.
  const list = min.split(',').map(Number);
  if (hour === '*' && list.length > 1 && list.every((v, i) => Number.isInteger(v) && (i === 0 || v - list[i - 1] === list[1] - list[0]))
      && list[list.length - 1] + (list[1] - list[0]) === 60 + list[0]) {
    return `Every ${list[1] - list[0]} minutes, from :${two(list[0])}`;
  }
  if (hour === '*') return /^\d+$/.test(min) ? `Hourly at :${two(min)}` : 'Hourly';
  // 7 Dec review: anything past one plain time on plain days ("*/2", "9,18", "mon", "1-3") shows as written.
  if (!/^\d+$/.test(hour) || !/^\d+$/.test(min)) return s;
  const at = `${two(hour)}:${two(min)}`;
  const named = { '1-5': 'Weekdays', '0,6': 'Weekends', '6,0': 'Weekends' };
  if (dow === '*') return `Daily ${at}`;
  if (named[dow]) return `${named[dow]} ${at}`;
  if (/^[0-7]$/.test(dow)) return `${DAYS[Number(dow) % 7]}s ${at}`;
  if (/^[0-7](,[0-7])+$/.test(dow)) return `${dow.split(',').map((d) => DAYS[Number(d) % 7].slice(0, 3)).join(', ')} ${at}`;
  return s;
}
// The times the Routines page sets on a routine someone asked for (editJob): a cron line, or once at a moment.
const REPEATS = [['daily', 'Every day'], ['weekdays', 'Weekdays'], ['weekends', 'Weekends'],
  ...[1, 2, 3, 4, 5, 6, 0].map((d) => [`dow-${d}`, `${DAYS[d]}s`]), ['once', 'Once']];
const isoDay = (d) => `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
export function whenOf(s) {
  s = s || {};
  // As the agent's clock says it, like a cron line's time: the agent reads the time sent back on its own clock.
  const at = s.kind === 'once' && String(s.run_at || '').match(/^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})/);
  if (at) return { repeat: 'once', time: `${at[2]}:${at[3]}`, date: at[1] };
  const m = s.kind === 'cron' && String(s.expr || '').match(/^(\d{1,2}) (\d{1,2}) \* \* (\S+)$/);
  if (m) {
    const time = `${two(m[2])}:${two(m[1])}`;
    const dow = { '*': 'daily', '1-5': 'weekdays', '0,6': 'weekends', '6,0': 'weekends' }[m[3]]
      || (/^[0-7]$/.test(m[3]) ? `dow-${Number(m[3]) % 7}` : '');
    if (dow) return { repeat: dow, time, date: '' };
  }
  return { repeat: 'custom', time: '', date: '' };
}
export function cronOf(repeat, time) {
  const [hh, mm] = String(time || '09:00').split(':').map(Number);
  const dow = repeat === 'daily' ? '*' : repeat === 'weekdays' ? '1-5' : repeat === 'weekends' ? '0,6' : repeat.slice(4);
  return `${mm} ${hh} * * ${dow}`;
}
// A job someone asked for is named by the agent ("daily-question"): shown as words.
const named = (j) => (j.managed || !j.name ? j.label : (j.label || j.name).replace(/[-_]+/g, ' ').replace(/^./, (c) => c.toUpperCase()));

// How the last run went: { state: done | failed | started | none, at: Date | null }.
function jobLast(jobs) {
  const ran = jobs.filter((j) => j.last_run).map((j) => ({ j, d: new Date(j.last_run) })).filter((x) => !Number.isNaN(x.d.getTime()));
  if (!ran.length) return { state: 'none', at: null };
  const top = ran.sort((a, b) => b.d - a.d)[0];
  return { state: top.j.last_ok ? 'done' : 'failed', at: top.d };
}
function runLast(run) {
  if (!run) return { state: 'none', at: null };
  const out = (run.steps || []).map((s) => s.outcome);
  const state = out.some((o) => o === 'failed' || o === 'skipped') ? 'failed' : out.some((o) => o === 'parked') ? 'waiting' : out.every((o) => o === 'done' || o === 'handed') ? 'done' : 'started';
  return { state, at: new Date((run.at || 0) * 1000) };
}
const hasBad = (run) => (run.steps || []).some((s) => s.outcome === 'failed' || s.outcome === 'skipped');
// How a routine is doing, from its last three runs, not only the newest (13 Dec: one good run hid a failure before it):
// { state: done | failed | partial | waiting | started | none, at, bad, n }. "partial": the newest went well, one of the
// three before did not. The row, the alert and History all read it here.
export function runState(runs) {
  const rs = (runs || []).filter(Boolean).slice(0, 3);
  if (!rs.length) return { state: 'none', at: null, bad: 0, n: 0 };
  const newest = runLast(rs[0]);
  const bad = rs.filter(hasBad).length;
  const reason = ((rs.find(hasBad) || { steps: [] }).steps.find((s) => s.outcome === 'failed' || s.outcome === 'skipped') || {}).reason || '';
  return { ...newest, state: bad && newest.state !== 'failed' ? 'partial' : newest.state, bad, n: rs.length, why: reason ? reason.charAt(0).toUpperCase() + reason.slice(1) : '' };
}
const LAST_WORD = { done: 'Done', failed: 'Failed', started: 'Started', waiting: 'Waits for the model' };
// "Done 21 Nov 07:00" inside a sentence: its first letter only (7 Dec: it said "nov").
const lower = (t) => t.charAt(0).toLowerCase() + t.slice(1);
function statusWords(l) {
  if (l.state === 'none') return 'Not run yet';
  if (l.state === 'paused') return 'Paused';
  if (l.state === 'partial') return `${l.bad} of ${l.n} failed`;
  return l.state === 'waiting' ? LAST_WORD.waiting : `${LAST_WORD[l.state]} ${dayTime(l.at)}`;
}
const lastWords = statusWords;

async function send(method, url, payload) {
  const r = await api(url, { method, body: payload }).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  return { ok: !!(r && r.ok), status: r ? r.status : 0, out };
}
const agentPath = (a) => `/api/v2/agents/${encodeURIComponent(a.name)}`;

// ── the page ─────────────────────────────────────────────────────────────────────────────────

const TABS = [['routines', 'Routines'], ['ready-made', 'Ready-made'], ['history', 'History']];
const ALL = '__all';                                  // Whose: everyone's, as an admin sees them
const PHONE = '(max-width: 599px)';
const FIRST = 5;                                      // a phone shows this many of a group, then "Show all"
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
const KIND_WORD = { timer: 'Timer', wait: 'Wait', say: 'Say', scene: 'Scene', lights: 'Lights', list_add: 'List', ask_agent: 'Ask' };

export async function routinesHome(root) {
  let alive = true, data = null;
  const query = () => new URLSearchParams(location.hash.split('?')[1] || '');
  const wantsTime = query().get('new') === 'time';     // the builder's "At a time" comes here: the sheet opens for that agent
  let only = wantsTime ? '' : query().get('agent') === 'all' ? ALL : query().get('agent') || '';
  let tab = TABS.some(([k]) => k === query().get('tab')) ? query().get('tab') : 'routines';
  let onlyProblems = false;
  const expanded = new Set();                          // groups a phone has opened to all of them
  const note = h('p', { class: 'when rc-note', role: 'status' });
  const say = (t) => { note.textContent = t; };
  // The card just saved says so for a few seconds, where you are (the line above may be scrolled away; 7 Dec).
  let justSaved = '', savedTimer = 0;
  const markSaved = (key) => {
    justSaved = key; draw();
    clearTimeout(savedTimer);
    savedTimer = setTimeout(() => { justSaved = ''; if (alive) draw(); }, 4000);
  };
  // One New routine: at the head of the page on a computer; on a phone a round button over the bottom corner, in
  // reach of the thumb, as the Calendar's Add (calendar.css).
  const newBtn = h('button', { type: 'button', class: 'btn rc-new', 'aria-label': 'New routine', title: 'New routine' },
    icon(ICONS.plus), h('span', { class: 'rc-new-word' }, 'New routine'));
  const stillAdd = movableAdd(newBtn, 'routines');               // before the click below, so the release after a hold opens nothing
  newBtn.addEventListener('click', () => chooseKind());
  // Routines / Ready-made / History, as the Models page's segments; where you are is kept in the address.
  const tabBar = h('div', { class: 'act-range rc-tabs', role: 'group', 'aria-label': 'Show' });
  const whose = h('select', { class: 'rc-whose', 'aria-label': 'Whose routines',
    onchange: () => { only = whose.value; sync(); draw(); } });
  const whoseBox = h('label', { class: 'rc-whose-box' }, h('span', { class: 'sr' }, 'Whose routines'), whose);
  let words = '';
  const search = h('input', { type: 'search', class: 'rc-search', placeholder: 'Search routines', 'aria-label': 'Search routines',
    autocomplete: 'off', enterkeyhint: 'search', oninput: () => { words = search.value.trim().toLowerCase(); draw(); } });
  const list = h('div', { class: 'rc-lists' }, loading('cards', 3));
  const sync = () => history.replaceState(history.state, '', `#/agents${[tab !== 'routines' ? `tab=${tab}` : '', only ? `agent=${only === ALL ? 'all' : encodeURIComponent(only)}` : ''].filter(Boolean).map((q, i) => `${i ? '&' : '?'}${q}`).join('')}`);
  // What Logos understands by itself (Ready-made): asked beside the routines; the page does without it if it fails.
  // Someone who manages several households picks whose (7 Dec); the choice is kept on this device. One no longer
  // theirs is refused by the server, and the page falls back to their own.
  const HH_KEY = 'logos.routines.household';
  let built = null;
  const understoodFor = (hid) => getJSON(understoodUrl(hid)).catch(() => (hid ? getJSON(understoodUrl('')) : null)).catch(() => null);
  // #/agents?…&household=<id> (a household phrase's page going back, 7 Dec): that one, kept as the choice.
  const askedHh = query().get('household') || '';
  if (askedHh) try { localStorage.setItem(HH_KEY, askedHh); } catch (e) { /* no memory: this visit only */ }
  const understood = understoodFor(askedHh || localStorage.getItem(HH_KEY) || '');
  // #/agents?section=…: that section open and in view, once (built-in is Ready-made's older name).
  let toSection = { said: 'said', 'ready-made': 'built', 'built-in': 'built' }[query().get('section')] || '';
  if (toSection === 'built') tab = 'ready-made';
  root.replaceChildren(h('div', { class: 'page rc-page' },
    h('header', { class: 'rc-head' }, h('h1', {}, 'Routines'), newBtn), tabBar, h('div', { class: 'rc-tools' }, search, whoseBox), note, list));
  const done = () => { alive = false; stillAdd(); };

  try { data = await getJSON('/api/v2/routines'); } catch (e) {
    list.replaceChildren(h('div', { class: 'notice' }, 'Routines could not be loaded just now.'));
    return done;
  }
  built = await understood;
  if (!alive) { stillAdd(); return () => {}; }
  // Yours first (your own agent, then the household's), then those you see as an admin.
  const order = (a) => (a.yours ? (a.household ? 1 : 0) : 2);
  const agents = (data.agents || []).sort((x, y) => order(x) - order(y) || x.display_name.localeCompare(y.display_name));
  if (only && only !== ALL && !agents.some((a) => a.name === only)) only = '';
  if (only === ALL && !agents.some((a) => !a.yours)) only = '';
  const mine = agents.filter((a) => a.editable);           // whose routines this person may change
  // Mine and household (yours, and the household agent's), one agent, or (for an admin) everyone's.
  const shownAgents = () => (only === ALL ? agents : only ? agents.filter((a) => a.name === only) : agents.filter((a) => a.yours));
  // "<agent>" under a routine's name only when the list shows more than one agent's.
  const several = () => shownAgents().length > 1;

  // The agent a new routine is for: the one filtered to when it is yours, else your own, else the household's.
  const hearer = () => {
    const f = agents.find((a) => a.name === only && a.editable && a.spoken_ok);
    return f || mine.find((a) => !a.household && a.spoken_ok) || mine.find((a) => a.spoken_ok) || null;
  };

  // ── rows (a card on a phone) ──
  // { key, agent, name, trigger: { glyph, text }, steps: [{ glyph, text, ask }], when, does (words, for the search), who, last, note,
  //   on (null: no switch), flip(on), open() or href, cls, again, conflict, tag, test: { word, off, run() } }
  // A row of Ready-made has no `trigger`: its when and does are plain columns. `again`: the same routine as the row
  // above, of another agent, so its name is left out of view (kept for screen readers and the search).
  const bit = (glyph, text, cls = '') => h('span', { class: `rc-bit${cls ? ` ${cls}` : ''}` }, stepIcon(glyph), h('span', { class: 'rc-bit-text' }, text));
  const arrow = () => h('span', { class: 'rc-arrow', 'aria-hidden': 'true' }, '→');
  function card(it) {
    const opener = it.href ? h('a', { class: 'rc-open', href: it.href }) : h('button', { type: 'button', class: 'rc-open', onclick: it.open });
    const l = it.last;
    const saved = it.key === justSaved ? h('span', { class: 'rc-saved', role: 'status' }, 'Saved') : null;
    const who = it.who && several() ? h('span', { class: 'rc-who' }, it.who) : null;
    const cls = `card rc-card${it.on === false ? ' off' : ''}${it.cls ? ` ${it.cls}` : ''}${it.again ? ' rc-again' : ''}${it.trigger ? ' rc-sent' : ''}`;
    const attrs = { class: cls, 'data-key': it.key, 'data-agent': it.agent ? it.agent.name : null };
    let el;
    if (it.trigger) {
      // One sentence: what starts it, the steps, the agent's step last. Status and Test are one block at the end.
      const chain = [bit(it.trigger.glyph, it.trigger.text, 'rc-bit-trig')];
      for (const s of it.steps || []) chain.push(arrow(), bit(s.glyph, s.text, s.ask ? 'rc-bit-ask' : ''));
      opener.append(h('span', { class: 'rc-who-block' }, h('span', { class: 'rc-name' }, it.name), who),
        h('span', { class: 'rc-chain' }, ...chain, it.conflict ? h('span', { class: 'rc-conflict' }, it.conflict) : null));
      const status = l ? h('span', { class: `rc-last rc-last-${l.state}`, title: l.why || null }, statusWords(l))
        : it.note ? h('span', { class: 'rc-last rc-last-done' }, cap(it.note)) : null;
      const test = it.test ? h('button', { type: 'button', class: 'btn quiet small rc-test', disabled: it.test.off ? '' : null, title: it.test.off || null,
        'aria-label': `${it.test.word}: ${it.name}`, onclick: (e) => { e.stopPropagation(); it.test.run(e.currentTarget); } }, it.test.word) : null;
      el = h('article', attrs, opener, h('span', { class: 'rc-end' }, status, saved, test));
      if (it.tag) el.prepend(h('span', { class: 'rc-tag' }, it.tag));
    } else {
      // Ready-made: what it does and says, in plain columns.
      const end = [l ? h('span', { class: `rc-last rc-last-${l.state}` }, statusWords(l)) : null, it.note ? h('span', { class: 'rc-note-text' }, it.note) : null, saved].filter(Boolean);
      opener.append(...[h('span', { class: 'rc-name' }, it.name), h('span', { class: 'rc-when' }, it.when),
        it.does ? h('span', { class: 'rc-does', title: it.does }, it.does) : null,
        who || end.length ? h('span', { class: 'rc-meta' }, who, end.length ? h('span', { class: 'rc-end' }, ...end) : null) : null].filter(Boolean));     // (append prints a null)
      el = h('article', attrs, opener);
    }
    if (it.on !== null && it.on !== undefined) {
      const sw = toggle({ label: `${it.name}: on or off`, checked: it.on, onChange: async (on, e) => {
        e.target.disabled = true;
        say('Saving…');
        const m = await it.flip(on).catch(() => 'That did not save just now.');
        e.target.disabled = false;
        if (m) { e.target.checked = !on; say(m); return; }
        el.classList.toggle('off', !on);
        it.on = on;
        say(on ? `“${it.name}” is on.` : `“${it.name}” is off.`);
        draw();
      } });
      sw.classList.add('rc-switch');
      el.append(sw);
    }
    return el;
  }

  const whoName = (a) => a.display_name;
  // “tea time” +1: the first phrase and how many more.
  const phraseChip = (ps) => `${ps.length ? `“${ps[0]}”` : '…'}${ps.length > 1 ? ` +${ps.length - 1}` : ''}`;
  // What a routine's last runs say about it, as an alert would: the newest run with a step that did not go, and why.
  function failureOf(r, runs, n) {
    const run = (runs || []).find((x) => (x.steps || []).some((s) => s.outcome === 'failed' || s.outcome === 'skipped'));
    if (!run) return null;
    const i = run.steps.findIndex((s) => s.outcome === 'failed' || s.outcome === 'skipped');
    const st = run.steps[i];
    const known = (r.steps || []).length === run.steps.length && (run.at || 0) >= (r.changed || 0);        // the steps it ran, not since changed
    const step = known ? chipText(r.steps[i], n) : (KIND_WORD[st.kind] || 'A step');
    const at = new Date((run.at || 0) * 1000);
    return { at, run: run.id, text: `${step} ${st.outcome === 'skipped' ? 'was not done' : 'failed'} ${dayTime(at)}${st.reason ? `. ${cap(st.reason)}.` : '.'}`, why: st.reason ? cap(st.reason) : '' };
  }
  const clash = (c) => (c.kind === 'household' ? `Same words as a household phrase: “${c.phrase}”. This one is done.`
    : c.kind === 'list' ? `Same words as changing a list: “${c.phrase}”. This one is done.` : `“${c.phrase}” sounds like a light command. This one is done.`);
  function spokenItems(a) {
    return (a.spoken || []).map((r) => {
      const runs = r.recent || (r.last ? [r.last] : []);
      if (!a.yours) {
        // An admin's view of someone else's: whether it is on, the kinds of its steps, how it last went. Nothing more.
        const kinds = [...new Set((r.steps || []).map((s) => KIND_WORD[s.kind] || 'Step'))];
        return { key: `say:${a.name}:${r.id}`, agent: a, name: `A routine of ${whoName(a)}`, trigger: { glyph: 'mic', text: 'Their own phrase' },
          steps: kinds.map((k) => ({ glyph: 'say', text: k })), when: 'Their own phrase', does: kinds.join(' · '),
          who: whoName(a), last: runState(runs), on: null, cls: 'rc-theirs rc-unnamed',
          open: () => theirs(a), enabled: r.enabled };
      }
      const steps = (r.steps || []).map((s) => ({ glyph: s.kind, text: chipText(s, whoName(a)), ask: s.kind === 'ask_agent' }));
      const ps = (r.trigger || {}).phrases || [];
      const lastState = r.enabled ? runState(runs) : { state: 'paused', at: null };
      const fail = failureOf(r, runs, whoName(a));
      const base = { key: `say:${a.name}:${r.id}`, agent: a, name: r.name, trigger: { glyph: 'mic', text: phraseChip(ps) }, steps,
        when: ps.map((p) => `“${p}”`).join(' or '), does: steps.map((s) => s.text).join(' · '), who: whoName(a), last: lastState, runs, enabled: r.enabled,
        conflict: ((r.clashes || [])[0] && clash(r.clashes[0])) || '' };
      if (!a.editable) {
        return { ...base, on: null, cls: r.enabled ? '' : 'off', open: () => readOnly(a, r.name, [`When you say ${base.when}.`, `${base.does}.`, r.enabled ? 'On.' : 'Off.']) };
      }
      const at = a.name;
      return { ...base, href: builderHref(at, r.id), on: r.enabled,
        test: { word: 'Test', off: r.enabled ? '' : 'Turn it on to test it',
          run: () => testRoutine({ agent: at, id: r.id, name: r.name, steps: r.steps, who: whoName(a), onDone: reload }) },
        alert: fail ? { ...fail, name: r.name, href: builderHref(at, r.id, '', fail.run) } : null,
        flip: async (on) => {
          const { ok, out } = await send('PUT', `${agentPath(a)}/routines/spoken/${encodeURIComponent(r.id)}`, { enabled: on });
          if (ok) r.enabled = on;
          return ok ? '' : (out.message || 'That did not save just now.');
        } };
    });
  }

  // A job's last run, as the row and the alert say it: no reason is kept for a job here (its sheet has the rest).
  const jobAlert = (name, last, open) => (last && last.state === 'failed' ? { at: last.at, name, text: `Did not run well ${dayTime(last.at)}.`, open } : null);
  // Run now (a job's Test): in the next minute, the answer in its chat.
  const runNow = (a, id) => async () => {
    const r = await api(`${agentPath(a)}/jobs/${id}/run`, { method: 'POST' }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    say(r && r.ok ? `${whoName(a)} runs it in the next minute; the answer is in its chat.` : (out.message || 'That did not work just now.'));
  };
  function timedItems(a) {
    const t = a.timed || {}, B = t.built_in || {}, jobs = t.jobs || [], n = whoName(a);
    const out = [];
    const jobsOf = (key) => jobs.filter((j) => BUILT_IN_JOBS[key].includes(j.name));
    const builtIn = (key, name, when, does) => {
      const cfg = B[key];
      const last = jobs.length ? jobLast(jobsOf(key)) : null;
      const open = () => (a.editable ? editBuiltIn(a, key, name) : a.yours ? readOnly(a, name, [`${when(cfg)}.`, `${does}.`, cfg.enabled ? 'On.' : 'Off.']) : theirs(a));
      const first = jobsOf(key).find((j) => j.active) || jobsOf(key)[0];
      out.push({ key: `time:${a.name}:${key}`, agent: a, name, trigger: { glyph: 'clock', text: when(cfg) }, steps: [{ glyph: 'ask_agent', text: does, ask: true }],
        when: when(cfg), does, who: n, last: cfg.enabled || !a.yours ? last : { state: 'paused', at: null },
        on: a.editable ? cfg.enabled : null, cls: a.yours ? (a.editable || cfg.enabled ? '' : 'off') : 'rc-theirs',
        test: a.editable && first ? { word: 'Run now', off: cfg.enabled ? '' : 'Turn it on to run it', run: runNow(a, first.id) } : null,
        alert: a.yours ? jobAlert(name, last, open) : null,
        flip: (on) => { const { runs, ...rest } = cfg; return putBuiltIn(a, key, { ...rest, enabled: on }, runs ? { runs } : {}); },
        open });
    };
    // A briefing that would go at the same minute as another agent's is sent a few minutes later: it says so.
    const sent = (c, k) => (c.runs && c.runs[k] ? ` (sent ${c.runs[k]})` : '');
    if (B.briefing) builtIn('briefing', 'Morning briefing', (c) => `Weekdays ${c.weekdays}${sent(c, 'weekdays')}, weekends ${c.weekends}${sent(c, 'weekends')}`, `${n} writes ${a.yours ? 'your' : 'its'} morning briefing`);
    if (B.digest) builtIn('digest', 'Weekly digest', (c) => `${DAYS[Number(c.day) % 7]}s ${c.time}`, `${n} sends the week’s digest`);
    if (B.changes) builtIn('changes', 'What changed', (c) => `Daily ${c.time}`, `${n} posts what changed, in the group chat`);
    // One someone asked the agent for: its switch pauses it; to change it, open it.
    for (const j of jobs.filter((x) => !x.managed)) {
      const last = jobLast([j]);
      const does = a.yours ? `${n} does what was asked, in its chat` : 'Only its people see what it is';
      const open = () => (a.yours ? editJob(a, j) : theirs(a));
      out.push({ key: `job:${a.name}:${j.id}`, agent: a, name: named(j), trigger: { glyph: 'clock', text: schedule(j.schedule) }, steps: [{ glyph: 'ask_agent', text: does, ask: true }],
        when: schedule(j.schedule), does, who: n, last: j.active ? last : { state: 'paused', at: null },
        on: a.editable ? j.active : null, cls: a.yours ? (a.editable || j.active ? '' : 'off') : 'rc-theirs rc-unnamed',
        test: a.editable ? { word: 'Run now', off: j.active ? '' : 'Turn it on to run it', run: runNow(a, j.id) } : null,
        alert: a.yours ? jobAlert(named(j), last, open) : null,
        flip: async (on) => {
          const r = await api(`${agentPath(a)}/jobs/${j.id}/${on ? 'resume' : 'pause'}`, { method: 'POST' }).catch(() => null);
          if (r && r.ok) j.active = on;
          return r && r.ok ? '' : 'That did not work just now.';
        },
        open });
    }
    // Paused by Settings › Permissions (5 Dec): out of the agent until that access is back. Nothing to switch.
    for (const p of t.paused || []) {
      out.push({ key: `paused:${a.name}:${p.job}`, agent: a, name: cap(p.name), trigger: { glyph: 'clock', text: 'Paused' }, steps: [{ glyph: 'ask_agent', text: `${n} ${p.why}`, ask: true }],
        when: 'Paused', does: `${n} ${p.why}`, who: n, last: null, on: null, cls: 'rc-paused',
        open: () => info(cap(p.name), [`Paused: ${n} ${p.why}.`,
          p.waits ? `It stops when ${n} next starts.` : 'It starts again by itself when that is turned back on in Settings › Permissions.']) });
    }
    // How the agent keeps itself going (Logos sets these up): folded away under Logos's own jobs, nothing to switch.
    for (const j of jobs.filter((x) => x.managed && !PART_OF_BUILT_IN.has(x.name))) {
      const last = jobLast([j]);
      const open = async () => {
        const row = a.editable ? postsIn(a, [j], await placesOf(a)) : null;
        info(j.label, [`${schedule(j.schedule)}. Part of how ${n} keeps itself going: it is set up for you${row ? '' : ', and there is nothing to change'}.`, lastWords(last) + '.'], row);
      };
      out.push({ key: `keep:${a.name}:${j.id}`, agent: a, name: j.label, trigger: { glyph: 'clock', text: schedule(j.schedule) }, steps: [],
        when: schedule(j.schedule), does: '', who: n, last, on: null, cls: 'rc-keep', alert: a.yours ? jobAlert(j.label, last, open) : null, open });
    }
    return out;
  }

  // ── what a tap opens ──
  function info(title, lines, ...more) {
    sheet({ title, body: [...lines.map((l) => h('p', {}, l)), ...more.filter(Boolean)] });
  }

  // ── Posts in: where a job speaks ──
  // What the agent says of its jobs' places and its chat's conversations; null when it did not answer (no row then).
  const placesOf = (a) => getJSON(`${agentPath(a)}/job-places`).catch(() => null);
  // The row for one routine's jobs (a built-in one may have several: they move together), or null when there is no
  // choice to make: the agent's chat has several people, the job says nothing there, or this person may not change it.
  function postsIn(a, jobs, places) {
    if (!places || !places.can || !places.editable) return null;
    const ids = jobs.map((j) => j.id).filter((id) => places.jobs[id] && ['main', 'conversation'].includes(places.jobs[id].place));
    if (!ids.length) return null;
    const at = () => { const all = new Set(ids.map((id) => places.jobs[id].thread || 'main')); return all.size === 1 ? [...all][0] : ''; };
    const words = () => { const p = places.jobs[ids[0]]; return !at() ? 'Several' : p.place === 'main' ? 'Main chat' : p.title || 'Conversation'; };
    // A new conversation is made for the first job; the others join it.
    const put = async (body) => {
      let made = null;
      for (const id of ids) {
        const { ok, out } = await send('POST', `${agentPath(a)}/jobs/${id}/place`, made ? { where: 'conversation', thread: made.thread } : body);
        if (!ok) { btn.setValue(words()); return out.message || 'That did not work just now.'; }
        places.jobs[id] = { place: out.place, thread: out.thread, title: out.title };
        if (body.where === 'new' && !made) { made = { thread: out.thread, title: out.title }; places.conversations.unshift(made); }
      }
      btn.setValue(words());
      return '';
    };
    const pick = () => {
      const now = at();
      const msg = h('p', { class: 'when rp-msg', role: 'status' });
      let close = null;
      const choose = async (input, body) => {
        list.querySelectorAll('input, button').forEach((el) => { el.disabled = true; });
        msg.textContent = 'Saving…';
        const m = await put(body);
        if (!m) { close(); return; }
        msg.textContent = m;
        list.querySelectorAll('input, button').forEach((el) => { el.disabled = false; });
        input.checked = false;
        const was = [...list.querySelectorAll('input')].find((el) => el.value === now);
        if (was) was.checked = true;
      };
      const option = (value, label, body) => h('label', { class: 'st-option', onclick: () => { if (value === now && close) setTimeout(close, 0); } },
        h('input', { type: 'radio', name: 'rp-place', value, checked: value === now ? '' : null, onchange: (e) => choose(e.target, body) }),
        h('span', { class: 'st-option-text' }, h('strong', {}, label)), h('span', { class: 'st-tick', 'aria-hidden': 'true' }, '✓'));
      const list = h('div', { class: 'settings-choices st-options rp-places', role: 'radiogroup', 'aria-label': 'Posts in' },
        option('main', 'Main chat', { where: 'main' }),
        ...places.conversations.map((c) => option(c.thread, c.title, { where: 'conversation', thread: c.thread })),
        h('button', { type: 'button', class: 'st-option rp-new', 'aria-haspopup': 'dialog', onclick: () => newConversation(put, () => close()) },
          h('span', { class: 'st-option-text' }, h('strong', {}, 'New conversation')), h('span', { class: 'st-pick-caret', 'aria-hidden': 'true' }, '›')));
      close = sheet({ title: 'Posts in', body: [list, msg] });
    };
    const btn = valueButton({ value: words(), label: 'Posts in', onOpen: pick, cls: 'rp-open' });
    return setRow({ title: 'Posts in', control: btn, cls: 'rp-row', attrs: { 'data-fs-ignore': '' } });
  }
  function newConversation(put, done) {
    const title = h('input', { type: 'text', id: 'rp-title', maxlength: '60', required: '', autocomplete: 'off', 'aria-label': 'Title' });
    const form = formSheet({ title: 'New conversation', cls: 'rc-sheet rp-sheet', save: 'Create', ready: () => !!title.value.trim(), focus: title,
      body: [h('label', { for: 'rp-title', class: 'field-label' }, 'Title'), title],
      onSave: async ({ msg }) => {
        msg.textContent = 'Making it…';
        const m = await put({ where: 'new', title: title.value.trim() });
        if (m) return m;
        done();
        return true;
      } });
    title.addEventListener('input', () => { form.msg.textContent = ''; });
  }
  // One of the household agent's, to someone who is not its household admin: what it is, and who may change it.
  function readOnly(a, title, lines) {
    info(title, [...lines, `Only a household admin can change ${a.display_name}’s routines.`]);
  }
  function theirs(a) {
    info(`A routine of ${a.display_name}`, [`You see it as an admin: when it runs and how it went. What it is called and what it does are for the people ${a.display_name} belongs to.`]);
  }
  // `keep`: what the page shows beside it until the server says again (a briefing's "(sent 07:03)").
  async function putBuiltIn(a, key, value, keep = {}) {
    const { ok, out } = await send('PUT', `${agentPath(a)}/routines`, { [key]: value });
    if (!ok) return out.message || 'Not saved.';
    if (out.routines && out.routines[key]) a.timed.built_in = out.routines; else a.timed.built_in[key] = { ...value, ...keep };
    if (out.message) setTimeout(() => say(out.message), 0);       // saved, used when the agent next starts
    return '';
  }
  const timeField = (label, value) => h('label', { class: 'routine-field' }, h('span', { class: 'when' }, label),
    h('input', { type: 'time', value, step: '60', 'aria-label': label }));
  // A built-in routine's times (the timed editor of before, in a sheet with Save: same fields, same route).
  async function editBuiltIn(a, key, name) {
    const cfg = a.timed.built_in[key];
    const f = {};
    let fields;
    if (key === 'briefing') { f.weekdays = timeField('Weekdays', cfg.weekdays); f.weekends = timeField('Weekends', cfg.weekends); fields = [f.weekdays, f.weekends]; }
    if (key === 'digest') {
      f.day = h('label', { class: 'routine-field' }, h('span', { class: 'when' }, 'Day'),
        h('select', { 'aria-label': 'Day' }, ...DAYS.map((d, i) => h('option', { value: String(i), selected: i === Number(cfg.day) ? '' : null }, d))));
      f.time = timeField('Time', cfg.time); fields = [f.day, f.time];
    }
    if (key === 'changes') { f.time = timeField('Time', cfg.time); fields = [f.time]; }
    const val = (el) => el.querySelector('input, select').value;
    const job = jobLast((a.timed.jobs || []).filter((j) => BUILT_IN_JOBS[key].includes(j.name)));
    const speaks = (a.timed.jobs || []).filter((j) => BUILT_IN_SPEAKS[key].includes(j.name));
    const where = speaks.length ? postsIn(a, speaks, await placesOf(a)) : null;
    formSheet({ title: name, cls: 'rc-sheet', body: [h('div', { class: 'routine-fields' }, ...fields),
      h('p', { class: 'when' }, `${a.display_name} does it at these times. Last run: ${lower(lastWords(job))}.`), where],
    onSave: async ({ msg }) => {
      msg.textContent = 'Saving…';
      const value = key === 'briefing' ? { enabled: cfg.enabled, weekdays: val(f.weekdays), weekends: val(f.weekends) }
        : key === 'digest' ? { enabled: cfg.enabled, day: Number(val(f.day)), time: val(f.time) } : { enabled: cfg.enabled, time: val(f.time) };
      // A briefing's "(sent …)" stays only beside a time that did not change.
      const runs = Object.fromEntries(Object.entries(cfg.runs || {}).filter(([k]) => value[k] === cfg[k]));
      const m = await putBuiltIn(a, key, value, Object.keys(runs).length ? { runs } : {});
      if (m) return m;
      say(`Saved: ${name}.`);
      markSaved(`time:${a.name}:${key}`);
      return true;
    } });
  }
  // A routine someone asked the agent for (7 Dec): its name, when, and what it does (the agent's own instruction),
  // changed here (POST …/jobs/<id>/edit); Run now, Pause or Resume, Delete. Read only for the household agent's, to
  // someone who is not its household admin. An odd time the agent set ("every other Friday") is kept unless changed.
  async function editJob(a, j) {
    const n = a.display_name;
    say('Opening…');
    const [d, places] = await Promise.all([getJSON(`${agentPath(a)}/jobs/${j.id}`).catch(() => null), placesOf(a)]);
    say('');
    if (!d) { info(named(j), [`${schedule(j.schedule)}${j.active ? '' : ' · paused'}. Last run: ${lower(lastWords(jobLast([j])))}.`, `${n} could not be reached just now, so it cannot be changed.`]); return; }
    if (!d.editable) {
      readOnly(a, named(j), [`${schedule(d.schedule.display || j.schedule)}${j.active ? '' : ' · paused'}. Last run: ${lower(lastWords(jobLast([j])))}.`, d.prompt]);
      return;
    }
    const was = whenOf(d.schedule);
    const nameIn = h('input', { type: 'text', id: 'rj-name', value: named(j), maxlength: '60', required: '', 'aria-label': 'Name' });
    const repeat = h('select', { id: 'rj-repeat', 'aria-label': 'Repeats' },
      ...(was.repeat === 'custom' ? [h('option', { value: 'custom', selected: '' }, schedule(d.schedule.display || j.schedule))] : []),
      ...REPEATS.map(([v, w]) => h('option', { value: v, selected: v === was.repeat ? '' : null }, w)));
    const timeIn = h('input', { type: 'time', id: 'rj-time', value: was.time || '09:00', step: '60', 'aria-label': 'Time' });
    const dateIn = h('input', { type: 'date', id: 'rj-date', value: was.date || isoDay(new Date(Date.now() + 86400000)), 'aria-label': 'Day' });
    const timeBox = h('label', { class: 'routine-field rj-time' }, h('span', { class: 'when' }, 'At'), timeIn);
    const dateBox = h('label', { class: 'routine-field rj-date' }, h('span', { class: 'when' }, 'On'), dateIn);
    const shape = () => { const r = repeat.value; timeBox.hidden = r === 'custom'; dateBox.hidden = r !== 'once'; };
    repeat.addEventListener('change', shape);
    shape();
    const what = h('textarea', { id: 'rj-what', rows: '6', maxlength: '8000', required: '', 'aria-label': 'What it does' }, d.prompt);
    const act = (word, path, done) => h('button', { type: 'button', class: `btn quiet rj-${path}`, onclick: async (e) => {
      e.target.disabled = true;
      const r = await api(`${agentPath(a)}/jobs/${j.id}/${path}`, { method: 'POST' }).catch(() => null);
      e.target.disabled = false;
      const out = r ? await r.json().catch(() => ({})) : {};
      if (!r || !r.ok) { form.msg.textContent = out.message || 'That did not work just now.'; return; }
      done();
    } }, word);
    const runBtn = act('Run now', 'run', () => { form.msg.textContent = `${n} runs it in the next minute; the answer is in its chat.`; });
    const pauseBtn = act(j.active ? 'Pause' : 'Resume', j.active ? 'pause' : 'resume', () => {
      j.active = !j.active; form.close(); draw(); say(`${named(j)} is ${j.active ? 'on' : 'paused'}.`);
    });
    const del = h('button', { type: 'button', class: 'btn danger rc-delete', onclick: async () => {
      if (!await ask({ title: `Delete “${named(j)}”?`, text: `${n} will stop doing it.`, yes: 'Delete', danger: true })) return;
      del.disabled = true;
      const r = await api(`${agentPath(a)}/jobs/${j.id}/remove`, { method: 'POST' }).catch(() => null);
      if (!r || !r.ok) { del.disabled = false; form.msg.textContent = 'That did not work just now.'; return; }
      a.timed.jobs = a.timed.jobs.filter((x) => x.id !== j.id);
      form.close();
      draw();
      say(`Deleted: ${named(j)}.`);
    } }, 'Delete');
    const form = formSheet({ title: named(j), cls: 'rc-sheet rj-sheet', body: [
      h('label', { for: 'rj-name', class: 'field-label' }, 'Name'), nameIn,
      h('div', { class: 'routine-fields rj-when' }, h('label', { class: 'routine-field' }, h('span', { class: 'when' }, 'Repeats'), repeat), timeBox, dateBox),
      h('label', { for: 'rj-what', class: 'field-label' }, `What ${n} does`), what,
      postsIn(a, [j], places),
      h('p', { class: 'when' }, `Last run: ${lower(lastWords(jobLast([j])))}.${j.active ? '' : ' Paused.'}`),
      h('div', { class: 'row rj-acts' }, runBtn, pauseBtn, del)],
    onSave: async ({ msg }) => {
      const body = {};
      const title = nameIn.value.trim();
      if (title !== named(j)) body.name = title;
      if (what.value.trim() !== d.prompt.trim()) body.prompt = what.value.trim();
      const r = repeat.value;
      if (r !== 'custom') {
        const next = r === 'once' ? `${dateIn.value}T${timeIn.value}` : cronOf(r, timeIn.value);
        if (r !== was.repeat || timeIn.value !== was.time || (r === 'once' && dateIn.value !== was.date)) body.schedule = next;
      }
      if (!Object.keys(body).length) return true;
      msg.textContent = 'Saving…';
      const { ok, out } = await send('POST', `${agentPath(a)}/jobs/${j.id}/edit`, body);
      if (!ok) return out.message || 'That did not save just now.';
      await reload();
      say(`Saved: ${title}.`);
      markSaved(`job:${a.name}:${j.id}`);
      return true;
    } });
  }

  // ── New routine: when I say, or at a time? ──
  function chooseKind() {
    const own = hearer();
    if (!mine.length) { info('New routine', ['You have no agent of your own to make one for.']); return; }
    const pick = (cls, title, glyph, fn) => h('button', { type: 'button', class: `rc-kind ${cls}`, onclick: () => { close(); fn(); } },
      h('span', { class: 'rc-kind-glyph', 'aria-hidden': 'true' }, stepIcon(glyph)), h('strong', {}, title));
    const close = sheet({ title: 'New routine', body: [h('div', { class: 'rc-kinds' },
      own ? pick('rc-kind-say', 'When I say', 'mic', () => { location.hash = builderHref(own.name); }) : null,
      pick('rc-kind-time', 'At a time', 'clock', () => newTimed()))] });
  }
  // At a time (22 Nov): say or type what and when; the agent sets it up (it understands "every other Friday at 6" better
  // than a form would), in its chat, and the new one appears here.
  async function newTimed(preferred = '') {
    const d = await getJSON('/api/v2/agents').catch(() => ({ agents: [] }));
    const can = (d.agents || []).filter((a) => mine.some((y) => y.name === a.name));
    const first = can.find((a) => a.name === (preferred || only)) || can.find((a) => !a.household) || can[0];
    if (!first) { info('New routine', ['Your agent could not be found just now.']); return; }
    const pickAgent = can.length > 1 ? h('select', { id: 'nr-agent' }, ...can.map((a) => h('option', { value: a.name, selected: a === first ? '' : null }, a.display_name))) : null;
    const agentOf = () => can.find((a) => a.name === (pickAgent ? pickAgent.value : first.name)) || first;
    const text = h('textarea', { id: 'nr-text', rows: '3', placeholder: 'e.g. Every Friday at 18:00, remind me to put the bins out' });
    const had = (a) => ((agents.find((x) => x.name === a.name) || {}).timed || {}).jobs || [];
    const form = formSheet({ title: 'New routine at a time', cls: 'rc-sheet nr-sheet', save: 'Set it up', ready: () => !!text.value.trim(), focus: text,
      body: [pickAgent ? h('label', { for: 'nr-agent', class: 'field-label' }, 'Who sets it up') : null, pickAgent,
        h('label', { for: 'nr-text', class: 'field-label' }, 'What should it do, and when?'), text],
      onSave: async ({ msg }) => {
        const what = text.value.trim(), a = agentOf();
        msg.textContent = 'Sending…';
        try {
          const [mx, { pickRoom }] = await Promise.all([import('./mx.js'), import('./chat-mx.js')]);
          const c = await mx.get();
          const room = pickRoom(c, a.matrix_id);
          if (!room) throw new Error('no chat with the agent yet');
          await c.sendMessage(room.roomId, { msgtype: 'm.text', body: `Please set up a routine for me (a scheduled job): ${what}` });
        } catch (err) { return `Not sent: ${err.message}. Connect this device to your chats in Settings › Chats & devices.`; }
        msg.textContent = `${a.display_name} is setting it up… This can take a minute or two; its answer is in your chat too.`;
        const before = had(a).filter((j) => !j.managed).length;
        for (let i = 0; i < 60 && form.panel.isConnected; i++) {          // up to five minutes: the list grows when the job exists
          await new Promise((ok) => setTimeout(ok, 5000));
          const st = await getJSON(`${agentPath(a)}/status`).catch(() => null);
          if (st && (st.jobs || []).filter((j) => !j.managed).length > before) { msg.textContent = 'Set up.'; await reload(); return true; }
        }
        return form.panel.isConnected ? `Nothing new yet: see what ${a.display_name} said in your chat.` : '';
      } });
  }

  // ── drawing ──
  // One routine more than one agent has (Weekly digest for yours and the household's): each its own row, as each has
  // its own time, switch and who may change it, but together, where the first of that name is. With several agents shown
  // the rows after the first leave the name out of view (7 Dec: no box and "2 agents" any more; the agent line says whose).
  // A name as it is compared: "Weekly digest", "weekly-digests" and "The weekly digest" are one; so is one letter's
  // difference in a longer name, but not another number ("Reminder 1", "Reminder 2").
  const nameKey = (s) => String(s).normalize('NFKD').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim().split(' ')
    .filter((w) => !['the', 'a', 'an', 'my', 'our', 'your'].includes(w)).map((w) => (w.length > 3 ? w.replace(/s$/, '') : w)).join(' ');
  const oneOff = (a, b) => {
    if (Math.abs(a.length - b.length) > 1 || Math.min(a.length, b.length) < 6 || a.replace(/\D+/g, ' ') !== b.replace(/\D+/g, ' ')) return false;
    let i = 0;
    while (i < a.length && a[i] === b[i]) i++;
    return a.length === b.length ? a.slice(i + 1) === b.slice(i + 1) : a.length > b.length ? a.slice(i + 1) === b.slice(i) : a.slice(i) === b.slice(i + 1);
  };
  // What an admin sees of someone else's has no name of its own ("A routine of …"): never the same as another.
  const clusters = (items) => {
    const out = [];
    for (const it of items) {
      const key = /\brc-unnamed\b/.test(it.cls || '') ? '' : nameKey(it.name);
      const c = key && out.find((x) => x.keys.some((k) => k === key || oneOff(k, key)));
      if (c) { c.items.push(it); c.keys.push(key); } else out.push({ keys: key ? [key] : [], items: [it] });
    }
    return out.map((c) => c.items);
  };
  const together = (items) => clusters(items).flatMap((c) => {
    const n = new Set(c.map((it) => it.agent && it.agent.name)).size;
    return c.map((it, i) => ({ ...it, again: several() && n > 1 && i > 0 }));
  });
  // Every word a card shows, to search in.
  const matches = (it) => !words || [it.name, it.when, it.does, it.who, it.last ? lastWords(it.last) : '', it.note || '', it.words || '']
    .join(' ').toLowerCase().includes(words);
  const FOLD_KEY = 'logos.routines.folded';
  const folded = () => { try { const v = JSON.parse(localStorage.getItem(FOLD_KEY) || '[]'); return Array.isArray(v) ? v : []; } catch (e) { return []; } };
  const setFolded = (cls, shut) => {
    const now = folded().filter((c) => c !== cls).concat(shut ? [cls] : []);
    try { localStorage.setItem(FOLD_KEY, JSON.stringify(now)); } catch (e) { /* kept for this visit only */ }
  };
  function drawTabs() {
    tabBar.replaceChildren(...TABS.map(([k, word]) => h('button', { type: 'button', class: `act-seg rc-tab${tab === k ? ' on' : ''}`, 'aria-pressed': String(tab === k), 'data-tab': k,
      onclick: () => { tab = k; sync(); draw(); } }, word)));
  }
  // Whose: Mine and household, each of yours, and (an admin) everyone's. Not drawn when there is nothing to choose.
  function drawWhose() {
    const yours = agents.filter((a) => a.yours), others = agents.some((a) => !a.yours);
    whoseBox.hidden = tab === 'ready-made' || (yours.length < 2 && !others);
    whose.replaceChildren(h('option', { value: '' }, 'Mine and household'),
      ...yours.map((a) => h('option', { value: a.name }, a.display_name)), ...(others ? [h('option', { value: ALL }, 'Everyone (admin view)')] : []));
    whose.value = only;
  }
  // A section's rows: one grid, so the columns line up (routines.css); a phone shows the first few, then "Show all".
  const grid = (cls, kids, key, extra = []) => {
    const rows = kids.flat().filter(Boolean);
    const cut = key && !words && !expanded.has(key) && window.matchMedia(PHONE).matches && rows.length > FIRST + 1;
    return h('div', { class: `rc-cards ${cls}` }, ...(cut ? rows.slice(0, FIRST) : rows),
      cut ? h('button', { type: 'button', class: 'rc-showall', onclick: () => { expanded.add(key); draw(); } }, `Show all ${rows.length}`) : null, ...extra);
  };
  // Logos's own jobs (7 Dec): folded at the end of At a time, opened with a tap; open stays open on this device. A
  // search opens it.
  const KEEP_KEY = 'logos.routines.upkeep';
  function ownJobs(items) {
    if (!items.length) return [];
    const shut = !words && localStorage.getItem(KEEP_KEY) !== 'open';
    const body = h('div', { class: 'rc-keep-body', id: 'rc-keep-body', hidden: shut || null }, ...items.map(card));
    const fold = h('button', { type: 'button', class: 'rc-subfold', 'aria-expanded': String(!shut), 'aria-controls': 'rc-keep-body',
      onclick: () => {
        const open = body.hidden;
        body.hidden = !open;
        fold.setAttribute('aria-expanded', String(open));
        if (!words) { try { localStorage.setItem(KEEP_KEY, open ? 'open' : ''); } catch (e) { /* this visit only */ } }
      } },
    icon(ICONS.chevron), h('span', { class: 'rc-sub-word' }, 'Logos’s own jobs'), h('span', { class: 'rc-count' }, String(items.length)));
    return [fold, body];
  }
  // A group folds to its heading and count (kept on this device); while searching it is open, and gone if nothing in it
  // matches. `rows`: what is under the heading (a grid, or the empty line).
  function section(cls, title, glyph, count, rows, { open = false } = {}) {
    const closed = !words && !open && folded().includes(cls);
    const body = h('div', { class: 'rc-group-body', id: `${cls}-body`, hidden: closed || null }, rows);
    const fold = h('button', { type: 'button', class: 'rc-fold', 'aria-expanded': String(!closed), 'aria-controls': `${cls}-body`,
      onclick: () => {
        const open = body.hidden;
        body.hidden = !open;
        fold.setAttribute('aria-expanded', String(open));
        if (!words) setFolded(cls, !open);
      } },
    h('span', { class: 'rc-group-glyph', 'aria-hidden': 'true' }, stepIcon(glyph)), h('h2', { class: 'st-h' }, title), h('span', { class: 'rc-count' }, String(count)), icon(ICONS.chevron));
    return h('section', { class: `rc-group ${cls}`, 'aria-label': title }, h('div', { class: 'rc-group-head' }, fold), body);
  }
  // The household's phrases and Ready-made need the speaker's lists: heard and not understood, left to the agent.
  const speakerCtx = () => {
    const many = (built.households || []).length > 1;
    return {
      url: (path) => `/api/v2/quick-commands${path}${many ? `?household=${encodeURIComponent(built.household)}` : ''}`,
      household: many ? built.household : '',
      data: () => built,
      done: (out) => {
        Object.assign(built, { commands: out.commands, heard: out.heard || [], blocked: (out.phrases || []).filter((p) => p.source === 'blocked') });
        draw();
      },
    };
  };
  // At the end of Ready-made (7 Dec): what the speaker heard and did not understand, and the phrases left to the agent,
  // one muted line each when there are some, opening a sheet (quick-commands.js) that works on the household picked above.
  function speakerLines() {
    if (!built || !built.house || words) return null;
    const ctx = speakerCtx();
    const line = (cls, word, n, open) => (n ? h('button', { type: 'button', class: `rc-more-line ${cls}`, onclick: () => open(ctx) },
      word, h('span', { class: 'rc-count' }, String(n)), h('span', { class: 'rc-caret', 'aria-hidden': 'true' }, '›')) : null);
    const lines = [line('rc-heard', 'Not understood', (built.heard || []).length, heardSheet),
      line('rc-left', 'Left to your agent', (built.blocked || []).length, leftSheet)].filter(Boolean);
    return lines.length ? h('div', { class: 'rc-more-lines' }, ...lines) : null;
  }
  // Whose household's Ready-made, for someone who manages several (7 Dec).
  function householdPick() {
    const choices = (built && built.households) || [];
    if (choices.length < 2) return null;
    const sel = h('select', { class: 'rc-household-pick', 'aria-label': 'Household', onchange: async () => {
      sel.disabled = true;
      const next = await understoodFor(sel.value);
      if (!alive) return;
      if (next) {
        built = next;
        localStorage.setItem(HH_KEY, built.household);
      }
      draw();
    } }, ...choices.map((c) => h('option', { value: c.id, selected: c.id === built.household ? '' : null }, c.name)));
    return h('label', { class: 'routine-field rc-household' }, h('span', { class: 'when' }, 'Household'), sel);
  }

  // The alert row (a failure that a later good run hides is still here): the newest few, "See run" opens the routine at
  // that run, and "and N more" is History. Not hidden by a search: a failure is not a thing to look for.
  function alerts(items) {
    const bad = items.filter((it) => it.alert).sort((x, y) => y.alert.at - x.alert.at);
    if (!bad.length) return null;
    const row = (it) => {
      const a = it.alert;
      const go = a.href ? h('a', { class: 'btn quiet small rc-alert-run', href: a.href }, 'See run') : h('button', { type: 'button', class: 'btn quiet small rc-alert-run', onclick: a.open }, 'See run');
      return h('div', { class: 'rc-alert', role: 'alert', 'data-key': it.key }, h('span', { class: 'rc-alert-bang', 'aria-hidden': 'true' }, '!'),
        h('span', { class: 'rc-alert-text' }, h('strong', {}, `${a.name}: `), a.text), go);
    };
    return h('div', { class: 'rc-alerts' }, ...bad.slice(0, 3).map(row),
      bad.length > 3 ? h('button', { type: 'button', class: 'linkish rc-alert-more', onclick: () => { tab = 'history'; onlyProblems = true; sync(); draw(); } }, `and ${bad.length - 3} more`) : null);
  }

  // ── History: every run of every routine you see, newest first (what the last runs kept; a job's last run) ──
  function runWords(run, n) {
    const out = run.steps || [];
    const failed = out.filter((s) => s.outcome === 'failed').length, skipped = out.filter((s) => s.outcome === 'skipped').length;
    if (failed || skipped) return `${plural(failed + skipped, 'step')} ${failed ? 'failed' : 'not done'}`;
    if (out.some((s) => s.outcome === 'parked')) return 'waits for the model';
    return `all ${plural(out.length, 'step')} done`;
  }
  const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
  function historyView(items) {
    const ev = [];
    for (const it of items) {
      if (it.runs) {
        for (const run of it.runs) {
          const s = runState([run]);
          ev.push({ at: new Date((run.at || 0) * 1000), it, bad: s.state === 'failed', words: runWords(run), where: { speaker: 'speaker', chat: 'chat', test: 'test' }[run.where] || '',
            href: it.href ? it.href.replace(/(\?.*)?$/, `?run=${encodeURIComponent(run.id)}`) : '', open: it.href ? null : it.open });
        }
      } else if (it.last && it.last.at && ['done', 'failed'].includes(it.last.state)) {
        ev.push({ at: it.last.at, it, bad: it.last.state === 'failed', words: it.last.state === 'failed' ? 'did not run well' : 'done', where: 'timed', href: '', open: it.open });
      }
    }
    ev.sort((x, y) => y.at - x.at);
    const shownEv = ev.filter((e) => !onlyProblems || e.bad);
    const toggleBtn = h('button', { type: 'button', class: `act-chip rc-only-problems${onlyProblems ? ' on' : ''}`, 'aria-pressed': String(onlyProblems),
      onclick: () => { onlyProblems = !onlyProblems; draw(); } }, 'Only problems');
    const row = (e) => {
      const kids = [h('span', { class: `rc-h-at${e.bad ? ' bad' : ''}` }, dayTime(e.at)), h('span', { class: 'rc-h-name' }, e.it.name),
        h('span', { class: 'rc-h-what' }, [e.where, e.words].filter(Boolean).join(' · '))];
      return e.href ? h('a', { class: `rc-h-row${e.bad ? ' bad' : ''}`, href: e.href }, ...kids) : h('button', { type: 'button', class: `rc-h-row${e.bad ? ' bad' : ''}`, onclick: e.open }, ...kids);
    };
    const heard = built && built.house && !words ? (built.heard || []).length : 0;
    return h('section', { class: 'rc-history', 'aria-label': 'History' },
      h('div', { class: 'rc-history-tools' }, toggleBtn),
      shownEv.length ? h('div', { class: 'rc-h-list' }, ...shownEv.map(row)) : h('p', { class: 'when rc-empty' }, onlyProblems ? 'No problems.' : 'Nothing has run yet.'),
      heard ? h('button', { type: 'button', class: 'rc-more-line rc-heard', onclick: () => heardSheet(speakerCtx()) },
        `${plural(heard, 'thing')} said that started nothing (Not understood)`, h('span', { class: 'rc-caret', 'aria-hidden': 'true' }, '›')) : null);
  }

  function draw() {
    drawTabs();
    drawWhose();
    const shown = shownAgents();
    // The household's phrases with the routines: under Mine and household, Everyone, and for one of your own agents
    // (another person's agent may be of another household).
    const quickShown = !only || only === ALL || agents.some((a) => a.name === only && a.yours);
    const saidAll = [...together(shown.flatMap(spokenItems)), ...(quickShown ? quickItems(built) : [])];
    const timedAll = shown.flatMap(timedItems);
    const said = saidAll.filter(matches);
    // Built in ones of the agent's own first; the rest as they come (built-in times, then ones asked for, then paused);
    // Logos's own jobs in their fold at the end.
    const timed = together(timedAll.filter((it) => it.cls !== 'rc-keep' && matches(it)));
    const keep = together(timedAll.filter((it) => it.cls === 'rc-keep' && matches(it)));
    const builtIn = builtInItems(built, { redraw: draw, say }).filter(matches);
    // Nothing yet is just that (7 Dec: the templates offered here were "a bit force-fed"; New routine has the builder).
    const none = () => h('p', { class: 'when rc-empty' }, 'Nothing yet.');
    const notices = shown.filter((a) => a.yours).map((a) => (a.stopped
      ? h('p', { class: 'notice rc-stopped' }, `${a.display_name} is stopped, so its routines do not run. `, h('a', { href: `#/agents/${encodeURIComponent(a.name)}/settings` }, 'Start it in its settings'), '.')
      : a.timed && a.timed.jobs == null ? h('p', { class: 'notice' }, `${a.display_name} did not answer, so what you asked it for could not be listed.`) : null)).filter(Boolean);
    if (!agents.length) {
      list.replaceChildren(emptyState({ icon: 'clock', heading: 'No agents yet', text: 'Routines are what your agent does on its own. You have no agent yet.' }));
      newBtn.hidden = true;
      return;
    }
    search.hidden = !shown.some((a) => (a.spoken || []).length || a.timed) && !built;
    if (tab === 'ready-made') {
      if (words && !builtIn.length) { list.replaceChildren(h('p', { class: 'when rc-none' }, `No routine matches “${search.value.trim()}”.`)); return; }
      list.replaceChildren(h('section', { class: 'rc-group rc-built', 'aria-label': 'Ready-made' }, h('div', { class: 'rc-group-body' }, householdPick(),
        builtIn.length ? grid('rc-bi-list', builtIn.map(card)) : none(), speakerLines())));
    } else if (tab === 'history') {
      const all = [...saidAll, ...timedAll].filter(matches);
      list.replaceChildren(historyView(all));
    } else {
      if (words && !said.length && !timed.length && !keep.length) {
        list.replaceChildren(h('p', { class: 'when rc-none' }, `No routine matches “${search.value.trim()}”.`));
        return;
      }
      list.replaceChildren(...[...notices, householdPick(), alerts([...saidAll, ...timedAll]), words && !said.length ? null :
        section('rc-say', 'When I say', 'mic', said.length, said.length ? grid('rc-rows', said.map(card), 'rc-say') : none(), { open: toSection === 'said' }),
      words && !timed.length && !keep.length ? null : section('rc-time', 'At a time', 'clock', timed.length + keep.length,
        timed.length || keep.length ? grid('rc-rows', [timed.map(card)], 'rc-time', ownJobs(keep)) : none())].filter(Boolean));
    }
  }
  async function reload() {
    const d = await getJSON('/api/v2/routines').catch(() => null);
    if (d && alive) { data = d; agents.splice(0, agents.length, ...(d.agents || []).sort((x, y) => order(x) - order(y) || x.display_name.localeCompare(y.display_name))); draw(); }
  }
  // Back from the builder after Save (8 Dec): that routine's card says "Saved", its group open and the card in view.
  const fresh = takeSaved();
  if (fresh) {
    if (folded().includes('rc-say')) setFolded('rc-say', false);
    expanded.add('rc-say'); expanded.add('rc-time');
    tab = 'routines';
    markSaved(fresh);
    const el = [...list.querySelectorAll('.rc-card')].find((c) => c.dataset.key === fresh);
    if (el) el.scrollIntoView({ block: 'center' });
  } else draw();
  if (toSection === 'said') {
    const sec = list.querySelector('.rc-group.rc-say');
    if (sec) sec.scrollIntoView({ block: 'start' });
  }
  toSection = '';
  // The builder's "At a time" comes here: the sheet opens for the agent it was for, and the address is the page's own again.
  if (wantsTime && mine.length) { sync(); newTimed(query().get('agent') || ''); }
  return done;
}
