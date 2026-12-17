// An agent's voices at the house speaker, on the agent's own settings page (they were a group of Settings › Speaker):
// each language it speaks there, on or off (one at least stays on: a language that is off is answered in the agent's
// main one), and each language's voice, with a sample to play. The full list opens in a sheet. What the speaker
// itself needs (its speed, button, wake words) stays in Settings › Speaker.
import { h, api, getJSON, icon, ICONS, sheet, isAdmin, adminName } from './util.js';
import { setRow, toggle, valueButton, openRow } from './setting.js';

const LANG_NAMES = { en: 'English', fr: 'French' };

// voices = speakerVoices(msg): voices.load() gives the speaker's data (its agents, voices, languages);
// voices.rows(a, redraw) the rows of one agent; voices.stop() ends a sample and frees what was fetched.
export function speakerVoices(msg) {
  let alive = true, playing = null, data = null;
  const player = new Audio();
  const urls = {};
  const stop = () => { player.pause(); if (playing) { playing.replaceChildren(icon(ICONS.play)); playing.setAttribute('aria-label', playing.dataset.label); } playing = null; };
  player.addEventListener('ended', stop);
  async function play(btn, voice, note = msg) {
    if (playing === btn) { stop(); return; }
    stop(); note.textContent = '';
    btn.disabled = true;
    try {
      if (!urls[voice]) {
        const r = await api(`/api/v2/speaker/sample?voice=${encodeURIComponent(voice)}`);
        if (!r.ok) { const d = await r.json().catch(() => ({})); note.textContent = d.message || 'The sample could not be played just now.'; return; }
        urls[voice] = URL.createObjectURL(await r.blob());
      }
      if (!alive) return;
      player.src = urls[voice]; await player.play();
      playing = btn; btn.replaceChildren(icon(ICONS.stop)); btn.setAttribute('aria-label', 'Stop the sample');
    } catch (e) { note.textContent = 'The sample could not be played just now.'; } finally { btn.disabled = false; }
  }
  const playBtn = (v, note) => {
    const label = `Play a sample of ${v.name}`;
    const btn = h('button', { type: 'button', class: 'icon-btn voice-play', 'aria-label': label, 'data-label': label, title: 'Play a sample',
      onclick: () => play(btn, v.id, note) }, icon(ICONS.play));
    return btn;
  };
  const keyOf = (lang) => (lang === 'fr' ? ['voice_fr', 'default_fr'] : ['voice', 'default']);
  // The full list for one language, as radio buttons, each with its sample.
  function choiceList(a, voices, lang, note, after) {
    const [key, def] = keyOf(lang), usual = a[def];
    return h('div', { class: 'settings-choices voice-list', role: 'radiogroup', 'aria-label': `${a.display_name}: ${lang === 'fr' ? 'French voice' : 'voice'}` },
      voices.map((v) => h('div', { class: 'voice-row' },
        h('label', { class: 'appearance-mode choice' },
          h('input', { type: 'radio', name: `voice-${lang}-${a.name}`, value: v.id, checked: v.id === a[key], onchange: async () => {
            const r = await api(`/api/v2/agents/${a.name}/speaker-voice`, { method: 'PUT', body: { [key]: v.id === usual ? '' : v.id } }).catch(() => null);
            note.textContent = r && r.ok ? `Saved: ${a.display_name} speaks${lang === 'fr' ? ' French' : ''} as ${v.name} from its next answer.` : 'That could not be saved just now.';
            if (r && r.ok) { a[key] = v.id; after(); }
          } }),
          h('span', {}, h('strong', {}, v.name), h('span', { class: 'when' }, `${v.accent} ${v.who}${v.id === usual ? ' · its usual voice' : ''}`))),
        playBtn(v, note))));
  }
  // One language's sheet (3 Dec: rows of one shape): whether the agent speaks it (a switch; the last one on stays on),
  // then every voice, grouped by language, each with its sample.
  const openAgents = new Set();
  function picker(a, first, redraw) {
    const note = h('p', { class: 'when appearance-note', role: 'status' });
    const lang = (data.installed || []).find((l) => l.code === first) || { code: first, name: LANG_NAMES[first] || first };
    const on = a.languages || ['en'];
    const isOn = on.includes(first);
    const sw = toggle({ id: `lang-${a.name}-${first}`, label: `${a.display_name} speaks ${lang.name}`, checked: isOn, disabled: isOn && on.length === 1,
      onChange: async (want, e) => {
        e.target.disabled = true;
        const next = want ? [...(a.languages || ['en']), first] : (a.languages || ['en']).filter((c) => c !== first);
        if (!await setLanguages(a, next, note)) e.target.checked = !want;
        const now = a.languages || ['en'];
        e.target.disabled = now.includes(first) && now.length === 1;
        redraw();
      } });
    const groups = (data.installed || []).map((l) => {
      const voices = (data.voices || []).filter((v) => (v.lang || 'en') === l.code);
      return h('section', { class: 'pick-group', 'aria-label': l.name, 'data-lang': l.code }, h('h3', { class: 'label' }, l.name),
        choiceList(a, voices, l.code, note, redraw));
    });
    sheet({ title: `${a.display_name}'s voice`, body: [h('div', { class: 'st-list speaker-lang-switch' },
      setRow({ title: `Speaks ${lang.name}`, short: on.length === 1 && isOn ? 'At least one language stays on.' : 'Off: answered in its main language.', labelFor: sw.input.id, control: sw })),
    note, ...groups], onClose: stop });
    const at = document.querySelector(`.pick-group[data-lang="${first}"]`);
    if (at && first !== 'en') at.scrollIntoView({ block: 'start' });
  }
  async function setLanguages(a, on, note) {
    const off = (data.installed || []).map((l) => l.code).filter((c) => !on.includes(c));
    const r = await api(`/api/v2/agents/${a.name}/speaker-languages`, { method: 'PUT', body: { off } }).catch(() => null);
    if (r && r.ok) { a.languages = (await r.json()).languages; note.textContent = 'Saved: from its next answer.'; return true; }
    const d = r ? await r.json().catch(() => ({})) : {};
    note.textContent = d.message || 'That could not be saved just now.';
    return false;
  }
  function addLanguage(a) {
    const more = data.more || [];
    const admin = isAdmin();
    sheet({ title: 'Add a language', body: [
      h('p', { class: 'when' }, 'Logos understands these, but has no voice for them yet:'),
      h('div', { class: 'rows' }, more.map((l) => h('div', { class: 'row-item lang-more' }, h('strong', {}, l.name),
        h('span', { class: 'when' }, 'Needs a voice installed first')))),
      admin ? h('p', { class: 'when' }, 'Adding a voice is a change to Logos itself: see the voice guide in its docs.')
        : h('p', { class: 'empty-ask' }, `Ask ${adminName()} to add a voice for one.`),
    ] });
  }
  // One agent's rows: a language each (its voice, or that it is off), More languages last.
  function rows(a, redraw) {
    const on = a.languages || ['en'];
    const voice = (code) => (data.voices || []).find((x) => x.id === a[keyOf(code)[0]]) || { id: a[keyOf(code)[0]], name: a[keyOf(code)[0]], accent: '', who: '' };
    const main = on[0];
    const attrs = (extra = {}) => ({ 'data-agent': a.name, ...extra });
    return [...(data.installed || []).map((l) => {
      const v = voice(l.code);
      const isOn = on.includes(l.code);
      return setRow({ title: `${l.name} voice`, short: !isOn ? `Off: answered in ${LANG_NAMES[main] || main} instead`
          : !a.speaks ? 'Not on the speaker yet: this is how it will sound' : `${v.accent || ''} ${v.who || ''}`.trim() || 'At the house speaker',
        cls: `speaker-lang${isOn ? '' : ' off'}`, attrs: attrs({ 'data-lang': l.code }),
        control: valueButton({ value: isOn ? v.name : 'Off', label: `${a.display_name}'s ${l.name} voice`, cls: 'voice-change', onOpen: () => picker(a, l.code, redraw) }) });
    }),
    openRow({ title: 'More languages', short: 'Those Logos has no voice for yet', cls: 'speaker-add', attrs: attrs(), onOpen: () => addLanguage(a) })];
  }
  async function load() {
    const d = await getJSON('/api/v2/speaker');
    data = { installed: [{ code: 'en', name: 'English' }, { code: 'fr', name: 'French' }], more: [], ...d };
    data.agents = (d.agents || []).map((a) => ({ languages: ['en', 'fr'], ...a }));
    return data;
  }
  return { load, rows, stop: () => { alive = false; stop(); Object.values(urls).forEach((u) => URL.revokeObjectURL(u)); } };
}
