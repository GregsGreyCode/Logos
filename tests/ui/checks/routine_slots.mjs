// 4 Dec: each agent has its own time slot for routine work (docs/agent-jobs.md). Routines shows the times the jobs
// really run: a briefing moved 3 minutes off another agent's says so, and the built-in jobs word an agent's own minutes
// ("Every 15 minutes, from :05") rather than calling them hourly. (7 Dec: on the one Routines page, from
// GET /api/v2/routines; the built-in jobs are cards in the list.)
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const job = (id, name, label, schedule) => ({ id, name, label, schedule, managed: true, active: true, last_run: '2026-12-04T03:20:10', last_ok: true });
const seed = await (await fetch(`${BASE}/api/v2/routines`)).json();
const gary = seed.agents.find((a) => a.name === 'gary');
gary.timed = { paused: [], built_in: {
  briefing: { enabled: true, weekdays: '07:00', weekends: '09:00', runs: { weekdays: '07:03', weekends: '09:03' } },
  digest: { enabled: true, day: 0, time: '18:20' } },
jobs: [job('a1', 'mail-calendar', 'Look for dates in new email', '5,20,35,50 * * * *'),
  job('a2', 'noticeboard-check', 'Read the noticeboard', '*/10 * * * *'),
  job('a3', 'brain-index', 'Refresh the brain index', '50 * * * *'),
  job('a4', 'consolidate', 'Tidy the brain (nightly)', '20 3 * * *')] };
await page.route('**/api/v2/routines', (r) => r.fulfill({ json: { agents: [gary] } }));
await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card', { timeout: 10000 }); await page.waitForTimeout(300);
const card = (name) => page.locator('.rc-card', { has: page.locator('.rc-name', { hasText: name }) }).first();
const sum = await card('Morning briefing').locator('.rc-bit-trig').textContent();
ok(sum === 'Weekdays 07:00 (sent 07:03), weekends 09:00 (sent 09:03)', `a moved briefing says when it is sent (${sum})`);
const dig = await card('Weekly digest').locator('.rc-bit-trig').textContent();
ok(dig === 'Sundays 18:20', `the digest at its slot's time (${dig})`);
const when = async (label) => card(label).locator('.rc-bit-trig').textContent();
ok(await when('dates in new email') === 'Every 15 minutes, from :05', `own minutes in words (${await when('dates in new email')})`);
ok(await when('Read the noticeboard') === 'Every 10 minutes', 'every 10 minutes');
ok(await when('brain index') === 'Hourly at :50', 'hourly at its minute');
ok(await when('Tidy the brain') === 'Daily 03:20', 'daily at its time');
// The briefing changed to another time: no "(sent …)" for a time it no longer runs at.
await card('Morning briefing').locator('.rc-open').tap(); await page.waitForSelector('.form-sheet input[type=time]');
const tf = page.locator('.form-sheet input[type=time]').first();
await tf.fill('06:30'); await tf.dispatchEvent('input');
await page.locator('.form-sheet .fs-save').tap(); await page.waitForTimeout(500);
const after = await card('Morning briefing').locator('.rc-bit-trig').textContent();
ok(after.startsWith('Weekdays 06:30, weekends 09:00 (sent 09:03)'), `a changed time drops its note (${after})`);
await page.screenshot({ path: process.argv[2] + '/routine_slots.png' });
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await browser.close();
