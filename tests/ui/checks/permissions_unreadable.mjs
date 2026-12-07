// Settings › Permissions (7 Dec): the household's table cannot be read. The page says so at its top, with what is in
// force meanwhile (the last copy Logos saved, or, with no copy, every agent of the household refused everything), and
// offers no change: no cell is marked "can change", none opens a form. Put right, the notice goes and cells can be
// changed again. serve.py: PUT {reset, unreadable: 'copy' | 'lost'}.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = (more = {}) => fetch(`${BASE}/api/v2/permissions`, { method: 'PUT', body: JSON.stringify({ reset: true, ...more }) });

for (const phone of [false, true]) {
  const n = phone ? 'phone' : 'desktop';
  const ctx = await browser.newContext(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const goto = async () => {
    await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(200);
    await page.goto(`${BASE}/#/settings/permissions`);
    await page.waitForSelector(phone ? '.perm-seg' : '.perm-fold', { timeout: 10000 }).catch(() => {});
    await page.waitForTimeout(400);
  };
  const openCalendar = async () => {
    const b = page.locator('.perm-fold[data-fold="calendar"]');
    if (await b.count() && await b.getAttribute('aria-expanded') !== 'true') { await b.click(); await page.waitForTimeout(200); }
  };
  const level = () => page.evaluate(async () => {
    const d = await (await fetch('/api/v2/permissions')).json();
    const cells = Object.fromEntries(d.areas.flatMap((a) => a.abilities).map((ab) => [ab.id, ab.cells]));
    return { write: cells['calendar.own_write'].gary.level, timers: cells['timers.timers'].gary.level, editable: d.editable };
  });

  await reset();
  await goto();
  ok(await page.locator('.perm-unread').count() === 0, `${n}: a table that reads: no notice`);

  await reset({ unreadable: 'copy' });
  await goto();
  const note = page.locator('.perm-unread');
  ok(await note.count() === 1 && await note.getAttribute('data-state') === 'copy' && await note.getAttribute('role') === 'alert',
    `${n}: a table that cannot be read: one notice`);
  const words = await note.innerText();
  ok(/cannot be read/.test(words) && /last copy/.test(words) && /nothing can be changed/.test(words), `${n}: it says the last copy is in force and nothing can be changed (${words.slice(0, 60)}…)`);
  const box = await note.boundingBox();
  const first = await page.locator(phone ? '.perm-seg' : '.perm-fold').first().boundingBox();
  ok(box && first && box.y < first.y, `${n}: at the top, above the cells`);
  ok(box && box.x >= 0 && box.x + box.width <= (phone ? 412 : 1440), `${n}: the notice fits the screen`);
  let got = await level();
  ok(got.write === 'none' && got.timers !== 'none' && got.editable === false, `${n}: what the copy lowered is still lowered, the rest as it was (${JSON.stringify(got)})`);
  await openCalendar();
  ok(await page.locator('.perm-can').count() === 0 && await page.locator('.perm-editable').count() === 0, `${n}: no cell is offered for change`);
  ok(/Read only until this household’s permissions can be read again/.test(await page.locator('.st-intro').innerText()), `${n}: the top note says read only until it can be read`);
  await page.screenshot({ path: `${OUT}/permissions-unreadable-copy-${n}.png` });

  await reset({ unreadable: 'lost' });
  await goto();
  ok(await page.locator('.perm-unread').getAttribute('data-state') === 'lost' && /refused everything/.test(await page.locator('.perm-unread').innerText()),
    `${n}: no copy either: it says the agents are refused everything`);
  got = await level();
  ok(got.write === 'none' && got.timers === 'none' && got.editable === false, `${n}: every cell at its lowest (${JSON.stringify(got)})`);
  await openCalendar();
  ok(await page.locator('.perm-can').count() === 0, `${n}: no copy: no cell is offered for change`);
  const put = await page.evaluate(async () => {
    const r = await fetch('/api/v2/permissions', { method: 'PUT', body: JSON.stringify({ agent: 'gary', cell: 'calendar.own_write', level: 'none' }) });
    return { status: r.status, ...(await r.json()) };
  });
  ok(put.status === 502 && put.error === 'not_applied', `${n}: a change sent all the same is refused (${put.status})`);
  await page.screenshot({ path: `${OUT}/permissions-unreadable-lost-${n}.png` });

  await reset();
  await goto();
  await openCalendar();
  ok(await page.locator('.perm-unread').count() === 0 && (phone || await page.locator('.perm-can').count() > 0), `${n}: put right: no notice, cells can be changed again`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}
await reset();
await browser.close();
