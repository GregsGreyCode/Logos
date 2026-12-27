// Chat screen: pick an agent, talk to it, see what it did, reopen earlier conversations.
import * as rail from './rail.js';
import { wouldLose } from './util.js';
import { h, api, getJSON, when, markdown, working, agentLabel, icon, ICONS, none, emptyState as notice, isAdmin, focusIfKeyboard, messageKey, enterSends, aiNow, testingWords, clockTime, listWhen } from './util.js';
import { getPref, setPref } from './prefs.js';
import { setChatMine, chatMineFor, generalChatMine } from './appearance.js';
import * as mx from './mx.js';
import { matrixChat, panelSwipe } from './chat-mx.js';
import { createPanels } from './panel.js';
import { voidView, MOODS, baseMood } from './agents-void.js';
import { takeAsk, takeDraft, handedTo } from './home.js';
import { peek, keep } from './cache.js';
import { visit, openingSignal } from './chat-open.js';
import { filesWaiting } from './file-drop.js';

const newId = () => Math.random().toString(36).slice(2, 12);

// Per-browser view settings: show the agent's reasoning and tool calls; list scheduled jobs too.
const WHERE = { web: 'web', matrix: 'Matrix', telegram: 'Telegram', scheduled: 'Scheduled job' };
const READ_ONLY_NOTE = {
  matrix: 'This conversation carries on in your chat with the agent.',
  telegram: 'Telegram is no longer used. Start a new chat here.',
  scheduled: 'A scheduled job the agent ran on its own.',
};

// The three-line "list" icon, drawn as SVG (it needs the SVG namespace, not h()).
function listIcon() {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', 'M4 6h16M4 12h16M4 18h10');
  svg.append(path);
  return svg;
}

// A tool's result as a person reads it: tools answer in JSON, often one text field ("content",
// "output") holding a whole file or command output with its newlines escaped. Show that text.
export function readable(result) {
  if (result == null) return '(no result recorded)';
  try {
    const v = JSON.parse(result);
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      const key = ['content', 'output', 'stdout', 'text', 'result'].find((k) => typeof v[k] === 'string');
      if (key) {
        const rest = Object.keys(v).filter((k) => k !== key && v[k] !== null && v[k] !== '' && v[k] !== 0);
        return v[key] + (rest.length ? `\n\n${JSON.stringify(Object.fromEntries(rest.map((k) => [k, v[k]])))}` : '');
      }
      return JSON.stringify(v, null, 2);
    }
  } catch (e) { /* not JSON (or cut short): show as it is */ }
  return result;
}

// One model call's reasoning and tool calls, folded away under a one-line summary.
// title: the closed line's words, instead of what is in it. A call that had a problem (`problem`) is marked.
export function stepsView(steps, title = '') {
  if (!steps || !steps.length) return null;
  const tools = steps.flatMap((s) => s.calls.map((c) => c.name));
  const thought = steps.some((s) => s.reasoning);
  const summary = [thought ? 'Thinking' : null, tools.length ? `${tools.length} tool call${tools.length > 1 ? 's' : ''}: ${[...new Set(tools)].join(', ')}` : null]
    .filter(Boolean).join(' · ');
  return h('details', { class: 'steps' }, h('summary', {}, title || summary),
    steps.map((s) => h('div', { class: 'step' },
      s.reasoning ? h('p', { class: 'reasoning' }, s.reasoning) : null,
      s.calls.map((c) => h('div', { class: `call${c.problem ? ' bad' : ''}` },
        h('div', { class: 'call-name' }, c.name, c.problem ? h('span', { class: 'call-bad' }, c.problem === 'warning' ? 'warning' : 'failed') : null),
        c.args ? h('pre', { class: 'call-args' }, c.args) : null,
        h('pre', { class: 'call-result' }, readable(c.result)))))));
}

// A message whose reply has not been seen yet, kept per agent in this browser. If the
// connection drops or the page is reloaded mid-reply, the agent carries on regardless, and
// this is how the chat knows to wait for the reply and fetch it from the agent's history.
const WAIT_FOR_REPLY_MS = 15 * 60 * 1000;
const pendingKey = (agent) => `logos-pending-${agent}`;
function getPending(agent) {
  try {
    const p = JSON.parse(localStorage.getItem(pendingKey(agent)) || 'null');
    return p && Date.now() - p.at < WAIT_FOR_REPLY_MS ? p : null;
  } catch (e) { return null; }
}
function setPending(agent, value) {
  try {
    if (value) localStorage.setItem(pendingKey(agent), JSON.stringify(value));
    else localStorage.removeItem(pendingKey(agent));
  } catch (e) { /* private window: recovery after a reload is unavailable */ }
}

// True once the history holds the agent's reply to `text`: an assistant message with
// words in it, after the last time the person said `text`, as the newest message.
export function replyArrived(messages, text) {
  let asked = -1;
  messages.forEach((m, i) => { if (m.role === 'user' && (m.text || '').trim() === text) asked = i; });
  if (asked < 0 || asked === messages.length - 1) return false;
  const last = messages[messages.length - 1];
  return last.role === 'assistant' && Boolean((last.text || '').trim());
}

// The agent list as last seen, kept on this device too (cache.js: yours only, gone when you sign out), so a chat opened
// from cold draws at once instead of waiting for the list (17 Dec); a fresh copy replaces it as soon as it comes.
const AGENTS = '/api/v2/agents';
const keptList = () => { const k = peek(AGENTS); return k && k.v && Array.isArray(k.v.agents) && k.v.agents.length ? k.v : null; };
let agentsKept = (keptList() || {}).agents || null, othersKept = (keptList() || {}).others || [];
let agentsFresh = false;                     // asked for in this page (not only the device's copy)
const askAgents = () => getJSON(AGENTS).then((d) => { agentsFresh = true; agentsKept = d.agents; othersKept = d.others || []; keep(AGENTS, d); return d.agents; });
// Home warms these in the background (21 Nov), so the swipe to Agents draws at once: the agent list,
// and this browser's Matrix connection when it has one.
export function warmAgents() {
  if (!agentsFresh) askAgents().catch(() => {});
  if (mx.saved()) mx.get().catch(() => {});
}

export async function chatView(root, [agentArg, chatArg, threadArg], state) {
  let alive = true;
  if (!agentArg || agentArg === 'room') setChatMine(generalChatMine());       // no agent's chat yet: the general look
  // The agent list is kept from the last visit, so switching between chats draws at once; a fresh
  // copy is fetched in the background for next time (21 Nov: switching lagged on a phone).
  const fromDevice = !agentsFresh;
  let agents = agentsKept || (keptList() || {}).agents || null;
  if (!othersKept.length) othersKept = (keptList() || {}).others || [];
  const fresh = askAgents().catch(() => null);
  // Drawn from the device's copy: if the fresh list differs in what the chat is built from (an agent added, renamed,
  // a household's agent), the screen is drawn again from it, unless something typed would be lost.
  if (fromDevice && agents) {
    const VOLATILE = ['running', 'state', 'stopped', 'model_up', 'model_loaded', 'has_backup', 'can_power', 'restarting'];
    const sig = (list) => JSON.stringify((list || []).map((a) => Object.fromEntries(Object.entries(a).filter(([k]) => !VOLATILE.includes(k)).sort())));
    const here = location.hash, was = sig(agents);
    fresh.then((list) => { if (list && sig(list) !== was && location.hash === here && !wouldLose()) window.dispatchEvent(new HashChangeEvent('hashchange')); });
  }
  if (!agents) agents = (await fresh) || [];
  if (!agents.length) {
    root.replaceChildren(h('div', { class: 'empty' }, h('h1', {}, 'No agents yet'),
      h('p', {}, 'No agent is set up for your account yet. Ask the Household Admin to set one up.')));
    return () => {};
  }
  // M4: with this browser connected, Chat opens on the floating agents; pick one to talk to it.
  if (!agentArg && mx.saved() && agents.some((a) => a.matrix_id)) {
    // Everyone's agents float here (21 Nov); those you cannot talk to are dimmed, with a padlock.
    // Only the agents you can talk to (22 Nov): other people's private agents are not shown.
    return voidView(root, agents.filter((a) => a.matrix_id), []);
  }
  // F37: a notification opens #/chat/room/<room id>; find whose chat or which group that room is.
  if (agentArg === 'room' && chatArg) {
    const roomId = decodeURIComponent(chatArg);
    const c = mx.saved() ? await mx.get().catch(() => null) : null;
    const room = c && c.getRoom(roomId);
    const all = [...agents, ...(othersKept || [])].filter((a) => a.matrix_id);
    const inRoom = room ? agents.filter((a) => a.matrix_id && ['join', 'invite'].includes(room.getMember(a.matrix_id)?.membership)) : [];
    const people = room ? room.getMembers().filter((m) => m.membership === 'join' && !all.some((a) => a.matrix_id === m.userId)) : [];
    const to = !inRoom.length ? '#/chat' : people.length > 1
      ? `#/chat/${inRoom[0].name}/group/${encodeURIComponent(roomId)}` : `#/chat/${inRoom[0].name}`;
    // ?event=<id>: the alert's own message, which the chat scrolls to (chat-mx.js, 4 Dec).
    const ev = jumpEvent();
    location.replace(ev && inRoom.length ? `${to}?event=${encodeURIComponent(ev)}` : to);
    return () => {};
  }
  const agent = agents.find((a) => a.name === agentArg) || agents[0];
  let chatId = chatArg || newId();
  let readOnly = false;
  // M2: a connected browser chats in the Matrix room; an old web chat opened from the Archive is
  // read-only (the conversation goes on in the room). Since the switch-over (M5), a browser that is not
  // connected gets only the connect card and the old web chats, read only.
  const connected = !!(agent.matrix_id && mx.saved());
  // M3: #/chat/<agent>/thread/<root event id> is one conversation (a thread); /thread/new starts one.
  const threadId = chatArg === 'thread' ? decodeURIComponent(threadArg || 'new') : null;
  // F36: #/chat/<agent>/group/<room id> is a group room that agent is in (the household's chat).
  const groupId = chatArg === 'group' && threadArg ? decodeURIComponent(threadArg) : null;
  const matrixMode = connected && (!chatArg || !!threadId || !!groupId);
  // An opening with no conversation named (chat-open.js): known from this device, before the chat library has started, whether
  // the chat opens on Main (drawn from its device copy as ever) or on one conversation, gone to now with the address replaced,
  // before anything of Main is drawn. Not known: the chat decides from the live room (chat-mx.js chooseOpening).
  let settled = false;
  if (matrixMode && !chatArg && visit.agent !== agent.name && !jumpEvent() && !handedTo(agent.name) && !filesWaiting(agent.name)) {
    const sig = openingSignal(agent.name);                    // from memory: nothing is waited for
    if (sig.state === 'thread') {
      visit.guess = sig.key;
      location.replace(`#/chat/${agent.name}/thread/${encodeURIComponent(sig.key)}`);
      return () => { alive = false; };
    }
    settled = sig.state === 'main';
  }
  // How your messages look in this chat: this agent's own choice if it has one (Agent settings), else the general one; a
  // group has the general one. Set before anything is drawn, put back on leaving (a chat that follows keeps its own).
  setChatMine(groupId ? generalChatMine() : chatMineFor(agent.name));
  const restoreMine = () => { if (!/^#\/chat(\/|\?|$)/.test(location.hash)) setChatMine(generalChatMine()); };
  // M5 (switch-over): chat with an agent on Matrix happens only in its room. Old web chats stay readable.
  const archived = !!agent.matrix_id && !!chatArg && !threadId && !groupId;
  const connectNote = null;
  if (agent.matrix_id && !connected && !chatArg) {
    const old = h('div', { class: 'convs' });
    // Only there when there are any (as in the chat's panel, 10 Dec): on a fresh install it read as the whole page.
    const oldSection = h('section', { 'aria-label': 'Old web chats', hidden: true }, h('h2', { class: 'label' }, 'Old web chats (read only)'), old);
    root.replaceChildren(h('div', { class: 'page' },
      h('header', {}, h('h1', {}, 'Chat')),
      // 13 Dec: over plain http to another address it can never be done here; say so, in Settings › Chats & devices' words.
      mx.secure()
        ? h('div', { class: 'connect-card' },
          h('h2', {}, 'Connect this browser to chat here'),
          h('p', {}, 'Once on each device.'),
          // Someone with a chat account is led through the set-up's "Chats on this device" page, which brings them back here.
          state.me.matrix_id
            ? h('a', { href: `#/setup/chats?back=${encodeURIComponent(location.hash.split('?')[0])}`, class: 'btn connect-setup' }, 'Connect this device')
            : h('a', { href: '#/settings/matrix', class: 'btn' }, 'Settings › Chats & devices'))
        : h('div', { class: 'chat-insecure' }, notice({ icon: 'lock', heading: mx.NEEDS_HTTPS.replace(/\.$/, ''), text: mx.openHttps(isAdmin()) })),
      oldSection));
    getJSON(`/api/v2/agents/${agent.name}/conversations`).then(({ conversations }) => {
      const since = Date.now() / 1000 - 30 * 86400;
      const list = conversations.filter((x) => x.where === 'web' && (x.last_active || 0) >= since);
      // The day once, as a heading over its chats, not on every row (21 Nov).
      const rows = []; let day = null;
      for (const x of list) {
        const d = when(x.last_active).replace(/\s*\d{1,2}:\d{2}.*$/, '').replace(/,$/, '') || when(x.last_active);
        if (d !== day) { day = d; rows.push(h('h3', { class: 'sub-label' }, d)); }
        rows.push(h('a', { href: `#/chat/${agent.name}/${x.chat_id}`, class: 'conv-link' }, h('span', { class: 'conv-title' }, x.title)));
      }
      old.replaceChildren(...rows);
      oldSection.hidden = !rows.length;
    }).catch(() => {});
    return restoreMine;
  }
  let showThinking = getPref('thinking', false);
  let showJobs = getPref('jobs', false);
  let lastConversations = [];
  let running = null;            // { taskId } while a reply is streaming

  const log = h('div', { class: 'log', role: 'log', 'aria-live': 'polite' });
  const input = h('textarea', { id: 'msg', rows: '1', placeholder: `Message ${agent.display_name}` });
  const send = h('button', { type: 'submit', class: 'btn' }, 'Send');
  const stop = h('button', { type: 'button', class: 'btn quiet', hidden: true }, 'Stop');
  const mic = h('button', { type: 'button', class: 'btn quiet mic', 'aria-pressed': 'false',
    hidden: !agent.voice, title: 'Speak your message' });
  const micNote = h('div', { class: 'mic-note', role: 'status', hidden: true });
  let recording = null;          // { recorder, stream, chunks, timer } while the microphone is on
  const convs = h('div', { class: 'convs' });

  // Shown while the local model server is not answering (the server closed, or that machine off).
  // With a paid fallback the agent still answers while the local model is off.
  const modelStatus = agent.has_backup
    ? h('div', { class: 'model-line', role: 'status', hidden: true }, 'The AI computer is off: a backup model is replying')
    : h('div', { class: 'model-line down', role: 'status', hidden: true },
      'The AI computer is off: no replies until it\'s back on.');
  // The same line says a model test has the model for now (11 Dec: the agents wait until it ends).
  const OFF_WORDS = modelStatus.textContent;
  let isOff = agent.model_up === false, testing = aiNow().testing;
  const paintModel = () => {
    const held = !isOff && !!testing && testing * 1000 > Date.now();
    const words = held ? testingWords(testing) : OFF_WORDS;
    if (modelStatus.textContent !== words) modelStatus.textContent = words;
    modelStatus.hidden = !(isOff || held);
  };
  const modelOff = (off) => { isOff = !!off; paintModel(); };
  modelOff(agent.model_up === false);
  // Kept current by the logo's own check (aiState, every 10 s on screen and on coming back): 1 Dec.
  const onAi = (e) => { if (!alive) { window.removeEventListener('logos-ai', onAi); return; } const up = e.detail && e.detail.up; testing = (e.detail && e.detail.testing) || null; if (up === true || up === false) modelOff(!up); else paintModel(); };
  window.addEventListener('logos-ai', onAi);
  const scroll = () => { log.scrollTop = log.scrollHeight; };
  const bubble = (role, text) => {
    const el = h('div', { class: `msg ${role}` });
    if (role === 'assistant') el.append(...markdown(text)); else el.textContent = text;
    log.append(el);
    return el;
  };
  const chips = (items) => {
    if (!items.length) return null;
    const el = h('div', { class: 'chips' }, items.map((t) => h('span', { class: 'chip' }, t)));
    log.append(el);
    return el;
  };
  // An empty conversation: no words, just the Logos mark breathing slowly, as if the agent is asleep.
  // It fades back when the first message goes, and a small mark fades in beside the agent's reply.
  const emptyState = () => { mark.remove(); log.replaceChildren(h('div', { class: 'empty sleeping' },
    h('img', { class: 'sleep-mark', src: '/static/logo.svg', alt: '' }),
    h('p', { class: 'visually-hidden' }, `Say something to ${agent.display_name}.`))); };

  // The small mark beside the agent's newest reply: it cycles its colours while the agent thinks and
  // settles when the reply is done. One mark, which moves to each new reply.
  const mark = h('img', { class: 'reply-mark', src: '/static/glyph.svg', alt: '' });
  let marked = null;
  function placeMark(el, busy) {
    marked = el || null;
    if (!el) { mark.remove(); return; }
    if (mark.parentElement !== log) { log.append(mark); mark.classList.remove('in'); void mark.offsetWidth; mark.classList.add('in'); }
    mark.classList.toggle('busy', !!busy);
    mark.style.top = `${el.offsetTop + 4}px`;
    mark.style.left = `${el.offsetLeft - 30}px`;
  }
  new ResizeObserver(() => { if (marked && marked.isConnected) placeMark(marked, mark.classList.contains('busy')); }).observe(log);

  let waiting = false;           // true while waiting for a reply the stream did not deliver
  function setBusy(busy) {
    working('chat', busy);
    send.disabled = busy || waiting || readOnly || !agent.running;
    input.disabled = readOnly || !agent.running;
    mic.disabled = readOnly || !agent.running;
    stop.hidden = !busy || waiting;
  }

  // The stream was lost (or the page reloaded) while the agent was still working.
  // Look in the agent's own history until the reply is there, then show the conversation.
  async function waitForReply(text) {
    waiting = true;
    setBusy(true);
    const note = h('div', { class: 'notice' }, `The connection dropped, but ${agent.display_name} is still working. The reply will appear here.`);
    log.append(note);
    scroll();
    const deadline = Date.now() + WAIT_FOR_REPLY_MS;
    let seen = -1, found = false;
    while (alive && Date.now() < deadline && !found) {
      await new Promise((r) => setTimeout(r, 4000));
      if (!alive) return;
      try {
        const conversations = await loadConversations();
        const c = (conversations || []).find((x) => x.chat_id === chatId || x.id === chatId);
        if (!c) continue;
        const { messages } = await getJSON(`/api/v2/agents/${agent.name}/conversations/${encodeURIComponent(c.id)}`);
        // Two looks in a row with the same length: the agent has finished, not paused mid-task.
        if (replyArrived(messages, text) && messages.length === seen) { found = true; await openConversation(conversations); }
        seen = messages.length;
      } catch (e) { /* the connection may still be down; keep trying */ }
    }
    if (!alive) return;
    waiting = false;
    setPending(agent.name, null);
    if (!found) note.textContent = `No reply was found. Check "Earlier conversations" in a moment, or send the message again.`;
    setBusy(false);
    focusIfKeyboard(input);
  }

  async function loadConversations() {
    try {
      const { conversations } = await getJSON(`/api/v2/agents/${agent.name}/conversations`);
      if (!alive) return;
      lastConversations = conversations;
      const shown = conversations.filter((c) => showJobs || c.where !== 'scheduled' || c.id === chatId);
      convs.replaceChildren(...shown.map((c) => h('button', {
        type: 'button', 'aria-current': String(c.chat_id === chatId || c.id === chatId),
        onclick: () => { closeSide(false); location.hash = `#/chat/${agent.name}/${c.chat_id || c.id}`; },
        title: `${c.title} · ${WHERE[c.where] || c.where}`,
      }, h('span', { class: 'conv-title' }, c.title), h('span', { class: 'when' }, listWhen(c.last_active)))));
      if (!shown.length) convs.replaceChildren(none('Nothing yet.'));
      return conversations;
    } catch (e) {
      convs.replaceChildren(h('span', { class: 'when' }, 'Could not load earlier conversations.'));
      return [];
    }
  }

  async function openConversation(conversations) {
    const c = conversations.find((x) => x.chat_id === chatId || x.id === chatId);
    if (!c) { emptyState(); return; }
    readOnly = c.where !== 'web' || archived;
    try {
      const { messages } = await getJSON(`/api/v2/agents/${agent.name}/conversations/${encodeURIComponent(c.id)}`);
      if (!alive) return;
      log.replaceChildren();
      let lastReply = null;
      for (const m of messages) {
        if (showThinking && m.role === 'assistant') { const s = stepsView(m.steps); if (s) log.append(s); }
        if (m.text) { const b = bubble(m.role, m.text); if (m.role === 'assistant') lastReply = b; }
        if (!showThinking) chips(m.tools.map((t) => `Used ${t}`));
      }
      placeMark(lastReply, false);
      if (readOnly) log.append(h('div', { class: 'notice' }, archived && c.where === 'web'
        ? h('span', {}, 'An old web chat, kept for reference. ', h('a', { href: `#/chat/${agent.name}` }, 'Continue in the main conversation'), '.')
        : c.where === 'matrix' ? h('span', {}, `This conversation carries on in your chat with ${agent.display_name}. `,
          h('a', { href: `#/chat/${agent.name}`, class: 'btn small' }, 'Open the chat'))
          : (READ_ONLY_NOTE[c.where] || 'This conversation can only be read here.')));
      scroll();
    } catch (e) {
      log.replaceChildren(h('div', { class: 'msg error' }, 'Could not load this conversation.'));
    }
    setBusy(false);
  }

  // Story D2: a message the model could not take (model server offline) waits here and is sent by
  // itself when the server is back, as the agents do in their Matrix chats. It waits only while this page
  // is open; "Cancel" puts the words back in the box instead.
  // 11 Dec: the same for a model that is there but not free (busy: { reason: 'testing' | 'busy', until }): held for a
  // model test until a set time, or its line too long. Sent when the model is free again.
  const WAIT_WORDS = (busy) => (!busy ? 'The AI computer is off. This message will be sent when it\'s back on (keep this page open). '
    : busy.reason === 'testing' ? `The model is being tested${busy.until ? ` until ${clockTime(busy.until)}` : ''}. This message will be sent when it's done (keep this page open). `
      : 'The model is busy. This message will be sent when it\'s free (keep this page open). ');
  async function sendWhenBack(text, reply, used, busy = null) {
    reply.remove(); used.remove();
    const mine = log.lastElementChild;
    const cancel = h('button', { type: 'button', class: 'btn small' }, 'Cancel');
    const note = h('div', { class: 'msg waiting', role: 'status' },
      h('span', {}, WAIT_WORDS(busy)), cancel);
    log.append(note);
    setBusy(false);
    scroll();
    let cancelled = false;
    cancel.addEventListener('click', () => {
      cancelled = true;
      note.remove();
      if (mine && mine.classList.contains('user')) mine.remove();
      if (!input.value.trim()) { input.value = text; input.dispatchEvent(new Event('input')); }
    });
    while (alive && !cancelled) {
      await new Promise((ok) => setTimeout(ok, 30000));
      if (!alive || cancelled) return;
      const r = await api(`/api/v2/model?agent=${encodeURIComponent(agent.name)}`).catch(() => null);
      const s = r && r.ok ? await r.json().catch(() => ({})) : {};
      if (s.model_up === true && !s.testing_until && !s.busy) {
        note.remove();
        if (mine && mine.classList.contains('user')) mine.remove();
        modelOff(false);
        return sendMessage(text);
      }
    }
  }

  async function sendMessage(text) {
    const sleeping = log.querySelector('.empty.sleeping');
    if (sleeping) {                       // the sleeping mark fades back, then the conversation starts
      sleeping.classList.add('waking');
      await new Promise((ok) => setTimeout(ok, document.documentElement.dataset.motion === 'still' ? 0 : 450));
    }
    if (log.querySelector('.empty')) log.replaceChildren();
    bubble('user', text);
    const reply = h('div', { class: 'msg assistant' }, h('span', { class: 'when' }, 'Thinking…'));
    log.append(reply);
    placeMark(reply, true);
    const used = h('div', { class: 'chips' });
    log.append(used);
    scroll();
    setBusy(true);
    let body = '', failed = null, lost = false, finished = false, unsent = false, busy = null;
    const tools = {};
    setPending(agent.name, { chatId, text, at: Date.now() });
    try {
      const r = await api('/chat', { method: 'POST', body: { agent_id: agent.id, session_id: chatId, message: text } });
      if (!r.ok) {
        const e = await r.json().catch(() => ({}));
        failed = e.message || e.error || `HTTP ${r.status}`;
        throw new Error(failed);
      }
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let buf = '';
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split('\n');
        buf = lines.pop();
        for (const line of lines) {
          if (!line.startsWith('data:')) continue;
          let d;
          try { d = JSON.parse(line.slice(5)); } catch (e) { continue; }
          if (d.type === 'task_started') running = { taskId: d.task_id };
          else if (d.type === 'status' && !body) reply.replaceChildren(h('span', { class: 'when' }, d.content));
          else if (d.type === 'token') { if (!agent.has_backup) modelOff(false); body += d.content; reply.replaceChildren(...markdown(body.replace(/^\s+/, ''))); }
          else if (d.type === 'message') { body = d.content; reply.replaceChildren(...markdown(body)); }
          else if (d.type === 'tool_start') {
            tools[d.call_id] = h('span', { class: 'chip', title: d.preview || '' }, `Using ${d.tool}…`);
            used.append(tools[d.call_id]);
          } else if (d.type === 'tool_end' && tools[d.call_id]) {
            const name = tools[d.call_id].textContent.replace(/^Using /, '').replace(/…$/, '');
            tools[d.call_id].textContent = d.success ? `Used ${name}` : `${name} failed`;
            if (!d.success) tools[d.call_id].classList.add('failed');
          } else if (d.type === 'done') {
            finished = true;
            used.append(h('span', {}, d.stopped ? 'Stopped' : `${d.elapsed_s} s`));
          } else if (d.type === 'error') {
            failed = d.error_title || d.content || 'Something went wrong';
            // Never handed to the agent: give the words back so they need not be typed again.
            if (d.error_type === 'model_off') { unsent = true; modelOff(true); }
            else if (d.error_type === 'model_busy') { unsent = true; busy = { reason: d.reason, until: d.until || null }; }
          }
          scroll();
        }
      }
      // A stream that ends without "done" or an error was cut off on the way here.
      if (!finished && !failed) lost = true;
    } catch (e) {
      if (!failed) lost = true;    // the request or the stream broke; the agent may still be working
    }
    running = null;
    if (lost && !failed) {
      if (!alive) return;
      reply.remove(); used.remove();
      if (location.hash !== `#/chat/${agent.name}/${chatId}`) history.replaceState(null, '', `#/chat/${agent.name}/${chatId}`);
      return waitForReply(text);
    }
    setPending(agent.name, null);
    if (unsent) return sendWhenBack(text, reply, used, busy);
    if (failed) {
      if (!body) reply.remove();
      log.append(h('div', { class: 'msg error' }, failed));
    } else if (!body) {
      reply.replaceChildren(h('span', { class: 'when' }, '(no reply)'));
    }
    running = null;
    if (!alive) return;
    placeMark(reply.isConnected && body ? reply : marked, false);
    setBusy(false);
    focusIfKeyboard(input);
    scroll();
    if (location.hash !== `#/chat/${agent.name}/${chatId}`) history.replaceState(null, '', `#/chat/${agent.name}/${chatId}`);
    const conversations = await loadConversations();
    // With thinking shown, redraw from the agent's history so this reply's steps appear too.
    if (showThinking && !failed && alive && conversations) await openConversation(conversations);
  }

  // Microphone: record, turn the recording into text at the voice service, and put the words
  // in the message box. Nothing is sent to the agent until the person presses Send.
  const MIC = ['M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z', 'M5 11a7 7 0 0 0 14 0', 'M12 18v3'];
  const micLabel = (text) => mic.replaceChildren(h('span', { class: 'mic-dot', 'aria-hidden': 'true' }),
    icon(MIC), h('span', { class: 'mic-label' }, text));
  const say = (text) => { micNote.textContent = text || ''; micNote.hidden = !text; };
  micLabel('Speak');
  function stopRecording() {
    if (!recording) return;
    clearInterval(recording.timer);
    if (recording.recorder.state !== 'inactive') recording.recorder.stop();
  }
  async function toWords(blob) {
    mic.disabled = true;
    micLabel('Working…');
    try {
      const r = await api(`/api/v2/agents/${agent.name}/voice`, { method: 'POST', raw: blob,
        headers: { 'Content-Type': blob.type || 'audio/webm' } });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.message || 'That did not work. Try again.');
      if (!alive) return;
      if (!d.text) say('No words were heard in that recording.');
      else {
        input.value = (input.value.trim() ? input.value.trimEnd() + ' ' : '') + d.text;
        input.dispatchEvent(new Event('input'));
        say('');
      }
    } catch (e) {
      say(e.message);
    }
    if (!alive) return;
    micLabel('Speak');
    setBusy(Boolean(running));
    focusIfKeyboard(input);
  }
  mic.addEventListener('click', async () => {
    if (recording) return stopRecording();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      return say(window.isSecureContext ? 'This browser cannot record audio.'
        : 'The microphone only works on the https address of this dashboard.');
    }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) {
      return say('The microphone is blocked. Allow it for this site in the browser, then try again.');
    }
    const recorder = new MediaRecorder(stream);
    const chunks = [];
    const started = Date.now();
    recorder.addEventListener('dataavailable', (e) => { if (e.data.size) chunks.push(e.data); });
    recorder.addEventListener('stop', () => {
      stream.getTracks().forEach((t) => t.stop());
      recording = null;
      mic.setAttribute('aria-pressed', 'false');
      if (alive && chunks.length) toWords(new Blob(chunks, { type: recorder.mimeType || 'audio/webm' }));
      else micLabel('Speak');
    });
    recorder.start();
    mic.setAttribute('aria-pressed', 'true');
    say('');
    const tick = () => {
      const s = Math.floor((Date.now() - started) / 1000);
      micLabel(`Stop ${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`);
      if (s >= 300) stopRecording();          // five minutes is plenty for one message
    };
    tick();
    recording = { recorder, stream, chunks, timer: setInterval(tick, 500) };
  });

  const form = h('form', { class: 'composer', onsubmit: (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || running || send.disabled) return;
    input.value = '';
    input.style.height = 'auto';
    sendMessage(text);
  } }, h('label', { for: 'msg', class: 'sr' }, 'Message'), input, mic, stop, send);
  input.addEventListener('keydown', (e) => { messageKey(e, () => form.requestSubmit()); });
  if (!enterSends()) input.setAttribute('enterkeyhint', 'enter');
  input.addEventListener('input', () => { input.style.height = 'auto'; input.style.height = `${Math.min(input.scrollHeight, 200)}px`; });
  stop.addEventListener('click', () => {
    if (running && running.taskId) api(`/chat/${encodeURIComponent(running.taskId)}/cancel`, { method: 'POST' }).catch(() => {});
  });

  const tabs = agents.length > 1 ? h('div', { class: 'tabs', role: 'tablist', 'aria-label': 'Agent' },
    agents.map((a) => h('button', { type: 'button', role: 'tab', 'aria-selected': String(a.name === agent.name),
      onclick: () => { location.hash = `#/chat/${a.name}`; } }, h('span', { class: `dot ${a.name}`, 'aria-hidden': 'true' }),
      ...agentLabel(a.display_name)))) : null;

  // Phone: earlier conversations and the view switches open as a panel from the bottom.
  const side = h('aside', { class: 'side', id: 'chat-side', 'aria-label': 'Chats' });
  // Desktop: the conversations panel starts open; a small button tucks it away and a tab on the right
  // edge brings it back. Remembered on this device. (On a phone it is the Conversations panel instead.)
  // A labelled button in the header (23 Nov: the thin tab at the screen's edge went unnoticed).
  // Chats toggles the panel and stays where it is, lit while the panel is open (23 Nov: it vanished
  // when the panel opened).
  // A group's panel is its members, not the chats (13 Dec: the list icon read as the missing chats list): a people icon and its name.
  const reopen = h('button', { type: 'button', class: `btn quiet small side-reopen${groupId ? ' members-btn' : ''}`,
    title: groupId ? 'Members' : 'Show or hide your chats', 'aria-label': groupId ? 'Members' : 'Show or hide your chats',
    'aria-controls': 'chat-side', 'aria-pressed': 'true', onclick: () => tuck(!side.classList.contains('tucked')) },
  ...(groupId ? [icon(ICONS.people), h('span', { class: 'members-word' }, 'Members')] : [listIcon()]));   // "Chats", not Conversations (23 Nov)
  // It shows for a moment when Chat opens, then slides away to its tab, so you know where it is.
  // Reopen it and it stays (remembered) until you hide it again.
  const wide = () => window.matchMedia('(min-width: 600px)').matches;
  const still = () => document.documentElement.dataset.anim === 'off';
  // From 1100 px the chats list is the column in the app shell (rail.js); this panel is then not on screen. Where there is no
  // column (narrower, hidden by the person, tucked for a side panel) it is the slide panel as it always was (13 Dec).
  if (!groupId) side.classList.add('chats-side');
  function slideAway(focusTab) {
    if (side.classList.contains('tucked')) return;
    const done = () => { side.classList.remove('sliding'); side.style.marginRight = ''; side.classList.add('tucked');
      reopen.classList.add('shown'); reopen.setAttribute('aria-pressed', 'false'); if (focusTab) reopen.focus(); };
    if (!wide() || still() || rail.shown()) return done();
    side.style.marginRight = `-${side.offsetWidth}px`;
    side.classList.add('sliding');
    setTimeout(done, 480);
  }
  const untuck = () => { side.classList.remove('tucked'); reopen.classList.remove('shown'); reopen.setAttribute('aria-pressed', 'true'); };
  // Between a phone and a computer the list lies over the chat: opened there it is for now, not a choice to keep it open.
  const mid = () => wide() && !window.matchMedia('(min-width: 1100px)').matches;
  const tuck = (hide) => {
    if (!mid()) setPref('panel', hide ? 'slide' : 'open');
    if (hide) return slideAway(true);
    untuck();
  };
  if (getPref('panel', 'slide') !== 'open') setTimeout(() => { if (alive && side.isConnected && !side.contains(document.activeElement)) slideAway(false); }, 1200);
  const sideScrim = h('div', { class: 'chat-scrim', hidden: true });
  const convBtn = h('button', { type: 'button', class: 'conv-btn', 'aria-label': 'Chats and view settings',
    'aria-controls': 'chat-side', 'aria-expanded': 'false' }, listIcon());
  const closeSide = (refocus = true) => {
    if (!side.classList.contains('open')) return;
    side.classList.remove('open'); sideScrim.hidden = true;
    convBtn.setAttribute('aria-expanded', 'false');
    if (refocus) convBtn.focus();
  };
  convBtn.addEventListener('click', () => {
    if (side.classList.contains('open')) return closeSide();
    side.classList.add('open'); sideScrim.hidden = false;
    convBtn.setAttribute('aria-expanded', 'true');
    const first = side.querySelector('button'); if (first) first.focus();
  });
  sideScrim.addEventListener('click', () => closeSide());
  const onKey = (e) => { if (e.key === 'Escape') closeSide(); };
  // The Chats list for the view pill's Chat (agents-void.js agentBar): tucked or not on a desktop, the panel on a phone.
  // From 1100 px with the chats column (rail.js) the pill shows or hides that column (13 Dec).
  // Tucked for a side panel it is the chat's own panel again (the pill shows or hides that).
  const railOn = () => window.matchMedia('(min-width: 1100px)').matches && document.documentElement.classList.contains('rail-on') && !document.documentElement.classList.contains('panel-tuck');
  const chatsList = {
    open: () => (railOn() ? !document.documentElement.classList.contains('rail-hidden') : wide() ? !side.classList.contains('tucked') : side.classList.contains('open')),
    toggle: () => { if (railOn()) rail.setHidden(!document.documentElement.classList.contains('rail-hidden')); else if (wide()) tuck(!side.classList.contains('tucked')); else convBtn.click(); },
  };
  document.addEventListener('keydown', onKey);
  // There a tap beside the list puts it away too (unless it is set to stay open).
  const beside = (e) => {
    if (mid() && !side.classList.contains('tucked') && getPref('panel', 'slide') !== 'open' && !side.contains(e.target) && !e.target.closest('.chat-head')) slideAway(false);
  };

  const thinkingBox = h('input', { type: 'checkbox', id: 'show-thinking', checked: showThinking,
    onchange: async () => {
      showThinking = thinkingBox.checked;
      setPref('thinking', showThinking);
      if (lastConversations.some((x) => x.chat_id === chatId || x.id === chatId)) await openConversation(lastConversations);
    } });
  const jobsBox = h('input', { type: 'checkbox', id: 'show-jobs', checked: showJobs ? '' : null,
    onchange: () => { showJobs = jobsBox.checked; setPref('jobs', showJobs); loadConversations(); } });
  // P5: on a desktop these live in a small View menu in the header (the panel keeps them on a phone).
  const mirror = (box, label) => {
    const m = h('input', { type: 'checkbox', checked: box.checked ? '' : null,
      onchange: () => { box.checked = m.checked; box.dispatchEvent(new Event('change')); } });
    box.addEventListener('change', () => { m.checked = box.checked; });
    return h('label', { class: 'view-item' }, m, label);
  };
  const panelPick = (value, label) => h('label', { class: 'view-item' },
    h('input', { type: 'radio', name: 'panel-mode', checked: getPref('panel', 'slide') === value ? '' : null, onchange: () => {
      setPref('panel', value);
      if (value === 'open' && side.classList.contains('tucked')) { side.classList.remove('tucked'); reopen.classList.remove('shown'); }
    } }), label);
  const viewMenu = h('details', { class: 'view-menu wide-only' },
    h('summary', { class: 'btn quiet small' }, 'View'),
    h('div', { class: 'view-pop', role: 'group', 'aria-label': 'View options' },
      mirror(thinkingBox, 'Show thinking'), mirror(jobsBox, 'Show scheduled jobs'),
      h('p', { class: 'label' }, 'Chats panel'),
      panelPick('slide', 'Slides away'), panelPick('open', 'Stays open')));
  document.addEventListener('click', (e) => { if (viewMenu.open && !viewMenu.contains(e.target)) viewMenu.open = false; });

  // M2: with this browser connected as your Matrix device, chat is your Element room itself.
  if (matrixMode) {
    // No View menu (23 Nov: it made no sense here): whether the panel stays open is in Settings › Appearance,
    // and Chats in the header shows or hides it.
    const sideTop = h('div', { class: 'side-top' });
    const bits = { side, sideScrim, reopen, convBtn, sideTop, viewMenu: null, others: othersKept || [], chats: chatsList, settled };
    const done = await mountChat(root, agent, agents, state, bits, threadId, groupId);
    document.addEventListener('pointerdown', beside);
    const unswipe = panelSwipe(root, { can: () => !railOn(), isOpen: chatsList.open, open: chatsList.toggle, close: chatsList.toggle });
    return () => { alive = false; document.removeEventListener('pointerdown', beside); unswipe(); restoreMine(); done(); document.removeEventListener('keydown', onKey); };
  }

  root.replaceChildren(
    h('section', { class: 'chat', 'aria-label': 'Conversation' },
      h('header', { class: 'chat-head' },
        h('h1', { class: tabs ? null : 'agent-solo' }, agent.display_name), tabs,
        h('span', { class: `status running ${agent.running ? 'up' : ''}` }, MOODS[baseMood(agent)] || (agent.running ? MOODS.asleep : MOODS.off)),   // the Agents screen's words
        agent.shared ? h('span', { class: 'status scope' }, 'Shared with the household') : null,
        reopen, viewMenu, convBtn),
      connectNote, modelStatus, log, micNote, form),
    side, sideScrim);
  side.append(
    h('div', { class: 'side-top' }, h('button', { type: 'button', class: 'side-hide', 'aria-label': 'Hide conversations',
      title: 'Hide conversations', 'aria-controls': 'chat-side', onclick: () => tuck(true) }, icon(['M9 6l6 6-6 6']))),
    h('button', { type: 'button', class: 'btn', onclick: () => { closeSide(false); location.hash = `#/chat/${agent.name}/${newId()}`; } }, 'New chat'),
    h('label', { class: 'toggle phone-toggle', for: 'show-thinking',
      title: "Show the agent's reasoning and each tool it used, with what went in and what came back" }, thinkingBox, ' Show thinking'),
    h('label', { class: 'toggle phone-toggle', for: 'show-jobs' }, jobsBox, ' Show scheduled jobs'),
    h('h2', { class: 'label' }, 'Earlier chats'), convs);

  emptyState();
  if (!agent.running) log.replaceChildren(h('div', { class: 'notice' }, `${agent.display_name} is not running right now, so it can't answer. `,
    agent.restarting ? 'It is restarting: give it a minute or so.'
      : agent.can_power ? h('a', { href: `#/agents/${encodeURIComponent(agent.name)}/settings` }, 'Start it again') : 'The Household Admin can start it again.'));
  setBusy(false);
  const conversations = await loadConversations();
  if (chatArg && conversations) await openConversation(conversations);
  // A question asked on Home: send it now, in this new conversation.
  const asked = !chatArg || !conversations.some((x) => x.chat_id === chatId) ? takeAsk(agent.name) : null;
  const drafted = takeDraft(agent.name);
  if (drafted) { input.value = drafted; input.focus(); }
  if (asked && agent.running) { sendMessage(asked); return () => { alive = false; stopRecording(); working('chat', false); document.removeEventListener('keydown', onKey); }; }
  // A reply was still on its way when this page was last open: show the message and wait for it.
  const pending = getPending(agent.name);
  if (pending && pending.chatId === chatId && !readOnly) {
    const asked = [...log.querySelectorAll('.msg.user')].some((el) => el.textContent.trim() === pending.text);
    const answered = asked && log.lastElementChild && log.lastElementChild.classList.contains('assistant');
    if (answered) setPending(agent.name, null);
    else {
      if (!asked) { if (log.querySelector('.empty')) log.replaceChildren(); bubble('user', pending.text); }
      waitForReply(pending.text);
    }
  }
  focusIfKeyboard(input);
  return () => { alive = false; restoreMine(); stopRecording(); working('chat', false); document.removeEventListener('keydown', onKey); };
}

// The message a notification opens the chat at: #/chat/…?event=<Matrix event id> (an id, never its words).
export function jumpEvent() {
  const v = new URLSearchParams(location.hash.split('?')[1] || '').get('event');
  return v && /^\$\S{1,254}$/.test(v) ? v : null;
}

// One chat, with the side panel's place (panel.js) beside it. (A second chat beside the first, from 1800 px, was taken out
// on 13 Dec: the chats column is the way to another chat; app.js drops a stale ?beside= from the address.)
async function mountChat(root, agent, agents, state, bits, threadId, groupId) {
  const panels = createPanels({ root });
  bits.panels = panels;
  const done = await matrixChat(root, agent, agents, state, bits, threadId, groupId);
  return () => { done(); panels.destroy(); };
}
