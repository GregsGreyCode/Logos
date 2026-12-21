// With the AI computer off a message can still be written and sent (it is answered when the AI computer is back). On a phone
// the "Off" line that shows once a word is typed pushed the box and Send off the screen. Typed into, the box, Send and
// the "Off" line are all on the screen, the line above the box; the same on a computer. Pictures: $OUT/off-box-{phone,desk}.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// Every answer that says whether the model server is up says it is not.
const off = async (route) => {
  if (route.request().method() !== 'GET') return route.fallback();
  try {
    const r = await route.fetch(); const d = await r.json();
    const fix = (o) => { if (Array.isArray(o)) o.forEach(fix); else if (o && typeof o === 'object') { if ('model_up' in o) o.model_up = false; Object.values(o).forEach(fix); } };
    fix(d); await route.fulfill({ response: r, json: d });
  } catch (e) { await route.fallback().catch(() => {}); }
};
for (const [name, opts] of [['phone', { viewport: { width: 369, height: 800 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }], ['desk', { viewport: { width: 1440, height: 900 } }]]) {
  const page = await browser.newPage(opts);
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/**', off);
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`);
  await page.waitForSelector('form.composer[data-ai="off"] textarea', { timeout: 15000 });
  const read = () => page.evaluate(() => {
    const f = document.querySelector('form.composer'), box = (e) => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, shown: getComputedStyle(e).display !== 'none' && r.width > 0 }; };
    return { vw: innerWidth, form: box(f), ta: box(f.querySelector('textarea')), send: box(f.querySelector('button[type="submit"], .send')), status: box(f.querySelector('.composer-status')), ph: f.querySelector('textarea').placeholder };
  });
  const empty = await read();
  ok(/AI computer off/.test(empty.ph) && !empty.status.shown, `${name}, empty: the box says the AI computer is off, no "Off" line yet`);
  ok(empty.ta.w > 120 && empty.send.r <= empty.vw + 0.5, `${name}, empty: the box and Send are on the screen`);
  await page.locator('form.composer textarea').fill('Can you check the train times?'); await page.waitForTimeout(400);
  const typed = await read();
  ok(typed.status.shown && typed.status.b <= typed.ta.t + 1, `${name}, typed: "Off" shows on a line above the box (${Math.round(typed.status.b)} / ${Math.round(typed.ta.t)})`);
  ok(typed.ta.l >= 0 && typed.ta.r <= typed.vw + 0.5 && typed.ta.w > 120, `${name}, typed: the box is on the screen and wide enough to write in (${Math.round(typed.ta.l)}–${Math.round(typed.ta.r)} of ${typed.vw})`);
  ok(typed.send.shown && typed.send.l >= typed.ta.r - 1 && typed.send.r <= typed.vw + 0.5, `${name}, typed: Send is on the screen beside the box (${Math.round(typed.send.l)}–${Math.round(typed.send.r)})`);
  ok(Math.abs(typed.ta.w - empty.ta.w) <= 2, `${name}, typed: the box is as wide as before (${Math.round(typed.ta.w)} / ${Math.round(empty.ta.w)})`);
  await page.screenshot({ path: `${OUT}/off-box-${name}.png` });
  ok(!errs.length, `${name}: no page errors (${errs.join('; ')})`);
  await page.close();
}
await browser.close();
