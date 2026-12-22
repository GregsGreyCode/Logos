// The floating agents (story M4): each agent you can talk to is its Logos mark, in its colour (ST2),
// bouncing softly about the chat's empty space. A mark shows the agent's state: asleep, thinking (typing, or your
// message waiting for it), waiting on you (a Noticeboard request from it), or off (the AI computer is off,
// or the agent is not running). Click a mark to talk to that agent. In a conversation the marks sit in the
// header: the current one with its name, the others small, one click to switch. On this page a mark is its circle alone:
// its name and state are its aria-label and tooltip, and the state is in the agent's row of the chats list. Motion follows
// Settings: Full, Calm or Still.
import { createRecorder } from './voice.js';
import { bounceFeel, bounceReady } from './bounce-feel.js';
import { roomsList } from './rooms-list.js';
import * as rail from './rail.js';
import { handOver } from './home.js';
import { handFiles, filesOf } from './file-drop.js';
import { h, getJSON, icon, ICONS } from './util.js';
import * as mx from './mx.js';
import { onMuteChange, muteOf, muteWords, openMuteMenu, BELL_OFF } from './chat-mute.js';

// Moods: unplugged when the AI computer (the model server) is off; asleep when it is on but the
// agent's model is not loaded; waking while it loads (words that suit the Motion setting, rotating);
// awake when loaded; thinking while it replies; waiting when it needs you; off when the agent is stopped.
// These are the words for an agent's state everywhere: "Running" only told that its sandbox was up, which an asleep or awake
// agent always is. A quiet agent reads "Idle" and a loaded one "Ready"; a problem stays "Unplugged" or "Not running".
export const MOODS = { unplugged: 'Unplugged', asleep: 'Idle', waking: 'Waking up', awake: 'Ready',
  thinking: 'Thinking…', waiting: 'Waiting on you', off: 'Not running' };
// The mood the agent list alone tells (no Matrix or Noticeboard): off, unplugged, awake or asleep.
export const baseMood = (a) => (a.running === false ? 'off' : a.model_up === false ? 'unplugged' : a.model_loaded === true ? 'awake' : 'asleep');
const WAKING = {
  calm: ['Meditating', 'Stretching', 'Yawning', 'Brewing tea', 'Opening one eye', 'Breathing in'],
  full: ['Bouncing off the walls', 'Doing star jumps', 'Revving up', 'Cartwheeling', 'Chugging espresso', 'Warming up'],
  still: ['Waking up'],
};
let wakeTurn = 0;
const wakingWord = () => { const list = WAKING[document.documentElement.dataset.motion] || WAKING.calm; return list[wakeTurn % list.length]; };
// While anything is waking, its words turn over every 2.5 s (in the agent's row of the chats list, and in a mark's label).
setInterval(() => {
  const els = document.querySelectorAll('.agent-mark.mood-waking .mark-label > span, .void-state.mood-waking:not(.listening)');
  if (!els.length) return;
  wakeTurn += 1;
  for (const el of els) el.textContent = wakingWord();
}, 2500);
// The mood that needs no words in a row: the green dot says it. Every other mood is spelled out.
export const READY = 'awake';
export const moodWords = (mood) => (mood === 'waking' ? wakingWord() : MOODS[mood]);

// One agent's mark: the Logos glyph in the agent's colour. With `label` (the default) its name and mood are under it; the
// floating agents on the Agents page pass label: false and are the circle alone.
export function mark(agent, { size = 'big', mood = 'asleep', href = null, current = false, label = true } = {}) {
  const tag = href ? 'a' : 'span';
  return h(tag, { class: `agent-mark ${size} mood-${mood}${current ? ' current' : ''}`, href: href || null,
    style: `--mark: var(--agent-${agent.name}, var(--${agent.name}, var(--accent)))`, 'data-agent': agent.name,
    'aria-label': `${agent.display_name}: ${MOODS[mood]}${href ? '. Talk to it' : ''}`, title: `${agent.display_name} · ${MOODS[mood]}` },
  // The name rides inside the drifting part, so it moves with its mark.
  h('span', { class: 'mark-fx' }, h('span', { class: 'mark-fy' },
    h('span', { class: 'mark-top' }, h('span', { class: 'mark-glow', 'aria-hidden': 'true' }, h('span', { class: 'mark-glyph' }))),
    label ? h('span', { class: 'mark-label', 'aria-hidden': 'true' }, h('strong', {}, agent.display_name), h('span', {}, moodWords(mood))) : null)));
}

// A group's picture: the people icon in a circle of its first agent's colour. The same in the Chats list, the chat
// switcher and the group's own header (28 Nov: the group's header had no picture).
export const groupAvatar = (agent) => h('span', { class: 'void-avatar group', 'aria-hidden': 'true',
  style: `--mark: var(--agent-${agent?.name}, var(--accent))` }, icon(ICONS.people));

// What each agent is doing now, shared: every answer of moods() is announced as `logos:moods` (detail: { name: mood }), so
// the chats list shows the state from the Agents page's own polling instead of asking again. An agent being recorded for
// is announced as `logos:listening` (detail: { name, on }) and read back with listeningNow.
const listening = new Set();
export const listeningNow = (name) => listening.has(name);
const setListening = (name, on) => {
  if (on === listening.has(name)) return;
  if (on) listening.add(name); else listening.delete(name);
  window.dispatchEvent(new CustomEvent('logos:listening', { detail: { name, on } }));
};

// Unread messages per agent chat, shared the same way: the chats list announces its counts as `logos:unread` (detail: { name: n }
// for every agent) and the floating circles carry them as a badge (unreadOn).
let unreadMap = {};
export const setUnread = (map) => {
  if (JSON.stringify(map) === JSON.stringify(unreadMap)) return;
  unreadMap = map;
  window.dispatchEvent(new CustomEvent('logos:unread', { detail: map }));
};
export function unreadOn(el, name) {
  if (el.classList.contains('private')) return;
  const n = unreadMap[name] || 0, top = el.querySelector('.mark-top'), badge = top?.querySelector('.mark-unread');
  const words = (t) => (t || '').replace(/, \d+ unread$/, '') + (n ? `, ${n} unread` : '');
  if (el.getAttribute('aria-label')) el.setAttribute('aria-label', words(el.getAttribute('aria-label')));
  if (el.title) el.title = words(el.title);
  if (!top) return;
  if (!n) { badge?.remove(); return; }
  const t = String(n);
  if (badge) { if (badge.textContent !== t) badge.textContent = t; } else top.append(h('span', { class: 'mark-unread', 'aria-hidden': 'true' }, t));
}

// Each agent's state, from its Matrix room (this browser), the Noticeboard and the agent list.
export async function moods(agents) {
  const out = await moodsNow(agents);
  window.dispatchEvent(new CustomEvent('logos:moods', { detail: out }));
  return out;
}
async function moodsNow(agents) {
  // Fresh AI-computer state each time (the server checks the model server at most every 20 s).
  try {
    const live = Object.fromEntries(((await getJSON('/api/v2/agents')).agents || []).map((a) => [a.name, a]));
    agents = agents.map((a) => (live[a.name] ? { ...a, running: live[a.name].running, model_up: live[a.name].model_up, model_loaded: live[a.name].model_loaded } : a));
  } catch (e) { /* keep what we had */ }
  const out = Object.fromEntries(agents.map((a) => [a.name, baseMood(a)]));
  try {
    const nb = await getJSON('/api/v2/noticeboard');
    for (const m of nb.waiting || []) if (out[m.from] && !['off', 'unplugged'].includes(out[m.from])) out[m.from] = 'waiting';
  } catch (e) { /* the Noticeboard is a nicety here */ }
  try {
    const c = mx.saved() ? await mx.get() : null;
    if (c) {
      const me = c.getUserId();
      for (const a of agents) {
        if (!a.matrix_id || ['off', 'unplugged'].includes(out[a.name])) continue;
        const rooms = c.getRooms().filter((r) => r.getMyMembership() === 'join' && r.getMember(a.matrix_id)?.membership === 'join');
        for (const r of rooms) {
          const typing = r.getMember(a.matrix_id)?.typing;
          const evs = r.getLiveTimeline().getEvents().filter((e) => e.getType() === 'm.room.message' && e.getContent().msgtype !== 'm.notice');
          const last = evs[evs.length - 1];
          const unanswered = last && last.getSender() === me && Date.now() - last.getTs() < 15 * 60000;
          // Your message waits and the model is not loaded yet: it is loading (waking); else thinking.
          if (typing) out[a.name] = 'thinking';
          else if (unanswered) out[a.name] = out[a.name] === 'asleep' ? 'waking' : 'thinking';
        }
      }
    }
  } catch (e) { /* Matrix not ready: the marks stay as they are */ }
  return out;
}

// The void: every agent floating, nothing else, until you pick one. Each starts at its own spot and moves slowly in a straight line, bouncing off the stage's edges and off the others.
// To speak to an agent, tap its mark (however long the press), then the arrow to send. Two quick taps on it open its chat.
export async function voidView(root, agents, others = []) {
  let alive = true;
  const field = h('div', { class: 'void-field' });
  // No question or how-to above the agents. The line is there only while it says something: sending, or what went wrong.
  const ask = h('p', { class: 'void-ask', role: 'status', hidden: true });
  // The agents this person has no chat with yet (a new install, a new agent), or all of them while chat is not connected on
  // this device: a tap on one opens its chat, where Start the conversation is, and records nothing (19 Dec: on a new install
  // a click on the one circle only asked for the microphone, and no row led to the chat). Looked up with the moods.
  const roomless = new Set();
  const findRoomless = async () => {
    let c = null;
    try { c = mx.saved() ? await mx.get() : null; } catch (e) { return; }      // not known just now: as it was
    const without = agents.filter((a) => !c || !a.matrix_id || !c.getRooms().some((r) => r.getMyMembership() === 'join'
      && ['join', 'invite'].includes(r.getMember(a.matrix_id)?.membership)));
    roomless.clear(); for (const a of without) roomless.add(a.name);
    for (const el of field.querySelectorAll(':scope > .agent-mark[data-voice]')) el.dataset.voice = roomless.has(el.dataset.agent) ? '0' : '1';
  };
  // Speaking to an agent: a tap on its mark starts, the arrow sends: its words go to its chat as a voice message.
  const dock = h('div', { class: 'void-rec-dock' });
  const recorders = {};
  const sayAsk = (t) => { if (typeof t === 'string') tell(t); else { ask.replaceChildren(t); ask.hidden = false; } };
  const markOf = (name) => field.querySelector(`.agent-mark[data-agent="${name}"]`);
  const recording = () => Object.values(recorders).some((r) => r.recording || r.busy);
  // A tap records at once, but for as long as a second tap would still open the chat (DOUBLE ms) nothing says so: the strip
  // and the red ring come when that time is up, so two quick taps never flash them. The circle answers the tap itself
  // (.tapped). leaving: the chat is being opened, nothing of the recording is shown any more.
  let holdTimer = 0, held = null, leaving = false;
  function holdTap(el) {
    dock.classList.add('held'); el.classList.add('tapped');
    clearTimeout(holdTimer);
    holdTimer = setTimeout(() => {
      holdTimer = 0; el.classList.remove('tapped');
      if (leaving || !alive) return;
      dock.classList.remove('held');
      const name = held; held = null;
      if (name && recorders[name]?.recording) { markOf(name)?.classList.add('recording'); setListening(name, true); }
    }, DOUBLE);
  }
  // Two quick taps: the chat opens, the circle growing towards you as it does (not with Still movement or Animations off). What the first tap
  // began recording is thrown away at once.
  const ZOOM = 240;
  function openChat(el) {
    const go = () => { location.hash = el.dataset.href; };
    leaving = true; held = null; dock.classList.add('held');
    recorders[el.dataset.agent]?.discard();
    const quiet = stillMotion() || document.documentElement.dataset.anim === 'off';      // the app's two settings, not the device's (docs/opening.md, Motion)
    const after = () => setTimeout(() => { leaving = false; el.classList.remove('zoom-in'); field.classList.remove('zooming'); dock.classList.remove('held'); }, 400);   // should the page still be here
    if (quiet) { go(); after(); return; }
    el.classList.remove('tapped'); el.classList.add('zoom-in'); field.classList.add('zooming');
    setTimeout(() => { go(); after(); }, ZOOM);
  }
  function recorderFor(a) {
    if (recorders[a.name]) return recorders[a.name];
    const r = createRecorder({ agent: a.name, say: sayAsk,
      onWords: (text, meta) => { handOver(a.name, text, meta); location.hash = `#/chat/${a.name}`; },
      onRecording: (on) => {
        if (on && (holdTimer || leaving)) { held = a.name; return; }      // not shown yet: a second tap may be coming (holdTap)
        if (!on && held === a.name) held = null;
        const el = markOf(a.name);
        if (el) el.classList.toggle('recording', on);
        setListening(a.name, on);
        if (!on) draw(lastMoods);
      } });
    dock.append(r.bar);
    return (recorders[a.name] = r);
  }
  // Spots spread evenly for however many agents there are, centred (on a wide screen two agents sat
  // off to the left). Yours first, then the private ones.
  const all = [...agents.map((a) => ({ a, mine: true })), ...others.map((a) => ({ a, mine: false }))];
  const layout = () => (window.matchMedia('(max-width: 599px)').matches ? 'phone' : 'wide');
  const spot = (i, n) => {
    if (layout() === 'phone') {                               // two columns, rows down the screen
      const rows = Math.ceil(n / 2), row = Math.floor(i / 2), last = i === n - 1 && n % 2 === 1;
      return [last ? 50 : (i % 2 ? 72 : 28), rows === 1 ? 50 : 16 + (58 * row) / Math.max(rows - 1, 1)];
    }
    const x = n === 1 ? 50 : 18 + (64 * i) / (n - 1);
    const y = [44, 34, 54, 40, 50, 36][i % 6];
    return [x, y];
  };
  let lastMoods = Object.fromEntries(agents.map((a) => [a.name, 'asleep']));
  let busy = false, redrawWanted = false;
  // Each mark is made once and then updated in place (remade for a new mood, its place and heading would start again). Only a change in which agents there are makes them anew.
  const moodOf = (a, mine, m) => (mine ? (m[a.name] || 'asleep') : (a.running === false ? 'off' : 'asleep'));
  const fill = (el, a, mine, i, m) => {
    const mood = moodOf(a, mine, m);
    el.className = el.className.replace(/\bmood-[\w-]+/, `mood-${mood}`);
    if (mine) {
      el.title = `${a.display_name} · ${MOODS[mood]}`;
      el.setAttribute('aria-label', `${a.display_name}: ${MOODS[mood]}. ${a.voice && !roomless.has(a.name) ? 'Tap to speak to it' : 'Talk to it'}`);
    }
    unreadOn(el, a.name);
    const [x, y] = spot(i, all.length);
    if (el.style.getPropertyValue('--x') !== `${x}%`) el.style.setProperty('--x', `${x}%`);
    if (el.style.getPropertyValue('--y') !== `${y}%`) el.style.setProperty('--y', `${y}%`);
  };
  // How much room a mark takes (its circle). The stage's CSS keeps that whole box inside it (app.css,
  // .void-field .agent-mark); a phone's stage is as tall as its rows of agents need.
  const sized = () => {
    const rows = Math.ceil(all.length / 2);
    if (field.style.getPropertyValue('--rows') !== String(rows)) field.style.setProperty('--rows', String(rows));
    for (const el of field.querySelectorAll(':scope > .agent-mark')) {
      const hgt = `${el.offsetHeight}px`, wid = `${el.offsetWidth}px`;
      if (hgt === '0px') continue;                           // not on the page yet
      if (el.style.getPropertyValue('--mark-h') !== hgt) el.style.setProperty('--mark-h', hgt);
      if (el.style.getPropertyValue('--mark-w') !== wid) el.style.setProperty('--mark-w', wid);
    }
  };
  const watch = typeof ResizeObserver === 'function' ? new ResizeObserver(() => { sized(); measure(); }) : null;
  watch?.observe(field);                                       // the stage's own size changes too
  const draw = (m) => {
    lastMoods = m;
    if (busy) { redrawWanted = true; return; }               // never redraw under a finger
    const have = [...field.querySelectorAll(':scope > .agent-mark')];
    if (have.length === all.length && have.every((el, i) => el.dataset.agent === all[i].a.name)) {
      all.forEach(({ a, mine }, i) => fill(have[i], a, mine, i, m));
      sized(); measure();
      return;
    }
    field.replaceChildren(...all.map(({ a, mine }, i) => {
      // Not a real link: a long press on one made Android offer to copy or save it. A tap
      // speaks to it, or opens the chat with voice off (speakOrOpen below); Enter opens the chat.
      const el = mark(a, { size: 'big', mood: moodOf(a, mine, m), label: false });
      if (mine) { el.dataset.href = `#/chat/${a.name}`; el.setAttribute('role', 'link'); el.tabIndex = 0; }
      if (mine && a.voice) el.dataset.voice = roomless.has(a.name) ? '0' : '1';   // 1: a tap speaks to it (no microphone button on the mark)
      if (!mine) {
        el.classList.add('private');
        el.title = `${a.display_name} · private to its owner`;
        el.setAttribute('aria-label', `${a.display_name}: private to its owner`);
        el.querySelector('.mark-top').append(h('span', { class: 'mark-lock', 'aria-hidden': 'true' }, icon(ICONS.lock)));
      }
      fill(el, a, mine, i, m);
      el.draggable = false;
      return el;
    }));
    sized(); measure();
    for (const el of field.children) watch?.observe(el);     // and again whenever one changes size: on the page at last, a font arriving, another look
  };

  // ── bouncing ─────────────────────────────────────────────────────────────────────────────────
  // One animation-frame loop moves every circle in a straight line at its own slow speed (its drift speed, `sp`). A circle
  // bounces off the stage's edges and off the other circles (equal masses; a little energy is lost while one is fast) and its
  // speed eases back to its own drift speed (a down agent's circle eases to a stop); the bounce is a brief squash along the line of
  // impact, growing with the impact, and a faint ring in the agent's colour. A slide that begins on a circle grabs it: it
  // follows the pointer, pushing the others aside, and on release flies off with the pointer's last 100 ms of velocity (the
  // press section below). Circles are placed with `transform` on the mark (so its hit area moves with it), from sizes measured
  // outside the frame (measure()). Nothing moves with motion Still, while a tip points at a circle, or while
  // a finger or button is down on a mark that has not been slid; the circle recorded for holds still.
  // A bounce is felt (sound and buzz, bounce-feel.js) only when a hand is in it: a circle held, or one still flying faster than
  // twice its drift speed (a throw or a knock) hitting at 80 px/s or more. A held circle is felt from 40 px/s. Drift speeds are 8 to 14 px/s
  // (21 at Full), so the idle bounces of a day never reach it.
  const FEEL_HAND = 40, FEEL_FLYING = 80, FEEL_RATIO = 2;
  const EDGE = 8, GIVE = 0.05, GIVE_MS = 300, PULSE_MS = 500;
  const THROW_CAP = 1600, SETTLE_S = 0.75, SETTLE_STOP_S = 0.3, RESTITUTION = 0.85, SQUASH_MAX = 0.12, FLICK_WINDOW = 100, FLICK_MIN = 60;
  const clamp01 = (v) => Math.min(1, Math.max(0, v));
  // Full motion runs the step half as fast again; speeds that come from a pointer are divided by it so a throw leaves at the pointer's speed.
  const gain = () => (document.documentElement.dataset.motion === 'full' ? 1.5 : 1);
  let cs = [], raf = 0, last = 0, gone = false;
  const stillMotion = () => document.documentElement.dataset.motion === 'still';
  const hashOf = (name) => { let n = 2166136261; for (const ch of name) n = Math.imul(n ^ ch.charCodeAt(0), 16777619) >>> 0; return n; };
  // Heading and speed (8 to 14 px a second) from the agent's name: the same every visit, never along an axis.
  const heading = (c) => {
    const n = hashOf(c.name), ang = (n % 4) * (Math.PI / 2) + 0.3 + (((n >>> 8) % 1000) / 1000) * (Math.PI / 2 - 0.6);
    c.sp = 8 + ((n >>> 20) % 7); c.vx = Math.cos(ang) * c.sp; c.vy = Math.sin(ang) * c.sp; c.ux = Math.cos(ang); c.uy = Math.sin(ang);
  };
  // The velocity at speed `to` along its present heading (along the open axis for a circle that can only move on one).
  const keepSpeed = (c, to = c.sp) => {
    if (c.fixX) c.vx = 0;
    if (c.fixY) c.vy = 0;
    const len = Math.hypot(c.vx, c.vy);
    if (len < 1e-6) { if (!c.fixX) c.vx = to; else if (!c.fixY) c.vy = to; } else { c.vx *= to / len; c.vy *= to / len; }
  };
  // One rule for every circle: its speed eases toward its own drift speed (from above after a throw or a knock, from below after
  // being stopped), keeping its heading.
  const ease = (c, dt) => {
    const s = Math.hypot(c.vx, c.vy);
    if (s > 1e-3) { c.ux = c.vx / s; c.uy = c.vy / s; } else { c.vx = c.ux * 1e-3; c.vy = c.uy * 1e-3; }
    const to = c.down ? 0 : c.sp;     // a down agent's circle eases to a stop where it is, and back into its drift when it is up again
    keepSpeed(c, to + (s - to) * Math.exp(-dt / (c.down || s < to ? SETTLE_STOP_S : SETTLE_S)));   // a throw coasts; stopping a down circle, or picking a slow one up, is quick
  };
  const excess = (c) => clamp01((Math.hypot(c.vx, c.vy) - c.sp) / 60);
  const clampIn = (c) => { c.x = c.fixX ? c.cx : Math.min(Math.max(c.x, c.loX), c.hiX); c.y = c.fixY ? c.cy : Math.min(Math.max(c.y, c.loY), c.hiY); };
  const place = (c) => {
    const tx = Math.round((c.x - c.hx) * 100) / 100, ty = Math.round((c.y - c.hy) * 100) / 100;
    if (tx === c.ox && ty === c.oy) return;
    c.ox = tx; c.oy = ty;
    c.el.style.transform = tx || ty ? `translate(calc(-50% + ${tx}px), calc(-50% + ${ty}px))` : '';
  };
  // Sizes, home spots and room, read from the page (never inside a frame): on arrival, a resize, a change of agents.
  function measure() {
    if (gone) return;
    const els = [...field.querySelectorAll(':scope > .agent-mark')];
    if (cs.length !== els.length || cs.some((c, i) => c.el !== els[i])) cs = els.map((el) => ({ el, name: el.dataset.agent, x: NaN, y: NaN, ox: 0, oy: 0, bounceUntil: 0, pulsedAt: -1e9 }));
    const fr = field.getBoundingClientRect(), W = field.clientWidth, H = field.clientHeight;
    for (const c of cs) {
      const top = c.el.querySelector('.mark-top');
      if (!top || !W || !H || getComputedStyle(c.el).position !== 'absolute') { c.ok = false; continue; }
      const w = top.offsetWidth;
      if (!w) { c.ok = false; continue; }
      const r = c.el.getBoundingClientRect();
      c.ok = true; c.top = top; c.r = w / 2;
      c.hx = r.left + r.width / 2 - fr.left - c.ox; c.hy = r.top + r.height / 2 - fr.top - c.oy;
      c.loX = c.r + EDGE; c.hiX = W - c.r - EDGE; c.loY = c.r + EDGE; c.hiY = H - c.r - EDGE;
      c.fixX = c.hiX - c.loX < 2; c.fixY = c.hiY - c.loY < 2; c.cx = W / 2; c.cy = H / 2;
      if (Number.isNaN(c.x)) { c.x = c.hx; c.y = c.hy; heading(c); }
      c.ux ??= 1; c.uy ??= 0;
      clampIn(c);
    }
    const seed = field.dataset.seed;                          // test hook: {"name": [x, y, vx, vy]} in stage pixels, read once
    if (seed) {
      delete field.dataset.seed;
      try { const o = JSON.parse(seed); for (const c of cs) if (c.ok && o[c.name]) { [c.x, c.y, c.vx, c.vy] = o[c.name]; c.sp = Math.hypot(c.vx, c.vy) || c.sp; if (c.sp) { c.ux = c.vx / c.sp; c.uy = c.vy / c.sp; } } } catch (e) { /* not a seed */ }
    }
    for (let k = 0; k < 4; k += 1) { separate(); for (const c of cs) if (c.ok) clampIn(c); }
    if (stillMotion()) rest();
    sync();
  }
  // A circle that does not move on its own account: recorded for, held in a hand, or down (its agent is unplugged or not running)
  // and come to rest. Others bounce off it as off a wall; a hand's circle moves at the pointer's velocity (hvx, hvy).
  const fixed = (c) => c.rec || c.grab || c.parked;
  const vOf = (c) => (c.grab ? [c.hvx, c.hvy] : fixed(c) ? [0, 0] : [c.vx, c.vy]);
  // Pushes overlapping circles apart. With `bounce`, circles that were closing also trade their velocity along the line between
  // them (equal masses; a fixed circle returns the whole of it), losing a little while one of them is fast, and give.
  function separate(bounce, now) {
    const live = cs.filter((c) => c.ok);
    for (let sweep = 0; sweep < 3; sweep += 1) {      // a push can shove a circle into a third: sweep again, three times at most
    let hit = false;
    for (let i = 0; i < live.length; i += 1) for (let j = i + 1; j < live.length; j += 1) {
      const a = live[i], b = live[j];
      let dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy);
      const gap = a.r + b.r;
      if (d >= gap) continue;
      const fa = !fixed(a), fb = !fixed(b);
      if (!fa && !fb) continue;                                // two fixed circles never overlap (a hand's yields, below)
      hit = true;
      if (d < 1e-6) { dx = 1; dy = 0; d = 1; }
      const nx = dx / d, ny = dy / d, push = gap - d;
      if (fa && fb) { a.x -= nx * push / 2; a.y -= ny * push / 2; b.x += nx * push / 2; b.y += ny * push / 2; }
      else if (fa) { a.x -= nx * push; a.y -= ny * push; }
      else { b.x += nx * push; b.y += ny * push; }
      // A wall behind one of them takes its share of the push back (the stage clamps it): the other gives way the rest of the way.
      if (fa) clampIn(a);
      if (fb) clampIn(b);
      const left = gap - Math.hypot(b.x - a.x, b.y - a.y);
      if (left > 1e-3) {
        if (fb) { b.x += nx * left; b.y += ny * left; clampIn(b); }
        if (fa && gap - Math.hypot(b.x - a.x, b.y - a.y) > 1e-3) { const l2 = gap - Math.hypot(b.x - a.x, b.y - a.y); a.x -= nx * l2; a.y -= ny * l2; clampIn(a); }
      }
      if (!bounce) continue;
      const [ax, ay] = vOf(a), [bx, by] = vOf(b), vn = (ax - bx) * nx + (ay - by) * ny;
      if (vn <= 0) continue;
      const k = gain(), e = 1 - (1 - RESTITUTION) * Math.max(fa ? excess(a) : 0, fb ? excess(b) : 0, !fa || !fb ? clamp01(vn * k / 60) : 0);
      const flying = (fa && Math.hypot(a.vx, a.vy) > FEEL_RATIO * a.sp) || (fb && Math.hypot(b.vx, b.vy) > FEEL_RATIO * b.sp);   // a throw or a knock, before the speeds are traded
      if (fa && fb) { const j2 = (1 + e) * vn / 2; a.vx -= j2 * nx; a.vy -= j2 * ny; b.vx += j2 * nx; b.vy += j2 * ny; }
      else if (fa) { a.vx -= (1 + e) * vn * nx; a.vy -= (1 + e) * vn * ny; }
      else { b.vx += (1 + e) * vn * nx; b.vy += (1 + e) * vn * ny; }
      const gave = [fa && (capSpeed(a), give(a, nx, ny, now, vn * k)), fb && (capSpeed(b), give(b, -nx, -ny, now, vn * k))];
      if ((gave[0] || gave[1]) && (a.grab || b.grab ? vn * k >= FEEL_HAND : flying && vn * k >= FEEL_FLYING)) bounceFeel(vn * k);
    }
    if (!hit) break;
    }
  }
  const capSpeed = (c) => { const s = Math.hypot(c.vx, c.vy), top = THROW_CAP / gain(); if (s > top) { c.vx *= top / s; c.vy *= top / s; } };
  // A hand's circle never overlaps another: where the others cannot give way (a wall behind them, a fixed circle), it does.
  function yield_() {
    for (const g of cs) if (g.ok && g.grab) for (let k = 0; k < 3; k += 1) for (const o of cs) {
      if (o === g || !o.ok) continue;
      const dx = g.x - o.x, dy = g.y - o.y, d = Math.hypot(dx, dy) || 1, gap = g.r + o.r;
      if (d >= gap) continue;
      g.x += dx / d * (gap - d); g.y += dy / d * (gap - d); clampIn(g);
    }
  }
  // The give: a squash along the line of impact (nx, ny) that springs back, and a ring that fades out. Both grow with the
  // impact speed (px/s): a drift touch is the small give, a hard hit the squash of up to SQUASH_MAX.
  function give(c, nx, ny, now, impact = 0) {
    if (now - c.pulsedAt < GIVE_MS) return false;
    c.pulsedAt = now; c.bounceUntil = now + GIVE_MS + 20;
    c.el.classList.add('bounce');
    const t = clamp01((impact - 30) / 600), amt = GIVE + (SQUASH_MAX - GIVE) * t;
    const a = Math.atan2(ny, nx), pose = (sx, sy) => `rotate(${a}rad) scale(${sx}, ${sy}) rotate(${-a}rad)`;
    if (!c.top.animate) return true;
    c.top.animate([{ transform: pose(1, 1) }, { transform: pose(1 - amt, 1 + amt * 0.6), offset: 0.25 }, { transform: pose(1, 1) }], { duration: GIVE_MS, easing: 'cubic-bezier(.2, .8, .2, 1)' });
    const ring = h('span', { class: 'mark-pulse', 'aria-hidden': 'true' });
    c.top.append(ring);
    ring.animate([{ transform: 'scale(1)', opacity: 0.5 + 0.2 * t }, { transform: `scale(${1.5 + 0.4 * t})`, opacity: 0 }], { duration: PULSE_MS, easing: 'ease-out' }).onfinish = () => ring.remove();
    return true;
  }
  // A wall bounce of circle c at impact speed `impact`: felt when it is a flying one's (not a held circle, which the walls only stop).
  const wallFeel = (c, impact) => { if (impact >= FEEL_FLYING && Math.hypot(c.vx, c.vy) > FEEL_RATIO * c.sp) bounceFeel(impact); };
  const isDown = (el) => el.classList.contains('mood-unplugged') || el.classList.contains('mood-off');
  // The speed of a hand's circle: the pointer's travel over its last FLICK_WINDOW ms (stage px/s), 0 once it has rested that long.
  function pointerVelocity(hist, t) {
    const seen = hist.filter((p) => p.t >= t - FLICK_WINDOW);
    if (!seen.length) return [0, 0];
    const first = seen[0], last = hist[hist.length - 1], dt = Math.max(t - first.t, 30) / 1000;
    return [(last.x - first.x) / dt, (last.y - first.y) / dt];
  }
  // One frame: circles take their velocity, walls and each other turn them, speeds ease. Fast circles are advanced in small
  // sub-steps (no more than a third of a radius each) so none passes through a wall or another circle.
  function step(dt, now) {
    const clock = performance.now();
    let fast = 0, small = Infinity;
    for (const c of cs) {
      if (!c.ok || Number.isNaN(c.x)) continue;
      c.rec = c.el.classList.contains('recording');
      c.down = isDown(c.el);
      if (c.grab) {
        c.x = c.gx; c.y = c.gy; clampIn(c);
        [c.hvx, c.hvy] = pointerVelocity(c.hist, clock); c.hvx /= gain(); c.hvy /= gain();
      }
      if (c.parked && !c.down) c.parked = false;
      small = Math.min(small, c.r);
      if (!fixed(c)) fast = Math.max(fast, Math.hypot(c.vx, c.vy));
    }
    const n = Math.min(40, Math.max(1, Math.ceil(fast * dt / (small / 3)))), sub = dt / n;
    for (let q = 0; q < n; q += 1) {
      for (const c of cs) {
        if (!c.ok || Number.isNaN(c.x) || fixed(c)) continue;
        c.x += c.vx * sub; c.y += c.vy * sub;
        const k = gain(), e = 1 - (1 - RESTITUTION) * excess(c);
        if (c.x < c.loX && !c.fixX) { c.x = c.loX; if (give(c, -1, 0, now, Math.abs(c.vx) * k)) wallFeel(c, Math.abs(c.vx) * k); c.vx = Math.abs(c.vx) * e; }
        else if (c.x > c.hiX && !c.fixX) { c.x = c.hiX; if (give(c, 1, 0, now, Math.abs(c.vx) * k)) wallFeel(c, Math.abs(c.vx) * k); c.vx = -Math.abs(c.vx) * e; }
        if (c.y < c.loY && !c.fixY) { c.y = c.loY; if (give(c, 0, -1, now, Math.abs(c.vy) * k)) wallFeel(c, Math.abs(c.vy) * k); c.vy = Math.abs(c.vy) * e; }
        else if (c.y > c.hiY && !c.fixY) { c.y = c.hiY; if (give(c, 0, 1, now, Math.abs(c.vy) * k)) wallFeel(c, Math.abs(c.vy) * k); c.vy = -Math.abs(c.vy) * e; }
        clampIn(c);
        ease(c, sub);
        if (c.down && Math.hypot(c.vx, c.vy) < 0.5) { c.vx = 0; c.vy = 0; c.parked = true; }   // a down circle has come to rest: now a fixed object
      }
      separate(true, now);
      for (const c of cs) if (c.ok && !fixed(c)) clampIn(c);
    }
    separate(false, now);
    for (const c of cs) if (c.ok && !fixed(c)) clampIn(c);
    yield_();
    for (const c of cs) {
      if (!c.ok) continue;
      if (c.bounceUntil && now > c.bounceUntil) { c.bounceUntil = 0; c.el.classList.remove('bounce'); }
      place(c);
    }
  }
  const holding = () => (!!g && !g.grab) || document.documentElement.classList.contains('tip-still');
  function fly(ts) {
    raf = requestAnimationFrame(fly);
    const dt = last ? Math.min((ts - last) / 1000, 0.05) : 0;     // a tab coming back never throws the circles
    last = ts;
    if (g?.grab && document.documentElement.classList.contains('tip-still')) letGo(g, null);   // a tip comes up: the circle is dropped
    if (holding()) return;
    step(dt * gain(), ts);                                      // Full: half as fast again as Calm
  }
  // Back to the default spots, no effects: Still motion, or leaving.
  function rest() {
    for (const c of cs) {
      c.el.classList.remove('bounce'); c.bounceUntil = 0;
      for (const an of c.top?.getAnimations?.() || []) an.cancel();
      c.el.querySelectorAll('.mark-pulse').forEach((n) => n.remove());
      if (c.ok) { c.x = c.hx; c.y = c.hy; clampIn(c); }
      c.ox = 0; c.oy = 0; c.el.style.transform = '';
    }
  }
  // Runs while the page is shown, motion is allowed and some circle has room to move.
  function sync() {
    const want = !gone && !document.hidden && !stillMotion() && cs.some((c) => c.ok && (!c.fixX || !c.fixY));
    if (!want && g?.grab) letGo(g, null);
    if (want && !raf) { last = 0; raf = requestAnimationFrame(fly); }
    else if (!want && raf) { cancelAnimationFrame(raf); raf = 0; if (stillMotion()) rest(); }
  }
  const motionWatch = new MutationObserver(() => { if (stillMotion()) rest(); else for (const c of cs) if (c.ok) { c.x = c.hx; c.y = c.hy; clampIn(c); } sync(); });
  motionWatch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-motion'] });
  document.addEventListener('visibilitychange', sync);
  window.addEventListener('resize', measure);
  // ── shake ────────────────────────────────────────────────────────────────────────────────────
  // Shaking the device throws every free circle (not the one recorded for, a down agent's, or one in a hand) while the page is
  // shown and moving: a shake is a strong reversal (two peaks above SHAKE_MIN m/s², within SHAKE_WINDOW_MS, pointing roughly
  // opposite ways), never a single bump, a step or a tilt. Gravity is filtered out (the device's own `acceleration`, else a
  // high-pass of the reading with gravity). Each circle leaves at SHAKE_KICK_MIN to SHAKE_KICK_MAX px/s (the stronger the shake the
  // faster, never above the throw cap), in the shake's direction on the screen mixed with its own share of the compass so they
  // scatter; the usual rules then bring it back to its drift. One hard jolt scatters too: a push at or above PUSH_MIN m/s², in
  // roughly one direction for PUSH_MS (events no further apart than PUSH_GAP_MS) over at least two motion events (a one-sample spike or anything gentler does nothing),
  // once per push. The circles go the way loose things in a box would, opposite to the device's acceleration (PUSH_SHARE: the
  // common direction outweighs each circle's own share more than in a shake). A device that wants leave first (iOS) is asked on the release of the first throw, once in a browser session.
  const SHAKE_MIN = 14, SHAKE_FULL = 40, SHAKE_WINDOW_MS = 500, SHAKE_PEAK_GAP_MS = 40, SHAKE_TURN = -0.3, SHAKE_EVERY_MS = 250;
  const PUSH_MIN = 20, PUSH_MS = 45, PUSH_GAP_MS = 120, PUSH_SAME = 0.5, PUSH_SHARE = 1.6;
  const SHAKE_KICK_MIN = 500, SHAKE_KICK_MAX = 1300, SHAKE_SHARE = 0.6, SHAKE_GRAVITY_S = 0.25, SHAKE_DENIED = 'logos.shake-denied', SHAKE_ASKED = 'logos.shake-asked';
  let peaks = [], push = null, shookAt = -1e9, grav = null, gravAt = 0, listening = false;
  const store = (w, k, v) => { try { if (v === undefined) return window[w].getItem(k); window[w].setItem(k, v); } catch (err) { /* storage is off */ } return null; };
  const num = (a) => !!a && Number.isFinite(a.x) && Number.isFinite(a.y) && Number.isFinite(a.z);
  // Device axes (x right, y up the screen, in portrait) to the screen's (x right, y down) for the way the screen is turned.
  const onScreen = (x, y) => {
    const ang = (((screen.orientation?.angle ?? window.orientation ?? 0) % 360) + 360) % 360;
    return ang === 90 ? [-y, -x] : ang === 180 ? [-x, y] : ang === 270 ? [y, x] : [x, -y];
  };
  function onMotion(e) {
    const now = performance.now();
    if (gone || !raf || document.hidden || stillMotion() || holding()) { peaks = []; push = null; return; }
    let a;
    if (num(e.acceleration)) { a = [e.acceleration.x, e.acceleration.y, e.acceleration.z]; grav = null; }
    else if (num(e.accelerationIncludingGravity)) {
      const w = e.accelerationIncludingGravity, k = Math.exp(-Math.min((now - gravAt) / 1000, 1) / SHAKE_GRAVITY_S);
      grav = grav ? grav.map((v, i) => k * v + (1 - k) * [w.x, w.y, w.z][i]) : [w.x, w.y, w.z]; gravAt = now;
      a = [w.x - grav[0], w.y - grav[1], w.z - grav[2]];
    } else return;
    const m = Math.hypot(...a), dot = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
    if (m < PUSH_MIN) push = null;
    else if (!push || now - push.last > PUSH_GAP_MS || dot(a, push.a) / (m * push.m) < PUSH_SAME) push = { t: now, last: now, a, m, n: 1, done: false };   // a push begins (or turns round: a rebound)
    else { push.n += 1; push.last = now; if (m > push.m) { push.m = m; push.a = a; } }
    if (push && !push.done && push.n >= 2 && now - push.t >= PUSH_MS) {
      push.done = true;                                                  // once per push, whether or not the limit lets it through
      if (now - shookAt >= SHAKE_EVERY_MS) { shookAt = now; peaks = []; scatter(push.m, push.a.map((v) => -v), PUSH_SHARE); return; }
    }
    if (m < SHAKE_MIN) return;
    peaks = peaks.filter((p) => now - p.t < SHAKE_WINDOW_MS);
    const last = peaks.at(-1), turned = !last || (now - last.t >= SHAKE_PEAK_GAP_MS && dot(a, last.a) / (m * last.m) < SHAKE_TURN);
    if (!turned) { if (m > last.m) { last.m = m; last.a = a; } return; }     // the same push going on, or a bump's rebound
    peaks.push({ t: now, m, a });
    if (peaks.length < 2 || now - shookAt < SHAKE_EVERY_MS) return;
    shookAt = now; scatter(peaks.reduce((s, p) => Math.max(s, p.m), 0), peaks.at(-2).a.map((v) => -v), SHAKE_SHARE);
    peaks = [peaks.at(-1)];
  }
  function scatter(m, a, share) {
    const free = cs.filter((c) => c.ok && !Number.isNaN(c.x) && !c.grab && !c.parked && !(c.fixX && c.fixY) && !isDown(c.el) && !c.el.classList.contains('recording'));
    if (!free.length) return;
    const kick = Math.min(THROW_CAP, SHAKE_KICK_MIN + (SHAKE_KICK_MAX - SHAKE_KICK_MIN) * clamp01((m - SHAKE_MIN) / (SHAKE_FULL - SHAKE_MIN)));
    const [sx, sy] = onScreen(a[0], a[1]), len = Math.hypot(sx, sy, a[2]) || 1, base = Math.random() * 2 * Math.PI;
    free.forEach((c, i) => {
      const ang = base + (2 * Math.PI * i) / free.length;
      let dx = share * sx / len + Math.cos(ang), dy = share * sy / len + Math.sin(ang);
      if (c.fixX) dx = 0; if (c.fixY) dy = 0;
      const d = Math.hypot(dx, dy) || 1;
      c.vx = (dx / d) * kick / gain(); c.vy = (dy / d) * kick / gain(); capSpeed(c);
    });
  }
  const listen = () => { if (listening || gone || typeof DeviceMotionEvent === 'undefined') return; listening = true; window.addEventListener('devicemotion', onMotion); };
  // Where the device must be asked first (iOS), from the release of the first throw, once in a browser session; a refusal is kept and never asked again.
  function askMotion() {
    const ask = window.DeviceMotionEvent?.requestPermission;
    if (typeof ask !== 'function' || gone || store('localStorage', SHAKE_DENIED) || store('sessionStorage', SHAKE_ASKED)) return;
    store('sessionStorage', SHAKE_ASKED, '1');
    const no = () => { store('localStorage', SHAKE_DENIED, '1'); };
    try { Promise.resolve(ask.call(window.DeviceMotionEvent)).then((r) => { if (r !== 'granted') no(); }, no); } catch (err) { no(); }
  }
  listen();                                               // a device that needs leave sends nothing until it is given
  const stopFly = () => {
    gone = true; if (raf) cancelAnimationFrame(raf); raf = 0;
    motionWatch.disconnect(); watch?.disconnect();
    document.removeEventListener('visibilitychange', sync); window.removeEventListener('resize', measure);
    window.removeEventListener('devicemotion', onMotion); listening = false; peaks = [];
  };

  // Smooth moves: each mark glides from where it was to where it now is (FLIP, on `translate`, which
  // leaves the marks' own transform alone).
  const rects = () => Object.fromEntries([...field.querySelectorAll('.agent-mark')].map((el) => [el.dataset.agent, el.getBoundingClientRect()]));
  function glide(before) {
    const still = document.documentElement.dataset.motion === 'still';
    if (still) return;
    for (const el of field.querySelectorAll('.agent-mark')) {
      const was = before[el.dataset.agent]; if (!was) continue;
      const now = el.getBoundingClientRect();
      const dx = was.left - now.left, dy = was.top - now.top;
      if (!dx && !dy) continue;
      el.style.transition = 'none'; el.style.translate = `${dx}px ${dy}px`;
      requestAnimationFrame(() => requestAnimationFrame(() => {
        el.style.transition = 'translate .45s cubic-bezier(.2, .8, .2, 1)'; el.style.translate = '0px 0px';
        el.addEventListener('transitionend', () => { el.style.transition = ''; el.style.translate = ''; }, { once: true });
      }));
    }
  }

  // ── press, release, record, throw ────────────────────────────────────────────────────────────
  // A press released on the mark it began on, without sliding more than SLOP px, is a tap however long it was held. A slide
  // that begins on a circle that can move grabs it (grabStart): it follows the pointer, and on release (letGo) flies off with the
  // pointer's velocity. With Still motion, a tip showing, or for the circle recorded for or a down agent's, a slide does nothing.
  // The mark does not change while the finger rests on it. A second tap on the same mark within DOUBLE ms of the first
  // opens its chat (20 Dec): the first tap acts at once, so the recording it began is thrown away (openChat), and nothing
  // of it is shown until a second tap can no longer come (holdTap).
  let g = null, swallowClick = false, swallowTimer = 0, lastTap = { el: null, t: 0 };
  const SLOP = 10, DOUBLE = 400;
  const tell = (t) => { ask.textContent = t; ask.hidden = !t; };
  function finish() {
    if (!g) return;
    if (g.grab) letGo(g, null);
    window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp); window.removeEventListener('pointercancel', onUp);
    g = null; busy = false;
    if (redrawWanted) { redrawWanted = false; const before = rects(); draw(lastMoods); glide(before); }
  }
  function grabStart(e) {
    const c = cs.find((x) => x.el === g.el);
    if (!c || !c.ok || Number.isNaN(c.x) || !raf || (c.fixX && c.fixY) || stillMotion() || isDown(c.el) || c.el.classList.contains('recording')
      || document.documentElement.classList.contains('tip-still')) return;
    const fr = field.getBoundingClientRect();
    c.grab = true; c.keep = [c.vx, c.vy]; c.hist = []; c.hvx = 0; c.hvy = 0;
    c.dx = c.x - (e.clientX - fr.left); c.dy = c.y - (e.clientY - fr.top);   // the circle keeps the offset it was grabbed at
    c.gx = c.x; c.gy = c.y;
    g.grab = true; g.c = c;
    c.el.classList.add('grabbed');
    bounceReady();
    try { c.el.setPointerCapture(g.id); } catch (err) { /* the window's listeners still hear it */ }
  }
  // Follows the pointer: the circle's goal is the pointer's place plus its offset; the step puts it there, inside the stage.
  function follow(e) {
    const c = g.c, fr = field.getBoundingClientRect(), px = e.clientX - fr.left, py = e.clientY - fr.top;
    c.gx = Math.min(Math.max(px + c.dx, c.loX), c.hiX); c.gy = Math.min(Math.max(py + c.dy, c.loY), c.hiY);
    const t = performance.now();                      // one clock for the pointer's history and the frame loop
    c.hist.push({ t, x: px, y: py });
    while (c.hist.length > 2 && c.hist[0].t < t - 2 * FLICK_WINDOW) c.hist.shift();
  }
  // The circle is let go: thrown with the pointer's velocity (`up` is the release event), or, after a cancel or with next to no
  // velocity, dropped where it is to drift on as before.
  function letGo(was, up) {
    const c = was.c;
    if (!c?.grab) return;
    let [vx, vy] = up ? pointerVelocity(c.hist, performance.now()) : [0, 0];
    const k = gain(), top = THROW_CAP, s = Math.hypot(vx, vy);
    if (s > top) { vx *= top / s; vy *= top / s; }
    c.grab = false; c.hist = null; c.el.classList.remove('grabbed');
    try { c.el.releasePointerCapture(was.id); } catch (err) { /* already let go */ }
    if (s >= FLICK_MIN) { c.vx = vx / k; c.vy = vy / k; } else { [c.vx, c.vy] = c.keep; }
    was.grab = false;
    if (up && s >= FLICK_MIN) askMotion();
  }
  function onMove(e) {
    if (!g || e.pointerId !== g.id) return;
    if (!g.slid && Math.hypot(e.clientX - g.x0, e.clientY - g.y0) > SLOP) { g.slid = true; grabStart(e); }
    if (g.grab) follow(e);
  }
  function onUp(e) {
    if (!g || (e.pointerId !== undefined && e.pointerId !== g.id)) return;
    const was = g;
    const here = e.type === 'pointerup' && !was.slid && document.elementFromPoint(e.clientX, e.clientY)?.closest('.agent-mark') === was.el;
    if (was.grab && e.type === 'pointerup') { follow(e); letGo(was, e); }
    finish();
    // The click a mouse sends after any press is swallowed (a slide ended on the mark is not a tap; a tap already acted).
    swallowClick = true; clearTimeout(swallowTimer); swallowTimer = setTimeout(() => { swallowClick = false; }, 600);
    if (!here) { lastTap = { el: null, t: 0 }; return; }
    const t = performance.now(), twice = lastTap.el === was.el && t - lastTap.t < DOUBLE && !!was.el.dataset.href;
    lastTap = twice ? { el: null, t: 0 } : { el: was.el, t };
    if (twice) openChat(was.el); else speakOrOpen(was.el);
  }
  // A file dropped on one of your agents opens its chat with the file waiting above the message box (9 Dec).
  const dropMark = (e) => { const el = e.target.closest && e.target.closest('.agent-mark'); return el && el.dataset.href ? el : null; };
  const dropLit = (el) => { for (const m of field.querySelectorAll('.agent-mark.drop-here')) if (m !== el) m.classList.remove('drop-here'); if (el) el.classList.add('drop-here'); };
  const isFiles = (e) => !!e.dataTransfer && [...(e.dataTransfer.types || [])].includes('Files');
  field.addEventListener('dragover', (e) => { if (!isFiles(e)) return; const el = dropMark(e); dropLit(el); if (el) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
  field.addEventListener('dragleave', (e) => { if (!field.contains(e.relatedTarget)) dropLit(null); });
  field.addEventListener('drop', (e) => {
    if (!isFiles(e)) return;
    const el = dropMark(e); dropLit(null);
    e.preventDefault();
    if (!el) return;
    const files = filesOf(e);
    if (!files.length) return;
    handFiles(el.dataset.agent, files);
    location.hash = `#/chat/${el.dataset.agent}`;
  });
  field.addEventListener('pointerdown', (e) => {
    const el = e.target.closest('.agent-mark');
    if (!el || g || (e.pointerType === 'mouse' && e.button !== 0)) return;
    swallowClick = false;
    g = { el, id: e.pointerId, x0: e.clientX, y0: e.clientY, slid: false };
    busy = true;                                              // never redraw under a finger
    window.addEventListener('pointermove', onMove); window.addEventListener('pointerup', onUp); window.addEventListener('pointercancel', onUp);
  });
  // The press already acted on release: the click after it does nothing.
  field.addEventListener('click', (e) => { if (swallowClick) { e.preventDefault(); e.stopPropagation(); swallowClick = false; } }, true);
  // A tap on one of your agents speaks to it: the recording strip, then its chat with the voice message sent. With voice
  // off for that agent, or no chat with it yet, a tap opens its chat. Two quick taps (onUp) and Enter always open the chat
  // (the keyboard has the chat's own microphone).
  function speakOrOpen(el) {
    const it = el.dataset.voice === '1' ? all.find((x) => x.a.name === el.dataset.agent) : null;
    if (!it) { if (el.dataset.href) location.hash = el.dataset.href; return; }
    if (!recording() && !leaving) { holdTap(el); recorderFor(it.a).start(); }
  }
  field.addEventListener('click', (e) => { const el = e.target.closest('.agent-mark[data-href]'); if (el) speakOrOpen(el); });
  field.addEventListener('keydown', (e) => { const el = e.target.closest('.agent-mark[data-href]'); if (el && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); location.hash = el.dataset.href; } });
  field.addEventListener('contextmenu', (e) => { if (e.target.closest('.agent-mark')) e.preventDefault(); });
  field.addEventListener('dragstart', (e) => e.preventDefault());

  // Conversations: under the agents, the chats list (rooms-list.js). From 1100 px the column in the app
  // shell (rail.js) is that list, so this page has none of its own; it has one when the column is not there (a narrower
  // window, hidden by the person, no Matrix) and follows the column coming and going.
  await rail.whenReady();
  let list = null;
  const section = h('section', { class: 'chat void', 'aria-label': 'Your agents' },
    h('header', { class: 'page-band void-band' }, h('h1', {}, 'Agents')), ask, field, dock);
  // Below 1100 px the list under the stage is two tabs (Agents, Groups) and shows one list at a time; the stage takes the height
  // that leaves, between a floor and a ceiling (a long list keeps the floor and the page scrolls). It follows the shown list
  // as it slides in: the stage's height is animated in CSS (.void-field) and its circles are kept inside by measure().
  const STAGE = { phone: [0, 520], wide: [196, 460] };
  const fit = () => {
    const tabbed = !!list && list.tabbed();
    section.classList.toggle('tabbed', tabbed);
    if (!tabbed) { field.style.removeProperty('--stage-h'); return; }
    if (list.el.contains(document.activeElement) && document.activeElement.matches('input')) return;    // a phone's keyboard shrinks the screen
    const phone = window.matchMedia('(max-width: 599px)').matches, cs = getComputedStyle(field), lcs = getComputedStyle(list.el);
    const top = phone ? field.offsetTop : field.getBoundingClientRect().top + window.scrollY;      // a phone's page scrolls inside the section
    const view = phone ? section.clientHeight : document.documentElement.clientHeight;
    const below = list.height() + (parseFloat(lcs.marginTop) || 0) + (parseFloat(lcs.marginBottom) || 0) + (parseFloat(cs.marginBottom) || 0);
    const [lo, hi] = STAGE[phone ? 'phone' : 'wide'];
    const h = Math.round(Math.min(hi, Math.max(lo, parseFloat(cs.minHeight) || 0, view - top - below)));
    if (field.style.getPropertyValue('--stage-h') !== `${h}px`) field.style.setProperty('--stage-h', `${h}px`);
    requestAnimationFrame(() => section.classList.add('fit-on'));          // the first fit is not animated
  };
  const fitWatch = typeof ResizeObserver === 'function' ? new ResizeObserver(fit) : null;
  const ownList = () => {
    const want = !rail.shown();
    if (want && !list) { list = roomsList(agents, { pageSize: 8, tabs: true, onDraw: fit }); field.after(list.el); fitWatch?.observe(list.el); }
    if (!want && list) { fitWatch?.disconnect(); list.destroy(); list.el.remove(); list = null; }
    section.classList.toggle('rail-fed', !want);
    fit();
  };
  root.replaceChildren(section);
  ownList();
  window.addEventListener('logos:rail', ownList);
  window.addEventListener('resize', fit);
  const onUnread = () => { for (const el of field.querySelectorAll(':scope > .agent-mark')) unreadOn(el, el.dataset.agent); };
  window.addEventListener('logos:unread', onUnread);
  draw(lastMoods);
  const tick = async () => { findRoomless().catch(() => {}); const m = await moods(agents); if (alive) draw(m); };
  tick().catch(() => {});                // the marks are drawn: their moods follow (the chat may still be starting, 17 Dec)
  const t = setInterval(tick, 8000);
  return () => { alive = false; clearInterval(t); clearTimeout(holdTimer); window.removeEventListener('logos:rail', ownList); window.removeEventListener('resize', fit); fitWatch?.disconnect(); window.removeEventListener('logos:unread', onUnread); stopFly(); if (list) list.destroy(); for (const r of Object.values(recorders)) r.destroy();
    if (g) finish(); };
}



// Groups for the agent switcher (28 Nov: from the household's chat you could switch to an agent but not back):
// it lists the agents first, then your groups. Needs this browser's chat connection; none, no groups.
async function groupRows(agents) {
  try {
    const [{ conversationsOf }, c] = await Promise.all([import('./chat-mx.js'), mx.get()]);
    return c ? conversationsOf(c, agents).filter((r) => r.kind === 'group').sort((x, y) => (y.household ? 1 : 0) - (x.household ? 1 : 0)) : [];
  } catch (e) { return []; }
}
const tick = () => h('span', { class: 'switch-tick', 'aria-hidden': 'true' }, '✓');
function groupItems(rows, here) {
  if (!rows.length) return [];
  return [h('div', { class: 'switch-head', role: 'presentation' }, 'Groups'),
    ...rows.map((r) => h('a', { href: r.link, role: 'option', class: `switch-item${r.link === here ? ' on' : ''}`, 'aria-selected': String(r.link === here), 'data-group': r.link },
      groupAvatar(r.agent), h('span', { class: 'switch-text' }, h('strong', {}, r.name), h('span', { class: 'switch-mood' }, 'Group')),
      r.link === here ? tick() : null))];
}

// The views of an agent, in the pill on the right (21 Nov): it names where you are and opens to the others.
const LABELS = { chat: 'Chat', brain: 'Brain', files: 'Vault', about: 'Routines', activity: 'Activity', settings: 'Settings' };
// Picking another agent keeps you where you are (23 Nov): its chat, brain, routines, activity (S6.6) or settings.
const PLACE = { chat: (n) => `#/chat/${n}`, brain: (n) => `#/brain/${n}`, files: (n) => `#/agents/${n}/vault`, about: (n) => `#/agents?agent=${n}`, activity: (n) => `#/agents/${n}/activity`, settings: (n) => `#/agents/${n}/settings` };

// One header for every agent screen (UI review, recommendation 6, 28 Nov: each screen had its own name switch and
// view pill, and the group's header was another again). As Home Assistant's one top bar: ‹ back to all agents and chats;
// the name with ▾, which lists the agents (with what each is doing), then your groups, the one you are in ticked, with a
// search once there are more than five agents; and on the right the view pill (Chat, Brain, Routines, Settings) where the
// screen has views. The same control in the same place in an agent's chat, its Brain, Routines and Settings, and in a
// group (its picture and who is in it in the name; no views). `tools` are the screen's own buttons, just before the pill.
// In a chat Ctrl+K (⌘K) opens the switcher (23 Nov); arrows and Enter move and pick, Escape closes.
// No logo beside the name (28 Nov); the group keeps its picture.
// `chats` (an agent's chat): { open(), toggle() } for its Chats list. Chat in the view pill is then the one control for it
// (30 Nov: "Chat and Chats should be one button"): from the pill, Chat shows or hides the list; no ≡ beside it.
export function agentBar(agent, active, agents = [], { group = null, tools = [], hotkey = false, chats = null, back = true } = {}) {
  const here = group ? group.link : null;
  const go = PLACE[active] || PLACE.chat;
  const list = h('div', { class: 'switch-list', role: 'listbox', 'aria-label': 'Switch agent or group' });
  const search = agents.length > 5 ? h('input', { type: 'search', class: 'switch-search', placeholder: 'Find an agent…', 'aria-label': 'Find an agent', autocomplete: 'off' }) : null;
  const pop = h('div', { class: `switch-pop agent-bar-pop${group ? ' group-pop' : ''}`, hidden: true },
    search, list, h('a', { href: '#/chat', class: 'switch-all' }, 'All agents and chats'));
  const items = agents.map((a) => {
    const on = !group && a.name === agent.name;
    return h('a', { href: go(a.name), class: `switch-item${on ? ' on' : ''}`, role: 'option', 'aria-selected': String(on), 'data-agent': a.name },
      mark(a, { size: 'tiny', mood: baseMood(a) }), h('span', { class: 'switch-text' }, h('strong', {}, a.display_name), h('span', { class: 'switch-mood' }, MOODS[baseMood(a)])),
      on ? tick() : null);
  });
  list.replaceChildren(...items);
  let groupsShown = false;
  const addGroups = async () => {
    const extra = groupItems(await groupRows(agents), here);
    if (!extra.length || groupsShown) return;
    groupsShown = true; list.append(...extra);
    items.push(...extra.filter((el) => el.matches('a')));
  };
  addGroups();
  const btn = h('button', { type: 'button', class: `switch-btn agent-bar-switch${group ? ' group-switch' : ''}`, 'aria-haspopup': 'listbox', 'aria-expanded': 'false',
    title: hotkey ? 'Switch agent or group (Ctrl+K)' : 'Switch agent or group' },
  group ? groupAvatar(agent) : null,
  group ? h('span', { class: 'group-title' }, group.title, group.who) : h('span', { class: 'mark-name' }, agent.display_name),
  h('span', { class: 'switch-caret', 'aria-hidden': 'true' }, '▾'));
  const shown = () => items.filter((el) => !el.hidden);
  const filter = () => { const q = (search?.value || '').trim().toLowerCase(); for (const el of items) el.hidden = !!q && !el.textContent.toLowerCase().includes(q); };
  // What each agent is doing, fresh each time the list opens.
  const freshen = async () => {
    const m = await moods(agents).catch(() => ({}));
    for (const el of items) {
      if (!el.dataset.agent) continue;
      const md = m[el.dataset.agent] || 'asleep';
      el.querySelector('.switch-mood').textContent = MOODS[md];
      const mk = el.querySelector('.agent-mark'); if (mk) mk.className = mk.className.replace(/mood-\w+/, `mood-${md}`);
    }
  };
  const open = () => {
    if (!groupsShown) addGroups();
    pop.hidden = false; btn.setAttribute('aria-expanded', 'true'); bar.classList.add('open');
    if (search) { search.value = ''; filter(); search.focus(); } else (items.find((el) => el.classList.contains('on')) || items[0])?.focus();
    freshen();
  };
  const close = (refocus) => {
    if (pop.hidden) return;
    pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); bar.classList.remove('open');
    // With the bar hidden by the chats column (13 Dec) the name is not on screen: focus goes back to the message box.
    if (refocus) { if (btn.offsetParent) btn.focus(); else document.getElementById('chat-input')?.focus(); }
  };
  btn.addEventListener('click', () => (pop.hidden ? open() : close(true)));
  search?.addEventListener('input', filter);
  pop.addEventListener('keydown', (e) => {
    const vis = shown(), i = vis.indexOf(document.activeElement);
    if (e.key === 'Escape') { e.preventDefault(); close(true); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); (vis[i + 1] || vis[0])?.focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); (i <= 0 ? (search || vis[vis.length - 1]) : vis[i - 1])?.focus(); }
    else if (e.key === 'Enter' && document.activeElement === search && vis[0]) { e.preventDefault(); vis[0].click(); }
  });
  pop.addEventListener('click', (e) => {
    const a = e.target.closest('a');
    if (!a) return;
    close(false);
  });
  const outside = (e) => { if (!bar.isConnected) { document.removeEventListener('pointerdown', outside, true); return; } if (!who.contains(e.target)) close(false); };
  document.addEventListener('pointerdown', outside, true);
  if (hotkey) {
    const key = (e) => {
      if (!bar.isConnected) { document.removeEventListener('keydown', key); return; }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); pop.hidden ? open() : close(true); }
    };
    document.addEventListener('keydown', key);
  }
  const who = h('span', { class: 'agent-bar-who' }, btn, pop);

  // The view pill.
  const menu = viewPill(agent, active, chats);
  const bar = h('nav', { class: `agent-bar one-bar${group ? ' group-bar' : ''}${hotkey ? ' has-hotkey' : ''}`, 'aria-label': group ? 'Group' : agent.display_name },
    back ? h('a', { href: '#/chat', class: 'agent-back', 'aria-label': 'All agents and chats', title: 'All agents and chats' }, '‹') : null,
    who, ...tools.filter(Boolean), menu);
  bar.viewMenu = menu;                                          // chat-mx.js puts the chat's mute in it (setMute)
  return bar;
}
function wireMute(menu, summary) {
  // The chat's bell lives here (5 Dec): once the chat's room is known, a last item under a thin line mutes this chat or
  // says how it is muted, and opens the same menu the bell did (chat-mute.js). Returns what stops it listening.
  menu.setMute = (roomId) => {
    menu.querySelector('.agent-menu-mute')?.remove();
    if (!roomId) return () => {};
    const words = h('span', { class: 'agent-mute-words' });
    const bell = h('span', { class: 'agent-mute-icon', 'aria-hidden': 'true' });
    const item = h('button', { type: 'button', class: 'agent-tab agent-menu-mute', role: 'menuitem', 'aria-haspopup': 'menu' }, bell, words);
    const draw = () => {
      const m = muteOf(roomId);
      bell.replaceChildren(icon(m ? BELL_OFF : ICONS.bell));
      words.textContent = m ? `${muteWords(m)}: change or unmute` : 'Mute this chat';
    };
    item.addEventListener('click', (e) => { e.preventDefault(); menu.open = false; openMuteMenu(summary, roomId); });
    draw();
    menu.querySelector('.agent-menu-list').append(item);
    const stop = onMuteChange((r) => { if (r === roomId) draw(); });
    const timer = setInterval(draw, 60000);                       // a timed mute that ends while the chat is open
    return () => { stop(); clearInterval(timer); };
  };
}
const DOTS = ['M5 12h.01', 'M12 12h.01', 'M19 12h.01'];
// The view pill on its own (2 Dec: in a conversation other than the main one the header had a ≡ button of its own
// beside the title where the main one has "Chat ▾" at the right end): agentBar's, and a thread's header in chat-mx.js.
export function viewPill(agent, active, chats = null) {
  if (!LABELS[active]) return null;
  const item = (k, href, extra = {}) => h('a', { href, class: `agent-tab${k === active ? ' on' : ''}`, role: 'menuitem',
    'aria-current': k === active ? 'page' : null, ...extra }, LABELS[k]);
  // In the chat itself, Chat shows or hides your Chats list (and says which it will do).
  // In the chat itself the pill is three dots, no word (5 Dec: "Chat ▾" beside the chat's bell, two sizes; the screen is
  // plainly a chat, and its bell went into this menu). In the other views it still names where you are.
  const dots = active === 'chat';
  const summary = h('summary', { class: `agent-tab on${dots ? ' agent-menu-dots' : ''}`, title: dots ? 'Chat menu' : null,
    'aria-label': `${LABELS[active]}: switch to Chat, Brain, Vault, Routines, Activity or Settings` },
  ...(dots ? [icon(DOTS)] : [LABELS[active], h('span', { class: 'agent-menu-caret', 'aria-hidden': 'true' }, '▾')]));
  const hint = h('span', { class: 'agent-tab-hint' });
  const chatItem = active === 'chat' && chats
    ? h('button', { type: 'button', class: 'agent-tab on agent-tab-chats', role: 'menuitem', 'aria-current': 'page', 'aria-controls': 'chat-side' },
      'Chat', hint, h('span', { class: 'agent-tab-caret', 'aria-hidden': 'true' }, '▾'))
    : item('chat', `#/chat/${agent.name}`);
  const syncChats = () => {
    if (!(active === 'chat' && chats)) return;
    const open = !!chats.open();
    chatItem.setAttribute('aria-expanded', String(open));
    chatItem.setAttribute('aria-label', open ? 'Chat: hide your chats' : 'Chat: show your chats');
    hint.textContent = open ? 'Hide chats' : 'Show chats';
  };
  if (active === 'chat' && chats) {
    chatItem.addEventListener('click', () => { menu.open = false; chats.toggle(); summary.focus(); setTimeout(syncChats, 520); syncChats(); });
  }
  syncChats();
  const menu = h('details', { class: 'agent-menu' }, summary,
    h('div', { class: 'agent-menu-list', role: 'menu' },
      chatItem,
      // The Brain in Logos, on a phone too (Brain phase 1, 4 Dec: Obsidian is retired).
      item('brain', `#/brain/${agent.name}`),
      // F47 phase 3: the photos and documents people sent it (files.js), beside its Brain: its Vault (Files until 4 Dec).
      item('files', `#/agents/${agent.name}/vault`),
      item('about', `#/agents?agent=${agent.name}`),
      item('activity', `#/agents/${agent.name}/activity`),
      item('settings', `#/agents/${agent.name}/settings`)));
  menu.addEventListener('click', (e) => { if (e.target.closest('a')) menu.open = false; });
  menu.addEventListener('toggle', syncChats);
  wireMute(menu, summary);
  const shut = (e) => {
    if (!menu.isConnected) { document.removeEventListener('pointerdown', shut, true); return; }
    if (menu.open && !menu.contains(e.target)) menu.open = false;
  };
  document.addEventListener('pointerdown', shut, true);
  return menu;
}
// A group's ⋯ menu (13 Dec): a group has no views, so no pill in its bar; while the chats column shows it the bar is gone and
// the menu sits on the group's row: Members (its panel), its notifications, and Hide chats. `members()` shows or hides the panel.
export function groupPill({ members, chats }) {
  const summary = h('summary', { class: 'agent-tab on agent-menu-dots', title: 'Group menu', 'aria-label': 'Group menu' }, icon(DOTS));
  const hide = chats ? h('button', { type: 'button', class: 'agent-tab agent-tab-chats', role: 'menuitem' }, 'Chat', h('span', { class: 'agent-tab-hint' }, 'Hide chats')) : null;
  const item = h('button', { type: 'button', class: 'agent-tab agent-menu-members', role: 'menuitem' }, icon(ICONS.people), 'Members');
  const menu = h('details', { class: 'agent-menu group-menu' }, summary,
    h('div', { class: 'agent-menu-list', role: 'menu' }, item, ...(hide ? [hide] : [])));
  item.addEventListener('click', () => { menu.open = false; members(); });
  if (hide) hide.addEventListener('click', () => { menu.open = false; chats.toggle(); });
  wireMute(menu, summary);
  const shut = (e) => {
    if (menu.isConnected && menu.open && !menu.contains(e.target)) menu.open = false;      // not on a page until the column shows
  };
  document.addEventListener('pointerdown', shut, true);
  menu.stop = () => document.removeEventListener('pointerdown', shut, true);
  return menu;
}
