// At the house speaker (Greg, 2 Dec): an exchange at the speaker posted in an agent's chat (logos-speaker-chat, marked
// org.logos.speaker) follows its own line in Settings › Notifications. Off leaves it out of Notifications; the agent's
// other messages still show, and the other way round.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const LATE = 'The bins go out on Thursday this week.';

async function feedWith(hidden) {
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/notifications', async (route) => { const r = await route.fetch(); const d = await r.json();
    d.hidden = hidden; await route.fulfill({ json: d }); });
  await page.goto(BASE + '#/home'); await page.waitForTimeout(1500);
  await page.evaluate((late) => window.__mx.addEvent('!group:test', { msgtype: 'm.text', body: `🔊 Heard at the house speaker:\n> “When are the bins?”\n\n${late}`,
    'org.logos.speaker': { heard: 'When are the bins?', late: true } }, '@household-agent:test'), LATE);
  await page.goto(BASE + '#/noticeboard'); await page.waitForTimeout(2200);
  const texts = await page.locator('.feed-item').allInnerTexts();
  await page.close();
  return { speaker: texts.some((t) => t.includes('bins go out on Thursday')), other: texts.some((t) => t.includes('green bin goes out tonight')) };
}

const shown = await feedWith([]);
ok(shown.speaker && shown.other, `by default a late answer at the speaker is in Notifications, with the agent's other messages (${JSON.stringify(shown)})`);
const off = await feedWith(['speaker_chat']);
ok(!off.speaker && off.other, `At the house speaker Off: left out, the agent's other messages still there (${JSON.stringify(off)})`);
const agentsOff = await feedWith(['agent_messages']);
ok(agentsOff.speaker && !agentsOff.other, `your agents' messages Off: the speaker exchange follows its own line (${JSON.stringify(agentsOff)})`);
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
