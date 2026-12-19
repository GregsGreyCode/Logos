// Homelab widgets on Home (F42; design: https://claude.ai/artifact/DJ7eLVTkisqY2p7rWggQKs). The server
// (gateway/widgets.py) says which kinds there are and fetches their numbers; this draws them, in the
// same five states for every kind, and asks for their setup. A new kind needs only its DRAW entry.
// Every kind comes Compact or Full (24 Nov), each person's choice: DRAW[id](data, expand, compact), where Compact
// keeps what the widget is for and leaves out the rest (said beside each one).
import { swr, forget } from './cache.js';
import { h, api, getJSON, when, formSheet, icon, ICONS } from './util.js';
import { agentColour } from './appearance.js';
import { queueRows } from './model-queue.js';
import { routinesButtons } from './routines-widget.js';

const SECOND = 1000;

// ── drawing each kind ────────────────────────────────────────────────────────────────────────

const ago = (ts) => {
  const m = Math.max(0, Math.round((Date.now() / 1000 - ts) / 60));
  return m < 60 ? `${m} min` : m < 48 * 60 ? `${Math.round(m / 60)} h` : `${Math.round(m / 1440)} days`;
};
const ms = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${n} ms`);
const level = (pct) => (pct === null || pct === undefined ? '' : pct >= 95 ? 'bad' : pct >= 85 ? 'warn' : 'fine');
const uptime = (s) => (s >= 2 * 86400 ? `up ${Math.floor(s / 86400)} days` : s >= 3600 ? `up ${Math.floor(s / 3600)} h` : s ? 'just started' : '');

// Compact: six at most, with their times (30 Nov: same row, same space), and "All 26" to open the rest. Full: every service,
// nothing cut off (30 Nov). Sorted the person's way (problems first, fastest, slowest, A to Z),
// remembered on this device; a service that is down always comes first, so compact never hides one.
const SERVICE_SORTS = { problems: 'Problems first', fast: 'Fastest', slow: 'Slowest', name: 'A to Z' };
const serviceSort = () => { try { const v = localStorage.getItem('logos.services.sort'); return SERVICE_SORTS[v] ? v : 'problems'; } catch { return 'problems'; } };
function sortServices(items, how) {
  const down = items.filter((i) => !i.up), up = items.filter((i) => i.up);
  const speed = (i) => (typeof i.ms === 'number' ? i.ms : Infinity);
  if (how === 'fast') up.sort((a, b) => speed(a) - speed(b));
  else if (how === 'slow') up.sort((a, b) => speed(b) - speed(a));
  else if (how === 'name') up.sort((a, b) => String(a.name).localeCompare(String(b.name)));
  return [...down, ...up];                                   // 'problems': as the server sent them
}
function services(d, expand, compact, redraw) {
  const SHOWN = 6;
  const how = serviceSort();
  const items = sortServices(d.items || [], how);
  const pick = h('select', { class: 'w-sort small', 'aria-label': 'Sort services' },
    ...Object.entries(SERVICE_SORTS).map(([k, label]) => h('option', { value: k, ...(k === how ? { selected: '' } : {}) }, label)));
  pick.addEventListener('change', () => { try { localStorage.setItem('logos.services.sort', pick.value); } catch { /* private mode */ }
    if (typeof redraw === 'function') redraw(); });
  const row = (i) => h('a', { class: `w-row${i.up ? (i.slow ? ' slow' : '') : ' down'}`, href: i.url, target: '_blank', rel: 'noopener' },
    h('span', { class: 'w-dot', 'aria-hidden': 'true' }),
    h('span', { class: 'w-name' }, i.name),
    h('span', { class: 'w-meta', ...(i.up && typeof i.last_ms === 'number'
      ? { title: `Average over the last 30 minutes (${i.samples || 1} checks). Latest: ${ms(i.last_ms)}` } : {}) },
      !i.up ? `${i.detail || 'down'}${i.since ? ` · ${ago(i.since)}` : ''}`
      : i.slow ? `slow · ${ms(i.ms)}` : ms(i.ms)));
  const down = items.filter((i) => !i.up).length;
  const sum = `${down ? `${down} of ${items.length} down` : `All ${items.length} up`}${compact ? '' : ' · times: 30-min average'} · `;
  if (!compact || items.length <= SHOWN) {
    return [h('div', { class: 'w-rows' }, ...items.map(row)), h('p', { class: 'when' }, sum, pick)];
  }
  const list = h('div', { class: 'w-rows' }, ...items.slice(0, SHOWN).map(row));
  const more = h('button', { type: 'button', class: 'linkish small' }, `All ${items.length}`);
  more.addEventListener('click', () => { list.replaceChildren(...items.map(row)); more.remove(); expand(); });
  return [list, h('p', { class: 'when' }, `${SHOWN} of ${items.length} · `, more, ' · ', pick)];
}

// Compact: one line a server, its three readings as numbers, no bars.
function servers(d, expand, compact) {
  const pct = (v) => (v === null || v === undefined ? '–' : `${Math.round(v)}%`);
  if (compact) {
    return [h('div', { class: 'w-rows' }, ...(d.items || []).map((n) => h('div', { class: `w-row${!n.online || (n.disk || 0) >= 95 || (n.mem || 0) >= 97 ? ' down' : ''}` },
      h('span', { class: 'w-dot', 'aria-hidden': 'true' }), h('span', { class: 'w-name' }, n.name),
      h('span', { class: 'w-meta' }, n.online ? `CPU ${pct(n.cpu)} · Mem ${pct(n.mem)} · Disk ${pct(n.disk)}` : 'offline'))))];
  }
  // words: [the number, its smaller unit], e.g. ['41', ' of 64 GB'] (the design's Memory reading).
  const bar = (label, pct, words) => h('div', { class: `w-meter ${level(pct)}` },
    h('span', { class: 'when' }, label),
    h('span', { class: 'w-num' }, ...(words ? [words[0], h('small', {}, words[1])] : [pct === null || pct === undefined ? '–' : `${pct}%`])),
    h('div', { class: 'w-bar', role: 'img', 'aria-label': `${label} ${pct ?? '–'}%` }, h('span', { style: `width:${Math.min(100, pct || 0)}%` })));
  return (d.items || []).map((n) => (n.online
    ? h('div', { class: `w-card${(n.disk || 0) >= 95 || (n.mem || 0) >= 97 ? ' alert' : ''}` },
      h('div', { class: 'w-head' }, h('strong', {}, n.name), h('span', { class: 'when' }, uptime(n.uptime))),
      h('div', { class: 'w-meters' },
        bar('CPU', n.cpu),
        bar('Memory', n.mem, n.mem_total_gb ? [`${Math.round(n.mem_gb)}`, ` of ${n.mem_total_gb} GB`] : null),
        bar('Disk', n.disk)))
    : h('div', { class: 'w-card off alert' }, h('div', { class: 'w-head' }, h('strong', {}, n.name), h('span', { class: 'when bad' }, 'offline')))));
}

// Compact: a row each, running or stopped, without CPU and memory.
function proxmox(d, expand, compact) {
  if (compact) {
    return [h('div', { class: 'w-rows' }, ...(d.items || []).map((g) => h('div', { class: `w-row${g.running ? '' : ' idle'}` },
      h('span', { class: `w-dot${g.running ? '' : ' idle'}`, 'aria-hidden': 'true' }), h('span', { class: 'w-name' }, `${g.id} ${g.name}`),
      h('span', { class: 'w-meta' }, g.running ? 'running' : 'stopped'))))];
  }
  return [h('div', { class: 'w-grid2' }, ...(d.items || []).map((g) => h('div', { class: `w-card w-guest${g.running ? '' : ' off'}` },
    h('div', { class: 'w-head' }, h('strong', {}, `${g.id} ${g.name}`), h('span', { class: `w-dot${g.running ? '' : ' idle'}`, 'aria-label': g.running ? 'running' : 'stopped' })),
    h('span', { class: 'when' }, g.running ? `CPU ${g.cpu}% · ${g.mem_gb} GB` : `stopped${g.kind === 'container' ? ' · container' : ''}`))))];
}

// Compact: each backup and whether it is fine; when it ran only for one that is not. A tap opens Settings › Backups.
function backups(d, expand, compact) {
  return [h('div', { class: 'w-rows' }, ...(d.items || []).map((b) => h('a', { class: `w-row${b.ok ? '' : ' down'}`, href: '#/settings/backups' },
    h('span', { class: 'w-dot', 'aria-hidden': 'true' }), h('span', { class: 'w-name' }, b.name),
    compact && b.ok ? h('span', { class: 'w-meta' }, 'fine')
      : h('span', { class: 'w-meta' }, `${b.ran ? when(b.ran) : ''}${b.detail ? `${b.ran ? ' · ' : ''}${b.detail}` : ''}`))))];
}

// Compact: the ring and the share blocked; not the counts or the top blocked.
function adblock(d, expand, compact) {
  const r = 15, c = 2 * Math.PI * r, part = (c * (d.percent || 0)) / 100;
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 36 36'); svg.setAttribute('class', 'w-ring'); svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', `${d.percent}% blocked`);
  for (const [cls, dash] of [['w-ring-bg', ''], ['w-ring-fg', `${part} ${c}`]]) {
    const circle = document.createElementNS(ns, 'circle');
    for (const [k, v] of Object.entries({ cx: 18, cy: 18, r, class: cls, transform: 'rotate(-90 18 18)' })) circle.setAttribute(k, v);
    if (dash) circle.setAttribute('stroke-dasharray', dash);
    svg.append(circle);
  }
  return [h('div', { class: 'w-card w-adblock-card' }, svg, h('div', { class: 'w-adblock-words' },
    h('span', { class: 'w-num' }, `${d.percent}%`),
    h('span', { class: 'when' }, compact ? 'blocked today' : `${(d.blocked || 0).toLocaleString()} of ${(d.total || 0).toLocaleString()} blocked today`),
    !compact && (d.top || []).length ? h('span', { class: 'when' }, `Top: ${d.top.join(', ')}`) : ''))];
}

const hm = (s) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}` : `${Math.floor(s / 60)} min`);
// Compact: what is playing and where, without the poster, the bar and the times.
function playing(d, expand, compact) {
  if (!(d.items || []).length) return [h('p', { class: 'when' }, 'Nothing is playing.')];
  if (compact) {
    return [h('div', { class: 'w-rows' }, ...(d.items || []).map((p) => h('div', { class: `w-row${p.paused ? ' idle' : ''}` },
      h('span', { class: 'w-name' }, p.title), h('span', { class: 'w-meta' }, `${p.where || p.who || ''}${p.paused ? ' · paused' : ''}`))))];
  }
  return (d.items || []).map((p) => h('div', { class: `w-card w-play${p.paused ? ' paused' : ''}` },
    h('span', { class: 'w-poster', 'aria-hidden': 'true' }),
    h('div', { class: 'w-play-words' }, h('strong', {}, p.title),
      h('span', { class: 'when' }, [p.where, p.who].filter(Boolean).join(' · ') + (p.paused ? ' · paused' : '')),
      p.percent !== null && p.percent !== undefined ? h('div', { class: 'w-bar' }, h('span', { style: `width:${p.percent}%` })) : '',
      p.length ? h('span', { class: 'when' }, `${hm(p.position)} of ${hm(p.length)}`) : '')));
}

// Sonarr's "01:04:30" (or "1.02:00:00" for a day and more) as "1 h 04", "4 min", "1 day".
function left(t) {
  const m = String(t || '').match(/^(?:(\d+)\.)?(\d+):(\d+):(\d+)$/);
  if (!m) return '';
  const [d, hh, mm] = [+(m[1] || 0), +m[2], +m[3]];
  return d ? `${d} day${d === 1 ? '' : 's'}` : hh ? `${hh} h ${String(mm).padStart(2, '0')}` : `${Math.max(1, mm)} min`;
}

// Compact: the first three, with how far along, no bars and not what is coming this week.
function downloads(d, expand, compact) {
  const items = d.items || [];
  return [h('div', { class: `w-card${items.some((i) => i.stalled) ? ' alert' : ''}` }, ...(items.length ? items.slice(0, compact ? 3 : 6).map((i) => h('div', { class: `w-dl${i.stalled ? ' stalled' : ''}` },
    h('div', { class: 'w-head' }, h('span', { class: 'w-name' }, i.title),
      h('span', { class: 'w-meta' }, i.stalled ? 'stalled' : i.waiting ? 'waiting' : `${i.percent}%${left(i.left) ? ` · ${left(i.left)} left` : ''}`)),
    i.stalled || compact ? '' : h('div', { class: 'w-bar' }, h('span', { style: `width:${i.percent}%` }))))
    : [h('p', { class: 'when' }, 'Nothing downloading.')])),
  compact && items.length > 3 ? h('p', { class: 'when' }, `and ${items.length - 3} more`) : '',
  d.upcoming && !compact ? h('p', { class: 'when' }, `Next up this week: ${d.upcoming} episode${d.upcoming === 1 ? '' : 's'}.`) : ''];
}

// Compact: the names as a row of links, without the tiles.
function bookmarks(d, expand, compact) {
  const initials = (n) => n.split(/\s+/).filter(Boolean).map((x) => x[0]).join('').slice(0, 2) || '·';
  if (compact) return [h('div', { class: 'w-marks compact' }, ...(d.items || []).map((b) => h('a', { class: 'chip w-mark-chip', href: b.url, target: '_blank', rel: 'noopener' }, b.name)))];
  return [h('div', { class: 'w-marks' }, ...(d.items || []).map((b) => h('a', { class: 'w-mark', href: b.url, target: '_blank', rel: 'noopener' },
    h('span', { class: 'w-mark-tile', 'aria-hidden': 'true' }, initials(b.name)), h('span', { class: 'w-mark-name' }, b.name))))];
}

const figure = (label, value, unit, sub) => h('div', { class: 'w-card w-fig' }, h('span', { class: 'when' }, label),
  h('span', { class: 'w-num' }, value ?? '–', unit && value !== null && value !== undefined ? h('small', {}, ` ${unit}`) : ''),
  sub ? h('span', { class: 'when' }, sub) : '');

// Compact: using now and today, without the cost; the UPS only when it is on battery.
function energy(d, expand, compact) {
  const out = [h('div', { class: 'w-grid2' },
    figure('Using now', d.power_w, 'W'),
    figure('Today', d.energy_kwh, 'kWh', !compact && d.cost !== null && d.cost !== undefined ? `about £${d.cost.toFixed(2)}` : ''))];
  if (d.ups && (!compact || d.ups.on_battery)) {
    const b = d.ups.battery;
    out.push(h('div', { class: `w-card w-ups${d.ups.on_battery ? ' alert' : ''}` },
      h('div', { class: 'w-head' }, h('strong', {}, 'UPS'), h('span', { class: `w-pill${d.ups.on_battery ? ' bad' : ''}` }, d.ups.on_battery ? 'On battery' : 'On mains')),
      b !== null && b !== undefined ? h('div', { class: `w-bar ${level(100 - b)}` }, h('span', { style: `width:${b}%` })) : '',
      h('span', { class: 'when' }, [b !== null && b !== undefined ? `Battery ${Math.round(b)}%` : '', d.ups.minutes !== null && d.ups.minutes !== undefined ? `about ${d.ups.minutes} min on battery` : '']
        .filter(Boolean).join(' · '))));
  }
  return out;
}

// Compact: down and up only.
function network(d, expand, compact) {
  if (compact) return [h('div', { class: 'w-grid2' }, figure('Down', d.down, 'Mbit/s'), figure('Up', d.up, 'Mbit/s'))];
  return [h('div', { class: 'w-grid3' }, figure('Down', d.down, 'Mbit/s'), figure('Up', d.up, 'Mbit/s'), figure('Ping', d.ping, 'ms')),
    d.tested ? h('p', { class: 'when' }, `Tested ${String(d.tested).slice(11, 16) || d.tested}`) : ''];
}

// Compact: the first two snapshots, without the note.
function cameras(d, expand, compact) {
  const t = Math.floor(Date.now() / 60000);           // a new picture each minute, not on every redraw
  return [h('div', { class: 'w-grid2' }, ...(d.items || []).slice(0, compact ? 2 : undefined).map((c) => {
    const words = `${c.name.replace(/_/g, ' ')} · ${c.label && c.at ? `${c.label} ${when(c.at)}` : 'quiet'}`;
    return h('a', { class: 'w-cam', href: '#/home', 'aria-label': words, onclick: (e) => e.preventDefault() },
      h('img', { src: `/api/v2/widgets/cameras/snapshot/${encodeURIComponent(c.name)}?t=${t}`, alt: '', loading: 'lazy' }),
      h('span', { class: 'w-cam-label' }, words));
  }))];
}

// Compact: each agent and how many messages today, without when the last went. Each agent is a link to
// its chat (27 Nov), the same place the Agents screen opens; while arranging Home, links in a widget do nothing.
function agentsToday(d, expand, compact) {
  const rows = d.items || [];
  if (!rows.length) return [h('p', { class: 'when' }, 'No agents yet.')];
  const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  const words = (r) => (!r.ready ? 'Not running'
    : compact ? (r.messages ? `${r.messages} today` : 'quiet')
    : r.messages ? `${r.messages} message${r.messages === 1 ? '' : 's'} today · last ${hhmm(r.last)}`
      : r.last ? `Quiet today · last ${when(r.last)}` : 'Quiet today');
  return [h('div', { class: `w-card w-agents${compact ? ' compact' : ''}` }, ...rows.map((r) => {
    const colour = agentColour(r.agent);
    return h('a', { class: `w-agent${r.ready ? '' : ' idle'}`, href: `#/chat/${encodeURIComponent(r.agent)}`, title: `Open ${r.name}'s chat`,
      'aria-label': `${r.name}: ${words(r)}. Open the chat` },
      h('span', { class: 'w-mark', style: colour ? `background:color-mix(in srgb, ${colour} 22%, transparent);color:${colour}` : '', 'aria-hidden': 'true' },
        (r.name || '?').trim().charAt(0).toUpperCase()),
      h('div', { class: 'w-agent-words' }, h('strong', {}, r.name), h('span', { class: 'when' }, words(r))));
  }))];   // (no "Counts only: never what was said" under it: 29 Nov)
}

// The Las Vegas sign (23 Nov): text scrolling across the top of Home on a wide screen. The items run twice
// end to end and the track slides left by exactly one run, so it loops with no jump; pausing when pointed at.
export const BAND = new Set(['marquee']);          // widgets that live in the title band of Home, not on the board
const SIGN_SPEED = { slow: 8, medium: 13, fast: 22 };   // characters per second
function marquee(d) {
  const items = (d.items || []).map((i) => i.text).filter(Boolean);
  if (!items.length) return [h('span', { class: 'when' }, 'Nothing to show yet.')];
  const run = () => h('span', { class: 'mq-run' }, ...items.flatMap((t) => [h('span', { class: 'mq-item' }, t), h('span', { class: 'mq-sep', 'aria-hidden': 'true' }, '◆')]));
  const seconds = Math.max(18, Math.round(items.join(' ◆ ').length / (SIGN_SPEED[d.speed] || SIGN_SPEED.medium)));
  return [h('div', { class: 'mq', role: 'marquee', 'aria-label': `Scrolling text: ${items.slice(0, 4).join('; ')}`, style: `--mq-time:${seconds}s` },
    h('div', { class: 'mq-track' }, run(), run()))];
}

// Timers (2 Dec; gateway/timers_api.py): the household's timers, set at the speaker ("set a pasta timer for 8 minutes"),
// in a chat or here. Each with its name, a big countdown, pause or resume, +1 min and cancel; a ringing one flashes, with
// Stop. Quick ones to start (1, 3, 5, 10, 15 min) and Custom. The countdown runs here, each second, from the end time the
// server gave (no asking each second); it asks again every few seconds while a timer runs, every half minute when none
// does, only while it is on screen. Its own small loop, so Home needs nothing for it.
const TIMERS_URL = '/api/v2/timers';
const ROUTINE_RAN = 'logos:routine-ran';        // sent by whatever runs a routine (routines-widget.js, routines.js)
const QUICK = [1, 3, 5, 10, 15];
const clockOf = (s) => {
  s = Math.max(0, Math.ceil(s));
  const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  return hh ? `${hh}:${String(mm).padStart(2, '0')}:${String(ss).padStart(2, '0')}` : `${mm}:${String(ss).padStart(2, '0')}`;
};
const lengthOf = (s) => (s >= 3600 ? `${Math.floor(s / 3600)} h${s % 3600 >= 60 ? ` ${Math.round((s % 3600) / 60)} min` : ''}`
  : s >= 60 ? `${Math.round(s / 60)} min` : `${s} s`);
function timers(d, expand, compact) {
  const root = h('div', { class: `w-timers${compact ? ' compact' : ''}` });
  let data = d, skew = typeof d.now === 'number' ? d.now - Date.now() / 1000 : 0, custom = false;
  const leftOf = (t) => (t.state === 'running' ? t.end - (Date.now() / 1000 + skew) : t.left);
  // Taps go to the server one after another, none dropped (4 Dec: a second tap while the first was on its way was lost).
  // `changed` counts the changes made here: a look that set off before one of them answers with the old list, and is
  // not drawn (it put a cancelled timer back for a few seconds).
  let queue = Promise.resolve(), changed = 0, form = null;
  const send = (path, body) => {
    changed += 1;
    queue = queue.then(async () => {
      try {
        const r = await api(path, { method: 'POST', body: body || {} });
        const got = await r.json().catch(() => null);
        if (got && Array.isArray(got.timers)) take(got);
        forget(`/api/v2/widgets/timers`);
      } catch (e) { /* the next look puts it right */ }
      changed += 1;
    });
    return queue;
  };
  const take = (got) => { data = got; if (typeof got.now === 'number') skew = got.now - Date.now() / 1000; draw(); };
  const row = (t) => {
    const ringing = t.state === 'ringing', paused = t.state === 'paused';
    const said = t.label || (t.kind === 'alarm' ? 'Alarm' : `${lengthOf(t.duration)} timer`);
    const name = said.charAt(0).toUpperCase() + said.slice(1);
    const op = (o, label, cls = 'btn quiet small', body) => h('button', { type: 'button', class: cls, 'aria-label': `${label}: ${name}`,
      onclick: () => send(`${TIMERS_URL}/${encodeURIComponent(t.id)}/${o}`, body) }, label);
    return h('div', { class: `w-timer${ringing ? ' ringing' : ''}${paused ? ' paused' : ''}`, 'data-id': t.id },
      h('div', { class: 'w-timer-head' }, h('span', { class: 'w-name' }, name),
        h('span', { class: 'when' }, ringing ? 'Time’s up' : paused ? 'Paused' : t.kind === 'alarm'
          ? new Date(t.end * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : `of ${lengthOf(t.duration)}`)),
      h('div', { class: 'w-timer-row' },
        h('span', { class: 'w-timer-clock', role: 'timer', 'aria-live': 'off' }, ringing ? '0:00' : clockOf(leftOf(t))),
        h('span', { class: 'w-timer-ops' }, ...(ringing
          ? [op('stop', 'Stop', 'btn small danger w-timer-stop'), op('add', '+1 min', 'btn quiet small', { seconds: 60 })]
          : [op(paused ? 'resume' : 'pause', paused ? 'Resume' : 'Pause'), op('add', '+1 min', 'btn quiet small', { seconds: 60 }),
            op('cancel', '✕', 'btn quiet small w-timer-cancel')]))));
  };
  const quick = () => {
    const box = h('div', { class: 'w-timer-quick', role: 'group', 'aria-label': 'Start a timer' },
      h('span', { class: 'when' }, '+ Timer'),
      ...QUICK.map((m) => h('button', { type: 'button', class: 'chip w-timer-add', 'aria-label': `Start a ${m}-minute timer`,
        onclick: () => send(TIMERS_URL, { seconds: m * 60 }) }, `${m} min`)),
      h('button', { type: 'button', class: 'chip w-timer-add', 'aria-expanded': String(custom), onclick: () => { custom = !custom; draw(); } }, 'Custom'));
    // 7 Dec review: the open form is kept across draws (a tap or a refresh lost what was typed).
    if (!custom) { form = null; return [box]; }
    if (form) return [box, form];
    const len = h('input', { type: 'text', class: 'w-timer-len', placeholder: '7 min, 1 h 30', 'aria-label': 'How long', autocomplete: 'off' });
    const lab = h('input', { type: 'text', class: 'w-timer-label', placeholder: 'Name (optional)', 'aria-label': 'Name', maxlength: 40, autocomplete: 'off' });
    const msg = h('span', { class: 'when', role: 'status' });
    form = h('form', { class: 'w-timer-custom', onsubmit: async (e) => {
      e.preventDefault();
      const words = len.value.trim();
      if (!words) { len.focus(); return; }
      const body = /^\d+(\.\d+)?$/.test(words) ? { seconds: Math.round(parseFloat(words) * 60) } : { duration: words };
      changed += 1;
      const r = await api(TIMERS_URL, { method: 'POST', body: { ...body, label: lab.value.trim() } }).catch(() => null);
      const got = r ? await r.json().catch(() => null) : null;
      changed += 1;
      if (!r || !r.ok) { msg.textContent = (got && got.message) || 'That length was not understood: try "7 min".'; return; }
      custom = false; take(got);
    } }, len, lab, h('button', { type: 'submit', class: 'btn small' }, 'Start'), msg);
    setTimeout(() => len.focus(), 0);
    return [box, form];
  };
  function draw() {
    const list = (data && data.timers) || [];
    root.classList.toggle('has-ringing', list.some((t) => t.state === 'ringing'));
    const parts = [...(list.length ? [h('div', { class: 'w-timer-list' }, ...list.map(row))] : [h('p', { class: 'when w-timer-none' }, 'No timers')]),
      ...quick()];
    // A form already on the page stays in it, so its field keeps the focus (and the phone its keyboard).
    if (form && form.parentNode === root) {
      for (const c of [...root.children]) if (c !== form) c.remove();
      parts.filter((p) => p !== form).forEach((p) => root.insertBefore(p, form));
    } else root.replaceChildren(...parts);
  }
  // Each second: the numbers only (the buttons stay put, so a tap is never lost).
  const tick = () => {
    for (const t of (data && data.timers) || []) {
      if (t.state !== 'running') continue;
      const el = root.querySelector(`.w-timer[data-id="${CSS.escape(t.id)}"] .w-timer-clock`);
      if (el) el.textContent = clockOf(leftOf(t));
    }
  };
  let last = Date.now();
  const look = async () => {
    last = Date.now();
    const was = changed;
    try { const got = await getJSON(TIMERS_URL); if (got && Array.isArray(got.timers) && was === changed) take(got); } catch (e) { /* next time */ }
  };
  // 19 Dec: a routine run from Home or the Routines page may have set a timer: looked for at once, and once more a
  // moment later (a step can take a second), not at the next half minute.
  const ran = () => { if (!root.isConnected) return; look(); setTimeout(() => { if (root.isConnected) look(); }, 2000); };
  window.addEventListener(ROUTINE_RAN, ran);
  const every = setInterval(() => {
    if (!root.isConnected) { clearInterval(every); window.removeEventListener(ROUTINE_RAN, ran); return; }
    if (document.visibilityState !== 'visible') return;
    tick();
    const list = (data && data.timers) || [];
    const due = list.some((t) => t.state === 'running' && leftOf(t) <= 0.5);
    const gap = list.some((t) => t.state === 'ringing' || t.state === 'running') ? 5000 : 30000;
    if ((due && Date.now() - last >= 1500) || Date.now() - last >= gap) look();
  }, SECOND);
  draw();
  return [root];
}

// Music (8 Dec; gateway/spotify_api.py music_now, docs/music.md): what a Spotify account of your household plays now and
// where, with previous, play or pause and next: the same music as "pause" and "next" at the speaker. Whose it is, only
// when more than one account is connected. Compact: one line and play or pause. A tap is answered with what plays now.
function music(d, expand, compact, redraw, touch = () => {}) {
  const root = h('div', { class: `w-music-in${compact ? ' compact' : ''}` });
  let data = d, busy = false, said = '';
  const send = async (action) => {
    if (busy) return;
    busy = true; said = ''; touch(); draw();
    const r = await api('/api/v2/spotify/control', { method: 'POST', body: { action } }).catch(() => null);
    const got = r ? await r.json().catch(() => null) : null;
    busy = false; touch();
    if (r && r.ok && got) data = got;
    else if (got && got.error === 'nothing') data = { ...data, now: null };
    else said = (got && got.message) || 'Logos did not answer.';
    forget('/api/v2/widgets/music');
    draw();
  };
  const op = (action, label, shape, cls = '') => h('button', { type: 'button', class: `btn quiet small w-music-op${cls}`, 'aria-label': label, title: label,
    disabled: busy, onclick: () => send(action) }, icon(ICONS[shape]));
  function draw() {
    const n = data && data.now;
    const note = said ? h('p', { class: 'when w-music-said', role: 'status' }, said) : '';
    if (!data || !data.configured || !data.anyone) {
      root.replaceChildren(h('div', { class: 'w-card' }, h('p', {}, data && data.configured ? 'Nobody here has connected Spotify yet.' : 'Spotify is not set up here yet.'),
        h('p', { class: 'when' }, h('a', { href: '#/settings/spotify' }, data && data.configured ? 'Connect yours in Settings › Spotify' : 'Settings › Spotify'))));
      return;
    }
    if (!n) {
      root.replaceChildren(h('div', { class: 'w-card' }, h('p', { class: 'w-music-none' }, 'Nothing is playing.'),
        compact ? '' : h('p', { class: 'when' }, 'Only music from a Spotify account connected here is seen.')), note);
      return;
    }
    const toggle = n.playing ? op('pause', 'Pause the music', 'pause', ' w-music-toggle') : op('resume', 'Play the music', 'play', ' w-music-toggle');
    const title = n.title || 'Something on Spotify';
    if (compact) {
      root.replaceChildren(h('div', { class: `w-card w-music-card${n.playing ? '' : ' paused'}` },
        h('div', { class: 'w-music-words' }, h('strong', {}, title), h('span', { class: 'when' }, [n.by, n.playing ? '' : 'paused'].filter(Boolean).join(' · ') || n.device)), toggle), note);
      return;
    }
    const where = [n.device ? `on ${n.device}` : '', n.whose ? `${n.whose}’s Spotify` : '', n.playing ? '' : 'paused'].filter(Boolean).join(' · ');
    root.replaceChildren(h('div', { class: `w-card w-music-card${n.playing ? '' : ' paused'}` },
      h('div', { class: 'w-music-words' }, h('strong', {}, title), n.by ? h('span', {}, n.by) : '', where ? h('span', { class: 'when' }, where) : ''),
      h('div', { class: 'w-music-ops', role: 'group', 'aria-label': 'Music' }, op('previous', 'Previous song', 'previous'), toggle, op('next', 'Next song', 'next'))), note);
  }
  draw();
  return [root];
}

// Model queue (8 Dec; model-queue.js): what has the model now, who waits, and (full) what held it lately.
function queue(d, expand, compact) {
  const root = h('div', { class: `mdq w-queue${compact ? ' compact' : ''}` });
  const show = (data) => { root.replaceChildren(...queueRows(data, { compact, lately: 4, took: compact ? null : (out) => { forget('/api/v2/widgets/queue'); show(out); } })); };
  show(d);
  return [root];
}

const routines = (d, expand, compact) => routinesButtons(d, compact);   // routines-widget.js

const DRAW = { timers, music, routines, queue, marquee, agents: agentsToday, services, servers, proxmox, backups, adblock, playing, downloads, bookmarks, energy, network, cameras };

// ── one widget on Home ───────────────────────────────────────────────────────────────────────

const SELF_TIMED = new Set(['timers', 'queue']);
// kind: from GET /api/v2/widgets. setUp: opens the setup sheet (null when this person cannot).
export function widget(kind, { onChange, compact = () => false } = {}) {
  const summary = h('span', { class: 'when w-summary' });
  const body = h('div', { class: 'w-body' }, h('div', { class: 'w-skeleton', 'aria-hidden': 'true' }, h('span'), h('span'), h('span')));
  const el = h('section', { class: `home-widget-kind w-${kind.id}`, 'aria-label': kind.name },
    h('div', { class: 'w-top' }, h('h2', { class: 'label' }, kind.name), summary), body);
  const url = `/api/v2/widgets/${kind.id}`;

  function setupCard() {
    summary.textContent = '';
    el.classList.remove('needs', 'stale');
    if (BAND.has(kind.id) && !kind.can_set_up) { body.replaceChildren(); return; }       // nothing for anyone who cannot set it up
    body.replaceChildren(h('div', { class: 'w-card setup' },
      h('p', {}, kind.about || `${kind.name} is not set up yet.`),
      kind.can_set_up ? h('button', { type: 'button', class: 'btn quiet w-own-setup', onclick: () => setupSheet(kind, () => { forget(url); show(); onChange?.(); }) }, 'Set it up')
        : h('p', { class: 'when' }, 'Whoever manages Logos can set it up.')));
  }

  let last = null, lastSig = '';
  function draw(d) {
    last = d;
    // Routines: asked every 30 s, drawn again only when what it says changed (so the focus and a spoken alert are left alone).
    if (kind.id === 'routines' && d) {
      const sig = JSON.stringify({ ...d, at: 0 });
      if (sig === lastSig && body.querySelector('.w-routines-in')) return;
      lastSig = sig;
    }
    const focused = kind.id === 'routines' && document.activeElement && body.contains(document.activeElement) ? document.activeElement.dataset.focus : '';
    if (body.querySelector('.w-timer-custom, .w-routines-choose')) return;   // 7 Dec review: not while a timer is being typed in
    if (!d || d.state === 'setup') { setupCard(); return; }
    el.classList.toggle('needs', d.state === 'needs');
    el.classList.toggle('stale', !!d.stale || d.state === 'unreachable');
    if (d.state === 'unreachable') {
      summary.textContent = '';
      body.replaceChildren(h('div', { class: 'w-card' }, h('p', {}, d.error || 'It could not be asked just now.'),
        h('p', { class: 'when' }, 'Trying again in a minute.'),
        kind.can_set_up ? h('button', { type: 'button', class: 'linkish small w-own-setup', onclick: () => setupSheet(kind, () => { forget(url); show(); }) }, 'Check its setup') : ''));
      return;
    }
    summary.textContent = d.stale ? `as of ${when(d.at)}` : d.summary || '';
    const drawn = (DRAW[kind.id] || (() => []))(d, () => {}, !!compact(), () => draw(d), () => { touched = Date.now(); });
    body.replaceChildren(...drawn,
      d.stale ? h('p', { class: 'when w-stale' }, `${d.error} · trying again`) : '');
    if (focused) [...body.querySelectorAll('[data-focus]')].find((e) => e.dataset.focus === focused)?.focus();
  }

  // The last copy at once, then fresh numbers (kept as long as the kind refreshes).
  // An answer to a look that set off before the person's last press on one of the widget's buttons (or before that press was answered)
  // is the old state: it is not drawn over the new one (Music named the song it had just skipped, 17 Dec). The next look puts it right.
  let touched = 0;
  const show = () => { const began = Date.now(); return swr(url, (kind.refresh || 60) * SECOND, (d, stale) => { if (touched >= began) return; draw(d, stale); }, { state: 'unreachable' }); };
  if (!kind.set_up) setupCard();
  // A widget that changes faster than Home's own minute (the song playing, a film's place) asks again by itself, as
  // often as its kind says, while it is on the screen (16 Dec: Music still named a song that had ended; Home asked
  // once a minute whatever the kind's own time). Timers and the model queue keep time themselves. Not while one of
  // its buttons is being answered (a tap is never lost to a redraw); gone with the page it was on.
  const quick = (kind.refresh || 60) < 60 && !SELF_TIMED.has(kind.id);
  if (quick) {
    let seen = false;
    const again = setInterval(() => {
      if (!el.isConnected) { if (seen) clearInterval(again); return; }
      seen = true;
      if (document.visibilityState !== 'visible' || el.offsetParent === null || body.querySelector('button:disabled, button[aria-busy="true"]')) return;
      show();
    }, kind.refresh * SECOND);
  }
  const redraw = () => { lastSig = ''; if (last) draw(last); };       // its size changed: drawn again from what is here
  return { el, show, redraw };
}

// ── the setup sheet (whoever manages Logos) ──────────────────────────────────────────────────

export function setupSheet(kind, done) {
  const inputs = {};
  let msg = null;                         // the form sheet's status line, once it is open
  const fields = (kind.fields || []).map((f) => {
    const id = `w-${kind.id}-${f.key}`;
    let input;
    if (f.kind === 'check') {
      input = h('input', { id, type: 'checkbox', checked: !!f.value });
      inputs[f.key] = () => input.checked;
      return h('label', { class: 'appearance-mode choice' }, input,
        h('span', {}, h('strong', {}, f.label), f.help ? h('span', { class: 'when block' }, f.help) : ''));
    }
    if (f.kind === 'choice') {
      const name = `w-${kind.id}-${f.key}`;
      const group = h('div', { class: 'appearance-modes', role: 'radiogroup', 'aria-label': f.label },
        ...(f.options || []).map(([v, label], i) => h('label', { class: 'appearance-mode' },
          h('input', { type: 'radio', name, value: v, checked: f.value ? f.value === v : i === 0 }), label)));
      inputs[f.key] = () => (group.querySelector('input:checked') || {}).value || '';
      return h('div', { class: 'w-field' }, h('span', { class: 'field-label' }, f.label), group);
    }
    input = f.kind === 'lines'
      ? h('textarea', { id, rows: 5, placeholder: f.placeholder || '', spellcheck: 'false' }, f.value || '')
      : h('input', { id, type: f.kind === 'secret' ? 'password' : f.kind === 'url' ? 'url' : 'text', autocomplete: 'off', spellcheck: 'false',
        placeholder: f.kind === 'secret' && f.set ? 'Saved: leave blank to keep it' : (f.placeholder || ''), value: f.kind === 'secret' ? '' : (f.value || '') });
    inputs[f.key] = () => input.value;
    return h('div', { class: 'w-field' }, h('label', { for: id, class: 'field-label' }, f.label), input,
      f.help ? h('p', { class: 'when' }, f.help) : '');
  });
  const values = () => Object.fromEntries(Object.entries(inputs).map(([k, get]) => [k, get()]));
  const send = async (method, path) => {
    msg.textContent = method === 'POST' ? 'Trying it…' : 'Trying it, then saving…';
    const r = await api(path, { method, body: { fields: values() } }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    return d;
  };
  const test = h('button', { type: 'button', class: 'btn quiet', onclick: async () => {
    const d = await send('POST', `/api/v2/widgets/${kind.id}/test`);
    msg.textContent = d.ok ? `It works: ${d.summary}.` : (d.error || 'It could not be tried just now.');
  } }, 'Test');
  const remove = kind.set_up ? h('button', { type: 'button', class: 'btn quiet danger', onclick: async () => {
    await api(`/api/v2/widgets/${kind.id}`, { method: 'DELETE' }).catch(() => null);
    kind.set_up = false; close(); done?.();
  } }, 'Remove its setup') : '';
  // A form sheet (util.js; 3 Dec): Cancel and Save always in view. A first setup may be saved as it is.
  const { panel, close, msg: said } = formSheet({ title: `Set up ${kind.name}`, cls: 'w-setup', ready: kind.set_up ? null : () => true,
    body: [
      kind.about ? h('p', { class: 'when' }, kind.about) : null,
      kind.uses ? h('p', { class: 'when' }, `This is the ${kind.uses[0].toUpperCase()}${kind.uses.slice(1)} setup: changing it here changes it there too.`) : null,
      ...fields,
      h('p', { class: 'when' }, 'Kept on the Logos server only: never in a browser, never with an agent.'),
      h('div', { class: 'row' }, test, remove || null)],
    onSave: async () => {
      const d = await send('PUT', `/api/v2/widgets/${kind.id}`);
      if (!d.ok) { msg.textContent = d.error || 'It could not be saved just now.'; return false; }
      kind.set_up = true; close(); done?.();
      return true;
    } });
  msg = said;
  panel.querySelector('.fs-body input, .fs-body textarea')?.focus();
}
