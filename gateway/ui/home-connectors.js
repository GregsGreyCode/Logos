// Household › Home connectors (gateway/home_connectors.py, docs/home-connectors.md): for whoever manages Logos. Each
// household has its own set-up and its own page, opened from its card on the Household page.
// Whether Jellyseerr and the Docmost spaces are set up for it, what its agents requested lately, which Docmost
// spaces each agent may read, and Take away for one. A connector is set up here: the fields it needs come from the
// server (home_connectors.SETUP) and are typed in one sheet; a key or a password is written and never shown again.
// Test calls the service once with what is saved. A new space is given by answering the agent's question in
// Notifications.
import { h, api, getJSON, when, loading, emptyState, ask, formSheet } from './util.js';
import { group, setRow, actionRow, blocks, slot, valueButton, choice } from './setting.js';
import { holdPlace } from './models.js';

const PATH = '/api/v2/homelab/connectors';

// The row of the Settings list ({value, problem}, as settings.js statusOf): how many are set up; a config that is
// there but cannot be used is a problem.
const of = (household) => (household ? `?household=${encodeURIComponent(household)}` : '');
export const connectorsHref = (household) => `#/people/_connectors/${encodeURIComponent(household || 'household')}`;
export function homeConnectorsSummary(household = '') {
  return getJSON(PATH + of(household)).then((d) => {
    const all = [['Jellyseerr', d.jellyseerr || {}], ['Docmost spaces', d.docmost || {}]];
    const broken = all.filter(([, c]) => !c.set_up && c.problem);
    const on = all.filter(([, c]) => c.set_up).length;
    if (broken.length) return { value: 'Needs a look', problem: `Home connectors: ${broken[0][0]} is not set up right` };
    return { value: on === 2 ? 'Both set up' : on ? '1 set up' : 'Not set up', problem: null };
  });
}

const state = (c, on) => (c.set_up ? on : c.problem ? c.problem : '');
const SAFE = 'The agents never get an address or a key: Logos makes each call for them.';
const HINT = { url: 'http://…', list: 'Names, with commas between' };

export function homeConnectorsPage(body_, { household = '' } = {}) {
  const body = body_, Q = of(household);
  let alive = true;
  const msg = h('p', { class: 'when hc-msg', role: 'status' });
  const list = slot(loading('rows', 4));

  let last = null;
  function draw(d) {
    if (!alive) return;
    last = d;
    const j = d.jellyseerr || {}, dm = d.docmost || {}, agents = d.agents || [];
    const recent = (j.recent || []).map((r) => setRow({ title: r.title, cls: 'hc-request',
      // Who it was for: a person's own agent has one person (known); the household agent can only say who asked.
      short: `${r.who}${r.asked_by ? (r.known ? `, for ${r.asked_by}` : `, for ${r.asked_by} (as it says)`) : ''} · ${when(r.ts)}` }));
    // Each agent: what it may do with the connectors (the same cell as Settings › Permissions, Home network), its film
    // requests today, and the Docmost spaces approved for it.
    const LEVELS = [{ value: 'tell', label: 'Look, request and ask', short: 'Requests films; asks for spaces' },
      { value: 'read', label: 'Look only', short: 'Searches, and reads spaces it already has' }, { value: 'none', label: 'No access', short: 'The connectors refuse it' }];
    const spaces = agents.map((a) => group(a.display_name, { label: `${a.display_name}: connectors`, cls: 'hc-agent', attrs: { 'data-agent': a.name },
      note: a.waiting.length ? `Asked for ${a.waiting.join(', ')}: answer in Notifications.` : '' },
    a.top ? setRow({ title: 'Access', short: (LEVELS.find((l) => l.value === a.level) || {}).short || '', cls: 'hc-access', more: ['The same setting as Settings › Permissions, Home network.'],
      control: choice({ name: `hc-access-${a.name}`, label: `${a.display_name}: access`, value: a.level,
        options: LEVELS.filter((l) => l.value !== 'tell' || a.top === 'tell'), onPick: (v) => setAccess(a, v) }) }) : null,
    j.set_up ? setRow({ title: 'Film requests today', short: `${a.requests_today} of ${j.per_day}`, cls: 'hc-today' }) : null,
    ...(!dm.set_up && !a.spaces.length ? [] : a.spaces.length ? a.spaces.map((s) => actionRow({ title: s.name, cls: 'hc-space', attrs: { 'data-space': s.id },
      short: `Can read every page of it. Approved by ${s.by || 'an admin'}${s.ts ? ` · ${when(s.ts)}` : ''}`,
      label: 'Take away', danger: true, btnAttrs: { 'aria-label': `Take ${s.name} away from ${a.display_name}` },
      onClick: () => takeAway(a, s) }))
      : [setRow({ title: 'No spaces', short: 'It asks when someone wants one read.', cls: 'hc-none' })])));
    const remove = (name, c, on) => (on ? actionRow({ title: c.remove, label: c.remove, danger: true, cls: 'hc-remove', attrs: { 'data-connector': name },
      short: name === 'docmost' ? 'The login stays; no space is on offer.' : 'Its address and key are deleted.',
      btnAttrs: { 'aria-label': `${c.remove}: ${NAMES[name]}` }, onClick: () => disconnect(name, c) }) : null);
    list.fill(
      group('Jellyseerr', { label: 'Jellyseerr', cls: 'hc-jellyseerr' },
        setRow({ title: j.set_up ? 'Set up' : j.problem ? 'Not working' : 'Not set up', cls: `hc-status${j.problem && !j.set_up ? ' hc-bad' : ''}`, attrs: { 'data-set-up': String(!!j.set_up) },
          short: state(j, 'Agents can search, and request films and series.'),
          more: [SAFE, 'An agent can look up a film or series and request one; every request is listed here and in Notifications.'],
          keep: j.set_up ? [`Requests need no approval. At most ${j.per_day} a day for each agent.`] : [] }),
        ...setup('jellyseerr', j), remove('jellyseerr', j, (j.setup || []).some((f) => (f.kind === 'secret' ? f.saved : f.kind !== 'number' && f.value)))),
      j.set_up || recent.length ? group('Latest requests', { label: 'Latest requests', cls: 'hc-recent' },
        ...(recent.length ? recent : [setRow({ title: 'None yet', short: 'What the agents request shows here.', cls: 'hc-none' })])) : null,
      group('Docmost spaces', { label: 'Docmost spaces', cls: 'hc-docmost' },
        setRow({ title: dm.set_up ? 'Set up' : dm.problem ? 'Not working' : 'Not set up', cls: `hc-status${dm.problem && !dm.set_up ? ' hc-bad' : ''}`, attrs: { 'data-set-up': String(!!dm.set_up) },
          short: state(dm, `On offer: ${(dm.offered || []).join(', ')}.`),
          more: [SAFE, 'A space is approved for an agent in Notifications, by you, or for a person’s own agent by that person. You can take it away here.'],
          keep: dm.set_up ? ['Agents see these names only, until you approve a space for one. Read only.'] : [] }),
        ...setup('docmost', dm), remove('docmost', dm, (dm.offered || []).length > 0)),
      ...(j.set_up || dm.set_up || agents.some((a) => a.spaces.length) ? spaces : []));
  }
  // A connector's own fields: one row with its address, and a sheet that holds them all (text is typed in a sheet, as
  // on every Settings page). Save sends what changed; an empty key or password keeps the one saved. Then Test.
  const tested = {};
  const NAMES = { jellyseerr: 'Jellyseerr', docmost: 'Docmost' };
  function setup(name, c) {
    const fields = c.setup || [];
    if (!fields.length) return [];
    const any = fields.some((f) => (f.kind === 'secret' ? f.saved : f.kind !== 'number' && f.value));
    const url = (fields.find((f) => f.kind === 'url') || {}).value || '';
    const missing = fields.filter((f) => f.kind !== 'number' && !(f.kind === 'secret' ? f.saved : f.value)).map((f) => f.label.toLowerCase());
    const open = valueButton({ value: any ? 'Change' : 'Set up', label: `${NAMES[name]} connection`, cls: `hc-open hc-open-${name}`, onOpen: () => {
      const inputs = fields.map((f) => {
        const secret = f.kind === 'secret', id = `hc-${name}-${f.id}`;
        const input = h('input', { id, type: secret ? 'password' : f.kind === 'number' ? 'number' : 'text', inputmode: f.kind === 'url' ? 'url' : null, class: `hc-field hc-${f.id}`,
          ...(f.kind === 'number' ? { min: String(f.least), max: String(f.most), step: '1' } : {}),
          autocomplete: 'off', spellcheck: 'false', value: secret ? '' : (f.value || ''),
          placeholder: secret ? (f.saved ? 'Saved: paste to replace' : '') : (HINT[f.kind] || '') });
        return { f, input, nodes: [h('label', { for: id, class: 'field-label' }, f.label), input] };
      });
      formSheet({ title: `${NAMES[name]} connection`, cls: 'hc-sheet', focus: inputs[0].input,
        body: h('div', { class: 'settings-form form st-form' }, ...inputs.flatMap((x) => x.nodes)),
        onSave: async () => {
          const body = {};
          for (const { f, input } of inputs) {
            const v = input.value.trim();
            if (f.kind === 'secret' ? v : v !== (f.value || '')) body[f.id] = v;
          }
          if (!Object.keys(body).length) return true;
          const r = await api(`${PATH}/${name}${Q}`, { method: 'PUT', body }).catch(() => null);
          const out = r ? await r.json().catch(() => ({})) : {};
          if (!r || !r.ok) return out.error || 'That did not save just now.';
          delete tested[name]; msg.textContent = '';
          holdPlace(body_, () => draw(out));
          return true;
        } });
    } });
    const rows = [setRow({ title: 'Address', short: url || 'None yet', keep: any && missing.length ? [`Missing: ${missing.join(', ')}.`] : [],
      control: open, cls: 'hc-setup', attrs: { 'data-connector': name } })];
    if (!any) return rows;
    const t = tested[name];
    rows.push(actionRow({ title: 'Connection test', short: t ? t.words : 'Not tested', label: 'Test', cls: `hc-test${t ? (t.ok ? ' hc-ok' : ' hc-bad') : ''}`,
      attrs: { 'data-connector': name }, btnAttrs: { 'aria-label': `Test ${name === 'docmost' ? 'Docmost' : 'Jellyseerr'}` },
      onClick: async () => {
        const r = await api(`${PATH}/${name}/test${Q}`, { method: 'POST' }).catch(() => null);
        tested[name] = r && r.ok ? await r.json().catch(() => ({ ok: false, words: 'That could not be tested just now.' })) : { ok: false, words: 'That could not be tested just now.' };
        if (last) holdPlace(body_, () => draw(last));
      } }));
    return rows;
  }
  async function setAccess(a, level) {
    const r = await api('/api/v2/permissions', { method: 'PUT', body: { household: a.household || undefined, agent: a.name, cell: 'network.connectors', level } }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    msg.textContent = r && r.ok ? '' : (out.message || 'That did not save just now.');
    load();
  }
  async function disconnect(name, c) {
    if (!await ask({ title: `${c.remove}?`, text: name === 'docmost' ? 'The agents can no longer see or read any Docmost space, at once.' : 'The agents can no longer search or request in Jellyseerr, at once. Its address and key are deleted from Logos.', yes: c.remove, danger: true })) return;
    const r = await api(`${PATH}/${name}${Q}`, { method: 'DELETE' }).catch(() => null);
    if (!r || !r.ok) { msg.textContent = 'That could not be done just now.'; return; }
    delete tested[name]; msg.textContent = '';
    const out = await r.json().catch(() => null);
    if (out) holdPlace(body_, () => draw(out)); else load();
  }
  async function takeAway(a, s) {
    if (!await ask({ title: `Take ${s.name} away?`, text: `${a.display_name} can no longer read the Docmost space ${s.name}, at once. It can ask again.`, yes: 'Take away', danger: true })) return;
    const r = await api(`/api/v2/homelab/spaces/${encodeURIComponent(a.name)}/${encodeURIComponent(s.id)}`, { method: 'DELETE' }).catch(() => null);
    msg.textContent = r && r.ok ? `${a.display_name} can no longer read ${s.name}.` : 'That could not be taken away just now.';
    load();
  }
  function load() {
    return getJSON(PATH + Q).then(draw, () => {
      if (alive) list.fill(group('', { label: 'Home connectors' }, emptyState({ icon: 'lock', heading: 'Only whoever manages Logos can see this', action: { admin: true } })));
    });
  }
  body.replaceChildren(blocks({ cls: 'hc-page' },
    ...list.nodes, msg));
  load();
  return () => { alive = false; };
}
