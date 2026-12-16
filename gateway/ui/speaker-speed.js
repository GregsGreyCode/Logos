import { getJSON } from './util.js';
import { setRow, group, slot } from './setting.js';

// How fast the house speaker answers (3 Dec; gateway/voice_timing.py): the last 7 days, per kind of answer,
// typical (half the turns were faster) and slow (9 in 10 were faster). Numbers only, on Settings › Speaker › Tests
// (whoever manages Logos: a diagnostic, not a setting). Also in /metrics as
// logos_voice_e2e_seconds.
const SPEED_PATHS = [
  ['model_quick', 'Answered by the model, no thinking'], ['model_thinking', 'Answered by the model, thinking first'],
  ['quick', 'Quick commands'], ['timer', 'Timers'], ['basic', 'Time, date, volume'],
];
const secs = (x) => (x == null ? '–' : `${x < 10 ? x.toFixed(1) : Math.round(x)} s`);
export function speedRows(d) {
  const rows = [];
  for (const [key, title] of SPEED_PATHS) {
    const p = (d.paths || {})[key];
    if (!p || !p.turns) continue;
    const a = p.answer_s || {}, f = p.first_s || {};
    const first = f.p50 != null && a.p50 != null && f.p50 < a.p50 - 0.05 ? ` · first words ${secs(f.p50)}` : '';
    rows.push(setRow({ title, short: `Typical ${secs(a.p50)} · slow ${secs(a.p90)}${first} · ${p.turns} turn${p.turns === 1 ? '' : 's'}`,
      cls: `speed-row speed-${key}`, attrs: { 'data-path': key } }));
  }
  const m = (d.paths || {}).model;
  if (m && m.wake_s) {
    rows.push(setRow({ title: 'From the wake word to Logos', short: `Typical ${secs(m.wake_s.p50)} · slow ${secs(m.wake_s.p90)}`, cls: 'speed-row speed-wake',
      more: 'The rest of the name, the question, the pause at its end, speech to text and the hop to Logos. Home Assistant does not say when the question ended, so this is one number.' }));
  }
  return rows;
}
export function speakerSpeed() {
  const s = slot();
  getJSON('/api/v2/voice/timings?days=7').then((d) => {
    const rows = speedRows(d);
    if (!rows.length) { s.fill(); return; }
    s.fill(group('House speaker speed', { cls: 'speaker-speed', note: 'Last 7 days. Typical: half were faster. Slow: 9 in 10 were.' }, ...rows));
  }).catch(() => s.fill());
  return s;
}
