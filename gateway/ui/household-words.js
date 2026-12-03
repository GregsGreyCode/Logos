// Settings › Household words (28 Nov): names speech-to-text gets wrong, and what it writes instead.
// Logos puts them right in what the house speaker hears and in voice notes, and tells the agents
// (gateway/household_words_api.py). People's and agents' own names join by themselves; anyone in the
// household can add what speech-to-text writes for them, or another word.
// One line a word (Greg, 3 Dec): the word and what it is written as; the line opens a sheet with all of it, Edit's
// form and Remove. Add a word is a row with a small button, its form in a sheet too.
import { h, api, getJSON, loading, emptyState, sheet } from './util.js';
import { intro, group, actionRow, openRow, blocks, slot } from './setting.js';

const PATH = '/api/v2/household-words';
const FROM = { person: 'A person here', agent: 'An agent’s name' };

const splitHeard = (s) => s.split(',').map((x) => x.trim()).filter(Boolean);

export function householdWordsPage(body) {
  let alive = true, words = null, close = null;
  const msg = h('p', { class: 'when', role: 'status' });
  const listOf = (...kids) => h('div', { class: 'rows hw-list' }, ...kids);
  const list = slot(group('Words', { label: 'Household words', list: listOf(loading('rows', 3)) }));
  const add = actionRow({ title: 'Add a word', short: 'A name speech-to-text gets wrong.', label: 'Add', btnCls: 'hw-add',
    onClick: () => open({ heard_as: [] }, 'new') });
  body.replaceChildren(blocks(
    intro({ title: 'Household words', short: 'Names speech-to-text gets wrong, and what it writes.',
      more: 'Names speech-to-text gets wrong, and what it writes instead. Logos puts them right in what the speaker hears and in voice notes, and tells the agents. People’s and agents’ names are here already.' }),
    ...list.nodes,
    group('', { label: 'Add a word', after: msg }, add)));

  async function save(next, done) {
    msg.textContent = 'Saving…';
    const r = await api(PATH, { method: 'PUT', body: { words: next.map(({ word, heard_as, note }) => ({ word, heard_as, note: note || '' })) } }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { msg.textContent = out.message || 'That did not save just now.'; return false; }
    words = out.words || [];
    msg.textContent = done || 'Saved. Speech-to-text uses it within a minute.';
    if (close) { const c = close; close = null; c(); }
    draw();
    return true;
  }

  // The form, in a sheet: a new word, or what speech-to-text writes for one already here.
  function form(e, i, note) {
    const isNew = i === 'new';
    const id = (k) => `hw-${k}-${isNew ? 'new' : i}`;
    const word = h('input', { id: id('word'), type: 'text', value: e.word || '', maxlength: 40, autocomplete: 'off', placeholder: 'As it is written', readonly: !!e.source || null });
    const heard = h('input', { id: id('heard'), type: 'text', value: (e.heard_as || []).join(', '), autocomplete: 'off', spellcheck: 'false', placeholder: 'What it writes instead, with commas' });
    const noteIn = h('input', { id: id('note'), type: 'text', value: e.note || '', maxlength: 120, autocomplete: 'off', placeholder: 'Optional: who or what it is' });
    const say = (t) => { msg.textContent = t; note.textContent = t; };
    const f = h('form', { class: 'settings-form hw-form st-form', 'aria-label': isNew ? 'Add a word' : `Edit ${e.word}`, onsubmit: async (ev) => {
      ev.preventDefault();
      const w = word.value.trim();
      if (!w) { say('Write the word first.'); word.focus(); return; }
      const entry = { word: w, heard_as: splitHeard(heard.value), note: noteIn.value.trim(), source: e.source };
      const next = words.slice();
      const clash = next.findIndex((x, j) => j !== i && x.word.toLowerCase() === w.toLowerCase());
      if (clash >= 0 && isNew) { say(`${next[clash].word} is on the list already: edit it there.`); return; }
      if (isNew) next.unshift(entry); else next[i] = entry;
      if (!await save(next)) note.textContent = msg.textContent;
    } },
    h('label', { for: id('word'), class: 'field-label' }, 'Word'), word,
    h('label', { for: id('heard'), class: 'field-label' }, 'Speech-to-text writes'), heard,
    h('p', { class: 'when' }, 'Only what it gets wrong: a word you also mean (like “rose”) would be changed every time.'),
    h('label', { for: id('note'), class: 'field-label' }, 'Note'), noteIn,
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn' }, 'Save'),
      h('button', { type: 'button', class: 'btn quiet', onclick: () => { msg.textContent = ''; if (close) close(); } }, 'Cancel')));
    setTimeout(() => (isNew ? word : heard).focus(), 0);
    return f;
  }

  function open(e, i) {
    const isNew = i === 'new';
    const note = h('p', { class: 'when', role: 'status' });
    const parts = [];
    if (!isNew) {
      const facts = [e.source && FROM[e.source], e.note].filter(Boolean).join(' · ');
      if (facts) parts.push(h('p', { class: 'when' }, facts));
    }
    parts.push(form(e, i, note), note);
    // A person's or an agent's own name stays; Edit can clear what was added to it.
    if (!isNew && !e.source) {
      parts.push(group('', { label: 'Remove' }, actionRow({ title: 'Remove this word', short: 'Speech-to-text no longer changes it.', label: 'Remove', danger: true,
        btnAttrs: { 'aria-label': `Remove ${e.word}` },
        onClick: async (ev) => { ev.target.disabled = true; if (!await save(words.filter((_, j) => j !== i), `${e.word} removed.`)) ev.target.disabled = false; } })));
    }
    close = sheet({ title: isNew ? 'Add a word' : e.word, body: h('div', { class: 'st-details' }, ...parts), onClose: () => { close = null; } });
  }

  function line(e, i) {
    const heard = (e.heard_as || []).length ? `Written as ${e.heard_as.join(', ')}` : 'Nothing it gets wrong yet';
    return openRow({ title: e.word, short: [heard, e.note, e.source && FROM[e.source]].filter(Boolean).join(' · '), cls: 'hw-row', attrs: { 'data-word': e.word },
      label: `${e.word}: ${heard}`, onOpen: () => { msg.textContent = ''; open(e, i); } });
  }

  function draw() {
    if (!words || !alive) return;
    if (!words.length) {
      list.fill(group('Words', { label: 'Household words', list: listOf(emptyState({ icon: 'chat', heading: 'No household words yet', text: 'Add a name speech-to-text gets wrong.' })) }));
      return;
    }
    // A group each (3 Dec: a wide screen sets them side by side): the words added here, then people's and agents' names.
    const sets = [['Words', (e) => !FROM[e.source]], ['People', (e) => e.source === 'person'], ['Agents', (e) => e.source === 'agent']]
      .map(([title, is]) => [title, words.filter(is)]).filter(([, ws]) => ws.length);
    list.fill(sets.map(([title, ws]) => group(title, { label: `Household words: ${title}`, list: listOf(...ws.map((e) => line(e, words.indexOf(e)))) })));
  }

  getJSON(PATH).then((d) => { words = d.words || []; draw(); })
    .catch(() => list.fill(group('Words', { label: 'Household words', list: listOf(h('p', { class: 'none' }, 'The words could not be loaded just now.')) })));
  return () => { alive = false; if (close) close(); };
}

// "3 words": the row's value in Settings.
export async function householdWordsSummary() {
  const d = await getJSON(PATH);
  const n = (d.words || []).length;
  return n ? `${n} word${n === 1 ? '' : 's'}` : 'None yet';
}
