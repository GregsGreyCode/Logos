// "Your messages" is general (Settings › Appearance, for every agent) and each agent can have its own over it (that
// agent's Agent settings, first option "Same as the others"). A chat with the agent shows its own if it has one, else the
// general; leaving the chat, or opening another agent's, puts the right one back (the root's data-mine).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const sent = [];
await ctx.route('**/api/v2/me/prefs', (r) => { if (r.request().method() !== 'PUT') return r.continue(); sent.push(r.request().postDataJSON()); return r.fulfill({ json: {} }); });
const mine = () => page.evaluate(() => document.documentElement.dataset.mine);
const to = async (hash, sel) => { await page.evaluate((x) => { location.hash = x; }, hash); await page.waitForSelector(sel); await page.waitForTimeout(500); };

// The general row says it is for all agents, and where one agent's own is.
await page.goto(BASE + '#/settings/appearance'); await page.waitForSelector('.chat-mine-row');
const short = await page.locator('.chat-style-group .chat-mine-row').innerText();
ok(/every agent/i.test(short) && /Agent settings/.test(short), `Settings: the general row says it is for every agent and where one's own is (${short.replace(/\s+/g, ' ').slice(0, 90)})`);
ok(await page.locator('.chat-style-group .chat-mine-row select option').first().innerText() !== 'Same as the others', 'Settings: the general choice has no "Same as the others"');
await page.locator('.chat-mine-row select').selectOption('quiet');
await page.waitForFunction(() => document.documentElement.dataset.mine === 'quiet');

// One agent's own. 13 Dec (density): one row naming the style; its button opens the gallery in a sheet.
await to('#/agents/gary/settings', '.agent-look .chat-mine-row');
const rowBtn = page.locator('.agent-look .chat-mine-row button');
const openSheet = async () => { await rowBtn.click(); await page.waitForSelector('.mine-sheet .mine-tile'); };
const closeSheet = async () => { await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('.mine-sheet')); };
ok((await rowBtn.innerText()).includes('Same as the others'), `agent page: "Same as the others" to begin with (${(await rowBtn.innerText()).trim()})`);
ok(!/every agent/i.test(await page.locator('.agent-look .chat-mine-row').innerText()), 'agent page: its line does not claim every agent');
await openSheet();
ok(await page.locator('.mine-sheet .mine-tile').first().getAttribute('data-value') === 'same' && await page.locator('.mine-sheet .mine-tile[aria-checked="true"]').getAttribute('data-value') === 'same',
  'agent page: the first style is "Same as the others", chosen to begin with');
ok(await page.locator('.mine-sheet .mine-tile[data-value="same"] .mine-preview').getAttribute('data-mine') === 'quiet', 'agent page: its picture follows the general choice');
await page.locator('.mine-sheet .mine-tile[data-value="pill"]').click();
await page.waitForFunction(() => document.documentElement.dataset.mine === 'pill');
ok(JSON.stringify(sent.at(-1)) === JSON.stringify({ chat_mine_for: { gary: 'pill' } }), `agent page: saved as that agent's own (${JSON.stringify(sent.at(-1))})`);
ok(await page.locator('.mine-sheet .mine-tile[aria-checked="true"]').getAttribute('data-value') === 'pill', 'agent page: the tile shows it');
await closeSheet();
ok((await rowBtn.innerText()).includes('Pill'), 'agent page: the row names it');

await to('#/chat/gary', '.mx-turn');
ok(await mine() === 'pill', 'chat with that agent: its own look');
await to('#/chat/household', '.mx-turn, section.chat .composer');
ok(await mine() === 'quiet', "chat with another agent: the general look, not the first agent's");
await to('#/chat/gary', '.mx-turn');
ok(await mine() === 'pill', 'back to the first: its own again');
await to('#/settings/appearance', '.chat-mine-row');
ok(await mine() === 'quiet' && await page.locator('.chat-mine-row select').inputValue() === 'quiet', 'leaving the chat: the general look is back, and the general choice is untouched');

// "Same as the others" takes it away.
await to('#/agents/gary/settings', '.agent-look .chat-mine-row');
ok((await rowBtn.innerText()).includes('Pill'), 'agent page: its own choice is still shown');
await openSheet();
await page.locator('.mine-sheet .mine-tile[data-value="same"]').click();
await page.waitForFunction(() => document.documentElement.dataset.mine === 'quiet');
ok(JSON.stringify(sent.at(-1)) === JSON.stringify({ chat_mine_for: {} }), `agent page: "Same as the others" removes it (${JSON.stringify(sent.at(-1))})`);
await closeSheet();
await to('#/chat/gary', '.mx-turn');
ok(await mine() === 'quiet', 'chat: back to the general look');
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await browser.close();
