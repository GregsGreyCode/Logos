// Models › Manage › Model PC › Model in use, "All agents' model" (19 Dec, gateway/ui/agents-model.js): one row with the model the
// agents use; picking another asks first, then switches every agent and says what each is at until all are back.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = (set = {}) => fetch(`${BASE}/__agents_model`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ set }) });
const asked = async () => (await fetch(`${BASE}/__agents_model`)).json();
const sees = async (fn) => !!(await until(fn));
const WHO = 'section[data-group="manage-pc"] section[data-panel="agents-model"]';

for (const [w, hgt, mob, n] of [[390, 844, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const open = async () => { await page.goto('about:blank'); await page.goto(`${BASE}/#/models/manage`); await page.waitForSelector(`${WHO} .am-row`); await page.waitForTimeout(300); };
  // a desktop: a dropdown; a phone: a button that opens a list
  const shown = async () => { const sel = page.locator(`${WHO} select[data-choice="agents-model"]`);
    return await sel.count() ? sel.evaluate((e) => e.selectedOptions[0].textContent) : page.locator(`${WHO} button[data-choice="agents-model"]`).innerText(); };
  const pick = async (value) => {
    const sel = page.locator(`${WHO} select[data-choice="agents-model"]`);
    if (await sel.count()) { await sel.selectOption(value); return; }
    await page.locator(`${WHO} button[data-choice="agents-model"]`).click();
    await page.locator('.st-option', { has: page.locator(`input[name="agents-model-sheet"][value="${value}"]`) }).click();
  };
  await reset();
  await open();
  const row = page.locator(`${WHO} .am-row`);
  ok(/All agents' model/.test(await row.innerText()) && /Model A/.test(await shown()), `${n}: the row shows the model the agents use (${(await shown()).trim()})`);
  ok(await page.locator('section[data-panel="who"], .m-agents').count() === 0 && /Agents' windows/.test(await page.locator('section[data-group="manage-agents"] > h2').innerText()), `${n}: it stands in the Model PC group; no cell per agent, and the agents' group is their windows`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.locator(WHO).screenshot({ path: `${OUT}/agents-model-${n}.png` });

  // Cancel keeps the model
  await pick('example/model-b');
  const dlg = page.getByRole('dialog').last();
  ok(await sees(async () => /Switch all 3 agents to Model B\?/.test(await dlg.innerText().catch(() => ''))), `${n}: a pick asks first, naming how many and the model`);
  ok(/restarts when it has finished its reply/.test(await dlg.innerText()), `${n}: and says each agent restarts`);
  await dlg.getByRole('button', { name: 'Cancel' }).click();
  ok(await sees(async () => /Model A/.test(await shown())) && (await asked()).length === 0, `${n}: Cancel keeps Model A and asks nothing of the server`);

  // Switch: sent, each agent's state said, then all switched
  await pick('example/model-b');
  await page.getByRole('dialog').last().getByRole('button', { name: 'Switch' }).click();
  ok(await sees(async () => (await asked()).length === 1) && (await asked())[0].model === 'example/model-b', `${n}: Switch sends the model picked`);
  ok(await sees(async () => await page.locator(`${WHO} .am-agents li`).count() === 3), `${n}: each agent's state is said under the row`);
  ok(/Model B/.test(await shown()), `${n}: the row shows Model B`);
  const control = page.locator(`${WHO} [data-choice="agents-model"]`);
  ok(await control.isDisabled(), `${n}: no second switch while they restart`);
  await page.locator(WHO).screenshot({ path: `${OUT}/agents-model-switching-${n}.png` });
  ok(!!(await until(async () => { const t = await page.locator(`${WHO} .am-agents li`).allInnerTexts(); return t.length === 3 && t.every((x) => /switched$/.test(x.trim())); }, 40000)), `${n}: all three end as switched`);
  ok(await sees(async () => !(await page.locator(`${WHO} [data-choice="agents-model"]`).isDisabled())), `${n}: and the choice is open again`);

  // the server off: said beside the control, which is off
  await reset({ server_up: false, choices: [] });
  await open();
  ok(/AI computer is not answering/.test(await row.innerText()) && await page.locator(`${WHO} [data-choice="agents-model"]`).isDisabled(), `${n}: with the AI computer off the choice is off, and says why`);
  // a refusal is said in the row
  await reset();
  await page.route('**/api/v2/models/agents-model', (r) => r.request().method() === 'POST' ? r.fulfill({ status: 409, contentType: 'application/json', body: '{"error":"The agents are being switched already."}' }) : r.fallback());
  await open();
  await pick('example/model-b');
  await page.getByRole('dialog').last().getByRole('button', { name: 'Switch' }).click();
  ok(await sees(async () => /being switched already/.test(await row.innerText())) && /Model A/.test(await shown()), `${n}: a refusal is said in the row, the model as it was`);
  await page.unroute('**/api/v2/models/agents-model');
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
