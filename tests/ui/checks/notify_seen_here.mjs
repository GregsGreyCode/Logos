// Seen where it is (22 Dec, gateway/ui/notify.js visited, app.js badge): opening the screen a notification leads to
// reads it there, without a visit to Notifications, and asks the server to take its phone alert back. Not what
// needs an answer, not on another screen, and not on the minute's count of a page left open.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const until = async (f, ms = 6000) => { const t = Date.now(); while (Date.now() - t < ms) { if (await f()) return true; await new Promise((r) => setTimeout(r, 100)); } return false; };

for (const [n, viewport] of [['phone', { width: 412, height: 915 }], ['desktop', { width: 1440, height: 900 }]]) {
  const ctx = await browser.newContext({ viewport, isMobile: viewport.width < 600, hasTouch: viewport.width < 600 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const now = Date.now() / 1000, read = [], looked = [];
  const items = [
    { id: 'health:1', kind: 'health', type: 'update', ts: now - 60, title: 'Example update', text: '', link: '#/settings/health' },
    { id: 'needs:1', kind: 'merge', type: 'needs', ts: now - 50, title: 'Example to do', text: '', link: '#/settings/health' },
    { id: 'other:1', kind: 'health', type: 'update', ts: now - 40, title: 'Elsewhere', text: '', link: '#/settings/updates' }];
  await ctx.route('**/api/v2/notifications', (r) => r.fulfill({ json: { items, seen_until: 0, read_ids: read.flat(), alerts: looked.includes('#/settings/health') ? [] : ['#/settings/health'] } }));
  await ctx.route('**/api/v2/notifications/read', (r) => { const b = r.request().postDataJSON(); read.push(b.ids || ['all']); return r.fulfill({ json: { seen_until: 0, read_ids: read.flat() } }); });
  await ctx.route('**/api/v2/push/looked', (r) => { looked.push((r.request().postDataJSON() || {}).at ?? null); return r.fulfill({ json: { taken_back: 0 } }); });
  await page.goto(`${BASE}/#/home`);
  await page.waitForSelector('#view'); await new Promise((r) => setTimeout(r, 1500));
  ok(read.length === 0 && looked.length === 0, `${n}: nothing leads to Home, so nothing is read and nothing is asked`);
  await page.evaluate(() => { location.hash = '#/settings/health'; });
  ok(await until(() => read.length === 1), `${n}: opening the screen a notification leads to reads it`);
  ok(JSON.stringify(read[0]) === '["health:1"]', `${n}: only that one: not what needs an answer, nor one that leads elsewhere (${JSON.stringify(read[0])})`);
  ok(looked.includes('#/settings/health'), `${n}: and its phone alert is asked back`);
  const calls = read.length + looked.length;
  await page.evaluate(() => window.dispatchEvent(new Event('logos:notify-changed')));
  await new Promise((r) => setTimeout(r, 900));
  ok(read.length + looked.length === calls, `${n}: a recount without arriving asks nothing again`);
  await page.evaluate(() => { location.hash = '#/noticeboard'; });
  await until(() => looked.includes(null));
  ok(looked.includes(null) && !looked.includes('#/noticeboard') && read.length === 1, `${n}: Notifications keeps its own way (every alert back, nothing read by opening it)`);
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
