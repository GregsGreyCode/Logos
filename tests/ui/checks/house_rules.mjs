// The rules agents follow (gateway/ui/rules.js): Household › Shared rules with the house rules an admin writes, each
// agent's own page of them, and how the household's agents are.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const OUT = process.argv[2] || process.env.OUT, BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;

for (const [n, opts] of [['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true }], ['desktop', { viewport: { width: 1440, height: 900 } }]]) {
  const phone = n === 'phone';
  const page = await (await browser.newContext(opts)).newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const wide = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
  await page.goto(`${BASE}/api/v2/households/household/rules?reset=1`);
  await page.goto(`${BASE}/#/people`); await page.waitForSelector('.hh-rules');
  const agents = page.locator('.hh-agents .hh-agent-link');
  const line = (a) => page.locator(`.hh-agents .hh-agent-link[data-agent="${a}"]`).innerText();
  ok(await agents.count() === 3 && /Running/.test(await line('gary')) && /Stopped/.test(await line('bela')), `${n}: each agent says whether it runs`);
  await page.screenshot({ path: `${OUT}/house-rules-list-${n}.png`, fullPage: true });
  await page.locator('.hh-rules a').first().click(); await page.waitForSelector('.rules-topic');
  ok(page.url().endsWith('#/people/_rules/household'), `${n}: Shared rules opens its page`);
  ok(await page.locator('.rules-topic').count() === 2 && /All agents/.test(await page.locator('.rules-topic').first().innerText())
    && /Gary's agent/.test(await page.locator('.rules-topic').nth(1).innerText()), `${n}: the topics, and who follows each`);
  ok(await page.locator('.rules-shared textarea, .rules-shared input').count() === 0, `${n}: what comes with Logos is read only`);
  await page.locator('.rules-topic button').first().click(); await page.waitForSelector('.rules-text h3, .rules-text h4, .rules-text strong');
  ok(/Say what you understood/.test(await page.locator('[role="dialog"] .rules-text').innerText()), `${n}: a topic opens its words`);
  await page.locator('.pick-close').click();

  await page.locator('.house-rules-edit').click(); await page.fill('#house-rules-text', 'Write to us in **British** English.');
  await page.screenshot({ path: `${OUT}/house-rules-edit-${n}.png` });
  await page.locator('.fs-save').click(); await page.waitForSelector('.rules-waiting');
  ok(/British English/.test(await page.locator('.rules-house').innerText()) && await page.locator('.rules-waiting').count() === 2, `${n}: written, shown, and the agents wait for a restart`);
  ok(await wide(), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/house-rules-${n}.png`, fullPage: true });
  await page.locator('.rules-waiting[data-agent="gary"] button').click();
  await page.getByRole('button', { name: 'Restart now', exact: true }).last().click();
  await page.waitForFunction(() => !document.querySelector('.rules-waiting'), null, { timeout: 15000 }).catch(() => {});
  ok(await page.locator('.rules-waiting').count() === 0, `${n}: Restart now, and nothing waits any more`);

  // One agent's: under its settings, with its notes only for its own people.
  await page.goto(`${BASE}/#/agents/gary/settings`); await page.locator('.agent-rules-row a').click(); await page.waitForSelector('.rules-topic');
  ok(/British English/.test(await page.locator('.rules-house').innerText()) && /short answers/.test(await page.locator('.rules-memory').innerText()), `${n}: an agent's rules, the house's and its notes`);
  ok(await page.locator(`${phone ? '.topbar .topbar-back' : '.subpage-back'}[href="#/agents/gary/settings"]`).isVisible(), `${n}: a way back to its settings`);
  await page.screenshot({ path: `${OUT}/house-rules-agent-${n}.png`, fullPage: true });
  await page.goto(`${BASE}/#/agents/bela/settings/rules`); await page.waitForTimeout(300); await page.waitForSelector('.rules-topic');
  ok(await page.locator('.rules-memory').count() === 0, `${n}: none of someone else's agent's notes`);
  await page.goto(`${BASE}/#/agents/bela/settings`); await page.waitForSelector('.agent-power');
  ok(/Start/.test(await page.locator('.agent-power button').innerText()), `${n}: an admin can start someone else's stopped agent`);
  await page.screenshot({ path: `${OUT}/house-rules-bela-${n}.png`, fullPage: true });
  ok(errs.length === 0, `${n}: no page errors ${errs.join('; ')}`);
  await page.context().close();
}
await browser.close();
