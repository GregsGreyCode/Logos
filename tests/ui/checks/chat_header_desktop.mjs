// A thread's header matches the main conversation's (2 Dec): on a desktop the menu button sits at the right end in
// both, not glued after the thread's title, and the thread has the same one (no ≡ of its own). 5 Dec: it is ⋯ (no
// "Chat" word), and the bell shows in neither until the chat is muted: muting is in that menu. In the Chats
// column "+ New" sits on the CHATS line, not underlined, as "+ New group" does on Agents.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const box = (page, sel) => page.locator(sel).first().evaluate((el) => { const r = el.getBoundingClientRect();
  return { l: r.left, r: r.right, t: r.top, b: r.bottom, cy: (r.top + r.bottom) / 2 }; });
const style = (page, sel) => page.locator(sel).first().evaluate((el) => { const s = getComputedStyle(el); return [s.fontSize, s.fontWeight, s.color].join(' '); });

for (const [w, hgt] of [[1440, 900], [1024, 768]]) {
  const tag = `${w}`;
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(2500);
  ok(await page.locator('.chat-head .chat-mute-btn:visible').count() === 0, `${tag}: main conversation, not muted: no bell in the header`);
  const mainPill = await box(page, '.chat-head .agent-menu > summary');
  await page.goto(BASE + '#/chat/gary/thread/new'); await page.waitForTimeout(2500);
  const head = await box(page, '.chat-head');
  const pad = await page.locator('.chat-head').first().evaluate((el) => parseFloat(getComputedStyle(el).paddingRight));
  const title = await box(page, '.chat-head h1.mx-thread-title .mx-conv-title');   // the words, not the h1 that fills the row
  ok(await page.locator('.chat-head .chat-mute-btn:visible').count() === 0, `${tag}: thread, not muted: no bell either`);
  ok(await page.locator('.chat-head .side-reopen:visible, .chat-head .conv-btn:visible').count() === 0, `${tag}: thread header has no ≡ of its own`);
  const pill = page.locator('.chat-head .agent-menu > summary');
  ok(await pill.isVisible() && (await pill.textContent()).trim() === '' && /^Chat: /.test(await pill.getAttribute('aria-label')), `${tag}: thread header has the ⋯ menu button`);
  await pill.click(); await page.waitForTimeout(250);
  ok(await page.locator('.chat-head .agent-menu-mute').count() === 1, `${tag}: with Mute this chat in it`);
  await pill.click(); await page.waitForTimeout(150);
  const pb = await box(page, '.chat-head .agent-menu > summary');
  ok(head.r - pad - pb.r < 60, `${tag}: the pill ends at the header's right (${Math.round(head.r - pad - pb.r)} px short)`);
  ok(pb.l - title.r > 100, `${tag}: the menu button is at the right, not next to the title (gap ${Math.round(pb.l - title.r)} px)`);
  ok(Math.abs(pb.r - mainPill.r) <= 2 && Math.abs((pb.r - pb.l) - (mainPill.r - mainPill.l)) <= 1, `${tag}: the same button where the main conversation has it`);
  // Chat in the thread's pill shows or hides the Chats list, as ≡ did.
  const shown = () => page.evaluate(() => { const s = document.getElementById('chat-side');
    return !s.classList.contains('tucked') && getComputedStyle(s).display !== 'none' && s.getBoundingClientRect().width > 0; });
  const toggle = async () => { await pill.click(); await page.waitForTimeout(250); await page.locator('.chat-head .agent-tab-chats').click(); await page.waitForTimeout(700); };
  const before = await shown();
  await toggle();
  ok(await shown() === !before, `${tag}: Chat in the thread's pill ${before ? 'hides' : 'shows'} the Chats list`);
  await toggle();
  ok(await shown() === before, `${tag}: and again puts it back`);
  if (w === 1440) {
    await page.goto(BASE + '#/chat/gary/thread/new'); await page.waitForTimeout(2500);
    await page.screenshot({ path: `${process.argv[2]}/desk/chat-header-thread-${tag}.png` });
    // "+ New" on the CHATS line, as "+ New group" on Agents; under the pointer too, as it is right after a click.
    const lab = await box(page, '.side .col-head .label');
    const nw = page.locator('.side .col-head .mx-new');
    await nw.hover();
    const nb = await box(page, '.side .col-head .mx-new');
    const deco = await nw.evaluate((el) => getComputedStyle(el).textDecorationLine);
    ok(Math.abs(nb.cy - lab.cy) <= 2, `${tag}: "+ New" centred on the CHATS line (${(nb.cy - lab.cy).toFixed(1)} px)`);
    ok(deco === 'none', `${tag}: "+ New" not underlined, even under the pointer (${deco})`);
    const colEnd = (sel) => page.locator(sel).first().evaluate((el) => el.getBoundingClientRect().right - parseFloat(getComputedStyle(el).paddingRight));
    const colR = await colEnd('.side .col-head');
    await page.mouse.move(700, 500);
    const nStyle = await style(page, '.side .col-head .mx-new');
    await page.goto(BASE + '#/chat'); await page.waitForTimeout(2500);
    const gl = await box(page, '.col-head .label');
    const gb = await box(page, '.col-head .void-new');
    const gColR = await colEnd('.col-head');
    ok(Math.abs(gb.cy - gl.cy) <= 2, `${tag}: "+ New group" centred on its CHATS line too`);
    ok(Math.abs((colR - nb.r) - (gColR - gb.r)) <= 1, `${tag}: "+ New" and "+ New group" the same distance from the right`);
    ok(nStyle === await style(page, '.col-head .void-new'), `${tag}: "+ New" in the same size, weight and colour as "+ New group" (${nStyle})`);
  }
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
