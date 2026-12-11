// What one event costs the chat page (11 Dec): a chat of 300 messages, then each kind of event ten times. Printed, not
// judged: numbers to compare before and after a change to how the page draws. Works on the page as it was before
// the keyed reconcile too (draw counters are shown only when the page has them).
//   usage: CHROME=… PORT=8997 node tests/ui/measure/chat_draw.mjs <outdir>
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE = `http://127.0.0.1:${process.env.PORT || 8997}`;
const RUNS = Number(process.env.RUNS || 10);
const D = '!dm:test';
const med = (a) => [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)];
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/#/chat/gary`); await page.waitForTimeout(2500);
await page.evaluate(() => {
  const D = '!dm:test';
  for (let i = 0; i < 300; i++) {
    const agent = i % 2 === 0;
    window.__mx.addEvent(D, { msgtype: 'm.text', body: agent ? `Answer ${i}\n\n- one **bold** point\n- another point with \`code\`\n\nAnd a closing line.` : `Question ${i}` },
      agent ? '@gary-agent:test' : '@gary:test', 400 - i);
  }
});
await page.waitForTimeout(1500);
const cdp = await page.context().newCDPSession(page);
await cdp.send('Performance.enable');
const metrics = async () => Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((m) => [m.name, m.value]));
const stats = () => page.evaluate(() => { const l = document.querySelector('.log'); return { ms: l.dataset.drawMs, built: l.dataset.drawBuilt, full: l.dataset.drawFull, patched: l.dataset.drawPatched, kids: l.children.length }; });
const kinds = {
  'new message of mine': () => page.evaluate(() => window.__mx.addMine('!dm:test', 'One more thing')),
  'reaction': async (i) => page.evaluate(async (i) => { const m = await import('/ui/mx.js'); const c = await m.get(); const ev = c.getRoom('!dm:test').events.filter((e) => e.getType() === 'm.room.message')[100 + i];
    await c.sendEvent('!dm:test', 'm.reaction', { 'm.relates_to': { rel_type: 'm.annotation', event_id: ev.getId(), key: '👍' } }); }, i),
  'edit of a message of mine': () => page.evaluate((i) => { const c = window.__mx; const mineEv = document.querySelectorAll('.mx-turn.me .msg')[40 + i]; return c.editEvent('!dm:test', mineEv.dataset.ev, `Better words ${i}`, '@gary:test'); }, 0),
  'typing on, then off': async () => { await page.evaluate(() => window.__mx.typing('!dm:test', true)); await page.waitForTimeout(300); await page.evaluate(() => window.__mx.typing('!dm:test', false)); },
};
const rows = {};
for (const [name, run] of Object.entries(kinds)) {
  const got = { ScriptDuration: [], LayoutDuration: [], RecalcStyleDuration: [], TaskDuration: [] }, ms = [], built = [];
  for (let i = 0; i < RUNS; i++) {
    const b0 = Number((await stats()).built || 0);
    const a = await metrics();
    await run(i); await page.waitForTimeout(name.startsWith('typing') ? 600 : 300);
    const b = await metrics();
    for (const k of Object.keys(got)) got[k].push((b[k] - a[k]) * 1000);
    const s = await stats(); if (s.ms !== undefined) { ms.push(Number(s.ms)); built.push(Number(s.built) - b0); }
  }
  rows[name] = { got, ms, built };
}
const f = (n) => n.toFixed(1).padStart(6);
console.log('Chat of 300 messages, desktop 1280x900, median of', RUNS, 'events per kind (ms of browser time over the event, its draw and the 300 ms wait)');
console.log('kind'.padEnd(28), 'script'.padStart(7), 'layout'.padStart(7), 'style'.padStart(7), 'task'.padStart(7), '  draw ms  bubbles built');
for (const [name, r] of Object.entries(rows)) {
  console.log(name.padEnd(28), f(med(r.got.ScriptDuration)), ' ', f(med(r.got.LayoutDuration)), ' ', f(med(r.got.RecalcStyleDuration)), ' ', f(med(r.got.TaskDuration)),
    ' ', r.ms.length ? `${f(med(r.ms))}   ${med(r.built)}` : '  (page has no counters)');
}
console.log('children of the list:', (await stats()).kids, '· full/patched draws:', (await stats()).full, '/', (await stats()).patched, '· page errors:', errs.length, errs.slice(0, 2).join('|'));
await browser.close();
