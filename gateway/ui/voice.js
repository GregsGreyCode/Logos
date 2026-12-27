// Speaking a message (23 Nov): tap the microphone to start, tap again to finish. Not "hold": letting go by
// mistake lost the recording. One recorder for the chat's box and Home's Ask.
//
// - Tap the microphone: it records, and the box is replaced by a strip with a live waveform of your voice (so you
//   can see it is hearing you), the time, the bin to throw it away and the send arrow
//   to finish. Up to 30 minutes.
// - Finishing sends it at once as a voice message: the words are worked out (below), then handed over with the
//   recording's length and its shape (a few dozen bars), so the chat shows a voice bubble with the transcript under
//   it, to glance over and correct names in a later message.
// - The words are worked out as a job on the server (gateway/dashboard_api.py), so a long recording does not
//   hold one connection open, and if the page is reloaded meanwhile the words are fetched again on return.
// - If turning it into words fails, "Try again" sends the same recording again: nothing is lost.
import { h, api, getJSON, icon, ICONS, ask, holdReload } from './util.js';

export const MAX_RECORD_S = 30 * 60;
export const WAVE_BARS = 48;                    // the shape kept with a sent voice message
const PENDING = 'logos.voice.pending';          // jobs not yet delivered: [{agent, job, at, kind, conv, seconds, wave}]
const KEEP_MS = 25 * 60000;
// Recordings left unfinished (another conversation opened while recording): paused and kept here, by the box they belong
// to (parkAs), until it opens again. The microphone hears nothing meanwhile. Only while this page lives, so the page
// does not start over by itself while there is one, or while one is being made.
const parked = new Map(), making = new Set();
export const isParked = (key) => parked.has(key);
export function throwParked(key) { const s = parked.get(key); if (s) { parked.delete(key); s.stop(); } }
holdReload(() => parked.size > 0 || making.size > 0);
const inHand = new Set();                       // jobs this page is waiting on now: not picked up a second time
export const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

const readPending = () => { try { const v = JSON.parse(localStorage.getItem(PENDING) || '[]'); return Array.isArray(v) ? v : []; } catch (e) { return []; } };
const writePending = (list) => { try { localStorage.setItem(PENDING, JSON.stringify(list.filter((p) => Date.now() - p.at < KEEP_MS))); } catch (e) { /* private window */ } };
const addPending = (p) => writePending([...readPending(), p]);
const dropPending = (job) => writePending(readPending().filter((p) => p.job !== job));

// The loudness samples of a whole recording (0..1) as WAVE_BARS whole numbers 0..100: the loudest in each part.
export function shapeOf(levels, bars = WAVE_BARS) {
  if (!levels.length) return Array(bars).fill(8);
  const out = [];
  for (let i = 0; i < bars; i++) {
    const from = Math.floor((i * levels.length) / bars), to = Math.max(from + 1, Math.floor(((i + 1) * levels.length) / bars));
    out.push(Math.max(8, Math.round(Math.max(...levels.slice(from, to)) * 100)));
  }
  return out;
}

// A voice message's bar: the microphone, its shape, how long. Static (the audio itself is not kept).
export function voiceBar(v, extra = '') {
  const wave = Array.isArray(v.wave) && v.wave.length ? v.wave : Array(WAVE_BARS).fill(30);
  return h('div', { class: `mx-voice-bar${extra}`, role: 'img', 'aria-label': `Voice message, ${clock(v.seconds || 0)}` },
    h('span', { class: 'mx-voice-mic' }, icon(ICONS.mic)),
    h('span', { class: 'mx-voice-wave', 'aria-hidden': 'true' }, ...wave.map((n) => h('i', { style: `--h:${Math.max(8, Math.min(100, Number(n) || 8))}%` }))),
    h('span', { class: 'mx-voice-time' }, clock(v.seconds || 0)));
}

// agent: the agent's name (or something that gives it). say(text | node): the line under the box.
// onWords(text, {seconds, wave}): the words are ready. onBusy(true|false): working on it.
// onTranscribing({seconds, wave}): the recording has gone to be turned into words (a placeholder can show);
// onSettled(): that is over (words delivered, or it failed). onRecording(true|false): the microphone is on or off.
// onAudio(blob, seconds): instead of turning it into words, hand the recording over (Settings › Your voice), with the
// browser's own clean-up switched off (raw: true) so the voice is heard as it is.
// kind: which box the recording belongs to ('' the chat and Home's Ask, 'brain' the Brain's request box), so words
// picked up after a reload go back to the box they were spoken into, not to the chat.
// conv: which conversation of that box ('main', or a chat's 't:<thread>', 'g:<room>'), so they go to that one.
// background: the box left with a recording still being turned into words: they are waited for and handed to onWords all
// the same (a chat: sent where they were spoken). Without it they are kept, for the box to pick up when it opens again.
// onAway(message, again): what went wrong after the box was left; again() sends the same recording (null: nothing to send).
// parkAs: a name for this box; left while recording, the recording is paused and kept under it (onParked(clock) says so),
// and unpark() in the box's next life takes it up again, still paused. Without it, leaving throws the recording away.
// onElsewhere(conv, text, meta): words picked up after a reload for another conversation of the same agent.
export function createRecorder({ agent: agentOf, say, onWords, onBusy = () => {}, onTranscribing = () => {}, onSettled = () => {}, onRecording: told = () => {}, maxSeconds = MAX_RECORD_S, onAudio = null, raw = false, kind = '',
  conv = 'main', background = false, onAway = null, onElsewhere = null,
  parkAs = '', onParked = () => {} }) {
  const agent = () => (typeof agentOf === 'function' ? agentOf() : agentOf);       // a name, or something that gives it
  // While a voice message to an agent is recorded, the house speaker ignores that agent's name (28 Nov:
  // someone said their agent's wake word into their phone and the speaker answered): told now, again every few seconds, and when
  // it stops. Not for Settings › Your voice (onAudio), which records no message.
  let quietTimer = null;
  const tellSpeaker = (recording) => {
    const name = agent();
    if (!name || onAudio) return;
    api('/api/v2/voice/recording', { method: 'POST', body: { agent: name, recording } }).catch(() => {});
  };
  const onRecording = (on) => {
    clearInterval(quietTimer); quietTimer = null;
    tellSpeaker(on);
    if (on) quietTimer = setInterval(() => tellSpeaker(true), 4000);
    told(on);
  };
  let rec = null, destroyed = false, busy = false, last = null;      // last: the recording kept for "Try again"
  const canvas = h('canvas', { class: 'rec-wave', 'aria-hidden': 'true' });
  const time = h('span', { class: 'rec-time', role: 'timer' }, '0:00');
  const bar = h('div', { class: 'rec-bar', role: 'group', 'aria-label': 'Recording', hidden: true },
    h('button', { type: 'button', class: 'rec-discard', 'aria-label': 'Throw this recording away', title: 'Throw it away', onclick: () => discard() }, icon(ICONS.trash)),
    h('span', { class: 'rec-dot', 'aria-hidden': 'true' }), time, canvas,
    // Pause and go on (2 Dec): a recording can stop for a moment (a thought, a noise) and carry on as one message.
    h('button', { type: 'button', class: 'rec-pause', 'aria-label': 'Pause the recording', title: 'Pause', 'aria-pressed': 'false', onclick: () => togglePause() }, icon(ICONS.pause)),
    h('button', { type: 'button', class: 'rec-done', 'aria-label': 'Finish and send the recording', title: 'Finish and send', onclick: () => finish() }, icon(ICONS.send)));
  const mic = h('button', { type: 'button', class: 'mic-btn', 'aria-label': 'Record a voice message', title: 'Record a voice message', onclick: () => start() },
    icon(ICONS.mic));
  const pauseBtn = bar.querySelector('.rec-pause');
  const setBusy = (v) => { busy = v; mic.disabled = v; onBusy(v); };
  const form = () => mic.closest('form');

  // The live waveform: one bar per sample, the newest at the right, scrolling left.
  function drawWave(levels) {
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(40, Math.round(canvas.clientWidth)), hgt = Math.max(20, Math.round(canvas.clientHeight));
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(hgt * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(hgt * dpr); }
    const g = canvas.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, hgt);
    const step = 5, barW = 3, n = Math.floor(w / step);
    g.fillStyle = getComputedStyle(canvas).color || '#e5484d';
    const mid = hgt / 2, shown = levels.slice(-n);
    shown.forEach((lv, i) => {
      const bh = Math.max(3, lv * (hgt - 4));
      const x = w - (shown.length - i) * step;
      g.beginPath(); if (g.roundRect) g.roundRect(x, mid - bh / 2, barW, bh, 1.5); else g.rect(x, mid - bh / 2, barW, bh); g.fill();
    });
  }

  async function start() {
    if (rec || busy || destroyed) return;
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      say(window.isSecureContext ? 'This browser cannot record audio.' : 'The microphone only works on the https address.'); return;
    }
    let stream;
    // A voice message (4 Dec: spoken softly, it was hardly heard): the browser's own gain on, its noise suppression
    // off (on some phones it takes quiet speech for noise; the voice service evens the level out and copes with noise).
    const audio = raw ? { echoCancellation: false, noiseSuppression: false, autoGainControl: false }
      : { echoCancellation: true, noiseSuppression: false, autoGainControl: true };
    try { stream = await navigator.mediaDevices.getUserMedia({ audio }); } catch (e) {
      say('The microphone is blocked. Allow it for this site in the browser, then try again.'); return;
    }
    if (destroyed) { stream.getTracks().forEach((t) => t.stop()); return; }
    let recorder;
    try { recorder = new MediaRecorder(stream, { audioBitsPerSecond: 32000 }); } catch (e) { recorder = new MediaRecorder(stream); }   // speech needs little: 30 minutes is about 7 MB
    const chunks = [], levels = [], started = Date.now();
    let pausedFor = 0, pausedAt = 0;                 // time spent paused is not part of the recording's length
    const elapsed = () => ((pausedAt || Date.now()) - started - pausedFor) / 1000;
    let lock = null, meter = null, ctx = null;
    // What the microphone is making, apart from the box showing it (`box`: ended, level, tick), so another can take it up.
    const s = { box: null, levels, chunks, elapsed, discarded: false };
    const awake = async () => { try { if (navigator.wakeLock && !lock) lock = await navigator.wakeLock.request('screen'); } catch (e) { /* fine */ } };
    const asleep = () => { if (lock) lock.release().catch(() => {}); lock = null; };
    recorder.addEventListener('dataavailable', (e) => { if (e.data && e.data.size) chunks.push(e.data); });
    recorder.addEventListener('stop', () => {
      stream.getTracks().forEach((t) => t.stop());
      clearInterval(s.timer); clearInterval(meter);
      if (ctx) ctx.close().catch(() => {});
      asleep(); making.delete(s); s.over = true;
      s.box?.ended(s, recorder.mimeType);
    });
    // A phone's screen going dark would stop a long recording: ask it to stay on (where the browser lets us).
    await awake();
    if (destroyed) { stream.getTracks().forEach((t) => t.stop()); asleep(); return; }   // the page was left meanwhile
    recorder.start(1000);
    making.add(s);
    say('');
    // How loud you are, to see it is hearing you: a sample every 60 ms, drawn as the waveform.
    try {
      ctx = new (window.AudioContext || window.webkitAudioContext)();
      const an = ctx.createAnalyser(); an.fftSize = 512; ctx.createMediaStreamSource(stream).connect(an);
      const buf = new Uint8Array(an.fftSize);
      meter = setInterval(() => {
        if (pausedAt) return;                        // paused: the waveform waits too
        an.getByteTimeDomainData(buf);
        let sum = 0; for (const v of buf) sum += ((v - 128) / 128) ** 2;
        // As loud as it sounds, not as the signal measures: soft speech shows as clear spikes (4 Dec), silence stays low.
        levels.push(Math.min(1, Math.sqrt(Math.sqrt(sum / buf.length)) * 2.2));
        s.box?.level(levels);
      }, 60);
    } catch (e) { drawWave([0.2]); /* no meter: a flat line, still recording */ }
    Object.assign(s, { recorder, timer: setInterval(() => s.box?.tick(), 500), discard: () => { s.discarded = true; }, awake, asleep,
      hear: (on) => { for (const t of stream.getTracks()) t.enabled = on; },
      stop: () => { s.discarded = true; if (recorder.state !== 'inactive') recorder.stop(); },
      isPaused: () => !!pausedAt,
      pause() { if (pausedAt || recorder.state !== 'recording') return; recorder.pause(); pausedAt = Date.now(); },
      resume() { if (!pausedAt || recorder.state !== 'paused') return; recorder.resume(); pausedFor += Date.now() - pausedAt; pausedAt = 0; } });
    takeUp(s);
  }
  // A recording, just begun or kept from before, shown and finished in this box.
  function takeUp(s) {
    rec = s;
    s.box = { ended, level: drawWave, tick };
    bar.hidden = false; form()?.classList.add('recording');
    if (!s.isPaused()) onRecording(true);
    tick(); drawPause();
  }
  function tick() {
    if (!rec) return;
    const at = Math.floor(rec.elapsed());
    time.textContent = clock(at);
    if (at >= maxSeconds && !rec.isPaused()) { if (!onAudio) say(`That is the ${Math.round(maxSeconds / 60)}-minute limit: sending what was recorded.`); finish(); }
  }
  function ended(s, type) {
    rec = null; bar.hidden = true; form()?.classList.remove('recording'); onRecording(false);
    if (s.discarded || destroyed) { if (!destroyed) say(''); return; }
    const seconds = Math.round(s.elapsed() * 10) / 10;
    if (!s.chunks.length || seconds < 0.8) { say('That was too short: tap the microphone, say it, then tap the arrow.'); return; }
    const blob = new Blob(s.chunks, { type: type || 'audio/webm' });
    if (onAudio) { onAudio(blob, seconds); return; }
    send(blob, seconds, { wave: shapeOf(s.levels) });
  }
  function park() {
    const s = rec;
    rec = null; onRecording(false);
    s.box = null; s.pause(); s.hear(false); s.asleep();
    throwParked(parkAs);
    parked.set(parkAs, s);
    onParked(clock(s.elapsed()));
  }
  function unpark() {
    const s = parked.get(parkAs);
    if (!s || rec || destroyed) return false;
    parked.delete(parkAs);
    takeUp(s);
    requestAnimationFrame(() => { if (rec === s) drawWave(s.levels); });
    return true;
  }
  function finish() {
    if (!rec) return;
    if (rec.recorder.state === 'inactive') { if (rec.over) ended(rec, rec.recorder.mimeType); return; }   // the microphone was taken away while it waited
    if (rec.isPaused()) rec.resume();                // the length counts up to the pause, not the time sat paused
    rec.recorder.stop();
  }
  function drawPause() {
    const p = !!(rec && rec.isPaused());
    bar.classList.toggle('paused', p);
    pauseBtn.replaceChildren(icon(p ? ICONS.play : ICONS.pause));
    pauseBtn.setAttribute('aria-label', p ? 'Carry on recording' : 'Pause the recording');
    pauseBtn.title = p ? 'Carry on' : 'Pause';
    pauseBtn.setAttribute('aria-pressed', String(p));
    time.setAttribute('aria-label', p ? `Paused at ${time.textContent}` : '');
    if (!p) time.removeAttribute('aria-label');
  }
  function togglePause() {
    if (!rec) return;
    if (rec.isPaused()) { rec.hear(true); rec.awake(); rec.resume(); onRecording(true); } else rec.pause();
    drawPause();
  }
  // Throwing a recording away asks first once it is worth keeping (15 seconds or more).
  async function discard() {
    if (!rec) return;
    if (rec.elapsed() >= 15 && !await ask({ title: 'Throw this recording away?', text: `It is ${time.textContent} long, and cannot be brought back.`, yes: 'Throw it away', danger: true })) return;
    if (!rec) return;
    rec.discard(); finish();
  }

  // Send a recording to be turned into words, wait for them (polling), then hand them over (onWords). Resolves with the
  // text (or null when it failed: the line under the box says why, with "Try again").
  async function send(blob, seconds = 0, opts = {}) {
    last = { blob, seconds, opts };
    const meta = { seconds, wave: opts.wave || [] };
    setBusy(true); onTranscribing(meta);
    const began = Date.now();
    const working = () => `Turning it into words… ${clock((Date.now() - began) / 1000)}${seconds > 90 ? ` (a long one: about ${Math.max(1, Math.round(seconds / 5 / 60))} min)` : ''}`;
    say(working());
    const ticker = setInterval(() => { if (!destroyed) say(working()); }, 1000);
    let job = null;
    const name = agent();
    try {
      const r = await api(`/api/v2/agents/${name}/voice?job=1`, { method: 'POST', raw: blob, headers: { 'Content-Type': blob.type || 'audio/webm' } });
      const d = await r.json().catch(() => ({}));
      if (!r.ok || !d.job) throw new Error(d.message || 'That did not go. Try again.');
      job = d.job;
      inHand.add(job);
      addPending({ agent: name, job, at: Date.now(), kind, conv, ...meta });
      const text = await waitFor(job, name);
      clearInterval(ticker);
      last = null; dropPending(job);
      await deliver(text, meta);
      return text;
    } catch (e) {
      clearInterval(ticker);
      if (e.left) return null;                         // kept: picked up when the box opens again
      if (job) dropPending(job);
      retry(e.message || 'That did not work.');
      return null;
    } finally { inHand.delete(job); clearInterval(ticker); setBusy(false); onSettled(); }
  }
  const left = () => { if (destroyed && !background) throw Object.assign(new Error('left'), { left: true }); };
  async function waitFor(job, name = agent()) {
    for (let i = 0; i < 1500; i++) {                              // up to about 40 minutes
      const d = await getJSON(`/api/v2/agents/${name}/voice/${job}`).catch((e) => (e.status === 404 ? { state: 'failed', message: 'That recording is no longer kept.' } : { state: 'working' }));
      left();
      if (d.state === 'done') return d.text || '';
      if (d.state === 'failed') throw new Error(d.message || 'That did not work.');
      await new Promise((ok) => setTimeout(ok, i < 5 ? 1000 : 2000));
      left();
    }
    throw new Error('That is taking too long.');
  }
  async function deliver(text, meta) {
    if (!text) { if (destroyed && onAway) onAway('No words were heard in your voice message.', null); else say('No words were heard in that recording.'); return; }
    say('');
    await onWords(text, meta);
  }
  function retry(message) {
    if (destroyed) { if (background && onAway && last) { const l = last; onAway(message, () => send(l.blob, l.seconds, l.opts)); } return; }
    if (!last) { say(message); return; }
    say(h('span', {}, `${message} `, h('button', { type: 'button', class: 'linkish', onclick: () => send(last.blob, last.seconds, last.opts) }, 'Try again')));
  }

  // Words from a recording made before the page was reloaded.
  async function resume() {
    const mine = (p) => (p.conv || 'main') === conv;
    for (const p of readPending().filter((x) => x.agent === agent() && (x.kind || '') === kind && Date.now() - x.at < KEEP_MS && !inHand.has(x.job))) {
      if (!mine(p)) {
        // Spoken in another conversation of this agent, before a reload: sent there, without this one waiting for it.
        if (!onElsewhere || !/^(main$|t:)/.test(p.conv || 'main') || p.conv === 't:new') continue;
        inHand.add(p.job);
        waitFor(p.job, p.agent).then((text) => { dropPending(p.job); return text ? onElsewhere(p.conv || 'main', text, { seconds: p.seconds || 0, wave: p.wave || [] }) : null; })
          .catch((e) => { if (e.left) return; dropPending(p.job); if (onAway) onAway(e.message, null); }).finally(() => inHand.delete(p.job));
        continue;
      }
      inHand.add(p.job);
      setBusy(true); say('Picking up your recording…'); onTranscribing({ seconds: p.seconds || 0, wave: p.wave || [] });
      try { const text = await waitFor(p.job); dropPending(p.job); await deliver(text, { seconds: p.seconds || 0, wave: p.wave || [] }); }
      catch (e) { if (!e.left) dropPending(p.job); if (!destroyed) say(e.message); } finally { inHand.delete(p.job); }
      setBusy(false); onSettled();
    }
  }
  return {
    mic, bar, send, resume, start, unpark,
    get recording() { return !!rec; }, get busy() { return busy; },
    discard: () => { if (rec) { rec.discard(); finish(); } },
    destroy() {
      if (rec && parkAs && (rec.over || rec.recorder.state !== 'inactive') && rec.elapsed() >= 1) { destroyed = true; park(); return; }
      destroyed = true; if (rec) { rec.discard(); finish(); }
    },
  };
}
