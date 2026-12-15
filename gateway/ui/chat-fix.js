// One-tap correction (4 Dec): in a chat, what speech-to-text heard (your voice message's transcript, the agent's
// 🎙️ "…" echo of a voice note, what the house speaker heard) is shown word by word; tap a word for a small form sheet:
// what was heard, how it should be written, and Always or Just here.
//   - Always adds the pair to Settings › Household words (POST /api/v2/household-words/fix): voice notes and the
//     speaker write it that way from the next transcript. The chat's status line says so, with Undo.
//   - Just here only changes the words shown on this screen (until it is reloaded); nothing is sent, the agent is not
//     asked again.
// Either way the words shown here change at once.
import { h, api, formSheet } from './util.js';

const PATH = '/api/v2/household-words/fix';
const WORD = /([\p{L}\p{M}]+(?:['’-][\p{L}\p{M}]+)*)/u;

// hermes's echo of a voice note's transcript: 🎙️ "…" (its locale string transcript_echo_short).
export function echoWords(body) {
  const m = /^\s*🎙️?\s*"([\s\S]*)"\s*$/u.exec(String(body || ''));
  return m ? m[1] : null;
}

const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// `text` with the fixes made here applied: [[heard, written], ...], whole words, any case.
export function applyFixes(text, fixes) {
  let out = String(text || '');
  for (const [heard, written] of fixes || []) {
    out = out.replace(new RegExp(`(?<![\\p{L}\\p{M}])${esc(heard).replace(/\s+/g, '\\s+')}(?![\\p{L}\\p{M}])`, 'giu'), written);
  }
  return out;
}

// The words of a transcript as buttons (text between them kept as it is): `onWord(word)` on a tap or Enter.
export function fixableWords(text, onWord) {
  // split() with the word in a group: the words are at the odd places, what lies between them at the even ones.
  return String(text || '').split(WORD).map((part, i) => (i % 2
    ? h('button', { type: 'button', class: 'mx-w', title: 'Fix this word', 'aria-label': `Fix “${part}”`,
      onclick: (e) => { e.stopPropagation(); onWord(part); } }, part)
    : part)).filter((p) => p !== '');
}

// The sheet. `heard`: the word tapped ('' from "Fix a word"). `onLocal(heard, written)`: change the words shown.
// `say(nodeOrText)`: the chat's status line. Returns the sheet's close().
export function openFix({ heard = '', onLocal, say }) {
  const uid = Math.random().toString(36).slice(2, 8);
  const heardIn = h('input', { id: `fx-heard-${uid}`, type: 'text', value: heard, maxlength: 40, autocomplete: 'off', spellcheck: 'false',
    placeholder: 'The word as it was written' });
  const writtenIn = h('input', { id: `fx-written-${uid}`, type: 'text', value: heard, maxlength: 40, autocomplete: 'off', spellcheck: 'false',
    placeholder: 'How it should be written' });
  const radio = (value, label, hint, checked) => h('label', { class: 'fx-choice' },
    h('input', { type: 'radio', name: `fx-where-${uid}`, value, checked }),
    h('span', {}, h('strong', {}, label), h('span', { class: 'when' }, hint)));
  const always = radio('always', 'Always', 'Voice notes and the speaker write it this way from now on. Kept in Settings › Household words.', true);
  const here = radio('here', 'Just here', 'Only on this screen. Nothing is sent.', false);
  const fs = formSheet({ title: 'Fix a word', label: 'Fix a word', cls: 'fx-sheet', focus: writtenIn, save: 'Save',
    ready: () => !!heardIn.value.trim() && !!writtenIn.value.trim() && writtenIn.value.trim() !== heardIn.value.trim(),
    body: h('div', { class: 'settings-form st-form fx-form' },
      h('label', { for: heardIn.id, class: 'field-label' }, 'Heard'), heardIn,
      h('label', { for: writtenIn.id, class: 'field-label' }, 'Written as'), writtenIn,
      h('fieldset', { class: 'fx-where' }, h('legend', { class: 'field-label' }, 'Where'), always, here)),
    onSave: async () => {
      const from = heardIn.value.trim(), to = writtenIn.value.trim();
      if (always.querySelector('input').checked === false) {
        onLocal(from, to);
        say(`“${from}” shows as “${to}” here only.`);
        return true;
      }
      const r = await api(PATH, { method: 'POST', body: { heard: from, word: to } }).catch(() => null);
      const d = r ? await r.json().catch(() => ({})) : {};
      if (!r || !r.ok) return d.message || 'That did not save just now.';
      onLocal(from, d.word || to);
      if (d.already) { say(`“${from}” is written “${d.word || to}” already.`); return true; }
      const undo = h('button', { type: 'button', class: 'linkish mx-fix-undo', onclick: async () => {
        undo.disabled = true;
        const u = await api(PATH, { method: 'POST', body: { heard: from, word: d.word || to, undo: true, created: !!d.created, moved_from: d.moved_from || '' } }).catch(() => null);
        if (u && u.ok) { onLocal(from, null); say(`Undone: “${from}” is no longer changed.`); } else { undo.disabled = false; say('That could not be undone just now.'); }
      } }, 'Undo');
      say(h('span', {}, `Saved: “${from}” is written “${d.word || to}” from the next voice note. `, undo));
      return true;
    } });
  return fs.close;
}
