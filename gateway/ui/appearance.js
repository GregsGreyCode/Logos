// Looks (L3): Calm glass, Terminal HUD, Warm & personal, Paper & ink, Sorbet pop, Blueprint, Broadsheet, Soft clay,
// High contrast and Console amber, each person's own choice, kept with their
// login (PUT /api/v2/me/look) and remembered on this device so the page opens in it with no flash.
// A look only restyles the same screens: nothing is reachable in one look and not another.
import { h, api } from './util.js';
import { setRow, choice } from './setting.js';
import { getPref } from './prefs.js';
import { setSideMenu } from './nav-rail.js';

export const LOOKS = [
  { id: 'glass', name: 'Calm glass', feel: 'Dark, translucent panels with a soft glow', modes: ['dark', 'light', 'auto'],
    swatch: ['#0a0e16', '#5562e6', '#e8ecf4'] },
  { id: 'hud', name: 'Terminal HUD', feel: 'Mission control: monospace, live numbers', modes: ['dark'],
    swatch: ['#05080a', '#7df9c5', '#ffb547'] },
  { id: 'warm', name: 'Warm & personal', feel: 'Cream and rounded, a colour each', modes: ['dark', 'light', 'auto'],
    swatch: ['#f6f1ea', '#2e5bd8', '#e39b2d'] },
  { id: 'paper', name: 'Paper & ink', feel: 'An editorial page: serif headings, hairlines, one vermilion', modes: ['light', 'dark', 'auto'],
    swatch: ['#fbfaf6', '#16140f', '#d1411e'] },
  { id: 'pop', name: 'Sorbet pop', feel: 'Loud and friendly: thick outlines, hard shadows, bold colour', modes: ['light', 'dark', 'auto'],
    swatch: ['#fff3c4', '#ff4f87', '#1b1630'] },
  { id: 'blueprint', name: 'Blueprint', feel: 'A navy drawing sheet: cyan lines on a faint grid', modes: ['dark'],
    swatch: ['#0b2545', '#5fd4ff', '#e6f4ff'] },
  { id: 'broadsheet', name: 'Broadsheet', feel: 'A dense newspaper page: columns and small capitals', modes: ['light'],
    swatch: ['#f4f0e6', '#141210', '#7a1712'] },
  { id: 'clay', name: 'Soft clay', feel: 'Pastel and pillowy: soft shadows, no outlines', modes: ['light', 'dark', 'auto'],
    swatch: ['#efe9f3', '#b9a4f5', '#f6a6c1'] },
  { id: 'contrast', name: 'High contrast', feel: 'Black and white with yellow, thick focus rings', modes: ['light', 'dark', 'auto'],
    swatch: ['#000000', '#ffffff', '#ffd400'] },
  { id: 'amber', name: 'Console amber', feel: 'A warm amber terminal with square corners', modes: ['dark'], mono: true,       // mono: the look sets message text in monospace (Settings › Chat › Message text)
    swatch: ['#1a1108', '#ffb000', '#ffcc66'] },
];
const MODE_NAMES = { dark: 'Dark', light: 'Light', auto: 'Auto' };   // Auto: follows the device
const root = document.documentElement;
const prefersLight = window.matchMedia('(prefers-color-scheme: light)');

// ── ST2: your colours, kept readable ───────────────────────────────────────────────────────────
// Whatever is picked, text made from it passes WCAG AA (4.5:1) against the ground of the look in use:
// the colour is nudged lighter or darker until it does, so it can look a shade off what was picked.
export const SWATCHES = {
  primary: ['#5562e6', '#2f9e8f', '#d0508a', '#8b5cf6', '#e0743a', '#3b82c4'],
  attention: ['#ffc466', '#ff8a6b', '#f472b6', '#facc15', '#5be3a6', '#7dd3fc'],
  agent: ['#7c8cff', '#ffb066', '#5be3a6', '#f472b6', '#c084fc', '#7dd3fc'],
};
let mine = { primary: '', attention: '' };
let agentColours = {};
const hexRgb = (hex) => { const n = parseInt(hex.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; };
const rgbHex = (c) => '#' + c.map((v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, '0')).join('');
const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
const mix = (c, to, t) => c.map((v, i) => v + (to[i] - v) * t);
const rgba = (c, a) => `rgba(${c.map(Math.round).join(', ')}, ${a})`;
function readable(c, bg, need = 4.5) {
  const to = lum(bg) < 0.4 ? [255, 255, 255] : [0, 0, 0];
  for (let t = 0; t <= 1; t += 0.05) { const m = mix(c, to, t); if (ratio(m, bg) >= need) return m; }
  return to;
}
function onIt(c) {                       // a filled colour and the text that goes on it
  const white = [255, 255, 255], dark = [11, 13, 18];
  if (ratio(c, white) >= 4.5) return [c, white];
  if (ratio(c, dark) >= 4.5) return [c, dark];
  return [readable(c, white), white];
}
function groundRgb() {
  const probe = document.createElement('span');
  probe.style.color = getComputedStyle(root).getPropertyValue('--ground').trim() || '#0f1115';
  document.body.append(probe);
  const m = getComputedStyle(probe).color.match(/\d+(\.\d+)?/g).slice(0, 3).map(Number);
  probe.remove();
  return m;
}
const OWN = ['--accent', '--accent-ink', '--accent-soft', '--accent-text', '--glow-1', '--warn-ink', '--warn-bg', '--attn', '--attn-ink'];
function paintColours() {
  if (!document.body) return;
  for (const p of OWN) root.style.removeProperty(p);           // the look's own first, to measure its ground
  const g = groundRgb(), dark = lum(g) < 0.4;
  if (mine.primary && root.dataset.look !== 'contrast') {
    const c = hexRgb(mine.primary), [fill, ink] = onIt(c);
    root.style.setProperty('--accent', rgbHex(fill));
    root.style.setProperty('--accent-ink', rgbHex(ink));
    root.style.setProperty('--accent-soft', rgba(c, dark ? 0.16 : 0.1));
    root.style.setProperty('--accent-text', rgbHex(readable(c, g)));
    root.style.setProperty('--glow-1', rgba(c, dark ? 0.34 : 0.18));
  }
  if (mine.attention && root.dataset.look !== 'contrast') {
    const c = hexRgb(mine.attention), [fill, ink] = onIt(c);
    root.style.setProperty('--warn-ink', rgbHex(readable(c, g)));
    root.style.setProperty('--warn-bg', rgba(c, dark ? 0.14 : 0.18));
    root.style.setProperty('--attn', rgbHex(fill));
    root.style.setProperty('--attn-ink', rgbHex(ink));
  }
  // Each agent's colour, the same for everyone: its dot now, its floating mark later.
  let sheet = document.getElementById('agent-colours');
  if (!sheet) { sheet = document.createElement('style'); sheet.id = 'agent-colours'; document.head.append(sheet); }
  sheet.textContent = Object.entries(agentColours).filter(([n, c]) => /^[a-z0-9_-]+$/.test(n) && /^#[0-9a-f]{6}$/i.test(c))
    .map(([n, c]) => `:root { --agent-${n}: ${c}; } .dot.${n} { background: ${c}; }`).join('\n');
}
export function setMine(colours) { mine = { ...mine, ...colours }; paintColours(); }
export function setAgentColour(name, colour) { agentColours = { ...agentColours, [name]: colour }; paintColours(); }
export const myColours = () => ({ ...mine });
export const agentColour = (name) => agentColours[name] || '';
export function setMotion(motion, names) {
  if (motion) root.dataset.motion = motion;
  if (names) root.dataset.names = names;
}
// Animations of the screens themselves (slides, swipes, fades, loading): on or off, apart from the agents' movement.
export function setAnimations(value) { root.dataset.anim = value === 'off' ? 'off' : 'on'; }
// An agent's answers in its chat are laid out as a page (chat-page.css; chat-mx.js). A preview with a switch on
// 9 Dec; the same evening it became the only way ("much nicer and should now be the default (remove the button)").
// Whatever was saved is ignored; the bubble rules stay for the chats with people.
export function setChatStyle() { root.dataset.chat = 'page'; }
setChatStyle();
export const chatAsPage = () => root.dataset.chat === 'page';
// Your own messages beside such an answer (chat-page.css): a heading over it, a quiet tint, or the bubble.
export const MINE_STYLES = ['heading', 'quiet', 'accent', 'tint', 'outline', 'pill', 'bar', 'note', 'rule', 'band', 'quote', 'label', 'bubble'];
export function setChatMine(value) { root.dataset.mine = MINE_STYLES.includes(value) ? value : 'heading'; }
setChatMine('heading');
// One agent's own look for your messages (Settings › Agent settings) over the general one: what a chat with that agent
// shows. A group, or no agent, has the general one.
export const generalChatMine = () => getPref('chat_mine', 'heading');
export const chatMineFor = (agent) => { const own = agent && (getPref('chat_mine_for', {}) || {})[agent]; return MINE_STYLES.includes(own) ? own : generalChatMine(); };
// How large the words of a conversation are (11 Dec, the owner: "a small medium large for both our text and the
// agents text"): yours and the agents' apart. Medium is the size as designed; chat-page.css does the rest.
export const TEXT_SIZES = ['small', 'medium', 'large'];
const sizeOf = (v) => (TEXT_SIZES.includes(v) ? v : 'medium');
export function setTextSize(mine, agent) { root.dataset.textMine = sizeOf(mine); root.dataset.textAgent = sizeOf(agent); }

// Message text in a look that sets it in monospace (Console amber): the look's own, or proportional. Proportional unless chosen.
export const READ_FONTS = ['look', 'sans'];
export function setReadFont(value) { root.dataset.read = READ_FONTS.includes(value) ? value : 'sans'; }
setReadFont('sans');
export const lookIsMono = () => !!(LOOKS.find((l) => l.id === root.dataset.look) || {}).mono;

// Which hand holds the phone (5 Dec; Settings › Layout › Phone hand): with "left" the thumb controls of a phone (handles to
// drag, the round Add button, Home's edit buttons) are on the left. One class on <html>, "handles-left"; the CSS does the rest.
// Remembered on this device too, so the page opens with them on the right side.
export function setHand(value) {
  const left = value === 'left';
  root.classList.toggle('handles-left', left);
  try { localStorage.setItem('logos-hand', left ? 'left' : 'right'); } catch (e) { /* private window */ }
}

// The light-or-dark you chose (15 Dec): kept apart from the mode shown, since a look with one mode (Broadsheet is
// light only) shows its own without changing your choice. Before, Broadsheet's "light" stayed and every look picked
// after it opened light: Broadsheet, Sorbet pop, Warm & personal, Calm glass ended on a white Calm glass.
const MODES = Object.keys(MODE_NAMES);
let wanted = (() => { try { const m = localStorage.getItem('logos-mode'); return MODES.includes(m) ? m : 'dark'; } catch (e) { return 'dark'; } })();
export const wantedMode = () => wanted;

export function current() {
  return { look: root.dataset.look || 'glass', mode: root.dataset.mode || 'dark' };
}

function paintBars() {
  // The phone's own bar follows the look (Add to Home screen, Android's address bar).
  const bar = getComputedStyle(root).getPropertyValue('--bar').trim() || '#171a21';
  for (const m of document.querySelectorAll('meta[name="theme-color"]')) m.content = bar;
}

export function apply({ look, mode }) {
  const def = LOOKS.find((l) => l.id === look) || LOOKS[0];
  if (MODES.includes(mode)) wanted = mode;
  const m = def.modes.includes(wanted) ? wanted : def.modes[0];
  root.dataset.look = def.id;
  root.dataset.mode = m;
  root.dataset.theme = m === 'auto' ? (prefersLight.matches ? 'light' : 'dark') : m;
  // The choice is remembered, not the mode shown; the page's first paint (app.html) gives a one-mode look its own.
  try { localStorage.setItem('logos-look', def.id); localStorage.setItem('logos-mode', wanted); } catch (e) { /* private window */ }
  paintColours();
  paintBars();
  window.dispatchEvent(new Event('logos-look'));     // what names the look (the Settings list's Appearance row) follows
}
prefersLight.addEventListener('change', () => { if (root.dataset.mode === 'auto') apply({ look: current().look, mode: wanted }); });

async function save(choice) {
  apply(choice);
  const r = await api('/api/v2/me/look', { method: 'PUT', body: { look: current().look, mode: wanted } }).catch(() => null);
  return !!(r && r.ok);
}

// The look and light-or-dark controls, shown in Settings › Appearance (its first group, Look).
export function lookControls() {
  const note = h('p', { class: 'when appearance-note', role: 'status' });
  const modeBox = h('div', { class: 'look-mode' });
  // One row (setting.js): Light, Dark or Auto, as this look allows them.
  const paintModes = () => {
    const { look, mode } = current();
    const def = LOOKS.find((l) => l.id === look);
    const short = { dark: 'Light text on dark', light: 'Dark text on light', auto: 'Follows this device, day and night' };
    modeBox.replaceChildren(setRow({ title: 'Light or dark', short: 'Auto follows this device’s own setting.',
      control: choice({ name: 'mode', label: 'Light or dark', value: mode, onPick: (m) => pick({ look, mode: m }),
        options: Object.keys(MODE_NAMES).filter((m) => def.modes.includes(m)).map((m) => ({ value: m, label: MODE_NAMES[m], short: short[m] })) }) }));
    // A look with one mode (Terminal HUD is dark only) hides this row only (setting.css), never the section around it: the
    // looks themselves share that section (4 Dec).
    modeBox.classList.toggle('single', def.modes.length === 1);
  };
  const pick = async (choice) => {
    apply(choice);
    paintModes();
    for (const i of looksBox.querySelectorAll('input')) i.checked = i.value === current().look;
    note.textContent = (await save(choice)) ? 'Saved: it follows you to your other devices.' : 'Used here, but could not be saved just now.';
  };
  const looksBox = h('div', { class: 'appearance-looks', role: 'radiogroup', 'aria-label': 'Look' },
    LOOKS.map((l) => h('label', { class: `look-option look-${l.id}` },
      h('input', { type: 'radio', name: 'look', value: l.id, checked: l.id === current().look,
        onchange: () => pick({ look: l.id, mode: wanted }) }),
      h('span', { class: 'look-swatch', 'aria-hidden': 'true' }, l.swatch.map((c) => h('span', { style: `background:${c}` }))),
      h('span', { class: 'look-text' }, h('strong', {}, l.name), h('span', { class: 'when' }, l.feel)))));
  paintModes();
  return { looksBox, modeBox, note };
}

// After sign-in: the look saved with the login wins over this device's memory of it.
export function adopt(me) {
  const p = (me && me.prefs) || {};
  mine = { primary: p.primary || '', attention: p.attention || '' };
  agentColours = { ...((me && me.agent_colours) || {}) };
  setMotion(p.motion || 'calm', p.names || 'always');   // names shown unless you choose on hover (23 Nov)
  setAnimations(p.animations || 'on');
  setChatStyle(p.chat_style || 'bubbles');
  setChatMine(p.chat_mine || 'heading');
  setTextSize(p.text_mine, p.text_agent);
  setReadFont(p.read_font);
  setHand(p.hand || 'right');
  setSideMenu(p.side_menu || 'icons');
  if (me && me.look) apply(me.look);
  else { paintColours(); paintBars(); }
  // Warm & personal gives each login one of its two colours, blue or amber, from the login's letters, so two people
  // on one screen usually differ; a colour the person picks in Settings › Appearance still wins.
  if (me && me.username) root.dataset.person = [...me.username].reduce((n, c) => n + c.charCodeAt(0), 0) % 2 ? 'blue' : 'amber';
}
