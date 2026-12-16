// Settings › Speaker › Versions: each house speaker's firmware version, the Logos integration's version, a waiting
// update (a link to its release notes, never a button), official firmware, an integration too old to say, and nothing
// at all when there are no speakers or Home Assistant is not set up. The answers are stubbed here.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/#/settings/speaker`;
const RELEASE = 'https://github.com/example/logos-voice-pe/releases/tag/v0.7.0';
const sp = (o) => ({ name: 'Speaker', status: 'ok', logos_firmware: true, version: '0.6.0', update_available: false, installing: false, latest: '0.6.0', release_url: null, ...o });

async function open(phone, body, status = 200) {
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/voice/speaker-versions*', (r) => r.fulfill({ status, json: body }));
  await page.goto(URL); await page.waitForTimeout(2200);
  return page;
}
const GROUP = 'section[aria-label="Versions"]';

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  // Up to date, and the integration's own version.
  let page = await open(phone, { state: 'ok', integration: '0.6.0', speakers: [sp({ name: 'Speaker 1' }), sp({ name: 'Speaker 2', version: '0.6.0' })] });
  let sec = page.locator(GROUP);
  ok(await sec.isVisible(), `${n}: Versions is a group on the Speaker page`);
  const titles = await sec.locator('.st-row .st-title').allTextContents();
  ok(JSON.stringify(titles) === JSON.stringify(['Speaker 1', 'Speaker 2', 'Home Assistant integration']), `${n}: a row per speaker, then the integration (${titles})`);
  ok((await sec.locator('.speaker-version').first().locator('.st-value').textContent()).trim() === '0.6.0', `${n}: up to date: just the version`);
  ok((await sec.locator('.speaker-version-integration .st-value').textContent()).trim() === '0.6.0', `${n}: the integration's version`);
  ok(await sec.getByText('Update available').count() === 0 && await sec.locator('a').count() === 0, `${n}: nothing waiting: no marker, no link`);
  const fits = await sec.evaluate((s) => [...s.querySelectorAll('.st-row')].every((r) => r.getBoundingClientRect().right <= innerWidth + 0.5));
  ok(fits, `${n}: every row fits the screen`);
  await sec.evaluate((s) => s.scrollIntoView({ block: 'center' })); await page.waitForTimeout(300);
  await page.screenshot({ path: `${process.env.OUT || 'out'}/speaker-versions-${n}.png` });
  await page.close();

  // An update waiting: both versions, a marker, a link that opens elsewhere, and no way to install it from here.
  page = await open(phone, { state: 'ok', integration: '0.6.0', speakers: [
    sp({ name: 'Speaker 1', update_available: true, latest: '0.7.0', release_url: RELEASE }),
    sp({ name: 'Speaker 2', update_available: true, latest: '0.7.0', release_url: 'https://evil.example/x' }),
    sp({ name: 'Speaker 3', update_available: true, installing: true, latest: '0.7.0', release_url: RELEASE })] });
  sec = page.locator(GROUP);
  const rows = sec.locator('.speaker-version');
  ok((await rows.nth(0).locator('.st-value').textContent()).trim() === '0.6.0 → 0.7.0', `${n}: an update waiting: from and to`);
  ok(/Update available/.test(await rows.nth(0).textContent()), `${n}: marked "Update available"`);
  const a = rows.nth(0).locator('a');
  ok(await a.getAttribute('href') === RELEASE && await a.getAttribute('target') === '_blank' && /noopener/.test(await a.getAttribute('rel')), `${n}: it links to the release in a new tab`);
  ok(await rows.nth(1).locator('a').count() === 0, `${n}: a link that is not on GitHub is not offered`);
  ok((await rows.nth(2).locator('.st-value').textContent()).trim() === 'Updating…' && !/Update available/.test(await rows.nth(2).textContent()), `${n}: installing: "Updating…"`);
  ok(await sec.locator('button').count() === 0, `${n}: no install button`);
  await page.close();

  // Official firmware and a speaker that does not answer.
  page = await open(phone, { state: 'ok', integration: '0.6.0', speakers: [
    sp({ name: 'Speaker 1', status: 'no_firmware', logos_firmware: false, version: null, latest: null }),
    sp({ name: 'Speaker 2', status: 'unavailable', logos_firmware: false, version: null, latest: null })] });
  sec = page.locator(GROUP);
  const vals = await sec.locator('.speaker-version .st-value').allTextContents();
  ok(JSON.stringify(vals.map((v) => v.trim())) === JSON.stringify(['Official firmware', 'Not reachable']), `${n}: official firmware, not reachable (${vals})`);
  await page.close();

  // An integration older than the service: one line, and nothing else.
  page = await open(phone, { state: 'old_integration', integration: null, speakers: [] });
  sec = page.locator(GROUP);
  ok(await sec.isVisible() && (await sec.locator('.st-row').count()) === 1
    && /Update the Logos integration in Home Assistant to see versions/.test(await sec.textContent()), `${n}: an old integration: one row says to update it`);
  await page.close();

  // No speakers, no Home Assistant, an error, or not allowed: no group.
  for (const [what, body, status] of [['no speakers', { state: 'no_speakers', integration: null, speakers: [] }, 200],
    ['no Home Assistant', { state: 'no_home_assistant', integration: null, speakers: [] }, 200],
    ['an error', { state: 'error', integration: null, speakers: [] }, 200],
    ['not an admin', { error: 'admin_only' }, 403]]) {
    page = await open(phone, body, status);
    ok(await page.locator(GROUP).isHidden(), `${n}: ${what}: no Versions group`);
    await page.close();
  }
}
ok(errs.length === 0, `no page errors (${errs.slice(0, 2).join(' | ')})`);
await browser.close();
