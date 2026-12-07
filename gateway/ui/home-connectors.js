// Settings › Home connectors (7 Dec; gateway/home_connectors.py, docs/home-connectors.md): for whoever manages Logos.
// Whether Jellyseerr and the Docmost spaces are set up on the server, what the agents requested lately, which Docmost
// spaces each agent may read, and Take away for one. Setting a connector up is done in a file on the server (it holds
// an address and a key), so this page only says where; a new space is given by answering the agent's question in
// Notifications. Nothing here calls the home network: "Set up" means the file is there and reads well.
import { h, api, getJSON, when, loading, emptyState, ask } from './util.js';
import { intro, group, setRow, actionRow, blocks, slot } from './setting.js';

const PATH = '/api/v2/homelab/connectors';

// The row of the Settings list ({value, problem}, as settings.js statusOf): how many are set up; a config that is
// there but cannot be used is a problem.
export function homeConnectorsSummary() {
  return getJSON(PATH).then((d) => {
    const all = [['Jellyseerr', d.jellyseerr || {}], ['Docmost spaces', d.docmost || {}]];
    const broken = all.filter(([, c]) => !c.set_up && c.problem);
    const on = all.filter(([, c]) => c.set_up).length;
    if (broken.length) return { value: 'Needs a look', problem: `Home connectors: ${broken[0][0]} is not set up right` };
    return { value: on === 2 ? 'Both set up' : on ? '1 set up' : 'Not set up', problem: null };
  });
}

const state = (c, on) => (c.set_up ? on : c.problem ? `Not working: ${c.problem}.` : 'Not set up.');

export function homeConnectorsPage(body) {
  let alive = true;
  const msg = h('p', { class: 'when hc-msg', role: 'status' });
  const list = slot(loading('rows', 4));

  function draw(d) {
    if (!alive) return;
    const j = d.jellyseerr || {}, dm = d.docmost || {}, agents = d.agents || [];
    const recent = (j.recent || []).map((r) => setRow({ title: r.title, cls: 'hc-request',
      // Who it was for: a person's own agent has one person (known); the household agent can only say who asked.
      short: `${r.who}${r.asked_by ? (r.known ? `, for ${r.asked_by}` : `, for ${r.asked_by} (as it says)`) : ''} · ${when(r.ts)}` }));
    const LOWERED = { none: 'Turned off for it in Settings › Permissions.', read: 'Lowered to Read in Settings › Permissions: it cannot request or ask.' };
    const spaces = agents.map((a) => group(a.display_name, { label: `${a.display_name}: Docmost spaces`, cls: 'hc-agent', attrs: { 'data-agent': a.name },
      note: [LOWERED[a.lowered], a.waiting.length ? `Asked for ${a.waiting.join(', ')}: answer in Notifications.` : ''].filter(Boolean).join(' ') },
    ...(a.spaces.length ? a.spaces.map((s) => actionRow({ title: s.name, cls: 'hc-space', attrs: { 'data-space': s.id },
      short: `Can read every page of it. Approved by ${s.by || 'an admin'}${s.ts ? ` · ${when(s.ts)}` : ''}`,
      label: 'Take away', danger: true, btnAttrs: { 'aria-label': `Take ${s.name} away from ${a.display_name}` },
      onClick: () => takeAway(a, s) }))
      : [setRow({ title: 'No spaces', short: 'It can read none. It asks when someone wants one read.', cls: 'hc-none' })])));
    list.fill(
      group('Jellyseerr', { label: 'Jellyseerr', cls: 'hc-jellyseerr' },
        setRow({ title: 'Jellyseerr', cls: 'hc-status', attrs: { 'data-set-up': String(!!j.set_up) },
          short: state(j, 'Set up. Agents can search, and request films and series.'),
          keep: j.set_up ? [`Requests need no approval. At most ${j.per_day} a day for each agent; every one is listed here and in Notifications.`]
            : ['Set up on the server: the file ~/.config/logos/jellyseerr.'] }),
        ...agents.map((a) => setRow({ title: `${a.display_name} today`, short: `${a.requests_today} of ${j.per_day} requests`, cls: 'hc-today' }))),
      j.set_up || recent.length ? group('Latest requests', { label: 'Latest requests', cls: 'hc-recent' },
        ...(recent.length ? recent : [setRow({ title: 'None yet', short: 'What the agents request shows here.', cls: 'hc-none' })])) : null,
      group('Docmost spaces', { label: 'Docmost spaces', cls: 'hc-docmost' },
        setRow({ title: 'Docmost spaces', cls: 'hc-status', attrs: { 'data-set-up': String(!!dm.set_up) },
          short: state(dm, `On offer: ${(dm.offered || []).join(', ')}.`),
          keep: dm.set_up ? ['An agent sees these names only. It reads a space once you approve it for that agent. Read only.']
            : ['Set up on the server: DOCMOST_SPACES in the file ~/.config/logos/docmost.'] })),
      ...(dm.set_up || agents.some((a) => a.spaces.length) ? spaces : []));
  }
  async function takeAway(a, s) {
    if (!await ask({ title: `Take ${s.name} away?`, text: `${a.display_name} can no longer read the Docmost space ${s.name}, at once. It can ask again.`, yes: 'Take away', danger: true })) return;
    const r = await api(`/api/v2/homelab/spaces/${encodeURIComponent(a.name)}/${encodeURIComponent(s.id)}`, { method: 'DELETE' }).catch(() => null);
    msg.textContent = r && r.ok ? `${a.display_name} can no longer read ${s.name}.` : 'That could not be taken away just now.';
    load();
  }
  function load() {
    return getJSON(PATH).then(draw, () => {
      if (alive) list.fill(group('', { label: 'Home connectors' }, emptyState({ icon: 'lock', heading: 'Only whoever manages Logos can see this', action: { admin: true } })));
    });
  }
  body.replaceChildren(blocks({ cls: 'hc-page' },
    intro({ title: 'Home connectors', short: 'What the agents can use on the home network: Jellyseerr and Docmost.',
      keep: ['They never get an address or a key: Logos makes each call for them.'],
      more: ['Who: the household agent, and each person’s own agent. A person’s agent gets these two things only, never the household agent’s homelab menu. Turn it down or off for one agent in Settings › Permissions, under Home network.',
        'Jellyseerr: an agent can look up a film or series, request one, and see how the latest requests are getting on. A request goes straight through, a few a day at most.',
        'Docmost: an agent sees the names of the spaces on offer. It can read one only after that space is approved for it in Notifications: by you, or for a person’s own agent by that person. You can take it away here.',
        'Both are set up in files on the server, never here: see docs/home-connectors.md in the repository.'] }),
    ...list.nodes, msg));
  load();
  return () => { alive = false; };
}
