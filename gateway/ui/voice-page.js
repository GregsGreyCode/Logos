// Settings › Your voice (Voice VO.2, VO.3; laid out again 3 Dec: "just text galore with no structure").
// About 25 seconds of reading (the recorder stops by itself at 45 s) makes a voice print, so the house speaker can tell
// who is speaking (the household agent, by its own name, answers for you; your own agent answers only you). Logos keeps numbers describing the voice,
// never the recording. The page:
//   - a status card on top: Not set up / Learning (a ring: how far it is from switching on) / Recognising you, with the
//     one next thing to do as its button; under it the privacy line, always in view, and "How it works ›" (a sheet
//     with the long explanations);
//   - four parts (setting.js tabs(): a row of tabs; on a wide desktop every part a block in the columns):
//     Voice print (record, its quality, test it, start learning again, delete), Learning (what the speaker heard,
//     "That was me" / "Not me", and Help the speaker learn: voice-learn.js), Wake words (the names each agent wakes
//     to; an admin also their sensitivity) and Household (everyone's state; what a guest gets).
import { h, api, getJSON, loading, ask, sheet, hhName } from './util.js';
import { setRow, group, actionRow, openRow, button, blocks, tabs, toggle, PANEL_MEDIA } from './setting.js';
import { createRecorder } from './voice.js';
import { voiceLearn } from './voice-learn.js';

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const day = (at) => (at ? new Date(at * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' }) : '');

// Where a learning print stands against each rule it must meet to switch on (gateway/voiceprint.py progress()):
// the server's own counts beside its own targets, never a blended score (3 Dec: facts, not made-up metrics).
export function progressFacts(pr, rules) {
  const rate = pr.window ? Math.round((100 * pr.hits) / pr.window) : null;
  return [
    { label: 'Recordings', have: `${pr.labelled || 0} of ${rules.samples}`, done: (pr.labelled || 0) >= rules.samples },
    { label: 'Different days', have: `${pr.days || 0} of ${rules.days}`, done: (pr.days || 0) >= rules.days },
    { label: 'Recognised', have: pr.window ? `${pr.hits} of the last ${pr.window} (${rate}%)` : 'not tested yet',
      need: `needs ${Math.round(rules.rate * 100)}% of the last ${rules.window}`,
      done: pr.window >= rules.window && pr.hits / pr.window >= rules.rate },
  ];
}

// The same for the voice notes (5 Dec; gateway/voiceprint.py note_progress()): their own counts and targets.
export function noteFacts(pr, rules) {
  const rate = pr.window ? Math.round((100 * pr.hits) / pr.window) : null;
  return [
    { label: 'Voice notes', have: `${pr.notes || 0} of ${rules.notes}`, done: (pr.notes || 0) >= rules.notes },
    { label: 'Different days', have: `${pr.days || 0} of ${rules.days}`, done: (pr.days || 0) >= rules.days },
    { label: 'Recognised', have: pr.window ? `${pr.hits} of the last ${pr.window} (${rate}%)` : 'not tested yet',
      need: `needs ${Math.round(rules.rate * 100)}% of the last ${rules.window}`,
      done: pr.window >= rules.window && pr.hits / pr.window >= rules.rate },
  ];
}

function factsList(pr, rules, facts = progressFacts, label = 'What it needs to switch on') {
  return h('ul', { class: 'vp-facts', 'aria-label': label },
    ...facts(pr, rules).map((f) => h('li', { class: f.done ? 'done' : '' },
      h('span', { class: 'vp-fact-mark', 'aria-hidden': 'true' }, f.done ? '✓' : '·'),
      h('span', { class: 'vp-fact-label' }, f.label), ' ',
      h('span', { class: 'vp-fact-have' }, f.have), f.need ? h('span', { class: 'vp-fact-need' }, ` · ${f.need}`) : '')));
}


export function yourVoice(body) {
  let alive = true, mode = 'enrol', add = false, rulesOf = { rate: 0.99, window: 50, samples: 50, days: 3 }, on = true;
  const status = h('p', { class: 'when', role: 'status' });
  const stateNote = h('p', { class: 'when', role: 'status' });
  const testNote = h('p', { class: 'when appearance-note', role: 'status' });
  const cardList = h('div', { class: 'st-list' }, loading('rows', 1));
  const card = h('div', { class: 'vp-status', role: 'group', 'aria-label': 'Your voice now' }, cardList);
  const prompt = h('blockquote', { class: 'voiceprint-prompt' });
  const what = h('p', { class: 'when' });
  const rec = createRecorder({ agent: '', raw: true, maxSeconds: 45, say: (t) => { status.replaceChildren(t || ''); },
    onWords: () => {}, onAudio: (blob) => upload(blob) });
  const label = (t) => { rec.mic.setAttribute('aria-label', t); rec.mic.title = t; };
  // The recorder: what to read and the microphone, shown once Record (or a test) is pressed.
  const recForm = h('div', { class: 'st-form voiceprint-rec', hidden: true }, what, prompt,
    h('form', { class: 'voiceprint-form', onsubmit: (e) => e.preventDefault() }, rec.mic, rec.bar));
  const showRec = () => { recForm.hidden = false; };
  const recordRow = actionRow({ title: 'Record my voice', short: 'About 25 seconds of reading aloud.', label: 'Record', cls: 'voiceprint-record',
    onClick: () => { showRec(); rec.mic.focus(); } });

  // Voice print.
  const printBox = h('div', { class: 'voiceprint-now' });
  const printGroup = group('', { label: 'Your voice print', list: printBox, after: [recForm, status, stateNote] });
  // Testing uses the same microphone: the next recording is scored instead of added.
  const testWith = (m, text) => { mode = m; testNote.textContent = text; showRec(); rec.start(); };
  const testBox = group('Test it', { label: 'Test it', after: testNote },
    actionRow({ title: 'Your own voice', short: 'Say anything for five seconds, then tap ■.', label: 'Test', btnAttrs: { 'aria-label': 'Test: me' },
      onClick: () => testWith('me', 'Listening for you…') }),
    actionRow({ title: 'Someone else', short: 'Hand it over: they say anything.', label: 'Test', btnAttrs: { 'aria-label': 'Test: someone else' },
      onClick: () => testWith('other', 'Hand it over: someone else, say anything…') }));
  const deleteBox = group('Delete', { label: 'Delete your voice print' },
    actionRow({ title: 'Delete my voice print', label: 'Delete', danger: true, btnAttrs: { 'aria-label': 'Delete my voice print' },
      keep: 'The house speaker stops recognising you until you record again.',
      onClick: async () => {
        if (!await ask({ title: 'Delete your voice print?', text: 'The house speaker will no longer recognise you. You can record it again at any time.', yes: 'Delete', danger: true })) return;
        const r = await api('/api/v2/voiceprint', { method: 'DELETE' }).catch(() => null);
        status.textContent = r && r.ok ? 'Your voice print was deleted.' : 'It could not be deleted just now.';
        if (r && r.ok) { testNote.textContent = ''; heardList.replaceChildren(countsRow, checkRow); showPrint({ summary: null }); }
      } }));

  // Learning: what the speaker heard, and Help the speaker learn (voice-learn.js).
  const countsRow = setRow({ title: 'From the speaker', short: 'Nothing yet', cls: 'vp-counts' });
  const checkRow = actionRow({ title: 'What it heard', short: 'In the last 30 minutes, newest first.', label: 'Check', btnAttrs: { 'aria-label': 'Check what it heard' },
    more: 'What the speaker heard in the last 30 minutes, newest first. To help it learn sooner: "That was me" adds one, "Not me" takes out one that was not you.',
    onClick: () => heard() });
  const heardList = h('div', { class: 'voiceprint-heard' });
  const speakerBox = group('At the house speaker', { label: 'At the house speaker', list: heardList }, countsRow, checkRow);
  const learnBox = h('section', { class: 'st-block', 'aria-label': 'Help the speaker learn' });
  // Voice notes (5 Dec): the notes you record in Logos teach it your voice too, as a set of their own.
  const notesList = h('div', { class: 'vp-notes' });
  const notesNote = h('p', { class: 'when', role: 'status' });
  const notesBox = group('In your voice notes', { label: 'In your voice notes', list: notesList, after: notesNote });

  // Wake words: the names each agent wakes to; an admin also their sensitivity (voice-learn.js).
  const wakeList = h('div', {}, loading('rows', 2));
  const wakeNames = group('Agents', { label: 'Wake words', list: wakeList, note: 'Each agent wakes to its name. Rename it to change them.' });
  const wakeBox = h('section', { class: 'st-block', 'aria-label': 'Wake word sensitivity', hidden: true });

  // Household: everyone's state, and what a voice it does not know gets.
  const peopleBox = group('People', { label: 'People\'s voices' }, loading('rows', 1));
  const guestBox = group('Guests', { label: 'Guests' },
    setRow({ title: 'A voice it does not know', short: h('span', {}, hhName(true), ' answers it as a guest: nothing private.'), cls: 'vp-guest',
      more: h('p', {}, hhName(true), ' answers anyone. A voice it does not recognise as someone who lives here is treated as a guest: nobody\'s private details are shared. When it cannot tell who it is, it asks.') }),
    setRow({ title: 'Your own agent', short: 'Once it knows your voice, it answers only you.', cls: 'vp-guest',
      more: h('p', {}, 'Once your voice print is recognising you, your own agent at the speaker answers only you: anyone else gets a polite no and is pointed to ', hhName(), '. While it is still learning, it answers whoever says its name, and says nothing private out loud.') }));

  const parts = tabs({ label: 'Your voice', parts: [
    { id: 'print', name: 'Voice print', kids: [printGroup, testBox, deleteBox] },
    { id: 'learning', name: 'Learning', kids: [speakerBox, notesBox, learnBox] },
    { id: 'wake', name: 'Wake words', kids: [wakeNames, wakeBox] },
    { id: 'household', name: 'Household', kids: [peopleBox, guestBox] }] });

  // What is kept, and that a recording could fool it, are never folded away (privacy): one line under the card. "How it
  // works ›" opens the long words: in the side panel on a desktop that has one (shown there first, as a page's intro),
  // else in a sheet.
  const how = h('button', { type: 'button', class: 'st-more-btn vp-how', 'aria-haspopup': 'dialog' }, 'How it works ›');
  const privacy = setRow({ cls: 'st-intro vp-privacy', attrs: { 'data-st-title': 'How it works' },
    keep: 'Logos keeps numbers describing your voice, never the recording. It is a strong hint, not a lock: a recording of your voice could fool it.' });
  privacy.querySelector('.st-keep').append(' ', how);
  const panelOn = () => { const sc = body.closest('.st-scope'); return sc && sc.stPanel && sc.stPanel.on() ? sc.stPanel : null; };
  const howMore = matchMedia(PANEL_MEDIA).matches ? h('div', { class: 'st-more when vp-how-text', hidden: true, 'data-title': 'How it works' }) : null;
  if (howMore) privacy.append(howMore);
  how.addEventListener('click', () => {
    const panel = panelOn();
    if (panel && howMore) { panel.show(privacy, true); return; }
    sheet({ title: 'How it works', body: h('div', { class: 'st-details vp-how-text' }, ...howWords()) });
  });

  testBox.hidden = deleteBox.hidden = speakerBox.hidden = notesBox.hidden = true;
  body.replaceChildren(blocks({ cls: 'voice-page' }, h('div', { class: 'vp-head' }, card, privacy), parts.el, ...parts.panes));

  const learn = voiceLearn(learnBox, wakeBox, { onPrint: (summary) => showPrint({ summary }), onWake: (d) => wakeWords(d) });
  const quality = (q) => (q ? `I heard ${Number(q.speech || 0).toFixed(1)} s of speech${q.clipped ? ', too loud' : ''}, ${Number(q.snr || 0) >= 15 ? 'clean' : 'a little noisy'} (${Math.round(q.snr || 0)} dB).` : '');
  const times = (n) => `${n} time${n === 1 ? '' : 's'}`;

  // The long explanations (before 3 Dec, the page's intro and its rows' words).
  function howWords() {
    const r = rulesOf;
    return [
      h('p', {}, 'Logos learns to tell who is speaking at the house speaker from their voice. Once it is sure it is you, ', hhName(), ' answers for you ("what\'s on today?" is your day), and your own agent answers only you.'),
      h('p', {}, 'Logos keeps numbers that describe your voice (a voice print), never the recording. Only you can see, change or delete yours. It is a strong hint, not a lock: a recording of your voice could fool it.'),
      h('h3', { class: 'vp-how-h' }, 'Learning'),
      h('p', {}, 'Just use the speaker as usual: every time you call your own agent by its name it learns a little more, from different distances and days. '
        + 'Until it switches on, your agent answers anyone who says its name, and nothing private is said out loud. It tells you when it switches on.'),
      h('p', {}, `It switches on with ${r.samples} recordings from the speaker on ${r.days} different days, recognising you in ${Math.round(r.rate * 100)}% of the last ${r.window}, and never taking anyone else for you.`),
      h('p', {}, 'The voice notes you record in Logos teach it your voice as well (Learning › In your voice notes). They are counted on their own and do not count towards the speaker switching on.'),
      h('h3', { class: 'vp-how-h' }, 'Recognising you'),
      h('p', {}, 'Your own agent answers only you at the speaker, and ', hhName(), ' knows it is you who asked. If it gets worse, it goes back to learning and tells you.'),
      h('h3', { class: 'vp-how-h' }, 'Helping it'),
      h('p', {}, 'Recording again in a different room or from further away helps. Under Learning, "That was me" and "Not me" put right what the speaker heard in the last 30 minutes.')];
  }
  const fillHow = () => { if (howMore) howMore.replaceChildren(...howWords()); };
  fillHow();

  // The card: where it is, and the one thing to do next.
  function drawCard(s) {
    const rows = [];
    if (!s) {
      const row = setRow({ title: 'Not set up', short: 'Record about 25 seconds of reading so the speaker knows you.', cls: 'vp-state voiceprint-state vp-none',
        control: button('Record your voice print', () => { parts.select('print'); showRec(); rec.mic.focus(); recForm.scrollIntoView({ block: 'nearest' }); }, { cls: 'vp-next' }) });
      rows.push(row);
    } else {
      const pr = s.progress || { labelled: 0, window: 0, hits: 0, held: 0, missing: [] };
      const active = s.state === 'active';
      const lastN = pr.window ? `it would have recognised you ${pr.hits} of the last ${times(pr.window)}` : 'it has not tested itself yet';
      const row = active
        ? setRow({ title: 'Recognising you', cls: 'vp-state voiceprint-state vp-active',
          short: pr.window ? `Recognised you ${pr.hits} of the last ${times(pr.window)} at the speaker.` : 'The house speaker knows your voice.',
          more: [`The house speaker knows your voice: ${lastN} at the speaker.`,
            h('p', {}, 'Your own agent answers only you there, and ', hhName(), ' knows it is you who asked. If it gets worse, it goes back to learning and tells you.')] })
        : setRow({ title: 'Learning your voice', cls: 'vp-state voiceprint-state vp-learning',
          short: 'Keep talking to the speaker: call your agent by its name.',
          keep: 'Until it switches on, your agent answers anyone, and nothing private is said out loud.',
          more: [`${plural(pr.labelled, 'recording')} from the speaker, ${lastN}. It switches on at ${Math.round(rulesOf.rate * 100)}%.`,
            ...(pr.missing && pr.missing.length ? [`Still needed: ${pr.missing.join('; ')}.`] : []),
            'Every time you call your own agent by its name it learns a little more, from different distances and days. It tells you when it switches on.'],
          control: button('What it heard', () => { parts.select('learning'); heard(); speakerBox.scrollIntoView({ block: 'nearest' }); }, { cls: 'vp-next' }) });
      if (!active) row.querySelector('.st-main').append(factsList(pr, rulesOf));
      rows.push(row);
    }
    if (!on) rows.push(setRow({ title: 'Not on yet', short: 'Speech to text for the house speaker is not switched on here.', cls: 'vp-off' }));
    cardList.replaceChildren(...rows);
  }

  // What the voice notes have taught it: the switch, the counts beside what they need, and forgetting them.
  function showNotes(s) {
    const n = s && s.notes;
    notesBox.hidden = !n;
    if (!n) return;
    const pr = n.progress || { notes: 0, days: 0, window: 0, hits: 0, held: 0, missing: [] };
    const r = rulesOf.notes || { notes: 30, days: 3, window: 30, rate: 0.95 };
    const active = n.state === 'active';
    const change = async (body, done) => {
      const res = await api('/api/v2/voiceprint/notes', { method: 'POST', body }).catch(() => null);
      const got = res ? await res.json().catch(() => ({})) : {};
      notesNote.textContent = res && res.ok ? done : 'That did not work just now.';
      if (res && res.ok && got.summary) showPrint({ summary: got.summary }); else showNotes(s);
    };
    const tested = pr.window ? `recognised ${pr.hits} of the last ${pr.window}` : 'not tested yet';
    const counts = setRow({ title: active ? 'Recognised in your voice notes' : 'From your voice notes', cls: `vp-notes-count${active ? ' vp-notes-active' : ''}`,
      short: !n.on && !pr.notes ? 'Nothing: it is switched off.'
        : `${plural(pr.notes || 0, 'voice note')} on ${plural(pr.days || 0, 'day')} · ${tested}`,
      more: [active ? 'Logos can tell that a voice note is yours.'
        : `Logos can tell a voice note is yours once it has ${r.notes} of them from ${r.days} different days and recognises you in ${Math.round(r.rate * 100)}% of the last ${r.window}.`
          + `${pr.missing && pr.missing.length ? ` Still needed: ${pr.missing.join('; ')}.` : ''}`,
      `${pr.held ? `${plural(pr.held, 'voice note')} did not sound like you and ${pr.held === 1 ? 'was' : 'were'} held back. ` : ''}`
        + (n.at_speaker ? 'The house speaker uses them too: what it heard of you itself shows they help. ' : '')
        + 'Voice notes do not count towards the house speaker switching on: a phone and the speaker sound different, so that is decided by what the speaker hears itself.'],
      after: !active && n.on ? factsList(pr, r, noteFacts, 'What the voice notes need') : null });
    const sw = toggle({ id: 'vp-notes-switch', label: 'Learn from my voice notes', checked: !!n.on,
      onChange: (on) => change({ on }, on ? 'Your voice notes teach it your voice again.' : 'Your voice notes are no longer learned from. What it learned is kept.') });
    const rows = [
      setRow({ title: 'Learn from my voice notes', cls: 'vp-notes-switch', labelFor: 'vp-notes-switch',
        short: 'A voice note you record in Logos is your voice.',
        keep: 'Only numbers describing your voice are kept, never the note.',
        more: 'When you send an agent a voice note from Logos while signed in, Logos also works out the numbers that describe the voice in it and adds them to your voice print. '
          + 'A note that does not sound like you (someone else talking into your phone) is held back.', control: sw }),
      counts,
      ...(pr.notes ? [actionRow({ title: 'Forget my voice notes', short: 'What they taught it goes. Your recording and the speaker\'s samples stay.', label: 'Forget', danger: true,
        cls: 'vp-notes-forget', btnAttrs: { 'aria-label': 'Forget what my voice notes taught' }, onClick: async () => {
          if (!await ask({ title: 'Forget your voice notes?', text: 'What Logos learned of your voice from your voice notes is deleted. The notes themselves stay in your chats.', yes: 'Forget', danger: true })) return;
          change({ forget: true }, 'What your voice notes taught it was deleted.');
        } })] : [])];
    notesList.replaceChildren(...rows);
  }

  function showPrint(d) {
    const s = d.summary;
    drawCard(s);
    showNotes(s);
    testBox.hidden = deleteBox.hidden = speakerBox.hidden = !s;
    if (!s) {
      printBox.replaceChildren(recordRow);
      what.textContent = `Tap the microphone and read all of this aloud (about ${d.seconds || 25} seconds; it stops by itself at 45), then tap ■. A quiet room is best.`;
      recordRow.querySelector('.st-title').textContent = 'Record my voice';
      add = false; label('Record my voice');
      return;
    }
    const pr = s.progress || { labelled: 0, days: 0, window: 0, hits: 0, held: 0, missing: [] };
    const active = s.state === 'active';
    const rules = rulesOf;
    // Its scores: your own recordings' range beside what it needs (no made-up grade).
    const own = s.own ? `Your own samples score ${s.own[0].toFixed(2)} to ${s.own[1].toFixed(2)}.` : '';
    const others = s.others ? ` ${s.others} other voices score at most ${Number(s.others_top).toFixed(2)}.` : '';
    const speakerNeeds = s.speaker_threshold != null ? ` At the speaker it needs ${Number(s.speaker_threshold).toFixed(2)}.` : '';
    const details = h('div', { class: 'voiceprint-details' },
      h('p', {}, `${s.samples} samples: ${s.samples - s.speaker} from your recording, ${s.speaker} from the speaker (${pr.labelled} when you called your agent, on ${plural(pr.days || 0, 'day')}).`
        + `${pr.held ? ` ${pr.held} did not sound like you and were held back.` : ''}`),
      active ? '' : h('p', {}, `It switches on with ${rules.samples} recordings from the speaker on ${rules.days} different days, `
        + `recognising you in ${Math.round(rules.rate * 100)}% of the last ${rules.window}, and never taking anyone else for you.`
        + `${pr.missing && pr.missing.length ? ` Still needed: ${pr.missing.join('; ')}.` : ''}`),
      h('p', {}, `${own}${others} It needs ${s.threshold.toFixed(2)} for a recording here${s.tested_others ? ` (raised by ${s.tested_others} other voice${s.tested_others === 1 ? '' : 's'} you let it hear)` : ''}.${speakerNeeds}`));
    printBox.replaceChildren(
      setRow({ title: 'Quality', cls: 'vp-quality', short: s.own ? `Your samples score ${s.own[0].toFixed(2)}–${s.own[1].toFixed(2)}; it needs ${s.threshold.toFixed(2)}` : 'Not tested yet',
        more: details }),
      setRow({ title: 'Voice print', cls: 'vp-made', short: `${plural(s.samples, 'sample')}${s.since ? ` · ${active ? 'recognising' : 'learning'} since ${day(s.since)}` : ''}` }),
      recordRow,
      ...(active || pr.window ? [actionRow({ title: 'Start learning again', short: 'Until it is sure of you again.', label: 'Start again',
        btnAttrs: { 'aria-label': 'Start learning again' }, onClick: async () => {
          if (!await ask({ title: 'Start learning again?', text: 'The speaker stops recognising you until it has tested itself again. What it has learned is kept.', yes: 'Start again' })) return;
          const r = await api('/api/v2/voiceprint/state', { method: 'POST', body: { state: 'learning' } }).catch(() => null);
          const got = r ? await r.json().catch(() => ({})) : {};
          stateNote.textContent = r && r.ok ? 'It is learning your voice again.' : 'That did not work just now.';
          if (r && r.ok) showPrint({ summary: got.summary });
        } })] : []));
    countsRow.querySelector('.st-short').textContent = `${plural(pr.labelled, 'recording')} on ${plural(pr.days || 0, 'day')}`
      + `${pr.window ? ` · recognised ${pr.hits} of the last ${pr.window}` : ''}`;
    what.textContent = 'Recording again adds to your voice print: a different room or distance helps.';
    recordRow.querySelector('.st-title').textContent = 'Record more of my voice';
    add = true; label('Record more of my voice');
  }

  async function load() {
    const d = await getJSON('/api/v2/voiceprint').catch(() => null);
    if (!alive) return;
    if (!d) { cardList.replaceChildren(setRow({ title: 'Your voice', short: 'It could not be loaded just now.', cls: 'vp-state' })); return; }
    rulesOf = d.rules || rulesOf;
    fillHow();
    on = d.on !== false;
    people(!!d.admin);
    learn.load(d.admin);
    prompt.textContent = d.prompt || '';
    showPrint(d);
  }

  async function upload(blob) {
    const m = mode;
    const out = m === 'enrol' ? status : testNote;
    out.textContent = 'Working out your voice…';
    rec.mic.disabled = true;
    const q = m === 'enrol' ? `step=enrol${add ? '&add=1' : ''}` : `step=${m}`;
    try {
      const r = await api(`/api/v2/voiceprint?${q}`, { method: 'POST', raw: blob, headers: { 'Content-Type': blob.type || 'audio/webm' } });
      const d = await r.json().catch(() => ({}));
      if (!alive) return;
      if (!r.ok) { out.textContent = d.message || 'That did not work. Try again.'; return; }
      if (!d.ok) { out.textContent = `${quality(d.quality)} ${d.problem || ''}`; return; }
      if (m === 'enrol') { status.textContent = `${quality(d.quality)} Saved.`; showPrint({ summary: d.summary }); return; }
      const need = `needs ${d.threshold.toFixed(2)}`;
      testNote.textContent = m === 'me'
        ? `You scored ${d.score.toFixed(2)} (${need}): ${d.recognised ? 'recognised.' : 'not recognised. Try again, or record more of your voice.'}`
        : `They scored ${d.score.toFixed(2)} (${need}): ${d.recognised ? 'wrongly taken for you. It is now stricter: test yourself again.' : 'refused, as it should be.'}`;
      showPrint({ summary: d.summary });
    } catch (e) { out.textContent = 'That did not work. Try again.'; } finally { rec.mic.disabled = false; mode = 'enrol'; }
  }

  const clock = (at) => new Date(at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  // What the speaker heard: one row each, its time, how it scored, and That was me / Not me.
  async function heard() {
    heardList.replaceChildren(countsRow, checkRow, loading('rows', 1));
    const d = await getJSON('/api/v2/voiceprint/heard').catch(() => ({ heard: [] }));
    if (!alive) return;
    const rows = d.heard || [];
    if (!rows.length) { heardList.replaceChildren(countsRow, checkRow, setRow({ title: 'Nothing heard', short: d.problem || 'Nothing at the speaker in the last 30 minutes.', cls: 'voiceprint-heard-none' })); return; }
    heardList.replaceChildren(countsRow, checkRow, ...rows.map((r) => {
      const what2 = r.added ? 'added to your voice' : r.held ? `held back: ${r.held}` : r.recognised ? 'recognised as you' : 'not recognised';
      const row = setRow({ title: clock(r.at || (Date.now() / 1000 - r.ago)), short: `${Number(r.speech || 0).toFixed(1)} s · scored ${r.score.toFixed(2)} · ${what2}`, cls: 'voiceprint-heard-row' });
      const fix = (claim) => button(claim ? 'That was me' : 'Not me', async (ev) => {
        ev.target.disabled = true;
        const res = await api(`/api/v2/voiceprint/heard/${r.id}`, { method: claim ? 'POST' : 'DELETE' }).catch(() => null);
        const got = res ? await res.json().catch(() => ({})) : {};
        row.querySelector('.st-short').textContent = res && res.ok ? (claim ? 'Added: it will know you better at the speaker.' : 'Taken out of your voice.') : (got.message || 'That did not work.');
        if (res && res.ok) showPrint({ summary: got.summary });
      });
      row.querySelector('.st-main').append(h('div', { class: 'st-control' }, r.added ? fix(false) : fix(true)));
      return row;
    }));
  }

  // Everyone else's state: an admin sees how far along each one is, anyone else only the names and states.
  async function people(admin) {
    const d = await getJSON('/api/v2/voiceprint/people').catch(() => null);
    if (!alive) return;
    const all = (d && d.people) || [];
    const others = all.filter((p) => !p.you);
    const state = (p) => (p.state === 'active' ? 'Recognising' : 'Learning');
    peopleBox.list.replaceChildren(...(others.length ? others.map((p) => setRow({ title: p.display_name, cls: 'voiceprint-person',
      short: (admin && p.labelled != null ? `${state(p)} · ${p.labelled} from the speaker · ${p.window ? `${p.hits} of the last ${p.window}` : 'not tested yet'}` : state(p))
        + (p.household ? ` · ${p.household}` : '') }))
      : [setRow({ title: d ? 'No one else yet' : 'People\'s voices', short: d ? 'Nobody else here has a voice print.' : 'It could not be loaded just now.', cls: 'voiceprint-person-none' })]));
  }

  // The names each agent wakes to, one row an agent; your own agents' rows open their settings (to rename them).
  async function wakeWords(d) {
    const phrases = (d && d.phrases) || [];
    const ag = await getJSON('/api/v2/agents').catch(() => ({}));
    if (!alive) return;
    const mine = new Map((ag.agents || []).map((a) => [a.name, a]));
    const theirs = new Map((ag.others || []).map((a) => [a.name, a]));
    const by = new Map();
    for (const p of phrases) if (mine.has(p.agent) || theirs.has(p.agent)) by.set(p.agent, [...(by.get(p.agent) || []), p.phrase]);
    const said = (ps) => ps.map((p) => `“${p}”`).join(' or ');
    const rows = [...by].map(([name, ps]) => (mine.has(name)
      ? openRow({ title: mine.get(name).display_name, short: said(ps), href: `#/agents/${encodeURIComponent(name)}/settings`, cls: 'vp-wake', label: `${mine.get(name).display_name}: ${said(ps)}. Rename it` })
      : setRow({ title: theirs.get(name).display_name, short: said(ps), cls: 'vp-wake' })));
    wakeList.replaceChildren(...(rows.length ? rows : [setRow({ title: d ? 'None yet' : 'Wake words', short: d ? 'No agent has a name for the speaker yet.' : 'They could not be loaded just now.', cls: 'vp-wake-none' })]));
  }

  load();
  return () => { alive = false; rec.destroy(); learn.destroy(); };
}
