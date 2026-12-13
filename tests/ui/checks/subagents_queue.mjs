// Sub-agents in the model's queue (9 Dec, docs/subagents.md): a child run's requests are a kind of their own. On the
// Models page a row and a chip say "<agent> › sub-agent" (with the names) or "Sub-agent" (without), and Stop works on
// them; on the agent's Activity page "Now" says so in words and the chip says "Sub-agent".
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const post = (b) => fetch(`${BASE}/__queue`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }).then((r) => r.json());
const now = Math.floor(Date.now() / 1000);
const sub = (id, more) => ({ id, key: id, who: 'sub', agent: 'Alex', est_tokens: 3000, ...more });
const queue = {
  running: [sub(21, { seconds: 14, phase: 'thinking', waited_s: 2 })],
  waiting: [{ id: 22, key: 22, who: 'person', agent: 'Sam', seconds: 4, est_tokens: 9000 }, sub(23, { seconds: 9 })],
  recent: [{ key: 20, who: 'sub', agent: 'Alex', ended: now - 30, seconds: 6, first_s: 1, waited_s: 0, status: 200 }],
};
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [label, opts] of [['desktop', { viewport: { width: 1280, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await post({ reset: true }); await post({ set: queue });
  await page.goto(`${BASE}/#/models/live`); await page.waitForSelector('.mdq-run');
  const mq = page.locator('.mdq-section');
  ok(/^Alex › sub-agent · thinking/.test(await mq.locator('.mdq-run .w-name').textContent()), `${label}: the running row says whose sub-agent it is`);
  ok((await mq.locator('.mdq-wait .w-name').allTextContents()).join('|') === 'Sam · a message|Alex › sub-agent', `${label}: in line it stands behind a person's message`);
  ok(/Alex › sub-agent/.test(await mq.locator('.mdq-done .w-name').first().textContent()), `${label}: and in Lately`);
  ok(await mq.locator('.mdp-run .mdp-chip.sub.run').count() === 1 && /Alex › sub-agent/.test(await mq.locator('.mdp-run .mdp-who').textContent())
    && await mq.locator('.mdp-wait .mdp-chip.sub').count() === 1 && await mq.locator('.mdp-run').getAttribute('data-tone') === 'sub', `${label}: the picture has it as a chip of its own kind`);
  const tone = (sel) => mq.locator(sel).first().evaluate((el) => getComputedStyle(el).getPropertyValue('--c'));
  ok(await tone('.mdp-wait .mdp-chip.sub') !== await tone('.mdp-wait .mdp-chip.msg'), `${label}: in a colour that is not a message's`);
  await mq.screenshot({ path: `${OUT}/subagents-queue-${label}.png` });
  // Stop: the one waiting, then the one running.
  ok(await mq.locator('.mdq-stop').count() === 3, `${label}: Stop on each of them`);
  await mq.locator('.mdq-wait').nth(1).getByRole('button', { name: 'Stop Alex › sub-agent' }).click(); await page.waitForTimeout(400);
  ok(/Stop this request\?/.test(await page.evaluate(() => document.body.innerText)), `${label}: Stop asks first`);
  await page.getByRole('button', { name: 'Stop', exact: true }).last().click(); await page.waitForTimeout(700);
  await mq.locator('.mdq-run').getByRole('button', { name: 'Stop Alex › sub-agent' }).click(); await page.waitForTimeout(400);
  await page.getByRole('button', { name: 'Stop', exact: true }).last().click(); await page.waitForTimeout(700);
  ok(JSON.stringify((await post({})).stopped) === '[23,21]', `${label}: both ids were sent`);
  ok(await mq.locator('.mdq-run').count() === 0 && (await mq.locator('.mdq-wait .w-name').allTextContents()).join('|') === 'Sam · a message', `${label}: and they are gone from the card`);
  // Without the names (someone who does not manage the models): the kind only.
  await post({ reset: true }); await post({ set: { names: false, can_stop: false, running: queue.running.map(({ agent, id, ...r }) => r), waiting: [], recent: [] } });
  await page.reload(); await page.waitForSelector('.mdq-run');
  ok(/^Sub-agent · thinking/.test(await mq.locator('.mdq-run .w-name').textContent()) && (await mq.locator('.mdp-run .mdp-who').textContent()) === 'Sub-agent'
    && await mq.locator('.mdq-stop').count() === 0, `${label}: without names it is "Sub-agent", with no Stop`);
  await post({ reset: true });
  // The agent's own Activity page.
  let stage = 'run';
  await page.route('**/api/v2/models/queue?*', (r) => r.fulfill({ json: stage === 'run'
    ? { known: true, off: false, running: queue.running, waiting: [], recent: [], ahead: 0 }
    : { known: true, off: false, running: [], waiting: [queue.waiting[1]], recent: queue.recent, ahead: 1 } }));
  await page.goto(`${BASE}/#/agents/gary/activity`); await page.waitForSelector('.act-now');
  await page.waitForFunction(() => document.querySelector('.act-now-words').textContent === 'Thinking: a sub-agent, 14 s');
  ok(true, `${label}: Activity's Now says a sub-agent is thinking`);
  ok((await page.locator('.act-now .mdp-run .mdp-chip.sub .mdp-who').textContent()) === 'Sub-agent', `${label}: its chip says the kind, not the agent's name again`);
  await page.locator('.act-now').screenshot({ path: `${OUT}/subagents-now-${label}.png` });
  stage = 'wait';
  await page.waitForFunction(() => document.querySelector('.act-now-words').textContent === 'Waiting for the model, 1 ahead: a sub-agent, 9 s', null, { timeout: 8000 });
  ok(await page.locator('.act-now .mdp-wait .mdp-chip.sub').count() === 1 && await page.locator('.act-now .mdp-done .mdp-chip.sub').count() === 1, `${label}: waiting and done, each a sub-agent chip`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
