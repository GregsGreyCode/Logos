// Settings (ST1): one screen for everything you set for yourself. Sections on the left (a row of
// tabs on a phone): Appearance, Your account, Chat, Matrix device, and Updates for whoever
// manages Logos. Each section is its own address (#/settings/devices…), so it can be linked to.
import { h, api, getJSON, when, loading, revealable, ask, icon, ICONS, emptyState, subpage, sheet, formSheet, adminName, isAdmin } from './util.js';
import { moods, MOODS } from './agents-void.js';
import * as mx from './mx.js';
import { lookControls, SWATCHES, setMine, myColours, setAgentColour, agentColour, setMotion, setAnimations, LOOKS, current as currentLook } from './appearance.js';
import { getPref, setPref } from './prefs.js';
import { phoneMode, setPhoneMode, phoneTabs, setPhoneTabs, DEFAULT_TABS, MAX_TABS, TAB_SCREENS } from './phone-layout.js';
import { reset as resetTips } from './tips.js';
import { updatesView } from './updates.js';
import * as push from './push.js';
import { createRecorder } from './voice.js';
import { voiceLearn } from './voice-learn.js';
import { householdWordsPage, householdWordsSummary } from './household-words.js';
import { quickCommandsPage, quickCommandsSummary } from './quick-commands.js';
import { speakerButtonGroup } from './speaker-button.js';
import { householdsPage, householdsSummary } from './households.js';
import { skillsPage, skillsSummary, skillTitle } from './skills.js';
import { energyPage, energySummary } from './energy.js';
import { whatsNewPage, showSwitch as whatsNewSwitch } from './whats-new.js';
import * as notices from './notices.js';
import { setRow, intro, sidePanel, toggle, choice, group, actionRow, button, openRow, valueButton, blocks, block, slot } from './setting.js';
import { entries as searchEntries, search as searchRows, open as openFound, reveal } from './settings-search.js';

// F45 (Greg, 23 Nov: "more inspired by Element X's settings"): a list, not a row of tabs. Grouped,
// each row with its icon and what it is set to now; on a phone a row opens its page (with a back
// arrow), on a wider screen the list stays on the left beside the page.
// One name each (28 Nov): the row's name is its page's title.
const SECTIONS = [
  { id: 'appearance', name: 'Look', icon: 'palette', group: 'You' },
  { id: 'home', name: 'Home', icon: 'home', group: 'You' },               // the phone's layout (28 Nov)
  { id: 'notifications', name: 'Notifications', icon: 'bell', group: 'You' },     // phone alerts and muting by kind (30 Nov)
  { id: 'email', name: 'Email', icon: 'mail', group: 'You' },
  { id: 'calendar', name: 'Calendar', icon: 'calendar', group: 'You' },     // F52: the energy budget
  { id: 'speaker', name: 'Speaker', icon: 'speaker', group: 'You' },
  { id: 'voice', name: 'Your voice', icon: 'mic', group: 'You' },
  { id: 'words', name: 'Household words', icon: 'chat', group: 'You' },     // names speech-to-text gets wrong (28 Nov)
  { id: 'quick', name: 'Quick commands', icon: 'bulb', group: 'You' },     // lights at once, with undo (1 Dec)
  { id: 'tips', name: 'Tips', icon: 'bulb', group: 'You' },
  { id: 'matrix', name: 'Chats & devices', icon: 'shield', group: 'This device' },
  { id: 'updates', name: 'Updates', icon: 'update', group: 'Logos', admin: true },
  { id: 'households', name: 'Households', icon: 'people', group: 'Logos', admin: true },   // F50: who is in which household
  { id: 'metrics', name: 'Metrics', icon: 'chart', group: 'Logos', admin: true },
  { id: 'whatsnew', name: "What's new", icon: 'update', group: 'Logos' },     // what changed in Logos, for everyone (1 Dec)
  { id: 'account', name: 'Your account', icon: 'user', group: null },
  // In the Agents group (drawn once the agents are known), and linked from People.
  { id: 'sites', name: 'Sites', icon: 'globe', group: null },
  { id: 'skills', name: 'Skills', icon: 'doc', group: null },          // what the agents taught themselves; the shared library (30 Nov)
];
// Screens of their own, listed here too so a phone reaches them from Settings (admin only).
const ELSEWHERE = [
  { href: '#/people', name: 'People', icon: 'people' },
  { href: '#/models', name: 'Models', icon: 'chip' },
  { href: '#/advisor', name: 'Claude Advisor', icon: 'advisor' },
];
const WIDE = '(min-width: 820px)';

const heading = (text) => h('h2', { class: 'label' }, text);

const savedNote = () => h('p', { class: 'when appearance-note', role: 'status' });
const say = async (note, p) => { note.textContent = (await p) ? 'Saved: it follows you to your other devices.' : 'Used here, but could not be saved just now.'; };

// One colour, as a row (Greg, 3 Dec: rows of one shape): its name, one short line, and the colour now with ›, opening
// a sheet of six tested swatches, any colour, and (for your own colours) back to the look's.
function colourRow(name, help, list, value, onPick, resettable, usual = 'var(--accent)') {
  let now = value || '';
  const dot = h('span', { class: 'st-colour-dot', 'aria-hidden': 'true' });
  const words = (v) => (v ? 'Custom' : (resettable ? 'Look’s own' : 'Usual'));
  const btn = valueButton({ value: words(now), label: name, cls: 'st-colour-pick', onOpen: () => {
    let close = null;
    const choose = (c) => { now = c; paintBtn(); onPick(c); if (close) close(); };
    const swatches = h('div', { class: 'swatches st-picker', role: 'radiogroup', 'aria-label': name },
      ...list.map((c) => h('button', { type: 'button', class: 'swatch-btn', role: 'radio', 'aria-checked': String(c === now),
        'aria-label': c, title: c, style: `background:${c}`, onclick: () => choose(c) })),
      h('label', { class: 'swatch-pick', title: 'Any colour' }, h('span', { class: 'btn-words' }, 'Any colour'),
        h('input', { type: 'color', value: now || list[0], 'aria-label': `${name}: any colour`, onchange: (e) => choose(e.target.value) })),
      ...(resettable && now ? [h('button', { type: 'button', class: 'swatch-reset', onclick: () => choose('') }, 'The look’s own')] : []));
    close = sheet({ title: name, body: [h('p', { class: 'when' }, help), swatches] });
  } });
  const paintBtn = () => { btn.setValue(words(now)); dot.style.background = now || usual; };
  btn.prepend(dot);
  paintBtn();
  return setRow({ title: name, short: help, control: btn, cls: 'colour-row' });
}

function appearance() {
  const { looksBox, modeBox, note } = lookControls();
  const cNote = savedNote(), mNote = savedNote();
  const mine = myColours();
  const pickMine = (key) => (c) => { setMine({ [key]: c }); say(cNote, setPref(key, c)); };
  const agentsList = loading('rows', 2);
  // Agent colours: the same for everyone. You set those you may use (your own, the household's).
  getJSON('/api/v2/agents').then((d) => {
    // Agents you cannot recolour: one row, their dots, set by their owners.
    const others = d.others || [];
    const fixed = others.length ? [setRow({ title: 'Other agents', short: 'Set by their owners', cls: 'colour-row',
      control: h('span', { class: 'fixed-list' }, others.map((a) => h('span', { class: 'fixed-agent', title: a.display_name },
        agentColour(a.name) ? h('span', { class: 'swatch-fixed', style: `background:${agentColour(a.name)}` })
          : h('span', { class: `dot ${a.name}`, style: 'width:20px;height:20px' })))) })] : [];
    agentsList.replaceWith(...(d.agents || []).map((a) => colourRow(a.display_name,
      a.shared ? 'Shared: either of you can change it' : 'Everyone sees this colour', SWATCHES.agent, agentColour(a.name),
      (c) => { setAgentColour(a.name, c); say(cNote, api(`/api/v2/agents/${a.name}/colour`, { method: 'PUT', body: { colour: c } }).then((r) => r.ok)); },
      false, `var(--agent-${a.name}, var(--${a.name}, var(--accent)))`)), ...fixed);
  }).catch(() => agentsList.replaceWith(setRow({ title: 'Agent colours', short: 'They could not be listed just now.' })));
  const motion = getPref('motion', 'calm'), names = getPref('names', 'always');
  const pickMotion = (v) => { setMotion(v, null); say(mNote, setPref('motion', v)); };
  const pickNames = (v) => { setMotion(null, v); say(mNote, setPref('names', v)); };
  const anim = getPref('animations', 'on');
  const pickAnim = (v) => { setAnimations(v); say(mNote, setPref('animations', v)); };
  const MOTION_SAYS = { full: 'The agents wander around the Agents screen, breathe, and cycle their colour while they think.',
    calm: 'The agents drift slowly and breathe gently.', still: 'The agents stay where they are and do not move.' };
  const ANIM_SAYS = { on: 'Screens slide in when you swipe, content fades in, and loading shows soft placeholders.',
    off: 'Screens change at once, with nothing sliding, fading or shimmering.' };
  looksBox.classList.add('st-picker');
  modeBox.classList.add('st-list');
  return [
    // The looks stay pictures to choose from (Greg, 3 Dec: "genuinely visual"), under the same heading as every group.
    h('section', { class: 'st-group look-group', 'aria-label': 'Look' }, h('h2', { class: 'st-h' }, 'Look'), looksBox, modeBox, note),
    group('Colours', { cls: 'colours-group', after: cNote },
      colourRow('Primary and glow', 'Buttons, links, the glow', SWATCHES.primary, mine.primary, pickMine('primary'), true),
      colourRow('Attention', 'Anything waiting on you, and its badge', SWATCHES.attention, mine.attention, pickMine('attention'), true),
      agentsList),
    // Two separate choices (Greg, 22 Nov): how much the agents move, and whether the screens animate.
    group('Movement', { after: mNote },
      setRow({ title: 'Agent movement', short: 'How much the agents move on the Agents screen.', more: optionWords(MOTION_SAYS),
        control: choice({ name: 'motion', label: 'Agent movement', value: motion, onPick: pickMotion,
          options: [{ value: 'full', label: 'Full', short: 'Wander, breathe and change colour' }, { value: 'calm', label: 'Calm', short: 'Drift slowly and breathe' },
            { value: 'still', label: 'Still', short: 'Stay where they are' }] }) }),
      setRow({ title: 'Animations', short: 'Screens slide and fade as they change.', more: optionWords(ANIM_SAYS), labelFor: 'set-anim',
        control: toggle({ id: 'set-anim', label: 'Animations', checked: anim !== 'off', onChange: (on) => pickAnim(on ? 'on' : 'off') }) }),
      setRow({ title: 'Agent names on their marks', short: 'Under each agent on the Agents screen.', cls: 'wide-only',
        more: optionWords({ 'on hover': 'Shown when you point at a mark (always shown on a phone).', always: 'Each mark has its name and mood under it.' }),
        control: choice({ name: 'names', label: 'Agent names', value: names, onPick: pickNames,
          options: [{ value: 'hover', label: 'On hover', short: 'When you point at a mark' }, { value: 'always', label: 'Always', short: 'Name and mood under each mark' }] }) })),
  ];
}
// "Full: …", "Calm: …": what each choice of a row does, for its "more".
const optionWords = (says) => Object.entries(says).map(([k, t]) => h('p', {}, h('strong', {}, `${k.charAt(0).toUpperCase()}${k.slice(1)}: `), t));

// Home on a phone (Greg, 28 Nov): the desktop's layout, or one of its own. The same switch as in Home's Edit (phone-layout.js).
const HOME_SAYS = { same: 'Same on phone', own: 'Phone: its own' };
function homePage(admin) {
  const note = savedNote();
  const pickLayout = (value) => {
    say(note, setPhoneMode(value));
    const row = document.querySelector('.set-row[href="#/settings/home"] .set-value');      // the list beside, on a desktop
    if (row) row.textContent = HOME_SAYS[value];
  };
  return [group('Your phone', { label: 'Phone layout', after: note },
    setRow({ title: 'Phone layout', short: 'Which widgets Home shows on your phone.',
      more: optionWords({ 'same as desktop': "The phone shows the desktop's widgets, at the same sizes, in its order (down, then across).",
        'its own': 'The phone keeps its own widgets, order and sizes. Change them with Edit on Home, on the phone. The desktop stays as it is.' }),
      control: choice({ name: 'phone_layout', label: 'Phone layout', value: phoneMode(), onPick: pickLayout,
        options: [{ value: 'same', label: 'Same as desktop', short: "The desktop's widgets, in its order" }, { value: 'own', label: 'Its own', short: 'Set with Edit on Home, on the phone' }] }) }),
    bottomBar(admin))];
}

// F51 (Greg, 29-30 Nov): choose your phone's bottom bar. Tick the screens, move them up or down; Home is always first,
// then up to four more, then your initial. A screen off the bar is in the account panel (your initial). Kept with your login.
// One row (3 Dec): the screens on the bar now, opening a sheet with the list to tick and order.
function bottomBar(admin) {
  const note = savedNote();
  const list = h('ol', { class: 'tab-picks', 'aria-label': 'Bottom bar' });
  const screens = Object.keys(TAB_SCREENS).filter((s) => admin || !TAB_SCREENS[s].admin);
  const now = () => phoneTabs(admin).map((t) => TAB_SCREENS[t].name).join(', ');
  let btn = null;
  const draw = () => {
    const tabs = phoneTabs(admin);
    const full = tabs.length >= MAX_TABS;
    const change = (next) => { say(note, setPhoneTabs(next)); draw(); };
    const move = (i, by) => { const l = [...tabs]; const [x] = l.splice(i, 1); l.splice(i + by, 0, x); change(l); };
    const row = (id) => {
      const i = tabs.indexOf(id), on = i >= 0, { name, icon: ic } = TAB_SCREENS[id];
      // Home stays; the last screen beside it stays (a bar of one is no bar); a full bar takes nothing more.
      const fixed = id === 'home' || (on && tabs.length <= 2) || (!on && full);
      return h('li', { class: `tab-pick${on ? ' on' : ''}` },
        h('label', { class: 'tab-pick-name', title: id === 'home' ? 'Home is always first' : !on && full ? `Up to ${MAX_TABS} on the bar` : '' },
          h('input', { type: 'checkbox', checked: on, disabled: fixed, onchange: () => change(on ? tabs.filter((t) => t !== id) : [...tabs, id]) }),
          icon(ICONS[ic]), h('span', {}, name)),
        ...(on && id !== 'home' ? [
          h('button', { type: 'button', class: 'place-btn', 'aria-label': `Move ${name} up`, title: 'Up', disabled: i <= 1, onclick: () => move(i, -1) }, '↑'),
          h('button', { type: 'button', class: 'place-btn', 'aria-label': `Move ${name} down`, title: 'Down', disabled: i === tabs.length - 1, onclick: () => move(i, 1) }, '↓')] : []));
    };
    list.replaceChildren(...tabs.map(row), ...screens.filter((s) => !tabs.includes(s)).map(row));
    if (btn) btn.setValue(now());
  };
  btn = valueButton({ value: now(), label: 'Bottom bar', cls: 'tab-bar-pick', onOpen: () => {
    draw();
    sheet({ title: 'Bottom bar', body: [h('p', { class: 'when' }, `Home first, then up to ${MAX_TABS - 1} more, then your initial. Those not ticked are under your initial.`),
      list, h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn quiet', onclick: () => { say(note, setPhoneTabs(DEFAULT_TABS)); draw(); } }, 'Reset')), note] });
  } });
  draw();
  return setRow({ title: 'Bottom bar', short: `Home first, then up to ${MAX_TABS - 1} more.`, cls: 'tab-bar-row', control: btn,
    more: `The screens along the bottom of your phone, in this order: Home first, then up to ${MAX_TABS - 1} more, then your initial. Those not ticked are under your initial.` });
}

function tips() {
  const note = savedNote();
  // F41: the first-visit tips, once more (each screen shows its tips again next time it opens).
  return [group('Tips', { after: note },
    actionRow({ title: 'First-visit tips', short: 'Each screen shows a few the first time you open it.', label: 'Show again',
      btnAttrs: { 'aria-label': 'Show the tips again' }, onClick: () => say(note, resetTips()) }))];
}

// Prometheus (F42, Greg 23 Nov): off until switched on here. The token is shown once; only its hash is kept.
function metricsPage() {
  const box = slot(loading());
  const msg = h('p', { class: 'when', role: 'status' });
  const put = async (body) => {
    const r = await api('/api/v2/metrics', { method: 'PUT', body }).catch(() => null);
    return r && r.ok ? r.json() : null;
  };
  const config = (token) => `scrape_configs:
  - job_name: logos
    metrics_path: /metrics
    scheme: ${location.protocol.replace(':', '')}
    authorization:
      credentials: ${token}
    static_configs:
      - targets: ['${location.host}']`;
  const copy = (text, what) => (navigator.clipboard ? button(`Copy ${what}`, async () => {
    try { await navigator.clipboard.writeText(text); msg.textContent = `${what} copied.`; } catch (e) { msg.textContent = 'Could not copy: select it instead.'; }
  }) : '');
  // What it shares, in the page's one line and its More (Greg, 3 Dec: text on demand).
  const top = intro({ title: 'Metrics', short: 'Prometheus or Grafana at home can read how the agents are doing.',
    keep: 'Numbers only: never a message, a person, a room or a key.',
    more: ['Which agents are running, how many messages each sent today, and whether the AI computer answers: agent names, counts, times, and 0 or 1 for "is it running". Prometheus must send the token; without it the address does not exist.',
      h('p', { class: 'mono' }, 'logos_agent_up · logos_agent_messages_today · logos_agent_messages_total · logos_agent_last_message_timestamp_seconds · logos_model_up · logos_widget_needs · logos_info')] });
  function showOff() {
    box.fill(top, group('Metrics', { after: msg },
      actionRow({ title: 'Metrics', short: 'Off', label: 'Turn on', onClick: async () => {
        msg.textContent = 'Turning it on…';
        const d = await put({ enabled: true });
        if (!d) { msg.textContent = 'Could not turn it on just now.'; return; }
        msg.textContent = ''; showOn(d.token);
      } })));
  }
  function showOn(token) {
    const parts = [];
    if (token) {
      parts.push(group('Your token', { note: 'Copy it now: it is shown once, and Logos keeps only a scrambled copy.' },
        setRow({ title: 'Token', short: 'Prometheus sends it with each request.', control: copy(token, 'token') }),
        setRow({ title: 'For Prometheus', short: 'prometheus.yml', control: copy(config(token), 'config') })),
      block('st-content', h('p', { class: 'mono w-token' }, token), h('pre', { class: 'w-config' }, config(token))));
    }
    parts.push(group('Metrics', { after: msg },
      setRow({ title: 'Metrics', short: token ? 'On' : 'On. The token was shown when you turned it on.' }),
      actionRow({ title: 'New token', short: 'Lost it? The old one stops working.', label: 'New token', onClick: async () => {
        if (!await ask({ title: 'Make a new token?', text: 'Whatever uses the old token stops getting numbers until you give it the new one.', yes: 'New token' })) return;
        const d = await put({ enabled: true, rotate: true });
        if (d) showOn(d.token); else msg.textContent = 'Could not make a new token just now.';
      } }),
      actionRow({ title: 'Turn metrics off', short: 'The address stops existing.', label: 'Turn off', danger: true, onClick: async () => {
        if (!await ask({ title: 'Turn metrics off?', text: 'The address stops existing and the token is forgotten.', yes: 'Turn off', danger: true })) return;
        if (await put({ enabled: false })) showOff(); else msg.textContent = 'Could not turn it off just now.';
      } })));
    box.fill(top, ...parts);
  }
  getJSON('/api/v2/metrics').then((d) => (d.enabled ? showOn(null) : showOff()))
    .catch(() => box.fill(emptyState({ icon: 'lock', heading: 'Only whoever manages Logos can set this', action: { admin: true } })));
  return box.nodes;
}

// Your account (3 Dec: rows): the username, which never changes; the name and the password each open a small form.
function account(state) {
  const note = h('p', { class: 'result when', role: 'status' });
  const send = async (body) => {
    const r = await api('/users/me', { method: 'PATCH', body });
    const out = await r.json().catch(() => ({}));
    note.textContent = r.ok ? 'Saved.' : (out.message || out.error || 'Could not save.');
    return r.ok;
  };
  const nameBtn = valueButton({ value: state.me.display_name || '', label: 'Name', cls: 'acc-name-pick', onOpen: () => {
    const name = h('input', { id: 'acc-name', type: 'text', value: state.me.display_name || '', autocomplete: 'name' });
    formSheet({ title: 'Your name', cls: 'acc-name-sheet', focus: name,
      body: h('div', { class: 'settings-form form st-form' }, h('label', { for: 'acc-name', class: 'field-label' }, 'Name'), name),
      onSave: async () => {
        const body = { display_name: name.value.trim() };
        if (!await send(body)) return note.textContent;
        state.me.display_name = body.display_name; nameBtn.setValue(body.display_name);
        for (const el of document.querySelectorAll('.who')) el.textContent = body.display_name;
        return true;
      } });
  } });
  const passBtn = valueButton({ value: 'Change', label: 'Password', cls: 'acc-pass-pick', onOpen: () => {
    const cur = h('input', { id: 'acc-cur', type: 'password', autocomplete: 'current-password' });
    const next = h('input', { id: 'acc-new', type: 'password', autocomplete: 'new-password', placeholder: 'At least 8 characters' });
    formSheet({ title: 'Change your password', cls: 'acc-pass-sheet', focus: cur,
      body: h('div', { class: 'settings-form form st-form' }, h('label', { for: 'acc-cur', class: 'field-label' }, 'Current password'), revealable(cur),
        h('label', { for: 'acc-new', class: 'field-label' }, 'New password'), revealable(next)),
      onSave: async () => {
        if (!next.value) { next.focus(); return 'Write the new password first.'; }
        if (!await send({ display_name: state.me.display_name || '', current_password: cur.value, new_password: next.value })) return note.textContent;
        return true;
      } });
  } });
  return [group('Your account', { after: note },
    setRow({ title: 'Username', short: 'It never changes.', control: h('span', { class: 'st-value' }, state.me.username) }),
    setRow({ title: 'Name', short: 'Shown in Logos and in chats.', control: nameBtn }),
    setRow({ title: 'Password', short: 'For Logos; your chat password is separate.', control: passBtn }))];
}

function chat() {
  const note = h('p', { class: 'when appearance-note', role: 'status' });
  const saved = async (p) => { note.textContent = (await p) ? 'Saved: it follows you to your other devices.' : 'Used here, but could not be saved just now.'; };
  return [group('Chat', { label: 'In each conversation', after: note },
    setRow({ title: 'Chats panel (desktop)', short: 'The list of chats beside a conversation.', cls: 'wide-only',
      more: optionWords({ 'slides away': 'Shows for a moment when a chat opens, then tucks away; the Chats button brings it back.',
        'stays open': 'Always beside the conversation; hide it with its own button.' }),
      control: choice({ name: 'panel', label: 'Chats panel', value: getPref('panel', 'slide'), onPick: (v) => saved(setPref('panel', v)),
        options: [{ value: 'slide', label: 'Slides away', short: 'Tucks away after a moment' }, { value: 'open', label: 'Stays open', short: 'Always beside the conversation' }] }) }),
    // "Show scheduled jobs" is gone (21 Nov): scheduled messages arrive in the chat itself now.
    setRow({ title: 'Show thinking', short: 'The agent’s reasoning and tools, under its reply.', labelFor: 'set-thinking',
      control: toggle({ id: 'set-thinking', label: 'Show thinking', checked: !!getPref('thinking', false), onChange: (on) => saved(setPref('thinking', on)) }) }))];
}
// M1: connect this browser as one of your Matrix devices, unlock it with the recovery key, and see
// or sign out your devices. Two steps (Greg, 21 Nov): password, then recovery key.
function matrix(state, redraw) {
  const box = slot(loading());
  const me = state.me.matrix_id;
  if (!me) return [emptyState({ icon: 'chat', heading: 'Chat is not set up on this Logos', text: 'Chats come from Element X, through the chat server Logos sets up.', action: { admin: true, ask: 'to set it up', label: 'See People', href: '#/people' } })];
  const steps = (n) => h('div', { class: 'mx-steps', role: 'list' }, ['Connect', 'Unlock', 'Done'].map((t, i) =>
    h('span', { role: 'listitem', class: `mx-step${i === n ? ' now' : ''}${i < n ? ' done' : ''}` }, `${i < n ? '✓ ' : ''}${t}`)));
  const field = (id, label, input) => [h('label', { for: id, class: 'field-label' }, label), input];
  const note = () => h('p', { class: 'when', role: 'status' });

  function stepConnect() {
    const pass = h('input', { id: 'mx-pass', type: 'password', autocomplete: 'current-password' });
    const msg = note();
    const go = h('button', { type: 'submit', class: 'btn' }, 'Connect');
    box.fill(intro({ title: 'Chats & devices', short: 'Connect this device to your chats.',
      more: 'The same encrypted messages as on your other devices. Your chat password is used once and never kept.' }),
    block('mx-connect', steps(0), h('form', { class: 'settings-form st-form', onsubmit: async (e) => {
      e.preventDefault();
      go.disabled = true; msg.textContent = 'Connecting… the first time this browser fetches about 2 MB.';
      try { await mx.connect(me, pass.value); pass.value = ''; show(); }
      catch (err) { msg.textContent = err.httpStatus === 403 ? 'That password was not accepted.' : `Could not connect: ${err.message}`; go.disabled = false; }
    } },
    ...field('mx-user', 'Your chat account', h('input', { id: 'mx-user', type: 'text', value: me, readonly: true })),
    ...field('mx-pass', 'Chat password (used once, never kept)', revealable(pass)),
    h('div', { class: 'row' }, go), msg)));
  }

  function stepUnlock() {
    const key = h('input', { id: 'mx-key', type: 'text', autocomplete: 'off', spellcheck: 'false', class: 'mono',
      placeholder: 'EsTc 7Q2b Wd9P …' });
    const msg = note();
    const go = h('button', { type: 'submit', class: 'btn' }, 'Unlock');
    box.fill(intro({ title: 'Chats & devices', short: 'Enter your recovery key to unlock this device.',
      more: ['Your recovery key is the long code saved when your chats were set up (the Household Admin has a copy if you cannot find yours). It proves this device is yours and unlocks your earlier messages. It is used once and not kept.',
        'Or confirm it from another of your devices that is already connected: it shows up there as a new device.'] }),
    block('mx-connect', steps(1), h('form', { class: 'settings-form st-form', onsubmit: async (e) => {
      e.preventDefault();
      go.disabled = true; msg.textContent = 'Unlocking, then verifying this browser… this can take up to half a minute.';
      try {
        const out = await mx.unlock(key.value); key.value = '';
        if (out.verified) show(); else { msg.textContent = 'The key was accepted but this device is not confirmed yet. Try again, or confirm it from another of your devices that is already connected.'; go.disabled = false; }
      } catch (err) { msg.textContent = /key|decode|checksum|parity/i.test(err.message) ? 'That recovery key was not accepted. Check it and try again.' : `Could not unlock: ${err.message}`; go.disabled = false; }
    } },
    ...field('mx-key', 'Recovery key', key),
    h('div', { class: 'row' }, go), msg)));
  }

  // Done (Greg, 22 Nov: the person need not know the plumbing): one row saying all is well; the devices one line
  // each (3 Dec), tapping one opens its details and Sign out; the old ones signed out together; Disconnect last.
  async function stepDone() {
    const list = h('div', {}, loading('rows', 2));
    const msg = note();
    const thisDevice = setRow({ title: 'Connected and secure', short: `This browser is a verified device of ${me}.`, cls: 'mx-this' });
    const devGroup = group('Your devices', { cls: 'mx-devices', list, after: msg });
    const disconnect = actionRow({ title: 'Disconnect this device', short: 'Signs out of your chats here and forgets its keys.', label: 'Disconnect', danger: true,
      btnCls: 'mx-disconnect', onClick: async () => {
        if (!await ask({ title: 'Disconnect this device?', text: 'It signs out of your chats here and forgets its keys. You can connect it again with your password and recovery key.', yes: 'Disconnect', danger: true })) return;
        await mx.disconnect(); show();
      } });
    box.fill(group('This device', thisDevice), devGroup, group('', { cls: 'mx-end' }, disconnect));
    const devs = (await mx.devices()).sort((a, b) => Number(b.here) - Number(a.here) || b.lastSeen - a.lastSeen);
    const plain = (n) => String(n || 'A device').replace(/^Logos \((.*)\)$/, 'Logos · $1');
    // Old: not used for three days, not verified (agents ignore it anyway), or an older copy of a device
    // that is listed again (a browser connected twice).
    const week = Date.now() - 3 * 86400000;
    const old = (d, i) => !d.here && (!d.verified || !d.lastSeen || d.lastSeen < week
      || devs.slice(0, i).some((x) => plain(x.name) === plain(d.name)));
    const olds = devs.filter(old);
    const signOut = async (targets, button) => {
      const pw = await ask({ title: targets.length === 1 ? `Sign out "${plain(targets[0].name)}"?` : `Sign out ${targets.length} old devices?`,
        text: targets.length === 1 ? 'It will need to sign in again to read your chats.' : targets.map((d) => plain(d.name)).join(', '),
        yes: 'Sign out', danger: true, password: 'Your chat password' });
      if (!pw) return;
      if (button) button.disabled = true;
      let done = 0;
      for (const d of targets) {
        try { await mx.signOut(d.id, pw); done += 1; }
        catch (err) { msg.textContent = `Could not sign out "${plain(d.name)}": ${err.message}`; break; }
      }
      if (done) msg.textContent = `Signed out ${done} device${done === 1 ? '' : 's'}.`;
      stepDone();
    };
    const status = (d, i) => [d.here ? 'in use now' : d.lastSeen ? `last used ${when(d.lastSeen / 1000)}` : 'never used',
      !d.verified ? 'not trusted: agents ignore it' : '', old(d, i) && d.verified ? 'not used lately' : ''].filter(Boolean).join(' · ');
    // One device's details: its full name, how it is doing, and Sign out.
    const details = (d, i) => {
      let close = null;
      const out = button('Sign out', async (e) => { if (close) close(); await signOut([d], e.target); }, { danger: true, cls: 'mx-signout' });
      close = sheet({ title: plain(d.name), body: h('div', { class: 'st-details' },
        h('p', { class: `when ${old(d, i) ? 'warn' : 'ok'}` }, status(d, i)),
        !d.verified ? h('p', { class: 'when' }, 'Not trusted: your agents ignore messages from it.') : '',
        h('p', { class: 'when mono' }, d.id || ''),
        h('div', { class: 'st-list' }, setRow({ title: 'Sign out', short: 'It will need to sign in again.', control: out }))) });
    };
    list.replaceChildren(
      ...(olds.length ? [actionRow({ title: `${olds.length} old device${olds.length === 1 ? '' : 's'}`, short: 'Not used lately, or not trusted.',
        label: 'Sign out all', btnCls: 'mx-clean', onClick: (e) => signOut(olds, e.target) })] : []),
      ...devs.map((d, i) => (d.here
        ? setRow({ title: plain(d.name), short: `This device · ${status(d, i)}`, cls: 'mx-device here' })
        : openRow({ title: plain(d.name), short: status(d, i), cls: `mx-device${old(d, i) ? ' old' : ''}`, onOpen: () => details(d, i), label: `${plain(d.name)}: ${status(d, i)}` }))));
    devGroup.querySelector('.st-h').textContent = `Your devices · ${devs.length}`;
  }

  async function show() {
    if (!mx.saved()) return stepConnect();
    box.fill(loading());
    try { (await mx.isVerified()) ? stepDone() : stepUnlock(); }
    catch (e) { box.fill(block('', h('div', { class: 'notice' }, `This device could not connect to your chats: ${e.message}`),
      h('button', { type: 'button', class: 'btn quiet', onclick: async () => { await mx.disconnect(); show(); } }, 'Start again'))); }
  }
  show();
  return box.nodes;
}
// Phone notifications (F37): on or off for this device, a test, and your other devices that have them.
// 3 Dec (Greg: one row shape): each a row; the page's explanation one line with More.
function notifications(state, focus = '') {
  const box = h('div', {}, loading('rows', 2));
  const msg = h('p', { class: 'when', role: 'status' });
  async function show() {
    if (!state.me.matrix_id) { box.replaceChildren(setRow({ title: 'Phone notifications', short: 'Chat is not set up on this Logos.' }), privacy); return; }
    if (!mx.saved()) {
      box.replaceChildren(openRow({ title: 'Phone notifications', short: 'Connect this device to your chats first.', href: '#/settings/matrix' }), privacy);
      return;
    }
    const st = await push.status().catch(() => 'off');
    const info = await getJSON('/api/v2/push').catch(() => ({ devices: [] }));
    const busy = (b) => { for (const el of box.querySelectorAll('button:not(.st-info)')) el.disabled = b; };
    const act = (fn) => async () => {
      busy(true); msg.textContent = '';
      try { await fn(); } catch (e) { msg.textContent = e.message; }
      busy(false); show();
    };
    // What this phone is set to stays in view; why, under ⓘ. A browser that blocks or cannot show them is a warning: always shown.
    const words = {
      on: { short: 'On for this phone.', more: 'Your agents\' messages, and the people in your groups, arrive as notifications.' },
      off: { short: 'Off for this phone.', more: 'Turn them on to hear about new messages without opening Logos.' },
      blocked: { keep: 'Notifications are blocked for this site. Allow them in the browser\'s site settings, then come back.' },
      unsupported: { keep: 'This browser cannot show notifications. On Android, open Logos from its icon on your home screen (in Chrome).' },
    }[st] || {};
    const others = (info.devices || []).filter((d) => d.pushkey !== (localStorage.getItem('logos.push.pushkey') || ''));
    // On or off is a switch (Greg, 3 Dec: the rows' rules). Switching on asks the browser's permission; if that is
    // refused or fails, the switch goes back and the row says why. Blocked or unsupported: the switch cannot move, the
    // reason stays in view.
    const sw = toggle({ id: 'notify-phone-switch', label: 'Phone notifications', checked: st === 'on', disabled: st !== 'on' && st !== 'off',
      onChange: async (on, e) => {
        e.target.disabled = true; busy(true); msg.textContent = '';
        try { await (on ? push.turnOn() : push.turnOff()); } catch (err) {
          e.target.checked = !on; e.target.disabled = false; busy(false);
          const short = phone.querySelector('.st-short');
          if (short) short.textContent = err.message; else msg.textContent = err.message;
          return;
        }
        show();
      } });
    const phone = setRow({ title: 'Phone notifications', ...words, cls: 'notify-phone', labelFor: sw.input.id, control: sw });
    box.replaceChildren(phone,
    ...(st === 'on' ? [actionRow({ title: 'Send a test', short: 'It should appear in a few seconds.', label: 'Send', btnAttrs: { 'aria-label': 'Send a test' },
      onClick: act(async () => { msg.textContent = (await push.test()) ? 'Sent: it should appear in a few seconds.' : 'The test could not be sent.'; }) })] : []),
    ...(others.length ? [setRow({ title: 'Also on', short: others.map((d) => d.device || 'another device').join(', '), cls: 'notify-others' })] : []), privacy);
  }
  // What an alert shows (Greg, 23 Nov): who wrote it, or nothing but "Logos · New message" (nothing about who
  // or which chat on the lock screen). Messages are end-to-end encrypted: an alert never has their words.
  // What your lock screen shows is privacy: the short line says it for the choice made, always in view.
  const cNote = savedNote();
  const SAYS = { who: 'Shows who wrote, or the group, and for an agent\'s reply its first words: "Household agent · The green bin goes out tonight". A person\'s message says only "New message".',
    private: 'Shows only "Logos · New message", with no name or group on your lock screen.' };
  const LOCK = { who: 'Lock screen: who wrote, and an agent’s first words.', private: 'Lock screen: only “Logos · New message”.' };
  const privacy = setRow({ title: 'What an alert shows', short: LOCK[getPref('alerts', 'who')] || LOCK.who, more: optionWords({ 'who wrote it': SAYS.who, nothing: SAYS.private }),
    cls: 'notify-privacy',
    control: choice({ name: 'alerts', label: 'What an alert shows', value: getPref('alerts', 'who'),
      onPick: (v) => { privacy.querySelector('.st-short').textContent = LOCK[v]; say(cNote, setPref('alerts', v)); },
      options: [{ value: 'who', label: 'Who wrote it', short: 'The sender, and an agent’s first words' }, { value: 'private', label: 'Nothing', short: 'Only “Logos · New message”' }] }) });
  show();
  const settingsP = getJSON('/api/v2/notifications/settings');
  settingsP.catch(() => {});
  return [
    intro({ title: 'Notifications', short: 'Phone alerts, and which kinds you get.',
      more: ['Alert: in Notifications and on your phone. Quiet: in Notifications only. Off: not shown at all.',
        'Messages are end-to-end encrypted: an alert never has their words.'] }),
    group('This phone', { cls: 'notify-this-phone', list: box, after: [msg, cNote] }),
    pauseSection(settingsP), onScreen(), ...kindSections(settingsP, focus), whatsNewSwitch()];
}

// On screen (Greg, 2 Dec): where the page's own messages appear on a computer (notices.js: can't reach Logos, Logos has
// been updated, the chat open in another window), moved there at once; and whether "Logos has been updated" asks or
// starts the page over by itself once nothing is being typed. A phone always shows them just under its top bar.
function onScreen() {
  const note = savedNote(), rNote = savedNote();
  // Two rows (setting.js): the corner, its picture beside the dropdown (in the sheet on a phone); and what an update does.
  const pic = (v) => () => h('span', { class: 'note-corner-pic', 'data-c': v });
  return group('On screen', { cls: 'notify-on-screen', after: [note, rNote] },
    setRow({ title: 'Where messages appear', short: 'On this computer; a phone shows them under the top bar.', cls: 'note-corner-row',
      more: 'Where messages appear on this computer: can’t reach Logos, Logos has been updated, the chat is open in another window. On a phone they show just under the top bar.',
      control: choice({ name: 'notice_corner', label: 'Where messages appear on this computer', value: getPref('notice_corner', 'tr'),
        onPick: (v) => { notices.setCorner(v); say(note, setPref('notice_corner', v)); },
        options: Object.entries(notices.CORNERS).map(([v, label]) => ({ value: v, label, pic: pic(v) })) }) }),
    setRow({ title: 'When Logos has been updated', short: 'Ask first, or reload by itself.', cls: 'update-reload-row',
      more: optionWords({ 'ask me': 'A message says Logos has been updated, with a Reload button.',
        'reload by itself': 'The page starts over by itself once nothing is being typed.' }),
      control: choice({ name: 'update_reload', label: 'When Logos has been updated', value: getPref('update_reload', 'ask'),
        onPick: (v) => say(rNote, setPref('update_reload', v)),
        options: [{ value: 'ask', label: 'Ask me', short: 'A message offers Reload' }, { value: 'auto', label: 'Reload by itself', short: 'When I’m not typing' }] }) }));
}

// Muting by kind (Greg, 30 Nov): per kind of notification, Alert (also on your phone), Quiet (in Notifications
// only) or Off; and per kind of agent conversation, Show or Off. Kept with your login; the server filters.
// A kind with only Show and Off is a switch; the others a choice (setting.js). A kind that cannot be Off offers only
// what it allows, with the reason always in view.
const LEVEL = { alert: ['Alert', 'In Notifications and on your phone'], quiet: ['Quiet', 'In Notifications only, no phone alert'],
  show: ['Show', 'In Notifications'], off: ['Off', 'Not shown'] };
function levelControl(name, label, levels, value, onPick) {
  if (levels.length === 2 && levels.includes('show') && levels.includes('off')) {
    return toggle({ id: name, label, checked: value !== 'off', onChange: (on) => onPick(on ? 'show' : 'off') });
  }
  return choice({ name, label, value, onPick, options: levels.map((v) => ({ value: v, label: LEVEL[v][0], short: LEVEL[v][1] })) });
}
function kindRow(k, control, cls = '', attrs = {}) {
  const short = k.short || k.text || '';
  return setRow({ title: k.name, short, more: short !== (k.text || '') ? k.text : null, control, cls: `notify-kind${cls}`, attrs: { 'data-kind': k.id, ...attrs },
    keep: k.locked ? `Cannot be turned off: ${k.locked.charAt(0).toLowerCase()}${k.locked.slice(1)}` : [] });
}
// The kinds in a few groups of their own (Greg, 3 Dec: a wide screen sets them side by side), in the server's order
// within each; a kind not listed here goes in the last.
const KIND_GROUPS = [
  ['Messages', ['agent_messages', 'speaker_chat', 'people_messages']],
  ['Waiting on you', ['requests', 'network', 'speaker']],
  ['Calendar and time', ['calendar_alerts', 'timers', 'calendar_suggestions', 'birthdays']],
  ['Logos and home', ['agent_problems', 'homelab', 'brain', 'updates', 'voice']],
];
function kindSections(settingsP, focus) {
  const kinds = slot(group('Kinds of notification', { cls: 'notify-kinds-group', list: h('div', { class: 'notify-kinds' }, loading('rows', 4)) }));
  const convos = h('div', { class: 'notify-kinds' }, loading('rows', 2));
  const note = savedNote(), cNote = savedNote();
  settingsP.then((d) => {
    const levels = {};
    for (const g of d.groups || []) {
      levels[g.id] = g.level;
      for (const w of g.widgets || []) levels[w.id] = w.level;
    }
    const save = (key) => (v) => { levels[key] = v; say(note, setPref('notify_levels', { ...levels })); };
    const rowsOf = (g) => {
      const widgets = g.widgets || [];
      if (!widgets.length) return [kindRow(g, levelControl(`notify-${g.id}`, g.name, g.levels, g.level, save(g.id)))];
      // Homelab alerts (Greg, 30 Nov): one line per Home widget that can raise a problem, each its own choice.
      return [kindRow(g, null, ' notify-head'), ...widgets.map((w) => setRow({ title: w.name, cls: 'notify-kind notify-sub st-sub',
        attrs: { 'data-kind': w.id, 'data-widget': w.widget },
        control: levelControl(`notify-${w.widget}`, `${g.name}: ${w.name}`, w.levels, w.level, save(w.id)) }))];
    };
    const all = d.groups || [];
    const placed = new Set(KIND_GROUPS.flatMap(([, ids]) => ids));
    const sets = [...KIND_GROUPS.map(([title, ids]) => [title, all.filter((g) => ids.includes(g.id))]), ['Other kinds', all.filter((g) => !placed.has(g.id))]]
      .filter(([, gs]) => gs.length);
    // "Saved" under the last of them.
    kinds.fill(sets.map(([title, gs], i) => group(title, { label: `Kinds of notification: ${title}`, cls: 'notify-kinds-group',
      after: i === sets.length - 1 ? note : null }, ...gs.flatMap(rowsOf))));
    const off = new Set((d.conversations || []).filter((c) => c.level === 'off').map((c) => c.id));
    convos.replaceChildren(...(d.conversations || []).map((c) => kindRow(c, levelControl(`convo-${c.id}`, c.name, ['show', 'off'], c.level,
      (v) => { if (v === 'off') off.add(c.id); else off.delete(c.id); say(cNote, setPref('conversations_off', [...off])); }))));
    // From a widget's Alerts… link in Home › Edit: #/settings/notifications/<widget>, its line in view.
    const target = focus && kinds.held.map((g) => g.querySelector(`[data-widget="${CSS.escape(focus)}"]`)).find(Boolean);
    if (target) requestAnimationFrame(() => { target.scrollIntoView({ block: 'center' }); target.classList.add('notify-focus', 'st-focus'); });
  }).catch(() => {
    kinds.fill(group('Kinds of notification', { cls: 'notify-kinds-group' }, setRow({ title: 'Kinds of notification', short: 'These choices could not be loaded just now.' })));
    convos.replaceChildren();
  });
  return [
    ...kinds.nodes,
    // A request waiting on you is safety: it stays in view.
    group('Agent conversations', { label: 'Agent conversations', list: convos, after: cNote, note: 'A request waiting on you always shows.' }),
  ];
}

// Do not disturb: no phone alerts for an hour, or until tomorrow morning. Safety alerts, and an agent waiting on
// you, still come through. Kept with your login (notify_mute_until), so every device is quiet. When your mornings
// start is yours to set (Greg, 30 Nov), weekdays and weekends apart (morning_time, morning_time_weekend), here or by
// telling your own agent. 3 Dec (Greg: no pills): one row, Off / For 1 hour / Until tomorrow morning; one row for the
// morning, its two times in a sheet.
const MORNING = '07:00';
const weekend = (d) => d.getDay() === 0 || d.getDay() === 6;
// The next morning after now: today's, if it is still to come (a pause set at 2 am), else tomorrow's, each at that
// day's time (a weekday's or the weekend's).
export function morning(times = {}, now = new Date()) {
  for (let i = 0; i < 2; i++) {
    const t = new Date(now); t.setDate(t.getDate() + i);
    const [hh, mm] = String((weekend(t) ? times.weekend : times.weekday) || MORNING).split(':').map(Number);
    t.setHours(hh, mm, 0, 0);
    if (t > now) return t.getTime() / 1000;
  }
  return now.getTime() / 1000 + 86400;
}
function pauseSection(settingsP) {
  const note = savedNote(), mNote = savedNote();
  const times = { weekday: getPref('morning_time', MORNING), weekend: getPref('morning_time_weekend', MORNING) };
  const KEY = { weekday: 'morning_time', weekend: 'morning_time_weekend' };
  const picker = (which, label) => h('input', { type: 'time', class: 'notify-morning', value: times[which], step: 60,
    'aria-label': `Your morning starts at, ${label.toLowerCase()}`, 'data-which': which,
    onchange: (e) => {
      if (!/^\d\d:\d\d$/.test(e.target.value)) return;
      times[which] = e.target.value; say(mNote, setPref(KEY[which], times[which])); paintTimes();
    } });
  const boxes = { weekday: picker('weekday', 'Weekdays'), weekend: picker('weekend', 'Weekends') };
  const timesWords = () => (times.weekday === times.weekend ? times.weekday : `${times.weekday} · ${times.weekend}`);
  const timesBtn = valueButton({ value: timesWords(), label: 'Your morning starts at', cls: 'notify-morning-pick', onOpen: () => {
    sheet({ title: 'Your morning starts at', body: h('div', { class: 'st-form notify-mornings' },
      h('p', { class: 'when' }, 'When “Until tomorrow morning” ends, and the earliest a birthday alert arrives.'),
      h('label', { class: 'field-label' }, 'Weekdays', boxes.weekday), h('label', { class: 'field-label' }, 'Weekends', boxes.weekend), mNote) });
  } });
  const paintTimes = () => timesBtn.setValue(timesWords());
  let current = null;
  const draw = (until) => {
    const on = until && until > Date.now() / 1000;
    let short = 'No phone alerts for a while.';
    if (on) {
      const d = new Date(until * 1000);
      const sameDay = d.toDateString() === new Date().toDateString();
      short = `Paused until ${sameDay ? '' : 'tomorrow '}${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.`;
    }
    const value = !on ? 'off' : until - Date.now() / 1000 <= 3600 + 60 ? 'hour' : 'morning';
    const row = setRow({ title: 'Pause phone alerts', short, cls: `notify-pause${on ? ' paused' : ''}`,
      keep: 'Safety alerts and agents waiting on you still come through.',
      control: choice({ name: 'pause', label: 'Pause phone alerts', value, onPick: (v) => set(v === 'hour' ? Math.round(Date.now() / 1000) + 3600 : v === 'morning' ? Math.round(morning(times)) : 0),
        options: [{ value: 'off', label: on ? 'Resume now' : 'Off', short: on ? 'Phone alerts come again' : 'Phone alerts as usual' },
          { value: 'hour', label: 'For 1 hour', short: 'Everything still shows in Notifications' },
          { value: 'morning', label: 'Until tomorrow morning', short: `Until ${timesWords().split(' · ')[0]} (your morning)` }] }) });
    if (on) row.querySelector('.st-short').classList.add('notify-paused');
    return row;
  };
  const set = (until) => { const fresh = draw(until); current.replaceWith(fresh); current = fresh; say(note, setPref('notify_mute_until', until)); };
  current = draw(Number(getPref('notify_mute_until', 0)) || 0);
  // Your own agent may have changed them since this page loaded (it can, when you tell it): the server's word wins.
  settingsP.then((d) => {
    for (const [which, key] of Object.entries(KEY)) {
      if (d[key] && document.activeElement !== boxes[which]) { times[which] = d[key]; boxes[which].value = d[key]; }
    }
    paintTimes();
  }).catch(() => {});
  return group('Quiet times', { label: 'Pause phone alerts', after: note }, current,
    setRow({ title: 'Your morning starts at', short: 'When “Until tomorrow morning” ends.', cls: 'notify-morning-set',
      more: 'When "Until tomorrow morning" ends, and the earliest a birthday alert arrives. Your own agent can change these when you tell it.',
      control: timesBtn }));
}
// F40 Email (Greg, 23 Nov): connect your own mailbox here, no server commands. Gmail with an app password
// (links straight to Google's pages); Outlook.com with Microsoft's sign-in code, through the one Logos app
// that whoever manages Logos adds once (walked through below). Only your own mailboxes; read only.
// F43 (27 Nov): several mailboxes, Gmail and Outlook mixed: one card each, and "Add another mailbox".
function email(body) {
  let alive = true, timer = null, adding = false;
  const box = slot(loading('rows', 2));
  // A walk-through (typed fields and steps): one block of the page.
  const walk = (...kids) => box.fill(block('st-form mail-walk', ...kids));
  const msg = h('p', { class: 'when', role: 'status' });
  // What the agent may do with your mail is privacy: it stays in view, shortened; the rest is in the intro's "more".
  body.replaceChildren(blocks({ cls: 'mail-page' },
    intro({ title: 'Email', short: 'Your agent reads your mail to say what needs a reply.',
      keep: 'Read only: it never sends, deletes or moves mail. No other agent sees it.',
      more: ['Your agent can read your email to tell you what needs a reply and find things for you. '
        + 'It can never send, delete or move mail, and no other agent can see it.',
      'Private senders (a bank, a doctor) are never shown to it. Disconnecting removes its copy of your mail.'] }), ...box.nodes, msg));
  const step = (n, ...kids) => h('li', { class: 'mail-step' }, h('span', { class: 'mail-n', 'aria-hidden': 'true' }, String(n)), h('div', {}, ...kids));
  const ext = (href, text) => h('a', { href, target: '_blank', rel: 'noopener' }, text);
  const errOf = async (r) => { const d = await r.json().catch(() => ({})); return d.message || d.error || 'That did not work.'; };

  async function load() {
    clearTimeout(timer);
    let d;
    try { d = await getJSON('/api/v2/mail'); } catch (e) { box.fill(h('p', { class: 'none' }, 'Email settings could not be loaded just now.')); return; }
    if (!alive) return;
    if (!d.agent) { box.fill(emptyState({ icon: 'mail', heading: 'Your agent does not read email yet', text: 'It is set up for each person, with their own agent.', action: { admin: true, ask: 'to turn it on', label: 'Set it up', href: '#/people' } })); return; }
    if (d.signin && d.signin.state === 'waiting') return showCode(d);
    const boxes = d.mailboxes || [];
    if (boxes.length && !adding) return connected(d, boxes);
    choose(d, boxes.length > 0);
  }
  const back = () => { adding = false; load(); };

  // The service's ISO time, as everywhere else: today the time alone, else the day and time.
  const checked = (iso) => { const t = Date.parse(iso); return Number.isFinite(t) ? when(t / 1000).toLowerCase() : String(iso); };
  function card(m, many) {
    const hl = m.health;
    const state = !hl ? 'Starting to read it…' : hl.error ? `The last refresh failed: ${hl.error}` : hl.synced ? `Up to date, checked ${checked(hl.synced)}` : 'Copying your recent mail…';
    const name = m.address || 'Your mailbox';
    const n = m.exclude.length;
    // One line a mailbox (Greg, 3 Dec): its address and how it is doing; tapping it opens the rest.
    return openRow({ title: name, short: `${m.kind === 'gmail' ? 'Gmail' : 'Outlook.com'} · ${state}${n ? ` · ${n} private` : ''}`,
      cls: `mail-card${hl && hl.error ? ' bad' : ''}`, attrs: { 'data-box': m.id }, label: `${name}: ${state}`, onOpen: () => openBox(m.id, many) });
  }
  // A mailbox's details, in a sheet: how it is doing, its private senders (each with Remove, and a field to add one),
  // and Disconnect at its foot. Drawn again when the page loads again, while it is open.
  let shown = null;                   // { id, body } of the open sheet
  function details(m, many) {
    const hl = m.health;
    const state = !hl ? 'Starting to read it…' : hl.error ? `The last refresh failed: ${hl.error}` : hl.synced ? `Up to date, checked ${checked(hl.synced)}` : 'Copying your recent mail…';
    const name = m.address || 'Your mailbox';
    const sender = h('input', { type: 'text', placeholder: 'mybank.example', 'aria-label': `A sender to keep private in ${m.address || 'this mailbox'}`,
      autocomplete: 'off', autocapitalize: 'none', spellcheck: 'false' });
    const exclude = async (s, remove = false) => {
      const r = await api('/api/v2/mail/exclude', { method: 'POST', body: { box: m.id, sender: s, remove } });
      msg.textContent = r.ok ? '' : await errOf(r); if (r.ok) load(true);
    };
    return h('div', { class: 'st-details mail-details', 'data-box': m.id },
      h('p', { class: 'when' }, `${m.kind === 'gmail' ? 'Gmail' : 'Outlook.com'} · ${state}`),
      group('Private senders', { cls: 'mail-private', note: `Your agent never sees email from these${many ? ' in this mailbox' : ''}.` },
        ...m.exclude.map((s) => setRow({ title: s, cls: 'mail-chip', control: button('Remove', () => exclude(s, true), { attrs: { 'aria-label': `Let your agent read mail from ${s} again` } }) }))),
      h('form', { class: 'mail-add st-form', onsubmit: (e) => { e.preventDefault(); if (sender.value.trim()) exclude(sender.value.trim()); } },
        h('div', { class: 'row' }, sender, h('button', { type: 'submit', class: 'btn quiet small' }, 'Add'))),
      h('div', { class: 'st-list' }, actionRow({ title: 'Disconnect', short: 'Your agent stops reading it; its copy is removed.', label: 'Disconnect', danger: true,
        btnAttrs: { 'aria-label': `Disconnect ${name}` }, onClick: async () => {
          if (!await ask({ title: many ? `Disconnect ${name}?` : 'Disconnect your email?',
            text: 'Your agent stops reading it, and Logos forgets the login. Its copy of this mail is removed.', yes: 'Disconnect', danger: true })) return;
          const r = await api(`/api/v2/mail?box=${encodeURIComponent(m.id)}`, { method: 'DELETE' }); msg.textContent = r.ok ? 'Disconnected.' : await errOf(r);
          if (shown && shown.close) shown.close();
          load();
        } })));
  }
  let lastBoxes = [];
  function openBox(id, many) {
    const m = lastBoxes.find((x) => x.id === id);
    if (!m) return;
    const body = h('div', { class: 'mail-sheet' }, details(m, many));
    const close = sheet({ title: m.address || 'Your mailbox', body, onClose: () => { shown = null; } });
    shown = { id, body, close };
  }

  function connected(d, boxes) {
    const many = boxes.length > 1;
    lastBoxes = boxes;
    box.fill(group('Mailboxes', { cls: 'mail-list' }, ...boxes.map((m) => card(m, many)),
      actionRow({ title: 'Another mailbox', short: 'Gmail or Outlook, mixed.', label: 'Add', btnCls: 'mail-more', btnAttrs: { 'aria-label': 'Add another mailbox' },
        onClick: () => { adding = true; msg.textContent = ''; choose(d, true); } })),
    d.calendar ? calendarGroup(d.calendar) : '');
    if (shown) {
      const m = boxes.find((x) => x.id === shown.id);
      if (m) shown.body.replaceChildren(details(m, many)); else if (shown.close) shown.close();
    }
  }

  function choose(d, more = false) {
    const pick = (kind) => (kind === 'gmail' ? gmail() : outlook(d));
    box.fill(group(more ? 'Which email is the other mailbox?' : 'Which email do you use?', { cls: 'mail-choose' },
      openRow({ title: 'Gmail', short: 'With an app password', label: 'Gmail', onOpen: () => pick('gmail') }),
      openRow({ title: 'Outlook.com / Hotmail', short: 'With a sign-in code from Microsoft', label: 'Outlook.com / Hotmail', onOpen: () => pick('outlook') })),
    more ? h('button', { type: 'button', class: 'st-back linkish', onclick: back }, '‹ Back') : '');
  }
  function gmail() {
    const addr = h('input', { id: 'mail-addr', type: 'email', autocomplete: 'email', placeholder: 'you@gmail.com' });
    const pw = h('input', { id: 'mail-pw', type: 'password', autocomplete: 'off', placeholder: 'abcd efgh ijkl mnop' });
    const go = h('button', { type: 'submit', class: 'btn' }, 'Connect');
    walk(h('ol', { class: 'plain mail-steps' },
      step(1, h('strong', {}, 'Turn on 2-Step Verification'), h('p', { class: 'when' }, 'Google only allows app passwords with it on. ', ext('https://myaccount.google.com/signinoptions/twosv', 'Open Google\'s page'))),
      step(2, h('strong', {}, 'Make an app password'), h('p', { class: 'when' }, 'Name it "Logos" and Google shows 16 letters. ', ext('https://myaccount.google.com/apppasswords', 'Open App passwords'))),
      step(3, h('strong', {}, 'Paste it here'),
        h('form', { class: 'form', onsubmit: async (e) => {
          e.preventDefault(); go.disabled = true; msg.textContent = 'Checking with Gmail…';
          const r = await api('/api/v2/mail/gmail', { method: 'POST', body: { address: addr.value.trim(), app_password: pw.value } });
          go.disabled = false;
          if (!r.ok) { msg.textContent = await errOf(r); return; }
          const out = await r.json(); pw.value = ''; adding = false;
          msg.textContent = `Connected: ${out.inbox} emails in your Inbox. Your agent starts reading in a few minutes.`; load();
        } }, h('label', { for: 'mail-addr', class: 'field-label' }, 'Gmail address'), addr,
        h('label', { for: 'mail-pw', class: 'field-label' }, 'App password'), revealable(pw),
        h('div', { class: 'row' }, go, h('button', { type: 'button', class: 'btn quiet', onclick: () => load() }, 'Back'))))),
    h('p', { class: 'when' }, 'Removing the app password in your Google account cuts Logos off at once.'));
  }

  function outlook(d) {
    if (!d.outlook_ready && !d.is_admin) {
      walk(emptyState({ icon: 'mail', heading: 'Outlook is not set up on this Logos yet', text: 'It is added once for everyone, then you can connect here.', action: { admin: true, ask: 'to add it' } }),
        h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn quiet', onclick: () => load() }, 'Back')));
      return;
    }
    if (!d.outlook_ready) return outlookApp();
    const go = h('button', { type: 'button', class: 'btn', onclick: async () => {
      go.disabled = true; msg.textContent = 'Asking Microsoft for a code…';
      const r = await api('/api/v2/mail/outlook', { method: 'POST' });
      go.disabled = false;
      if (!r.ok) { msg.textContent = await errOf(r); return; }
      msg.textContent = ''; load();
    } }, 'Get a sign-in code');
    walk(h('p', {}, 'You sign in on Microsoft\'s own page with a short code: Logos never sees your password.'),
      h('div', { class: 'row' }, go, h('button', { type: 'button', class: 'btn quiet', onclick: () => load() }, 'Back')),
      // Whoever manages Logos can put in a different app (a wrong ID pasted, Greg 23 Nov).
      d.is_admin ? h('p', { class: 'when' }, h('button', { type: 'button', class: 'linkish', onclick: () => { msg.textContent = ''; outlookApp(); } }, 'Change the Logos app')) : '');
  }

  function showCode(d) {
    const s = d.signin;
    walk(h('ol', { class: 'plain mail-steps' },
      step(1, h('strong', {}, 'Open Microsoft\'s sign-in page'), h('p', {}, ext(s.url, s.url.replace(/^https:\/\//, '')))),
      step(2, h('strong', {}, 'Type this code'), h('p', { class: 'mail-code' }, s.code),
        navigator.clipboard ? h('button', { type: 'button', class: 'btn quiet small', onclick: async () => { try { await navigator.clipboard.writeText(s.code); msg.textContent = 'Code copied.'; } catch (e) { /* type it */ } } }, 'Copy the code') : ''),
      step(3, h('strong', {}, 'Sign in and allow "Logos mail"'), h('p', { class: 'when' }, 'It asks to read your mail only. This page carries on by itself.'))),
    h('p', { class: 'when' }, 'Waiting for you to sign in…'));
    timer = setTimeout(async () => {
      const r = await getJSON('/api/v2/mail').catch(() => null);
      if (!alive || !r) return;
      if (r.signin && r.signin.state === 'failed') { msg.textContent = r.signin.error; outlook(r); return; }
      if (r.signin && r.signin.state === 'connected') { msg.textContent = 'Connected. Your agent starts reading in a few minutes.'; adding = false; }
      load();
    }, 3000);
  }

  // Once per Logos, by whoever manages it: the one app registration every Outlook.com user signs in through.
  function outlookApp() {
    const id = h('input', { id: 'mail-app', type: 'text', autocomplete: 'off', placeholder: '1a2b3c4d-…', spellcheck: 'false' });
    walk(h('p', {}, 'One-time setup for this Logos (about 5 minutes). After this, everyone connects Outlook with a code.'),
      h('ol', { class: 'plain mail-steps' },
        step(1, h('strong', {}, 'Register the app'), h('p', { class: 'when' }, 'At ', ext('https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade', 'Entra › App registrations'),
          ', sign in with your Microsoft account, then New registration: name "Logos mail", account type "Personal Microsoft accounts only", no redirect URI. Register.')),
        step(2, h('strong', {}, 'Allow sign-in with a code'), h('p', { class: 'when' }, 'Authentication › "Allow public client flows": Yes › Save.')),
        step(3, h('strong', {}, 'Read-only permission'), h('p', { class: 'when' }, 'API permissions › Add a permission › Microsoft Graph › Delegated: Mail.Read and offline_access (User.Read is there already). Nothing that sends or deletes.')),
        step(4, h('strong', {}, 'Paste the Application (client) ID'), h('p', { class: 'when' }, 'From the app\'s Overview page.'),
          // Typed in a form sheet, its Save always in view (Greg, 3 Dec).
          h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn mail-app-open', onclick: () => {
            id.value = '';
            formSheet({ title: 'Application (client) ID', cls: 'mail-app-sheet', focus: id,
              body: h('div', { class: 'st-form' }, h('label', { for: 'mail-app', class: 'field-label' }, 'Application (client) ID'), id,
                h('p', { class: 'when' }, 'From the app\'s Overview page in Entra.')),
              onSave: async () => {
                const r = await api('/api/v2/mail/outlook-app', { method: 'PUT', body: { client_id: id.value.trim() } }).catch(() => null);
                if (!r || !r.ok) return r ? await errOf(r) : 'Logos did not answer.';
                msg.textContent = 'Saved: Outlook can be connected now.';
                outlook({ outlook_ready: true, is_admin: true });
                return true;
              } });
          } }, 'Paste the ID')))),
      h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn quiet', onclick: () => load() }, 'Back')));
  }

  // C6 (Greg, 3 Dec): dates in new email become suggestions on your calendar, switched here instead of in the agent's
  // file. It is one of the agent's own settings (docs/agent-settings.md): saved, then the agent is recreated with it,
  // after any reply it is writing (about a minute). Drawn once and kept, so the page loading again keeps its progress.
  let calRow = null, calSw = null, calPoll = null, calLocked = false;
  const calNote = h('p', { class: 'when mail-cal-note', role: 'status' });
  function calendarGroup(c) {
    if (!calRow) {
      calSw = toggle({ id: 'mail-calendar', label: 'Dates from email', onChange: (on) => setCalendar(c.agent, on) });
      calRow = group('Calendar', { cls: 'mail-calendar-group', after: calNote },
        setRow({ title: 'Dates from email', labelFor: 'mail-calendar', short: 'Become suggestions on your calendar.', cls: 'mail-calendar',
          keep: c.locked || 'Changing it restarts your agent: about a minute without replies.', control: calSw,
          more: ['Every quarter of an hour your agent looks at your new email for dates (an appointment, a party, a delivery) '
            + 'and puts them on your calendar as suggestions, for you to keep or drop. Nothing is added without you.',
          'Your agent restarts to use the change. If it is writing a reply, Logos waits for it to finish first; its memory and chats are kept.'] }));
      if (c.apply && ['waiting', 'restarting'].includes(c.apply.state)) followCal(c.agent, c.apply);
    }
    calLocked = !!c.locked;
    if (!calPoll) { calSw.input.checked = !!c.value; calSw.input.disabled = calLocked; }
    return calRow;
  }
  async function setCalendar(agent, on) {
    calSw.input.disabled = true;
    calNote.textContent = 'Saving…';
    const r = await api(`/api/v2/agents/${encodeURIComponent(agent)}/settings`, { method: 'PUT', body: { mail_calendar: on } }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { calSw.input.checked = !on; calSw.input.disabled = false; calNote.textContent = d.message || 'Not saved: Logos did not answer.'; return; }
    restartCal(agent, 0);
  }
  async function restartCal(agent, tries) {
    calPoll = null;
    const r = await api(`/api/v2/agents/${encodeURIComponent(agent)}/settings/apply`, { method: 'POST' }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    if (!alive) return;
    if (r && r.status === 202) { followCal(agent, d); return; }
    if (r && r.status === 409 && d.error === 'busy' && tries < 30) {      // another agent restarting: one at a time
      calNote.textContent = 'Saved. Another agent is restarting; yours follows in a moment.';
      calPoll = setTimeout(() => restartCal(agent, tries + 1), 10000);
      return;
    }
    calSw.input.disabled = false;
    calNote.textContent = d.error === 'stopped' ? 'Saved. Your agent is stopped: it uses this once it is started again.'
      : 'Saved. Your agent uses it when it next restarts.';
  }
  function followCal(agent, job) {
    const running = ['waiting', 'restarting'].includes(job.state);
    calSw.input.disabled = running || calLocked;
    calNote.textContent = running ? `Saved. Applies in about a minute: ${job.state === 'waiting' ? 'your agent finishes its reply, then restarts' : 'your agent is restarting'}.`
      : job.state === 'done' ? 'Done: your agent uses it now.' : job.state === 'failed' ? (job.message || 'The restart did not work. Your choice is saved.') : '';
    calPoll = null;
    if (running && alive) {
      calPoll = setTimeout(async () => {
        const next = await getJSON(`/api/v2/agents/${encodeURIComponent(agent)}/settings/apply`).catch(() => job);
        if (alive) followCal(agent, next);
      }, 3000);
    }
  }

  load();
  return () => { alive = false; clearTimeout(timer); clearTimeout(calPoll); };
}

// The house speaker (Voice V1.2; reworked 28 Nov: settings, not a status page). For each agent the person may
// use: the languages it speaks there, each on or off (one at least: a language that is off is answered in
// the agent's main one), and each language's voice, shown with ▶ and "Change", which opens the full list
// grouped by language in a sheet (phone) or a dialog (desktop). How the speaker is doing is one small line.
const LANG_NAMES = { en: 'English', fr: 'French' };
function speaker(body) {
  let alive = true, playing = null, data = null;
  const player = new Audio();
  const msg = h('p', { class: 'when', role: 'status' });
  const top = slot();
  const box = slot(loading('rows', 3));
  body.replaceChildren(blocks({ cls: 'speaker-page' },
    intro({ title: 'Speaker', short: 'Each agent’s languages and voice at the house speaker, and its button.',
      more: 'Each agent answers the house speaker in the languages switched on here, in the voice chosen for each. A change applies from its next answer. The speaker’s button is set for the whole household.' }),
    ...top.nodes, ...box.nodes, speakerButtonGroup(), msg));
  const urls = {};
  const stop = () => { player.pause(); if (playing) { playing.replaceChildren(icon(ICONS.play)); playing.setAttribute('aria-label', playing.dataset.label); } playing = null; };
  player.addEventListener('ended', stop);
  async function play(btn, voice, note = msg) {
    if (playing === btn) { stop(); return; }
    stop(); note.textContent = '';
    btn.disabled = true;
    try {
      if (!urls[voice]) {
        const r = await api(`/api/v2/speaker/sample?voice=${encodeURIComponent(voice)}`);
        if (!r.ok) { const d = await r.json().catch(() => ({})); note.textContent = d.message || 'The sample could not be played just now.'; return; }
        urls[voice] = URL.createObjectURL(await r.blob());
      }
      if (!alive) return;
      player.src = urls[voice]; await player.play();
      playing = btn; btn.replaceChildren(icon(ICONS.stop)); btn.setAttribute('aria-label', 'Stop the sample');
    } catch (e) { note.textContent = 'The sample could not be played just now.'; } finally { btn.disabled = false; }
  }
  const playBtn = (v, note) => {
    const label = `Play a sample of ${v.name}`;
    const btn = h('button', { type: 'button', class: 'icon-btn voice-play', 'aria-label': label, 'data-label': label, title: 'Play a sample',
      onclick: () => play(btn, v.id, note) }, icon(ICONS.play));
    return btn;
  };
  const keyOf = (lang) => (lang === 'fr' ? ['voice_fr', 'default_fr'] : ['voice', 'default']);
  // The full list for one language, as radio buttons, each with its sample.
  function choiceList(a, voices, lang, note, after) {
    const [key, def] = keyOf(lang), usual = a[def];
    return h('div', { class: 'settings-choices voice-list', role: 'radiogroup', 'aria-label': `${a.display_name}: ${lang === 'fr' ? 'French voice' : 'voice'}` },
      voices.map((v) => h('div', { class: 'voice-row' },
        h('label', { class: 'appearance-mode choice' },
          h('input', { type: 'radio', name: `voice-${lang}-${a.name}`, value: v.id, checked: v.id === a[key], onchange: async () => {
            const r = await api(`/api/v2/agents/${a.name}/speaker-voice`, { method: 'PUT', body: { [key]: v.id === usual ? '' : v.id } }).catch(() => null);
            note.textContent = r && r.ok ? `Saved: ${a.display_name} speaks${lang === 'fr' ? ' French' : ''} as ${v.name} from its next answer.` : 'That could not be saved just now.';
            if (r && r.ok) { a[key] = v.id; after(); }
          } }),
          h('span', {}, h('strong', {}, v.name), h('span', { class: 'when' }, `${v.accent} ${v.who}${v.id === usual ? ' · its usual voice' : ''}`))),
        playBtn(v, note))));
  }
  // One language's sheet (3 Dec: rows of one shape): whether the agent speaks it (a switch; the last one on stays on),
  // then every voice, grouped by language, each with its sample.
  function picker(a, first, redraw) {
    const note = h('p', { class: 'when appearance-note', role: 'status' });
    const lang = (data.installed || []).find((l) => l.code === first) || { code: first, name: LANG_NAMES[first] || first };
    const on = a.languages || ['en'];
    const isOn = on.includes(first);
    const sw = toggle({ id: `lang-${a.name}-${first}`, label: `${a.display_name} speaks ${lang.name}`, checked: isOn, disabled: isOn && on.length === 1,
      onChange: async (want, e) => {
        e.target.disabled = true;
        const next = want ? [...(a.languages || ['en']), first] : (a.languages || ['en']).filter((c) => c !== first);
        if (!await setLanguages(a, next, note)) e.target.checked = !want;
        const now = a.languages || ['en'];
        e.target.disabled = now.includes(first) && now.length === 1;
        redraw();
      } });
    const groups = (data.installed || []).map((l) => {
      const voices = (data.voices || []).filter((v) => (v.lang || 'en') === l.code);
      return h('section', { class: 'pick-group', 'aria-label': l.name, 'data-lang': l.code }, h('h3', { class: 'label' }, l.name),
        choiceList(a, voices, l.code, note, redraw));
    });
    sheet({ title: `${a.display_name}'s voice`, body: [h('div', { class: 'st-list speaker-lang-switch' },
      setRow({ title: `Speaks ${lang.name}`, short: on.length === 1 && isOn ? 'At least one language stays on.' : 'Off: answered in its main language.', labelFor: sw.input.id, control: sw })),
    note, ...groups], onClose: stop });
    const at = document.querySelector(`.pick-group[data-lang="${first}"]`);
    if (at && first !== 'en') at.scrollIntoView({ block: 'start' });
  }
  async function setLanguages(a, on, note) {
    const off = (data.installed || []).map((l) => l.code).filter((c) => !on.includes(c));
    const r = await api(`/api/v2/agents/${a.name}/speaker-languages`, { method: 'PUT', body: { off } }).catch(() => null);
    if (r && r.ok) { a.languages = (await r.json()).languages; note.textContent = 'Saved: from its next answer.'; return true; }
    const d = r ? await r.json().catch(() => ({})) : {};
    note.textContent = d.message || 'That could not be saved just now.';
    return false;
  }
  function addLanguage(a) {
    const more = data.more || [];
    const admin = isAdmin();
    sheet({ title: 'Add a language', body: [
      h('p', { class: 'when' }, `${a.display_name} can speak every language listed under it: switch one on there. `
        + 'The speech to text understands these too, but Logos has no voice for them yet:'),
      h('div', { class: 'rows' }, more.map((l) => h('div', { class: 'row-item lang-more' }, h('strong', {}, l.name),
        h('span', { class: 'when' }, 'Needs a voice installed first')))),
      admin ? h('p', { class: 'when' }, 'To add one: a Piper voice for it in the speaker voices image (infra/tts/Dockerfile) and gateway/tts.py, then rebuild the image. It then shows here with its own switch.')
        : h('p', { class: 'empty-ask' }, `Ask ${adminName()} to add a voice for one.`),
    ] });
  }
  // An agent: a group of its own, one row a language (its voice, or that it is off), More languages last.
  function agentCard(a) {
    const card = group(a.display_name, { cls: 'speaker-agent', label: `${a.display_name}'s voice` });
    const note = h('p', { class: 'when appearance-note', role: 'status' });
    function draw() {
      const on = a.languages || ['en'];
      const status = [a.speaks ? 'Answers the speaker' : 'Not on the speaker yet: this is how it will sound',
        a.shared ? 'shared' : '', a.last_used ? `last answered ${when(a.last_used).toLowerCase()}` : ''].filter(Boolean).join(' · ');
      const main = on[0];
      const rows = (data.installed || []).map((l) => {
        const [key] = keyOf(l.code);
        const v = (data.voices || []).find((x) => x.id === a[key]) || { id: a[key], name: a[key], accent: '', who: '' };
        const isOn = on.includes(l.code);
        return setRow({ title: l.name, short: isOn ? `${v.accent || ''} ${v.who || ''}`.trim() || 'Its voice' : `Off: answered in ${LANG_NAMES[main] || main} instead`,
          cls: `speaker-lang${isOn ? '' : ' off'}`, attrs: { 'data-lang': l.code },
          control: valueButton({ value: isOn ? v.name : 'Off', label: `${a.display_name}'s ${l.name} voice`, cls: 'voice-change', onOpen: () => picker(a, l.code, draw) }) });
      });
      const hnote = h('p', { class: 'when st-hnote speaker-status' }, status);
      const head = card.querySelector('.st-h');
      for (const old of card.querySelectorAll('.speaker-status')) old.remove();
      head.after(hnote);
      card.list.replaceChildren(...rows, ...(a.shared ? [setRow({ title: 'Shared', short: 'Either of you can change it.', cls: 'speaker-shared' })] : []),
        openRow({ title: 'More languages', short: 'Those Logos has no voice for yet', cls: 'speaker-add', onOpen: () => addLanguage(a) }));
      if (!note.isConnected) card.append(note);
    }
    draw();
    return card;
  }
  function serviceLine(d) {
    if (d.on) return group('House speaker', setRow({ title: 'Speaker voices', short: 'On', cls: 'speaker-service' }));
    return block('speaker-off', emptyState({ icon: 'speaker', heading: d.problem ? 'The speaker voices are not working' : 'The speaker voices are off',
      text: d.problem || 'Home Assistant reads answers in its own voice until they are switched on. What you choose here is kept for then.',
      action: { label: 'How to turn them on', admin: true, ask: 'to switch them on', onclick: (e) => {
        e.target.replaceWith(h('p', { class: 'when' }, 'On the Logos machine, put TTS_BIND=<its address on the home network> in ~/.config/logos/speaker, then restart the household agent (docs/voice.md).'));
      } } }));
  }
  getJSON('/api/v2/speaker').then((d) => {
    if (!alive) return;
    data = { installed: [{ code: 'en', name: 'English' }, { code: 'fr', name: 'French' }], more: [], ...d };
    const agents = d.agents || [];
    top.fill(serviceLine(data));
    if (!agents.length) { box.fill(emptyState({ icon: 'agents', heading: 'You have no agents yet', action: { admin: true, ask: 'for one', label: 'People', href: '#/people' } })); return; }
    box.fill(...agents.map((a) => agentCard({ languages: ['en', 'fr'], ...a })));
  }).catch(() => box.fill(h('p', { class: 'none' }, 'The voices could not be loaded just now.')));
  return () => { alive = false; stop(); Object.values(urls).forEach((u) => URL.revokeObjectURL(u)); };
}

// Sites the agents may reach (E6; its own page since 28 Nov, Greg: "weird to see without paging, as that's
// going to become a lot over time"). By agent, a group each; a search; ten rows each, then "Show more". 3 Dec (Greg:
// lists one line each): a site opens its details, where it can be taken away or a Deny lifted early; "Add a site"
// adds one by hand (the server checks it as it checks an answer).
const SITES_PAGE = 10;
function sitesPage(body) {
  let alive = true, data = null, query = '';
  const shown = {};                    // agent -> how many rows are unfolded
  const msg = h('p', { class: 'when', role: 'status' });
  const list = slot(loading('rows', 3));
  const search = h('input', { type: 'search', placeholder: 'Search sites', 'aria-label': 'Search sites', autocomplete: 'off',
    oninput: (e) => { query = e.target.value.trim().toLowerCase(); draw(); } });
  body.replaceChildren(blocks({ cls: 'sites-page' },
    intro({ title: 'Sites', short: 'What the agents may reach beyond Logos itself.',
      more: 'What the agents may reach beyond Logos itself. An agent asks its people when a site is refused; they choose Allow once, Always allow or Deny.' }),
    h('div', { class: 'sites-tools st-span-narrow' }, h('label', { class: 'set-search st-search' }, icon(ICONS.search), search)), ...list.nodes, msg));
  const site = (e) => (Number(e.port) === 443 ? e.host : `${e.host}:${e.port}`);
  const until = (e) => new Date(e.until * 1000).toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  const post = async (path, body2) => {
    const r = await api(path, { method: 'POST', body: body2 }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    msg.textContent = r && r.ok ? '' : (out.message || 'That did not work just now.');
    if (r && r.ok) load();
    return r && r.ok;
  };
  const WHAT = { always: 'Always allowed', once: 'Allowed once', deny: 'Denied' };
  const status = (kind, e) => (kind === 'always' ? `${WHAT[kind]}${e.by ? ` · by ${e.by}` : ''}` : `${WHAT[kind]} · until ${until(e)}`);
  // One site's details: what is allowed, and Remove (or Lift, for a Deny of your own agent).
  function details(a, kind, e) {
    let close = null;
    const act = kind === 'deny'
      ? (a.yours ? actionRow({ title: 'Lift the deny', short: 'The agent may ask again.', label: 'Lift', btnAttrs: { 'aria-label': `Lift the deny on ${site(e)} for ${a.display_name}` },
        onClick: async (ev) => { ev.target.disabled = true; if (await post(`/api/v2/network-sites/${encodeURIComponent(a.name)}/undeny`, { host: e.host, port: e.port })) close(); else ev.target.disabled = false; } }) : null)
      : actionRow({ title: 'Remove', short: `${a.display_name} asks again next time.`, label: 'Remove', danger: true, btnAttrs: { 'aria-label': `Remove ${site(e)} from ${a.display_name}` },
        onClick: async (ev) => { ev.target.disabled = true; if (await post(`/api/v2/network-sites/${encodeURIComponent(a.name)}/remove`, { host: e.host, port: e.port })) close(); else ev.target.disabled = false; } });
    close = sheet({ title: site(e), body: h('div', { class: 'st-details' }, h('p', { class: 'when' }, `${a.display_name} · ${status(kind, e)}`),
      act ? h('div', { class: 'st-list' }, act) : '') });
  }
  function addSite(a) {
    const input = h('input', { type: 'text', placeholder: 'example.org', 'aria-label': `A site ${a.display_name} may always reach`,
      autocomplete: 'off', autocapitalize: 'none', spellcheck: 'false' });
    const note = h('p', { class: 'when', role: 'status' });
    let close = null;
    close = sheet({ title: 'Add a site', body: h('form', { class: 'mail-add site-add st-form', onsubmit: async (e) => {
      e.preventDefault();
      const [host, port] = input.value.trim().replace(/^https?:\/\//, '').replace(/\/.*$/, '').split(':');
      if (!host) return;
      if (await post(`/api/v2/network-sites/${encodeURIComponent(a.name)}/add`, { host, port: Number(port) || 443 })) close(); else note.textContent = msg.textContent;
    } }, h('p', { class: 'when' }, `${a.display_name} may always reach it.`), h('div', { class: 'row' }, input, h('button', { type: 'submit', class: 'btn quiet small' }, 'Add')), note) });
    setTimeout(() => input.focus(), 0);
  }
  function agentBlock(a) {
    const rows = [...a.always.map((e) => ['always', e]), ...a.once.map((e) => ['once', e]), ...a.deny.map((e) => ['deny', e])]
      .filter(([, e]) => !query || site(e).toLowerCase().includes(query));
    const n = shown[a.name] || SITES_PAGE;
    const counts = `${a.always.length + a.once.length} allowed${a.deny.length ? `, ${a.deny.length} denied` : ''}`;
    const line = ([kind, e]) => openRow({ title: site(e), short: status(kind, e), cls: `site-row site-${kind}`, onOpen: () => details(a, kind, e) });
    return group(`${a.display_name} · ${counts}`, { cls: 'site-agent', label: a.display_name, attrs: { 'data-agent': a.name } },
      ...(rows.length ? rows.slice(0, n).map(line) : [setRow({ title: query ? 'No site matches' : 'Only Logos itself', cls: 'site-none' })]),
      rows.length > n ? actionRow({ title: `${Math.min(rows.length - n, SITES_PAGE * 3)} more`, short: `${n} of ${rows.length} shown`, label: 'Show',
        btnCls: 'sites-more', onClick: () => { shown[a.name] = n + SITES_PAGE * 3; draw(); } }) : null,
      a.yours && !query ? actionRow({ title: 'Add a site', short: `${a.display_name} may always reach it.`, label: 'Add', btnCls: 'site-add-open', onClick: () => addSite(a) }) : null);
  }
  function draw() {
    if (!data) return;
    const agents = data.agents || [];
    if (!agents.length) { list.fill(emptyState({ icon: 'globe', heading: 'No agents of yours ask for sites' })); return; }
    list.fill(...agents.map(agentBlock));
  }
  async function load() {
    try { data = await getJSON('/api/v2/network'); } catch (e) { list.fill(h('p', { class: 'none' }, 'The sites could not be loaded just now.')); return; }
    if (!alive) return;
    draw();
  }
  load();
  return () => { alive = false; };
}
// "7 allowed, 2 denied": the summary on the Sites row (Settings › Agents, and People).
export async function sitesSummary() {
  const n = await getJSON('/api/v2/network');
  const agents = n.agents || [];
  if (!agents.length) return null;
  const allowed = agents.reduce((t, a) => t + (a.always || []).length + (a.once || []).length, 0);
  const denied = agents.reduce((t, a) => t + (a.deny || []).length, 0);
  return `${allowed} allowed${denied ? `, ${denied} denied` : ''}`;
}

// Your voice (Voice VO.2): about 25 seconds of reading (the whole text; the recorder stops by itself at 45 s) makes a voice print, so the house speaker can tell who
// is speaking (Home answers for you; your own agent answers only you). Then test it (you, and someone else), check it
// against what the speaker itself heard, or delete it. Logos keeps numbers describing the voice, never the recording.
function yourVoice(body) {
  let alive = true, mode = 'enrol', add = false, rulesOf = null;
  const status = h('p', { class: 'when', role: 'status' });
  const introBox = h('div', {}, loading('rows', 2));
  const printBox = h('div', { class: 'voiceprint-now' });
  const stateNote = h('p', { class: 'when', role: 'status' });
  const testNote = h('p', { class: 'when appearance-note', role: 'status' });
  const heardList = h('div', { class: 'voiceprint-heard' });
  const prompt = h('blockquote', { class: 'voiceprint-prompt' });
  const what = h('p', { class: 'when' });
  const rec = createRecorder({ agent: '', raw: true, maxSeconds: 45, say: (t) => { status.replaceChildren(t || ''); },
    onWords: () => {}, onAudio: (blob) => upload(blob) });
  const label = (t) => { rec.mic.setAttribute('aria-label', t); rec.mic.title = t; };
  // The recorder (3 Dec: text on demand): what to read and the microphone, shown once Record (or a test) is pressed.
  const recForm = h('div', { class: 'st-form voiceprint-rec', hidden: true }, what, prompt,
    h('form', { class: 'voiceprint-form', onsubmit: (e) => e.preventDefault() }, rec.mic, rec.bar));
  const showRec = () => { recForm.hidden = false; };
  const recordRow = actionRow({ title: 'Record my voice', short: 'About 25 seconds of reading aloud.', label: 'Record', cls: 'voiceprint-record',
    onClick: () => { showRec(); rec.mic.focus(); } });
  // Testing uses the same microphone: the next recording is scored instead of added.
  const testWith = (m, text) => { mode = m; testNote.textContent = text; showRec(); rec.start(); };
  const testBox = group('Test it', { label: 'Test it', after: testNote },
    actionRow({ title: 'Your own voice', short: 'Say anything for five seconds, then tap ■.', label: 'Test', btnAttrs: { 'aria-label': 'Test: me' },
      onClick: () => testWith('me', 'Listening for you…') }),
    actionRow({ title: 'Someone else', short: 'Hand it over: they say anything.', label: 'Test', btnAttrs: { 'aria-label': 'Test: someone else' },
      onClick: () => testWith('other', 'Hand it over: someone else, say anything…') }));
  const speakerBox = group('At the house speaker', { label: 'At the house speaker', list: heardList },
    actionRow({ title: 'What it heard', short: 'In the last 30 minutes, newest first.', label: 'Check', btnAttrs: { 'aria-label': 'Check what it heard' },
      more: 'What the speaker heard in the last 30 minutes, newest first. To help it learn sooner: "That was me" adds one, "Not me" takes out one that was not you.',
      onClick: () => heard() }));
  const checkRow = heardList.firstChild;
  const peopleBox = group('Everyone\'s voice', { label: 'Everyone\'s voice' });
  const learnBox = h('section', { class: 'st-block', 'aria-label': 'Help the speaker learn' });
  const wakeBox = h('section', { class: 'st-block', 'aria-label': 'Wake words', hidden: true });
  const deleteBox = group('Delete', { label: 'Delete your voice print' },
    actionRow({ title: 'Delete my voice print', label: 'Delete', danger: true, btnAttrs: { 'aria-label': 'Delete my voice print' },
      keep: 'The house speaker stops recognising you until you record again.',
      onClick: async () => {
        if (!await ask({ title: 'Delete your voice print?', text: 'The house speaker will no longer recognise you. You can record it again at any time.', yes: 'Delete', danger: true })) return;
        const r = await api('/api/v2/voiceprint', { method: 'DELETE' }).catch(() => null);
        status.textContent = r && r.ok ? 'Your voice print was deleted.' : 'It could not be deleted just now.';
        if (r && r.ok) { testNote.textContent = ''; heardList.replaceChildren(checkRow); showPrint({ summary: null }); }
      } }));
  testBox.hidden = speakerBox.hidden = deleteBox.hidden = peopleBox.hidden = true;
  body.replaceChildren(blocks({ cls: 'voice-page' },
    h('section', { class: 'voice-intro', 'aria-label': 'Your voice' }, introBox),
    group('Your voice print', { label: 'Your voice print', list: printBox, after: stateNote }),
    group('Record', { label: 'Record', after: [recForm, status] }, recordRow),
    testBox, speakerBox, learnBox, peopleBox, wakeBox, deleteBox));
  const learn = voiceLearn(learnBox, wakeBox, { onPrint: (summary) => showPrint({ summary }) });
  const quality = (q) => (q ? `I heard ${Number(q.speech || 0).toFixed(1)} s of speech${q.clipped ? ', too loud' : ''}, ${Number(q.snr || 0) >= 15 ? 'clean' : 'a little noisy'} (${Math.round(q.snr || 0)} dB).` : '');
  function showPrint(d) {
    const s = d.summary;
    testBox.hidden = speakerBox.hidden = deleteBox.hidden = !s;
    if (!s) {
      printBox.replaceChildren(setRow({ title: 'No voice print yet', short: 'Record one below.', cls: 'voiceprint-state' }));
      what.textContent = `Tap the microphone and read all of this aloud (about ${d.seconds || 25} seconds; it stops by itself at 45), then tap ■. A quiet room is best.`;
      recordRow.querySelector('.st-title').textContent = 'Record my voice';
      add = false; label('Record my voice');
      return;
    }
    const own = s.own ? `Your own samples score ${s.own[0].toFixed(2)} to ${s.own[1].toFixed(2)}.` : '';
    const others = s.others ? ` ${s.others} other voices score at most ${Number(s.others_top).toFixed(2)}.` : '';
    const pr = s.progress || { labelled: 0, window: 0, hits: 0, held: 0, missing: [] };
    const rules = rulesOf || { rate: 0.99, window: 50, samples: 50, days: 3 };
    const times = (n) => `${n} time${n === 1 ? '' : 's'}`;
    const lastN = pr.window ? `it would have recognised you ${pr.hits} of the last ${times(pr.window)}` : 'it has not tested itself yet';
    const speakerNeeds = s.speaker_threshold != null ? ` At the speaker it needs ${Number(s.speaker_threshold).toFixed(2)}.` : '';
    // VO.3 (Greg, 28 Nov): it learns first, from the speaker itself, and only recognises you once it is sure.
    const active = s.state === 'active';
    const pct = Math.round(rules.rate * 100);
    // The numbers, for whoever wants them: under ⓘ (the side panel on a desktop).
    const details = h('div', { class: 'voiceprint-details' },
      h('p', {}, `${s.samples} samples: ${s.samples - s.speaker} from your recording, ${s.speaker} from the speaker (${pr.labelled} when you called your agent, on ${pr.days || 0} day${pr.days === 1 ? '' : 's'}).`
        + `${pr.held ? ` ${pr.held} did not sound like you and were held back.` : ''}`),
      active ? '' : h('p', {}, `It switches on with ${rules.samples} recordings from the speaker on ${rules.days} different days, `
        + `recognising you in ${Math.round(rules.rate * 100)}% of the last ${rules.window}, and never taking anyone else for you.`
        + `${pr.missing && pr.missing.length ? ` Still needed: ${pr.missing.join('; ')}.` : ''}`),
      h('p', {}, `${own}${others} It needs ${s.threshold.toFixed(2)} for a recording here${s.tested_others ? ` (raised by ${s.tested_others} other voice${s.tested_others === 1 ? '' : 's'} you let it hear)` : ''}.${speakerNeeds}`));
    // Where it is stays in view (and, while it learns, what that means for privacy); the long words go under ⓘ.
    printBox.replaceChildren(
      active
        ? setRow({ title: 'Recognising you', cls: 'voiceprint-state', short: pr.window ? `Recognised you ${pr.hits} of the last ${times(pr.window)} at the speaker.` : 'The house speaker knows your voice.',
          more: [`The house speaker knows your voice: ${lastN} at the speaker.`,
            'Your own agent answers only you there, and Home knows it is you who asked. If it gets worse, it goes back to learning and tells you.', details] })
        : setRow({ title: 'Learning your voice', cls: 'voiceprint-state', short: `${pr.labelled} recording${pr.labelled === 1 ? '' : 's'} from the speaker; it switches on at ${pct}%.`,
          keep: 'Until it switches on, your agent answers anyone, and nothing private is said out loud.',
          more: [`${pr.labelled} recording${pr.labelled === 1 ? '' : 's'} from the speaker, ${lastN}. It switches on at ${pct}%.`,
            'Just use the speaker as usual: every time you call your own agent by its name it learns a little more, from different distances and days. '
            + 'Until it switches on, your agent answers anyone who says its name, and nothing private is said out loud. It tells you when it switches on.', details] }),
      ...(active || pr.window ? [actionRow({ title: 'Start learning again', short: 'Until it is sure of you again.', label: 'Start again',
        btnAttrs: { 'aria-label': 'Start learning again' }, onClick: async () => {
          if (!await ask({ title: 'Start learning again?', text: 'The speaker stops recognising you until it has tested itself again. What it has learned is kept.', yes: 'Start again' })) return;
          const r = await api('/api/v2/voiceprint/state', { method: 'POST', body: { state: 'learning' } }).catch(() => null);
          const got = r ? await r.json().catch(() => ({})) : {};
          stateNote.textContent = r && r.ok ? 'It is learning your voice again.' : 'That did not work just now.';
          if (r && r.ok) showPrint({ summary: got.summary });
        } })] : []));
    what.textContent = 'Recording again adds to your voice print: a different room or distance helps.';
    recordRow.querySelector('.st-title').textContent = 'Record more of my voice';
    add = true; label('Record more of my voice');
  }
  async function load() {
    const d = await getJSON('/api/v2/voiceprint').catch(() => null);
    if (!alive) return;
    if (!d) { introBox.replaceChildren(h('p', { class: 'none' }, 'Your voice could not be loaded just now.')); return; }
    rulesOf = d.rules || rulesOf;
    if (d.admin) people();
    learn.load(d.admin);
    // What is kept, and that a recording could fool it, are never folded away (privacy): two short lines in view.
    introBox.replaceChildren(intro({ title: 'Your voice', short: 'The house speaker learns to tell who is speaking.',
      keep: ['Logos keeps numbers describing your voice, never the recording. Only you can see, change or delete it.',
        'It is a strong hint, not a lock: a recording of your voice could fool it.'],
      more: ['Logos learns to tell who is speaking at the house speaker from their voice. Once it is sure it is you, Home answers for you ("what\'s on today?" is your day), and your own agent answers only you.',
        'Logos keeps numbers that describe your voice (a voice print), never the recording. Only you can see, change or delete yours. It is a strong hint, not a lock: a recording of your voice could fool it.'] }),
    ...(d.on ? [] : [h('p', { class: 'none' }, 'Speech to text for the house speaker is not switched on on this Logos yet.')]));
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
    heardList.replaceChildren(checkRow, loading('rows', 1));
    const d = await getJSON('/api/v2/voiceprint/heard').catch(() => ({ heard: [] }));
    if (!alive) return;
    const rows = d.heard || [];
    if (!rows.length) { heardList.replaceChildren(checkRow, setRow({ title: 'Nothing heard', short: d.problem || 'Nothing at the speaker in the last 30 minutes.', cls: 'voiceprint-heard-none' })); return; }
    heardList.replaceChildren(checkRow, ...rows.map((r) => {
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
  async function people() {
    const d = await getJSON('/api/v2/voiceprint/people').catch(() => null);
    if (!alive || !d || !(d.people || []).length) return;
    peopleBox.hidden = false;
    peopleBox.list.replaceChildren(...d.people.map((p) => setRow({ title: p.display_name, cls: 'voiceprint-person',
      short: `${p.state === 'active' ? 'Recognising' : 'Learning'} · ${p.labelled} from the speaker · ${p.window ? `${p.hits} of the last ${p.window}` : 'not tested yet'}` })));
  }
  load();
  return () => { alive = false; rec.destroy(); learn.destroy(); };
}
// What each row says it is set to now, and whether something there is wrong: {value, problem}. A promise
// where it has to be asked for. "Not set up yet" is not a problem; broken is (28 Nov).
function statusOf(id, state) {
  const v = (value, problem = null) => ({ value, problem });
  if (id === 'appearance') {
    const { look, mode } = currentLook();
    const name = (LOOKS.find((l) => l.id === look) || {}).name || look;
    return v(`${{ glass: 'Glass', hud: 'HUD', warm: 'Warm' }[look] || name} · ${{ dark: 'Dark', light: 'Light', auto: 'Auto' }[mode] || mode}`);
  }
  if (id === 'home') return v(HOME_SAYS[phoneMode()]);
  if (id === 'matrix') return v(state.me.matrix_id ? (mx.saved() ? 'Connected' : 'Not connected') : '');
  if (id === 'notifications') return push.status().then((st) => (st === 'on'
    ? v(Number(getPref('notify_mute_until', 0)) > Date.now() / 1000 ? 'Paused' : getPref('alerts', 'who') === 'private' ? 'On · private' : 'On')
    : st === 'blocked' ? v('Blocked', 'Phone alerts are blocked in this browser') : v(st === 'unsupported' ? '' : 'Off')));
  if (id === 'email') return getJSON('/api/v2/mail').then((d) => {
    const b = d.mailboxes || [];
    const failed = b.filter((m) => m.health && m.health.error);
    const value = b.length > 1 ? `${b.length} mailboxes` : b.length ? ({ gmail: 'Gmail', outlook: 'Outlook' }[b[0].kind] || 'Connected') : 'Not connected';
    return v(failed.length ? 'Not refreshing' : value, failed.length ? `Email: ${failed[0].address || 'a mailbox'} is not refreshing` : null);
  });
  if (id === 'metrics') return getJSON('/api/v2/metrics').then((d) => v(d.enabled ? 'On' : 'Off'));
  if (id === 'speaker') return getJSON('/api/v2/speaker').then((d) => {
    const a = (d.agents || []).find((x) => x.speaks) || (d.agents || [])[0];
    const name = a ? ((d.voices || []).find((x) => x.id === a.voice) || {}).name || '' : '';
    return d.problem ? v('Not working', 'The speaker voices are not working') : v(name);
  });
  if (id === 'voice') return getJSON('/api/v2/voiceprint').then((d) => v(!d.enrolled ? 'Not set up' : (d.summary || {}).state === 'active' ? 'Recognising' : 'Learning'));
  if (id === 'words') return householdWordsSummary().then((t) => v(t));
  if (id === 'quick') return quickCommandsSummary().then((t) => v(t));
  if (id === 'calendar') return energySummary().then((t) => v(t ? `Energy budget ${t}` : ''));
  if (id === 'households') return householdsSummary().then((t) => v(t));
  if (id === 'updates') return getJSON('/api/v2/updates?check=1').then((d) => {
    const n = ((d.plan || {}).commits || []).length;
    return n ? v(`${n} waiting`, `${n} update${n === 1 ? '' : 's'} waiting`) : v('Up to date');
  });
  return v('');
}

function row({ href, name, glyph, value, current, cls = '', dot = null }) {
  const val = h('span', { class: 'set-value' });
  Promise.resolve(value).then((s) => {
    const text = typeof s === 'string' ? s : (s || {}).value || '';
    val.textContent = text;
    if (/\d+ waiting|to install|Not connected|Off|Blocked|Not working|Not refreshing|Not running|Unplugged/.test(text)) val.classList.add('attention');
  }).catch(() => {});
  return h('a', { href, class: `set-row${cls}`, 'aria-current': current ? 'page' : null },
    h('span', { class: 'set-icon' }, dot || icon(ICONS[glyph])), h('span', { class: 'set-name' }, name), val,
    h('span', { class: 'set-chevron' }, icon(ICONS.chevron)));
}

// "Needs attention" (28 Nov, after Home Assistant's repairs card): only when something is wrong. Each line
// opens its page; Dismiss hides that line for a day.
const DISMISSED = 'logos.settings.dismissed';
const DAY = 86400000;
function dismissed() {
  try { return JSON.parse(localStorage.getItem(DISMISSED) || '{}'); } catch (e) { return {}; }
}
function dismiss(key) {
  const d = dismissed();
  d[key] = Date.now();
  for (const k of Object.keys(d)) if (Date.now() - d[k] > DAY) delete d[k];
  try { localStorage.setItem(DISMISSED, JSON.stringify(d)); } catch (e) { /* shown again next time */ }
}
function attentionCard(problems) {
  const card = h('section', { class: 'card set-attention', 'aria-label': 'Needs attention', hidden: true });
  const items = [];
  const draw = () => {
    const gone = dismissed();
    const live = items.filter((p) => !(gone[p.key] && Date.now() - gone[p.key] < DAY));
    card.hidden = !live.length;
    card.replaceChildren(h('h2', { class: 'set-attention-title' }, icon(ICONS.alert), 'Needs attention'),
      ...live.map((p) => h('div', { class: 'set-attention-row' },
        h('a', { href: p.href, class: 'set-attention-link' }, h('span', {}, p.text), icon(ICONS.chevron)),
        h('button', { type: 'button', class: 'linkish set-dismiss', 'aria-label': `Dismiss "${p.text}" for a day`,
          onclick: () => { dismiss(p.key); draw(); } }, 'Dismiss'))));
  };
  for (const p of problems) {
    Promise.resolve(p).then((got) => {
      for (const one of [got].flat()) if (one && one.text) items.push(one);
      draw();
    }).catch(() => {});
  }
  return card;
}

// The Agents group: one row per agent you may use, in the words the Agents screen uses for its state.
function agentsGroup(agentsP, sitesP, id = null) {
  const sec = h('section', { class: 'set-group', 'aria-label': 'Agents' }, h('h2', { class: 'set-group-title' }, 'Agents'), loading('rows', 2));
  Promise.all([agentsP, sitesP.catch(() => null)]).then(async ([d, sites]) => {
    const agents = (d && d.agents) || [];
    if (!agents.length && !sites) { sec.remove(); return; }
    const mood = await moods(agents).catch(() => ({}));
    // About me (issue #99): your own agent's about-me.md, how you like to be answered, opened in the brain editor.
    const own = agents.find((a) => !a.shared);
    sec.replaceChildren(sec.firstChild, ...agents.map((a) => row({ href: `#/agents/${encodeURIComponent(a.name)}/settings`, name: a.display_name,
      dot: h('span', { class: `dot ${a.name}`, style: `background: var(--agent-${a.name}, var(--${a.name}, var(--accent)))` }),
      value: MOODS[mood[a.name]] || (a.running === false ? MOODS.off : a.model_up === false ? MOODS.unplugged : MOODS.asleep), cls: ' set-agent' })),
    ...(own ? [row({ href: `#/brain/${encodeURIComponent(own.name)}/about-me.md`, name: 'About me', glyph: 'user', value: 'How your agent answers you', cls: ' set-about-me' })] : []),
    ...(sites ? [row({ href: '#/settings/sites', name: 'Sites', glyph: 'globe', value: sites, cls: ' set-sites', current: id === 'sites' })] : []),
    ...(agents.length ? [row({ href: '#/settings/skills', name: 'Skills', glyph: 'doc', value: skillsSummary().catch(() => ''), cls: ' set-skills', current: id === 'skills' })] : []));
    const nav = sec.closest('.set-index');
    if (nav) { nav.searchAgents = agents; filterIndex(nav); }
  }).catch(() => sec.remove());
  return sec;
}

// The search at the top of the list: the pages whose name or value has the words (empty groups fold away), and under
// "In the pages" every row of every page that has them (settings-search.js), each opening its page at the row.
let lastQuery = '';
function filterIndex(nav) {
  if (!nav) return;
  const q = lastQuery.trim().toLowerCase();
  const hits = nav.querySelector('.set-hits');
  const found = q && nav.searchWith ? searchRows(q, searchEntries({ ...nav.searchWith, agents: nav.searchAgents || [] })) : [];
  if (hits) {
    hits.hidden = !found.length;
    hits.list.replaceChildren(...found.map((e) => h('a', { href: e.href, class: 'set-hit', onclick: (ev) => { ev.preventDefault(); openFound(e); } },
      h('span', { class: 'set-hit-title' }, e.title), h('span', { class: 'set-hit-path' }, e.path.join(' › ')))));
  }
  let any = false;
  for (const r of nav.querySelectorAll('.set-row, .set-profile')) {
    const hit = !q || r.textContent.toLowerCase().includes(q);
    r.hidden = !hit;
    any = any || hit;
  }
  for (const g of nav.querySelectorAll('.set-group:not(.set-hits)')) {
    g.hidden = !!q && ![...g.querySelectorAll('.set-row')].some((r) => !r.hidden);
  }
  for (const el of nav.querySelectorAll('.set-version')) el.hidden = !!q;
  const none = nav.querySelector('.set-nomatch');
  if (none) none.hidden = !q || any || found.length > 0;
}

function index(state, id, extra = {}) {
  const isAdmin = state.me.role === 'admin';
  const shown = (g) => SECTIONS.filter((s) => s.group === g && (!s.admin || isAdmin));
  const shownName = state.me.display_name || state.me.username;
  const group = (title, rows) => (rows.length ? h('section', { class: 'set-group', 'aria-label': title },
    h('h2', { class: 'set-group-title' }, title), ...rows) : '');
  const st = extra.status || {};
  const sectionRow = (s) => row({ href: `#/settings/${s.id}`, name: s.name, glyph: s.icon, value: st[s.id], current: s.id === id });
  const search = h('input', { type: 'search', placeholder: 'Search settings', 'aria-label': 'Search settings', autocomplete: 'off', value: lastQuery,
    oninput: (e) => { lastQuery = e.target.value; filterIndex(nav); },
    onkeydown: (e) => {
      if (e.key === 'Escape') { e.target.value = ''; lastQuery = ''; filterIndex(nav); }
      if (e.key === 'Enter') { const first = [...nav.querySelectorAll('.set-row')].find((r) => !r.hidden && r.href) || nav.querySelector('.set-hit'); if (first) first.click(); }
    } });
  const nav = h('nav', { class: 'set-index', 'aria-label': 'Settings' },
    h('label', { class: 'set-search' }, icon(ICONS.search), search,
      h('kbd', { class: 'set-kbd wide-only', 'aria-hidden': 'true' }, /Mac/.test(navigator.platform) ? '⌘K' : 'Ctrl K')),
    hitsGroup(),
    extra.attention || '',
    h('a', { href: '#/settings/account', class: 'set-profile', 'aria-current': id === 'account' ? 'page' : null },
      h('span', { class: 'set-avatar', 'aria-hidden': 'true' }, (shownName || '?').trim().charAt(0).toUpperCase()),
      h('span', { class: 'set-who' }, h('strong', {}, shownName),
        h('span', { class: 'when' }, `${state.me.username} · ${isAdmin ? 'Manages Logos' : 'Member'}`)),
      h('span', { class: 'set-chevron' }, icon(ICONS.chevron))),
    group('You', shown('You').map(sectionRow)),
    extra.agents || '',
    group('This device', shown('This device').map(sectionRow)),
    group('Logos', [...shown('Logos').map(sectionRow),
      ...(isAdmin ? ELSEWHERE.map((e) => row({ href: e.href, name: e.name, glyph: e.icon, cls: ' set-elsewhere' })) : [])]),
    h('p', { class: 'none set-nomatch', hidden: true }, 'No setting matches.'),
    h('section', { class: 'set-group set-end' },
      h('button', { type: 'button', class: 'set-row set-danger', onclick: () => { const b = document.querySelector('.logout-btn'); if (b) b.click(); } },
        h('span', { class: 'set-icon' }, icon(ICONS.logout)), h('span', { class: 'set-name' }, 'Sign out'))),
    versionLine(state));
  nav.searchWith = { sections: SECTIONS.filter((s) => !s.admin || isAdmin), admin: isAdmin, wide: matchMedia(WIDE).matches };
  filterIndex(nav);
  return nav;
}
function hitsGroup() {
  const list = h('div', { class: 'set-hits-list' });
  const sec = h('section', { class: 'set-group set-hits', 'aria-label': 'In the pages', hidden: true },
    h('h2', { class: 'set-group-title' }, 'In the pages'), list);
  sec.list = list;
  return sec;
}

// The end of the list, as in Element X: which Logos this is (the commit, and when it was made).
function versionLine(state) {
  const v = state.me.version || {};
  if (!v.commit) return '';
  const day = v.date ? new Date(v.date * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' }) : '';
  return h('p', { class: 'set-version' }, `Logos ${v.commit}${day ? ` · ${day}` : ''}`);
}

// Everything the list and its "Needs attention" card ask for, asked once.
function gather(state) {
  const isAdmin = state.me.role === 'admin';
  const status = {};
  for (const s of SECTIONS) if (!s.admin || isAdmin) status[s.id] = Promise.resolve(statusOf(s.id, state)).catch(() => ({ value: '' }));
  const agentsP = getJSON('/api/v2/agents').catch(() => null);
  const sitesP = sitesSummary();
  const fromRow = (id, href) => status[id] && status[id].then((s) => (s && s.problem ? { key: id, text: s.problem, href } : null));
  const problems = [
    fromRow('updates', '#/settings/updates'), fromRow('notifications', '#/settings/notifications'),
    fromRow('email', '#/settings/email'), fromRow('speaker', '#/settings/speaker'),
    // The AI computer off, and an agent that is not running.
    agentsP.then((d) => {
      const all = (d && d.agents) || [];
      const out = [];
      if (all.some((a) => a.model_up === false)) out.push({ key: 'model', text: 'The AI computer is off: the agents reply when it is back', href: isAdmin ? '#/models' : '#/chat' });
      for (const a of all.filter((x) => x.running === false)) out.push({ key: `agent-${a.name}`, text: `${a.display_name} is not running`, href: `#/agents/${encodeURIComponent(a.name)}/settings` });
      return out;
    }),
  ].filter(Boolean);
  return { status, agentsP, sitesP, problems };
}

export async function settingsView(root, [section, sub], state) {
  const isAdmin = state.me.role === 'admin';
  const known = SECTIONS.filter((s) => !s.admin || isAdmin);
  const wide = matchMedia(WIDE).matches;
  // A phone opens on the list; a wider screen opens on Look beside it. Old links still land
  // (#/settings/chat went under Look on 22 Nov).
  const id = known.some((s) => s.id === section) ? section : (section === 'chat' ? 'appearance' : (wide ? 'appearance' : null));
  const page = h('div', { class: `page settings${id ? '' : ' at-index'}` });
  const body = h('div', { class: 'settings-body' });
  let done = null;
  const sec = SECTIONS.find((s) => s.id === id);
  const listParts = () => {
    const g = gather(state);
    const attention = attentionCard(g.problems);
    return { status: g.status, attention, agents: agentsGroup(g.agentsP, g.sitesP, id) };
  };
  if (!wide && id) {
    // One header (28 Nov, as Home Assistant's sub-pages): the back arrow and the page's name in the top bar.
    // A skill's own page (Settings › Skills › one skill) goes back to Skills.
    const deep = id === 'skills' && sub;
    page.append(subpage(deep ? { title: skillTitle(sub), back: '#/settings/skills', backLabel: 'Skills' }
      : { title: sec.name, back: '#/settings', backLabel: 'Settings' }), body);
  } else if (!wide) {
    page.append(index(state, null, listParts()));
  } else {
    // A desktop: Settings › the page, over the list and the page beside it.
    page.append(h('header', { class: 'set-crumbs' }, h('h1', {}, h('span', { class: 'set-crumb-root' }, 'Settings'),
      h('span', { class: 'set-crumb-sep', 'aria-hidden': 'true' }, ' › '), h('span', { class: 'set-crumb-page' }, sec.name))),
    h('div', { class: 'settings-layout' }, index(state, id, listParts()), body));
    // The longer words of the row pointed at or focused, beside the page (setting.js).
    const layout = page.querySelector('.settings-layout');
    layout.append(sidePanel(body, layout));
  }
  root.replaceChildren(page);
  try {
    if (sessionStorage.getItem('logos.settings.search')) {
      sessionStorage.removeItem('logos.settings.search');
      const box = page.querySelector('.set-search input'); if (box) box.focus();
    }
  } catch (e) { /* no memory: no focus */ }
  // Every page is one container of blocks (setting.js blocks()), so a wide desktop can flow them into columns.
  if (id === 'appearance') body.replaceChildren(blocks(...appearance(), ...chat()));
  else if (id === 'account') body.replaceChildren(blocks(...account(state)));
  else if (id === 'matrix') body.replaceChildren(blocks(...matrix(state)));
  else if (id === 'notifications') body.replaceChildren(blocks(...notifications(state, sub || '')));
  else if (id === 'tips') body.replaceChildren(blocks(...tips()));
  else if (id === 'home') body.replaceChildren(blocks(...homePage(isAdmin)));
  else if (id === 'metrics') body.replaceChildren(blocks(...metricsPage()));
  else if (id === 'email') done = email(body);
  else if (id === 'speaker') done = speaker(body);
  else if (id === 'sites') done = sitesPage(body);
  else if (id === 'voice') done = yourVoice(body);
  else if (id === 'words') done = householdWordsPage(body);
  else if (id === 'quick') done = quickCommandsPage(body);
  else if (id === 'calendar') done = energyPage(body);
  else if (id === 'households') done = householdsPage(body);
  else if (id === 'whatsnew') done = whatsNewPage(body);
  else if (id === 'skills') done = skillsPage(body, sub || '', wide);
  else if (id === 'updates') done = await updatesView(body, [], state, true);
  reveal(body);                // a search result led here: its row, in view and highlighted
  // Turning a foldable or resizing across the line: the other layout.
  const mq = matchMedia(WIDE);
  const flip = () => { if (root.contains(page)) settingsView(root, [section, sub], state); };
  mq.addEventListener('change', flip);
  return () => { mq.removeEventListener('change', flip); if (done) done(); };
}
