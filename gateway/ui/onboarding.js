// The first-run setup (9 Dec: "a nice onboarding section for new users that allow them to customise everything that we
// have in the settings that make sense"). A few short steps, one topic each, the whole screen (no menus), at
// #/setup/<step>: Welcome, Look, Chat, Notifications, Layout, Calendar, Connect, Done. See docs/onboarding.md.
//
// Every row here is the Settings page's own row (made by settings.js, appearance.js, agent-settings.js, energy.js,
// tab-bar-pick.js), so a choice is kept the moment it is made, the same way as there; this file only lays them out.
// A step whose feature the person does not have is left out (no agent: no Chat; no chat account: no Notifications; no
// calendar: no Calendar; nothing to connect: no Connect).
//
// Who gets it by itself: an account whose prefs say onboarded "todo" (written by the server when an invitation is
// accepted, dashboard_api.start_onboarding); app.js then opens it instead of Home. The step is remembered
// (onboard_step), so leaving midway resumes there. "Skip for now" ("skipped") and reaching the last step ("done") end
// that; Settings › Tips › Set up again opens it for anyone, from the first step.
import { h, api, getJSON, loading, isAdmin } from './util.js';
import { getPref, setPref } from './prefs.js';
import { lookControls } from './appearance.js';
import { mark } from './agents-void.js';
import { group, setRow, openRow, actionRow } from './setting.js';
import { nameRow, ownColourRows, agentColourRow, yourMessages, thinkingRow, thisPhoneGroup, handRow } from './settings.js';
import { agentNameRow } from './agent-settings.js';
import { tabBarRow, sideBarRow } from './tab-bar-pick.js';
import { energySettings, saveEnergy, energyQuestions, barRows, checkinRow } from './energy.js';

const PHONE = '(max-width: 599px)';           // the phone layout: the bottom bar (app.css)
const first = (name) => String(name || '').trim().split(/\s+/)[0] || '';
const note = () => h('p', { class: 'when appearance-note', role: 'status' });

// The agent's mark as a picture of it: its colour and name, lit, whatever it is doing now (that belongs to Agents).
function portrait(agent) {
  const el = mark(agent, { size: 'big', mood: 'awake' });
  el.setAttribute('aria-label', agent.display_name);
  el.removeAttribute('title');
  return el;
}

// What this person has, asked once for a run through the steps: which steps there are does not change under them.
let got = null;
async function gather(me) {
  if (got && got.user === me.username && Date.now() - got.at < 600000) return got;      // a later Set up again asks afresh
  const [agentsD, energy, mail, spotify] = await Promise.all([
    getJSON('/api/v2/agents').catch(() => ({ agents: [] })),
    energySettings(true),
    getJSON('/api/v2/mail').catch(() => null),
    getJSON('/api/v2/spotify').catch(() => null)]);
  const agents = (agentsD && agentsD.agents) || [];
  // Their own agent has their username (docs/people.md); failing that, the first that is not shared.
  const agent = agents.find((a) => a.name === me.username) || agents.find((a) => !a.shared && !a.household) || null;
  const settings = agent ? await getJSON(`/api/v2/agents/${agent.name}/settings`).catch(() => null) : null;
  got = { user: me.username, at: Date.now(), agents, agent, settings, energy: energy && !energy.error ? energy : null, mail, spotify };
  return got;
}
// For checks: ask again.
export function _forget() { got = null; }

// ── the steps ───────────────────────────────────────────────────────────────────────────────────
// Each: { id, title, has(d, me), draw(ctx) -> nodes, next (the main button's words, when not "Next") }.
const STEPS = [
  { id: 'welcome', title: (d, me) => (first(me.display_name) ? `Welcome, ${first(me.display_name)}` : 'Welcome'), has: () => true, draw: welcome },
  { id: 'look', title: () => 'Look', has: () => true, draw: look },
  { id: 'chat', title: () => 'Chat', has: (d) => d.agents.length > 0, draw: chat },
  { id: 'alerts', title: () => 'Notifications', has: (d, me) => !!me.matrix_id, draw: alerts },
  { id: 'layout', title: () => 'Layout', has: () => true, draw: layout },
  { id: 'calendar', title: () => 'Calendar', has: (d) => !!d.energy, draw: calendar },
  { id: 'connect', title: () => 'Connect', has: (d) => !!((d.mail && d.mail.agent) || (d.spotify && d.spotify.configured)), draw: connect },
  { id: 'done', title: () => 'You’re set', has: () => true, draw: done },
];
export const STEP_IDS = STEPS.map((s) => s.id);

// 1. Welcome: your name; your agent's name and colour, with its mark following both.
function welcome({ d, state, retitle }) {
  const said = note();
  const rows = [group('You', { after: said }, nameRow(state, said, { title: 'Your name', short: 'What Logos calls you.', onSaved: retitle }))];
  const a = d.agent, c = d.settings && d.settings.chat;
  if (!a) {
    rows.push(group('Your agent', setRow({ title: 'Not ready yet', short: 'It is being set up: a minute or two.', cls: 'setup-no-agent' })));
    return rows;
  }
  const hero = h('div', { class: 'setup-hero' }, portrait(a));
  const aSaid = note();
  const agentRows = [];
  if (c && c.display_name) {
    // The agent's own save (PUT its settings): a new name is used at once, with no restart.
    const put = async (body, row) => {
      const r = await api(`/api/v2/agents/${a.name}/settings`, { method: 'PUT', body }).catch(() => null);
      const out = r ? await r.json().catch(() => ({})) : {};
      if (!r || !r.ok) {
        const box = row.querySelector('.st-text');
        const el = box.querySelector('.st-saved') || box.appendChild(h('span', { class: 'when st-saved bad', role: 'status' }));
        el.textContent = out.message || 'Not saved: Logos did not answer.';
        return false;
      }
      for (const el of row.querySelectorAll('.st-saved')) el.remove();
      d.settings = { ...d.settings, ...out };
      a.display_name = (out.chat && out.chat.display_name && out.chat.display_name.value) || out.display_name || String(body.display_name || '').trim() || a.display_name;
      hero.replaceChildren(portrait(a));
      aSaid.textContent = 'Saved.';
      return true;
    };
    agentRows.push(agentNameRow({ id: 'chat-name', key: 'display_name', title: 'Name', label: 'Name', short: 'In Logos, and its name in chats.', max: 40,
      locked: c.display_name.locked, hint: () => `Default: ${c.display_name.default}.`, chat: c, put, fresh: () => (d.settings && d.settings.chat) || {} }));
  }
  agentRows.push(agentColourRow(a, aSaid, 'Colour'));
  rows.unshift(hero);
  rows.push(group('Your agent', { after: aSaid }, ...agentRows));
  return rows;
}

// 2. Look: the look, light or dark, your two colours.
function look() {
  const { looksBox, modeBox, note: said } = lookControls();
  looksBox.classList.add('st-picker');
  modeBox.classList.add('st-list');
  const cSaid = note();
  return [h('section', { class: 'st-group look-group', 'aria-label': 'Look' }, looksBox, modeBox, said),
    group('Colours', { cls: 'colours-group', after: cSaid }, ...ownColourRows(cSaid))];
}

// 3. Chat: how your own messages look, with the small picture; the agent's thinking.
function chat() {
  const said = note();
  const [row, preview] = yourMessages(said);
  return [group('', { label: 'Chat', cls: 'chat-style-group', after: said }, row, preview, thinkingRow(said))];
}

// 4. Notifications: alerts on this device, and what one shows.
function alerts({ state }) {
  return [thisPhoneGroup(state)];
}

// 5. Layout: on a phone, which hand and the bottom bar; on a computer, the side menu.
function layout() {
  const said = note();
  return [matchMedia(PHONE).matches ? group('', { label: 'Your phone', after: said }, handRow(said), tabBarRow(isAdmin()))
    : group('', { label: 'Your computer', after: said }, sideBarRow(isAdmin()))];
}

// 6. Calendar: the energy budget's bar, what it counts, the Monday question; off, Turn on with its two questions.
function calendar({ d }) {
  const said = h('p', { class: 'when', role: 'status' });
  const box = h('div', { class: 'setup-energy' });
  let asking = false;
  const put = async (payload, words) => {
    said.textContent = 'Saving…';
    const r = await saveEnergy(payload);
    said.textContent = r.ok ? words : r.message;
    if (r.ok) { d.energy = r.d; asking = false; draw(); }
    return r.ok;
  };
  function draw() {
    const e = d.energy;
    if (e.on) box.replaceChildren(group('Energy budget', { cls: 'cal-set-energy' }, ...barRows({ said }), checkinRow({ id: 'setup-checkin', checked: !!e.checkin, put })));
    else if (asking) box.replaceChildren(energyQuestions(e, { put, cancel: () => { asking = false; draw(); } }));
    else box.replaceChildren(group('Energy budget', { cls: 'en-intro' },
      actionRow({ title: 'Energy budget', short: 'Off', label: 'Turn on', btnCls: 'en-on', onClick: () => { asking = true; draw(); } })));
  }
  draw();
  return [box, said];
}

// 7. Connect: what has a sign-in of its own, each row opening its page in Settings (the card "Setup is not finished ·
// Continue" leads back). Asked afresh each time the step is drawn, so a mailbox just connected shows.
function connect({ d, changed }) {
  const list = h('div', {}, loading('rows', 2));
  const rows = (mail, spotify) => {
    const out = [];
    if (mail && mail.agent) {
      const boxes = mail.mailboxes || [];
      out.push(openRow({ title: 'Email', short: 'Your agent says what needs a reply.', value: boxes.length ? (boxes.length > 1 ? `${boxes.length} mailboxes` : boxes[0].address || 'Connected') : 'Not connected',
        href: '#/settings/email', cls: 'setup-mail' }));
    }
    if (spotify && spotify.configured) {
      out.push(openRow({ title: 'Spotify', short: 'Music at the house speaker.', value: spotify.account ? 'Connected' : 'Not connected',
        href: '#/settings/spotify', cls: 'setup-spotify' }));
    }
    return out;
  };
  Promise.all([getJSON('/api/v2/mail').catch(() => d.mail), getJSON('/api/v2/spotify').catch(() => d.spotify)]).then(([mail, spotify]) => {
    d.mail = mail; d.spotify = spotify;
    list.replaceChildren(...rows(mail, spotify));
    if (changed) changed();
  });
  return [group('', { label: 'Connect', list })];
}
const connected = (d) => !!((d.mail && (d.mail.mailboxes || []).length) || (d.spotify && d.spotify.account));

// 8. Done: where Settings is, then Home, or the chat with their agent.
function done({ d }) {
  const phone = matchMedia(PHONE).matches;
  return [h('div', { class: 'setup-hero setup-hero-done' }, d.agent ? portrait(d.agent) : h('span', { class: 'setup-tick', 'aria-hidden': 'true' }, '✓')),
    group('', { label: 'Where things are' },
      openRow({ title: 'Settings', short: phone ? 'Under your initial, bottom right.' : 'At the foot of the menu on the left.', href: '#/settings', cls: 'setup-to-settings' }),
      ...(d.agent ? [openRow({ title: `Say hello to ${d.agent.display_name}`, short: 'Its chat, under Agents.', href: `#/chat/${d.agent.name}`, cls: 'setup-to-chat' })] : []))];
}

// ── the screen ──────────────────────────────────────────────────────────────────────────────────
export async function setupView(root, [wanted], state) {
  const me = state.me;
  const page = h('div', { class: 'setup', 'aria-busy': 'true' }, h('div', { class: 'setup-col' }, loading('rows', 4)));
  root.replaceChildren(page);
  const d = await gather(me);
  if (!page.isConnected) return null;
  const steps = STEPS.filter((s) => s.has(d, me));
  const todo = () => getPref('onboarded', '') === 'todo';
  // No step named: where they left off (a new person), else the first.
  const saved = getPref('onboard_step', '');
  let at = steps.findIndex((s) => s.id === wanted);
  if (at < 0) at = todo() ? Math.max(0, steps.findIndex((s) => s.id === saved)) : 0;
  const step = steps[at];
  if (wanted !== step.id) { try { history.replaceState(history.state, '', `#/setup/${step.id}`); } catch (e) { /* the address stays */ } }
  const last = at === steps.length - 1;

  // Remembered with their login, one change after the other (the server keeps the whole of them each time).
  (async () => {
    if (todo() && saved !== step.id) await setPref('onboard_step', step.id);
    if (last && getPref('onboarded', '') !== 'done') await setPref('onboarded', 'done');
  })();

  const leave = (to) => { location.replace(to); };
  const skip = async () => {
    skipBtn.disabled = true;
    if (todo()) await setPref('onboarded', 'skipped');
    leave('#/home');
  };
  const go = (i) => { location.hash = `#/setup/${steps[i].id}`; };

  const title = h('h1', { class: 'setup-title', id: 'setup-title', tabindex: '-1' }, step.title(d, me));
  let next = null;
  const ctx = { d, state, retitle: () => { title.textContent = step.title(d, state.me); }, changed: () => { if (next && !last) next.textContent = nextWords(); } };
  const n = steps.length;
  const progress = h('div', { class: 'setup-progress', role: 'progressbar', 'aria-label': 'Setup', 'aria-valuemin': '1', 'aria-valuemax': String(n), 'aria-valuenow': String(at + 1),
    'aria-valuetext': `Step ${at + 1} of ${n}: ${step.title(d, me)}` }, ...steps.map((s, i) => h('span', { class: i < at ? 'done' : i === at ? 'now' : '' })));
  // "Skip for now" for a new person; opened again from Settings it only closes.
  const skipBtn = h('button', { type: 'button', class: 'linkish setup-skip', onclick: skip }, todo() ? 'Skip for now' : 'Close');
  const back = at > 0 ? h('button', { type: 'button', class: 'btn quiet setup-back', onclick: () => go(at - 1) }, 'Back') : null;
  // Connect is optional: until something is connected its main button says Later.
  const nextWords = () => (step.id === 'connect' && !connected(d) ? 'Later' : 'Next');
  next = last ? h('button', { type: 'button', class: 'btn setup-next setup-finish', onclick: () => leave('#/home') }, 'Open Home')
    : h('button', { type: 'button', class: 'btn setup-next', onclick: () => go(at + 1) }, nextWords());
  const body = h('div', { class: `setup-body setup-${step.id}` }, ...step.draw(ctx));
  page.replaceChildren(h('div', { class: 'setup-col' },
    h('header', { class: 'setup-top' }, h('img', { class: 'logo setup-logo', src: '/static/logo.svg', alt: 'Logos' }), progress, last ? h('span', { class: 'setup-skip' }) : skipBtn),
    h('section', { class: 'setup-main', 'aria-labelledby': 'setup-title' },
      h('p', { class: 'when setup-count' }, `Step ${at + 1} of ${n}`), title, body),
    h('footer', { class: 'setup-foot' }, back || h('span', {}), next)));
  page.removeAttribute('aria-busy');
  page.dataset.step = step.id;
  // The step's name is read out, and Tab starts from it (not from the page's top) on each step.
  title.focus({ preventScroll: true });
  return null;
}
