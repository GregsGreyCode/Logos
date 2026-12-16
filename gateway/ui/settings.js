// Settings (ST1): one screen for everything you set for yourself. A grouped list of sections (SECTIONS below, in
// the groups You, Connected, Voice and home and Logos: Appearance, Notifications, Chats & devices, Permissions,
// Updates and the rest; some only for admins). Each section is its own address (#/settings/devices…), so it can be linked to.
import { h, api, getJSON, when, loading, revealable, ask, dialog, icon, ICONS, emptyState, subpage, sheet, formSheet, adminName, isAdmin, can, roleWord, hhName, aiNow, clockTime } from './util.js';
import { moods, MOODS } from './agents-void.js';
import * as mx from './mx.js';
import { lookControls, SWATCHES, setMine, myColours, setAgentColour, agentColour, setMotion, setAnimations, setChatStyle, setChatMine, generalChatMine, setTextSize, setReadFont, lookIsMono, setHand, LOOKS, current as currentLook } from './appearance.js';
import { getPref, setPref, MORNING_DEFAULT } from './prefs.js';
import { ADD_PREF, EACH_PREF, PAGES_PREF, ADD_PAGES, addEach } from './add-move.js';
import { phoneMode, setPhoneMode, PHONE_MAX } from './phone-layout.js';
import { tabBarRow, sideBarRow } from './tab-bar-pick.js';
import { reset as resetTips } from './tips.js';
import { importRow, copiesRow } from './agent-import.js';
import * as tour from './setup-tour.js';
import { updatesView } from './updates.js';
import * as push from './push.js';
import { yourVoice } from './voice-page.js';
import { householdWordsPage, householdWordsSummary } from './household-words.js';
import { signInPage, signInSummary } from './signin.js';
import { quickCommandsPage, quickTitle, quickListHref, QUICK_LIST_HREF } from './quick-commands.js';
import { switchesPage, switchesSummary } from './switches.js';
import { healthPage, healthSummary } from './health.js';
import { backupsPage, backupsSummary } from './backups.js';
import { homeConnectorsPage, homeConnectorsSummary } from './home-connectors.js';
import { shopifyPage, shopifySummary } from './shopify-page.js';
import { speakerButtonGroup } from './speaker-button.js';
import { speakerTestsLink, speakerTestsPage } from './speaker-tests.js';
import { speakerGuidePage } from './speaker-guide.js';
import { speakerUsingLink, speakerUsingPage } from './speaker-using.js';
import { speakerPrivateGroup } from './speaker-private.js';
import { speakerVersionsGroup } from './speaker-versions.js';
import { skillsSummary } from './skills.js';
import { permissionsPage, permissionsSummary } from './permissions.js';
import { whoSeesWhatPage, whoSeesWhatLink } from './who-sees-what.js';
import { outboxGroup } from './mail-outbox.js';
import { energyPage, energySummary } from './energy.js';
import { whatsNewPage, returnRoute as whatsNewBack, sinceOf } from './whats-new.js';
import * as notices from './notices.js';
import { setRow, intro, sidePanel, toggle, choice, group, actionRow, button, openRow, valueButton, blocks, block, slot, overrule, answer, foldMore } from './setting.js';
import { entries as searchEntries, search as searchRows, open as openFound, reveal } from './settings-search.js';
import { pager, pageOf, clampPage } from './pager.js';

// F45 (23 Nov: "more inspired by Element X's settings"): a list, not a row of tabs. Grouped,
// each row with its icon and what it is set to now; on a phone a row opens its page (with a back
// arrow), on a wider screen the list stays on the left beside the page.
// One name each (28 Nov): the row's name is its page's title.
const SECTIONS = [
  // Grouped by what a page is about (4 Dec; before, "You" held eleven pages, household ones among them, Quick commands
  // sat apart from Switches and plugs, and Tips and What's new stood among the settings).
  { id: 'appearance', name: 'Appearance', icon: 'palette', group: 'You' },
  // Layout (5 Dec; "Home" before, though it held no widgets): the phone's Home layout, Arrange Home, the bottom bar and
  // the sidebar. Old #/settings/home links land here (app.js).
  { id: 'layout', name: 'Layout', icon: 'layout', group: 'You' },
  { id: 'notifications', name: 'Notifications', icon: 'bell', group: 'You' },     // phone alerts and muting by kind (30 Nov)
  // Who can see what (4 Dec): not in the list since 9 Dec (it stood in You and again in Your account); its one row is
  // the last of Your account, and Permissions links to it.
  { id: 'privacy', name: 'Who can see what', icon: 'eye', group: null },
  { id: 'signin', name: 'Sign-in', icon: 'lock', group: 'You' },   // fingerprint or face (passkeys, when Logos has them set up) and the app lock (5 Dec)
  { id: 'email', name: 'Email', icon: 'mail', group: 'Connected' },
  { id: 'shopify', name: 'Shopify', icon: 'store', group: 'Connected', admin: 'shopify' },     // the household's own key for shop searches (12 Dec)
  { id: 'spotify', name: 'Spotify', icon: 'play', group: 'Connected' },     // your own Spotify, for music asked at the speaker (8 Dec)
  { id: 'calendar', name: 'Calendar', icon: 'calendar', group: 'Connected' },     // F52: the energy budget
  { id: 'matrix', name: 'Chats & devices', icon: 'shield', group: 'Connected' },
  { id: 'voice', name: 'Your voice', icon: 'mic', group: 'Voice and home' },
  { id: 'speaker', name: 'Speaker', icon: 'speaker', group: 'Voice and home' },
  { id: 'words', name: 'Household words', icon: 'chat', group: 'Voice and home' },     // names speech-to-text gets wrong (28 Nov)
  // Quick commands (1 Dec) is no longer a page (7 Dec): its row goes to Routines, where the commands and wordings are;
  // a command's own page (#/settings/quick/<id>, /new) is still drawn here.
  // Not in the list since 11 Dec (a row that only led to Routines); a command's own page is still #/settings/quick/<id>.
  { id: 'quick', name: 'Commands and wordings', icon: 'bulb', group: null, href: QUICK_LIST_HREF },
  { id: 'switches', name: 'Switches and plugs', icon: 'plug', group: 'Voice and home', admin: 'house_switches' },   // which ones Logos may switch (4 Dec)
  // Jellyseerr and Docmost spaces through the homelab gate: what is set up, and each agent's spaces (7 Dec).
  { id: 'connectors', name: 'Home connectors', icon: 'external', group: 'Voice and home', admin: 'homelab_approve' },
  // Logos (4 Dec: no Help group): What's new and Tips for everyone, then the admin pages.
  { id: 'whatsnew', name: "What's new", icon: 'update', group: 'Logos' },     // what changed in Logos, for everyone (1 Dec)
  { id: 'updates', name: 'Updates', icon: 'update', group: 'Logos', admin: 'updates' },
  { id: 'metrics', name: 'Metrics', icon: 'chart', group: 'Logos', admin: 'metrics' },
  { id: 'health', name: 'Health', icon: 'pulse', group: 'Logos', admin: 'health' },     // logos doctor's checks, in plain words (4 Dec)
  { id: 'backups', name: 'Backups', icon: 'archive', group: 'Logos', admin: 'health' },     // the nightly backup at a glance (13 Dec)
  { id: 'account', name: 'Your account', icon: 'user', group: null },
  // In the Agents group (drawn once the agents are known), and linked from People.
  { id: 'sites', name: 'Sites', icon: 'globe', group: null },
  // Skills has a screen of its own since 5 Dec (#/skills, skills.js): its row in the Agents group opens it, and it stays
  // here for the search (settings-index.js rows with an "h" open that screen).
  { id: 'skills', name: 'Skills', icon: 'store', group: null },
  { id: 'permissions', name: 'Permissions', icon: 'lock', group: null },   // what each agent may read and do; editable by admins since 4 Dec
];
// Screens of their own, listed here too so a phone reaches them from Settings (admin only).
const ELSEWHERE = [
  { href: '#/people', name: 'Household', icon: 'people' },
  { href: '#/models', name: 'Models', icon: 'chip' },
  { href: '#/advisor', name: 'Claude Advisor', icon: 'advisor' },
];
const WIDE = '(min-width: 820px)';
// Which sections this person sees: an admin one only with its capability, and one with `when` only while that holds.
const visible = (s) => (!s.admin || can(s.admin)) && (!s.when || s.when());

// The set-up's stops are this person's own Settings pages: the ones they can open.
tour.use((id) => { const sec = SECTIONS.find((s) => s.id === id); return !!sec && visible(sec); });

const heading = (text) => h('h2', { class: 'label' }, text);

const savedNote = () => h('p', { class: 'when appearance-note', role: 'status' });
const say = async (note, p) => { note.textContent = (await p) ? 'Saved: it follows you to your other devices.' : 'Used here, but could not be saved just now.'; };

// One colour, as a row (3 Dec: rows of one shape): its name, one short line, and the colour now with ›, opening
// a sheet of six tested swatches, any colour, and (for your own colours) back to the look's.
export function colourRow(name, help, list, value, onPick, resettable, usual = 'var(--accent)') {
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
    close = sheet({ title: name, body: swatches });
  } });
  const paintBtn = () => { btn.setValue(words(now)); dot.style.background = now || usual; };
  btn.prepend(dot);
  paintBtn();
  return setRow({ title: name, short: help, control: btn, cls: 'colour-row' });
}

// The rows below are also the steps of the first-run setup (onboarding.js, 9 Dec): each is made here once and used in
// both places, so a choice made there is the same choice, kept the same way.
// Your own two colours (Settings › Appearance › Colours).
export function ownColourRows(note) {
  const mine = myColours();
  const pickMine = (key) => (c) => { setMine({ [key]: c }); say(note, setPref(key, c)); };
  return [colourRow('Primary and glow', 'Buttons, links, the glow', SWATCHES.primary, mine.primary, pickMine('primary'), true),
    colourRow('Attention', 'Anything waiting on you, and its badge', SWATCHES.attention, mine.attention, pickMine('attention'), true)];
}
// An agent's colour, the same for everyone: set by the people it belongs to.
export function agentColourRow(a, note, title = a.display_name) {
  return colourRow(title, a.shared ? 'Shared: either of you can change it' : 'Everyone sees this colour', SWATCHES.agent, agentColour(a.name),
    (c) => { setAgentColour(a.name, c); say(note, api(`/api/v2/agents/${a.name}/colour`, { method: 'PUT', body: { colour: c } }).then((r) => r.ok)); },
    false, `var(--agent-${a.name}, var(--${a.name}, var(--accent)))`);
}
// Your own messages beside a page-style answer (9 Dec): the choice, and a small picture of the one chosen.
// With an agent (its Agent settings page) the choice is that agent's alone, over the general one: "Same as the others"
// takes it away (the pref chat_mine_for, {agent: style}). Without one it is the general choice, for every agent.
export function yourMessages(note, short = 'In a chat with an agent.', agent = null, { inSheet = false } = {}) {
  const SAME = 'same';
  const own = () => (getPref('chat_mine_for', {}) || {})[agent];
  const current = () => (agent ? (own() || SAME) : getPref('chat_mine', 'heading'));
  const shownStyle = (v) => (v === SAME ? generalChatMine() : v);
  const mineShow = h('div', { class: 'mine-preview', 'aria-hidden': 'true', 'data-mine': shownStyle(current()) },
    h('span', { class: 'mp-q' }, 'Which boiler quote?'), h('span', { class: 'mp-a' }), h('span', { class: 'mp-a short' }));
  let tiles = null;
  const mark = (v) => { if (tiles) for (const t of tiles.children) t.setAttribute('aria-checked', String(t.dataset.value === v)); };
  const save = (v) => {
    if (!agent) return setPref('chat_mine', v);
    const map = { ...(getPref('chat_mine_for', {}) || {}) };
    if (v === SAME) delete map[agent]; else map[agent] = v;
    return setPref('chat_mine_for', map);
  };
  let valueBtn = null;
  const pick = (v) => { setChatMine(agent ? shownStyle(v) : v); mineShow.dataset.mine = shownStyle(v); mark(v); say(note, save(v));
    if (valueBtn) valueBtn.setValue((options.find((o) => o.value === v) || {}).label || v); };
  // In the phone's list each option shows how it looks, so nothing has to be chosen to be seen (10 Dec).
  const sample = (v) => () => h('span', { class: 'mine-preview mine-sample', 'data-mine': shownStyle(v) }, h('span', { class: 'mp-q' }, 'Which boiler quote?'), h('span', { class: 'mp-a short' }));
  const options = [...(agent ? [{ value: SAME, label: 'Same as the others', short: 'As in Settings › Appearance' }] : []),
        { value: 'heading', label: 'Heading', short: 'Large, on the right, no box' }, { value: 'quiet', label: 'Quiet', short: 'A faint tint' },
        { value: 'accent', label: 'Colour', short: 'Your colour, solid' }, { value: 'tint', label: 'Tint', short: 'Your colour, faint' },
        { value: 'outline', label: 'Outline', short: 'A line in your colour' }, { value: 'pill', label: 'Pill', short: 'Small and round' },
        { value: 'bar', label: 'Bar', short: 'A line down the right' }, { value: 'note', label: 'Note', short: 'Grey italics, no box' },
        { value: 'rule', label: 'Rule', short: 'A line under it, full width' }, { value: 'band', label: 'Band', short: 'A band across the page' },
        { value: 'quote', label: 'Quote', short: 'Grey italics, a line beside it' }, { value: 'label', label: 'Label', short: 'Bold, under "You"' },
        { value: 'bubble', label: 'Bubble', short: 'A box on the right' }].map((o) => ({ ...o, sample: sample(o.value) }));
  // 13 Dec (density): one row with the style's name; the gallery opens from it.
  if (inSheet) {
    const grid = () => {
      tiles = h('div', { class: 'mine-grid st-picker', role: 'radiogroup', 'aria-label': 'Your messages, as they look' },
        options.map((o) => h('button', { type: 'button', class: 'mine-tile', role: 'radio', 'data-value': o.value, title: o.short,
          onclick: () => pick(o.value) }, o.sample(), h('span', { class: 'mine-tile-name' }, o.label))));
      mark(current());
      return tiles;
    };
    valueBtn = valueButton({ value: (options.find((o) => o.value === current()) || {}).label || current(), label: 'Your messages',
      onOpen: () => sheet({ title: 'Your messages', body: h('div', { class: 'mine-sheet' }, grid(), note) }) });
    return [setRow({ title: 'Your messages', short, cls: 'chat-mine-row', control: valueBtn })];
  }
  const control = choice({ name: 'chat-mine', id: 'set-chat-mine', label: 'Your messages', value: current(), onPick: pick, options });
  const row = setRow({ title: 'Your messages', short, cls: 'chat-mine-row', control });
  // 11 Dec (the owner: the choices "don't appear very conveniently on desktop vs mobile"): with a mouse every style is
  // shown as it looks, in a grid to click, where a dropdown named them and showed only the one chosen.
  if (control.tagName !== 'SELECT') return [row, mineShow];
  tiles = h('div', { class: 'mine-grid st-picker', role: 'radiogroup', 'aria-label': 'Your messages, as they look' },
    options.map((o) => h('button', { type: 'button', class: 'mine-tile', role: 'radio', 'data-value': o.value, title: o.short,
      onclick: () => { control.value = o.value; pick(o.value); } }, o.sample(), h('span', { class: 'mine-tile-name' }, o.label))));
  mark(control.value);
  mineShow.hidden = true;
  return [row, tiles, mineShow];
}

function appearance() {
  const { looksBox, modeBox, note } = lookControls();
  const cNote = savedNote(), mNote = savedNote(), chatNote = savedNote();
  const agentsList = loading('rows', 2);
  // Agent colours: the same for everyone. You set those you may use (your own, the household's).
  getJSON('/api/v2/agents').then((d) => {
    // Agents you cannot recolour are not listed (9 Dec: "should we even mention it?"): nothing to choose there.
    agentsList.replaceWith(...(d.agents || []).map((a) => agentColourRow(a, cNote)));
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
    // The looks stay pictures to choose from (3 Dec: "genuinely visual"), under the same heading as every group.
    h('section', { class: 'st-group look-group', 'aria-label': 'Look' }, h('h2', { class: 'st-h' }, 'Look'), looksBox, modeBox, note),
    group('Colours', { cls: 'colours-group', after: cNote },
      ...ownColourRows(cNote),
      agentsList),
    // How your own messages look beside an agent's answer (9 Dec; answers are always laid out as a page now).
    // One Chat section (11 Dec, the owner: "in appearance we have chat twice?"): how your messages look, the size of
    // the words, then the rows that were a second "Chat" at the foot of the page.
    group('Chat', { cls: 'chat-style-group', after: chatNote }, ...yourMessages(mNote, 'In every agent’s chat. One agent’s own: its Agent settings.'), ...textSizeRows(chatNote), ...chatRows(chatNote)),
    // Two separate choices (22 Nov): how much the agents move, and whether the screens animate.
    group('Movement', { after: mNote },
      setRow({ title: 'Agent movement', short: 'On the Agents screen.', more: optionWords(MOTION_SAYS),
        control: choice({ name: 'motion', label: 'Agent movement', value: motion, onPick: pickMotion,
          options: [{ value: 'full', label: 'Full', short: 'Wander, breathe and change colour' }, { value: 'calm', label: 'Calm', short: 'Drift slowly and breathe' },
            { value: 'still', label: 'Still', short: 'Stay where they are' }] }) }),
      setRow({ title: 'Animations', more: optionWords(ANIM_SAYS), labelFor: 'set-anim',
        control: toggle({ id: 'set-anim', label: 'Animations', checked: anim !== 'off', onChange: (on) => pickAnim(on ? 'on' : 'off') }) }),
      setRow({ title: 'Agent names on their marks', cls: 'wide-only',
        more: optionWords({ 'on hover': 'Shown when you point at a mark (always shown on a phone).', always: 'Each mark has its name and mood under it.' }),
        control: choice({ name: 'names', label: 'Agent names', value: names, onPick: pickNames,
          options: [{ value: 'hover', label: 'On hover', short: 'When you point at a mark' }, { value: 'always', label: 'Always', short: 'Name and mood under each mark' }] }) })),
  ];
}
// A phone's round + (Calendar, Routines, Lists; add-move.js), in Settings › Layout: Put back (everywhere), then "A place
// on each page" (9 Dec): with it on, each page's + is moved on its own, and each one moved has its own Put back.
function plusRows(note) {
  let rows = [];                                  // straight in the group's list, as every row is
  const draw = () => {
    const each = addEach(), pages = getPref(PAGES_PREF, null) || {};
    const movedPages = Object.keys(ADD_PAGES).filter((p) => pages[p]);
    const moved = each ? movedPages.length > 0 : !!getPref(ADD_PREF, null);
    const all = actionRow({ title: 'The + button', short: moved ? (each ? `Moved on ${movedPages.map((p) => ADD_PAGES[p]).join(', ')}.` : 'You moved it.') : 'In its usual corner.',
      more: 'On a phone, hold the round + for a moment, then drag it where your thumb wants it.', label: each ? 'Put all back' : 'Put back', cls: 'cal-add-back',
      onClick: () => { say(note, Promise.all([getPref(ADD_PREF, null) ? setPref(ADD_PREF, null) : true, Object.keys(pages).length ? setPref(PAGES_PREF, {}) : true]).then((r) => r.every(Boolean))); draw(); } });
    all.button.disabled = !moved;
    const sw = setRow({ title: 'A place on each page', labelFor: 'set-add-each', short: 'Move the + separately on each page.', cls: 'add-each-row',
      control: toggle({ id: 'set-add-each', label: 'A place on each page', checked: each, onChange: (on) => {
        // Each page starts from where the one place was; turned off, the one place is as it was left.
        const one = getPref(ADD_PREF, null);
        if (on && one && !Object.keys(getPref(PAGES_PREF, null) || {}).length) setPref(PAGES_PREF, Object.fromEntries(Object.keys(ADD_PAGES).map((p) => [p, one])));
        say(note, setPref(EACH_PREF, on)); draw();
      } }) });
    const own = each ? movedPages.map((p) => actionRow({ title: `${ADD_PAGES[p]}: its +`, short: 'You moved it.', label: 'Put back', cls: 'add-page-back', attrs: { 'data-page': p },
      onClick: () => { const m = { ...(getPref(PAGES_PREF, null) || {}) }; delete m[p]; say(note, setPref(PAGES_PREF, m)); draw(); } })) : [];
    const next = [all, sw, ...own];
    if (rows.length && rows[0].isConnected) { rows[0].before(...next); rows.forEach((r) => r.remove()); }
    rows = next;
  };
  draw();
  return rows;
}
// "Full: …", "Calm: …": what each choice of a row does, for its "more".
const optionWords = (says) => Object.entries(says).map(([k, t]) => h('p', {}, h('strong', {}, `${k.charAt(0).toUpperCase()}${k.slice(1)}: `), t));

// Layout (5 Dec; was "Home"): how Home and the menus are laid out, per kind of device. Home on a phone (28 Nov): the
// computer's layout, or one of its own, the same switch as in Home's Edit (phone-layout.js); in words (5 Dec) "Same as
// computer" or "Separate". Arrange Home opens Home in its Edit, in the group of the device you are on: Home's Edit
// arranges the Home of this screen (a phone's, below PHONE_MAX; a computer's above), so it is not offered for the other.
export function handRow(note) {
  return setRow({ title: 'Phone hand', short: 'The side for thumb controls.',
    more: optionWords({ right: 'A list’s handle, New list, the Calendar’s round Add and Home’s edit buttons are on the right.',
      left: 'They are on the left, under your left thumb. Only on a phone: a computer keeps them where they are.' }),
    control: choice({ name: 'hand', label: 'Phone hand', value: getPref('hand', 'right') === 'left' ? 'left' : 'right',
      onPick: (v) => { setHand(v); say(note, setPref('hand', v)); },
      options: [{ value: 'right', label: 'Right', short: 'Thumb controls on the right' },
        { value: 'left', label: 'Left', short: 'Thumb controls on the left' }] }) });
}
function layoutPage(admin) {
  const note = savedNote();
  const pickLayout = (value) => say(note, setPhoneMode(value));
  const onPhone = matchMedia(`(max-width: ${PHONE_MAX}px)`).matches;
  const arrange = () => openRow({ title: 'Arrange Home', short: 'Choose and order the widgets Home shows.', href: '#/home?edit=1', cls: 'arrange-home' });
  return [group('Your phone', { label: 'Your phone', after: note },
    setRow({ title: 'Phone layout', short: 'Home on your phone.',
      more: optionWords({ 'same as computer': "The phone shows the computer's widgets, at the same sizes, in the same order (down, then across).",
        separate: "The phone has its own widgets, order and sizes. Arrange them with Edit on Home, on the phone. The computer's Home stays as it is." }),
      control: choice({ name: 'phone_layout', label: 'Phone layout', value: phoneMode(), onPick: pickLayout,
        options: [{ value: 'same', label: 'Same as computer', short: "The computer's widgets, in its order" },
          { value: 'own', label: 'Separate', short: 'Arranged with Edit on Home, on the phone' }] }) }),
    onPhone ? arrange() : null,
    // Which hand holds the phone (5 Dec; after the Home rows, so Arrange Home stays under Phone layout): Left puts the thumb controls on the left (appearance.js setHand).
    handRow(note),
    ...plusRows(note),
    // F51: your phone's bottom bar, and (3 Dec) the side menu of a computer or tablet, each shown as it is (tab-bar-pick.js).
    tabBarRow(admin)),
  group('Your computer', onPhone ? null : arrange(), sideBarRow(admin))];
}

function tips() {
  const note = savedNote();
  // F41: the first-visit tips, once more (each screen shows its tips again next time it opens).
  return [group('Tips', { after: note },
    actionRow({ title: 'First-visit tips', label: 'Show again',
      btnAttrs: { 'aria-label': 'Show the tips again' }, onClick: () => say(note, resetTips()) }),
    // 9 Dec: the set-up, once more (onboarding.js, then the walk through these pages, setup-tour.js): from its first
    // step, showing what is chosen now. It writes nothing unless a row is changed.
    openRow({ title: 'Set up again', short: 'Your first steps, once more', href: '#/setup/welcome', cls: 'setup-again' }))];
}

// Prometheus (F42, 23 Nov): off until switched on here. The token is shown once; only its hash is kept.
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
  // What it shares, in the page's one line and its More (3 Dec: text on demand).
  const top = intro({ title: 'Metrics', short: 'Prometheus or Grafana at home can read how the agents are doing.',
    keep: 'Numbers only: never a message, a person, a room or a key.',
    more: ['Which agents are running, how many messages each sent today, whether the AI computer answers, and how often scheduled jobs ran (a routine by a code, never its name). The full list is in the docs.',
      'Prometheus must send the token; without it the address does not exist.'] });
  // One switch (16 Dec: "Turn metrics off · The address stops existing" was a row with a red button, and "On" another
  // row that did nothing): on says where the numbers are read; off asks first, since the token is forgotten.
  const where = `${location.host}/metrics`;
  function metricsRow(on) {
    const sw = toggle({ id: 'metrics-on', label: 'Metrics', checked: on, onChange: async (want, e) => {
      e.target.disabled = true;
      if (want) {
        msg.textContent = 'Turning it on…';
        const d = await put({ enabled: true });
        if (!d) { msg.textContent = 'Could not turn it on just now.'; e.target.checked = false; e.target.disabled = false; return; }
        msg.textContent = ''; showOn(d.token);
        return;
      }
      if (!await ask({ title: 'Turn metrics off?', text: `${where} stops answering and the token is forgotten.`, yes: 'Turn off', danger: true })) { e.target.checked = true; e.target.disabled = false; return; }
      if (await put({ enabled: false })) { msg.textContent = ''; showOff(); } else { msg.textContent = 'Could not turn it off just now.'; e.target.checked = true; e.target.disabled = false; }
    } });
    return setRow({ title: 'Metrics', labelFor: 'metrics-on', short: on ? `On at ${where}` : 'Off', cls: 'metrics-switch-row', control: sw });
  }
  function showOff() {
    box.fill(top, group('', { label: 'Metrics', after: msg }, metricsRow(false)));
  }
  function showOn(token) {
    const parts = [];
    if (token) {
      parts.push(group('Your token', { note: 'Copy it now: it is shown only once.' },
        setRow({ title: 'Token', short: 'Prometheus sends it with each request.', control: copy(token, 'token') }),
        setRow({ title: 'For Prometheus', short: 'prometheus.yml', control: copy(config(token), 'config') })),
      block('st-content', h('p', { class: 'mono w-token' }, token), h('pre', { class: 'w-config' }, config(token))));
    }
    // The token is the password Prometheus sends: said so, with what a new one does (it read "New token · Lost it?
    // The old one stops working.", which did not say what a token is for).
    parts.push(group('', { label: 'Metrics', after: msg },
      metricsRow(true),
      actionRow({ title: 'Token', short: token ? 'The password Prometheus sends to read the numbers.' : 'The password Prometheus sends to read the numbers. It was shown once, when made.',
        more: ['A new token replaces the old one: whatever reads the numbers needs the new one. For a token that is lost, or seen by someone it should not be.'],
        label: 'New token', cls: 'metrics-token-row', onClick: async () => {
          if (!await ask({ title: 'Make a new token?', text: 'Whatever uses the old token stops getting numbers until you give it the new one.', yes: 'New token' })) return;
          const d = await put({ enabled: true, rotate: true });
          if (d) showOn(d.token); else msg.textContent = 'Could not make a new token just now.';
        } })));
    box.fill(top, ...parts);
  }
  getJSON('/api/v2/metrics').then((d) => (d.enabled ? showOn(null) : showOff()))
    .catch(() => box.fill(emptyState({ icon: 'lock', heading: 'Only whoever manages Logos can set this', action: { admin: true } })));
  return [...box.nodes];           // (House speaker speed moved to Settings › Speaker, 16 Dec: it is about the speaker)
}

// How fast the house speaker answers (3 Dec; gateway/voice_timing.py): the last 7 days, per kind of answer,
// typical (half the turns were faster) and slow (9 in 10 were faster). Numbers only. Also in /metrics as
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
function speedChart(daily) {
  const NS = 'http://www.w3.org/2000/svg';
  const el = (tag, attrs = {}, ...kids) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); n.append(...kids); return n; };
  const W = 520, H = 160, L = 34, R = 8, T = 8, B = 22;
  const top = Math.max(2, ...daily.map((x) => x.answer_p50 || 0));
  const step = top <= 4 ? 1 : top <= 10 ? 2 : top <= 20 ? 5 : 10, max = Math.ceil(top / step) * step;
  const y = (v) => T + (H - T - B) * (1 - v / max);
  const label = `Typical time per day: first words and the whole answer, in seconds, for the last ${daily.length} days`;
  const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': label, class: 'chart speed-chart' }, el('title', {}, label));
  for (let t = 0; t <= max; t += step) {
    svg.append(el('line', { x1: L, x2: W - R, y1: y(t), y2: y(t), class: t === 0 ? 'axis' : 'grid' }),
      el('text', { x: L - 6, y: y(t) + 4, 'text-anchor': 'end', class: 'tick' }, String(t)));
  }
  const per = (W - L - R) / Math.max(1, daily.length), bar = Math.min(18, per / 3);
  daily.forEach((x, i) => {
    const cx = L + per * (i + 0.5);
    [['first_p50', 's1', -1], ['answer_p50', 's2', 0]].forEach(([k, cls, off]) => {
      if (x[k] == null) return;
      svg.append(el('rect', { x: cx + off * bar, y: y(x[k]), width: bar - 1, height: Math.max(1, y(0) - y(x[k])), rx: 2, class: `mark ${cls}` },
        el('title', {}, `${x.day}: ${k === 'first_p50' ? 'first words' : 'whole answer'} ${secs(x[k])} (${x.turns} turns)`)));
    });
    svg.append(el('text', { x: cx, y: H - 6, 'text-anchor': 'middle', class: 'tick' }, x.day.slice(5)));
  });
  return h('div', { class: 'chart-box' }, h('div', { class: 'legend' },
    h('span', {}, h('span', { class: 'swatch s1' }), 'First words'), h('span', {}, h('span', { class: 'swatch s2' }), 'Whole answer')),
  h('div', { class: 'chart-wrap' }, svg));
}
function speakerSpeed() {
  const s = slot();
  getJSON('/api/v2/voice/timings?days=7').then((d) => {
    const rows = speedRows(d);
    const note = 'Last 7 days. Typical: half were faster. Slow: 9 in 10 were.';
    if (!rows.length) {
      s.fill(group('House speaker speed', { cls: 'speaker-speed', note }, setRow({ title: 'No turns yet', short: 'Ask the speaker something and it shows here.' })));
      return;
    }
    const daily = (d.daily || []).filter((x) => x.answer_p50 != null);
    s.fill(group('House speaker speed', { cls: 'speaker-speed', note, after: daily.length > 1 ? speedChart(daily) : null }, ...rows));
  }).catch(() => s.fill());
  return s;
}

// The shortest password Logos takes (gateway/auth/password.py MIN_PASSWORD_LENGTH; tests/unit/test_password_rules.py).
const MIN_PASSWORD = 10;

// Your account (3 Dec: rows): the username, which never changes; the name and the password each open a small form.
// Your name (also the first row of the first-run setup, onboarding.js): the value with ›, its field in a small form.
// onSaved(name): told once it is kept.
const sendAccount = async (body, note) => {
  const r = await api('/users/me', { method: 'PATCH', body });
  const out = await r.json().catch(() => ({}));
  note.textContent = r.ok ? 'Saved.' : (out.message || out.error || 'Could not save.');
  return r.ok;
};
export function nameRow(state, note, { title = 'Name', short = 'Your name in chats stays as it was.', onSaved = null } = {}) {
  const nameBtn = valueButton({ value: state.me.display_name || '', label: 'Name', cls: 'acc-name-pick', onOpen: () => {
    const name = h('input', { id: 'acc-name', type: 'text', value: state.me.display_name || '', autocomplete: 'name' });
    formSheet({ title: 'Your name', cls: 'acc-name-sheet', focus: name,
      body: h('div', { class: 'settings-form form st-form' }, h('label', { for: 'acc-name', class: 'field-label' }, 'Name'), name),
      onSave: async () => {
        const body = { display_name: name.value.trim() };
        if (!await sendAccount(body, note)) return note.textContent;
        state.me.display_name = body.display_name; nameBtn.setValue(body.display_name);
        for (const el of document.querySelectorAll('.who')) el.textContent = body.display_name;
        if (onSaved) onSaved(body.display_name);
        return true;
      } });
  } });
  return setRow({ title, short, control: nameBtn, cls: 'acc-name-row' });
}
// 7 Dec: your agent as a file to take with you (agent-export.js). Only for someone with an agent of their own: the
// row is hidden until the server says so. (The set-up has only the bringing in, on Welcome: onboarding.js.)
export const exportAllowed = (d) => !!(d && (d.can || d.job || (d.exports || []).length));
export function exportRow(state) {
  const btn = valueButton({ value: 'Export', label: 'Your agent', cls: 'acc-export-pick', onOpen: async () => {
    const { exportSheet } = await import('./agent-export.js');
    exportSheet({ username: state.me.username, name: state.me.display_name || state.me.username, self: true });
  } });
  const row = setRow({ title: 'Your agent', short: 'Take it with you: one file, locked with a passphrase.', cls: 'acc-export', control: btn });
  row.hidden = true;
  getJSON(`/api/v2/people/${encodeURIComponent(state.me.username)}/exports`)
    .then((d) => { row.hidden = !exportAllowed(d); }).catch(() => {});
  return row;
}
// Settings › Sign-in › Password (11 Dec: here only; Your account had it too, and Sign-in a row that sent you there).
export function passwordRow(state) {
  const note = h('p', { class: 'result when', role: 'status' });
  const send = (body) => sendAccount(body, note);
  const passBtn = valueButton({ value: 'Change', label: 'Password', cls: 'acc-pass-pick', onOpen: () => {
    const cur = h('input', { id: 'acc-cur', type: 'password', autocomplete: 'current-password' });
    const next = h('input', { id: 'acc-new', type: 'password', autocomplete: 'new-password', placeholder: `At least ${MIN_PASSWORD} characters` });
    formSheet({ title: 'Change your password', cls: 'acc-pass-sheet', focus: cur,
      body: h('div', { class: 'settings-form form st-form' }, h('label', { for: 'acc-cur', class: 'field-label' }, 'Current password'), revealable(cur),
        h('label', { for: 'acc-new', class: 'field-label' }, 'New password'), revealable(next)),
      onSave: async () => {
        if (!next.value) { next.focus(); return 'Write the new password first.'; }
        if (next.value.length < MIN_PASSWORD) { next.focus(); return `Choose a password of at least ${MIN_PASSWORD} characters.`; }
        if (!await send({ display_name: state.me.display_name || '', current_password: cur.value, new_password: next.value })) return note.textContent;
        note.textContent = 'Saved. Your other devices are signed out: sign in there with the new password.';
        return true;
      } });
  } });
  return setRow({ title: 'Password', short: 'For Logos; your chat password is separate.', cls: 'pk-password-row', control: passBtn, after: note });
}
function account(state) {
  const note = h('p', { class: 'result when', role: 'status' });
  const send = (body) => sendAccount(body, note);
  return [group('Your account', { after: note },
    setRow({ title: 'Username', short: 'It never changes.', control: h('span', { class: 'st-value' }, state.me.username) }),
    nameRow(state, note),
    // (11 Dec: the password is changed in Settings › Sign-in, with the other ways of signing in; it stood in both.)
    exportRow(state),
    importRow(state),         // 10 Dec: and a file made that way on another Logos, into your agent here
    copiesRow(state),         // and the copies kept of your agent as it was before one (hidden while there is none)
    whoSeesWhatLink()),
    // The first-visit tips and the set-up, once more: a person's own start with Logos (they stood on What's new).
    ...tips()];
}

// The size of the words in a conversation: yours, and the agents'.
const SIZES = [{ value: 'small', label: 'Small' }, { value: 'medium', label: 'Medium' }, { value: 'large', label: 'Large' }];
function textSizeRows(note) {
  const now = () => [getPref('text_mine', 'medium'), getPref('text_agent', 'medium')];
  const row = (pref, title, at) => setRow({ title, cls: `text-size-row ${pref.replace('_', '-')}`,
    control: choice({ name: pref, label: title, value: now()[at], options: SIZES,
      onPick: (v) => { const n = now(); n[at] = v; setTextSize(...n); say(note, setPref(pref, v)); } }) });
  // Only in a look that sets message text in monospace; follows the look picked above.
  const font = setRow({ title: 'Message text', cls: 'read-font-row',
    control: choice({ name: 'read_font', label: 'Message text', value: getPref('read_font', 'sans'),
      onPick: (v) => { setReadFont(v); say(note, setPref('read_font', v)); },
      options: [{ value: 'look', label: 'Monospace', short: 'As the look sets it' }, { value: 'sans', label: 'Proportional', short: 'Easier to read' }] }) });
  const show = () => { font.hidden = !lookIsMono(); };
  show();
  window.addEventListener('logos-look', () => { if (font.isConnected) show(); });
  return [row('text_mine', 'Your text', 0), row('text_agent', 'Agents’ text', 1), font];
}
function chatRows(note) {
  return [
    setRow({ title: 'Chats panel (desktop)', short: 'The list of chats beside a conversation.', cls: 'wide-only',
      more: optionWords({ 'slides away': 'Shows for a moment when a chat opens, then tucks away; the Chats button brings it back.',
        'stays open': 'Always beside the conversation; hide it with its own button.' }),
      control: choice({ name: 'panel', label: 'Chats panel', value: getPref('panel', 'slide'), onPick: (v) => say(note, setPref('panel', v)),
        options: [{ value: 'slide', label: 'Slides away', short: 'Tucks away after a moment' }, { value: 'open', label: 'Stays open', short: 'Always beside the conversation' }] }) }),
    // "Show scheduled jobs" is gone (21 Nov): scheduled messages arrive in the chat itself now.
    thinkingRow(note), debugRow(note)];
}
// 10 Dec: what Logos counts of the agent's requests to the model, in its chat (docs/debug-details.md).
function debugRow(note) {
  return setRow({ title: 'Debug details', short: 'Timings, tokens and tools, while the agent works and under its reply.', labelFor: 'set-debug',
    control: toggle({ id: 'set-debug', label: 'Debug details', checked: !!getPref('debug', false), onChange: (on) => say(note, setPref('debug', on)) }) });
}
export function thinkingRow(note) {
  return setRow({ title: 'Show thinking', short: 'The agent’s reasoning and tools, under its reply.', labelFor: 'set-thinking',
    control: toggle({ id: 'set-thinking', label: 'Show thinking', checked: !!getPref('thinking', false), onChange: (on) => say(note, setPref('thinking', on)) }) });
}
// M1: connect this browser as one of your Matrix devices, unlock it with the recovery key, and see
// or sign out your devices. Two steps (21 Nov): password, then recovery key.
// Also a step of the set-up (onboarding.js): there `done` is called once this device is connected and verified, in place
// of the list of devices.
export const chatDevice = (state, done) => matrix(state, null, { done });
function matrix(state, redraw, { done = null } = {}) {
  const box = slot(loading());
  const me = state.me.matrix_id;
  if (!me) return [emptyState({ icon: 'chat', heading: 'Chat is not set up on this Logos', text: isAdmin() ? 'Set it up on the server: docs/matrix.md.' : '', action: { admin: true, ask: 'to set it up' } })];
  const steps = (n, names = ['Connect', 'Unlock', 'Done']) => h('div', { class: 'mx-steps', role: 'list' }, names.map((t, i) =>
    h('span', { role: 'listitem', class: `mx-step${i === n ? ' now' : ''}${i < n ? ' done' : ''}` }, `${i < n ? '✓ ' : ''}${t}`)));
  const FIRST = ['Connect', 'Save key', 'Done'];
  const field = (id, label, input) => [h('label', { for: id, class: 'field-label' }, label), input];
  const note = () => h('p', { class: 'when', role: 'status' });

  // Not connected: a person with no chat account yet makes it here; anyone else connects with their chat password.
  async function stepAccount() {
    box.fill(loading());
    let acct = null;
    try { acct = await getJSON('/api/v2/me/chat-account'); } catch (e) { /* asked again at the next visit */ }
    if (acct && acct.exists === false) stepMake(); else stepConnect();
  }

  function stepConnect() {
    const pass = h('input', { id: 'mx-pass', type: 'password', autocomplete: 'current-password' });
    const msg = note();
    const go = h('button', { type: 'submit', class: 'btn' }, 'Connect');
    box.fill(intro({ title: 'Chats & devices', short: 'Connect this device to your chats.',
      more: 'The same encrypted messages as on your other devices. Your chat password is used once and never kept.' }),
    block('mx-connect', steps(0), h('form', { class: 'settings-form st-form', onsubmit: async (e) => {
      e.preventDefault();
      go.disabled = true; msg.textContent = 'Connecting… the first time this browser fetches about 2 MB.';
      try { await mx.connect(me, pass.value); }
      catch (err) { msg.textContent = err.httpStatus === 403 ? 'That password was not accepted.' : `Could not connect: ${err.message}`; go.disabled = false; return; }
      await afterConnect(pass, msg, go);
    } },
    ...field('mx-user', 'Your chat account', h('input', { id: 'mx-user', type: 'text', value: me, readonly: true })),
    ...field('mx-pass', 'Chat password (used once, never kept)', revealable(pass)),
    h('div', { class: 'row' }, go), msg)));
  }

  // Connected: an account with no encryption identity yet (a new one) is set up at once, while the password is at hand
  // (the server may ask for it to publish the identity); one that has one is unlocked with its recovery key (show).
  async function afterConnect(pass, msg, go) {
    try {
      if (await mx.hasIdentity() && !await mx.keyMissing()) { pass.value = ''; show(); return; }
      msg.textContent = 'Setting up secure chat… this can take half a minute.';
      const key = await mx.setUp(pass.value); pass.value = '';
      stepSaveKey(key);
    } catch (err) { pass.value = ''; show(err.message); }
  }

  // No chat account yet (the admin made on the setup page, or a Logos older than its chat server): made with your
  // Logos password, then connected and set up in one go.
  function stepMake() {
    const pass = h('input', { id: 'mx-pass', type: 'password', autocomplete: 'current-password' });
    const msg = note();
    const go = h('button', { type: 'submit', class: 'btn mx-make' }, 'Make chat account');
    box.fill(intro({ title: 'Chats & devices', short: 'You have no chat account yet.',
      more: 'It has your username and the same password as Logos.' }),
    block('mx-connect', steps(0, FIRST), h('form', { class: 'settings-form st-form', onsubmit: async (e) => {
      e.preventDefault();
      go.disabled = true; msg.textContent = 'Making your chat account…';
      try {
        const r = await api('/api/v2/me/chat-account', { method: 'POST', body: { password: pass.value } });
        const out = await r.json().catch(() => ({}));
        if (!r.ok && out.error !== 'exists') { msg.textContent = out.message || `Could not make it (HTTP ${r.status}).`; go.disabled = false; return; }
        msg.textContent = 'Connecting… the first time this browser fetches about 2 MB.';
        await mx.connect(me, pass.value);
      } catch (err) { msg.textContent = err.httpStatus === 403 ? 'That password was not accepted.' : `Could not connect: ${err.message}`; go.disabled = false; return; }
      await afterConnect(pass, msg, go);
    } },
    ...field('mx-user', 'Your chat account', h('input', { id: 'mx-user', type: 'text', value: me, readonly: true })),
    ...field('mx-pass', 'Logos password (used once, never kept)', revealable(pass)),
    h('div', { class: 'row' }, go), msg)));
  }

  // Connected before, with no identity yet (a set-up that stopped): the same set-up, with the chat password. `resume`:
  // the identity was made here but never stored under a recovery key (mx.keyMissing); no password is needed to finish.
  function stepSetUp(why = '', resume = false) {
    const pass = h('input', { id: 'mx-pass', type: 'password', autocomplete: 'current-password' });
    const msg = note();
    if (why) msg.textContent = `Could not set up: ${why}`;
    const go = h('button', { type: 'submit', class: 'btn mx-setup' }, resume ? 'Finish set-up' : 'Set up');
    box.fill(intro({ title: 'Chats & devices', short: resume ? 'Your recovery key is not made yet.' : 'Set up secure chat on your account.' }),
    block('mx-connect', steps(1, FIRST), h('form', { class: 'settings-form st-form', onsubmit: async (e) => {
      e.preventDefault();
      go.disabled = true;
      await afterConnect(pass, msg, go);
    } },
    ...(resume ? [] : field('mx-pass', 'Chat password (used once, never kept)', revealable(pass))),
    h('div', { class: 'row' }, go), msg)));
  }

  // Not a secure page (plain http to an address other than localhost): the browser gives no Web Crypto, so nothing can be
  // set up, unlocked or re-keyed here (mx.secure).
  function stepInsecure() {
    box.fill(block('mx-insecure', emptyState({ icon: 'lock', heading: mx.NEEDS_HTTPS.replace(/\.$/, ''), text: mx.openHttps(isAdmin()) })));
  }

  // The new recovery key, shown once: copied or downloaded, then Done. Logos does not keep it. Already in use: closing
  // the page here loses only this sight of it (Recovery key › New key makes another on this device).
  function stepSaveKey(key) {
    const status = note();
    const saved = h('input', { type: 'checkbox', id: 'mx-key-saved' });
    const go = h('button', { type: 'submit', class: 'btn mx-key-done', disabled: true }, 'Done');
    saved.addEventListener('change', () => { go.disabled = !saved.checked; });
    box.fill(intro({ title: 'Chats & devices', short: 'Save this key.',
      keep: 'You need it to connect another device and read earlier messages. It is shown only now.' }),
    block('mx-connect', steps(1, FIRST), h('form', { class: 'settings-form st-form mx-first-key', onsubmit: (e) => {
      e.preventDefault();
      if (!saved.checked) return;
      key.privateKey?.fill?.(0); key.encoded = '';
      show();
    } },
    h('p', { class: 'mono mx-new-key', tabindex: '0' }, key.encoded),
    h('div', { class: 'row' }, keyButtons(key, status)),
    h('label', { class: 'ask-check', for: 'mx-key-saved' }, saved, ' ', 'I have saved it somewhere safe'),
    status,
    h('div', { class: 'row' }, go))));
  }
  // Copy and Download for a recovery key (the first one, and a new one).
  function keyButtons(key, status) {
    const copy = h('button', { type: 'button', class: 'btn quiet small mx-key-copy', onclick: async () => {
      try { await navigator.clipboard.writeText(key.encoded); status.textContent = 'Copied.'; } catch (e) { status.textContent = 'Could not copy: select the key and copy it.'; }
    } }, 'Copy');
    const download = h('button', { type: 'button', class: 'btn quiet small mx-key-download', onclick: () => {
      const url = URL.createObjectURL(new Blob([`Logos chat recovery key for ${me}\n\n${key.encoded}\n`], { type: 'text/plain' }));
      const a = h('a', { href: url, download: 'logos-recovery-key.txt' }); document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000); status.textContent = 'Downloaded as logos-recovery-key.txt.';
    } }, 'Download');
    return [copy, download];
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

  // A new recovery key (4 Dec): checked first (this device must hold your chat keys), then made here and shown once
  // with Copy and Download; it is put in place only after "I have saved it" and Use this key, so closing before
  // that changes nothing. mx.js says why it can or cannot (recoveryCheck, rotateRecoveryKey).
  async function makeRecoveryKey(btn, msg) {
    btn.disabled = true; msg.textContent = '';
    try {
      let state;
      try { state = await mx.recoveryKeyState(); } catch (err) { msg.textContent = `Could not check your chat keys: ${err.message}`; return; }
      if (!state.ok) {
        await ask({ title: 'This device cannot make a new key', no: 'Close', yes: 'OK',
          text: state.code === 'keys_missing'
            ? 'It does not hold your chat keys. Make the new key on a device that does (one you unlocked with your recovery key), or disconnect this one and connect it again with your current key first.'
            : 'Your chat account has no encryption set up yet.' });
        return;
      }
      let freshBackup = false;
      if (state.backup === 'missing') {
        const a = await ask({ title: 'Start a new message backup too?', yes: 'Go on', danger: true,
          text: 'This device does not hold the key to your message backup. A new recovery key can only open a new backup: it will hold the messages this device can read. Messages only your other devices can read will not be in it.',
          check: 'Start a new backup of my messages' });
        if (!a || !a.checked) { if (a) msg.textContent = 'Nothing changed: tick the box to start a new backup, or make the key on another device.'; return; }
        freshBackup = true;
      } else if (!await ask({ title: 'Make a new recovery key?', yes: 'Make a new key',
        text: 'Your old recovery key stops working once the new one is in use. Your devices stay connected and verified, and your agents keep answering them.' })) return;
      let key;
      try { key = await mx.newRecoveryKey(); } catch (err) { msg.textContent = `Could not make a key: ${err.message}`; return; }
      await showRecoveryKey(key, freshBackup, msg);
    } finally { btn.disabled = false; }
  }
  function showRecoveryKey(key, freshBackup, msg) {
    return new Promise((done) => {
      const status = h('p', { class: 'when', role: 'status' });
      const saved = h('input', { type: 'checkbox', id: 'mx-key-saved' });
      const use = h('button', { type: 'submit', class: 'btn', disabled: true }, 'Use this key');
      saved.addEventListener('change', () => { use.disabled = !saved.checked; });
      const [copy, download] = keyButtons(key, status);
      let used = false;
      const d = dialog({ label: 'Your new recovery key', form: true, cls: 'mx-key-sheet', onClose: () => {
        key.privateKey?.fill?.(0); key.encoded = '';
        if (!used) msg.textContent = 'Nothing changed: your old recovery key still works.';
        done(used);
      }, onsubmit: async (e) => {
        e.preventDefault();
        if (!saved.checked) return;
        use.disabled = true; saved.disabled = true; status.textContent = 'Putting the new key in place…';
        try {
          const out = await mx.useRecoveryKey(key, { freshBackup });
          used = true;
          msg.textContent = `Your new recovery key is in use; the old one no longer works.${out.backup === 'new' ? ' A new message backup was started.' : ''}`;
          d.close();
        } catch (err) {
          status.textContent = err.code === 'backup_key_missing' || err.code === 'keys_missing' || err.code === 'not_stored'
            ? err.message : `Could not put the new key in place: ${err.message}. Your old recovery key still works.`;
          saved.disabled = false; use.disabled = !saved.checked;
        }
      } },
      h('h2', {}, 'Your new recovery key'),
      h('p', {}, 'Save it somewhere safe, away from this device: a password manager, or printed. It is shown only now; Logos does not keep it.'),
      h('p', { class: 'mono mx-new-key', tabindex: '0' }, key.encoded),
      h('div', { class: 'row' }, copy, download),
      h('label', { class: 'ask-check', for: 'mx-key-saved' }, saved, ' ', 'I have saved it somewhere safe'),
      status,
      h('div', { class: 'row' }, use, h('button', { type: 'button', class: 'btn quiet ask-no', onclick: () => d.close() }, 'Cancel')));
    });
  }

  // Done (22 Nov: the person need not know the plumbing): one row saying all is well; the devices one line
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
    // 4 Dec: signing out of Logos used to disconnect chat every time; now each person chooses.
    const outNote = note();
    const onSignOut = setRow({ title: 'When I sign out of Logos', cls: 'mx-on-signout',
      more: optionWords({ 'ask me': 'Signing out asks; chat stays connected unless you tick the box.',
        'keep chat connected': 'Signing back in needs no chat password or recovery key. Right for your own phone or computer.',
        'disconnect chat': 'Chat is signed out here and its keys forgotten at every sign out. Right for a shared computer.' }),
      control: choice({ name: 'signout_chat', label: 'When I sign out of Logos', value: getPref('signout_chat', 'ask'),
        onPick: (v) => say(outNote, setPref('signout_chat', v)),
        options: [{ value: 'ask', label: 'Ask me', short: 'Each time' }, { value: 'keep', label: 'Keep chat connected', short: 'My own device' },
          { value: 'drop', label: 'Disconnect chat', short: 'A shared computer' }] }) });
    const keyNote = note();
    const newKey = actionRow({ title: 'Make a new recovery key', short: 'The old one stops working.', more: 'Make one if yours is lost or someone else has seen it.',
      label: 'New key', btnCls: 'mx-newkey', onClick: (e) => makeRecoveryKey(e.currentTarget, keyNote) });
    box.fill(group('This device', thisDevice, onSignOut, outNote), group('Recovery key', { cls: 'mx-recovery', after: keyNote }, newKey),
      devGroup, group('', { cls: 'mx-end' }, disconnect));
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

  async function show(why = '') {
    if (!mx.secure()) return stepInsecure();
    if (!mx.saved()) return stepAccount();
    box.fill(loading());
    try {
      if (await mx.keyMissing()) { stepSetUp(why, true); return; }
      if (await mx.isVerified()) { if (done) done(); else stepDone(); return; }
      if (await mx.hasIdentity()) stepUnlock(); else stepSetUp(why);
    }
    catch (e) { box.fill(block('', h('div', { class: 'notice' }, `This device could not connect to your chats: ${e.message}`),
      h('button', { type: 'button', class: 'btn quiet', onclick: async () => { await mx.disconnect(); show(); } }, 'Start again'))); }
  }
  show();
  return box.nodes;
}
// Phone notifications (F37): on or off for this device, a test, and your other devices that have them.
// 3 Dec (one row shape): each a row; the page's explanation one line with More.
// This phone's alerts (Settings › Notifications › This phone; and a step of the first-run setup, onboarding.js): on or
// off for this device, a test, the other devices, and what an alert shows.
export function thisPhoneGroup(state) {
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
      on: { short: 'On for this phone.', more: 'Your agents\' messages, the people in your groups, and the kinds below set to Alert (requests, reminders, timers and the like) arrive as notifications.' },
      off: { short: 'Off for this phone.', more: 'Turn them on to hear about new messages without opening Logos.' },
      blocked: { keep: 'Notifications are blocked for this site. Allow them in the browser\'s site settings, then come back.' },
      unsupported: { keep: 'This browser cannot show notifications. On Android, open Logos from its icon on your home screen (in Chrome).' },
    }[st] || {};
    const others = (info.devices || []).filter((d) => d.pushkey !== (localStorage.getItem('logos.push.pushkey') || ''));
    // On or off is a switch (3 Dec: the rows' rules). Switching on asks the browser's permission; if that is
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
  // What an alert shows (23 Nov): who wrote it, or nothing but "Logos · New message" (nothing about who
  // or which chat on the lock screen). Messages are end-to-end encrypted: an alert never has a person's words, only an agent's first words.
  // What your lock screen shows is privacy: the short line says it for the choice made, always in view.
  const cNote = savedNote();
  const SAYS = { who: h('span', {}, 'Shows who wrote, or the group, and for an agent\'s reply its first words: "', hhName(true), ' · The green bin goes out tonight". A person\'s message says only "New message".'),
    private: 'Shows only "Logos · New message", or for other alerts only what kind they are ("A reminder", "A timer is done", "Something on the noticeboard"), with no name or group on your lock screen, and no event, timer or notice title. Tapping it opens the whole of it in Logos.' };
  const LOCK = { who: 'Lock screen: who wrote, and an agent’s first words.', private: 'Lock screen: only “Logos · New message”, “A reminder” and the like.' };
  const privacy = setRow({ title: 'What an alert shows', short: LOCK[getPref('alerts', 'who')] || LOCK.who, more: optionWords({ 'who wrote it': SAYS.who, nothing: SAYS.private }),
    cls: 'notify-privacy',
    control: choice({ name: 'alerts', label: 'What an alert shows', value: getPref('alerts', 'who'),
      onPick: (v) => { privacy.querySelector('.st-short').textContent = LOCK[v]; say(cNote, setPref('alerts', v)); },
      options: [{ value: 'who', label: 'Who wrote it', short: 'The sender, and an agent’s first words' }, { value: 'private', label: 'Nothing', short: 'Only “Logos · New message”' }] }) });
  show();
  return group('This phone', { cls: 'notify-this-phone', list: box, after: [msg, cNote] });
}
function notifications(state, focus = '') {
  const settingsP = getJSON('/api/v2/notifications/settings');
  settingsP.catch(() => {});
  return [
    intro({ title: 'Notifications', short: 'Alert: also on your phone. Quiet: here only. Off: not shown.',
      more: 'Messages are end-to-end encrypted: an alert never has a person\'s words, only an agent\'s first words (see What an alert shows).' }),
    thisPhoneGroup(state),
    pauseSection(settingsP), onScreen(), ...kindSections(settingsP, focus)];      // (11 Dec: the after-updates switch is on What's new only)
}

// On screen (2 Dec): where the page's own messages appear on a computer (notices.js: can't reach Logos, Logos has
// been updated, the chat open in another window), moved there at once; and whether "Logos has been updated" asks or
// starts the page over by itself once nothing is being typed. A phone always shows them just under its top bar
// (can't reach Logos, Logos was updated: just above its bottom bar).
function onScreen() {
  const note = savedNote(), rNote = savedNote();
  // Two rows (setting.js): the corner, its picture beside the dropdown (in the sheet on a phone); and what an update does.
  const pic = (v) => () => h('span', { class: 'note-corner-pic', 'data-c': v });
  return group('On screen', { cls: 'notify-on-screen', after: [note, rNote] },
    setRow({ title: 'Where messages appear', short: 'On this computer.', cls: 'note-corner-row',
      more: 'Where messages appear on this computer: can’t reach Logos, Logos has been updated, the chat is open in another window. On a phone they show just under the top bar, and can’t reach Logos and Logos was updated just above the bottom bar.',
      control: choice({ name: 'notice_corner', label: 'Where messages appear on this computer', value: getPref('notice_corner', 'tr'),
        onPick: (v) => { notices.setCorner(v); say(note, setPref('notice_corner', v)); },
        options: Object.entries(notices.CORNERS).map(([v, label]) => ({ value: v, label, pic: pic(v) })) }) }),
    setRow({ title: 'When Logos has been updated', cls: 'update-reload-row',
      more: optionWords({ 'ask me': 'A message says Logos has been updated, with a Reload button.',
        'reload by itself': 'The page starts over by itself once nothing is being typed.' }),
      control: choice({ name: 'update_reload', label: 'When Logos has been updated', value: getPref('update_reload', 'ask'),
        onPick: (v) => say(rNote, setPref('update_reload', v)),
        options: [{ value: 'ask', label: 'Ask me', short: 'A message offers Reload' }, { value: 'auto', label: 'Reload by itself', short: 'When I’m not typing' }] }) }));
}

// Muting by kind (30 Nov): per kind of notification, Alert (also on your phone), Quiet (in Notifications
// only) or Off; and per kind of agent conversation, Show or Off. Kept with your login; the server filters.
// A kind with only Show and Off is a switch; the others a choice (setting.js). A kind that cannot be Off offers only
// what it allows, with the reason always in view.
const LEVEL = { alert: ['Alert', 'In Notifications and on your phone'], quiet: ['Quiet', 'In Notifications only, no phone alert'],
  show: ['Show', 'In Notifications'], off: ['Off', 'Not shown'] };
export function levelControl(name, label, levels, value, onPick) {   // Settings › Backups' Alerts row too
  if (levels.length === 2 && levels.includes('show') && levels.includes('off')) {
    return toggle({ id: name, label, checked: value !== 'off', onChange: (on) => onPick(on ? 'show' : 'off') });
  }
  return choice({ name, label, value, onPick, options: levels.map((v) => ({ value: v, label: LEVEL[v][0], short: LEVEL[v][1] })) });
}
const SELF_EVIDENT = new Set(['timers', 'birthdays', 'brain', 'updates', 'mail_drafts', 'calendar_alerts', 'health', 'skill_share']);   // the title says it all
function kindRow(k, control, cls = '', attrs = {}) {
  const short = SELF_EVIDENT.has(k.id) ? '' : (k.short || '');           // a kind with no line of its own: its words sit behind ⓘ, the title says it
  return setRow({ title: k.name, short, more: short !== (k.text || '') ? (k.text || k.short) : null, control, cls: `notify-kind${cls}`, attrs: { 'data-kind': k.id, ...attrs },
    keep: k.locked ? `Cannot be turned off: ${k.locked.charAt(0).toLowerCase()}${k.locked.slice(1)}` : [] });
}
// The kinds in a few groups of their own (3 Dec: a wide screen sets them side by side), in the server's order
// within each; a kind not listed here goes in the last.
const KIND_GROUPS = [
  ['Messages', ['agent_messages', 'speaker_chat', 'people_messages']],
  ['Waiting on you', ['requests', 'network', 'speaker']],
  ['Calendar and time', ['calendar_alerts', 'timers', 'calendar_suggestions', 'birthdays']],
  ['Email', ['mail_drafts', 'mail_not_sent']],
  ['Logos and home', ['agent_problems', 'homelab', 'brain', 'skill_share', 'updates', 'health', 'voice', 'permissions', 'account']],
];
function kindSections(settingsP, focus) {
  const kinds = slot(group('Kinds of notification', { cls: 'notify-kinds-group', list: h('div', { class: 'notify-kinds' }, loading('rows', 4)) }));
  // The feed itself (13 Dec: no longer on Notifications): opened from here, at the top of its switches.
  const feed = openRow({ title: 'All conversations', short: 'What your agents tell and ask each other', href: '#/noticeboard/log', cls: 'convo-feed' });
  const always = h('div', { class: 'notify-always' });
  const rare = h('div', { class: 'notify-rare' });
  const convos = h('div', { class: 'notify-kinds' }, feed, loading('rows', 2));
  const more = foldMore('More kinds', rare);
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
      // Homelab alerts (30 Nov): one line per Home widget that can raise a problem, each its own choice.
      return [kindRow(g, null, ' notify-head'), ...widgets.map((w) => setRow({ title: w.name, cls: 'notify-kind notify-sub st-sub',
        attrs: { 'data-kind': w.id, 'data-widget': w.widget },
        control: levelControl(`notify-${w.widget}`, `${g.name}: ${w.name}`, w.levels, w.level, save(w.id)) }))];
    };
    const all = d.groups || [];
    const placed = new Set(KIND_GROUPS.flatMap(([, ids]) => ids));
    const locked = all.filter((g) => g.locked);
    // Kinds that cannot be turned off are one "Always on" line; their Alert or Quiet choice sits under More kinds.
    if (locked.length) {
      const NAMED = { people_messages: 'Messages from people', requests: 'requests', network: 'sites', speaker: 'the speaker', permissions: 'your agents', account: 'your account' };
      always.replaceChildren(group('', { label: 'Always on', cls: 'notify-kinds-group' }, setRow({ title: 'Always on', cls: 'notify-always-row',
        short: locked.map((g) => NAMED[g.id] || g.name).join(', '),
        more: locked.map((g) => `${g.name}: ${g.locked}`) })));
    }
    const sets = KIND_GROUPS.map(([title, ids]) => [title, all.filter((g) => ids.includes(g.id) && !g.locked)]).filter(([, gs]) => gs.length);
    const other = all.filter((g) => !placed.has(g.id) && !g.locked);
    // "Saved" under the last of them.
    kinds.fill(sets.map(([title, gs], i) => group(title, { label: `Kinds of notification: ${title}`, cls: 'notify-kinds-group',
      after: i === sets.length - 1 ? note : null }, ...gs.flatMap(rowsOf))));
    rare.replaceChildren(...(locked.length ? [group('Always on', { label: 'Kinds of notification: always on', cls: 'notify-kinds-group' }, ...locked.flatMap(rowsOf))] : []),
      ...(other.length ? [group('Other kinds', { label: 'Kinds of notification: other kinds', cls: 'notify-kinds-group' }, ...other.flatMap(rowsOf))] : []),
      group('Agent conversations', { label: 'Agent conversations', list: convos, after: cNote, note: 'A request waiting on you always shows.' }));
    const off = new Set((d.conversations || []).filter((c) => c.level === 'off').map((c) => c.id));
    convos.replaceChildren(feed, ...(d.conversations || []).map((c) => kindRow(c, levelControl(`convo-${c.id}`, c.name, ['show', 'off'], c.level,
      (v) => { if (v === 'off') off.add(c.id); else off.delete(c.id); say(cNote, setPref('conversations_off', [...off])); }))));
    // From a widget's Alerts… link in Home › Edit: #/settings/notifications/<widget>, its line in view.
    const target = focus && (kinds.held.concat([rare]).map((g) => g.querySelector(`[data-widget="${CSS.escape(focus)}"]`)).find(Boolean));
    if (target) { if (rare.contains(target)) more.open(); requestAnimationFrame(() => { target.scrollIntoView({ block: 'center' }); target.classList.add('notify-focus', 'st-focus'); }); }
  }).catch(() => {
    kinds.fill(group('Kinds of notification', { cls: 'notify-kinds-group' }, setRow({ title: 'Kinds of notification', short: 'These choices could not be loaded just now.' })));
    convos.replaceChildren(feed);
  });
  return [...kinds.nodes, always, more.btn, more.body];
}

// Do not disturb: no phone alerts for an hour, or until tomorrow morning. Safety alerts, and an agent waiting on
// you, still come through. Kept with your login (notify_mute_until), so every device is quiet. When your mornings
// start is yours to set (30 Nov), weekdays and weekends apart (morning_time, morning_time_weekend), here or by
// telling your own agent. 3 Dec (no pills): one row, Off / For 1 hour / Until tomorrow morning; one row for the
// morning, its two times in a sheet.
const MORNING = MORNING_DEFAULT;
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
  let current = null, pausedTo = 0;
  const paintTimes = () => {
    timesBtn.setValue(timesWords());
    if (current) { const fresh = draw(pausedTo); current.replaceWith(fresh); current = fresh; }   // its option says the new time
  };
  const draw = (until) => {
    pausedTo = until;
    const on = until && until > Date.now() / 1000;
    let short = '';
    if (on) {
      const d = new Date(until * 1000);
      const sameDay = d.toDateString() === new Date().toDateString();
      short = `Paused until ${sameDay ? '' : 'tomorrow '}${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.`;
    }
    // 7 Dec review: the morning it ends at is that day's (a weekend's on a Friday), and a pause ending at it is
    // "Until tomorrow morning" even when that is under an hour away.
    const next = morning(times), nextDay = new Date(next * 1000);
    const value = !on ? 'off' : Math.abs(until - next) < 60 ? 'morning' : until - Date.now() / 1000 <= 3600 + 60 ? 'hour' : 'morning';
    const row = setRow({ title: 'Pause phone alerts', short, cls: `notify-pause${on ? ' paused' : ''}`,
      keep: 'Safety alerts and agents waiting on you still come through.',
      control: choice({ name: 'pause', label: 'Pause phone alerts', value, onPick: (v) => set(v === 'hour' ? Math.round(Date.now() / 1000) + 3600 : v === 'morning' ? Math.round(morning(times)) : 0),
        options: [{ value: 'off', label: on ? 'Resume now' : 'Off', short: on ? 'Phone alerts come again' : 'Phone alerts as usual' },
          { value: 'hour', label: 'For 1 hour', short: 'Everything still shows in Notifications' },
          { value: 'morning', label: 'Until tomorrow morning', short: `Until ${(weekend(nextDay) ? times.weekend : times.weekday) || MORNING} (your morning)` }] }) });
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
// Spotify (8 Dec; gateway/spotify_api.py, docs/music.md): each person connects their own account, and the household
// chooses the Spotify Connect speaker music plays on. Music is then asked for at the house speaker ("play some jazz").
// Anyone here gives it the Client ID of an app at developer.spotify.com once (10 Dec: not only whoever manages Logos).
const SPOTIFY_BACK = { connected: 'Spotify connected.', cancelled: 'Spotify was not connected.', expired: 'That took too long. Try again.',
  failed: 'Spotify did not finish the sign-in. Try again.',
  'not-added': '' };       // 10 Dec: said by the page itself, and kept there until connected (notConnected)
function spotifyPage(body) {
  let alive = true, changing = false;
  const box = slot(loading('rows', 2));
  const msg = answer('sp-msg');
  // Back from Spotify's own page (#/settings/spotify?spotify=connected): said once, and the address put back.
  const came = new URLSearchParams(location.hash.split('?')[1] || '').get('spotify');
  if (came) { msg.say(SPOTIFY_BACK[came] || '', came === 'connected' ? 'good' : came === 'cancelled' ? '' : 'bad'); history.replaceState(history.state, '', '#/settings/spotify'); }
  body.replaceChildren(blocks({ cls: 'sp-page' },
    intro({ title: 'Spotify', short: 'Ask the house speaker for music, from your own Spotify.',
      keep: 'Logos only starts, pauses and skips music. It never sees your password.',
      more: ['Say “play some jazz”, “play my liked songs” or “play the album Kind of Blue”, then “pause”, “next” or “what’s playing”.',
        'It plays on the speaker chosen below, which need not hear you: an Echo with its microphone off works.',
        'Disconnecting makes Logos forget your Spotify login.'] }), msg, ...box.nodes));
  const step = (n, ...kids) => h('li', { class: 'mail-step' }, h('span', { class: 'mail-n', 'aria-hidden': 'true' }, String(n)), h('div', {}, ...kids));
  const errOf = async (r) => { const d = await r.json().catch(() => ({})); return d.message || d.error || 'That did not work.'; };

  async function load() {
    let d;
    try { d = await getJSON('/api/v2/spotify'); } catch (e) { box.fill(h('p', { class: 'none' }, 'Spotify settings could not be loaded just now.')); return; }
    if (!alive) return;
    if (!d.configured || changing) return setUp(d);
    if (!d.account) return notConnected(d);
    connected(d);
  }

  async function connect(btn) {
    btn.disabled = true; msg.say('Opening Spotify…', 'wait');
    const r = await api('/api/v2/spotify/connect', { method: 'POST' }).catch(() => null);
    btn.disabled = false;
    if (!r || !r.ok) { msg.say(r ? await errOf(r) : 'Logos did not answer.', 'bad'); return; }
    const out = await r.json().catch(() => ({}));
    if (out.url) location.href = out.url;
  }
  const connectButton = (label) => { const b = h('button', { type: 'button', class: 'btn sp-connect', onclick: () => connect(b) }, label); return b; };
  // Whoever manages Logos can put in a different app (a wrong ID pasted).
  const changeApp = (d) => (d.can_configure ? group('For whoever manages Logos', { cls: 'sp-app' }, actionRow({ title: 'The Logos app at Spotify', short: 'Put in a different Client ID.',
    label: 'Change', btnCls: 'sp-change-app', onClick: () => { changing = true; msg.say(''); setUp(d); } })) : '');

  // Once per Logos: the app at Spotify that every person here signs in through.
  function setUp(d) {
    const address = location.origin + (d.callback || '/api/v2/spotify/callback');
    const uri = h('input', { id: 'sp-redirect', type: 'text', readonly: '', value: address, 'aria-label': 'Redirect URI', onfocus: (e) => e.target.select() });
    const id = h('input', { id: 'sp-app', type: 'text', autocomplete: 'off', autocapitalize: 'none', spellcheck: 'false', placeholder: '32 letters and digits' });
    const save = h('button', { type: 'submit', class: 'btn' }, 'Save');
    box.fill(block('st-form mail-walk sp-setup', h('p', {}, 'One-time setup for this Logos (about 5 minutes). After this, everyone connects their own Spotify here.'),
      h('ol', { class: 'plain mail-steps' },
        step(1, h('strong', {}, 'Make an app at Spotify'), h('p', { class: 'when' }, 'At ', h('a', { href: 'https://developer.spotify.com/dashboard', target: '_blank', rel: 'noopener' }, 'developer.spotify.com › Dashboard'),
          ', sign in with a Premium account, then Create app. Any name will do, such as “Logos”.')),
        step(2, h('strong', {}, 'Add this Redirect URI, exactly'), h('div', { class: 'row' }, uri,
          navigator.clipboard ? h('button', { type: 'button', class: 'btn quiet small sp-copy', onclick: async () => { try { await navigator.clipboard.writeText(address); msg.say('Address copied.', 'good'); } catch (e) { /* select it */ } } }, 'Copy') : ''),
          h('p', { class: 'when' }, 'It is the address you open Logos on, and must start with https.')),
        step(3, h('strong', {}, 'Tick “Web API”'), h('p', { class: 'when' }, 'Under “Which API/SDKs are you planning to use?”, then Save. For each other person who will connect, add their name and Spotify email under User Management.')),
        step(4, h('strong', {}, 'Paste the Client ID'), h('p', { class: 'when' }, 'From the app’s Settings page at Spotify. There is no secret to copy.'),
          h('form', { class: 'form', onsubmit: async (e) => {
            e.preventDefault(); save.disabled = true; msg.say('Saving…', 'wait');
            const r = await api('/api/v2/spotify/app', { method: 'PUT', body: { client_id: id.value.trim() } }).catch(() => null);
            save.disabled = false;
            if (!r || !r.ok) { msg.say(r ? await errOf(r) : 'Not saved: Logos did not answer.', 'bad'); return; }
            changing = false; msg.say('Saved. One more step: connect your own Spotify below.', 'good'); load();
          } }, h('label', { for: 'sp-app', class: 'field-label' }, 'Client ID'), id,
          h('div', { class: 'row' }, save, d.configured ? h('button', { type: 'button', class: 'btn quiet', onclick: () => { changing = false; msg.say(''); load(); } }, 'Back') : ''))))));
  }

  function notConnected(d) {
    // 8 Dec: said large. Saving the Client ID connects nobody, and a quiet row here read as "done" (the speaker then
    // answered "Nothing is playing").
    // 10 Dec: Spotify refused this account (the app there does not list it). Kept until connected, with who to ask.
    if (d.refused) {
      box.fill(steps(d), h('div', { class: 'sp-todo sp-mine sp-refused st-content', role: 'status' },
        h('h3', {}, 'Spotify refused your account'),
        d.is_owner ? h('p', {}, 'Add this account’s Spotify email to the Logos app at Spotify, under User Management, then try again. ', dashboard())
          : h('p', {}, `Ask ${d.owner || 'whoever set up Spotify here'} to add your Spotify email to the Logos app at Spotify, then try again.`),
        d.is_owner ? '' : h('p', { class: 'when' }, 'It must be the email your Spotify account uses.'),
        h('div', { class: 'row' }, connectButton('Try again'))),
      others(d), changeApp(d));
      return;
    }
    box.fill(steps(d), h('div', { class: 'sp-todo sp-mine st-content', role: 'status' },
      h('h3', {}, 'Your Spotify is not connected yet'),
      h('p', {}, 'Spotify is set up on this Logos, but that connects nobody. Until you connect your own account, the speaker cannot play, pause or skip your music.'),
      h('p', { class: 'when' }, 'Not connected. Each person connects their own. Spotify Premium is needed.'),
      h('div', { class: 'row' }, connectButton('Connect Spotify'))),
    others(d), changeApp(d));
  }

  // Where this person is of the three steps, until all are done: added to Logos, their own account, the speaker.
  function steps(d) {
    const chosen = !!(d.player && d.player.name), mine = !!d.account && !d.stale;
    if (mine && (chosen || !d.in_household)) return '';
    const next = !mine ? 2 : 3;
    const li = (n, text) => h('li', { class: `sp-step${n < next ? ' done' : n === next ? ' next' : ''}`, 'aria-current': n === next ? 'step' : null },
      h('span', { class: 'mail-n', 'aria-hidden': 'true' }, n < next ? '✓' : String(n)), h('span', {}, text, n < next ? h('span', { class: 'when' }, ' · done') : n === next ? h('span', { class: 'when' }, ' · next') : ''));
    return h('ol', { class: 'plain sp-steps', 'aria-label': 'Steps to music at the speaker' }, li(1, 'Spotify added to this Logos'), li(2, 'Connect your own Spotify'), li(3, 'Choose the speaker music plays on'));
  }

  const dashboard = () => h('a', { href: 'https://developer.spotify.com/dashboard', target: '_blank', rel: 'noopener' }, 'Open Spotify’s dashboard');
  function others(d) {
    const names = d.others || [], waiting = d.waiting || [];
    // 10 Dec: Spotify lets in only the accounts listed at the app, so whoever made it has a standing row for that,
    // which names who waits.
    const add = d.is_owner ? setRow({ title: waiting.length ? `Waiting to be added: ${waiting.join(', ')}` : 'Add someone else', cls: `sp-add${waiting.length ? ' bad' : ''}`,
      short: 'At Spotify: the Logos app › User Management. Their name and the email their Spotify account uses.',
      more: ['Spotify allows five people besides you. They then press Connect Spotify here.'],
      control: h('a', { class: 'btn quiet small sp-add-go', href: 'https://developer.spotify.com/dashboard', target: '_blank', rel: 'noopener' }, 'Open Spotify') }) : '';
    if (!names.length && !add) return '';
    return group('Other people', { cls: 'sp-others' }, names.length ? setRow({ title: `Also connected here: ${names.join(', ')}.`, short: 'The speaker tells by your voice whose Spotify to use.',
      more: [`Or say whose: “play some jazz on ${names[0]}’s Spotify”. When it cannot tell, it asks whose.`] }) : '', add);
  }

  function connected(d) {
    const a = d.account;
    const again = d.stale || d.devices_error === 'sign_in_again';
    const mine = again
      ? setRow({ title: a.name || 'Your Spotify', short: 'Needs connecting again.', keep: ['Spotify no longer accepts the login Logos kept.'], cls: 'sp-mine bad', control: connectButton('Connect again') })
      : setRow({ title: a.name || 'Your Spotify', short: a.premium === false ? 'Not Premium: Spotify will refuse to play.' : 'Connected.', cls: `sp-mine${a.premium === false ? ' bad' : ''}` });      // null: Spotify did not say the plan (10 Dec)
    const disconnect = actionRow({ title: 'Disconnect', short: 'Logos forgets your Spotify login.', label: 'Disconnect', danger: true, cls: 'sp-disconnect',
      btnAttrs: { 'aria-label': 'Disconnect your Spotify' }, onClick: async () => {
        if (!await ask({ title: 'Disconnect your Spotify?', text: 'Logos forgets the login. Music can no longer be asked for from your Spotify until you connect it again.', yes: 'Disconnect', danger: true })) return;
        const r = await api('/api/v2/spotify', { method: 'DELETE' }).catch(() => null);
        msg.say(r && r.ok ? 'Disconnected.' : r ? await errOf(r) : 'Logos did not answer.', r && r.ok ? 'good' : 'bad');
        load();
      } });
    // What Spotify says this account plays now (8 Dec): music started from another account is not seen here.
    const n = d.now;
    const nowRow = again || !n ? '' : setRow({ title: 'Playing now', cls: 'sp-now',
      short: n.title ? `${n.title}${n.by ? ` by ${n.by}` : ''}${n.device ? `, on ${n.device}` : ''}${n.playing ? '' : ' (paused)'}` : n.device ? `Nothing, on ${n.device}` : 'Nothing on this account',
      keep: n.title && n.playing ? [] : ['The speaker can pause and skip only music played from a Spotify account connected here.'] });
    const chosen = !!(d.player && d.player.name);
    const pickOne = !again && d.in_household && !chosen ? h('div', { class: 'sp-todo sp-pick st-content', role: 'status' }, h('h3', {}, 'One step left: choose the speaker'),
      h('p', {}, 'You are connected. Music cannot be asked for at the speaker until one is chosen under “Speaker for music” below.')) : '';
    box.fill(steps(d), pickOne, group('Your account', { cls: 'sp-account' }, mine, nowRow, disconnect), d.in_household ? playsOn(d, again) : '', others(d), changeApp(d));
  }

  // The household's speaker: one of the Spotify Connect speakers Spotify offers this account now.
  function playsOn(d, again) {
    const chosen = d.player && d.player.name ? d.player : null;
    const devices = d.devices || [];
    const pick = async (name, id) => {
      msg.say('Saving…', 'wait');
      const r = await api('/api/v2/spotify/player', { method: 'PUT', body: { name, id } }).catch(() => null);
      msg.say(r && r.ok ? (name ? `Music plays on ${name}.` : 'No speaker chosen.') : r ? await errOf(r) : 'Not saved: Logos did not answer.', r && r.ok ? 'good' : 'bad');
      load();
    };
    const look = (o) => actionRow({ label: 'Look again', btnCls: 'sp-look', onClick: () => { msg.say(''); load(); }, ...o });
    const rows = [setRow({ title: 'Music plays on', short: chosen ? chosen.name : 'Not chosen yet', cls: 'sp-player',
      keep: [d.household ? `For everyone in ${d.household}.` : 'For everyone here.'] })];
    if (again) rows.push(setRow({ title: 'No speakers to show', short: 'Connect your Spotify again to see its speakers.', cls: 'sp-none' }));
    else if (d.devices_error) rows.push(look({ title: 'No speakers to show', short: 'Spotify could not be reached just now.', cls: 'sp-none' }));
    else if (!devices.length) rows.push(look({ title: 'No speaker is awake', short: 'Spotify lists a speaker only while it is awake.', cls: 'sp-none',
      more: ['Start any song on it from the Spotify app once, then look again.'] }));
    else {
      for (const dev of devices) {
        const is = !!chosen && (dev.id === chosen.id || dev.name === chosen.name);
        rows.push(setRow({ title: dev.name, short: is ? `${dev.type || 'Speaker'} · chosen` : dev.type || '', cls: `sp-device${is ? ' on' : ''}`, attrs: { 'data-device': dev.id },
          control: is ? null : button('Choose', () => pick(dev.name, dev.id), { attrs: { 'aria-label': `Play music on ${dev.name}` } }) }));
      }
    }
    if (chosen) rows.push(setRow({ title: 'Turn music off', short: 'No speaker: “play some jazz” does nothing until one is chosen again.', cls: 'sp-device sp-clear',
      control: button('Turn off', () => pick('', ''), { attrs: { 'aria-label': 'Choose no speaker for music' } }) }));
    if (devices.length && !again) rows.push(look({ title: 'A speaker missing?', short: 'Start any song on it from the Spotify app once, then look again.', cls: 'sp-missing' }));
    return group('Speaker for music', { cls: 'sp-speakers' }, ...rows);
  }

  load();
  return () => { alive = false; };
}

// F40 Email (23 Nov): connect your own mailbox here, no server commands. Gmail with an app password
// (links straight to Google's pages); Outlook.com with Microsoft's sign-in code, through the one Logos app
// that whoever manages Logos adds once (walked through below). Only your own mailboxes; read only, except reply drafts where a mailbox allows them (4 Dec).
// F43 (27 Nov): several mailboxes, Gmail and Outlook mixed: one card each, and "Add another mailbox".
function email(body, sub = '') {
  let alive = true, timer = null, adding = false;
  // #/settings/email/draft-<key> (a notification's link): that draft's sheet opens once the page has drawn.
  let wanted = /^draft-[\w-]{1,64}$/.test(sub) ? sub.slice(6) : '';
  const takeDraft = () => { const k = wanted; wanted = ''; return k; };
  const box = slot(loading('rows', 2));
  // A walk-through (typed fields and steps): one block of the page.
  const walk = (...kids) => box.fill(block('st-form mail-walk', ...kids));
  const msg = h('p', { class: 'when', role: 'status' });
  // What the agent may do with your mail is privacy: it stays in view, shortened; the rest is in the intro's "more".
  body.replaceChildren(blocks({ cls: 'mail-page' },
    intro({ title: 'Email', short: 'Your agent reads your mail to say what needs a reply.',
      keep: 'It never sends, deletes or moves mail (it only replaces its own drafts you haven\'t changed). No other agent sees it.',
      more: ['Every email it writes for you is saved in your Drafts (unless you turn that off below), for you to check and send yourself: here (Drafts to send) or in your own mail app. Only you can send.',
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
  function card(m, many, lowered = false) {
    const hl = m.health;
    const state = !hl ? 'Starting to read it…' : hl.error ? `The last refresh failed: ${hl.error}` : hl.synced ? `Up to date, checked ${checked(hl.synced)}` : 'Copying your recent mail…';
    const name = m.address || 'Your mailbox';
    const n = m.exclude.length;
    const dr = lowered ? '' : m.drafts_state === 'on' ? ' · drafts on' : m.drafts_state === 'reconnect' ? ' · reconnect for drafts' : '';
    // One line a mailbox (3 Dec): its address and how it is doing; tapping it opens the rest.
    return openRow({ title: name, short: `${m.kind === 'gmail' ? 'Gmail' : 'Outlook.com'} · ${state}${n ? ` · ${n} private` : ''}${dr}`,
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
      group('Private senders', { cls: 'mail-private', note: `Your agent never sees email from these, or what you send them${many ? ', in this mailbox' : ''}.` },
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
    box.fill(group('Mailboxes', { cls: 'mail-list' }, ...boxes.map((m) => card(m, many, !!d.drafts_lowered)),
      actionRow({ title: 'Another mailbox', short: 'Gmail or Outlook, mixed.', label: 'Add', btnCls: 'mail-more', btnAttrs: { 'aria-label': 'Add another mailbox' },
        onClick: () => { adding = true; msg.textContent = ''; choose(d, true); } })),
    outboxGroup(d, { reconnect: (m) => reconnect(d, m, true), openKey: takeDraft() }),      // E3 step 2: the drafts waiting for you to send
    draftsGroup(d, boxes),
    d.calendar ? calendarGroup(d.calendar) : '');
    if (shown) {
      const m = boxes.find((x) => x.id === shown.id);
      if (m) shown.body.replaceChildren(details(m, many)); else if (shown.close) shown.close();
    }
  }

  // E3 step 1 (4 Dec): "Let <agent> save drafts here", one switch a mailbox; on unless you turn it off (13 Dec: every
  // email your agent writes is saved in Drafts straight away, gateway/mail_host.py drafts_on). What it writes waits in that mailbox's Drafts for you to send; it never sends. An Outlook mailbox connected before
  // 4 Dec was connected read-only: a Reconnect button in view, and turning the switch on starts the reconnect.
  function draftsGroup(d, boxes) {
    const who = d.agent_name || 'your agent';
    const words = { on: 'On: every email it writes waits in your Drafts.', off: 'Off: drafts stay in the chat.',
      reconnect: 'Connected read-only: reconnect to allow drafts.' };
    const rows = [];
    for (const m of boxes) {
      const sw = toggle({ id: `mail-drafts-${m.id}`, label: `Let ${who} save drafts in ${m.address || 'this mailbox'}`, checked: !!m.drafts,
        onChange: (on) => setDrafts(d, m, on, sw) });
      rows.push(setRow({ title: m.address || 'Your mailbox', labelFor: sw.input.id, short: d.drafts_lowered ? '' : words[m.drafts_state] || words.off,
        cls: 'mail-drafts', attrs: { 'data-box': m.id }, control: sw }));
      // Saving drafts lowered for your agent in Settings › Permissions: off and greyed, your own choice kept.
      if (d.drafts_lowered) overrule(sw, true, { text: 'Turned off in Settings › Permissions by an admin. Your own choice is kept.' });
      if (m.kind === 'outlook' && !m.can_draft) {
        rows.push(actionRow({ title: 'Reconnect to allow drafts', short: 'Connected read-only; reading carries on.',
          label: 'Reconnect', cls: 'mail-reconnect-row', btnCls: 'mail-reconnect', btnAttrs: { 'aria-label': `Reconnect ${m.address || 'this mailbox'} to allow drafts` },
          onClick: () => reconnect(d, m) }));
      }
    }
    // (11 Dec: "Wait before sending" is gone: nothing is sent from Logos; the pref mail_send_wait is kept, unused, for the day it is.)
    return group('Reply drafts', { cls: 'mail-drafts-group', note: `${who} saves what it writes in your Drafts, for you to check and send. It never sends.` }, ...rows);
  }
  async function setDrafts(d, m, on, sw) {
    sw.input.disabled = true; msg.textContent = 'Saving…';
    const r = await api('/api/v2/mail/drafts', { method: 'PUT', body: { box: m.id, on } }).catch(() => null);
    sw.input.disabled = false;
    if (!r || !r.ok) { sw.input.checked = !on; msg.textContent = r ? await errOf(r) : 'Not saved: Logos did not answer.'; return; }
    const out = await r.json().catch(() => ({}));
    if (out.needs_reconnect) return reconnect(d, m);
    msg.textContent = on ? `Drafts on for ${m.address || 'this mailbox'}.` : `Drafts off for ${m.address || 'this mailbox'}: they stay in the chat.`;
    load();
  }
  // Microsoft's sign-in again for this mailbox, now asking to save drafts too; its login is renewed in place.
  // `send` (E3 step 2, "Reconnect to allow sending"): it asks to send as well, which only your own Send ever uses.
  async function reconnect(d, m, send = false) {
    if (!d.outlook_ready) { msg.textContent = 'Outlook is not set up on this Logos any more: ask whoever manages it.'; return; }
    msg.textContent = 'Asking Microsoft for a code…';
    const r = await api('/api/v2/mail/outlook', { method: 'POST', body: send ? { box: m.id, send: true } : { box: m.id } }).catch(() => null);
    if (!r || !r.ok) { msg.textContent = r ? await errOf(r) : 'Logos did not answer.'; return; }
    msg.textContent = `Sign in as ${m.address || 'that mailbox'} to allow ${send ? 'sending' : 'drafts'}.`;
    load();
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
      // Whoever manages Logos can put in a different app (a wrong ID pasted, 23 Nov).
      d.is_admin ? h('p', { class: 'when' }, h('button', { type: 'button', class: 'linkish', onclick: () => { msg.textContent = ''; outlookApp(); } }, 'Change the Logos app')) : '');
  }

  function showCode(d) {
    const s = d.signin;
    walk(h('ol', { class: 'plain mail-steps' },
      step(1, h('strong', {}, 'Open Microsoft\'s sign-in page'), h('p', {}, ext(s.url, s.url.replace(/^https:\/\//, '')))),
      step(2, h('strong', {}, 'Type this code'), h('p', { class: 'mail-code' }, s.code),
        navigator.clipboard ? h('button', { type: 'button', class: 'btn quiet small', onclick: async () => { try { await navigator.clipboard.writeText(s.code); msg.textContent = 'Code copied.'; } catch (e) { /* type it */ } } }, 'Copy the code') : ''),
      step(3, h('strong', {}, 'Sign in and allow "Logos mail"'), h('p', { class: 'when' }, s.send ? 'It asks to read your mail, save reply drafts and send. Logos sends only what you send yourself from this page; your agent never can. This page carries on by itself.'
          : 'It asks to read your mail and to save reply drafts, never to send. This page carries on by itself.'))),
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
        step(3, h('strong', {}, 'Mail permissions'), h('p', { class: 'when' }, 'API permissions › Add a permission › Microsoft Graph › Delegated: Mail.Read, Mail.ReadWrite (to save reply drafts) and offline_access (User.Read is there already). Mail.Send only if people are to send their drafts from Logos: each then reconnects their mailbox to allow it.')),
        step(4, h('strong', {}, 'Paste the Application (client) ID'), h('p', { class: 'when' }, 'From the app\'s Overview page.'),
          // Typed in a form sheet, its Save always in view (3 Dec).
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

  // C6 (3 Dec): dates in new email become suggestions on your calendar, switched here instead of in the agent's
  // file. It is one of the agent's own settings (docs/agent-settings.md): saved, then the agent is recreated with it,
  // after any reply it is writing (about a minute). Drawn once and kept, so the page loading again keeps its progress.
  let calRow = null, calSw = null, calPoll = null, calLocked = false, calLowered = false, updRow = null, updSw = null;
  const calNote = h('p', { class: 'when mail-cal-note', role: 'status' });
  function calendarGroup(c) {
    if (!calRow) {
      calSw = toggle({ id: 'mail-calendar', label: 'Calendar events from email', onChange: (on) => setCalendar(c.agent, on) });
      // 4 Dec (the household admin): a later email that changes an event already in your calendar changes it only if you
      // let it; off (the usual), the change waits on the Calendar screen like a new suggestion. Kept and enforced by the
      // calendar service (calendar_service.py auto_update), changed with your own key only, no restart.
      updSw = toggle({ id: 'mail-calendar-update', label: 'Update events when a later email changes them', onChange: (on) => setUpdates(on) });
      updRow = setRow({ title: 'Update events when a later email changes them', labelFor: 'mail-calendar-update', cls: 'mail-calendar-update',
        short: 'Off: the new time waits on your calendar for you to accept.', control: updSw,
        more: ['When a later email changes something already in your calendar (a delivery moved to Friday, a booking at another time), '
          + 'this decides what happens. Off: the change waits on the Calendar screen, with Change it and Discard, like a new suggestion. '
          + 'On: the event is changed straight away and your agent tells you in the chat.'] });
      updRow.hidden = true;
      calRow = group('Calendar', { cls: 'mail-calendar-group', after: calNote },
        setRow({ title: 'Calendar events from email', labelFor: 'mail-calendar', short: 'Dates in new email become suggestions on your calendar.', cls: 'mail-calendar',
          keep: c.locked || 'Changing it restarts your agent: about a minute without replies.', control: calSw,
          more: ['Every quarter of an hour your agent looks at your new email for dates (an appointment, a party, a delivery) '
            + 'and puts them on your calendar as suggestions, for you to Add or Discard on the Calendar screen.',
          'After you have added 3 suggestions from the same email address, events from that address go straight in, each one '
            + 'with Undo (in History: the gear on the Calendar screen). Discarding one of its suggestions starts the count again; "Ask first again" there stops it.',
          'Your agent restarts to use the change. If it is writing a reply, Logos waits for it to finish first; its memory and chats are kept.'] }),
        updRow);
      getJSON('/api/v2/me/calendar-email-updates').then((u) => {
        if (!u || u.error || typeof u.on !== 'boolean') return;
        updSw.input.checked = u.on; updRow.hidden = false;
      }).catch(() => {});
      if (c.apply && ['waiting', 'restarting'].includes(c.apply.state)) followCal(c.agent, c.apply);
    }
    calLocked = !!c.locked;
    // Turned off for this agent in Settings › Permissions (4 Dec): the lower of the two wins, so the switch shows off
    // and greyed with the line under it; what you chose is kept and comes back when it is turned back on there.
    const was = calLowered;
    calLowered = !!c.lowered;
    if (!calPoll || calLowered || was) overrule(calSw, calLowered, { value: c.value, disabled: calLocked || !!calPoll,
      text: 'Turned off in Settings › Permissions by an admin. Your own choice is kept.' });
    return calRow;
  }
  async function setUpdates(on) {
    updSw.input.disabled = true;
    calNote.textContent = 'Saving…';
    const r = await api('/api/v2/me/calendar-email-updates', { method: 'PUT', body: { on } }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    updSw.input.disabled = false;
    if (!r || !r.ok || d.error) { updSw.input.checked = !on; calNote.textContent = d.message || 'Not saved: Logos did not answer.'; return; }
    calNote.textContent = on ? 'Saved: a later email changes your events without asking.' : 'Saved: a later email’s change waits on your calendar for you.';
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
    calSw.input.disabled = calLowered;
    calNote.textContent = d.error === 'stopped' ? 'Saved. Your agent is stopped: it uses this once it is started again.'
      : 'Saved. Your agent uses it when it next restarts.';
  }
  function followCal(agent, job) {
    const running = ['waiting', 'restarting'].includes(job.state);
    calSw.input.disabled = running || calLocked || calLowered;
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
    ...top.nodes, ...box.nodes, speakerPrivateGroup(), speakerButtonGroup(), speakerVersionsGroup(), speakerUsingLink(), speakerTestsLink(), msg,
    // How fast it answers (16 Dec: it stood in Settings › Metrics, which is about Prometheus): whoever manages Logos only.
    ...speakerSpeed().nodes));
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
      h('p', { class: 'when' }, 'Logos understands these, but has no voice for them yet:'),
      h('div', { class: 'rows' }, more.map((l) => h('div', { class: 'row-item lang-more' }, h('strong', {}, l.name),
        h('span', { class: 'when' }, 'Needs a voice installed first')))),
      admin ? h('p', { class: 'when' }, 'Adding a voice is a change to Logos itself: see the voice guide in its docs.')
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
      text: d.problem || 'Home Assistant’s own voice answers until then. Your choices are kept.',
      action: { label: 'How to set it up', href: '#/settings/speaker/guide' } }));
  }
  getJSON('/api/v2/speaker').then((d) => {
    if (!alive) return;
    data = { installed: [{ code: 'en', name: 'English' }, { code: 'fr', name: 'French' }], more: [], ...d };
    const agents = d.agents || [];
    top.fill(serviceLine(data));
    if (!agents.length) { box.fill(emptyState({ icon: 'agents', heading: 'You have no agents yet', action: { admin: true, ask: 'for one', label: 'Household', href: '#/people' } })); return; }
    box.fill(...agents.map((a) => agentCard({ languages: ['en', 'fr'], ...a })));
  }).catch(() => box.fill(h('p', { class: 'none' }, 'The voices could not be loaded just now.')));
  return () => { alive = false; stop(); Object.values(urls).forEach((u) => URL.revokeObjectURL(u)); };
}

// Sites the agents may reach (E6; its own page since 28 Nov: "weird to see without paging, as that's
// going to become a lot over time"). By agent, a group each; a search; ten rows to a page (pager.js, 11 Dec). 3 Dec (
// lists one line each): a site opens its details, where it can be taken away or a Deny lifted early; "Add a site"
// adds one by hand (the server checks it as it checks an answer).
const SITES_PAGE = 10;
function sitesPage(body) {
  let alive = true, data = null, query = '';
  const shown = {};                    // agent -> the page of its rows that shows (pager.js)
  const msg = h('p', { class: 'when', role: 'status' });
  const list = slot(loading('rows', 3));
  const search = h('input', { type: 'search', placeholder: 'Search sites', 'aria-label': 'Search sites', autocomplete: 'off',
    oninput: (e) => { query = e.target.value.trim().toLowerCase(); for (const k of Object.keys(shown)) delete shown[k]; draw(); } });
  body.replaceChildren(blocks({ cls: 'sites-page' },
    intro({ title: 'Sites', short: 'What the agents may reach beyond Logos itself.',
      more: 'When a site is refused, an agent asks its people: Allow once, Always allow or Deny.' }),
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
    const at = clampPage(shown[a.name], rows.length, SITES_PAGE);
    const counts = `${a.always.length + a.once.length} allowed${a.deny.length ? `, ${a.deny.length} denied` : ''}`;
    const line = ([kind, e]) => openRow({ title: site(e), short: status(kind, e), cls: `site-row site-${kind}`, onOpen: () => details(a, kind, e) });
    return group(`${a.display_name} · ${counts}`, { cls: 'site-agent', label: a.display_name, attrs: { 'data-agent': a.name } },
      ...(rows.length ? pageOf(rows, at, SITES_PAGE).map(line) : [setRow({ title: query ? 'No site matches' : 'Only Logos itself', cls: 'site-none' })]),
      pager({ total: rows.length, size: SITES_PAGE, page: at, label: `Sites of ${a.display_name}`, key: `sites-${a.name}`,
        top: () => document.querySelector(`.site-agent[data-agent="${a.name}"]`), onPage: (to) => { shown[a.name] = to; draw(); } }),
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

// Your voice: gateway/ui/voice-page.js.
// What each row says it is set to now, and whether something there is wrong: {value, problem}. A promise
// where it has to be asked for. "Not set up yet" is not a problem; broken is (28 Nov).
function statusOf(id, state) {
  const v = (value, problem = null) => ({ value, problem });
  if (id === 'appearance') {
    const { look, mode } = currentLook();
    const found = LOOKS.find((l) => l.id === look) || {}, name = { glass: 'Glass', hud: 'HUD', warm: 'Warm' }[look] || found.name || look;
    // A look with one mode has nothing to say about light or dark (11 Dec).
    return v((found.modes || []).length === 1 ? name : `${name} · ${{ dark: 'Dark', light: 'Light', auto: 'Auto' }[mode] || mode}`);
  }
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
  if (id === 'spotify') return getJSON('/api/v2/spotify?brief=1').then((d) => (d.stale ? v('Needs connecting again', 'Spotify needs connecting again')
    : v(d.account ? 'Connected' : 'Not connected')));
  if (id === 'metrics') return getJSON('/api/v2/metrics').then((d) => v(d.enabled ? 'On' : 'Off'));
  if (id === 'health') return healthSummary();
  if (id === 'backups') return backupsSummary();
  if (id === 'connectors') return homeConnectorsSummary();
  if (id === 'shopify') return shopifySummary();
  if (id === 'speaker') return getJSON('/api/v2/speaker').then((d) => {
    const a = (d.agents || []).find((x) => x.speaks) || (d.agents || [])[0];
    const name = a ? ((d.voices || []).find((x) => x.id === a.voice) || {}).name || '' : '';
    return d.problem ? v('Not working', 'The speaker voices are not working') : v(name);
  });
  if (id === 'voice') return getJSON('/api/v2/voiceprint').then((d) => v(!d.enrolled ? 'Not set up' : (d.summary || {}).state === 'active' ? 'Recognising' : 'Learning'));
  if (id === 'words') return householdWordsSummary().then((t) => v(t));
  if (id === 'signin') return signInSummary().then((t) => v(t));
  if (id === 'quick') return v('In Routines');
  if (id === 'switches') return switchesSummary().then((t) => v(t));
  if (id === 'calendar') return energySummary().then((t) => v(t ? `Energy budget ${t}` : ''));
  if (id === 'updates') return getJSON('/api/v2/updates?check=1').then((d) => {
    const n = ((d.plan || {}).commits || []).length;
    return n ? v(`${n} waiting`, `${n} update${n === 1 ? '' : 's'} waiting`) : v('Up to date');
  });
  return v('');
}

// A look picked: the Appearance row says the new one at once, not the one the list was drawn with (12 Dec).
window.addEventListener('logos-look', () => {
  for (const el of document.querySelectorAll('a.set-row[href="#/settings/appearance"] .set-value')) el.textContent = statusOf('appearance').value;
});

function row({ href, name, glyph, value, current, cls = '', dot = null }) {
  const val = h('span', { class: 'set-value' });
  Promise.resolve(value).then((s) => {
    const text = typeof s === 'string' ? s : (s || {}).value || '';
    val.textContent = text;
    if (/\d+ waiting|to install|Not connected|Off|Blocked|Not working|Not refreshing|Not running|Unplugged|Needs a look/.test(text)) val.classList.add('attention');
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
    ...(agents.length ? [row({ href: '#/skills', name: 'Skills', glyph: 'store', value: skillsSummary().catch(() => ''), cls: ' set-skills' })] : []),
    ...(agents.length ? [row({ href: '#/settings/permissions', name: 'Permissions', glyph: 'lock', value: permissionsSummary().catch(() => ''), cls: ' set-permissions', current: id === 'permissions' })] : []));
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
  const admin = isAdmin();
  const shown = (g) => SECTIONS.filter((s) => s.group === g && visible(s));
  const shownName = state.me.display_name || state.me.username;
  const group = (title, rows) => (rows.length ? h('section', { class: 'set-group', 'aria-label': title },
    h('h2', { class: 'set-group-title' }, title), ...rows) : '');
  const st = extra.status || {};
  const sectionRow = (s) => row({ href: s.href || `#/settings/${s.id}`, name: s.name, glyph: s.icon, value: st[s.id], current: s.id === id });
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
        h('span', { class: 'when' }, roleWord())),
      h('span', { class: 'set-chevron' }, icon(ICONS.chevron))),
    group('You', shown('You').map(sectionRow)),
    group('Connected', shown('Connected').map(sectionRow)),
    group('Voice and home', shown('Voice and home').map(sectionRow)),
    extra.agents || '',
    group('Logos', [...shown('Logos').map(sectionRow),
      ...ELSEWHERE.filter((e) => admin || e.href === '#/advisor' || (e.href === '#/people' && can('people_view')))     // a household admin: People (4 Dec)
        .map((e) => row({ href: e.href, name: e.name, glyph: e.icon, cls: ' set-elsewhere' }))]),
    h('p', { class: 'none set-nomatch', hidden: true }, 'No setting matches.'),
    h('section', { class: 'set-group set-end' },
      h('button', { type: 'button', class: 'set-row set-danger', onclick: () => { const b = document.querySelector('.logout-btn'); if (b) b.click(); } },
        h('span', { class: 'set-icon' }, icon(ICONS.logout)), h('span', { class: 'set-name' }, 'Sign out'))),
    versionLine(state));
  nav.searchWith = { sections: SECTIONS.filter(visible), admin, can, wide: matchMedia(WIDE).matches };
  filterIndex(nav);
  return nav;
}
function hitsGroup() {
  const list = h('div', { class: 'set-hits-list' });
  const sec = h('section', { class: 'set-group set-hits', 'aria-label': 'In the pages', hidden: true },
    h('h2', { class: 'set-hits-title' }, 'In the pages'), list);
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
  const status = {};
  for (const s of SECTIONS) if (visible(s)) status[s.id] = Promise.resolve(statusOf(s.id, state)).catch(() => ({ value: '' }));
  const agentsP = getJSON('/api/v2/agents').catch(() => null);
  const sitesP = sitesSummary();
  const fromRow = (id, href) => status[id] && status[id].then((s) => (s && s.problem ? { key: id, text: s.problem, href } : null));
  const problems = [
    fromRow('updates', '#/settings/updates'), fromRow('notifications', '#/settings/notifications'),
    fromRow('email', '#/settings/email'), fromRow('speaker', '#/settings/speaker'), fromRow('connectors', '#/settings/connectors'),
    // The AI computer off, and an agent that is not running.
    agentsP.then((d) => {
      const all = (d && d.agents) || [];
      const out = [];
      if (all.some((a) => a.model_up === false)) out.push({ key: 'model', text: 'The AI computer is off: the agents reply when it is back', href: can('models') ? '#/models' : '#/chat' });
      // A model test on its own (11 Dec): the agents wait until it ends.
      else if (aiNow().testing) out.push({ key: 'model', text: `The model is being tested until ${clockTime(aiNow().testing)}: the agents reply after`, href: can('models') ? '#/models' : '#/chat' });
      for (const a of all.filter((x) => x.running === false)) out.push({ key: `agent-${a.name}`, text: `${a.display_name} is not running`, href: `#/agents/${encodeURIComponent(a.name)}/settings` });
      return out;
    }),
  ].filter(Boolean);
  return { status, agentsP, sitesP, problems };
}

export async function settingsView(root, [section, sub], state) {
  // Model improvement is on Models › Manage, with the fixes it proposes: an old link lands there.
  if (section === 'improvement') { location.replace('#/models/manage?at=fixes'); return null; }
  const known = SECTIONS.filter(visible);
  const wide = matchMedia(WIDE).matches;
  // A phone opens on the list; a wider screen opens on Appearance beside it. Old links still land
  // (#/settings/chat went under Appearance on 22 Nov).
  const id = known.some((s) => s.id === section) ? section : (section === 'chat' ? 'appearance' : section === 'tips' ? 'account' : (wide ? 'appearance' : null));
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
    // A quick command's own page goes back to Routines › When you say, where the commands are listed (7 Dec).
    const deep = id === 'quick' && sub;
    const tests = id === 'speaker' && sub === 'tests';      // Speaker › Tests (7 Dec): back to the Speaker page
    // What's new after an update (whats-new.js): back to the screen the person was on before it.
    const afterUpdate = id === 'whatsnew' && sinceOf() && whatsNewBack();
    page.append(subpage(afterUpdate ? { title: sec.name, back: afterUpdate, backLabel: 'where you were' }
      : deep ? { title: quickTitle(sub), back: quickListHref(), backLabel: 'Routines' }
        : tests ? { title: 'Speaker tests', back: '#/settings/speaker', backLabel: 'Speaker' }
        : id === 'speaker' && sub === 'guide' ? { title: 'House speaker', back: '#/settings/speaker', backLabel: 'Speaker' }
        : id === 'speaker' && sub === 'using' ? { title: 'Using the speaker', back: '#/settings/speaker', backLabel: 'Speaker' }
        : { title: sec.name, back: '#/settings', backLabel: 'Settings' }), body);
  } else if (!wide) {
    page.append(index(state, null, listParts()));
  } else {
    // A desktop: Settings › the page, over the list and the page beside it.
    page.append(h('header', { class: 'set-crumbs' }, h('h1', {}, h('span', { class: 'set-crumb-root' }, 'Settings'),
      h('span', { class: 'set-crumb-sep', 'aria-hidden': 'true' }, ' › '), h('span', { class: 'set-crumb-page' }, id === 'quick' && sub ? quickTitle(sub) : id === 'speaker' && sub === 'tests' ? 'Speaker › Tests' : id === 'speaker' && sub === 'guide' ? 'Speaker › Guide' : id === 'speaker' && sub === 'using' ? 'Speaker › Using' : sec.name))),
    h('div', { class: 'settings-layout' }, index(state, id, listParts()), body));
    // The longer words of the row pointed at or focused, beside the page (setting.js).
    // Not on Who can see what (4 Dec): its table takes the width, and opens its sentences in place.
    const layout = page.querySelector('.settings-layout');
    // The list scrolls by itself (8 Dec): the row of the page that is open is brought into view in it, once drawn.
    requestAnimationFrame(() => {
      const list = layout && layout.querySelector(':scope > .set-index'), cur = list && list.querySelector('[aria-current="page"]');
      if (!cur) return;
      const l = list.getBoundingClientRect(), c = cur.getBoundingClientRect();
      if (c.top < l.top || c.bottom > l.bottom) list.scrollTop += c.top - l.top - (l.height - c.height) / 2;
    });
    if (id !== 'privacy') layout.append(sidePanel(body, layout));
  }
  root.replaceChildren(page);
  try {
    if (sessionStorage.getItem('logos.settings.search')) {
      sessionStorage.removeItem('logos.settings.search');
      const box = page.querySelector('.set-search input'); if (box) box.focus();
    }
  } catch (e) { /* no memory: no focus */ }
  // Every page is one container of blocks (setting.js blocks()), so a wide desktop can flow them into columns.
  if (id === 'appearance') body.replaceChildren(blocks({ cls: 'appearance-page' }, ...appearance()));
  else if (id === 'account') body.replaceChildren(blocks(...account(state)));
  else if (id === 'matrix') body.replaceChildren(blocks(...matrix(state)));
  else if (id === 'notifications') body.replaceChildren(blocks(...notifications(state, sub || '')));
  else if (id === 'layout') body.replaceChildren(blocks(...layoutPage(isAdmin())));
  else if (id === 'metrics') body.replaceChildren(blocks(...metricsPage()));
  else if (id === 'email') done = email(body, sub || '');
  else if (id === 'spotify') done = spotifyPage(body);
  else if (id === 'speaker' && sub === 'tests') done = speakerTestsPage(body);
  else if (id === 'speaker' && sub === 'guide') done = speakerGuidePage(body);
  else if (id === 'speaker' && sub === 'using') done = speakerUsingPage(body);
  else if (id === 'speaker') done = speaker(body);
  else if (id === 'sites') done = sitesPage(body);
  else if (id === 'voice') done = yourVoice(body);
  else if (id === 'words') done = householdWordsPage(body);
  else if (id === 'signin') done = signInPage(body, passwordRow(state));
  else if (id === 'quick') done = quickCommandsPage(body, sub || '', wide);
  else if (id === 'switches') done = switchesPage(body);
  else if (id === 'health') done = healthPage(body);
  else if (id === 'backups') done = backupsPage(body);
  else if (id === 'connectors') done = homeConnectorsPage(body);
  else if (id === 'shopify') body.replaceChildren(blocks(...shopifyPage()));
  else if (id === 'calendar') done = energyPage(body);
  else if (id === 'whatsnew') done = whatsNewPage(body);     // the tips are on Your account; #/settings/tips lands there
  else if (id === 'permissions') done = permissionsPage(body);
  else if (id === 'privacy') done = whoSeesWhatPage(body);
  else if (id === 'updates') done = await updatesView(body, [], state, true);
  reveal(body);                // a search result led here: its row, in view and highlighted
  // Turning a foldable or resizing across the line: the other layout.
  // 7 Dec review: this page is cleaned up at the flip, and the new one's cleanup kept (a page's poll ran on for good).
  const mq = matchMedia(WIDE);
  let inner = null, gone = false;
  const stop = () => { mq.removeEventListener('change', flip); if (done) done(); done = null; };
  async function flip() {
    if (!root.contains(page)) return;
    stop();
    inner = await settingsView(root, [section, sub], state);
    if (gone && inner) inner();
  }
  mq.addEventListener('change', flip);
  return () => { gone = true; stop(); if (inner) inner(); };
}
