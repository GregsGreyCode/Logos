// The floating agents (story M4): each agent you can talk to is its Logos mark, in its colour (ST2),
// drifting in the chat's empty space. A mark shows the agent's state: asleep, thinking (typing, or your
// message waiting for it), waiting on you (a Noticeboard request from it), or off (the AI computer is off,
// or the agent is not running). Click a mark to talk to that agent. In a conversation the marks sit in the
// header: the current one with its name, the others small, one click to switch. On this page a mark is its circle alone:
// its name and state are its aria-label and tooltip, and the state is in the agent's row of the chats list. Motion follows
// Settings: Full, Calm or Still.
import { createRecorder } from './voice.js';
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

// The void: every agent floating, nothing else, until you pick one. Each sits at its own fixed spot and drifts there.
// To speak to an agent, tap its mark (however long the press), then ■ to send.
export async function voidView(root, agents, others = []) {
  let alive = true;
  const field = h('div', { class: 'void-field' });
  // No question or how-to above the agents. The line is there only while it says something: sending, or what went wrong.
  const ask = h('p', { class: 'void-ask', role: 'status', hidden: true });
  // Speaking to an agent: a tap on its mark starts, ■ sends: its words go to its chat as a voice message.
  const dock = h('div', { class: 'void-rec-dock' });
  const recorders = {};
  const sayAsk = (t) => { if (typeof t === 'string') tell(t); else { ask.replaceChildren(t); ask.hidden = false; } };
  const markOf = (name) => field.querySelector(`.agent-mark[data-agent="${name}"]`);
  const recording = () => Object.values(recorders).some((r) => r.recording || r.busy);
  function recorderFor(a) {
    if (recorders[a.name]) return recorders[a.name];
    const r = createRecorder({ agent: a.name, say: sayAsk,
      onWords: (text, meta) => { handOver(a.name, text, meta); location.hash = `#/chat/${a.name}`; },
      onRecording: (on) => {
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
  // Each mark is made once and then updated in place (remade for a new mood, its drift would start again from the
  // beginning). Only a change in which agents there are makes them anew.
  const moodOf = (a, mine, m) => (mine ? (m[a.name] || 'asleep') : (a.running === false ? 'off' : 'asleep'));
  const fill = (el, a, mine, i, m) => {
    const mood = moodOf(a, mine, m);
    el.className = el.className.replace(/\bmood-[\w-]+/, `mood-${mood}`);
    if (mine) {
      el.title = `${a.display_name} · ${MOODS[mood]}`;
      el.setAttribute('aria-label', `${a.display_name}: ${MOODS[mood]}. ${a.voice ? 'Tap to speak to it' : 'Talk to it'}`);
    }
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
  const watch = typeof ResizeObserver === 'function' ? new ResizeObserver(() => sized()) : null;
  const draw = (m) => {
    lastMoods = m;
    if (busy) { redrawWanted = true; return; }               // never redraw under a finger
    const have = [...field.querySelectorAll(':scope > .agent-mark')];
    if (have.length === all.length && have.every((el, i) => el.dataset.agent === all[i].a.name)) {
      all.forEach(({ a, mine }, i) => fill(have[i], a, mine, i, m));
      sized();
      return;
    }
    field.replaceChildren(...all.map(({ a, mine }, i) => {
      // Not a real link: a long press on one made Android offer to copy or save it. A tap
      // speaks to it, or opens the chat with voice off (speakOrOpen below); Enter opens the chat.
      const el = mark(a, { size: 'big', mood: moodOf(a, mine, m), label: false });
      if (mine) { el.dataset.href = `#/chat/${a.name}`; el.setAttribute('role', 'link'); el.tabIndex = 0; }
      if (mine && a.voice) el.dataset.voice = '1';              // a tap speaks to it (no microphone button on the mark)
      if (!mine) {
        el.classList.add('private');
        el.title = `${a.display_name} · private to its owner`;
        el.setAttribute('aria-label', `${a.display_name}: private to its owner`);
        el.querySelector('.mark-top').append(h('span', { class: 'mark-lock', 'aria-hidden': 'true' }, icon(ICONS.lock)));
      }
      el.classList.add(`drift-${i % 3}`);
      fill(el, a, mine, i, m);
      el.draggable = false;
      return el;
    }));
    sized();
    for (const el of field.children) watch?.observe(el);     // and again whenever one changes size: on the page at last, a font arriving, another look
  };

  // Smooth moves: each mark glides from where it was to where it now is (FLIP, on `translate`, which
  // leaves the marks' own transform alone).
  const rects = () => Object.fromEntries([...field.querySelectorAll('.agent-mark')].map((el) => [el.dataset.agent, el.getBoundingClientRect()]));
  function glide(before) {
    const still = document.documentElement.dataset.motion === 'still' || window.matchMedia('(prefers-reduced-motion: reduce)').matches;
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

  // ── press, release, record ───────────────────────────────────────────────────────────────────
  // A press released on the mark it began on, without sliding more than SLOP px, is a tap however long it was held.
  // A slide (a scroll, a swipe) does nothing. The mark does not change while the finger rests on it.
  let g = null, swallowClick = false, swallowTimer = 0;
  const SLOP = 10;
  const tell = (t) => { ask.textContent = t; ask.hidden = !t; };
  function finish() {
    if (!g) return;
    window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp); window.removeEventListener('pointercancel', onUp);
    g = null; busy = false;
    if (redrawWanted) { redrawWanted = false; const before = rects(); draw(lastMoods); glide(before); }
  }
  function onMove(e) {
    if (!g || e.pointerId !== g.id) return;
    if (Math.hypot(e.clientX - g.x0, e.clientY - g.y0) > SLOP) g.slid = true;
  }
  function onUp(e) {
    if (!g || (e.pointerId !== undefined && e.pointerId !== g.id)) return;
    const was = g;
    const here = e.type === 'pointerup' && !was.slid && document.elementFromPoint(e.clientX, e.clientY)?.closest('.agent-mark') === was.el;
    finish();
    // The click a mouse sends after any press is swallowed (a slide ended on the mark is not a tap; a tap already acted).
    swallowClick = true; clearTimeout(swallowTimer); swallowTimer = setTimeout(() => { swallowClick = false; }, 600);
    if (here) speakOrOpen(was.el);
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
  // off for that agent a tap opens its chat. Enter always opens the chat (the keyboard has the chat's own microphone).
  function speakOrOpen(el) {
    const it = el.dataset.voice ? all.find((x) => x.a.name === el.dataset.agent) : null;
    if (!it) { if (el.dataset.href) location.hash = el.dataset.href; return; }
    if (!recording()) recorderFor(it.a).start();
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
  const ownList = () => {
    const want = !rail.shown();
    if (want && !list) { list = roomsList(agents, { pageSize: 8 }); field.after(list.el); }
    if (!want && list) { list.destroy(); list.el.remove(); list = null; }
    section.classList.toggle('rail-fed', !want);
  };
  root.replaceChildren(section);
  ownList();
  window.addEventListener('logos:rail', ownList);
  draw(lastMoods);
  const tick = async () => { const m = await moods(agents); if (alive) draw(m); };
  await tick();
  const t = setInterval(tick, 8000);
  return () => { alive = false; clearInterval(t); window.removeEventListener('logos:rail', ownList); if (list) list.destroy(); for (const r of Object.values(recorders)) r.destroy();
    if (g) finish(); };
}



// Groups for the agent switcher (28 Nov: from Household Group you could switch to an agent but not back):
// it lists the agents first, then your groups. Needs this browser's chat connection; none, no groups.
async function groupRows(agents) {
  try {
    const [{ conversationsOf }, c] = await Promise.all([import('./chat-mx.js'), mx.get()]);
    return c ? conversationsOf(c, agents).filter((r) => r.kind === 'group') : [];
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
