// What the chat library costs a phone before the first message can be shown (19 Dec): the real Matrix library and its
// encryption module (gateway/ui/vendor/matrix), loaded and started with a device store in IndexedDB, as mx.js does,
// on a phone's CPU (4x slower) and a 4G-like connection. No server: the library is made and its encryption started,
// nothing synced (the first sync's own time comes on top, on a real server). Printed, not judged.
//   cold: nothing kept · warm: opened again (files and the encryption store kept)
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE = `http://127.0.0.1:${process.env.PORT || 8781}`;
const CPU = Number(process.env.CPU || 4);
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
for (const kind of ['cold', 'warm', 'warm']) {
  const page = await ctx.newPage(); const cdp = await ctx.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 150, downloadThroughput: 9 * 125000, uploadThroughput: 3 * 125000 });
  // A page of our own on the same address, with the app's import map, so the library finds its encryption module.
  await page.route(`${BASE}/__mx_start`, (r) => r.fulfill({ status: 200, contentType: 'text/html',
    body: '<!doctype html><script type="importmap">{"imports":{"@matrix-org/matrix-sdk-crypto-wasm":"/ui/vendor/matrix/crypto/index.mjs"}}</script><p>x</p>' }));
  await page.goto(`${BASE}/__mx_start`);
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: CPU });
  const t = await page.evaluate(async (base) => {
    const t0 = performance.now();
    const m = await import(`${base}/ui/vendor/matrix/matrix.js`);
    const t1 = performance.now();
    const c = m.createClient({ baseUrl: base, userId: '@measure:test', accessToken: 'x', deviceId: 'MEASURE' });
    await c.initRustCrypto({ useIndexedDB: true, cryptoDatabasePrefix: 'measure' });
    const t2 = performance.now();
    return { library: Math.round(t1 - t0), crypto: Math.round(t2 - t1) };
  }, BASE).catch((e) => ({ error: String(e).slice(0, 200) }));
  console.log(`${kind}: ${JSON.stringify(t)}`);
  await page.close();
}
await browser.close();
