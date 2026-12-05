// 4 Dec: each agent has its own time slot for routine work (docs/agent-jobs.md). Routines shows the times the
// jobs really run: a briefing moved 3 minutes off another agent's says so, and the agent managed rows word an
// agent's own minutes ("Every 15 minutes, from :05") rather than calling them hourly.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const job = (id, name, label, schedule) => ({ id, name, label, schedule, managed: true, active: true, last_run: '2026-12-04T03:20:10', last_ok: true });
await page.route('**/api/v2/agents/gary/routines', (r) => r.fulfill({ json: { routines: {
  briefing: { enabled: true, weekdays: '07:00', weekends: '09:00', runs: { weekdays: '07:03', weekends: '09:03' } },
  digest: { enabled: true, day: 0, time: '18:20' } } } }));
await page.route('**/api/v2/agents/gary/status', (r) => r.fulfill({ json: { jobs: [
  job('a1', 'mail-calendar', 'Look for dates in new email', '5,20,35,50 * * * *'),
  job('a2', 'noticeboard-check', 'Read the noticeboard', '*/10 * * * *'),
  job('a3', 'brain-index', 'Refresh the brain index', '50 * * * *'),
  job('a4', 'consolidate', 'Tidy the brain (nightly)', '20 3 * * *')],
  model: { name: 'qwen', local: true, up: true, paid_providers: [] }, budget: {}, reach: { allowed: [], blocked: [] } } }));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/agents/gary`); await page.waitForTimeout(2000);
const sum = await page.locator('.routine', { hasText: 'Morning briefing' }).locator('.routine-sum').textContent();
ok(sum === 'Weekdays 07:00 (sent 07:03), weekends 09:00 (sent 09:03)', `a moved briefing says when it is sent (${sum})`);
const dig = await page.locator('.routine', { hasText: 'Weekly digest' }).locator('.routine-sum').textContent();
ok(dig === 'Sundays 18:20', `the digest at its slot's time (${dig})`);
await page.locator('.routines-fold summary').tap(); await page.waitForTimeout(200);
const rows = await page.locator('.routines-fold .row-item').allInnerTexts();
const row = (label) => rows.find((r) => r.includes(label)) || '';
ok(row('dates in new email').includes('Every 15 minutes, from :05'), `own minutes in words (${row('dates in new email')})`);
ok(row('noticeboard').includes('Every 10 minutes'), `every 10 minutes (${row('noticeboard')})`);
ok(row('brain index').includes('Hourly at :50'), `hourly at its minute (${row('brain index')})`);
ok(row('Tidy the brain').includes('Daily 03:20'), `daily at its time (${row('Tidy the brain')})`);
// The briefing changed to another time: no "(sent …)" for a time it no longer runs at.
await page.locator('.routine', { hasText: 'Morning briefing' }).locator('.routine-open').tap(); await page.waitForTimeout(200);
const tf = page.locator('.routine', { hasText: 'Morning briefing' }).locator('input[type=time]').first();
await tf.fill('06:30'); await tf.dispatchEvent('change'); await page.waitForTimeout(400);
const after = await page.locator('.routine', { hasText: 'Morning briefing' }).locator('.routine-sum').textContent();
ok(after.startsWith('Weekdays 06:30, weekends 09:00 (sent 09:03)'), `a changed time drops its note (${after})`);
await page.screenshot({ path: process.argv[2] + '/routine_slots.png' });
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await browser.close();
