// 16 Dec: an agent restarted by a Logos update is not in Notifications while it is back in time (the server leaves
// it out); still down after that it is a problem with its reason; history lines from before (an "(update)" line)
// still show without breaking the page.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const now = Date.now() / 1000;
await page.route('**/api/v2/notifications', async (route) => { const r = await route.fetch(); const d = await r.json();
  d.items = d.items.filter((i) => !String(i.kind).startsWith('agent'));
  d.items.unshift(
    { id: 'down:juno', kind: 'agent_down', type: 'problem', ts: now, agent: 'juno', title: 'Juno is not running', text: 'It did not come back after the Logos update. The Household Admin can start it again.', link: '#/agents/juno/settings' },
    { id: 'outage:sam:1', kind: 'agent_outage', type: 'update', ts: now - 900, agent: 'sam', title: 'Sam was not running 03:20–03:21 (update)', text: 'It is back.', link: '#/agents/sam/settings' });
  await route.fulfill({ json: d }); });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/noticeboard`); await page.waitForTimeout(2200);
const needs = await page.locator('section[aria-label="Needs you"] .feed-item').allInnerTexts();
ok(needs.some((t) => t.includes('Juno is not running') && t.includes('after the Logos update')), 'an agent not back after an update is a problem, with why');
ok(await page.locator('.feed-item.type-update', { hasText: '(update)' }).count() === 1, 'an older "(update)" history line still shows as one row');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
