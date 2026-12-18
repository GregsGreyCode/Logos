// Opening the app to a screen, and the light under a finger (19 Dec): a phone (412x915, CPU slowed 4x) on a 4G-like
// connection, the server answering as late as DELAYS says (front.py). Printed, not judged: numbers to compare before
// and after a change.
//   cold: nothing kept by the browser · warm: opened again (the browser's files and the service worker kept)
//   paint: first content · shell: the bars · usable: the screen's own content in, not the skeleton nor the dimmed copy
//   switch: chat → Home (tab tapped): Home's lights in; then a light tapped: its new state shown, its POST sent, and
//   whether it stayed (a redraw from an older answer turning it back counts as a flip)
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE = `http://127.0.0.1:${process.env.PORT || 8781}`;
const RUNS = Number(process.env.RUNS || 3);
const CPU = Number(process.env.CPU || 4);
const [LAT, MBIT] = [Number(process.env.LAT || 150), Number(process.env.MBIT || 9)];
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const HOUSE = { rooms: [{ room: 'Living Room', on: 2, of: 2, brightness: 70 }, { room: 'Kitchen', on: 0, of: 3, brightness: null },
  { room: 'Hallway', on: 0, of: 1, brightness: null }] };
const resetHouse = () => { HOUSE.rooms[1].on = 0; HOUSE.rooms[1].brightness = null; HOUSE.rooms[2].on = 0; HOUSE.rooms[2].brightness = null; };
const med = (a) => { const b = a.filter((x) => x != null).sort((x, y) => x - y); return b.length ? b[Math.floor(b.length / 2)] : null; };

async function tab(ctx) {
  const page = await ctx.newPage(); const cdp = await ctx.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: LAT, downloadThroughput: MBIT * 125000, uploadThroughput: MBIT * 125000 / 3 });
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: CPU });
  const api = [];
  // The house as the real one answers (gateway/dashboard_api.py handle_home_lights): a POST switches, then answers with
  // every room as it is now; both take LIGHTS_MS (prod, 17 Dec: about 750 ms through the house service).
  await page.route('**/api/v2/home/lights', async (route) => {
    const r = route.request();
    await new Promise((ok) => setTimeout(ok, Number(process.env.LIGHTS_MS || 750)));
    if (r.method() === 'POST') {
      const b = JSON.parse(r.postData() || '{}');
      for (const room of HOUSE.rooms) if ((b.targets || []).includes(room.room) || (b.targets || []).includes('everything')) {
        room.on = b.on ? room.of : 0; room.brightness = b.on ? (b.brightness || room.brightness || 100) : null;
      }
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(HOUSE) });
  });
  page.on('request', (r) => { if (r.url().includes('/api/')) r._t0 = Date.now(); });
  page.on('requestfinished', (r) => { if (r.url().includes('/api/')) api.push([r.method(), r.url().replace(BASE, ''), r._t0, Date.now()]); });
  return { page, cdp, api };
}

const usable = {
  chat: () => { const l = document.querySelector('#view .log'); return !!(document.querySelector('#chat-input') && l && !l.querySelector(':scope > .loading') && l.querySelector('.msg, .mx-turn, .bubble')); },
  home: () => !!(document.querySelector('#view .home-light') && !document.querySelector('#view .home-widgets.stale')),
};
const drawn = {
  chat: () => !!document.querySelector('#view .log .msg, #view .log .mx-turn'),
  home: () => !!document.querySelector('#view .home-light'),
};

async function open(t, hash, what) {
  const t0 = Date.now();
  await t.page.goto(`${BASE}/${hash}`, { waitUntil: 'commit' });
  await t.page.waitForSelector('.topbar, .chat-head', { state: 'visible', timeout: 60000 }); const shell = Date.now() - t0;
  await t.page.waitForFunction(drawn[what], null, { timeout: 60000, polling: 25 }); const content = Date.now() - t0;
  await t.page.waitForFunction(usable[what], null, { timeout: 60000, polling: 25 }); const use = Date.now() - t0;
  const paint = await t.page.evaluate(() => Math.round((performance.getEntriesByName('first-contentful-paint')[0] || {}).startTime || 0));
  return { paint, shell, content, usable: use, t0 };
}

// From a chat, tap Home, and the first light as soon as it is there.
async function switchAndTap(t) {
  const { page } = t;
  await page.waitForTimeout(1500);
  const posts = [];
  page.on('request', (r) => { if (r.method() === 'POST' && r.url().includes('/home/lights')) posts.push(Date.now()); });
  const t0 = Date.now();
  await page.tap('.tabbar a[data-view="home"]');
  await page.waitForFunction(drawn.home, null, { timeout: 60000, polling: 16 }); const lights = Date.now() - t0;
  const name = await page.evaluate(() => document.querySelector('#view .home-light:not(.lit) .home-light-name')?.textContent || '');
  const tile = page.locator('#view .home-light', { hasText: name }).first();
  await page.evaluate(() => { window.__tapAt = 0; document.addEventListener('pointerup', () => { window.__tapAt = window.__tapAt || Date.now(); }, { capture: true, once: true }); });
  await tile.tap();
  const tap0 = await page.evaluate(() => window.__tapAt);       // the finger lifted (not when the tap was asked for)
  // Watch its lit state for 6 s (a tile drawn again is looked up by its room's name).
  const seen = await page.evaluate(async (room) => {
    const out = []; const t0 = performance.now(); let last = null;
    while (performance.now() - t0 < 6000) {
      const el = [...document.querySelectorAll('#view .home-light')].find((e) => e.querySelector('.home-light-name')?.textContent === room);
      const lit = !!(el && el.classList.contains('lit'));
      if (lit !== last) { out.push([Math.round(performance.now() - t0), lit]); last = lit; }
      await new Promise((r) => setTimeout(r, 10));
    }
    return out;
  }, name);
  const firstLit = (seen.find(([, l]) => l) || [null])[0];
  const flips = seen.filter(([, l], i) => i > 0 && !l && seen[i - 1][1]).length;
  return { lights, toLit: firstLit, toPost: posts.length ? posts[0] - tap0 : null, flips, stayed: !!(seen.at(-1) || [])[1] };
}

const rows = { 'chat cold': [], 'chat warm': [], 'home cold': [], 'home warm': [], switch: [] };
let waterfall = null;
for (let i = 0; i < RUNS; i++) {
  for (const what of ['chat', 'home']) {
    const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2.6, serviceWorkers: 'allow' });
    // PUSH=1: alerts are delivered to this device (a granted permission), as on a phone that has them: a chat then opens from what the device kept (chat-open.js).
    if (process.env.PUSH) await ctx.addInitScript(() => { try { Object.defineProperty(Notification, 'permission', { get: () => 'granted' }); } catch (e) {} });
    let t = await tab(ctx);
    const hash = what === 'chat' ? '#/chat/gary' : '#/home';
    const cold = await open(t, hash, what);
    rows[`${what} cold`].push(cold);
    if (what === 'chat' && i === 0) waterfall = t.api.map(([m, u, a, b]) => [m, u, a - cold.t0, b - a]);
    await t.page.evaluate(() => navigator.serviceWorker && navigator.serviceWorker.ready.then(() => new Promise((r) => setTimeout(r, 1500)))).catch(() => {});
    await t.page.close();
    t = await tab(ctx);
    rows[`${what} warm`].push(await open(t, hash, what));
    // Home seen before (its copy kept, as on a phone used every day), then a chat, then back to Home.
    if (what === 'home') {
      await t.page.evaluate(() => { location.hash = '#/chat/gary'; });
      await t.page.waitForFunction(drawn.chat, null, { timeout: 60000 });
      resetHouse(); rows.switch.push(await switchAndTap(t));
    }
    await ctx.close();
  }
}
console.log(`Phone 412x915, CPU ${CPU}x slower, ${LAT} ms / ${MBIT} Mbit/s; the middle of ${RUNS} runs (ms)`);
console.log(`DELAYS ${process.env.DELAYS || '{}'}`);
for (const k of ['chat cold', 'chat warm', 'home cold', 'home warm']) {
  const a = rows[k];
  console.log(`  ${k.padEnd(10)} paint ${med(a.map((x) => x.paint))} · shell ${med(a.map((x) => x.shell))} · content ${med(a.map((x) => x.content))} · usable ${med(a.map((x) => x.usable))}`);
}
const s = rows.switch;
console.log(`  chat → Home: lights in ${med(s.map((x) => x.lights))} · tap → shown lit ${med(s.map((x) => x.toLit))} · tap → POST sent ${med(s.map((x) => x.toPost))} · flips back ${s.map((x) => x.flips).join('/')} · stayed lit ${s.map((x) => (x.stayed ? 'yes' : 'no')).join('/')}`);
if (process.env.WATERFALL) {
  console.log('  first cold chat open, API calls (start ms after navigation, took ms):');
  for (const [m, u, a, d] of waterfall.sort((x, y) => x[2] - y[2])) console.log(`    ${String(a).padStart(6)} +${String(d).padStart(5)}  ${m} ${u}`);
}
await browser.close();
