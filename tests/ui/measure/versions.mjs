// The app's files under their build's name (gateway/shell_files.py), in a real browser against the real serving:
// opened again, none of them is asked of the server; after a file changes, the next opening loads every file under
// the new name from the server and none under the old one, so old and new are never mixed.
import { createRequire } from 'module';
import fs from 'fs';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8781}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const worker of ['block', 'allow']) {
  const n = worker === 'allow' ? 'with the service worker' : 'browser only';
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, serviceWorkers: worker });
  const open = async () => {
    const page = await ctx.newPage(); const cdp = await ctx.newCDPSession(page); await cdp.send('Network.enable');
    const urls = new Map(), net = new Set(), errs = [];
    page.on('pageerror', (e) => errs.push(e.message));
    cdp.on('Network.requestWillBeSent', (e) => urls.set(e.requestId, e.request.url));
    // Through the worker: what it fetched for the page (network first). Once the worker has taken over the page, the
    // screens loaded while idle (5 Dec: each screen's script loads when first opened, or quietly after the first) go this way.
    const viaWorker = new Set();
    cdp.on('Network.responseReceived', (e) => {
      if (e.response.fromServiceWorker && !e.response.fromDiskCache) viaWorker.add(e.requestId);
      if (!e.response.fromDiskCache && !e.response.fromPrefetchCache && !e.response.fromServiceWorker) net.add(e.requestId);
    });
    cdp.on('Network.requestServedFromCache', (e) => net.delete(e.requestId));
    await page.goto(`${BASE}/#/home`); await page.waitForSelector('#view .home-days', { timeout: 30000 });
    await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => {});
    if (worker === 'allow') await page.evaluate(() => navigator.serviceWorker.ready.then(() => new Promise((r) => setTimeout(r, 800))));
    const all = [...urls.values()].filter((u) => /\/ui\/v\//.test(u));
    const out = { builds: [...new Set(all.map((u) => u.match(/\/ui\/v\/([0-9a-f]+)\//)[1]))], files: new Set(all).size,
      askedUrls: [...new Set([...net].map((id) => urls.get(id)).filter((u) => /\/ui\/v\//.test(u || '')))], errs,
      plain: [...urls.values()].filter((u) => /\/ui\/(?!v\/|__fake|vendor\/matrix\/)/.test(u)).length };
    out.asked = out.askedUrls.length;
    out.worker = [...viaWorker].filter((id) => /\/ui\/v\//.test(urls.get(id) || '')).length;
    await page.close(); return out;
  };
  const a = await open();
  ok(a.builds.length === 1 && a.files > 40 && a.asked + a.worker >= a.files - 1 && !a.errs.length,
    `${n}: first opening, ${a.files} files under one build's name, all from the server (${a.asked}${a.worker ? `, ${a.worker} by way of the worker` : ''})`);
  ok(a.plain === 0, `${n}: nothing of the app's own asked for at a plain /ui address (${a.plain})`);
  const b = await open();
  ok(b.builds[0] === a.builds[0] && b.files === a.files && b.asked === 0 && !b.errs.length, `${n}: opened again, the same ${b.files} files and none asked of the server (${b.asked} ${b.askedUrls.join(' ')})`);
  // A new version: one file changes (as an update does). The server looks at its files every few seconds.
  const f = `${process.env.UI_DIR}/cache.js`; fs.appendFileSync(f, `\n// changed ${Date.now()}\n`);
  await new Promise((r) => setTimeout(r, 5600));
  const c = await open();
  ok(c.builds.length === 1 && c.builds[0] !== a.builds[0], `${n}: after a change, everything under a new name and nothing under the old (${c.builds.join(', ')})`);
  if (worker === 'block') ok(c.asked >= c.files - 1 && !c.errs.length, `${n}: and every file from the server again (${c.asked} of ${c.files})`);
  if (worker === 'allow') {
    const kept = await (async () => { const page = await ctx.newPage(); await page.goto(`${BASE}/#/home`); await page.waitForSelector('#view .home-days');
      await page.waitForTimeout(1200);
      const k = await page.evaluate(async () => { const c = await caches.open('logos-shell-2'); return (await c.keys()).map((r) => (new URL(r.url).pathname.match(/^\/ui\/v\/([0-9a-f]+)\//) || [])[1]).filter(Boolean); });
      await page.close(); return [...new Set(k)]; })();
    ok(kept.length === 1 && kept[0] === c.builds[0], `${n}: the worker's copy holds the new build only (${kept.join(', ')})`);
  }
  await ctx.close();
}
await browser.close();
