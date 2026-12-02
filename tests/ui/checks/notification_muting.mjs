// Settings › Notifications (Greg, 30 Nov: "muting abilities in the app for different kinds of notifications"):
// each kind Alert / Quiet / Off, safety and blocked-agent kinds with Off greyed and the reason, the Agent
// conversations switches, and a pause of phone alerts. Phone and desktop.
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
const kinds = page.locator('section[aria-label="Kinds of notification"]');
ok(await kinds.isVisible(), 'a list of the kinds of notification');
const names = await kinds.locator('.notify-kind strong').allTextContents();
ok(names.includes('Messages from your agents') && names.includes('Homelab alerts') && names.includes('Logos updates'), `in plain words (${names.length}: ${names.slice(0, 3).join(', ')}…)`);
const agents = kinds.locator('.notify-kind[data-kind="agent_messages"]');
ok(await agents.locator('input[value="alert"]').isChecked(), 'Alert by default, as before');
await agents.locator('label', { hasText: 'Quiet' }).tap(); await page.waitForTimeout(400);
ok(puts.some((p) => p.notify_levels && p.notify_levels.agent_messages === 'quiet'), 'Quiet is saved with your login');
// At the house speaker (Greg, 2 Dec): Alert / Quiet / Off, Quiet by default, right after your agents' messages.
const atSpeaker = kinds.locator('.notify-kind[data-kind="speaker_chat"]');
ok(names.indexOf('At the house speaker') === names.indexOf('Messages from your agents') + 1, 'At the house speaker, after your agents\' messages');
ok(await atSpeaker.locator('input[value="quiet"]').isChecked() && await atSpeaker.locator('input').count() === 3
  && !(await atSpeaker.locator('input[value="off"]').isDisabled()), 'Alert / Quiet / Off, Quiet by default');
const atText = await atSpeaker.innerText();
ok(atText.includes('never alerts your phone (you were there)') && atText.includes('too late to be spoken') && atText.includes('it stays in the chat'),
  'says your own never alert you, except a late answer, and that Off leaves it in the chat');
await atSpeaker.locator('label', { hasText: 'Off' }).tap(); await page.waitForTimeout(400);
ok(puts.some((p) => p.notify_levels && p.notify_levels.speaker_chat === 'off' && p.notify_levels.agent_messages === 'quiet'), 'Off is saved, the earlier choice kept');
const speaker = kinds.locator('.notify-kind[data-kind="speaker"]');
ok(await speaker.locator('input[value="off"]').isDisabled(), 'a safety alert cannot be switched Off');
ok((await speaker.innerText()).includes('Cannot be turned off'), 'and says why');
ok(await kinds.locator('.notify-kind[data-kind="network"] input[value="off"]').isDisabled(), 'nor a site an agent is stuck on');
const brain = kinds.locator('.notify-kind[data-kind="brain"]');
ok(await brain.locator('input[value="alert"]').count() === 0 && await brain.locator('input[value="show"]').isChecked(), 'a kind that never reaches a phone: Show or Off');
await brain.locator('label', { hasText: 'Off' }).tap(); await page.waitForTimeout(400);
const last = puts.filter((p) => p.notify_levels).at(-1);
ok(last.notify_levels.brain === 'off' && last.notify_levels.agent_messages === 'quiet', 'Off saved, the earlier choice kept');
const convos = page.locator('section[aria-label="Agent conversations"]');
ok(await convos.locator('.notify-kind').count() === 4, 'Agent conversations: one row per kind');
ok((await convos.innerText()).includes('A request waiting on you always shows'), 'a request waiting on you always shows');
await convos.locator('.notify-kind[data-kind="fyi"] label', { hasText: 'Off' }).tap(); await page.waitForTimeout(400);
ok(puts.some((p) => JSON.stringify(p) === '{"conversations_off":["fyi"]}'), 'switching one off is saved');
const pause = page.locator('section[aria-label="Pause phone alerts"]');
await pause.locator('button', { hasText: 'For 1 hour' }).tap(); await page.waitForTimeout(400);
const until = puts.find((p) => 'notify_mute_until' in p);
ok(until && Math.abs(until.notify_mute_until - (Date.now() / 1000 + 3600)) < 60, 'Pause for 1 hour saves when it ends');
ok((await pause.innerText()).includes('Paused until') && await pause.locator('button', { hasText: 'Resume now' }).isVisible(), 'and says so, with Resume');
const fits = await page.$$eval('.notify-kind', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth + 0.5));
ok(fits, 'every row fits a phone');
ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'no sideways scroll');
await kinds.screenshot({ path: process.argv[2] + '/notification-muting-phone.png' });
await page.close();

page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(URL); await page.waitForTimeout(2000);
ok(await page.locator('.set-row[href="#/settings/notifications"]', { hasText: 'Notifications' }).count() === 1, 'desktop: the row in the Settings list');
const row = page.locator('.notify-kind[data-kind="agent_messages"]');
const [a, b] = await Promise.all([row.locator('.who').boundingBox(), row.locator('.notify-levels').boundingBox()]);
ok(b.x > a.x + a.width - 1 && Math.abs(a.y - b.y) < 40, 'desktop: the choices beside each kind');
await page.locator('.settings-body').screenshot({ path: process.argv[2] + '/notification-muting-desk.png' });
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
