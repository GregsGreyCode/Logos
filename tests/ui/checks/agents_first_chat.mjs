// The Agents screen before the first chat with an agent (a new install, a new agent): a click or tap on its circle opens
// its chat, where Start the conversation is, and records nothing; its label says "Talk to it". An agent there is a chat
// with keeps the tap that speaks to it. Screenshot: $OUT/agents-first-chat-{desk,phone}.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });

for (const [n, w, h, mob] of [['desk', 1440, 900, false], ['phone', 390, 844, true]]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, isMobile: mob, hasTouch: mob, permissions: ['microphone'], deviceScaleFactor: 1 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  // One more agent of this person's, with no chat yet.
  await page.route('**/api/v2/agents', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    for (const a of d.agents || []) { a.voice = true; a.running = true; a.model_up = true; }
    d.agents.push({ ...d.agents.find((a) => a.name === 'gary'), name: 'newbie', display_name: 'New agent', matrix_id: '@newbie-agent:test' });
    await r.fulfill({ response: res, json: d });
  });
  await page.goto(`${BASE}/#/chat`);
  const mark = (name) => page.locator(`.void-field > .agent-mark[data-agent="${name}"]`);
  await mark('newbie').waitFor();
  ok(!!(await until(async () => await mark('newbie').getAttribute('data-voice') === '0', 15000)), `${n}: the agent with no chat yet is marked as not spoken to by a tap`);
  ok(/Talk to it$/.test(await mark('newbie').getAttribute('aria-label')) || !!(await until(async () => /Talk to it$/.test(await mark('newbie').getAttribute('aria-label')), 12000)), `${n}: its label says Talk to it (${await mark('newbie').getAttribute('aria-label')})`);
  ok(await mark('gary').getAttribute('data-voice') === '1' && /Tap to speak to it$/.test(await mark('gary').getAttribute('aria-label')), `${n}: an agent with a chat keeps the tap that speaks to it`);
  await page.screenshot({ path: `${OUT}/agents-first-chat-${n}.png` });
  if (mob) await mark('newbie').tap({ force: true }); else await mark('newbie').click({ force: true });   // the circles drift: never "stable"
  ok(!!(await until(async () => /#\/chat\/newbie$/.test(page.url()), 5000)), `${n}: a ${mob ? 'tap' : 'click'} opens its chat (${page.url().split('#')[1]})`);
  ok(!!(await until(async () => await page.getByRole('button', { name: 'Start the conversation' }).count() === 1, 8000)), `${n}: where Start the conversation is`);
  ok(await page.locator('.void-rec-dock *, .agent-mark.recording').count() === 0, `${n}: nothing was recorded`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
