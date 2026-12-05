// How long opening Logos takes on a phone, until Home is drawn (5 Dec). Printed, not judged: numbers to compare
// before and after a change. For each kind of connection: a first open (nothing kept by the browser), then the
// app opened again (what the browser kept is there; it still asks whether each file changed).
//   shell: the page's frame is on screen · home: Home's own first content · full: Home with its data
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE = `http://127.0.0.1:${process.env.PORT || 8781}`;
const RUNS = Number(process.env.RUNS || 3);
const NETS = [['good phone connection (40 ms, 10 Mbit/s)', 40, 10], ['slower (150 ms, 4 Mbit/s)', 150, 4]];
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const med = (a) => [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)];

async function open(page, cdp) {
  let n = 0, bytes = 0, notChanged = 0;
  const done = (e) => { n += 1; bytes += e.encodedDataLength; };
  const got = (e) => { if (e.response.status === 304) notChanged += 1; };
  cdp.on('Network.loadingFinished', done); cdp.on('Network.responseReceived', got);
  const t0 = Date.now();
  await page.goto(`${BASE}/#/home`, { waitUntil: 'commit' });
  await page.waitForSelector('.topbar', { state: 'visible', timeout: 60000 }); const shell = Date.now() - t0;
  await page.waitForSelector('#view .home-days', { timeout: 60000 }); const home = Date.now() - t0;
  await page.waitForFunction(() => { const v = document.querySelector('#view'); return v && v.querySelector('.home-days') && !v.querySelector('.home-days .skeleton, .home-days .loading, .home-days [aria-busy="true"]'); }, null, { timeout: 60000 }).catch(() => {});
  const full = Date.now() - t0;
  await page.waitForLoadState('networkidle', { timeout: 20000 }).catch(() => {});
  cdp.off('Network.loadingFinished', done); cdp.off('Network.responseReceived', got);
  return { shell, home, full, n, kB: Math.round(bytes / 1024), notChanged };
}

for (const [name, latency, mbit] of NETS) {
  const first = [], again = [];
  for (let i = 0; i < RUNS; i += 1) {
    const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, serviceWorkers: process.env.WORKER ? 'allow' : 'block' });
    const tab = async () => {
      const page = await ctx.newPage(); const cdp = await ctx.newCDPSession(page);
      await cdp.send('Network.enable');
      await cdp.send('Network.emulateNetworkConditions', { offline: false, latency, downloadThroughput: mbit * 125000, uploadThroughput: mbit * 125000 / 4 });
      return [page, cdp];
    };
    let [page, cdp] = await tab();
    first.push(await open(page, cdp));
    if (process.env.WORKER) await page.evaluate(() => navigator.serviceWorker.ready.then(() => new Promise((r) => setTimeout(r, 1500))));
    await page.close();                                   // the app closed, then opened again
    [page, cdp] = await tab();
    again.push(await open(page, cdp));
    await ctx.close();
  }
  const line = (k, a) => console.log(`  ${k}: shell ${med(a.map((x) => x.shell))} ms · home ${med(a.map((x) => x.home))} ms · full ${med(a.map((x) => x.full))} ms · ${med(a.map((x) => x.n))} requests, ${med(a.map((x) => x.kB))} kB`);
  console.log(name); line('first open', first); line('opened again', again);
}
await browser.close();
