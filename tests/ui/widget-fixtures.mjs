// Stand-in data for every Home widget at once (F49 stage 2): the homelab kinds with the numbers the other checks use, two
// weather places and the shared lists. Used by checks that need every widget on Home (widget_minimums, widget_sizes).
// Not a check itself: it lives outside checks/.
const now = globalThis.FIXTURE_NOW || Date.now() / 1000;    // a check that stops the page's clock sets FIXTURE_NOW first
const kind = (id, name, extra = {}) => ({ id, name, who: 'home', refresh: 60, set_up: true, can_set_up: true, fields: [], ...extra });
export const KINDS = { widgets: [kind('services', 'Services'), kind('servers', 'Servers'), kind('proxmox', 'Proxmox', { uses: 'servers' }),
  kind('backups', 'Backups'), kind('adblock', 'Ad blocking'), kind('playing', 'Jellyfin and Plex'), kind('downloads', 'Downloads'),
  kind('bookmarks', 'Bookmarks'), kind('energy', 'Energy'), kind('network', 'Network'), kind('cameras', 'Cameras'), kind('agents', 'Agents today'), kind('music', 'Music'), kind('routines', 'Routines'), kind('queue', 'Model queue')] };
export const DATA = {
  services: { state: 'needs', summary: '1 down', at: now, down: 1, items: [
    { name: 'Nextcloud', url: 'http://nc', up: false, detail: 'not answering', since: now - 720 },
    { name: 'Immich', url: 'http://im', up: true, ms: 2400, slow: true },
    { name: 'Home Assistant', url: 'http://ha', up: true, ms: 84 },
    { name: 'Jellyfin', url: 'http://jf', up: true, ms: 40 }] },
  servers: { state: 'ok', summary: '1 node', at: now, items: [
    { name: 'pve', online: true, cpu: 18, mem: 64, mem_gb: 41, mem_total_gb: 64, disk: 86, uptime: 23 * 86400 }] },
  proxmox: { state: 'ok', summary: '2 running · 1 stopped', at: now, items: [
    { id: 101, name: 'homeassistant', running: true, kind: 'vm', cpu: 3, mem_gb: 2 }, { id: 102, name: 'logos', running: true, kind: 'vm', cpu: 9, mem_gb: 6.1 },
    { id: 130, name: 'test', running: false, kind: 'container' }] },
  backups: { state: 'needs', summary: 'Photos to NAS: failed', at: now, items: [
    { name: 'Photos to NAS', ran: now - 3 * 86400, ok: false, detail: 'failed' }, { name: 'Logos export', ran: now - 7200, ok: true, detail: '' }] },
  adblock: { state: 'ok', summary: 'Pi-hole', at: now, percent: 23, blocked: 4812, total: 20940, top: ['ads.example', 'telemetry.example'] },
  playing: { state: 'ok', summary: '2 playing', at: now, items: [
    { title: '[Film title]', where: 'Living room TV', who: 'Béla', paused: false, position: 3720, length: 6420, percent: 58 },
    { title: '[Series] · S2 E4', where: "Gary's laptop", who: 'Gary', paused: true, position: 600, length: 2800, percent: 21 }] },
  downloads: { state: 'needs', summary: '1 stalled', at: now, upcoming: 4, items: [
    { title: '[Episode] S01E05', app: 'sonarr', percent: 72, left: '00:04:00', waiting: false, stalled: false },
    { title: '[Film]', app: 'radarr', percent: 0, left: '', waiting: true, stalled: false },
    { title: '[Episode] S01E06', app: 'sonarr', percent: 0, left: '', waiting: false, stalled: true }] },
  bookmarks: { state: 'ok', summary: '5 links', at: now, items: [
    { name: 'Nextcloud', url: 'http://nc' }, { name: 'Home Assistant', url: 'http://ha' }, { name: 'Immich', url: 'http://im' },
    { name: 'Jellyfin', url: 'http://jf' }, { name: 'Router', url: 'http://r' }] },
  energy: { state: 'ok', summary: 'Home Assistant', at: now, power_w: 412, energy_kwh: 6.8, cost: 1.71,
    ups: { battery: 100, status: 'Online', on_battery: false, minutes: 52 } },
  network: { state: 'ok', summary: 'Speedtest Tracker', at: now, down: 512, up: 96, ping: 9, tested: '2026-11-23 07:00:00' },
  cameras: { state: 'ok', summary: '2 cameras', at: now, items: [{ name: 'front_door', label: 'person', at: Math.max(now - 3600, new Date(now * 1000).setHours(0, 1, 0, 0) / 1000) }, { name: 'hallway', label: '', at: null }] },
  queue: { state: 'ok', summary: '1 waiting', at: now, known: true, off: false, one_at_a_time: true, names: true, can_stop: true,
    running: [{ id: 7, who: 'scheduled', agent: 'Household', seconds: 95, phase: 'reading', est_tokens: 34700 }],
    waiting: [{ id: 8, who: 'person', agent: "Gary's agent", seconds: 40, est_tokens: 35000 }],
    recent: [{ who: 'person', agent: "Gary's agent", ended: now - 120, seconds: 8.7, first_s: 1.2, waited_s: 84.8, status: 200 }] },
  music: { state: 'ok', summary: '', at: now, configured: true, connected: true, anyone: true,
    now: { title: 'So What', by: 'Miles Davis', device: 'Echo Studio', playing: true, whose: 'Gary' } },
  routines: { state: 'ok', summary: '', at: now, routines: [
    { key: 'gary/a1', name: 'Movie time', agent: "Gary's agent", kind: 'say' }, { key: 'household/a2', name: 'Good night', agent: 'Household agent', kind: 'say' },
    { key: 'gary/a3', name: 'Tea time', agent: "Gary's agent", kind: 'say' }] },
  agents: { state: 'ok', summary: 'AI computer on', at: now, model_up: true, items: [
    { agent: 'gary', name: "Gary's agent", ready: true, messages: 6, last: now - 1800, total: 120 },
    { agent: 'household', name: 'Household agent', ready: true, messages: 0, last: now - 86400 * 2, total: 40 },
    { agent: 'bela', name: "Béla's agent", ready: false, messages: 0, last: 0, total: 3 }] },
};
const day = (code, high, low, rain) => ({ code, high, low, rain });
export const PLACES = [
  { name: 'Exampleton, England, United Kingdom', lat: 51.5, lon: -1.0 },
  { name: 'Testburg, Somewhere, Countryland', lat: 40.0, lon: 10.0 },
  { name: 'Sampleville, Elsewhere, Farland', lat: 10.0, lon: -10.0 },
];
const SKY = { 'Exampleton, England, United Kingdom': [9.4, 61, day(61, 11, 4, 80), day(2, 12, 6, 20)],
  'Testburg, Somewhere, Countryland': [6.1, 3, day(3, 8, 2, 0), day(0, 9, 1, 0)], 'Sampleville, Elsewhere, Farland': [29.2, 2, day(80, 31, 24, 60), day(95, 30, 24, 70)] };
// What GET /api/v2/weather answers for these places, in this order (the server's shape: the first at the top too).
export function weatherFor(places) {
  const out = places.map((p) => { const [t, c, today, tomorrow] = SKY[p.name] || [12, 1, day(1, 14, 8, 0), day(1, 14, 8, 0)];
    return { place: p.name, lat: p.lat, lon: p.lon, now: { temp: t, code: c, day: true }, today, tomorrow }; });
  return out.length ? { ...out[0], places: out } : { error: 'no_place', places: [] };
}
export const ALL = ['weather', 'next', 'calendar', 'messages', 'coming', 'lights', 'lists', 'month', 'ask', ...KINDS.widgets.map((k) => k.id)];

// Routes every widget's data on a page. prefs: what /api/v2/me's prefs become (a function of the saved ones).
export async function routeAll(page, { widgets = ALL, prefs = {} } = {}) {
  const state = { prefs: { widgets, widgets_v2: true, weather_places: PLACES.slice(0, 2), routines_home: ['gary/a1', 'household/a2', 'gary/a3'], ...prefs }, puts: [] };
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    me.prefs = { ...me.prefs, ...state.prefs }; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/prefs', async (r) => {
    if (r.request().method() !== 'PUT') return r.continue();
    const b = r.request().postDataJSON(); state.puts.push(b); Object.assign(state.prefs, b); await r.fulfill({ json: state.prefs });
  });
  await page.route('**/api/v2/widgets', (r) => r.fulfill({ json: KINDS }));
  await page.route(/\/api\/v2\/widgets\/(\w+)$/, (r) => r.fulfill({ json: DATA[r.request().url().split('/').pop()] || { state: 'setup' } }));
  await page.route('**/api/v2/widgets/cameras/snapshot/**', (r) => r.fulfill({ status: 404, body: '' }));
  await page.route('**/api/v2/weather', (r) => r.fulfill({ json: weatherFor(state.prefs.weather_places || []) }));
  return state;
}
