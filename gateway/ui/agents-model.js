// Models › Manage › Model PC, "Model in use": every agent's model, changed in one go (19 Dec; gateway/agents_model.py). One row:
// the model the agents use, as a choice of those the model server has. A pick is asked about first (each agent restarts,
// one at a time, when it has finished its reply), then each agent's state is said under the row until all are back.
import { h, api, getJSON, ask, modelName } from './util.js';
import { setRow, choice } from './setting.js';

const PATH = '/api/v2/models/agents-model';
const SHOWN_AFTER_S = 600;                 // a finished switch stays said for ten minutes

// The row's block (a .st-list), or null for nobody to switch. `onDone`: called once the agents are back (the page
// draws its figures again).
export async function agentsModel(onDone = () => {}) {
  let v;
  try { v = await getJSON(PATH); } catch (e) { return null; }
  if (!v || !(v.agents || []).length) return null;
  const node = h('div', { class: 'st-list am-list' });
  let timer = null;
  const running = () => v.job && v.job.state !== 'done';
  const names = () => Object.fromEntries(v.agents.map((a) => [a.name, a.display_name]));

  function draw() {
    const fixedAll = v.agents.every((a) => a.fixed);
    const why = !v.server_up ? 'The AI computer is not answering, so the models cannot be listed or changed now.'
      : fixedAll ? v.agents[0].fixed : '';
    const said = h('p', { class: 'when am-said', role: 'status' });
    const options = v.choices.map((c) => ({ value: c.id, label: modelName(c.id), short: c.loaded ? 'Loaded' : 'Loads with the first message' }));
    if (v.current && !options.some((o) => o.value === v.current)) options.unshift({ value: v.current, label: modelName(v.current) });
    const pick = choice({ name: 'agents-model', id: 'agents-model', label: 'All agents\' model', value: v.current, disabled: !!why || running() || !options.length,
      options: options.length ? options : [{ value: '', label: '—' }],
      onPick: async (id) => {
        if (id === v.current && !v.mixed) return;
        const n = v.agents.filter((a) => !a.fixed).length;
        const yes = await ask({ title: `Switch ${n === 1 ? 'the agent' : `all ${n} agents`} to ${modelName(id)}?`,
          text: 'Each agent restarts when it has finished its reply, one at a time: about a minute without replies each.', yes: 'Switch' });
        if (!yes) { pick.setValue(v.current); return; }
        said.textContent = 'Saving…';
        const r = await api(PATH, { method: 'POST', body: { model: id } }).catch(() => null);
        const out = r ? await r.json().catch(() => ({})) : {};
        if (!r || !r.ok) { pick.setValue(v.current); said.textContent = out.error || 'That did not switch just now.'; return; }
        v = out;
        draw();
      } });
    if (why || running()) pick.dataset.off = '1';
    // What each agent is at, while they switch and for a while after; one that was left as it was says why.
    const job = v.job && (running() || (Date.now() / 1000 - (v.job.finished || 0)) < SHOWN_AFTER_S) ? v.job : null;
    const lines = job ? h('ul', { class: 'am-agents', 'aria-label': `Switching to ${modelName(job.to)}` },
      Object.entries(job.agents || {}).map(([name, state]) => h('li', { class: `when${state === 'switched' || state === 'already on it' ? ' ok' : ''}`, 'data-agent': name },
        h('b', {}, names()[name] || name), ` ${state}`))) : null;
    // An agent on another model than the rest is named here (the cell per agent that showed it is gone, 19 Dec).
    const apart = v.agents.filter((a) => a.model && a.model !== v.current).map((a) => `${a.display_name} is on ${modelName(a.model)}`);
    node.replaceChildren(setRow({ title: 'All agents\' model', short: v.mixed && apart.length ? apart.join(' · ') : v.mixed ? 'The agents are on different models' : 'Writes their answers',
      keep: why ? [why] : [], control: pick, cls: 'am-row', after: [said, lines],
      more: ['Every agent that answers on the AI computer is given this model and restarted when it is idle, one at a time.',
        'One agent can be given another model in its own settings.'].map((t) => h('p', {}, t)) }));
    clearTimeout(timer);
    if (running()) timer = setTimeout(async () => {
      if (!node.isConnected) return;
      try { v = await getJSON(PATH); } catch (e) { /* asked again next time */ }
      const done = !running();
      draw();
      if (done) onDone();
    }, 4000);
  }
  draw();
  return node;
}
