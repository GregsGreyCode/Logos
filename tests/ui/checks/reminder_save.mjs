// 4 Dec: Save did nothing when changing a reminder (every reminder alerts "at the start", 0 minutes; the hidden custom
// alert field had min 1, so the browser held the form back without a word). A reminder's title can be changed, and
// the same for an event that alerts at its start.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const pad = (n) => String(n).padStart(2, '0');
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const now = new Date(), today = iso(now);
// a day of this month with nothing else on it in the fixtures, so the event's name is in view in the month
const free = iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() >= 20 ? now.getDate() - 7 : now.getDate() + 7));

for (const [what, extra] of [['a repeating reminder', { reminder: true, repeats: true, rule: 'monthly' }], ['an event alerting at its start', {}]]) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = [], posts = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/calendar?*', async (route) => { const res = await route.fetch(); const d = await res.json();
    d.events.push({ id: 'household/turn@logos.ics', calendar: 'household', title: 'Turn the compost', start: `${free} 20:00`, end: `${free} 20:15`, all_day: false, location: '', notes: '', alert: 0, ...extra });
    route.fulfill({ response: res, json: d }); });
  await page.route('**/api/v2/calendar/update', (route) => { posts.push(route.request().postDataJSON()); route.fulfill({ json: { updated: { id: 'household/turn@logos.ics' } } }); });
  await page.goto(BASE + `#/calendar/month/${today}`); await page.waitForTimeout(2000);
  await page.getByText('Turn the compost').first().click(); await page.waitForTimeout(700);
  await page.locator('button', { hasText: /^Change$/ }).first().click(); await page.waitForTimeout(500);
  await page.fill('#cal-f-title', '🌱 Turn the compost'); await page.waitForTimeout(200);
  const bad = await page.$$eval('.cal-editor input, .cal-editor select, .cal-editor textarea', (els) => els.filter((e) => !e.checkValidity()).map((e) => e.id));
  ok(bad.length === 0, `${what}: no field holds the form back (${bad})`);
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(900);
  ok(posts.length === 1 && posts[0].title === '🌱 Turn the compost' && !('alert' in posts[0]), `${what}: Save sends the new title, the alert untouched (${JSON.stringify(posts[0] || null)})`);
  ok(await page.locator('.cal-editor').count() === 0, `${what}: and the form closes`);
  ok(errs.length === 0, `${what}: no page errors ${errs.join('|')}`);
  await page.close();
}
{ // a field out of sight the browser refuses: the sheet says so (never a Save that does nothing)
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.goto(BASE + `#/calendar/month/${today}`); await page.waitForTimeout(2000);
  await page.locator('.cal-add, button:has-text("Add")').first().click(); await page.waitForTimeout(500);
  await page.fill('#cal-f-title', 'Something');
  await page.evaluate(() => { const n = document.querySelector('#cal-f-alert-n'); n.min = '5'; n.value = '1'; });
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(500);
  const said = (await page.locator('.cal-editor .fs-msg').innerText()).trim();
  ok(/could not be saved/.test(said) && /How many/.test(said), `a hidden field that is not right is named in the sheet ("${said}")`);
  await page.close();
}
await browser.close();
