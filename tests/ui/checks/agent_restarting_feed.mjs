// 14 Dec: an agent Logos is restarting is a labelled update (not a problem, not under Needs you); an outage that is
// over is one history line; an agent really down stays a problem.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const now = Date.now() / 1000;
await page.route('**/api/v2/notifications', async (route) => { const r = await route.fetch(); const d = await r.json();
  d.items = d.items.filter((i) => !String(i.kind).startsWith('agent'));
  d.items.unshift(
    { id: 'restarting:gary', kind: 'agent_restarting', type: 'update', ts: now - 30, agent: 'gary', title: "Gary's agent is restarting for an update", text: 'It answers again in a minute or so.', link: '#/agents/gary/settings' },
    { id: 'outage:sam:1', kind: 'agent_outage', type: 'update', ts: now - 900, agent: 'sam', title: "Sam's agent was not running 18:13–18:14 (update)", text: 'It is back.', link: '#/agents/sam/settings' },
    { id: 'down:juno', kind: 'agent_down', type: 'problem', ts: now, agent: 'juno', title: 'Juno is not running', text: 'It cannot answer or run its jobs.', link: '#/agents/juno/settings' });
  await route.fulfill({ json: d }); });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/noticeboard`); await page.waitForTimeout(2200);
const needs = await page.locator('section[aria-label="Needs you"] .feed-item').allInnerTexts();
ok(needs.some((t) => t.includes('Juno is not running')), 'an agent that is really down is under Needs you');
ok(!needs.some((t) => t.includes('restarting for an update') || t.includes('was not running')), 'a planned restart and an old outage are not');
ok(await page.locator('.feed-item.type-update', { hasText: 'restarting for an update' }).count() === 1, 'the restart shows as an update');
ok(await page.locator('.feed-item.type-update', { hasText: 'was not running 18:13' }).count() === 1, 'the outage shows as one history line');
ok(await page.locator('.feed-item.type-problem', { hasText: 'restarting' }).count() === 0, 'nothing says problem for the restart');
await browser.close();
