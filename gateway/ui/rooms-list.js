// The chats list (13 Dec: moved out of the Agents page so the desktop column can show it on every chat screen):
// each agent's chat and each group (F36), newest first, with its last message and an unread count, so more groups
// and agents only add rows. Filters, a search once there are many, invitations, and pages of `pageSize` (pager.js).
import { h, getJSON, loading, reveal, focusIfKeyboard, listWhen, icon, ICONS } from './util.js';
import { pager, pageOf, clampPage } from './pager.js';
import * as mx from './mx.js';
import { mutedMark, muteOnHold, onMuteChange } from './chat-mute.js';
import { mark, groupAvatar, moods, MOODS, moodWords, listeningNow, baseMood, READY, setUnread } from './agents-void.js';
import { agentColour } from './appearance.js';

const scrollerOf = (el) => {
  for (let p = el; p && p !== document.body; p = p.parentElement) {
    const o = getComputedStyle(p).overflowY;
    if ((o === 'auto' || o === 'scroll') && p.scrollHeight > p.clientHeight) return p;
  }
  return null;
};
// `#/chat/gary/thread/x` is the row of `#/chat/gary`; a query is not part of the path.
const roomPath = (href) => String(href || '').split('?')[0].replace(/\/thread\/.*$/, '');

// With `tabs` (the Agents page's own list, below 1100 px, where the list sits under the stage) the two sections are two tabs
// side by side, Agents and Groups, one list showing and the other beside it, off screen: a tap on the other tab or a sideways
// swipe on the list slides it in. The choice is kept on this device, per person.
let seq = 0;
const SLIDE_MS = 200;
const TABS_MAX = '(max-width: 1099px)';
const PANES = ['agents', 'groups'];
const still = () => document.documentElement.dataset.motion === 'still' || document.documentElement.dataset.anim === 'off'
  || window.matchMedia('(prefers-reduced-motion: reduce)').matches;

// roomsList(agents, { pageSize, onDraw, tabs }) -> { el, refresh(), setHere(path), rowOf(path), setActive(bool), tabbed(), height(), destroy() }
// `height()` is the list's height once the shown pane has finished sliding in (tabs only).
export function roomsList(agents, { pageSize = 8, onDraw = null, headLink = false, tabs = false } = {}) {
  const SHOWN = pageSize === Infinity ? Number.MAX_SAFE_INTEGER : pageSize;
  let alive = true, active = true, here = null, moodNow = {}, moodAt = 0;
  const convBox = h('nav', { class: 'void-groups', 'aria-label': 'Chats' }, loading('cards', 2));
  let convShown = false;
  const uid = `rl${++seq}`;
  const mq = window.matchMedia(TABS_MAX);
  const tabbed = () => tabs && mq.matches;
  let sel = null, ui = null, sliding = false, dragging = false, dirty = false, slideT = 0, user = '';
  const tabKey = () => `logos-chats-tab:${user}`;
  const autoJoined = new Set();         // own agents' rooms asked to join once this view (refresh)
  // Kept across the 15-second refresh (23 Nov).
  const convView = { unread: false, query: '', page: 0 };
  // The row of the open chat is lit (aria-current), and stays so through every redraw.
  const applyHere = () => {
    for (const row of convBox.querySelectorAll('a.void-group')) {
      if (here && roomPath(row.getAttribute('href')) === here) row.setAttribute('aria-current', 'page'); else row.removeAttribute('aria-current');
    }
    const top = convBox.querySelector('a.void-sec-link');          // the Agents page itself
    if (top) { if (here === '#/chat') top.setAttribute('aria-current', 'page'); else top.removeAttribute('aria-current'); }
  };
  // The row's wrapper (.void-item): the column puts the open agent's conversations after it and its ⋯ buttons in it.
  const rowOf = (path) => [...convBox.querySelectorAll('a.void-group')].find((row) => roomPath(row.getAttribute('href')) === roomPath(path))?.closest('.void-item') || null;
  const setHere = (path) => {
    here = path ? roomPath(path) : null; applyHere();
    if (ui && /\/group\//.test(here || '') && sel !== 1) choose(1, false);        // a link to a group shows the Groups tab
  };
  // Each agent's state as a dot on its picture and in words after its name: asked at most every 5 s, painted at once from the
  // last answer. Only text and classes change, so a row never moves. The Agents page's own polling (moods() in agents-void.js)
  // announces its answers as `logos:moods`, which are painted here and count as the last ask.
  const apply = () => {
    for (const d of convBox.querySelectorAll('.void-status')) {
      const md = moodNow[d.dataset.agent]; if (!md) continue;
      const said = listeningNow(d.dataset.agent) ? 'Listening…' : MOODS[md];
      d.className = `void-status mood-${md}`; d.setAttribute('aria-label', said); d.title = said;
      const mk = d.closest('.void-pic')?.querySelector('.agent-mark'); if (mk) mk.className = mk.className.replace(/mood-\w+/, `mood-${md}`);
    }
    for (const w of convBox.querySelectorAll('.void-state')) {
      const md = moodNow[w.dataset.agent]; if (!md) continue;
      const on = listeningNow(w.dataset.agent), words = on ? 'Listening…' : md === READY ? '' : moodWords(md);
      w.className = `void-state mood-${md}${on ? ' listening' : ''}`;
      if (w.textContent !== words) w.textContent = words;
    }
  };
  const onMoods = (e) => { moodNow = { ...moodNow, ...e.detail }; moodAt = Date.now(); apply(); };
  window.addEventListener('logos:moods', onMoods);
  window.addEventListener('logos:listening', apply);
  const paintMoods = async () => {
    apply();
    if (Date.now() - moodAt < 5000 || !agents.length) return;
    moodAt = Date.now();
    try { moodNow = await moods(agents); if (alive) apply(); } catch (e) { /* the dots keep their last state */ }
  };
  // F36 part 2 (22 Nov): start a group from here, and answer an invitation to one.
  // A sheet over the screen (22 Nov: inside the page it squeezed the agents to a sliver on a phone).
  const form = h('div', { class: 'void-newgroup', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'New group' });
  const scrim = h('div', { class: 'void-scrim', onclick: () => closeForm() });
  const sheet = h('div', { class: 'void-sheet', hidden: true }, scrim, form);
  document.body.append(sheet);
  const onKey = (e) => { if (e.key === 'Escape' && !sheet.hidden) closeForm(); };
  document.addEventListener('keydown', onKey);
  function closeForm() { sheet.hidden = true; document.documentElement.classList.remove('sheet-open'); }
  async function openForm() {
    const c = await mx.get();
    const me = c.getUserId();
    const server = me.split(':').slice(1).join(':');
    const people = ((await getJSON('/api/v2/me/people').catch(() => ({ people: [] }))).people || []).filter((p) => !p.is_you);
    const name = h('input', { id: 'ng-name', type: 'text', placeholder: 'e.g. Holiday planning', maxlength: '60', autocomplete: 'off' });
    const tick = (id, label, sub, checked) => h('label', { class: 'ng-pick' },
      h('input', { type: 'checkbox', value: id, checked: checked ? '' : null }), h('span', {}, label, sub ? h('small', { class: 'when' }, ` ${sub}`) : null));
    const peopleBox = h('div', { class: 'ng-picks' }, ...people.map((p) => tick(`@${p.username}:${server}`, p.display_name, '', false)));
    const agentBox = h('div', { class: 'ng-picks' }, ...agents.filter((a) => a.matrix_id).map((a) =>
      tick(a.matrix_id, a.display_name, a.shared ? '' : '· answers only you', !!a.shared)));
    const msg = h('p', { class: 'when', role: 'status' });
    const go = h('button', { type: 'submit', class: 'btn' }, 'Create group');
    const picked = (box) => [...box.querySelectorAll('input:checked')].map((i) => i.value);
    form.replaceChildren(h('form', { class: 'settings-form', onsubmit: async (e) => {
      e.preventDefault();
      const ppl = picked(peopleBox), bots = picked(agentBox), title = name.value.trim();
      if (!title) { msg.textContent = 'Give the group a name.'; name.focus(); return; }
      if (!bots.length) { msg.textContent = 'Pick at least one agent: a group is people and agents together.'; return; }
      go.disabled = true; msg.textContent = 'Creating the group…';
      try {
        const r = await c.createRoom({ name: title, preset: 'private_chat', invite: [...ppl, ...bots],
          initial_state: [{ type: 'm.room.encryption', state_key: '', content: { algorithm: 'm.megolm.v1.aes-sha2' } }] });
        for (let i = 0; i < 50 && !c.getRoom(r.room_id); i++) await new Promise((ok) => setTimeout(ok, 200));
        const agent = agents.find((a) => a.matrix_id === bots[0]);
        location.hash = `#/chat/${agent.name}/group/${encodeURIComponent(r.room_id)}`;
      } catch (err) { msg.textContent = `The group could not be created: ${err.message}`; go.disabled = false; }
    } },
    h('h2', { class: 'label' }, 'New group'),
    h('label', { for: 'ng-name', class: 'field-label' }, 'Name'), name,
    people.length ? h('p', { class: 'field-label' }, 'People') : null, people.length ? peopleBox : null,
    h('p', { class: 'field-label' }, 'Agents'), agentBox,
    h('p', { class: 'when' }, 'Agents answer when someone asks them with @.'),
    h('div', { class: 'row' }, go, h('button', { type: 'button', class: 'btn quiet', onclick: () => closeForm() }, 'Cancel')), msg));
    sheet.hidden = false;
    document.documentElement.classList.add('sheet-open');
    form.scrollTop = 0;
    focusIfKeyboard(name);              // a phone keeps its keyboard down until the box is tapped
  }
  const newBtn = h('button', { type: 'button', class: 'linkish void-new', onclick: () => openForm() }, '+ New group');

  // ---- The two tabs (tabs only): the shown pane, the slide to the other, the swipe, the keys.
  const paint = () => {
    if (!ui) return;
    ui.tabEls.forEach((t, i) => { t.setAttribute('aria-selected', String(sel === i)); t.tabIndex = sel === i ? 0 : -1; });
    ui.panes.forEach((p, i) => { p.inert = sel !== i; });
    ui.acts.replaceChildren(...(ui.toggle ? [ui.toggle] : []), ...(sel === 1 ? [newBtn] : []));     // "+ New group" belongs to Groups
  };
  const setMoving = () => ui?.region.classList.toggle('moving', sliding || dragging);     // both panes show only while moving
  const endSlide = () => {
    sliding = false; setMoving();
    if (ui) { ui.region.style.transition = 'none'; ui.track.style.transition = 'none'; }
    if (dirty) { dirty = false; refresh(); }
  };
  // Put the track at the shown pane (plus `px` of finger) and the region at that pane's height; with `animate` both go over
  // SLIDE_MS (the stage follows: agents-void.js asks height()).
  const slideTo = (animate, px = 0) => {
    if (!ui) return;
    const { region, track, panes } = ui;
    track.style.transition = animate ? `transform ${SLIDE_MS}ms cubic-bezier(.2, .8, .2, 1)` : 'none';
    track.style.transform = `translate3d(calc(${-sel * 100}% + ${px}px), 0, 0)`;
    const hgt = panes[sel].offsetHeight;
    region.style.transition = animate ? `height ${SLIDE_MS}ms ease` : 'none';
    if (hgt) region.style.height = `${hgt}px`;
    clearTimeout(slideT);
    if (animate) { sliding = true; slideT = setTimeout(endSlide, SLIDE_MS + 40); } else if (sliding) endSlide();
  };
  const choose = (to, animate = !still(), settle = false) => {
    if (!ui) { sel = to; return; }
    const changed = to !== sel;
    sel = to;
    try { localStorage.setItem(tabKey(), PANES[sel]); } catch (e) { /* private mode */ }
    paint();
    slideTo(animate && (changed || settle));
    if (changed && onDraw) onDraw();
  };
  const tabNav = (e) => {
    const to = { ArrowRight: 1, ArrowLeft: 0, Home: 0, End: 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    choose(to);
    ui.tabEls[to].focus();
  };
  // A sideways swipe on the list takes the other pane; at the end (right on Agents, left on Groups) it is not taken and the
  // app's own swipe between its tabs gets it (app.js reads data-swiping, set from the first move that is taken to its end).
  const wireSwipe = (region) => {
    let g = null;
    const done = (cancel) => {
      if (!g) return;
      const w = g; g = null;
      delete region.dataset.swiping;
      if (!w.take) return;
      dragging = false;
      const wide = region.clientWidth || window.innerWidth;
      const far = Math.abs(w.dx) > wide * 0.3, flick = !cancel && Math.abs(w.v) > 0.45 && Math.abs(w.dx) > 30 && Math.sign(w.v) === Math.sign(w.dx);
      choose(far || flick ? 1 - sel : sel, !still(), true);
      if (dirty && !sliding) { dirty = false; refresh(); }
    };
    region.addEventListener('touchstart', (e) => {
      g = null; delete region.dataset.swiping;
      if (e.touches.length !== 1 || sliding) return;
      const t = e.touches[0];
      g = { x: t.clientX, y: t.clientY, lock: null, take: false, dx: 0, v: 0, t: e.timeStamp, lx: t.clientX };
    }, { passive: true });
    region.addEventListener('touchmove', (e) => {
      if (!g || e.touches.length !== 1) return;
      const t = e.touches[0], dx = t.clientX - g.x, dy = t.clientY - g.y;
      if (!g.lock) {
        if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
        g.lock = Math.abs(dx) > Math.abs(dy) * 1.2 ? 'x' : 'y';
        if (g.lock === 'x' && (dx < 0 ? 1 : 0) !== sel) { g.take = true; dragging = true; region.dataset.swiping = '1'; setMoving(); }
      }
      if (!g.take) return;
      const dt = Math.max(1, e.timeStamp - g.t);
      g.v = 0.8 * ((t.clientX - g.lx) / dt) + 0.2 * g.v; g.t = e.timeStamp; g.lx = t.clientX;
      const wide = region.clientWidth || window.innerWidth;
      g.dx = sel === 0 ? Math.min(0, Math.max(-wide, dx)) : Math.max(0, Math.min(wide, dx));
      if (!still()) slideTo(false, g.dx);
    }, { passive: true });
    region.addEventListener('touchend', () => done(false), { passive: true });
    region.addEventListener('touchcancel', () => done(true), { passive: true });
  };
  const drawTabs = ({ search, toggle, agentRows, groupRows, visible, invites, list, rowOfChat, inviteRow, filtering }) => {
    const fresh = (kind) => list.filter((r) => r.kind === kind && r.fresh).length;
    const counts = [fresh('agent'), fresh('group') + invites.length];       // a waiting invitation counts for Groups
    const names = ['Agents', 'Groups'];
    const tabEls = names.map((name, i) => h('button', { type: 'button', role: 'tab', id: `${uid}-tab-${i}`, class: `void-tab void-tab-${PANES[i]}`, 'data-pane': PANES[i],
      'aria-controls': `${uid}-pane-${i}`, onclick: () => choose(i), onkeydown: tabNav },
    h('span', { class: 'void-tab-name' }, name),
    counts[i] ? h('span', { class: 'void-unread', 'aria-label': `${counts[i]} unread` }, String(counts[i])) : null));
    const acts = h('div', { class: 'void-tabline-acts' });
    const none = () => (filtering ? h('p', { class: 'none void-empty' }, 'No chat matches.') : null);
    const pane = (i, ...kids) => h('section', { class: 'void-sec void-pane', role: 'tabpanel', id: `${uid}-pane-${i}`, 'aria-labelledby': `${uid}-tab-${i}`, 'data-sec': PANES[i] }, ...kids);
    const panes = [
      pane(0, ...agentRows.map(rowOfChat), agentRows.length ? null : none()),
      pane(1, ...invites.map(inviteRow), ...visible.map(rowOfChat), groupRows.length || invites.length ? null : none(),
        pager({ total: groupRows.length, size: SHOWN, page: convView.page, label: 'Groups', top: () => convBox, onPage: (to) => { convView.page = to; return refresh(); } })),
    ];
    const track = h('div', { class: 'void-track' }, ...panes);
    const region = h('div', { class: 'void-panes' }, track);
    const hadFocus = convBox.contains(document.activeElement) && document.activeElement.closest('[role="tab"]')?.dataset.pane;
    ui?.watch?.disconnect();
    ui = { region, track, panes, tabEls, acts, toggle, watch: null };
    wireSwipe(region);
    convBox.replaceChildren(...(search ? [h('div', { class: 'void-tools' }, search)] : []),
      h('div', { class: 'void-tabline' }, h('div', { class: 'void-tabs', role: 'tablist', 'aria-label': 'Chats' }, ...tabEls), acts), region);
    paint();
    slideTo(false);
    if (hadFocus) tabEls[PANES.indexOf(hadFocus)]?.focus({ preventScroll: true });
    if (typeof ResizeObserver === 'function') {            // a row arriving or a font loading changes the shown pane's height
      ui.watch = new ResizeObserver(() => { if (ui && !sliding && !dragging && ui.panes[sel].offsetHeight && parseFloat(ui.region.style.height) !== ui.panes[sel].offsetHeight) slideTo(false); });
      panes.forEach((p) => ui.watch.observe(p));
    }
  };
  // The list's height once the shown pane is all the way in (the region may still be on its way there).
  const height = () => {
    if (!ui || !tabbed()) return convBox.offsetHeight;
    const cs = getComputedStyle(ui.region), now = ui.region.offsetHeight + (parseFloat(cs.marginTop) || 0) + (parseFloat(cs.marginBottom) || 0);
    return convBox.offsetHeight - now + ui.panes[sel].offsetHeight;
  };
  mq.addEventListener?.('change', () => { if (tabs) refresh(); });

  const refresh = async () => {
    if (convBox.querySelector('.rail-acts details[open]')) return;     // not under an open ⋯ menu: the next refresh draws it
    if (sliding || dragging) { dirty = true; return; }                  // not under a finger or a slide: it is drawn when that ends
    try {
      const [{ conversationsOf, householdChatOf }, c] = await Promise.all([import('./chat-mx.js'), mx.get()]);
      if (sel === null) {
        user = c.getUserId() || '';
        let was = null; try { was = localStorage.getItem(tabKey()); } catch (e) { /* private mode */ }
        sel = was === 'groups' ? 1 : 0;
      }
      const list = conversationsOf(c, agents);
      // Invitations to groups waiting for you: Join or Decline (agents accept theirs by themselves).
      // Your own agent's chat with you (its home room, made by People › Add a person) is joined by itself: docs/people.md
      // says it is in your chats (13 Dec: it waited as "sam-agent" with Join). Every other invitation waits for you.
      const ownRooms = new Set(agents.filter((a) => !a.shared && a.home_room).map((a) => a.home_room));
      const all = c.getRooms().filter((r) => r.getMyMembership() === 'invite');
      for (const r of all.filter((x) => ownRooms.has(x.roomId) && !autoJoined.has(x.roomId))) {
        autoJoined.add(r.roomId);
        c.joinRoom(r.roomId).then(() => setTimeout(refresh, 800)).catch(() => autoJoined.delete(r.roomId));
      }
      const invites = all.filter((r) => !ownRooms.has(r.roomId));
      if (!alive) return;
      const invitedBy = (r) => r.getMember(c.getUserId())?.events?.member?.getSender?.() || '';
      const byAgent = (r) => agents.find((a) => a.matrix_id && a.matrix_id === invitedBy(r));
      const inviter = (r) => { const by = invitedBy(r); return by ? (byAgent(r)?.display_name || r.getMember(by)?.name || by) : ''; };
      // A chat an agent invites you to has no name of its own: the agent's name, never its account ("sam-agent").
      const named = (r) => r.currentState?.getStateEvents?.('m.room.name', '')?.getContent?.()?.name;
      const inviteName = (r) => (householdChatOf(agents, r.roomId)?.household_name) || named(r) || byAgent(r)?.display_name || r.name || 'A group';
      if (!convShown) { convShown = true; reveal(convBox); }
      // Two sections (13 Dec, the owner): Agents, the person's own agents in their fixed order (not by recency), compact rows;
      // Groups below by latest activity, invitations first, "+ New group" in its heading. Search and Unread filter both;
      // a section with nothing left hides.
      const q = convView.query.trim().toLowerCase();
      const keep = (r) => (!convView.unread || r.fresh) && (!q || `${r.name} ${r.text || ''}`.toLowerCase().includes(q));
      const order = (r) => agents.findIndex((a) => a.name === r.agent.name);
      const agentRows = list.filter((r) => r.kind === 'agent' && keep(r)).sort((x, y) => order(x) - order(y));
      const groupRows = list.filter((r) => r.kind === 'group' && keep(r)).sort((x, y) => (y.household ? 1 : 0) - (x.household ? 1 : 0) || y.ts - x.ts);   // the household's chat first
      convView.page = clampPage(convView.page, groupRows.length, SHOWN);
      const visible = pageOf(groupRows, convView.page, SHOWN);
      const unreadN = list.filter((r) => r.fresh).length;
      const filtering = !!q || convView.unread;
      const toggle = unreadN || convView.unread ? h('button', { type: 'button', class: `chip void-unread-toggle${convView.unread ? ' on' : ''}`, 'aria-pressed': String(convView.unread),
        onclick: () => { convView.unread = !convView.unread; convView.page = 0; refresh(); } }, 'Unread', h('span', { class: 'void-filter-n' }, String(unreadN))) : null;
      let search = null;
      if (list.length > 6) {
        search = h('input', { type: 'search', class: 'void-search', placeholder: 'Find a chat…', 'aria-label': 'Find a chat', autocomplete: 'off', value: convView.query });
        search.addEventListener('input', () => { convView.query = search.value; convView.page = 0; const at = search.selectionStart; refresh().then(() => { const s2 = convBox.querySelector('.void-search'); if (s2) { s2.focus(); s2.setSelectionRange(at, at); } }); });
      }
      const picture = (r) => (r.kind === 'agent' ? mark(r.agent, { size: 'tiny', mood: moodNow[r.agent.name] || baseMood(r.agent) })
        : groupAvatar(r.agent));
      const scroller = scrollerOf(convBox), kept = scroller ? scroller.scrollTop : 0;   // the page keeps its place on redraw (13 Dec)
      const rowOfChat = (r) => {
        const isAgent = r.kind === 'agent';
        const mood = moodNow[r.agent.name] || baseMood(r.agent);
        const row = h('a', { href: r.link, class: `void-group with-pic${isAgent && !r.text ? ' compact' : ''}${r.fresh ? ' unread' : ''}`, 'data-kind': r.kind, 'data-room': r.roomId || '', 'data-agent': r.kind === 'agent' ? r.agent.name : null },
          // An agent's picture carries its own colour (Settings › Chat look › Colour) as a soft disc behind its mark, whatever its
          // state: the state is the dot. No colour set: the picture is as it was.
          h('span', { class: `void-pic${isAgent && agentColour(r.agent.name) ? ' tinted' : ''}`, style: isAgent ? `--mark: var(--agent-${r.agent.name}, var(--${r.agent.name}, var(--accent)))` : null }, picture(r), r.fresh ? h('span', { class: 'void-dot', role: r.unread ? null : 'img', 'aria-label': r.unread ? null : 'New messages', 'aria-hidden': r.unread ? 'true' : null }) : null,
            // The agent's state is a small dot on its picture (the top bar that said it is gone from the desktop chat).
            isAgent ? h('span', { class: `void-status mood-${mood}`, 'data-agent': r.agent.name, role: 'img', 'aria-label': MOODS[mood], title: MOODS[mood] }) : null),
          h('span', { class: 'void-group-body' },
            // A muted chat: the bell with a line through it after its name; hold it (right click) to mute or unmute.
            h('span', { class: 'void-group-head' },
              // An agent's state in words follows its name (hidden whole when the row is too narrow for both: app.css).
              isAgent ? h('span', { class: 'void-name-line' }, h('span', { class: 'void-group-name' }, r.name),
                h('span', { class: `void-state mood-${mood}${listeningNow(r.agent.name) ? ' listening' : ''}`, 'data-agent': r.agent.name, 'aria-hidden': 'true' },
                  listeningNow(r.agent.name) ? 'Listening…' : mood === READY ? '' : moodWords(mood)))
                : h('span', { class: 'void-group-name' }, r.name),
              mutedMark(r.roomId),
              r.kind === 'group' && r.members ? h('span', { class: 'void-count', role: 'img', 'aria-label': `${r.members} members`, title: `${r.members} members` }, icon(ICONS.people), String(r.members)) : null,
              h('span', { class: 'when' }, r.ts ? listWhen(r.ts / 1000) : ''),
              r.unread ? h('span', { class: 'void-unread', 'aria-label': `${r.unread} unread` }, String(r.unread)) : null),
            // The same second line for an agent as for a group at every width; an agent's own words need no name before them.
            // An agent with nothing said yet has its name alone.
            isAgent && !r.text ? null : h('span', { class: 'void-group-last' },
              r.text ? `${r.who === 'You' ? 'You: ' : r.kind === 'group' && r.who ? `${r.who}: ` : ''}${r.text}` : 'Nothing said yet')));
        muteOnHold(row, r.roomId);
        return h('div', { class: 'void-item' }, row);
      };
      const inviteRow = (r) => h('div', { class: 'void-group invite' },
        h('span', { class: 'void-group-head' }, h('span', { class: 'void-group-name' }, inviteName(r)), h('span', { class: 'void-unread' }, 'Invited')),
        h('span', { class: 'void-group-last' }, inviter(r) ? `${inviter(r)} invited you` : 'You are invited'),
        h('span', { class: 'row void-invite-actions' },
          h('button', { type: 'button', class: 'btn small', onclick: async (e) => { e.target.disabled = true; try { await c.joinRoom(r.roomId); } catch (err) { e.target.disabled = false; } setTimeout(refresh, 800); } }, 'Join'),
          h('button', { type: 'button', class: 'btn quiet small', onclick: async (e) => { e.target.disabled = true; try { await c.leave(r.roomId); } catch (err) { e.target.disabled = false; } setTimeout(refresh, 800); } }, 'Decline')));
      const secHead = (label, ...more) => h('div', { class: 'void-sec-head' }, h('h2', { class: 'label void-sec-title' }, label), ...more);
      const agentsLabel = headLink ? h('a', { href: '#/chat', class: 'void-sec-link', 'aria-current': here === '#/chat' ? 'page' : null }, 'Agents') : 'Agents';
      const showGroups = groupRows.length || invites.length || !filtering;
      convBox.classList.toggle('tabbed', tabbed());
      if (tabbed()) drawTabs({ search, toggle, agentRows, groupRows, visible, invites, list, rowOfChat, inviteRow, filtering });
      else {
        ui?.watch?.disconnect(); ui = null;
        convBox.replaceChildren(
          ...(search ? [h('div', { class: 'void-tools' }, search)] : []),
          // "Unread" sits on the first heading's line, to the right of it (the Groups one when no agent is left to show).
          ...(agentRows.length ? [h('section', { class: 'void-sec', 'data-sec': 'agents', 'aria-label': 'Agents' }, secHead(agentsLabel, toggle), ...agentRows.map(rowOfChat))] : []),
          ...(showGroups ? [h('section', { class: 'void-sec', 'data-sec': 'groups', 'aria-label': 'Groups' }, secHead('Groups', agentRows.length ? null : toggle, newBtn),
            ...invites.map(inviteRow),
            ...visible.map(rowOfChat),
            pager({ total: groupRows.length, size: SHOWN, page: convView.page, label: 'Groups', top: () => convBox, onPage: (to) => { convView.page = to; return refresh(); } }))] : []),
          ...(!agentRows.length && !showGroups ? [h('div', { class: 'void-sec-head' }, h('p', { class: 'none void-sec-title' }, 'No chat matches.'), toggle)] : []));

      }
      setUnread(Object.fromEntries(list.filter((r) => r.kind === 'agent').map((r) => [r.agent.name, r.unread || 0])));   // the floating circles' badges
      paintMoods();
      applyHere();
      if (onDraw) onDraw();            // the column (rail.js) puts the open agent's conversations back under its row
      if (scroller) scroller.scrollTop = kept;
      convBox.hidden = false;
    } catch (e) { convBox.hidden = true; /* no Matrix in this browser: no list to show */ }
  };
  refresh();
  const muteOff = onMuteChange(() => { if (active) refresh(); });
  const convTimer = setInterval(() => { if (active && document.visibilityState === 'visible') refresh(); }, 15000);
  return { el: convBox, refresh, setHere, rowOf, tabbed, height,
    setActive: (on) => { const was = active; active = !!on; if (active && !was) refresh(); },
    destroy: () => { alive = false; clearInterval(convTimer); clearTimeout(slideT); ui?.watch?.disconnect(); muteOff(); window.removeEventListener('logos:moods', onMoods); window.removeEventListener('logos:listening', apply); sheet.remove(); document.removeEventListener('keydown', onKey);
      document.documentElement.classList.remove('sheet-open'); } };
}
