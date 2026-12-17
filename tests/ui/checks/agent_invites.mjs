// 13 Dec (clean install): a new person's chat with their own agent waited at the top of Chats as "sam-agent" with Join,
// though docs/people.md says it is in their chats. Their own agent's home room is now joined by itself; another
// agent's invitation still waits, named by the agent, never by its account.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [tag, size] of [['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true }], ['desktop', { viewport: { width: 1280, height: 860 } }]]) {
  const ctx = await browser.newContext(size);
  await ctx.addInitScript(() => { try { localStorage.setItem('fake.agentInvites', '1'); } catch (e) { /* about:blank */ } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  // Gary's own agent (not shared) has the chat it made with him as its home room.
  await page.route('**/api/v2/agents', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    d.agents = d.agents.map((a) => (a.name === 'gary' ? { ...a, shared: false, home_room: '!own:test' } : a));
    return r.fulfill({ response: res, json: d });
  });
  await page.goto(`${BASE}/#/chat`); await page.waitForTimeout(2500);
  await page.locator('.void-tab-groups').click({ timeout: 1500 }).catch(() => {}); await page.waitForTimeout(400);   // the Groups tab, where the list is tabbed
  const joined = await page.evaluate(() => window.__mx.joined || []);
  ok(joined.includes('!own:test'), `${tag}: their own agent's chat is joined by itself (${JSON.stringify(joined)})`);
  ok(!joined.includes('!hhdm:test'), `${tag}: another agent's invitation is not`);
  const cards = page.locator('.void-group.invite');
  const names = await cards.locator('.void-group-name').allInnerTexts();
  ok(JSON.stringify(names) === JSON.stringify(['Holiday planning', 'Household agent']),
    `${tag}: a group keeps its name; the agent's unnamed chat is named by the agent (${names.join(' | ')})`);
  ok(!/household-agent|gary-agent/.test(await page.locator('.void-groups').innerText()), `${tag}: no agent account names shown`);
  await page.screenshot({ path: `${process.argv[2] || '.'}/agent-invites-${tag}.png` });
  ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
