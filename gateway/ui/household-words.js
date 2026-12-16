// Settings › Household words (28 Nov): names speech-to-text gets wrong, and what it writes instead.
// Logos puts them right in what the house speaker hears and in voice notes, and tells the agents
// (gateway/household_words_api.py). People's and agents' own names join by themselves; anyone in the household
// (each household its own list) can add what speech-to-text writes for them, or another word.
// One line a word: the word and what it is written as; the line opens a sheet with all of it, Edit's
// form and Remove. The page lists only what speech-to-text gets wrong: a person's or an agent's name with nothing
// wrong is among the names known automatically. Add a word is a row with a small button, its form in a sheet too.
// Names known automatically: the names Logos already has (people, agents, birthdays, anniversaries, places in the
// calendars), counted in a row that opens the list; there a name gets what speech-to-text writes for it
// ("Add what it writes"), or is left out when it is changed wrongly (and used again).
// A word Logos learned by itself from someone's corrections (gateway/voice_learn.py) says "learned"; removing it also
// tells the learning not to propose it again. Past eight rows the list, and the names known automatically, get a
// search box.
// Words are also added from the chat: tap a word in a voice note's transcript, then Always (chat-fix.js).
// Each household its own list (4 Dec, several households on one Logos): the page is the signed-in person's household's
// and says which; whoever manages Logos (or another household's admin) chooses the household in a row at the top.
import { h, api, getJSON, loading, emptyState, formSheet, sheet } from './util.js';
import { intro, group, actionRow, openRow, blocks, slot, button, setRow, choice } from './setting.js';

const PATH = '/api/v2/household-words';
const LEARN = '/api/v2/voice-learn';
const SEARCH_FROM = 9;                 // a search box once a list is longer than a screen's worth

// A search box over rows: each row is kept or hidden by its own text. Nothing for a short list.
function searchBox(rows, label) {
  if (rows.length < SEARCH_FROM) return null;
  const none = h('p', { class: 'none hw-search-none', hidden: true }, 'Nothing by that name.');
  const input = h('input', { type: 'search', class: 'hw-search-input', placeholder: 'Search', 'aria-label': label, autocomplete: 'off', spellcheck: 'false' });
  input.addEventListener('input', () => {
    const q = input.value.trim().toLowerCase();
    let shown = 0;
    for (const r of rows) { r.hidden = !!q && !r.textContent.toLowerCase().includes(q); if (!r.hidden) shown += 1; }
    none.hidden = shown > 0;
  });
  return h('div', { class: 'hw-search' }, input, none);
}
const FROM = { person: 'A person here', agent: 'An agent’s name' };
const NAME_FROM = { person: 'A person here', agent: 'An agent', birthday: 'A birthday', anniversary: 'An anniversary', place: 'A place in a calendar' };

// On the page: a word added here, or a name speech-to-text gets wrong.
const listed = (e) => !e.source || (e.heard_as || []).length > 0;
const splitHeard = (s) => s.split(',').map((x) => x.trim()).filter(Boolean);

export function householdWordsPage(body) {
  let alive = true, words = null, close = null, counts = null, closeNames = null, hid = '', learned = new Map();
  const q = () => (hid ? `?household=${encodeURIComponent(hid)}` : '');
  const whose = slot();
  const msg = h('p', { class: 'when', role: 'status' });
  const listOf = (...kids) => h('div', { class: 'rows hw-list' }, ...kids);
  const list = slot(group('', { label: 'Household words', list: listOf(loading('rows', 3)) }));
  const add = actionRow({ title: 'Add a word', label: 'Add', btnCls: 'hw-add',
    onClick: () => { if (words) open({ heard_as: [] }, 'new'); } });
  add.button.disabled = true;           // until the household's words are in (7 Dec review)
  const autoSlot = slot(group('', { label: 'Add a word', after: msg }, add));
  body.replaceChildren(blocks(
    intro({ title: 'Household words', short: 'Names speech-to-text gets wrong, and what it writes.',
      more: 'Logos puts them right in what the speaker hears and in voice notes, and tells the agents. To add a word from a chat, tap it in what the agent heard, then Always.' }),
    ...whose.nodes,
    ...list.nodes,
    ...autoSlot.nodes));

  // Known automatically: how many, and the list in a sheet with Leave out / Use again on each.
  function drawAuto() {
    if (!alive) return;
    if (!counts) { autoSlot.fill(group('', { label: 'Add a word', after: msg }, add)); return; }
    const n = counts.count || 0, out = counts.left_out || 0;
    autoSlot.fill(group('', { label: 'Add a word, and the names known automatically', after: msg }, add,
      openRow({ title: 'Names known automatically', cls: 'hw-auto', value: `${n}${out ? ` · ${out} left out` : ''}`,
        label: `Names known automatically: ${n}, from your household, calendars and birthdays${out ? `; ${out} left out` : ''}. See them`,
        onOpen: () => openNames() })));
  }
  // What speech-to-text writes for a name known automatically: the name's own entry (a person's, an agent's), or a new word.
  function fixName(name) {
    if (!words) return;
    if (closeNames) closeNames();
    const i = words.findIndex((w) => w.word.toLowerCase() === name.toLowerCase());
    msg.textContent = '';
    if (i >= 0) open(words[i], i); else open({ word: name, heard_as: [] }, 'new');
  }
  async function openNames() {
    const box = h('div', { class: 'hw-names' }, loading('rows', 4));
    const note = h('p', { class: 'when hw-names-msg', role: 'status' });
    closeNames = sheet({ title: 'Names known automatically', body: [h('p', { class: 'when hw-names-intro' },
      'A near miss of one of these is written as the name. Leave one out if it is changed when it should not be.'), box, note],
    onClose: () => { closeNames = null; } });
    const fill = (d) => {
      const line = (x, out) => h('div', { class: 'st-row hw-name', 'data-name': x.name },
        h('span', { class: 'st-text' }, h('strong', { class: 'st-title' }, x.name), h('span', { class: 'when st-short' }, NAME_FROM[x.from] || '')),
        out ? null : button('Add what it writes', () => fixName(x.name), { cls: 'hw-name-fix', attrs: { 'aria-label': `Add what speech-to-text writes for ${x.name}` } }),
        button(out ? 'Use again' : 'Leave out', (e) => change(x.name, !out, e.target), { cls: 'hw-name-btn', attrs: { 'aria-label': `${out ? 'Use again' : 'Leave out'}: ${x.name}` } }));
      const names = d.names || [], left = d.left_out || [];
      // replaceChildren writes a null as the word "null": only what there is
      const nameRows = names.map((x) => line(x, false));
      box.replaceChildren(...[
        searchBox(nameRows, 'Search the names known automatically'),
        names.length ? h('div', { class: 'rows hw-names-list' }, ...nameRows) : h('p', { class: 'none' }, 'No names yet: they come from the people here, the agents and the calendars.'),
        left.length ? h('h3', { class: 'st-h hw-left-h' }, 'Left out') : null,
        left.length ? h('div', { class: 'rows hw-left-list' }, ...left.map((x) => line(x, true))) : null].filter(Boolean));
      counts = { count: names.length, left_out: left.length };
      drawAuto();
    };
    async function change(name, leave, btn) {
      btn.disabled = true;
      const r = await api(`${PATH}/names${q()}`, { method: 'POST', body: { name, leave_out: leave } }).catch(() => null);
      const d = r ? await r.json().catch(() => ({})) : {};
      if (!r || !r.ok) { btn.disabled = false; note.textContent = d.message || 'That did not save just now.'; return; }
      fill(d);
      note.textContent = leave ? `${name} is left out: speech-to-text no longer uses it.` : `${name} is used again.`;
    }
    try { fill(await getJSON(`${PATH}/names${q()}`)); } catch { box.replaceChildren(h('p', { class: 'none' }, 'The names could not be loaded just now.')); }
  }

  async function save(next, done) {
    if (!words) return false;
    const at = hid;
    msg.textContent = 'Saving…';
    const r = await api(`${PATH}${q()}`, { method: 'PUT', body: { words: next.map(({ word, heard_as, note }) => ({ word, heard_as, note: note || '' })) } }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (at !== hid) return false;         // another household was chosen meanwhile
    if (!r || !r.ok) { msg.textContent = out.message || 'That did not save just now.'; return false; }
    words = out.words || [];
    msg.textContent = done || 'Saved. Speech-to-text uses it within a minute.';
    if (close) { const c = close; close = null; c(); }
    draw();
    return true;
  }

  // The form, in a form sheet (util.js: Cancel and Save always in view): a new word, or what speech-to-text writes for one
  // already here.
  function open(e, i) {
    const isNew = i === 'new';
    const id = (k) => `hw-${k}-${isNew ? 'new' : i}`;
    const word = h('input', { id: id('word'), type: 'text', value: e.word || '', maxlength: 40, autocomplete: 'off', placeholder: 'As it is written', readonly: !!e.source || null });
    const heard = h('input', { id: id('heard'), type: 'text', value: (e.heard_as || []).join(', '), autocomplete: 'off', spellcheck: 'false', placeholder: 'What it writes instead, with commas' });
    const noteIn = h('input', { id: id('note'), type: 'text', value: e.note || '', maxlength: 120, autocomplete: 'off', placeholder: 'Optional: who or what it is' });
    const parts = [];
    if (!isNew) {
      const facts = [e.source && FROM[e.source], e.note, learned.has(e.word.toLowerCase()) && 'Learned from a correction'].filter(Boolean).join(' · ');
      if (facts) parts.push(h('p', { class: 'when' }, facts));
    }
    parts.push(h('div', { class: 'settings-form hw-form st-form' },
      h('label', { for: id('word'), class: 'field-label' }, 'Word'), word,
      h('label', { for: id('heard'), class: 'field-label' }, 'Speech-to-text writes'), heard,
      h('p', { class: 'when' }, 'Only what it gets wrong: a word you also mean (like “rose”) would be changed every time.'),
      h('label', { for: id('note'), class: 'field-label' }, 'Note'), noteIn));
    // A person's or an agent's own name stays; Edit can clear what was added to it.
    if (!isNew && !e.source) {
      parts.push(group('', { label: 'Remove' }, actionRow({ title: 'Remove this word', short: 'Speech-to-text no longer changes it.', label: 'Remove', danger: true,
        btnAttrs: { 'aria-label': `Remove ${e.word}` },
        onClick: async (ev) => {
          ev.target.disabled = true;
          const key = learned.get(e.word.toLowerCase());
          if (key) {                    // a learned word: taken out, and not proposed again
            const r = await api(`${LEARN}/words/${key}`, { method: 'DELETE' }).catch(() => null);
            if (!r || !r.ok) { ev.target.disabled = false; msg.textContent = 'That did not work just now.'; return; }
            if (close) { const c = close; close = null; c(); }
            msg.textContent = `${e.word} removed.`;
            load();
            return;
          }
          if (!await save(words.filter((_, j) => j !== i), `${e.word} removed.`)) ev.target.disabled = false;
        } })));
    }
    const fs = formSheet({ title: isNew ? 'Add a word' : e.word, label: isNew ? 'Add a word' : `Edit ${e.word}`, cls: 'hw-sheet', focus: isNew && !e.word ? word : heard,
      body: h('div', { class: 'st-details' }, ...parts), onClose: () => { close = null; },
      onSave: async () => {
        const w = word.value.trim();
        if (!w) { word.focus(); return 'Write the word first.'; }
        const entry = { word: w, heard_as: splitHeard(heard.value), note: noteIn.value.trim(), source: e.source };
        const next = words.slice();
        const clash = next.findIndex((x, j) => j !== i && x.word.toLowerCase() === w.toLowerCase());
        if (clash >= 0 && isNew) return `${next[clash].word} is on the list already: edit it there.`;
        if (isNew) next.unshift(entry); else next[i] = entry;
        return (await save(next)) || msg.textContent;
      } });
    close = fs.close;
  }

  function line(e, i) {
    const heard = (e.heard_as || []).length ? `Written as ${e.heard_as.join(', ')}` : 'Nothing it gets wrong yet';
    return openRow({ title: e.word, short: [heard, e.note, e.source && FROM[e.source], learned.has(e.word.toLowerCase()) && 'learned'].filter(Boolean).join(' · '), cls: 'hw-row', attrs: { 'data-word': e.word },
      label: `${e.word}: ${heard}`, onOpen: () => { msg.textContent = ''; open(e, i); } });
  }

  function draw() {
    if (!words || !alive) return;
    // One list: the words added here, and a person's or an agent's name once speech-to-text gets it wrong.
    const shown = words.filter(listed), rows = shown.map((e) => line(e, words.indexOf(e)));
    const find = searchBox(rows, 'Search the household words');
    list.fill(group('', { label: 'Household words', list: listOf(...(shown.length ? [...(find ? [find] : []), ...rows]
      : [emptyState({ icon: 'chat', heading: 'No household words yet', text: 'Add a name speech-to-text gets wrong.' })])) }));
  }

  // Whose list: a choice for whoever may open more than one household's, else the household's name (only when there
  // are several households: nothing changes for an install with one).
  function drawWhose(d) {
    const choices = d.households || [];
    if (choices.length > 1) {
      whose.fill(group('', { label: 'Whose words' }, setRow({ title: 'Household', cls: 'hw-household',
        control: choice({ name: 'hw-household', label: 'Household', value: d.household,
          options: choices.map((c) => ({ value: c.id, label: c.name })), onPick: (v) => { if (v !== hid) pick(v); } }) })));
    } else if (d.several && d.household_name) {
      whose.fill(group('', { label: 'Whose words' }, setRow({ title: 'Household', short: `${d.household_name}: only this household’s people and agents use these words.`, cls: 'hw-household' })));
    } else whose.fill();
  }
  // 7 Dec review: another household's list is never saved over this one's. Its words are dropped (an open sheet
  // closes, Add waits) until this one's arrive, and an answer for a household no longer chosen is ignored.
  function pick(v) {
    hid = v; words = null; counts = null; msg.textContent = '';
    if (close) { const c = close; close = null; c(); }
    if (closeNames) closeNames();
    add.button.disabled = true;
    list.fill(group('', { label: 'Household words', list: listOf(loading('rows', 3)) }));
    drawAuto();
    load();
  }
  function load() {
    const want = hid;
    // The words learned from corrections are the signed-in person's household's: marked only on that list.
    const learnt = want ? Promise.resolve(null) : getJSON(LEARN).catch(() => null);
    getJSON(`${PATH}${q()}`).then(async (d) => {
      const l = await learnt;
      if (!alive || want !== hid) return;
      learned = new Map(((l && l.proposals) || []).map((w) => [String(w.word).toLowerCase(), w.key]));
      words = d.words || []; counts = d.names || null; add.button.disabled = false; drawWhose(d); draw(); drawAuto();
    }).catch(() => {
      if (!alive || want !== hid) return;
      words = null;
      list.fill(group('', { label: 'Household words', list: listOf(h('p', { class: 'none' }, 'The words could not be loaded just now.')) }));
    });
  }
  load();
  return () => { alive = false; if (close) close(); if (closeNames) closeNames(); };
}

// "3 words": the row's value in Settings.
export async function householdWordsSummary() {
  const d = await getJSON(PATH);
  const n = (d.words || []).filter(listed).length;
  return n ? `${n} word${n === 1 ? '' : 's'}` : 'None yet';
}
