// Settings › Your voice: "Help the speaker learn my voice" (2 Dec, gateway/voice_learn.py). Opt-in, per person: the
// speaker keeps what it heard you say (only when it clearly recognised your voice), marks what it likely misheard,
// and you can play, correct, delete ("Not me" also tells your voice print) or delete everything. Kept 90 days.
// An admin also sees the wake words: each phrase's strictness now, its bounds, and recent misses (levels only).
import { h, api, getJSON, loading, ask } from './util.js';
import { setRow, explain } from './setting.js';

const BASE = '/api/v2/voice-learn';
const heading = (text) => h('h2', { class: 'label' }, text);
const when = (at) => new Date(at * 1000).toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const WHY = { repeated: 'said again', asked: 'the agent asked what you meant', undo: 'undone' };
const WAKE = { name: 'woken by name', recheck: 'woken on a second listen', followup: 'a follow-up' };

export function doingLine(d) {
  if (!d) return '';
  const parts = [`This week: ${d.turns} thing${d.turns === 1 ? '' : 's'} said to the speaker`];
  if (d.turns) parts.push(`${d.misheard} likely misheard (${Math.round((d.rate || 0) * 100)}%)`);
  parts.push(`${d.wake_misses} missed wake word${d.wake_misses === 1 ? '' : 's'}`);
  if (d.kept != null) parts.push(`${d.kept} clip${d.kept === 1 ? '' : 's'} kept for you`);
  return `${parts.join(', ')}.`;
}

export function voiceLearn(learnBox, wakeBox, { onPrint } = {}) {
  let alive = true, data = null, editing = null;
  const msg = h('p', { class: 'when', role: 'status' });
  const doing = h('p', { class: 'when vl-doing' });
  const list = h('div', { class: 'settings-choices vl-clips' });
  const words = h('div', { class: 'vl-words' });
  const box = h('input', { type: 'checkbox', id: 'vl-on', role: 'switch' });
  box.addEventListener('change', () => toggle(box.checked));
  const deleteAll = h('button', { type: 'button', class: 'btn danger quiet', onclick: () => removeAll() }, 'Delete all');
  learnBox.replaceChildren(heading('Help the speaker learn'), loading('rows', 2));

  async function load() {
    const d = await getJSON(BASE).catch(() => null);
    if (!alive) return;
    if (!d) { learnBox.replaceChildren(heading('Help the speaker learn'), h('p', { class: 'none' }, 'This could not be loaded just now.')); return; }
    data = d;
    box.checked = !!d.on;
    const rules = d.rules || { days: 90 };
    learnBox.replaceChildren(          // the row's own title names it: no section heading over it
      // What is recorded, who may hear it and for how long is never folded away: two short lines in view.
      setRow({ title: 'Help the speaker learn my voice', labelFor: 'vl-on', short: 'Keeps short recordings of what you said, to hear you better.',
        keep: ['Only when it is sure it was you: another voice is never kept.',
          `Only you can listen to them or delete them; deleted after ${rules.days} days.`],
        more: `When it is sure it was you, the speaker keeps a short recording of what you said and what it heard, so it can learn to hear you better. Only you can listen to them or delete them. They stay on this Logos and are deleted after ${rules.days} days. A voice it does not clearly recognise as yours is never kept.`,
        control: h('label', { class: 'switch' }, box, h('span', { class: 'switch-track', 'aria-hidden': 'true' })) }),
      d.available ? '' : h('p', { class: 'none' }, 'Speech to text for the house speaker is not switched on on this Logos yet.'),
      doing, msg, list, words);
    draw();
  }

  function draw() {
    doing.textContent = doingLine(data.doing);
    const clips = data.clips || [];
    if (!clips.length) {
      list.replaceChildren(h('p', { class: 'none' }, data.on ? 'Nothing kept yet. Talk to the speaker as usual.' : 'Nothing kept.'));
    } else {
      list.replaceChildren(...clips.map(row), h('div', { class: 'row' }, deleteAll));
    }
    const ws = data.proposals || [];
    words.replaceChildren(...(ws.length ? [h('h3', { class: 'label' }, 'Words it learned'),
      h('p', { class: 'when' }, 'From your corrections: speech-to-text now puts these right (Settings › Household words).'),
      ...ws.map((w) => h('div', { class: 'voice-row vl-word' },
        h('span', {}, h('strong', {}, w.word), h('span', { class: 'when' }, ` · was heard as “${w.heard_as}”`)),
        h('button', { type: 'button', class: 'btn quiet', 'aria-label': `Remove ${w.word}`, onclick: async (ev) => {
          ev.target.disabled = true;
          const r = await api(`${BASE}/words/${w.key}`, { method: 'DELETE' }).catch(() => null);
          if (r && r.ok) { data.proposals = ws.filter((x) => x.key !== w.key); draw(); } else ev.target.disabled = false;
        } }, 'Remove')))] : []));
  }

  function row(c) {
    const note = h('span', { class: 'when' });
    const signals = (c.signals || []).map((s) => WHY[s] || s);
    const tags = [WAKE[c.wake] || '', c.agent ? `to ${c.agent}` : '', `${Number(c.seconds || 0).toFixed(1)} s`].filter(Boolean).join(' · ');
    const audio = h('audio', { preload: 'none', src: `${BASE}/clips/${c.id}/audio`, class: 'vl-audio' });
    const play = h('button', { type: 'button', class: 'btn quiet vl-play', 'aria-label': `Play ${when(c.at)}`, onclick: () => {
      if (audio.paused) { audio.play().catch(() => { note.textContent = ' Could not play it.'; }); play.textContent = '■'; } else { audio.pause(); audio.currentTime = 0; play.textContent = '▶'; }
    } }, '▶');
    audio.addEventListener('ended', () => { play.textContent = '▶'; });
    const del = (notMe) => h('button', { type: 'button', class: 'btn quiet', onclick: async (ev) => {
      if (notMe && !await ask({ title: 'Not you?', text: 'This recording is deleted, and your voice print is told the speaker took someone else for you, so it becomes stricter.', yes: 'Not me' })) return;
      ev.target.disabled = true;
      const r = await api(notMe ? `${BASE}/clips/${c.id}/not-me` : `${BASE}/clips/${c.id}`, { method: notMe ? 'POST' : 'DELETE' }).catch(() => null);
      const got = r ? await r.json().catch(() => ({})) : {};
      if (r && r.ok) { data.clips = data.clips.filter((x) => x.id !== c.id); draw(); msg.textContent = notMe ? 'Deleted, and your voice print was told.' : 'Deleted.'; if (notMe && got.summary && onPrint) onPrint(got.summary); }
      else { ev.target.disabled = false; note.textContent = ` ${got.message || 'That did not work.'}`; }
    } }, notMe ? 'Not me' : 'Delete');
    const heard = c.said != null
      ? h('span', { class: 'vl-heard' }, h('s', {}, `“${c.heard}”`), ' ', h('strong', {}, `“${c.said}”`))
      : h('span', { class: 'vl-heard' }, `“${c.heard}”`);
    const fix = h('button', { type: 'button', class: 'btn quiet', onclick: () => { editing = c.id; draw(); } }, c.said != null ? 'Edit' : 'Correct');
    const body = [h('span', {}, h('strong', {}, when(c.at)), h('span', { class: 'when' }, ` · ${tags}`),
      c.misheard ? h('span', { class: 'chip vl-misheard' }, signals.length ? `likely misheard: ${signals.join(', ')}` : 'corrected') : ''), heard, note];
    if (editing === c.id) {
      const input = h('input', { type: 'text', class: 'vl-said', value: c.said || c.heard, maxlength: '500', 'aria-label': 'What you actually said' });
      const save = h('button', { type: 'button', class: 'btn', onclick: async () => {
        save.disabled = true;
        const r = await api(`${BASE}/clips/${c.id}`, { method: 'PATCH', body: { said: input.value } }).catch(() => null);
        const got = r ? await r.json().catch(() => ({})) : {};
        if (r && r.ok && got.clip) {
          Object.assign(c, got.clip); editing = null; draw();
          msg.textContent = (got.added_words || []).length ? `Thanks. It will now hear ${got.added_words.join(', ')} right.` : 'Thanks: that helps it learn.';
        } else { save.disabled = false; note.textContent = ' That did not work.'; }
      } }, 'Save');
      body.push(h('form', { class: 'row vl-edit', onsubmit: (e) => { e.preventDefault(); save.click(); } },
        h('label', { class: 'when' }, 'What you actually said'), input, save,
        h('button', { type: 'button', class: 'btn quiet', onclick: () => { editing = null; draw(); } }, 'Cancel')));
    }
    return h('div', { class: 'vl-clip' }, h('div', { class: 'vl-clip-text' }, ...body),
      h('div', { class: 'row vl-actions' }, play, audio, fix, del(false), del(true)));
  }

  async function toggle(on) {
    box.disabled = true;
    let remove = false;
    if (!on && (data.clips || []).length) {
      remove = await ask({ title: 'Delete what is kept?', text: `${data.clips.length} recording${data.clips.length === 1 ? ' is' : 's are'} kept. Delete ${data.clips.length === 1 ? 'it' : 'them'} now? (Otherwise they are deleted after 90 days.)`, yes: 'Delete', danger: true });
    }
    const r = await api(BASE, { method: 'PUT', body: { on, delete: !!remove } }).catch(() => null);
    box.disabled = false;
    if (!r || !r.ok) { box.checked = !on; msg.textContent = 'That did not work just now.'; return; }
    const got = await r.json().catch(() => ({}));
    data.on = on;
    if (got.deleted) data.clips = [];
    msg.textContent = on ? 'On: the speaker keeps what you say when it is sure it is you.' : `Off.${got.deleted ? ` ${got.deleted} deleted.` : ''}`;
    draw();
  }

  async function removeAll() {
    if (!await ask({ title: 'Delete all recordings?', text: 'Everything the speaker kept of your voice is deleted.', yes: 'Delete all', danger: true })) return;
    const r = await api(`${BASE}/clips`, { method: 'DELETE' }).catch(() => null);
    if (r && r.ok) { data.clips = []; msg.textContent = 'All deleted.'; draw(); } else msg.textContent = 'That did not work just now.';
  }

  async function wake() {
    const d = await getJSON(`${BASE}/wake`).catch(() => null);
    if (!alive || !d || !(d.phrases || []).length) return;
    wakeBox.hidden = false;
    const fmt = (x) => Number(x).toFixed(2);
    wakeBox.replaceChildren(heading('Wake words'),
      h('div', { class: 'settings-choices vl-wake' }, ...d.phrases.map((p) => h('div', { class: 'vl-phrase' },
        h('div', {}, h('strong', {}, p.phrase), h('span', { class: 'when' },
          ` · ${fmt(p.threshold)}${p.threshold !== p.base ? ` (set ${fmt(p.base)})` : ''} · boost ${Number(p.boost).toFixed(2)} · limits ${fmt(p.lowest)}–${fmt(p.highest)}`)),
        h('div', { class: 'when' }, `Last 14 days: ${p.wakes} wakes, ${p.misses} missed, ${p.false} false, ${p.maybes} maybes.${p.why ? ` Last change: ${p.why}.` : ''}`),
        ...(p.recent || []).slice(0, 3).map((r) => h('div', { class: 'when vl-miss' },
          `${when(r.at)} · ${{ retry: 'said again', words: 'name in the words', recheck: 'second listen', false: 'false wake' }[r.kind] || r.kind}`
          + `${r.loud != null ? ` · loudest ${Math.round(r.loud)} dBFS, room ${Math.round(r.room)} dBFS, raised ${Math.round(r.gain)} dB` : ''}`))))),
      h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn quiet', onclick: async () => {
        if (!await ask({ title: 'Back to the set values?', text: 'Every name goes back to the strictness its agent sets.', yes: 'Reset' })) return;
        const r = await api(`${BASE}/wake/reset`, { method: 'POST' }).catch(() => null);
        if (r && r.ok) wake();
      } }, 'Reset tuning')));
    explain(wakeBox, { short: 'Each name’s strictness: a lower number wakes more readily.',
      more: 'Each name\'s strictness, tuned a small step at a time from missed and false wakes (never from one alone, and never past its limits). Lower wakes more readily.' });
  }

  return {
    load: (admin) => { load(); if (admin) wake(); },
    destroy: () => { alive = false; },
  };
}
