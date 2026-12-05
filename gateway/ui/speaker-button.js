// The speaker's button (3 Dec: "long push to talk to Home is good. Let's put this in settings so it's configurable
// for the household"), in Settings › Speaker: what a press, a hold and a double press of the button in the middle of the
// house speaker do. Press is fixed (it stops what is playing); Hold and Double press are a choice each, which the
// household's admin changes (everyone else sees them). gateway/speaker_button.py keeps them.
import { h, api, getJSON } from './util.js';
import { setRow, group, choice } from './setting.js';

export function speakerButtonGroup() {
  const note = h('p', { class: 'when appearance-note', role: 'status' });
  const sec = group('The speaker’s button', { cls: 'speaker-button', label: 'The speaker’s button', after: note,
    note: 'The button in the middle of the house speaker.' });
  sec.hidden = true;                    // until it is known (no household: nothing to set)
  let data = null;
  const labelOf = (key, v) => ((data.options[key] || []).find((o) => o.value === v) || { label: v }).label;
  async function save(key, value, ctl) {
    note.textContent = '';
    const r = await api('/api/v2/speaker/button', { method: 'PUT', body: { [key]: value } }).catch(() => null);
    const got = r ? await r.json().catch(() => ({})) : {};
    if (r && r.ok) { data = got; note.textContent = `Saved. ${key === 'hold' ? 'Hold' : 'Double press'}: ${labelOf(key, value)}.`; return; }
    note.textContent = got.message || 'That could not be saved just now.';
    if (ctl && ctl.setValue) ctl.setValue(data[key]);
  }
  const pickRow = (key, title, more) => {
    const opts = (data.options[key] || []).map((o) => ({ value: o.value, label: o.label, short: o.short }));
    const now = data[key];
    const shortOf = (v) => ((data.options[key] || []).find((o) => o.value === v) || {}).short || '';
    if (!data.can_change) {
      return setRow({ title, short: `${labelOf(key, now)}. Only your household’s admin changes it.`, more, cls: `speaker-button-${key}`,
        attrs: { 'data-value': now } });
    }
    let ctl = null;
    const row = setRow({ title, short: shortOf(now), more, cls: `speaker-button-${key}`, attrs: { 'data-value': now },
      control: (ctl = choice({ name: `speaker-button-${key}`, label: title, options: opts, value: now,
        onPick: (v) => { row.dataset.value = v; row.querySelector('.st-short').textContent = shortOf(v); save(key, v, ctl); } })) });
    return row;
  };
  function draw() {
    // Several households: say whose speaker it is (it belongs to one; only that household's admin changes it).
    const whose = sec.querySelector('.st-hnote');
    if (whose && data.several && data.household_name) whose.textContent = `The button in the middle of the house speaker. It belongs to ${data.household_name}.`;
    sec.list.replaceChildren(
      setRow({ title: 'Press', short: data.press || 'Stops what is playing', cls: 'speaker-button-press',
        more: 'One press stops what the speaker is doing: an answer, music, an announcement, or a timer ringing. It is the speaker’s own, so it cannot be changed here.' }),
      pickRow('hold', 'Hold', ['Hold the button for a second, then speak: no name needed. The speaker says “Yes?” in the agent’s voice and listens.',
        'Someone’s own agent still answers only its people, as when its name is said.',
        // Agents whose "Answers at the speaker" is off are not offered (they would only refuse): say why they are missing.
        ...((data.hold_off || []).length ? [`Not offered: ${data.hold_off.join(', ')}. ${data.hold_off.length === 1 ? 'It is' : 'They are'} not allowed to answer at the speaker (Settings › Permissions).`] : [])]),
      pickRow('double', 'Double press', ['Two quick presses. Stop all timers stops every timer of the household, ringing or not. '
        + 'A quick command is done as if it was said at the speaker (Settings › Quick commands lists them).']));
    sec.hidden = false;
  }
  getJSON('/api/v2/speaker/button').then((d) => { if (d && d.options) { data = d; draw(); } }).catch(() => {});
  return sec;
}
