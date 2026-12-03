// A person's further calendar of their own (3 Dec): a private one beside their own, which the people it names also
// see. The server marks it (extra) and gives its colour. Its owner sees it by its name, may add to it, and is asked
// no kind of plan for it; someone it names sees its events and cannot change them. Phone and desktop. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const who of ['owner', 'seer']) for (const [n, vp, touch] of [['phone', { width: 390, height: 844 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const tag = `${who} ${n}`;
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const sent = [];
  await page.route('**/api/v2/calendar?*', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    d.calendars.push({ key: 'training', name: 'Training', busy_only: false, extra: true, colour: '#0ea5e9' });
    if (who === 'owner') d.can_change = [...d.can_change, 'training'];
    if (d.today >= d.start && d.today <= d.end) d.events.push({ id: 'training/run.ics', calendar: 'training', title: 'Long run', start: `${d.today} 07:00`, end: `${d.today} 08:00`,
      all_day: false, location: '', notes: '', repeats: false, ...(who === 'seer' ? { read_only: true } : {}) });
    r.fulfill({ json: d });
  });
  await page.route('**/api/v2/calendar/add', async (r) => { sent.push(JSON.parse(r.request().postData() || '{}')); r.fulfill({ json: { added: {} } }); });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1200);

  const chips = await page.locator('.cal-chip').allTextContents();
  ok(chips.some((t) => t.trim() === 'Training'), `${tag}: the calendar has its own switch, by its name (${chips.join(' | ')})`);
  const colour = await page.locator('.cal-chip', { hasText: 'Training' }).first().evaluate((el) => getComputedStyle(el).getPropertyValue('--cal').trim());
  ok(colour === '#0ea5e9', `${tag}: in its own colour (${colour})`);

  const num = page.locator('.cal-day.today .cal-num');
  await (touch ? num.tap() : num.click()); await page.waitForTimeout(350);
  const ev = page.locator('.cal-day-popup .cal-event', { hasText: 'Long run' }).first();
  await (touch ? ev.tap() : ev.click()); await page.waitForTimeout(300);
  const dlg = page.locator('.cal-panel:not(.cal-day-popup)');
  const text = await dlg.textContent();
  ok(/Training/.test(text) && !/Training's calendar/.test(text), `${tag}: its event says "Training", never "Training's calendar"`);
  const change = await dlg.locator('button', { hasText: 'Change' }).count();
  ok(who === 'owner' ? change === 1 : change === 0, `${tag}: ${who === 'owner' ? 'its owner can change the event' : 'someone who only sees it cannot change the event'}`);
  ok(!/Energy/.test(text), `${tag}: no kind of plan is shown for it`);
  if (n === 'desktop') await page.screenshot({ path: `${OUT}/calendar-extra-${who}.png` });
  await dlg.locator('.cal-x').click(); await page.waitForTimeout(200);

  await page.locator('.cal-day-popup .cal-card-add').click(); await page.waitForTimeout(300);
  const opts = await page.$$eval('#cal-f-cal option', (os) => os.map((o) => o.textContent));
  if (who === 'owner') {
    ok(opts.includes('Training'), `${tag}: the form offers it by its name (${opts})`);
    await page.fill('#cal-f-title', 'Intervals');
    await page.selectOption('#cal-f-cal', 'training'); await page.waitForTimeout(200);
    await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
    ok(sent.length === 1 && sent[0].calendar === 'training' && !sent[0].energy, `${tag}: adding to it sends calendar "training" and no kind of plan (${JSON.stringify(sent[0] || {})})`);
  } else ok(!opts.includes('Training'), `${tag}: the form does not offer it (${opts})`);
  ok(!errs.length, `${tag}: no page errors (${errs.join('; ')})`);
  await page.unrouteAll({ behavior: 'ignoreErrors' });
  await ctx.close();
}
await browser.close();
