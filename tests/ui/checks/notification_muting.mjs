// Settings › Notifications (30 Nov: "muting abilities in the app for different kinds of notifications"):
// each kind Alert / Quiet / Off (a dropdown on a desktop, a sheet on a phone, 2 Dec), safety and blocked-agent kinds with no
// Off and the reason in view, the Agent conversations switches, and a pause of phone alerts. Phone and desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/#/settings/notifications`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];

let page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
page.on('pageerror', (e) => errs.push(e.message));
const puts = []; page.on('request', (r) => { if (r.method() === 'PUT' && r.url().includes('/me/prefs')) puts.push(JSON.parse(r.postData())); });
await page.goto(URL); await page.waitForTimeout(2000);
ok((await page.locator('#screen-name').textContent()) === 'Notifications', 'the page is called Notifications');
{
  // 13 Dec (density): the longest Settings page on a phone, about 2,200 px at most with the fake data (it was 3,527).
  const tall = await page.evaluate(() => Math.max(document.documentElement.scrollHeight, ...[...document.querySelectorAll('*')].filter((e) => e.scrollHeight > e.clientHeight + 50 && /auto|scroll/.test(getComputedStyle(e).overflowY)).map((e) => e.scrollHeight)));
  ok(tall < 2250, `phone: Settings › Notifications scrolls ${tall} px (under 2,250)`);
}
const kinds = page.locator('.settings-body');           // the kinds, in a few groups (3 Dec)
ok(await page.locator('.notify-kinds-group').count() >= 3 && await page.locator('.notify-kinds-group').first().isVisible(), 'the kinds of notification, in a few groups');
const names = await kinds.locator('.notify-kind .st-title').allTextContents();
ok(names.includes('Messages from your agents') && names.includes('Homelab alerts') && names.includes('Logos updates'), `in plain words (${names.length}: ${names.slice(0, 3).join(', ')}…)`);
// A choice on a phone (2 Dec: no pills in Settings): the row shows its value; tapping it opens a sheet of the
// options, each with a short line, the current one ticked; picking one saves and closes it.
const value = (r) => r.locator('.st-pick').getAttribute('data-value');
async function pick(r, label) {
  await r.locator('.st-pick').tap(); await page.waitForTimeout(300);
  const sheet = page.locator('.pick-panel');
  const opts = await sheet.locator('.st-option strong').allTextContents();
  await sheet.locator('.st-option', { has: page.locator('strong', { hasText: new RegExp(`^${label}$`) }) }).tap(); await page.waitForTimeout(400);
  return opts;
}
const agents = kinds.locator('.notify-kind[data-kind="agent_messages"]');
ok(await value(agents) === 'alert' && (await agents.locator('.st-pick').innerText()).includes('Alert'), 'Alert by default, as before, shown as the row\'s value');
await agents.locator('.st-pick').tap(); await page.waitForTimeout(300);
const sheetNow = page.locator('.pick-panel');
ok(await sheetNow.isVisible() && await sheetNow.locator('.st-option').count() === 3 && await sheetNow.locator('.st-option input:checked').getAttribute('value') === 'alert'
  && /no phone alert/.test(await sheetNow.innerText()), 'tapping it opens a sheet: Alert, Quiet, Off with a short line each, the current one ticked');
await sheetNow.locator('.st-option:has(input[value="quiet"])').tap(); await page.waitForTimeout(400);
ok(puts.some((p) => p.notify_levels && p.notify_levels.agent_messages === 'quiet') && await value(agents) === 'quiet' && !(await page.locator('.pick-panel').count()),
  'Quiet is saved with your login, and the sheet closes');
ok(await page.evaluate(() => document.activeElement && document.activeElement.classList.contains('st-pick')), 'the focus goes back to the row\'s value');
// At the house speaker (2 Dec): Alert / Quiet / Off, Quiet by default, right after your agents' messages.
const atSpeaker = kinds.locator('.notify-kind[data-kind="speaker_chat"]');
ok(names.indexOf('At the house speaker') === names.indexOf('Messages from your agents') + 1, 'At the house speaker, after your agents\' messages');
ok(await value(atSpeaker) === 'quiet', 'Quiet by default');
ok(!(await atSpeaker.innerText()).includes('too late to be spoken'), 'one short line in view; the rest behind ⓘ');
await atSpeaker.locator('.st-info').tap(); await page.waitForTimeout(200);
const atText = await atSpeaker.innerText();
ok(atText.includes('never alerts your phone (you were there)') && atText.includes('too late to be spoken') && atText.includes('it stays in the chat'),
  'ⓘ says your own never alert you, except a late answer, and that Off leaves it in the chat');
const atOpts = await pick(atSpeaker, 'Off');
ok(JSON.stringify(atOpts) === '["Alert","Quiet","Off"]', `Alert / Quiet / Off (${atOpts})`);
ok(puts.some((p) => p.notify_levels && p.notify_levels.speaker_chat === 'off' && p.notify_levels.agent_messages === 'quiet'), 'Off is saved, the earlier choice kept');
// The kinds that cannot be turned off, and the rarer ones, are behind "More kinds" (13 Dec); one "Always on" line names them.
ok(/requests/.test(await page.locator('.notify-always-row').innerText()) && !(await kinds.locator('.notify-kind[data-kind="speaker"]').isVisible()), 'the always-on kinds are one line, their rows folded');
await page.locator('.st-fold', { hasText: 'More kinds' }).tap(); await page.waitForTimeout(300);
const speaker = kinds.locator('.notify-kind[data-kind="speaker"]');
const spOpts = await pick(speaker, 'Quiet');
ok(JSON.stringify(spOpts) === '["Alert","Quiet"]', `a safety alert offers no Off (${spOpts})`);
ok((await speaker.innerText()).includes('Cannot be turned off') && await speaker.locator('.st-keep').isVisible(), 'and says why, always in view');
await pick(kinds.locator('.notify-kind[data-kind="network"]'), 'Alert').then((o) => ok(!o.includes('Off'), 'nor a site an agent is stuck on'));
const brain = kinds.locator('.notify-kind[data-kind="brain"]');
const brainSw = brain.locator('input[role="switch"]');
ok(await brainSw.count() === 1 && await brainSw.isChecked(), 'a kind that never reaches a phone: Show or Off, as a switch (on)');
await brain.locator('.switch').tap(); await page.waitForTimeout(400);
const last = puts.filter((p) => p.notify_levels).at(-1);
ok(last.notify_levels.brain === 'off' && last.notify_levels.agent_messages === 'quiet', 'Off saved, the earlier choice kept');
const convos = page.locator('section[aria-label="Agent conversations"]');
ok(await convos.locator('.notify-kind').count() === 4, 'Agent conversations: one row per kind');
ok((await convos.innerText()).includes('A request waiting on you always shows'), 'a request waiting on you always shows');
await convos.locator('.notify-kind[data-kind="fyi"] .switch').tap(); await page.waitForTimeout(400);
ok(puts.some((p) => JSON.stringify(p) === '{"conversations_off":["fyi"]}'), 'switching one off is saved');
// On screen: what an update does, the row's value opening a sheet. Where messages appear is for a computer only.
ok(await page.locator('.notify-on-screen .note-corner-row').isHidden(), 'On screen: Where messages appear is not shown on a phone');
const reloadRow = page.locator('.notify-on-screen .update-reload-row');
await reloadRow.locator('.st-pick').tap(); await page.waitForTimeout(300);
await page.locator('.pick-panel .st-option:has(input[value="auto"])').tap(); await page.waitForTimeout(400);
ok(puts.some((p) => JSON.stringify(p) === '{"update_reload":"auto"}'), 'When Logos has been updated: Reload by itself, saved');
const pause = page.locator('section[aria-label="Pause phone alerts"]');
// One row (3 Dec: no pills): Off / For 1 hour / Until tomorrow morning, in a sheet on a phone.
await pause.locator('.notify-pause .st-pick').tap(); await page.waitForTimeout(300);
await page.locator('.pick-panel .st-option:has(input[value="hour"])').tap(); await page.waitForTimeout(400);
const until = puts.find((p) => 'notify_mute_until' in p);
ok(until && Math.abs(until.notify_mute_until - (Date.now() / 1000 + 3600)) < 60, 'Pause for 1 hour saves when it ends');
await pause.locator('.notify-pause .st-pick').tap(); await page.waitForTimeout(300);
ok((await pause.innerText()).includes('Paused until') && await page.locator('.pick-panel .st-option', { hasText: 'Resume now' }).isVisible(), 'and says so, with Resume');
await page.locator('.pick-panel .st-option:has(input[value="off"])').tap(); await page.waitForTimeout(400);
ok(puts.at(-1).notify_mute_until === 0 && !(await pause.innerText()).includes('Paused until'), 'Resume now: alerts again');
const fits = await page.$$eval('.notify-kind', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth + 0.5));
ok(fits, 'every row fits a phone');
ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'no sideways scroll');
await kinds.screenshot({ path: process.argv[2] + '/notification-muting-phone.png' });
await page.close();

page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(URL); await page.waitForTimeout(2000);
ok(await page.locator('.set-row[href="#/settings/notifications"]', { hasText: 'Notifications' }).count() === 1, 'desktop: the row in the Settings list');
const dPuts = []; page.on('request', (r) => { if (r.method() === 'PUT' && r.url().includes('/me/prefs')) dPuts.push(JSON.parse(r.postData())); });
const cornerSel = page.locator('.notify-on-screen .note-corner-row select.st-select');
ok(await cornerSel.isVisible() && await cornerSel.locator('option').count() === 4, 'desktop: On screen has Where messages appear, its four corners');
await cornerSel.selectOption('bl'); await page.waitForTimeout(400);
ok(dPuts.some((p) => JSON.stringify(p) === '{"notice_corner":"bl"}'), 'desktop: Bottom left saved');
const row = page.locator('.notify-kind[data-kind="agent_messages"]');
const [a, b] = await Promise.all([row.locator('.st-text').boundingBox(), row.locator('select.st-select').boundingBox()]);
ok(b.x > a.x + a.width - 1 && Math.abs(a.y - b.y) < 40, 'desktop: a dropdown beside each kind ("Title …… [Alert ▾]")');
const widths = await page.$$eval('.notify-kind select.st-select:not(.st-fold-body *)', (els) => [...new Set(els.map((e) => Math.round(e.getBoundingClientRect().width)))]);
ok(widths.length === 1, `desktop: every dropdown the same width (${widths})`);
await row.locator('select').selectOption('quiet'); await page.waitForTimeout(400);
ok(await row.locator('select').inputValue() === 'quiet', 'desktop: choosing in the dropdown saves at once');
await page.locator('.st-fold', { hasText: 'More kinds' }).click(); await page.waitForTimeout(200);
ok(JSON.stringify(await page.locator('.notify-kind[data-kind="requests"] select option').allTextContents()) === '["Alert","Quiet"]'
  && await page.locator('.notify-kind[data-kind="requests"] .st-keep').isVisible(), 'desktop: a locked kind offers only what it allows, the reason in view');
await page.locator('.settings-body').screenshot({ path: process.argv[2] + '/notification-muting-desk.png' });
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
