// What a bounce the person made feels like on the Agents page: a soft low "tock" (Web Audio, no file) and a short buzz
// (navigator.vibrate), both growing with the impact speed (px/s) that agents-void.js passes. agents-void.js decides which bounces
// count (a throw, a knock, a held circle); the slow idle drift never calls this. Each has a switch in Settings › Appearance
// (bounce_sound, bounce_buzz; on unless saved off, read at every bounce so a change counts at once). Nothing with motion Still
// or while the page is hidden. Never more than 12 a second, and none within 40 ms of the last; a browser with no audio, or whose
// audio is not running (it starts after a gesture: a throw is one), or with no vibrate (iPhone) does nothing, quietly.
import { getPref } from './prefs.js';

const MAX_PER_S = 12, MIN_GAP_MS = 40, SOFT = 80, HARD = 900;     // impact speeds: the lightest that counts, and the one that is as hard as it gets
let ctx = null, tried = false, recent = [];

// 0 for a light hit up to 1 for a hard one.
const weight = (impact) => Math.min(1, Math.max(0, (impact - SOFT) / (HARD - SOFT)));

function audio() {
  if (!tried) {
    tried = true;
    try { const A = window.AudioContext || window.webkitAudioContext; if (A) ctx = new A(); } catch (e) { ctx = null; }
  }
  if (ctx && ctx.state === 'suspended') { try { ctx.resume(); } catch (e) { /* not allowed yet */ } }
  return ctx && ctx.state === 'running' ? ctx : null;
}

// A sine that falls in pitch and fades fast: 220 Hz for a hard hit to 360 Hz for a light one (a phone's speaker gives almost
// nothing below 200 Hz), 40 to 90 ms, peak gain 0.05 to 0.15.
function tock(w) {
  const a = audio();
  if (!a) return;
  try {
    const t = a.currentTime, len = 0.04 + 0.05 * w, peak = 0.05 + 0.10 * w, f = 360 - 140 * w;
    const osc = a.createOscillator(), amp = a.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(f * 1.5, t); osc.frequency.exponentialRampToValueAtTime(f, t + len * 0.5);
    amp.gain.setValueAtTime(0.0001, t); amp.gain.linearRampToValueAtTime(peak, t + 0.004); amp.gain.exponentialRampToValueAtTime(0.0001, t + len);
    osc.connect(amp); amp.connect(a.destination);
    osc.start(t); osc.stop(t + len + 0.02);
  } catch (e) { /* a sound that does not play is not an error */ }
}

// A circle taken in the hand: the audio is made and woken now, inside the gesture (a phone's browser may refuse it later, at
// the bounce itself). Nothing when the sound is off or nothing moves.
export function bounceReady() {
  if (document.documentElement.dataset.motion !== 'still' && getPref('bounce_sound', 'on') !== 'off') audio();
}

export function bounceFeel(impact) {
  if (document.documentElement.dataset.motion === 'still' || document.hidden) return;
  const sound = getPref('bounce_sound', 'on') !== 'off', buzz = getPref('bounce_buzz', 'on') !== 'off';
  if (!sound && !buzz) return;
  const now = performance.now();
  recent = recent.filter((t) => now - t < 1000);
  if (recent.length >= MAX_PER_S || (recent.length && now - recent[recent.length - 1] < MIN_GAP_MS)) return;
  recent.push(now);
  const w = weight(impact);
  if (sound) tock(w);
  // 15 ms for a light hit to 40 for a hard one: felt as a tap with the phone's haptics on, without rattling.
  if (buzz && navigator.vibrate) { try { navigator.vibrate(Math.round(15 + 25 * w)); } catch (e) { /* not allowed */ } }
}
