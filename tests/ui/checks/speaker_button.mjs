// Settings › Speaker › The speaker's button (3 Dec: "long push to talk to Home … configurable for the household"):
// Press (fixed, said in words), Hold (talk to Home by default) and Double press (nothing by default), each one row of the
// settings shape; a choice is a dropdown on a desktop and a sheet on a phone, and is saved at once.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  page.on('pageerror', (e) => errs.push(e.message));
  const puts = [];
  page.on('request', (r) => { if (r.method() === 'PUT' && r.url().endsWith('/api/v2/speaker/button')) puts.push(r.postData() || ''); });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings/speaker`); await page.waitForTimeout(2500);
  const sec = page.locator('section[aria-label="The speaker’s button"]');
  ok(await sec.isVisible(), `${n}: the speaker's button has a group of its own on the Speaker page`);
  const titles = await sec.locator('.st-row .st-title').allTextContents();
  ok(JSON.stringify(titles) === JSON.stringify(['Press', 'Hold', 'Double press']), `${n}: Press, Hold, Double press (${titles})`);
  const press = sec.locator('.speaker-button-press');
  ok(/Stops what is playing/.test(await press.textContent()) && await press.locator('.st-control').count() === 0, `${n}: Press is fixed: said, with no control`);
  const hold = sec.locator('.speaker-button-hold');
  const dbl = sec.locator('.speaker-button-double');
  if (phone) {
    ok((await hold.locator('.st-pick-value').textContent()) === 'Talk to Household agent', `${n}: Hold talks to Home by default`);
    ok((await dbl.locator('.st-pick-value').textContent()) === 'Nothing', `${n}: a double press does nothing by default`);
  } else {
    ok(await hold.locator('select').inputValue() === 'household', `${n}: Hold talks to Home by default (a dropdown)`);
    ok(await dbl.locator('select').inputValue() === 'nothing', `${n}: a double press does nothing by default (a dropdown)`);
    const opts = await hold.locator('option').allTextContents();
    ok(JSON.stringify(opts) === JSON.stringify(['Talk to Household agent', "Talk to Greg's agent", 'Nothing']), `${n}: Hold: Home, another agent, or nothing (${opts})`);
  }
  const fits = await sec.evaluate((s) => [...s.querySelectorAll('.st-row')].every((r) => r.getBoundingClientRect().right <= innerWidth + 0.5));
  ok(fits, `${n}: every row fits the screen`);
  await sec.evaluate((s) => s.scrollIntoView({ block: 'center' })); await page.waitForTimeout(300);
  await page.screenshot({ path: `${OUT}/speaker-button-${n}.png` });          // the page as seen (a phone's tab bar stays)

  // A double press set to "Stop all timers": saved at once.
  if (phone) {
    await tap(dbl.locator('.st-pick')); await page.waitForTimeout(400);
    const sheet = page.locator('.pick-panel[aria-label="Double press"]');
    ok(await sheet.isVisible() && await sheet.locator('.st-option').count() === 3, `${n}: a sheet with the three choices, a quick command among them`);
    await page.screenshot({ path: `${OUT}/speaker-button-sheet-${n}.png` });
    await tap(sheet.locator('.st-option', { hasText: 'Stop all timers' })); await page.waitForTimeout(600);
  } else {
    await dbl.locator('select').selectOption('stop_timers'); await page.waitForTimeout(600);
  }
  ok(puts.some((p) => p.includes('"double":"stop_timers"')), `${n}: the choice is saved`);
  ok(/Saved\. Double press: Stop all timers\./.test(await sec.textContent()), `${n}: and says so`);
  ok(/every timer of the household/.test(await dbl.locator('.st-short').textContent()), `${n}: the row's short line follows the choice`);
  // Back as it was, for the next run.
  await page.evaluate(() => fetch('/api/v2/speaker/button', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ double: 'nothing' }) }));
  await page.close();
}
// Several households (4 Dec): the speaker belongs to one, and the group says which; another household's people get
// nothing (403), so the group stays hidden.
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on('pageerror', (e) => errs.push(e.message));
  const base = await (await fetch(`http://127.0.0.1:${process.env.PORT || 8779}/api/v2/speaker/button`)).json();
  await page.route('**/api/v2/speaker/button', (r) => r.fulfill({ json: { ...base, several: true, household_name: 'The Rivers', can_change: false } }));
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings/speaker`); await page.waitForTimeout(2500);
  const sec = page.locator('section[aria-label="The speaker’s button"]');
  ok(/It belongs to The Rivers\./.test(await sec.locator('.st-hnote').textContent()), 'several households: whose speaker it is');
  ok(/Only your household’s admin changes it/.test(await sec.locator('.speaker-button-hold').textContent()), 'several households: not its admin: no control');
  await page.unroute('**/api/v2/speaker/button');
  await page.route('**/api/v2/speaker/button', (r) => r.fulfill({ status: 403, json: { error: 'not_your_speaker', message: 'The house speaker belongs to another household.' } }));
  await page.reload(); await page.waitForTimeout(2500);
  ok(await page.locator('section[aria-label="The speaker’s button"]').isHidden(), 'another household: the group is not shown');
  await page.close();
}
ok(errs.length === 0, `no page errors (${errs.slice(0, 2).join(' | ')})`);
await browser.close();
