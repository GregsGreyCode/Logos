// The chat opened on a phone with the real Matrix library (18 Dec): the app's own mx.js and the vendored matrix-js-sdk,
// against the stand-in chat server (tests/ui/mx-standin.mjs) answering as late as a 4G-like connection would (150 ms,
// 9 Mbit/s, the answer's size uncompressed). Phone: 412x915, CPU slowed 4x. Printed, not judged; the middle of RUNS.
//   first:  a browser that has the app's files but no copy of the chat's sync (a full sync)
//   reopen: opened again (the chat's sync kept on the device: it goes on from there)
//   KEEP=off: the same without the kept sync (the chat as before 18 Dec), to compare
//   ROOMS, EVENTS, BYTES: the account's chats, messages in each, and their size (default 12 chats, 60 of 700 bytes)
//   SERVER_MS: how long the server itself takes over a full sync (default 0; a real server takes longer with more chats)
// Times from the tap that opens the app: copy (the device's copy of the chat drawn), live (the chat's own messages, the
// newest in), typed (a message typed and sent at once reaches the server), and the main thread's long tasks until live.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { standin, realChat } from '../mx-standin.mjs';
const BASE = `http://127.0.0.1:${process.env.PORT || 8781}`;
const RUNS = Number(process.env.RUNS || 3), CPU = Number(process.env.CPU || 4);
const [LAT, MBIT] = [Number(process.env.LAT || 150), Number(process.env.MBIT || 9)];
const KEEP = process.env.KEEP !== 'off';
const med = (a) => { const b = a.filter((x) => x != null).sort((x, y) => x - y); return b.length ? b[Math.floor(b.length / 2)] : null; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });

async function once(ctx, hs, kind) {
  const page = await ctx.newPage(); const cdp = await ctx.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: LAT, downloadThroughput: MBIT * 125000, uploadThroughput: MBIT * 125000 / 3 });
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: CPU });
  await realChat(page);
  const pend = []; page.on('request', (r) => pend.push(r.url().replace(BASE, ''))); page.on('requestfinished', (r) => { const i = pend.indexOf(r.url().replace(BASE, '')); if (i >= 0) pend.splice(i, 1); }); page.on('requestfailed', (r) => { const i = pend.indexOf(r.url().replace(BASE, '')); if (i >= 0) pend[i] += ' FAILED'; });
  if (process.env.DEBUG) { page.on('console', (m) => { if (m.type() === 'error') console.log('console:', m.text().slice(0, 300)); }); page.on('pageerror', (e) => console.log('pageerror:', e.message)); }
  await page.addInitScript((keep) => { if (keep) localStorage.removeItem('logos.chat.keep-sync'); else localStorage.setItem('logos.chat.keep-sync', 'off'); }, KEEP);
  await page.addInitScript(() => {
    window.__lt = [];
    try { new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__lt.push([e.startTime, e.duration]); }).observe({ type: 'longtask', buffered: true }); } catch (e) { /* none */ }
  });
  const syncs0 = hs.syncs.length, sent0 = hs.sent.length;
  const t0 = Date.now();
  await page.goto(`${BASE}/#/chat/gary`, { waitUntil: 'commit' });
  // As soon as the box is there: type and send (a person who opens the app to say something).
  const typed = (async () => {
    await page.waitForSelector('#chat-input', { timeout: 60000 });
    const at = Date.now();
    await page.fill('#chat-input', `Typed at once (${kind})`);
    await page.locator('.send-btn').click();
    const end = Date.now() + 60000;
    while (hs.sent.length === sent0 && Date.now() < end) await new Promise((r) => setTimeout(r, 25));
    return { box: at - t0, sent: hs.sent.length > sent0 ? hs.sent[sent0].at - t0 : null };
  })().catch(async () => { if (process.env.DEBUG) await page.screenshot({ path: '/tmp/claude-1000/s/256228847942/scratchpad/stuck.png' }).catch(() => {}); return {}; });
  const copy = page.waitForSelector('#view .log.mx-kept .msg', { timeout: 60000 }).then(() => Date.now() - t0, () => null);
  await page.waitForFunction(() => { const l = document.querySelector('#view .log'); return l && !l.classList.contains('mx-kept') && l.textContent.includes('The last thing said'); }, null, { timeout: 90000, polling: 25 })
    .catch(async (e) => { if (process.env.DEBUG) { await page.screenshot({ path: '/tmp/claude-1000/s/256228847942/scratchpad/stuck.png' }); console.log('pending', JSON.stringify(pend.slice(-30)), await page.evaluate(() => [document.readyState, document.querySelector('#view')?.innerHTML.slice(0, 200), location.href]).catch((e) => e.message)); console.log('syncs', JSON.stringify(hs.syncs.map((x) => [x.since, x.bytes]))); } throw e; });
  const live = Date.now() - t0;
  const lt = await page.evaluate((ms) => { const nav = performance.timeOrigin; const until = ms; return window.__lt.filter(([s]) => s <= until).map(([, d]) => d); }, live);
  if (process.env.DEBUG) console.log(kind, 'copy', await copy, 'live', live, 'tasks (start+ms from navigation):', await page.evaluate(() => window.__lt.map(([st, d]) => `${Math.round(st)}+${Math.round(d)}`).join(' ')));
  const ty = await typed;
  const mine = hs.syncs.filter((x) => x.at >= t0 && x.at <= t0 + live);
  await page.waitForTimeout(1500);
  await page.evaluate(() => { Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true }); document.dispatchEvent(new Event('visibilitychange')); });
  await page.waitForTimeout(1500);
  await page.close();
  return { copy: await copy, live, box: ty.box, sent: ty.sent, longest: Math.round(Math.max(0, ...lt)), blocked: Math.round(lt.reduce((a, d) => a + Math.max(0, d - 50), 0)),
    tasks: lt.length, full: mine.some((x) => !x.since), syncKB: Math.round(mine.reduce((a, x) => a + (x.bytes || 0), 0) / 1000) };
}

// Home first (the chat warmed behind it): from Home's lights drawn, 6 s of tapping the weather card every 600 ms; how long
// each tap took to be handled (Event Timing), and the main thread's long tasks meanwhile.
async function home(ctx) {
  const page = await ctx.newPage(); const cdp = await ctx.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: LAT, downloadThroughput: MBIT * 125000, uploadThroughput: MBIT * 125000 / 3 });
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: CPU });
  await realChat(page);
  const pend = []; page.on('request', (r) => pend.push(r.url().replace(BASE, ''))); page.on('requestfinished', (r) => { const i = pend.indexOf(r.url().replace(BASE, '')); if (i >= 0) pend.splice(i, 1); });
  if (process.env.DEBUG) { page.on('console', (m) => { if (m.type() === 'error') console.log('console:', m.text().slice(0, 300)); }); page.on('pageerror', (e) => console.log('pageerror:', e.message)); }
  await page.addInitScript((keep) => { if (keep) localStorage.removeItem('logos.chat.keep-sync'); else localStorage.setItem('logos.chat.keep-sync', 'off'); }, KEEP);
  await page.addInitScript(() => {
    window.__lt = []; window.__ev = [];
    try { new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__lt.push([e.startTime, e.duration]); }).observe({ type: 'longtask', buffered: true }); } catch (e) { /* none */ }
    try { new PerformanceObserver((l) => { for (const e of l.getEntries()) if (['pointerdown', 'pointerup', 'click'].includes(e.name)) window.__ev.push(e.duration); }).observe({ type: 'event', durationThreshold: 16, buffered: true }); } catch (e) { /* none */ }
  });
  const t0 = Date.now();
  await page.goto(`${BASE}/#/home`, { waitUntil: 'commit' });
  await page.waitForSelector('#view .home-light', { timeout: 60000 }).catch(async (e) => {
    if (process.env.DEBUG) { await page.screenshot({ path: '/tmp/claude-1000/s/256228847942/scratchpad/stuck-home.png' }); console.log('pending', JSON.stringify(pend.slice(-30)), await page.evaluate(() => [document.readyState, (document.querySelector('#view') || {}).innerHTML?.slice(0, 300), location.href]).catch((x) => x.message)); }
    throw e;
  });
  const drawn = Date.now() - t0;
  const from = await page.evaluate(() => performance.now());
  for (let i = 0; i < 10; i++) { await page.tap('#view .home-head, #view h1, .topbar', { timeout: 5000 }).catch(() => {}); await page.waitForTimeout(600); }
  const r = await page.evaluate((f) => ({ lt: window.__lt.filter(([s]) => s >= f).map(([, d]) => d), ev: window.__ev }), from);
  await page.close();
  return { drawn, longest: Math.round(Math.max(0, ...r.lt)), blocked: Math.round(r.lt.reduce((a, d) => a + Math.max(0, d - 50), 0)), tap: Math.round(Math.max(0, ...r.ev)) };
}

const opts = { rooms: Number(process.env.ROOMS || 12), events: Number(process.env.EVENTS || 60), bytes: Number(process.env.BYTES || 700),
  delayInitial: Number(process.env.SERVER_MS || 0), net: { lat: LAT, mbit: MBIT } };
const res = { first: [], reopen: [], home: [] };
for (let i = 0; i < RUNS; i++) {
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, serviceWorkers: 'block' });
  const hs = standin(opts); await hs.route(ctx);
  // The app's files in the browser first (an earlier opening of another screen), so both runs differ only in the chat.
  // (Its chat kept nothing: KEEP off there.)
  const warm = await ctx.newPage(); await realChat(warm);
  await warm.addInitScript(() => { localStorage.setItem('logos.chat.keep-sync', 'off'); });
  await warm.goto(`${BASE}/#/home`); await warm.waitForTimeout(4000); await warm.close();
  const tryIt = async (k, f) => { try { res[k].push(await f()); } catch (e) { console.log(`${k}: ${String(e.message).split('\n')[0]}`); } };
  await tryIt('first', () => once(ctx, hs, 'first'));
  await tryIt('reopen', () => once(ctx, hs, 'reopen'));
  await tryIt('home', () => home(ctx));
  await ctx.close();
}
console.log(`chat ${KEEP ? 'with' : 'without'} its sync kept; ${opts.rooms} chats x ${opts.events} messages of ${opts.bytes} bytes; CPU ${CPU}x, ${LAT} ms, ${MBIT} Mbit/s`);
for (const k of ['first', 'reopen']) {
  const r = res[k], m = (f) => med(r.map((x) => x[f]));
  console.log(`${k.padEnd(7)} copy ${m('copy')} ms · live ${m('live')} ms · box ${m('box')} ms · typed message at the server ${m('sent')} ms · `
    + `long tasks until live: ${m('tasks')}, longest ${m('longest')} ms, blocking ${m('blocked')} ms · ${r.some((x) => x.full) ? 'a full sync' : 'no full sync'}, synced ${m('syncKB')} kB until live`);
}
{ const r = res.home, m = (f) => med(r.map((x) => x[f]));
  console.log(`home    lights ${m('drawn')} ms · the 6 s after: longest task ${m('longest')} ms, blocking ${m('blocked')} ms, slowest tap ${m('tap')} ms`); }
await browser.close();
