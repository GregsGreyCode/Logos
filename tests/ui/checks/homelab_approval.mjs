// F27: a homelab change the household agent asked for: a card under Needs you with Approve / Deny; nothing
// runs until an admin taps Approve, and then it says what happened.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
const ask = { id: 'homelab:r1', kind: 'homelab', type: 'needs', ts: now - 60, agent: 'household', who: 'Household agent', rid: 'r1',
  title: 'Household agent wants to: Restart the media server',
  text: 'Restarts the media server container. Asked in its chat. Nothing happens until you approve.' };
const done = { id: 'homelablog:household:restart:1', kind: 'homelab_done', type: 'update', ts: now - 30, agent: 'household',
  who: 'Household agent', title: 'Homelab: Restart the media server', text: 'Done · You' };
for (const [w, hgt, mobile, tag] of [[412, 915, true, 'phone'], [1280, 860, false, 'desk']]) {
  for (const answer of ['approve', 'deny']) {
    const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
    const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push((e.stack || e.message).split('\n').slice(0, 2).join(' < ')));
    let decided = false; const posts = [];
    await page.route('**/api/v2/notifications', (r) => r.fulfill({ json: { items: decided ? [done] : [ask], seen_until: 0, read_ids: [] } }));
    await page.route('**/api/v2/homelab/*/*', (r) => { posts.push(new URL(r.request().url()).pathname); decided = true;
      r.fulfill({ json: answer === 'approve'
        ? { ok: true, decision: 'approve', message: 'Done: Restart the media server (answered 200).' }
        : { ok: true, decision: 'deny', message: 'Denied. Restart the media server was not done.' } }); });
    await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/noticeboard`); await page.waitForTimeout(2500);
    const card = page.locator('.notifications .homelab-ask');
    ok(await card.count() === 1, `${tag}/${answer}: the question is a card under Needs you`);
    const text = await card.textContent();
    ok(text.includes('Household agent wants to: Restart the media server') && text.includes('Nothing happens until you approve'), `${tag}/${answer}: it says who, what, and that nothing runs yet`);
    const labels = await card.locator('button').allTextContents();
    ok(JSON.stringify(labels) === JSON.stringify(['Approve', 'Deny']), `${tag}/${answer}: two answers (${labels.join(', ')})`);
    const box = await card.boundingBox();
    ok(box && box.x >= 0 && box.x + box.width <= w + 1, `${tag}/${answer}: the card fits the screen`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${tag}/${answer}: no sideways scroll`);
    if (answer === 'approve') await page.screenshot({ path: `${process.argv[2]}/homelab-${tag}.png` });
    await card.getByRole('button', { name: answer === 'approve' ? 'Approve' : 'Deny' }).click(); await page.waitForTimeout(300);
    ok(posts[0] === `/api/v2/homelab/r1/${answer}`, `${tag}/${answer}: posts the answer (${posts[0]})`);
    const said = await card.textContent();
    ok(answer === 'approve' ? said.includes('Done: Restart the media server') : said.includes('was not done'), `${tag}/${answer}: and says what happened`);
    if (answer === 'approve') await page.screenshot({ path: `${process.argv[2]}/homelab-${tag}-done.png` });
    await page.waitForTimeout(2800);
    ok(await page.locator('.notifications .homelab-ask').count() === 0, `${tag}/${answer}: then the question is gone`);
    ok(await page.locator('.feed-item.kind-homelab_done').count() === 1, `${tag}/${answer}: the answer shows in the day's list`);
    ok(errs.length === 0, `${tag}/${answer}: no page errors ${errs.join(' | ')}`);
    await ctx.close();
  }
}
await browser.close();
