// Routines (22 Nov; it replaces the agent's About page): what an agent does on its own, in plain
// words. The built-in ones (morning briefing, weekly digest, what changed) are switched and timed here,
// kept by Logos through every deploy; the ones you asked your agent for can be paused or deleted (to
// add or change one, ask the agent); the rest work behind the scenes, read only in the "Agent managed routines" fold.
// 6 Dec: a routine is what starts it, then steps, and the page groups them by how they start: "At a time" (all of the
// above, done by the agent) and "When you say" (routines.js: a phrase, then steps Logos does at once). A later "When
// something happens" would be a third group here.
import { modelName, h, api, getJSON, none, loading, icon, ICONS, shortName, when, ask, dialog, reveal, focusIfKeyboard } from './util.js';
import * as mx from './mx.js';
import { agentBar, baseMood, MOODS } from './agents-void.js';

// Logos's routine jobs (gateway/agent_runtime.py ROUTINE_JOBS): shown as the Built in cards, not as rows.
const ROUTINE_JOBS = new Set(['morning-briefing', 'morning-briefing-check', 'morning-briefing-weekend',
  'morning-briefing-weekend-check', 'weekly-digest', 'changes-daily', 'changes-week', 'changes-check']);
const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

function runTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  if (d.getTime() <= Date.now()) return when(d.getTime() / 1000);
  // Ahead: "10:00" today, "tomorrow 10:00", a weekday this week, then the date.
  const days = Math.round((new Date(d.toDateString()) - new Date(new Date().toDateString())) / 86400000);
  const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  if (days === 0) return time;
  if (days === 1) return `tomorrow ${time}`;
  if (days < 7) return `${d.toLocaleDateString([], { weekday: 'short' })} ${time}`;
  return `${d.toLocaleDateString([], { day: 'numeric', month: 'short' })} ${time}`;
}
// A job someone asked for is named by the agent ("daily-question"): shown as words.
const named = (j) => (j.managed ? j.label : (j.label || j.name).replace(/[-_]+/g, ' ').replace(/^./, (c) => c.toUpperCase()));

// "0 * * * *" and friends, in words, for the handful of shapes Logos uses; hermes already words people's own.
function schedule(s) {
  if (/^once at /.test(s)) return `Once, ${runTime(s.slice(8).replace(' ', 'T'))}`;
  const m = s.match(/^(\S+) (\S+) \* \* (\S+)$/);
  if (!m) return s.charAt(0).toUpperCase() + s.slice(1);
  const [, min, hour, dow] = m;
  if (min === '*' && hour === '*') return 'Every minute';
  if (/^\*\/\d+$/.test(min) && hour === '*') return `Every ${min.slice(2)} minutes`;
  // An agent's own minutes (its time slot, gateway/agent_slots.py): "5,20,35,50" is every 15 minutes from :05.
  const list = min.split(',').map(Number);
  if (hour === '*' && list.length > 1 && list.every((v, i) => Number.isInteger(v) && (i === 0 || v - list[i - 1] === list[1] - list[0]))
      && list[list.length - 1] + (list[1] - list[0]) === 60 + list[0]) {
    return `Every ${list[1] - list[0]} minutes, from :${String(list[0]).padStart(2, '0')}`;
  }
  if (hour === '*') return /^\d+$/.test(min) ? `Hourly at :${min.padStart(2, '0')}` : 'Hourly';
  const at = `${hour.padStart(2, '0')}:${min.padStart(2, '0')}`;
  const named = { '1-5': 'Weekdays', '0,6': 'Weekends', '6,0': 'Weekends' };
  return dow === '*' ? `Daily ${at}` : `${named[dow] || `${DAYS[Number(dow) % 7]}s`} ${at}`;
}

export async function agentsView(root, [agentArg, sub, third]) {
  if (agentArg && sub === 'routines' && third) {   // 6 Dec: one routine's own page, or a new one (routines.js)
    const { routineView } = await import('./routines.js');
    return routineView(root, agentArg, third);
  }
  if (agentArg && sub === 'settings') {             // E6: the agent's settings page (agent-settings.js)
    const { agentSettingsView } = await import('./agent-settings.js');
    return agentSettingsView(root, agentArg);
  }
  if (agentArg && (sub === 'vault' || sub === 'files')) {   // F47 phase 3: what people sent it, its Vault (files.js; "files" before 4 Dec)
    const { filesView } = await import('./files.js');
    return filesView(root, agentArg);
  }
  if (agentArg && sub === 'activity') {             // S6.6: its recent runs (activity.js)
    const { activityView } = await import('./activity.js');
    return activityView(root, agentArg);
  }
  let alive = true;
  let data = { agents: [], others: [] };
  root.replaceChildren(h('div', { class: 'page' }, h('h1', {}, 'Routines'), loading('rows', 4)));
  try { data = await getJSON('/api/v2/agents'); } catch (e) { /* shown below */ }
  const agent = data.agents.find((a) => a.name === agentArg) || data.agents[0];
  const detail = h('div', { class: 'routines' });

  // Which agent (a wide screen): your agents as cards. On a phone the agent's own bar is the header.
  // Its state in the Agents screen's words (Asleep, Awake, Unplugged, Not running), not the sandbox's "Running" (UI review, 28 Nov).
  const moodLine = (a) => {
    if (a.stopped) return h('span', { class: 'status mood-off down' }, 'Stopped');     // F12: on purpose, until started
    const m = baseMood(a); return h('span', { class: `status mood-${m}${m === 'awake' ? ' up' : m === 'off' ? ' down' : ''}` }, MOODS[m]);
  };

  // F12 (30 Nov): Stop and Start. Stopping keeps the agent (nothing is deleted) and it stays stopped,
  // through restarts and updates, until someone starts it. Admins for any agent, each person for their own;
  // the server checks this too (can_power says what it will allow).
  const powerButton = (a) => {
    const stopped = a.stopped || a.state === 'stopped';
    if (!a.can_power || !(stopped || a.running)) return null;
    const btn = h('button', { type: 'button', class: 'btn quiet small' }, stopped ? 'Start' : 'Stop');
    btn.addEventListener('click', async (e) => {
      e.preventDefault(); e.stopPropagation();
      const action = stopped ? 'start' : 'stop';
      if (action === 'stop' && !await ask({ title: `Stop ${a.display_name}?`, yes: 'Stop', danger: true,
        text: `${a.display_name} will not answer or run its routines until it is started again. Nothing is deleted.` })) return;
      btn.disabled = true; btn.textContent = action === 'stop' ? 'Stopping…' : 'Starting…';
      const r = await api(`/api/v2/agents/${a.name}/${action}`, { method: 'POST' }).catch(() => null);
      const d = r ? await r.json().catch(() => ({})) : {};
      if (!r || !r.ok) { say(d.message || 'That did not work just now.'); btn.disabled = false; btn.textContent = stopped ? 'Start' : 'Stop'; return; }
      let job = d;
      for (let i = 0; i < 150 && alive && job.state === 'restarting'; i++) {     // up to five minutes
        await new Promise((ok) => setTimeout(ok, 2000));
        job = await getJSON(`/api/v2/agents/${a.name}/power`).catch(() => job);
      }
      if (!alive) return;
      alive = false;
      await agentsView(root, [agentArg, sub, third]);
      const shown = root.querySelector('.agents-page p[role="status"]');
      if (shown && job.message) shown.textContent = job.message;
    });
    return btn;
  };
  // Whose routines (7 Dec: a row of small tabs; they were cards as big as the routines under them). Stop or Start for the
  // one picked is in the row below.
  const cards = h('nav', { class: 'agent-cards agent-picks wide-only', 'aria-label': 'Whose routines' },
    data.agents.map((a) => h('div', { class: `agent-card agent-pick ${agent && a.name === agent.name ? 'picked' : ''}` },
      h('a', { href: `#/agents/${a.name}`, class: 'agent-card-link', 'aria-current': agent && a.name === agent.name ? 'page' : null,
        title: a.shared ? 'Shared with the household' : null },
        h('span', { class: `dot ${a.name}`, 'aria-hidden': 'true' }), h('strong', {}, a.display_name), moodLine(a)))));

  const note = h('p', { class: 'when', role: 'status' });
  const say = (t) => { note.textContent = t; };
  let routines = null;                   // the "When you say" group, made once (it loads itself)

  // One routine (23 Nov: one list; whether it is built in or asked for only changes how it is
  // changed): a switch, its name and when, and a tap opens what can be done with it.
  const opened = new Set();                 // cards left open across a reload
  function routineCard({ key, title, summary, on, toggle, body }) {
    const sw = h('input', { type: 'checkbox', checked: on ? '' : null, 'aria-label': `${title}: on or off` });
    const sum = h('span', { class: 'when routine-sum' }, summary);
    const status = h('span', { class: 'when routine-status' });
    const more = h('div', { class: 'routine-more', hidden: !opened.has(key) }, ...body);
    const head = h('button', { type: 'button', class: 'routine-open', 'aria-expanded': String(opened.has(key)) },
      h('span', { class: 'routine-title' }, h('strong', {}, title), sum),
      h('span', { class: 'routine-chev', 'aria-hidden': 'true' }, '›'));
    const card = h('section', { class: `card routine${on ? '' : ' off'}`, 'aria-label': title },
      h('div', { class: 'routine-head' }, h('label', { class: 'switch' }, sw, h('span', { class: 'switch-track', 'aria-hidden': 'true' })), head, status),
      more);
    head.addEventListener('click', () => {
      const open = more.hidden;
      more.hidden = !open; head.setAttribute('aria-expanded', String(open));
      if (open) opened.add(key); else opened.delete(key);
    });
    const busy = async (fn) => {
      status.textContent = 'Saving…';
      for (const el of card.querySelectorAll('input, select, button')) el.disabled = true;
      const msg = await fn().catch(() => 'Not saved: Logos did not answer.');
      status.textContent = msg || 'Saved';
      for (const el of card.querySelectorAll('input, select, button')) el.disabled = false;
      setTimeout(() => { if (status.textContent === 'Saved') status.textContent = ''; }, 2500);
    };
    sw.addEventListener('change', () => { card.classList.toggle('off', !sw.checked); busy(() => toggle(sw.checked)); });
    return { card, busy, setSummary: (t) => { sum.textContent = t; } };
  }
  const putRoutine = async (key, value) => {
    const r = await api(`/api/v2/agents/${agent.name}/routines`, { method: 'PUT', body: { [key]: value } });
    const d = await r.json().catch(() => ({}));
    return r.ok ? '' : (d.message || 'Not saved.');
  };
  const timeField = (label, value) => h('label', { class: 'routine-field' }, h('span', { class: 'when' }, label),
    h('input', { type: 'time', value, step: '300', onclick: (e) => { try { e.target.showPicker?.(); } catch (err) { /* opens by itself */ } } }));
  const dayField = (value) => h('label', { class: 'routine-field' }, h('span', { class: 'when' }, 'Day'),
    h('select', {}, DAYS.map((d, i) => h('option', { value: String(i), selected: i === value ? '' : null }, d))));
  const val = (f) => f.querySelector('input, select').value;

  // + New routine (22 Nov): say or type what and when; the agent sets it up (it understands "every
  // other Friday at 6" better than a form would), in its chat, and the new one appears below.
  function newRoutine(had) {
    const text = h('textarea', { id: 'nr-text', rows: '3', placeholder: 'e.g. Every Friday at 18:00, remind me to put the bins out' });
    const msg = h('p', { class: 'when', role: 'status' });
    const go = h('button', { type: 'submit', class: 'btn' }, 'Set it up');
    let rec = null;
    const mic = h('button', { type: 'button', class: 'btn quiet nr-mic', 'aria-label': 'Say it instead', title: 'Say it instead', onclick: async () => {
      if (rec) { rec.stop(); return; }
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { msg.textContent = 'This browser cannot record audio.'; return; }
      let stream;
      try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) { msg.textContent = 'The microphone is blocked for this site.'; return; }
      const chunks = []; rec = new MediaRecorder(stream);
      rec.addEventListener('dataavailable', (e) => { if (e.data.size) chunks.push(e.data); });
      rec.addEventListener('stop', async () => {
        stream.getTracks().forEach((t) => t.stop()); rec = null; mic.classList.remove('recording'); mic.textContent = '🎤';
        msg.textContent = 'Turning it into words…';
        const blob = new Blob(chunks, { type: chunks[0]?.type || 'audio/webm' });
        const r = await api(`/api/v2/agents/${agent.name}/voice`, { method: 'POST', raw: blob, headers: { 'Content-Type': blob.type } }).catch(() => null);
        const d = r ? await r.json().catch(() => ({})) : {};
        if (d.text) { text.value = (text.value.trim() ? `${text.value.trim()} ` : '') + d.text; msg.textContent = 'Check it, then set it up.'; }
        else msg.textContent = 'No words were heard. Try again, or type it.';
      });
      rec.start(); mic.classList.add('recording'); mic.textContent = '■'; msg.textContent = 'Listening… tap ■ to stop.';
    } }, '🎤');
    const { layer, close } = dialog({ label: 'New routine', form: true, cls: 'nr-panel', onClose: () => { if (rec) rec.stop(); }, onsubmit: async (e) => {
        e.preventDefault();
        const what = text.value.trim();
        if (!what) { msg.textContent = 'Say or type what it should do, and when.'; return; }
        go.disabled = true; msg.textContent = 'Sending…';
        try {
          const c = await mx.get();
          const { pickRoom } = await import('./chat-mx.js');
          const room = pickRoom(c, agent.matrix_id);
          if (!room) throw new Error('no chat with the agent yet');
          await c.sendMessage(room.roomId, { msgtype: 'm.text', body: `Please set up a routine for me (a scheduled job): ${what}` });
        } catch (err) { msg.textContent = `Not sent: ${err.message}. Connect this device to your chats in Settings › Chats & devices.`; go.disabled = false; return; }
        msg.textContent = `${agent.display_name} is setting it up… This can take a minute or two; its answer is in your chat too.`;
        // Watch for it: the list grows when the job exists (up to five minutes).
        for (let i = 0; i < 60 && layer.isConnected; i++) {
          await new Promise((ok) => setTimeout(ok, 5000));
          const st = await getJSON(`/api/v2/agents/${agent.name}/status`).catch(() => null);
          if (st && (st.jobs || []).filter((j) => !j.managed).length > had) { msg.textContent = 'Set up.'; await load(); setTimeout(close, 900); return; }
        }
        if (layer.isConnected) { msg.textContent = `Nothing new yet: see what ${agent.display_name} said in your chat.`; go.disabled = false; }
      } },
      h('h2', {}, 'New routine'), h('p', {}, `What should ${agent.display_name} do, and when?`),
      h('label', { for: 'nr-text', class: 'sr' }, 'What and when'), h('div', { class: 'nr-row' }, text, mic),
      h('div', { class: 'nr-examples', role: 'group', 'aria-label': 'Examples to start from' },
        ...['Every Friday at 18:00, remind me to put the bins out', 'Every weekday at 8:00, tell me today’s weather and my first event',
          'On the 1st of each month, remind me to read the meters'].map((t) => h('button', { type: 'button', class: 'chip nr-example',
          onclick: () => { text.value = t; text.focus(); } }, t))),
      msg,
      h('div', { class: 'row' }, go, h('button', { type: 'button', class: 'btn quiet', onclick: () => close() }, 'Cancel')));
    focusIfKeyboard(text);
  }

  async function load() {
    if (!agent) return;
    let st, rt;
    try {
      [st, rt] = await Promise.all([getJSON(`/api/v2/agents/${agent.name}/status`), getJSON(`/api/v2/agents/${agent.name}/routines`)]);
    } catch (e) {
      detail.replaceChildren(h('div', { class: 'notice' }, 'Could not load this agent\'s routines just now.'));
      return;
    }
    if (!alive) return;
    const R = rt.routines || {};
    if (!routines) routines = (await import('./routines.js')).whenYouSay(agent);
    const cards = [];
    // A built-in routine: its times in the card; a change is saved at once.
    const builtIn = (key, title, fields, value, summary, cfg) => {
      const c = routineCard({ key, title, summary: summary(), on: cfg.enabled, body: [h('div', { class: 'routine-fields' }, ...fields)],
        toggle: (on) => { cfg.enabled = on; return putRoutine(key, value()); } });
      for (const el of fields.flatMap((f) => [...f.querySelectorAll('input, select')])) {
        el.addEventListener('change', () => { c.setSummary(summary()); c.busy(() => putRoutine(key, value())); });
      }
      cards.push(c.card);
    };
    if (R.briefing) {
      const wd = timeField('Weekdays', R.briefing.weekdays), we = timeField('Weekends', R.briefing.weekends);
      builtIn('briefing', 'Morning briefing', [wd, we], () => ({ enabled: R.briefing.enabled, weekdays: val(wd), weekends: val(we) }),
        // A briefing that would go at the same minute as another agent's is sent a few minutes later: say so.
        () => {
          const runs = (key, el) => (R.briefing.runs && R.briefing.runs[key] && val(el) === R.briefing[key] ? ` (sent ${R.briefing.runs[key]})` : '');
          return `Weekdays ${val(wd)}${runs('weekdays', wd)}, weekends ${val(we)}${runs('weekends', we)}`;
        }, R.briefing);
    }
    if (R.digest) {
      const day = dayField(R.digest.day), t = timeField('Time', R.digest.time);
      builtIn('digest', 'Weekly digest', [day, t], () => ({ enabled: R.digest.enabled, day: Number(val(day)), time: val(t) }),
        () => `${DAYS[Number(val(day))]}s ${val(t)}`, R.digest);
    }
    if (R.changes) {
      const t = timeField('Time', R.changes.time);
      builtIn('changes', 'What changed', [t], () => ({ enabled: R.changes.enabled, time: val(t) }), () => `Daily ${val(t)} in the group chat`, R.changes);
    }
    // One asked for: on/off pauses it; to change it, ask the agent; or delete it.
    const jobs = st.jobs || [];
    const yours = jobs.filter((j) => !j.managed);
    const behind = jobs.filter((j) => j.managed && !ROUTINE_JOBS.has(j.name));
    const jobAction = async (j, action) => {
      const r = await api(`/api/v2/agents/${agent.name}/jobs/${j.id}/${action}`, { method: 'POST' });
      return r.ok ? '' : 'That did not work just now.';
    };
    for (const j of yours) {
      const del = h('button', { type: 'button', class: 'btn quiet small danger-text', onclick: async () => {
        if (!await ask({ title: `Delete "${named(j)}"?`, text: `${agent.display_name} will stop doing it. You can always ask again.`, yes: 'Delete', danger: true })) return;
        const msg = await jobAction(j, 'remove').catch(() => 'That did not work just now.');
        if (msg) say(msg); else load();
      } }, 'Delete');
      const c = routineCard({ key: `job:${j.id}`, title: named(j),
        summary: `${schedule(j.schedule)}${j.active ? (j.next_run ? ` · next ${runTime(j.next_run)}` : '') : ' · paused'}`,
        on: j.active, toggle: async (on) => { const m = await jobAction(j, on ? 'resume' : 'pause'); if (!m) setTimeout(load, 300); return m; },
        body: [h('p', { class: 'when' }, `You asked ${agent.display_name} for this. To change it, ask it, for example "move this to 9am".`),
          h('div', { class: 'row' }, del)] });
      cards.push(c.card);
    }
    // Paused by Settings › Permissions (5 Dec): the job is out of the agent, so it cannot run and find nothing; it
    // comes back by itself when that access does (gateway/permission_table.paused_routines). Nothing to switch here.
    for (const p of rt.paused || []) {
      const title = p.name.charAt(0).toUpperCase() + p.name.slice(1);
      cards.push(h('section', { class: 'card routine off routine-paused', 'aria-label': title },
        h('div', { class: 'routine-head' }, h('span', { class: 'routine-title' }, h('strong', {}, title),
          h('span', { class: 'when routine-sum' }, `Paused: ${agent.display_name} ${p.why}.`),
          h('span', { class: 'when' }, p.waits ? `It stops when ${agent.display_name} next starts.`
            : 'It starts again by itself when that is turned back on in Settings › Permissions.')))));
    }
    const behindRow = (j) => h('div', { class: 'row-item' },
      h('span', { class: 'row-main' }, j.label),
      h('span', { class: 'row-meta' }, schedule(j.schedule), ' · ',
        j.last_run ? h('span', { class: j.last_ok ? 'ok' : 'bad' }, `${j.last_ok ? '✓' : '✕ failed'} ${runTime(j.last_run)}`) : 'not yet run'));

    detail.replaceChildren(...[                  // (a null would print as the word "null")
      h('div', { class: 'routines-top' },
        h('p', { class: 'routines-intro' }, `What ${agent.display_name} does on its own.`),
        // (7 Dec: no Settings here. An agent's settings are a view of the agent, in the pill at the top right.)
        h('div', { class: 'row' }, powerButton(agent))),
      st.jobs == null ? h('div', { class: 'notice' }, `${agent.display_name} did not answer, so the ones you asked for could not be listed.`) : null,
      // The two kinds, each with its own heading and its own New: side by side on a computer.
      h('section', { class: 'ro-col ro-col-time', 'aria-label': 'At a time' },
        h('div', { class: 'ro-col-head' },
          h('div', { class: 'ro-at-a-time' }, h('h2', { class: 'st-h' }, 'At a time'),
            h('p', { class: 'when st-hnote ro-by ro-by-agent' }, `Started by the clock. Done by ${agent.display_name}.`)),
          h('button', { type: 'button', class: 'btn routine-new', onclick: () => newRoutine(yours.length) }, '+ New routine')),
        cards.length ? h('div', { class: 'routine-cards' }, ...cards)
          : none(`Nothing yet. Use + New routine, or ask ${agent.display_name} to remind you of something.`),
        note,
        h('details', { class: 'routines-fold' }, h('summary', {}, `Agent managed routines (${behind.length})`),
          h('p', { class: 'when' }, 'How the agent keeps itself going. Nothing to set here.'),
          h('div', { class: 'rows' }, ...behind.map(behindRow)))),
      h('section', { class: 'ro-col ro-col-say', 'aria-label': 'When you say' },
        h('a', { class: 'btn ro-col-add', href: `#/agents/${agent.name}/routines/new`, 'aria-label': 'New routine that starts when you say something' }, '+ New routine'),
        routines),
    ].filter(Boolean));
    reveal(detail);
  }

  root.replaceChildren(h('div', { class: 'page agents-page routines-page' }, agent ? agentBar(agent, 'about', data.agents) : null,
    // Inside an agent the agent bar names it and the view (UI review, 28 Nov): the title is for screen readers.
    h('h1', { class: `agents-title${agent ? ' visually-hidden' : ''}` }, agent ? `${agent.display_name}: routines` : 'Routines'),
    data.agents.length ? cards : none('No agents are set up yet.'), detail));
  detail.replaceChildren(loading('cards', 3));
  await load();
  return () => { alive = false; };
}
