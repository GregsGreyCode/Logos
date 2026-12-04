// Settings › Your voice: "Help the speaker learn my voice" (2 Dec, gateway/voice_learn.py). Opt-in, per person: the
// speaker keeps what it heard you say (only when it clearly recognised your voice), marks what it likely misheard,
// and you can play, correct, delete ("Not me" also tells your voice print) or delete everything. Kept 90 days.
// The wake words each agent answers to go to onWake (Settings › Your voice › Wake words); an admin also sees each
// phrase's strictness now (its sensitivity), its bounds, and recent misses (levels only).
// The same rows as every Settings page (3 Dec): one line a recording, opening a sheet with Play, Correct,
// Delete and Not me; Delete all last, in red; the week's numbers and each wake word's tuning behind ⓘ.
import { h, api, getJSON, loading, ask, sheet, formSheet } from './util.js';
import { setRow, group, actionRow, openRow, button } from './setting.js';

const BASE = '/api/v2/voice-learn';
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
// The same, short enough for one line.
const doingShort = (d) => (d ? `${d.turns} said, ${d.misheard} likely misheard, ${d.wake_misses} missed wake word${d.wake_misses === 1 ? '' : 's'}` : '');

export function voiceLearn(learnBox, wakeBox, { onPrint, onWake } = {}) {
  let alive = true, data = null, close = null;
  const msg = h('p', { class: 'when', role: 'status' });
  const list = h('div', { class: 'settings-choices vl-clips' });
  const words = h('div', { class: 'vl-words' });
  const doingRow = h('div', { class: 'vl-doing-row' });
  const box = h('input', { type: 'checkbox', id: 'vl-on', role: 'switch' });
  box.addEventListener('change', () => toggle(box.checked));
  const shut = () => { if (close) { const c = close; close = null; c(); } };
  learnBox.replaceChildren(h('h2', { class: 'st-h' }, 'Help the speaker learn'), loading('rows', 2));

  async function load() {
    const d = await getJSON(BASE).catch(() => null);
    if (!alive) return;
    if (!d) { learnBox.replaceChildren(group('Help the speaker learn', setRow({ title: 'Help the speaker learn', short: 'This could not be loaded just now.' }))); return; }
    data = d;
    box.checked = !!d.on;
    const rules = d.rules || { days: 90 };
    learnBox.replaceChildren(
      // What is recorded, who may hear it and for how long is never folded away: two short lines in view.
      group('Help the speaker learn', { label: 'Learning from what you say' },
        setRow({ title: 'Help the speaker learn my voice', labelFor: 'vl-on', short: 'Keeps short recordings of what you said.',
          keep: ['Only when it is sure it was you: another voice is never kept.',
            `Only you can listen to them or delete them; deleted after ${rules.days} days.`],
          more: `When it is sure it was you, the speaker keeps a short recording of what you said and what it heard, so it can learn to hear you better. Only you can listen to them or delete them. They stay on this Logos and are deleted after ${rules.days} days. A voice it does not clearly recognise as yours is never kept.`,
          control: h('label', { class: 'switch' }, box, h('span', { class: 'switch-track', 'aria-hidden': 'true' })) }),
        d.available ? null : setRow({ title: 'Not on yet', short: 'Speech to text for the speaker is not switched on here.' }),
        doingRow),
      group('Kept recordings', { list, label: 'Kept recordings' }),
      words, msg);
    draw();
  }

  function draw() {
    const dr = setRow({ title: 'This week', short: doingShort(data.doing), more: h('p', { class: 'vl-doing' }, doingLine(data.doing)), cls: 'vl-doing-row' });
    learnBox.querySelector('.vl-doing-row').replaceWith(dr);
    const clips = data.clips || [];
    if (!clips.length) {
      list.replaceChildren(setRow({ title: 'Nothing kept', short: data.on ? 'Talk to the speaker as usual.' : 'It is off.', cls: 'vl-none' }));
    } else {
      list.replaceChildren(...clips.map(row),
        actionRow({ title: 'Delete all', short: 'Every recording it kept of your voice.', label: 'Delete all', danger: true, onClick: () => removeAll() }));
    }
    const ws = data.proposals || [];
    words.replaceChildren(...(ws.length ? [group('Words it learned', { label: 'Words it learned', note: 'From your corrections: speech-to-text now puts these right.' },
      ...ws.map((w) => setRow({ title: w.word, short: `Was heard as “${w.heard_as}”`, cls: 'vl-word',
        control: button('Remove', async (ev) => {
          ev.target.disabled = true;
          const r = await api(`${BASE}/words/${w.key}`, { method: 'DELETE' }).catch(() => null);
          if (r && r.ok) { data.proposals = ws.filter((x) => x.key !== w.key); draw(); } else ev.target.disabled = false;
        }, { danger: true, attrs: { 'aria-label': `Remove ${w.word}` } }) })))] : []));
  }

  // One recording: when, and what it heard (or what you said); the rest, and what can be done, in its sheet.
  function row(c) {
    const heard = c.said != null ? `“${c.said}” (heard “${c.heard}”)` : `“${c.heard}”`;
    return openRow({ title: when(c.at), short: `${heard}${c.misheard ? ' · likely misheard' : ''}`, cls: 'vl-clip', attrs: { 'data-id': c.id },
      label: `${when(c.at)}: ${c.said != null ? c.said : c.heard}`, onOpen: () => details(c) });
  }

  function details(c) {
    const note = h('p', { class: 'when', role: 'status' });
    const signals = (c.signals || []).map((s) => WHY[s] || s);
    const tags = [WAKE[c.wake] || '', c.agent ? `to ${c.agent}` : '', `${Number(c.seconds || 0).toFixed(1)} s`].filter(Boolean).join(' · ');
    const audio = h('audio', { preload: 'none', src: `${BASE}/clips/${c.id}/audio`, class: 'vl-audio' });
    const play = actionRow({ title: 'Listen', short: 'What the speaker kept.', label: '▶ Play', btnCls: 'vl-play', btnAttrs: { 'aria-label': `Play ${when(c.at)}` },
      onClick: () => {
        const b = play.button;
        if (audio.paused) { audio.play().catch(() => { note.textContent = 'Could not play it.'; }); b.textContent = '■ Stop'; } else { audio.pause(); audio.currentTime = 0; b.textContent = '▶ Play'; }
      } });
    audio.addEventListener('ended', () => { play.button.textContent = '▶ Play'; });
    const correct = actionRow({ title: c.said != null ? 'What you said' : 'Correct it', short: 'Helps it hear you right next time.', label: c.said != null ? 'Edit' : 'Correct',
      onClick: () => {
        // A form sheet on top of this one (util.js; 3 Dec): Cancel and Save always in view.
        const input = h('input', { type: 'text', id: 'vl-said', class: 'vl-said', value: c.said || c.heard, maxlength: '500' });
        formSheet({ title: 'What you actually said', cls: 'vl-edit', focus: input,
          body: h('div', { class: 'st-form' }, h('label', { for: 'vl-said', class: 'field-label' }, 'What you actually said'), input,
            h('p', { class: 'when' }, `It heard “${c.heard}”.`)),
          onSave: async ({ close: done }) => {
            const r = await api(`${BASE}/clips/${c.id}`, { method: 'PATCH', body: { said: input.value } }).catch(() => null);
            const got = r ? await r.json().catch(() => ({})) : {};
            if (!(r && r.ok && got.clip)) return 'That did not work.';
            Object.assign(c, got.clip); done(); shut(); draw();
            msg.textContent = (got.added_words || []).length ? `Thanks. It will now hear ${got.added_words.join(', ')} right.` : 'Thanks: that helps it learn.';
            return true;
          } });
      } });
    const del = (notMe) => actionRow({ title: notMe ? 'Not me' : 'Delete', danger: true,
      short: notMe ? 'Deleted, and your voice print becomes stricter.' : 'Only this recording.', label: notMe ? 'Not me' : 'Delete',
      onClick: async (ev) => {
        if (notMe && !await ask({ title: 'Not you?', text: 'This recording is deleted, and your voice print is told the speaker took someone else for you, so it becomes stricter.', yes: 'Not me' })) return;
        ev.target.disabled = true;
        const r = await api(notMe ? `${BASE}/clips/${c.id}/not-me` : `${BASE}/clips/${c.id}`, { method: notMe ? 'POST' : 'DELETE' }).catch(() => null);
        const got = r ? await r.json().catch(() => ({})) : {};
        if (r && r.ok) {
          data.clips = data.clips.filter((x) => x.id !== c.id); shut(); draw();
          msg.textContent = notMe ? 'Deleted, and your voice print was told.' : 'Deleted.';
          if (notMe && got.summary && onPrint) onPrint(got.summary);
        } else { ev.target.disabled = false; note.textContent = got.message || 'That did not work.'; }
      } });
    const heard = c.said != null
      ? h('p', { class: 'vl-heard' }, h('s', {}, `“${c.heard}”`), ' ', h('strong', {}, `“${c.said}”`))
      : h('p', { class: 'vl-heard' }, `“${c.heard}”`);
    close = sheet({ title: when(c.at), onClose: () => { close = null; audio.pause(); },
      body: h('div', { class: 'st-details vl-clip-details' }, heard,
        h('p', { class: 'when' }, [tags, c.misheard ? (signals.length ? `likely misheard: ${signals.join(', ')}` : 'corrected') : ''].filter(Boolean).join(' · ')),
        group('', { label: 'What to do with it' }, play, correct, del(false), del(true)), audio, note) });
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

  async function wake(admin) {
    const d = await getJSON(`${BASE}/wake`).catch(() => null);
    if (!alive) return;
    if (onWake) onWake(d);
    // The tuning: an admin's, from a server that sends it.
    if (!admin || !d || d.admin === false || !(d.phrases || []).length || d.phrases[0].threshold == null) return;
    wakeBox.hidden = false;
    const fmt = (x) => Number(x).toFixed(2);
    wakeBox.replaceChildren(group('Sensitivity', { label: 'Wake word tuning', note: `Each name’s strictness: lower wakes more readily.${d.household_name ? ` The speaker belongs to ${d.household_name}.` : ''}` },
      ...d.phrases.map((p) => setRow({ title: p.phrase, cls: 'vl-phrase',
        short: `${fmt(p.threshold)}${p.threshold !== p.base ? ` (set ${fmt(p.base)})` : ''} · ${p.wakes} wakes, ${p.misses} missed`,
        more: [`Strictness ${fmt(p.threshold)}${p.threshold !== p.base ? ` (set ${fmt(p.base)})` : ''} · boost ${Number(p.boost).toFixed(2)} · limits ${fmt(p.lowest)}–${fmt(p.highest)}.`,
          `Last 14 days: ${p.wakes} wakes, ${p.misses} missed, ${p.false} false, ${p.maybes} maybes.${p.why ? ` Last change: ${p.why}.` : ''}`,
          ...(p.recent || []).slice(0, 3).map((r) => h('p', { class: 'vl-miss' },
            `${when(r.at)} · ${{ retry: 'said again', words: 'name in the words', recheck: 'second listen', false: 'false wake' }[r.kind] || r.kind}`
            + `${r.loud != null ? ` · loudest ${Math.round(r.loud)} dBFS, room ${Math.round(r.room)} dBFS, raised ${Math.round(r.gain)} dB` : ''}`)),
          'Tuned a small step at a time from missed and false wakes, never from one alone, and never past its limits.'] })),
      actionRow({ title: 'Reset tuning', short: 'Back to the strictness each agent sets.', label: 'Reset', onClick: async () => {
        if (!await ask({ title: 'Back to the set values?', text: 'Every name goes back to the strictness its agent sets.', yes: 'Reset' })) return;
        const r = await api(`${BASE}/wake/reset`, { method: 'POST' }).catch(() => null);
        if (r && r.ok) wake(true);
      } })));
  }

  return {
    load: (admin) => { load(); wake(admin); },
    destroy: () => { alive = false; shut(); },
  };
}
