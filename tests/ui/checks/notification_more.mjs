// Settings › Notifications, second round (30 Nov): calendar suggestions and birthdays, problems and homelab
// alerts that may alert the phone (Quiet by default), one line per homelab widget reached from its Alerts… link in
// Home › Edit, and your morning's time for "Until tomorrow morning".
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];

let page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
page.on('pageerror', (e) => errs.push(e.message));
const puts = []; page.on('request', (r) => { if (r.method() === 'PUT' && r.url().includes('/me/prefs')) puts.push(JSON.parse(r.postData())); });
await page.goto(`${BASE}/#/settings/notifications`); await page.waitForTimeout(2000);
const kinds = page.locator('.settings-body');           // the kinds, in a few groups (3 Dec)
const row = (k) => kinds.locator(`.notify-kind[data-kind="${k}"]`);
// Each kind's choice is its row's value; on a phone it opens a sheet of the options (2 Dec).
const value = (k) => row(k).locator('.st-pick').getAttribute('data-value');
async function options(k) {
  await row(k).locator('.st-pick').tap(); await page.waitForTimeout(300);
  return page.locator('.pick-panel .st-option input').evaluateAll((els) => els.map((e) => e.value));
}
ok(await value('calendar_suggestions') === 'alert', 'Calendar suggestions: Alert by default');
ok(await value('birthdays') === 'quiet', 'Birthdays: Quiet by default');
const probs = await options('agent_problems');
await page.keyboard.press('Escape'); await page.waitForTimeout(200);
ok(await value('agent_problems') === 'quiet' && probs.includes('alert'), 'Problems with an agent: may alert now, Quiet (as before) by default');
ok(await row('homelab').locator('.st-pick, input').count() === 0, 'Homelab alerts: a heading over its widgets');
ok(await row('widget:services').isVisible() && await row('widget:backups').isVisible(), 'one line per widget that can raise a problem');
await options('widget:services');
await page.locator('.pick-panel .st-option:has(input[value="alert"])').tap(); await page.waitForTimeout(400);
ok(puts.some((p) => p.notify_levels && p.notify_levels['widget:services'] === 'alert' && p.notify_levels.homelab === 'quiet'),
  'a widget\'s Alert is saved with your login, on its own line');
const pause = page.locator('section[aria-label="Pause phone alerts"]');
// One row (3 Dec): "Your morning starts at · 07:00 ›", its two times in a sheet.
ok(/07:00/.test(await pause.locator('.notify-morning-pick').textContent()), 'one row for the morning, with its time');
await pause.locator('.notify-morning-pick').tap(); await page.waitForTimeout(400);
const times = page.locator('.pick-panel');
const wd = times.locator('input[type="time"][data-which="weekday"]'), we = times.locator('input[type="time"][data-which="weekend"]');
ok(await times.locator('label', { hasText: 'Weekdays' }).count() === 1 && await times.locator('label', { hasText: 'Weekends' }).count() === 1,
  'two times: Weekdays and Weekends');
ok(await wd.inputValue() === '07:00' && await we.inputValue() === '07:00', 'both 07:00 unless you change them');
await wd.fill('06:40'); await wd.dispatchEvent('change');
await we.fill('09:10'); await we.dispatchEvent('change'); await page.waitForTimeout(400);
ok(puts.some((p) => p.morning_time === '06:40') && puts.some((p) => p.morning_time_weekend === '09:10'), 'each saved with your login');
await times.locator('.pick-close').tap(); await page.waitForTimeout(300);
ok(/06:40 · 09:10/.test(await pause.locator('.notify-morning-pick').textContent()), 'and the row says both');
await pause.locator('.notify-pause .st-pick').tap(); await page.waitForTimeout(300);
await page.locator('.pick-panel .st-option:has(input[value="morning"])').tap(); await page.waitForTimeout(400);
const until = puts.find((p) => 'notify_mute_until' in p);
const d = until && new Date(until.notify_mute_until * 1000);
const want = d && ((d.getDay() === 0 || d.getDay() === 6) ? [9, 10] : [6, 40]);
ok(d && d > new Date() && d - new Date() < 36 * 3600e3 && d.getHours() === want[0] && d.getMinutes() === want[1],
  `"Until tomorrow morning" ends at that day's morning (${d && d.toString().slice(0, 21)})`);
// 7 Dec review: its option says that morning's time (a weekend's on a Friday night), and stays chosen.
await pause.locator('.notify-pause .st-pick').tap(); await page.waitForTimeout(300);
const mOpt = page.locator('.pick-panel .st-option:has(input[value="morning"])');
const wantAt = want && want.map((x) => String(x).padStart(2, '0')).join(':');
ok((await mOpt.innerText()).includes(`Until ${wantAt}`) && await mOpt.locator('input').isChecked(), `the option says ${wantAt} and is the one chosen`);
await page.keyboard.press('Escape'); await page.waitForTimeout(200);
const morn = await page.evaluate(async () => {
  const { morning } = await import('/ui/settings.js');
  const t = { weekday: '06:40', weekend: '09:10' };
  const at = (s) => new Date(morning(t, new Date(s)) * 1000).toString().slice(0, 21);
  return [at('2026-12-04T22:00'), at('2026-12-06T22:00'), at('2026-12-05T02:00')];
});
ok(JSON.stringify(morn) === JSON.stringify(['Sat Dec 05 2026 09:10', 'Mon Dec 07 2026 06:40', 'Sat Dec 05 2026 09:10']),
  `Friday night: Saturday's; Sunday night: Monday's; 2 am Saturday: that morning (${morn.join(' | ')})`);
const bd = kinds.locator('.notify-kind[data-kind="birthdays"]');
await bd.locator('.st-info').tap(); await page.waitForTimeout(200);
ok((await bd.innerText()).includes('Shown in Notifications; your phone stays quiet'), 'Birthdays says (behind its ⓘ) that Quiet keeps the phone quiet');
ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'no sideways scroll');
await page.locator('section[aria-label="Pause phone alerts"]').screenshot({ path: process.argv[2] + '/notification-morning.png' });
await page.close();

// From the widget: #/settings/notifications/<widget> opens the page with that widget's line in view.
page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/#/settings/notifications/backups`); await page.waitForTimeout(2200);
const target = page.locator('.notify-kind[data-widget="backups"]');
const box = await target.boundingBox();
ok(box && box.y >= 0 && box.y + box.height <= 915, 'a widget\'s link lands with its line on screen');
ok(await target.evaluate((e) => e.classList.contains('notify-focus')), 'and marks it');
await target.screenshot({ path: process.argv[2] + '/notification-widget-line.png' });
await page.close();

// Home › Edit: an Alerts… link on each widget that can raise a problem, and on no other.
page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => errs.push(e.message));
await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
  me.prefs.widgets = ['services', 'bookmarks', 'weather']; me.prefs.widgets_v2 = true; await r.fulfill({ json: me }); });
await page.route('**/api/v2/widgets', (r) => r.fulfill({ json: { widgets: [
  { id: 'services', name: 'Services', who: 'home', refresh: 60, set_up: true, can_set_up: true, alerts: true, about: '', fields: [] },
  { id: 'bookmarks', name: 'Bookmarks', who: 'home', refresh: 3600, set_up: true, can_set_up: true, alerts: false, about: '', fields: [] }] } }));
await page.route('**/api/v2/widgets/services', (r) => r.fulfill({ json: { state: 'ok', summary: 'All up', at: Date.now() / 1000, items: [] } }));
await page.route('**/api/v2/widgets/bookmarks', (r) => r.fulfill({ json: { state: 'ok', at: Date.now() / 1000, items: [] } }));
await page.goto(`${BASE}/#/home`); await page.waitForTimeout(2500);
await page.locator('.home-edit-link:visible, .home-edit-foot:visible').click(); await page.waitForTimeout(500);
const link = page.locator('.home-widget[data-widget="services"] .widget-alerts');
ok(await link.count() === 1 && (await link.getAttribute('href')) === '#/settings/notifications/services', 'Services has Alerts… to its line');
ok(await page.locator('.home-widget[data-widget="bookmarks"] .widget-alerts').count() === 0, 'Bookmarks has none');
await link.click(); await page.waitForTimeout(2000);
ok(page.url().endsWith('#/settings/notifications/services') && await page.locator('.notify-kind[data-widget="services"].notify-focus').count() === 1,
  'and it opens Settings › Notifications at that widget');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
