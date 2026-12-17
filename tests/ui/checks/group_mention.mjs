// Asking an agent in a group (household admin, 4 Dec): the household agent answers its group only when @mentioned
// or replied to, and the household chats only in Logos. Typing @ offers the agents in the room; picking one puts
// "@Name" in the box and the message carries m.mentions and a pill (what hermes goes by). "@Name" typed in full
// asks it too; a plain message asks no one; a reply to the agent's message asks it. The group's panel says so.
// The household agent's own chat, which is the shared room (no two-person chat with it), asks it every time.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const HH = '@household-agent:test';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const GROUP = '#/chat/household/group/' + encodeURIComponent('!group:test');
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const lastSent = (page) => page.evaluate(() => { const s = window.__mx.sent; return s.length ? s[s.length - 1][1] : null; });
// Send as each would: Enter on a desktop, the Send button on a phone (where Enter is a new line).
const sendIt = async (page, tag) => { if (tag === 'phone') await page.locator('.composer .send-btn').click(); else await page.locator('#chat-input').press('Enter'); await page.waitForTimeout(500); };
const asks = (c) => ((c && c['m.mentions'] && c['m.mentions'].user_ids) || []).includes(HH);

for (const [tag, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }],
  ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/${GROUP}`); await page.waitForTimeout(2500);
  const input = page.locator('#chat-input');
  const list = page.locator('.mx-mention-list');
  // 13 Dec: with the agent chip on its own line, Send stays on the box's line (it fell to a line of its own on a phone).
  const rowOf = (sel) => page.locator(`.composer ${sel}`).first().evaluate((e) => Math.round(e.getBoundingClientRect().top + e.getBoundingClientRect().height / 2));
  ok(Math.abs(await rowOf('textarea') - await rowOf('.send-btn')) <= 6, `${tag}: Send is on the same line as the message box`);

  // @ offers the agents in the room; Enter picks.
  await input.click(); await input.pressSequentially('please @hou', { delay: 20 }); await page.waitForTimeout(200);
  ok(await list.isVisible() && (await list.innerText()).includes('@Household agent'), `${tag}: typing @ offers the agents in the group`);
  const lb = await list.boundingBox(), cb = await page.locator('.composer').boundingBox();
  ok(lb && cb && lb.y + lb.height <= cb.y + 2 && lb.x >= 0 && lb.x + lb.width <= opts.viewport.width, `${tag}: the list sits above the box, on the screen`);
  await page.screenshot({ path: `${out}/group-mention-${tag}.png` });
  await input.press('Enter'); await page.waitForTimeout(200);
  ok(await input.inputValue() === 'please @Household agent ' && await list.isHidden(), `${tag}: Enter puts "@Household agent" in the box, not sending yet`);
  await input.pressSequentially('lights off', { delay: 10 }); await sendIt(page, tag);
  let sent = await lastSent(page);
  ok(asks(sent) && /matrix\.to\/#\/@household-agent:test/.test(sent.formatted_body || '') && sent.body === 'please @Household agent lights off',
    `${tag}: the message asks the agent (m.mentions and a pill, the words as typed)`);

  // Escape closes the list; "@Name" typed in full still asks.
  await input.pressSequentially('@Household agent what is on tonight', { delay: 5 }); await page.waitForTimeout(150);
  await input.press('Escape'); await page.waitForTimeout(100);
  ok(await list.isHidden(), `${tag}: Escape closes the list`);
  await sendIt(page, tag);
  ok(asks(await lastSent(page)), `${tag}: "@Household agent" typed in full asks it`);

  // A plain message is for the people only.
  await input.pressSequentially('see you at six', { delay: 5 }); await sendIt(page, tag);
  sent = await lastSent(page);
  ok(sent && sent.body === 'see you at six' && !asks(sent), `${tag}: a message without @ asks no agent`);

  // A reply to the agent's message asks it.
  const msg = page.locator('.log .msg', { hasText: 'green bin goes out' }).last();
  if (tag === 'phone') await msg.tap({ position: { x: 20, y: 12 } }); else await msg.click({ position: { x: 20, y: 12 } });
  await page.waitForTimeout(400);
  await page.locator('.mx-picker .mx-reply').click(); await page.waitForTimeout(300);
  await input.pressSequentially('done, thanks', { delay: 5 }); await sendIt(page, tag);
  sent = await lastSent(page);
  ok(sent && sent['m.relates_to']?.['m.in_reply_to'] && asks(sent), `${tag}: a reply to the agent's message asks it`);

  // The group's panel says how to ask.
  if (tag === 'desktop') {
    // 13 Dec: with the chats column showing, Members is in the group's ⋯ menu on its row.
    await page.locator('#rooms-rail .rail-acts details.agent-menu > summary').click(); await page.locator('.rail-acts .agent-menu-members').click(); await page.waitForTimeout(600);
    const side = await page.locator('#chat-side').innerText();
    ok(/answers when @mentioned or replied to/.test(side) && /Agents see only messages that @ them or reply to them/.test(side), `${tag}: the group's panel says an agent answers only when asked or replied to`);
  }

  // The household agent's own chat is the shared room here: each message asks it.
  await page.evaluate(() => { location.hash = '#/chat/household'; }); await page.waitForTimeout(2000);
  await input.pressSequentially('what is for dinner', { delay: 5 }); await sendIt(page, tag);
  ok(asks(await lastSent(page)), `${tag}: in the agent's own chat (a shared room) a message asks it`);
  ok(!errs.length, `${tag}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
