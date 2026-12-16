// The set-up's own pages (9 Dec: "a nice onboarding section for new users that allow them to customise everything that
// we have in the settings that make sense"; 10 Dec: one thing with the walk through the Settings pages, setup-tour.js,
// which holds the list of steps and where someone is). These are the steps that are not a Settings page, the whole
// screen, at #/setup/<id>:
//   welcome  your name; your agent's name and colour (while a new person's agent is still being made, the Logos tree
//            fills in slowly, and the rows come when it is there);
//   chats    connecting this device to the chats (Settings › Chats & devices' own form);
//   (11 Dec: no step for the agent as a file. Bringing one in is on Welcome, before the agent's own rows; see IMPORT, below);
//   yours    "Make it yours": the look and this phone's notifications, chosen in place; the house speaker as a card to
//            its guide (speaker-guide.js); the other Settings pages (setup-tour.js CHOICES) behind "More to set up".
//   done     where Settings is, the chat with the agent, Open Home.
// See docs/onboarding.md.
//
// Every row here is the Settings page's own (settings.js, agent-settings.js), so a choice is kept the moment it is
// made, the same way as there. Nothing is written by going through: only a row the person changes saves, and for a new
// person where they are (setup-tour.js). Nothing here makes, resets or removes an agent or an account.
import { h, api, getJSON, icon, ICONS } from './util.js';
import { lookControls } from './appearance.js';
import { getPref } from './prefs.js';
import { mark } from './agents-void.js';
import { group, setRow, openRow } from './setting.js';
import { importRow } from './agent-import.js';
import { nameRow, agentColourRow, chatDevice, thinkingRow, thisPhoneGroup } from './settings.js';
import { agentNameRow } from './agent-settings.js';
import * as mx from './mx.js';
import * as tour from './setup-tour.js';
import { modelPc, needsModel, modelStep } from './setup-model.js';

const PHONE = '(max-width: 599px)';           // the phone layout: the bottom bar (app.css)
const first = (name) => String(name || '').trim().split(/\s+/)[0] || '';
const note = () => h('p', { class: 'when appearance-note', role: 'status' });
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.dataset.anim === 'off';

// IMPORT. Bringing an agent in from another Logos (agent-import.js, docs/agent-export.md): the row of Settings › Your
// account. A new person's Welcome has "Have an agent already?" only where this Logos allows it (the server's `can`).

// Their own agent has their username (docs/people.md); failing that, the first that is not shared.
const ownAgent = (agents, me) => agents.find((a) => a.name === me.username) || agents.find((a) => !a.shared && !a.household) || null;
const agentsNow = () => getJSON('/api/v2/agents').then((d) => (d && d.agents) || []).catch(() => []);
const settingsOf = (agent) => getJSON(`/api/v2/agents/${agent.name}/settings`).catch(() => null);

// What this person has, asked once for a run: which steps there are does not change under them.
let got = null;
async function gather(me) {
  if (got && got.user === me.username && Date.now() - got.at < 600000) return got;      // a later Set up again asks afresh
  const [agents, pc, importsD, verified] = await Promise.all([
    agentsNow(),
    modelPc(),                                               // whoever manages Logos: is there a model? (null for anyone else)
    getJSON(`/api/v2/people/${encodeURIComponent(me.username)}/imports`).catch(() => null),
    me.matrix_id && mx.saved() ? mx.isVerified().catch(() => false) : false]);
  const agent = ownAgent(agents, me);
  got = { user: me.username, at: Date.now(), agent, settings: agent ? await settingsOf(agent) : null, connected: !!verified, canImport: !!(importsD && importsD.can), pc };
  return got;
}
// For checks: ask again.
export function _forget() { got = null; }

// The steps of this person's run: the pages they have, and the Settings pages they can open.
function stepsFor(d, me) {
  const has = {
    welcome: true,
    // On a first run only. Asked here, not when the PC was looked up: what is gathered is kept for ten minutes, and
    // on a slow machine the first look came before the run was known to be a first one (CI, 11 Dec).
    model: tour.firstRun() && needsModel(d.pc),                                  // the AI computer: only while no model answers (11 Dec)
    chats: !!me.matrix_id && !d.connected,                    // no chat account, or this device already connected: nothing to do
    yours: tour.choices().length > 0,
    done: true,
  };
  return tour.STEPS.filter((s) => has[s.id]).map((s) => s.id);
}

// The agent's mark as a picture of it: its colour and name, lit, whatever it is doing now (that belongs to Agents).
function portrait(agent) {
  const el = mark(agent, { size: 'big', mood: 'awake' });
  el.setAttribute('aria-label', agent.display_name);
  el.removeAttribute('title');
  return el;
}

// The Logos tree filling in while a new person's agent is being made (a minute or two after the invitation): it rises
// quickly at first and ever more slowly, never quite whole until the agent is there. With reduced motion (the
// device's, or Animations off) it does not move: the tree stays faint and the line under it says what is happening.
function growingTree() {
  const el = h('div', { class: 'setup-tree', role: 'status' },
    h('span', { class: 'setup-tree-mark', 'aria-hidden': 'true' }, h('span', { class: 'mark-glyph setup-tree-ground' }), h('span', { class: 'mark-glyph setup-tree-fill' })),
    h('span', { class: 'when setup-tree-say' }, 'Getting your agent ready'));
  const t0 = Date.now();
  const paint = () => { if (!still()) el.style.setProperty('--fill', `${(92 * (1 - Math.exp(-(Date.now() - t0) / 50000))).toFixed(1)}%`); };
  paint();
  const timer = setInterval(() => { if (!el.isConnected) { clearInterval(timer); return; } paint(); }, 1000);
  el.stop = () => clearInterval(timer);
  return el;
}

// Welcome: your name; your agent's name and colour, with its mark following both.
function welcome({ d, state, retitle, alive }) {
  const said = note();
  const hero = h('div', { class: 'setup-hero' });
  const agentBox = h('div', { class: 'setup-agent' });
  function agentRows() {
    const a = d.agent, c = d.settings && d.settings.chat;
    const aSaid = note();
    const rows = [];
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
      rows.push(agentNameRow({ id: 'chat-name', key: 'display_name', title: 'Name', label: 'Name', short: 'In Logos, and its name in chats.', max: 40,
        locked: c.display_name.locked, hint: () => `Default: ${c.display_name.default}.`, chat: c, put, fresh: () => (d.settings && d.settings.chat) || {} }));
    }
    rows.push(agentColourRow(a, aSaid, 'Colour'));
    rows.push(thinkingRow(aSaid));          // 10 Dec: offered here, with the agent, now that the walk does not stop at Your account
    hero.replaceChildren(portrait(a));
    agentBox.replaceChildren(group('Your agent', { after: aSaid }, ...rows));
  }
  if (d.agent) agentRows();
  else {
    // Not made yet: the tree fills in, and Logos is asked every few seconds until the agent is there.
    const tree = growingTree();
    hero.replaceChildren(tree);
    const ask = async () => {
      if (!alive()) { tree.stop(); return; }
      const agent = ownAgent(await agentsNow(), state.me);
      if (!alive()) { tree.stop(); return; }
      if (!agent) { setTimeout(ask, 4000); return; }
      d.agent = agent; d.settings = await settingsOf(agent);
      tree.stop();
      if (alive()) agentRows();
    };
    setTimeout(ask, 4000);
  }
  // 11 Dec (the owner: "we don't need an export agent in the set up, just an import and then create/customise"): bringing
  // an agent in comes first, on a first run where this Logos allows it; taking one out is Settings › Your account's.
  const bring = tour.firstRun() && d.canImport ? importRow(state, { fresh: true }) : null;
  return [hero, group('You', { after: said }, nameRow(state, said, { title: 'Your name', short: 'What Logos calls you.', onSaved: retitle })),
    bring ? h('div', { class: 'setup-file' }, group('Have an agent already?', {}, bring)) : null, agentBox];
}

// Chats on this device: Settings › Chats & devices' own form (the chat password, then the recovery key). Once this
// device is connected and verified the set-up goes on by itself.
function chats({ d, state, onward }) {
  // Connected earlier in this run (they came back to the step): it says so, and Next goes on.
  if (d.connected) return [group('', { label: 'Chats on this device' }, setRow({ title: 'Connected', short: 'This device reads your chats.', cls: 'setup-chats-on' }))];
  let went = false;
  return [h('div', { class: 'setup-chats st-blocks' }, ...chatDevice(state, () => { if (!went) { went = true; onward(); } }))];
}

// Done: where Settings is, then Home, or the chat with their agent.
function done({ d }) {
  const phone = matchMedia(PHONE).matches;
  return [h('div', { class: 'setup-hero setup-hero-done' }, d.agent ? portrait(d.agent) : h('span', { class: 'setup-tick', 'aria-hidden': 'true' }, '✓')),
    group('', { label: 'Where things are' },
      openRow({ title: 'Settings', short: phone ? 'Under your initial, bottom right.' : 'At the foot of the menu on the left.', href: '#/settings', cls: 'setup-to-settings' }),
      ...(d.agent ? [openRow({ title: `Say hello to ${d.agent.display_name}`, short: 'Its chat, under Agents.', href: `#/chat/${d.agent.name}`, cls: 'setup-to-chat' })] : []))];
}
// Make it yours (10 Dec: "the right level of customisation, intrigue and simplicity"). Two choices made here, one tap
// each: the look, and this phone's notifications (the controls of Settings › Appearance and › Notifications). Then the
// house speaker, as a card to its guide. The other Settings pages are behind "More to set up", to open or leave; each
// is the real page, and the bar brings them back.
function yours({ state }) {
  const all = tour.choices(), speaker = all.find((c) => c.id === 'speaker'), rest = all.filter((c) => c.id !== 'speaker');
  const { looksBox, modeBox, note: lookNote } = lookControls();
  looksBox.classList.add('st-picker');
  const parts = [group('Look', { cls: 'setup-look', after: lookNote }, looksBox, modeBox)];
  if (all.some((c) => c.id === 'notifications')) parts.push(thisPhoneGroup(state));
  if (speaker) {
    parts.push(h('a', { class: 'setup-speaker-card', href: speaker.href },
      h('span', { class: 'setup-speaker-icon', 'aria-hidden': 'true' }, icon(ICONS.speaker)),
      h('span', { class: 'setup-speaker-text' }, h('strong', {}, 'Talk to your agent out loud'), h('span', { class: 'when' }, 'A speaker for the house: what to buy and how to set it up.')),
      h('span', { class: 'setup-speaker-go', 'aria-hidden': 'true' }, icon(ICONS.chevron))));
  }
  if (rest.length) {
    parts.push(h('details', { class: 'setup-more' }, h('summary', {}, 'More to set up'),
      group('', { label: 'More to set up' }, ...rest.map((c) => openRow({ title: c.name, short: c.say, href: c.href || `#/settings/${c.id}`, cls: `setup-choice setup-choice-${c.id}` })))));
  }
  return parts;
}
const model = ({ d, alive, ready }) => modelStep({ alive, pc: d.pc, onReady: ready });
const DRAW = { welcome, model, chats, yours, done };
const titleOf = (step, me) => (step.id === 'welcome' && first(me.display_name) ? `Welcome, ${first(me.display_name)}` : step.name);

// ── the screen ──────────────────────────────────────────────────────────────────────────────────
// Where "Chats on this device" was opened from (#/setup/chats?back=<address>): an address of this page, not the set-up.
function backTo() {
  const q = new URLSearchParams((location.hash.split('?')[1] || ''));
  const to = q.get('back') || '';
  return /^#\/(?!setup)/.test(to) ? to : '';
}
export async function setupView(root, [wanted], state) {
  const me = state.me;
  const returnTo = wanted === 'chats' ? backTo() : '';
  let here = true;
  // Until it knows which steps this person has: the logo, breathing, as when Logos itself opens (11 Dec: an empty card
  // with grey lines stood there). The step's card comes when there is something to put in it.
  const page = h('div', { class: 'setup setup-waiting', 'aria-busy': 'true' }, h('img', { class: 'setup-wait-logo', src: '/static/logo.svg', alt: 'Getting your set-up ready' }));
  root.replaceChildren(page);
  const d = await gather(me);
  if (!page.isConnected) return null;
  const firstRun = tour.firstRun();
  // A run starts here: "Set up again" (#/setup/welcome) always from the first step; a new person where they left off.
  // Chats on this device, opened from where it was needed by someone who already uses Logos: this one step, then back
  // to that place (nothing of the set-up is begun or written).
  const lone = !!returnTo && !firstRun && !tour.running() && !!me.matrix_id && !d.connected;
  // The same link on a device that is connected already (an old tab): straight back, never a whole run from Welcome.
  if (returnTo && !firstRun && !tour.running() && d.connected) { location.replace(returnTo); return null; }
  if (lone) tour.begin(['chats'], 'chats');
  else if (!tour.running() || (wanted === 'welcome' && !firstRun)) {
    const ids = stepsFor(d, me);
    // (someone who left off at one of the Settings stops the walk used to make resumes at the list of them)
    const left = getPref('onboard_step', '');
    tour.begin(ids, wanted === 'welcome' ? 'welcome' : firstRun ? (ids.includes(left) || !left ? left : 'yours') : ids[0]);
  }
  let w = tour.where();
  const named = w.steps.findIndex((s) => s.id === wanted && s.page);
  if (named >= 0 && named !== w.i) { tour.mark(wanted); w = tour.where(); }
  const { steps, i } = w, step = steps[i];
  // The step is a Settings page: that page, with the bar.
  if (!step.page) { location.replace(tour.hrefOf(step.id)); return null; }
  if (wanted !== step.id) { try { history.replaceState(history.state, '', `#/setup/${step.id}`); } catch (e) { /* the address stays */ } }
  const last = i === steps.length - 1, n = steps.length;
  const ids = steps.map((s) => s.id);
  // The last step ends the run (for a new person: remembered as done). Back from it starts the same steps again.
  if (last) tour.end('done');
  const to = (j) => { if (last) tour.begin(ids, step.id); tour.go(steps[j].id); };

  const leave = (hash) => { location.replace(hash); };
  const skip = () => { tour.end('left'); leave(lone ? returnTo : '#/home'); };
  const title = h('h1', { class: 'setup-title', id: 'setup-title', tabindex: '-1' }, titleOf(step, me));
  const progress = h('div', { class: 'setup-progress', role: 'progressbar', 'aria-label': 'Set-up', 'aria-valuemin': '1', 'aria-valuemax': String(n), 'aria-valuenow': String(i + 1),
    'aria-valuetext': `Step ${i + 1} of ${n}: ${step.name}` }, ...steps.map((s, j) => h('span', { class: j < i ? 'done' : j === i ? 'now' : '' })));
  // "Skip for now" for a new person; opened again from Settings it only closes.
  const skipBtn = h('button', { type: 'button', class: 'linkish setup-skip', onclick: skip }, firstRun ? 'Skip for now' : 'Close');
  const back = i > 0 ? h('button', { type: 'button', class: 'btn quiet setup-back', onclick: () => to(i - 1) }, 'Back') : null;
  const next = lone ? h('button', { type: 'button', class: 'btn setup-next', onclick: () => leave(returnTo) }, d.connected ? 'Done' : 'Later')
    : last ? h('button', { type: 'button', class: 'btn setup-next setup-finish', onclick: () => leave('#/home') }, 'Open Home')
    : h('button', { type: 'button', class: 'btn setup-next', onclick: () => to(i + 1) }, (step.id === 'chats' && !d.connected) || step.id === 'model' ? 'Later' : 'Next');
  const ctx = { d, state, alive: () => here && page.isConnected, retitle: () => { title.textContent = titleOf(step, state.me); },
    onward: () => { if (lone && here && page.isConnected) { d.connected = true; leave(returnTo); } else if (here && page.isConnected && !last) { d.connected = true; to(i + 1); } },
    // The AI computer: "Later" until a model answers, then "Next" (13 Dec).
    ready: (yes) => { if (!last) next.textContent = yes ? 'Next' : 'Later'; } };
  const body = h('div', { class: `setup-body setup-${step.id}` }, ...DRAW[step.id](ctx));
  page.replaceChildren(h('div', { class: 'setup-col' },
    h('header', { class: 'setup-top' }, h('img', { class: 'logo setup-logo', src: '/static/logo.svg', alt: 'Logos' }), lone ? h('span') : progress, last && !lone ? h('span', { class: 'setup-skip' }) : skipBtn),
    h('section', { class: 'setup-main', 'aria-labelledby': 'setup-title' },
      lone ? null : h('p', { class: 'when setup-count' }, `Step ${i + 1} of ${n}`), title, body),
    h('footer', { class: 'setup-foot' }, back || h('span', {}), next)));
  page.removeAttribute('aria-busy');
  page.dataset.step = step.id;
  // The step's name is read out, and Tab starts from it (not from the page's top) on each step.
  title.focus({ preventScroll: true });
  return () => { here = false; };
}
