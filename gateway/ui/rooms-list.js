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

// roomsList(agents, { pageSize, onDraw }) -> { el, refresh(), setHere(path), rowOf(path), setActive(bool), destroy() }
export function roomsList(agents, { pageSize = 8, onDraw = null, headLink = false } = {}) {
  const SHOWN = pageSize === Infinity ? Number.MAX_SAFE_INTEGER : pageSize;
  let alive = true, active = true, here = null, moodNow = {}, moodAt = 0;
  const convBox = h('nav', { class: 'void-groups', 'aria-label': 'Chats' }, loading('cards', 2));
  let convShown = false;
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
  const setHere = (path) => { here = path ? roomPath(path) : null; applyHere(); };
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

  const refresh = async () => {
    if (convBox.querySelector('.rail-acts details[open]')) return;     // not under an open ⋯ menu: the next refresh draws it
    try {
      const [{ conversationsOf }, c] = await Promise.all([import('./chat-mx.js'), mx.get()]);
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
      const inviteName = (r) => named(r) || byAgent(r)?.display_name || r.name || 'A group';
      if (!convShown) { convShown = true; reveal(convBox); }
      // Two sections (13 Dec, the owner): Agents, the person's own agents in their fixed order (not by recency), compact rows;
      // Groups below by latest activity, invitations first, "+ New group" in its heading. Search and Unread filter both;
      // a section with nothing left hides.
      const q = convView.query.trim().toLowerCase();
      const keep = (r) => (!convView.unread || r.fresh) && (!q || `${r.name} ${r.text || ''}`.toLowerCase().includes(q));
      const order = (r) => agents.findIndex((a) => a.name === r.agent.name);
      const agentRows = list.filter((r) => r.kind === 'agent' && keep(r)).sort((x, y) => order(x) - order(y));
      const groupRows = list.filter((r) => r.kind === 'group' && keep(r)).sort((x, y) => y.ts - x.ts);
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
      const secHead = (label, ...more) => h('div', { class: 'void-sec-head' }, h('h2', { class: 'label void-sec-title' }, label), ...more);
      const agentsLabel = headLink ? h('a', { href: '#/chat', class: 'void-sec-link', 'aria-current': here === '#/chat' ? 'page' : null }, 'Agents') : 'Agents';
      const showGroups = groupRows.length || invites.length || !filtering;
      convBox.replaceChildren(
        ...(search ? [h('div', { class: 'void-tools' }, search)] : []),
        // "Unread" sits on the first heading's line, to the right of it (the Groups one when no agent is left to show).
        ...(agentRows.length ? [h('section', { class: 'void-sec', 'data-sec': 'agents', 'aria-label': 'Agents' }, secHead(agentsLabel, toggle), ...agentRows.map(rowOfChat))] : []),
        ...(showGroups ? [h('section', { class: 'void-sec', 'data-sec': 'groups', 'aria-label': 'Groups' }, secHead('Groups', agentRows.length ? null : toggle, newBtn),
          ...invites.map((r) => h('div', { class: 'void-group invite' },
            h('span', { class: 'void-group-head' }, h('span', { class: 'void-group-name' }, inviteName(r)), h('span', { class: 'void-unread' }, 'Invited')),
            h('span', { class: 'void-group-last' }, inviter(r) ? `${inviter(r)} invited you` : 'You are invited'),
            h('span', { class: 'row void-invite-actions' },
              h('button', { type: 'button', class: 'btn small', onclick: async (e) => { e.target.disabled = true; try { await c.joinRoom(r.roomId); } catch (err) { e.target.disabled = false; } setTimeout(refresh, 800); } }, 'Join'),
              h('button', { type: 'button', class: 'btn quiet small', onclick: async (e) => { e.target.disabled = true; try { await c.leave(r.roomId); } catch (err) { e.target.disabled = false; } setTimeout(refresh, 800); } }, 'Decline')))),
          ...visible.map(rowOfChat),
          pager({ total: groupRows.length, size: SHOWN, page: convView.page, label: 'Groups', top: () => convBox, onPage: (to) => { convView.page = to; return refresh(); } }))] : []),
        ...(!agentRows.length && !showGroups ? [h('div', { class: 'void-sec-head' }, h('p', { class: 'none void-sec-title' }, 'No chat matches.'), toggle)] : []));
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
  return { el: convBox, refresh, setHere, rowOf,
    setActive: (on) => { const was = active; active = !!on; if (active && !was) refresh(); },
    destroy: () => { alive = false; clearInterval(convTimer); muteOff(); window.removeEventListener('logos:moods', onMoods); window.removeEventListener('logos:listening', apply); sheet.remove(); document.removeEventListener('keydown', onKey);
      document.documentElement.classList.remove('sheet-open'); } };
}
