// An agent's security identity changing (docs/secrets.md "The agent's identity"; gateway/ui/agent-identity.js).
// A change Logos made (a record at /api/v2/agents/identity-resets with the same account and new master key) is accepted
// quietly: no line in the chat, the identity pinned (or a verified agent's requirement withdrawn). A change with no record,
// or with a record for another key, shows one clear line in that chat and is not accepted. Phone and desktop; the line
// also comes when the change happens while the chat is open, and goes once a matching record exists.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const GA = '@greg-agent:test';
const browser = await chromium.launch({ executablePath: process.env.CHROME });

async function open(viewport, mobile, { identity = {}, resets = [] }) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2 });
  await ctx.addInitScript((v) => { try { localStorage.setItem('fake.identity', v); } catch (e) {} }, JSON.stringify(identity));
  const served = { resets };
  await ctx.route('**/api/v2/agents/identity-resets', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ resets: served.resets }) }));
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/greg'); await page.waitForTimeout(2500);
  return { ctx, page, errs, served };
}
const line = (page) => page.evaluate(() => {
  const el = document.querySelector('.chat .mx-identity-line'); if (!el) return null;
  const b = el.getBoundingClientRect(), s = getComputedStyle(el);
  return { text: el.textContent.trim(), shown: !el.hidden && s.display !== 'none' && b.width > 0 && b.height > 0, w: b.width, l: b.left, r: b.right };
});
const calls = (page) => page.evaluate(() => ({ pinned: window.__mx.pinned || [], withdrawn: window.__mx.withdrawn || [] }));
const rec = (master, at = 100) => ({ agent: 'greg', matrix_id: GA, master_key: master, reset_at: at, reset_by: '' });

for (const [name, viewport, mobile] of [['desktop', { width: 1440, height: 900 }, false], ['phone', { width: 390, height: 844 }, true]]) {
  // 1. Nothing changed: no line, nothing pinned.
  {
    const { ctx, page, errs } = await open(viewport, mobile, { identity: { [GA]: { master: 'KEYOLD' } } });
    const l = await line(page); const c = await calls(page);
    ok(l && !l.shown && !c.pinned.length, `${name}: an unchanged agent: no line, nothing accepted`);
    ok(!errs.length, `${name}: no page errors (${errs.join('; ')})`);
    await ctx.close();
  }
  // 2. Changed, and Logos recorded that change: accepted quietly.
  {
    const { ctx, page, errs } = await open(viewport, mobile, { identity: { [GA]: { master: 'KEYNEW', changed: true } }, resets: [rec('KEYOLD', 50), rec('KEYNEW', 100)] });
    const l = await line(page); const c = await calls(page);
    ok(l && !l.shown, `${name}: a change Logos made shows no warning`);
    ok(c.pinned.includes(GA), `${name}: ... and the new identity is accepted (pinned: ${JSON.stringify(c.pinned)})`);
    ok(!errs.length, `${name}: no page errors (${errs.join('; ')})`);
    await page.screenshot({ path: `${process.argv[2]}/${mobile ? '' : 'desk/'}agent-identity-recorded-${name}.png` });
    await ctx.close();
  }
  // 3. A verified agent changed by a recorded reset: the verification requirement withdrawn, then trusted.
  {
    const { ctx, page } = await open(viewport, mobile, { identity: { [GA]: { master: 'KEYNEW', changed: true, wasVerified: true } }, resets: [rec('KEYNEW')] });
    const l = await line(page); const c = await calls(page);
    ok(l && !l.shown && c.withdrawn.includes(GA), `${name}: a verified agent reset by Logos: requirement withdrawn, no warning (${JSON.stringify(c)})`);
    await ctx.close();
  }
  // 4. Changed with no record: the line, and nothing accepted.
  {
    const { ctx, page, errs } = await open(viewport, mobile, { identity: { [GA]: { master: 'KEYEVIL', changed: true } } });
    const l = await line(page); const c = await calls(page);
    const vw = viewport.width;
    ok(l && l.shown && /security identity changed and Logos didn't make this change\. Ask whoever manages Logos\./.test(l.text),
      `${name}: a change Logos did not make: the line ("${l && l.text}")`);
    ok(l && /^Greg's agent's security/.test(l.text), `${name}: ... naming the agent`);
    ok(l && l.l >= 0 && l.r <= vw + 1, `${name}: ... on screen, not sideways`);
    ok(!c.pinned.length && !c.withdrawn.length, `${name}: ... and it is not accepted`);
    ok(!errs.length, `${name}: no page errors (${errs.join('; ')})`);
    await page.screenshot({ path: `${process.argv[2]}/${mobile ? '' : 'desk/'}agent-identity-warning-${name}.png` });
    await ctx.close();
  }
  // 5. A record for another key does not cover this change.
  {
    const { ctx, page } = await open(viewport, mobile, { identity: { [GA]: { master: 'KEYEVIL', changed: true } }, resets: [rec('KEYNEW')] });
    const l = await line(page); const c = await calls(page);
    ok(l && l.shown && !c.pinned.length, `${name}: a record for a different key: still the warning, not accepted`);
    await ctx.close();
  }
  // 6. While the chat is open: a change with no record brings the line; once Logos records it, the next change check accepts it.
  {
    const { ctx, page, served } = await open(viewport, mobile, { identity: { [GA]: { master: 'KEYOLD' } } });
    await page.evaluate((u) => window.__mx.identityChange(u, 'KEYLIVE'), GA); await page.waitForTimeout(500);
    const l1 = await line(page);
    ok(l1 && l1.shown, `${name}: a change while the chat is open brings the line`);
    served.resets = [rec('KEYLIVE', 200)];
    await page.evaluate((u) => window.__mx.identityChange(u, 'KEYLIVE'), GA); await page.waitForTimeout(500);
    const l2 = await line(page); const c = await calls(page);
    ok(l2 && !l2.shown && c.pinned.includes(GA), `${name}: once recorded, it is accepted and the line goes`);
    await ctx.close();
  }
}
await browser.close();
