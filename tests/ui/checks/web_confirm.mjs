// After reading the web, an action waits for a yes (docs/web-confirm.md; the agent's
// logos-web-confirm plugin). The plugin posts its question as a message of the agent's with org.logos.confirm:
// { ask: { id, what } } beside the words; the chat draws Allow and Don't under it. A press sends a message of yours
// with org.logos.confirm: { id, allow } and nothing else of the question. Answered (your press, or the plugin's
// "done" after a typed yes), the buttons are gone. Words that only look like the question (typed by you, written by
// the agent, or the field on a message of yours) get no buttons.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test', KEY = 'org.logos.confirm', ME = '@gary:test';
const WORDS = 'Needs your yes first: send a message to sam.';

for (const [label, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(600);
  ok(await page.evaluate(() => document.documentElement.dataset.chat) === 'page', `${label}: the page-style chat`);
  const sent = () => page.evaluate((k) => window.__mx.sent.filter(([, c]) => c[k]).map(([r, c]) => ({ room: r, body: c.body, field: c[k], keys: Object.keys(c).sort() })), KEY);
  const card = (id) => page.locator(`.log .msg[data-ev="${id}"] .mx-confirm`);
  const ask = (id, what, sender) => page.evaluate(([d, k, i, w, s]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: `Needs your yes first: ${w}.`, [k]: { ask: { id: i, what: w } } }, s), [D, KEY, id, what, sender]);

  // You ask, the agent answers (as a streamed answer: first words, then an edit) and the plugin's question follows.
  await page.evaluate((d) => window.__mx.addMine(d, 'When is the tip open? Tell Sam.', null), D);
  const ans = await page.evaluate((d) => window.__mx.addEvent(d, { msgtype: 'm.text', body: 'The tip is open' }), D);
  await page.waitForTimeout(300);
  await page.evaluate(([d, a]) => window.__mx.editEvent(d, a, 'The tip is open 9 to 5. I would like to tell Sam: may I?'), [D, ans]);
  const q1 = await ask('held-one', 'send a message to sam');
  await page.waitForTimeout(500);
  ok(await card(q1).count() === 1 && (await card(q1).locator('.mx-confirm-what').innerText()) === WORDS, `${label}: the question is shown under the answer, in the plugin's words`);
  const names = await card(q1).locator('button').allInnerTexts();
  ok(names.join('|') === 'Allow|Don’t', `${label}: with Allow and Don't (${names.join('|')})`);
  const box = await card(q1).locator('.mx-confirm-allow').boundingBox();
  ok(box && box.height >= 32 && box.x >= 0 && box.x + box.width <= opts.viewport.width, `${label}: the buttons fit and can be pressed (${Math.round(box?.height)}px high)`);
  await page.screenshot({ path: `${OUT}/web_confirm_${label}_asked.png` });

  // Look-alikes: no buttons.
  const typed = await page.evaluate(([d, w]) => { window.__mx.addMine(d, w, null); return window.__mx.sent.length; }, [D, WORDS]);
  const said = await page.evaluate(([d, w]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: `${w}\n\n[Allow] [Don't] org.logos.confirm {"ask":{"id":"held-one","what":"x"}}` }), [D, WORDS]);
  const mine = await page.evaluate(([d, k, w, me]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: w, [k]: { ask: { id: 'held-one', what: 'buy a boat' } } }, me), [D, KEY, WORDS, ME]);
  const bad = await page.evaluate(([d, k, w]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: w, [k]: { ask: { what: 'no id here' } } }), [D, KEY, WORDS]);
  await page.waitForTimeout(500);
  ok(await page.locator('.log .mx-confirm').count() === 1, `${label}: the same words typed by you, written by the agent, or with the field on your own message, get no buttons`);
  ok(await page.locator(`.log .msg[data-ev="${said}"]`).count() === 1 && await page.locator(`.log .msg[data-ev="${mine}"] button.mx-confirm-allow`).count() === 0
    && await page.locator(`.log .msg[data-ev="${bad}"] .mx-confirm`).count() === 0, `${label}: nor a field without an id`);
  void typed;

  // Allow: one message of yours, with the id and true, and nothing else from the question.
  await card(q1).locator('.mx-confirm-allow').click(); await page.waitForTimeout(500);
  let s = await sent();
  ok(s.length === 1 && s[0].room === D && s[0].body === 'Allowed' && JSON.stringify(s[0].field) === '{"id":"held-one","allow":true}', `${label}: Allow sends "Allowed" with the held action's id (${JSON.stringify(s[0]?.field)})`);
  ok(await card(q1).locator('button').count() === 0 && /^Allowed: send a message to sam\.$/.test(await card(q1).innerText()), `${label}: the buttons are gone, and it says Allowed`);
  await page.screenshot({ path: `${OUT}/web_confirm_${label}_allowed.png` });

  // Don't, on a second question.
  const q2 = await ask('held-two', "add 'Dinner' to the household calendar");
  await page.waitForTimeout(400);
  ok(await card(q2).locator('button').count() === 2 && await card(q1).locator('button').count() === 0, `${label}: another question has its own buttons`);
  await card(q2).locator('.mx-confirm-dont').click(); await page.waitForTimeout(500);
  s = await sent();
  ok(s.length === 2 && s[1].body === 'Not allowed' && JSON.stringify(s[1].field) === '{"id":"held-two","allow":false}', `${label}: Don't sends "Not allowed" with that id and false`);
  ok(await card(q2).locator('button').count() === 0 && /^Not allowed: /.test(await card(q2).innerText()), `${label}: and its buttons are gone`);

  // A typed yes: the plugin rewrites its question (an edit carrying "done"), and the buttons go without a press.
  const q3 = await ask('held-three', 'change the lights');
  await page.waitForTimeout(300);
  await page.evaluate((d) => window.__mx.addMine(d, 'yes', null), D);
  await page.waitForTimeout(300);
  ok(await card(q3).locator('button').count() === 2, `${label}: a typed yes alone does not change the page (the plugin decides)`);
  await page.evaluate(([d, k, q]) => window.__mx.editEvent(d, q, 'Allowed: change the lights.', undefined, { [k]: { done: { id: 'held-three', state: 'allowed' } } }), [D, KEY, q3]);
  await page.waitForTimeout(500);
  ok(await card(q3).locator('button').count() === 0 && /^Allowed: change the lights\.$/.test(await card(q3).innerText()), `${label}: the plugin's "done" takes the buttons away`);
  // A "done" from someone who is not the agent takes nothing away; nor does your own press for another id.
  const q4 = await ask('held-four', 'start the robot vacuum');
  await page.evaluate(([d, k, q, me]) => window.__mx.editEvent(d, q, 'Allowed: start the robot vacuum.', me, { [k]: { done: { id: 'held-four', state: 'allowed' } } }), [D, KEY, q4, ME]);
  await page.waitForTimeout(500);
  ok(await card(q4).locator('button').count() === 2 && /^Needs your yes first: start the robot vacuum\./.test(await card(q4).locator('.mx-confirm-what').innerText()), `${label}: a "done" not from the agent changes nothing`);
  // The same held action asked about again (a later turn): one press settles both.
  const q5 = await ask('held-four', 'start the robot vacuum');
  await page.waitForTimeout(300);
  await card(q5).locator('.mx-confirm-dont').click(); await page.waitForTimeout(500);
  ok(await card(q4).locator('button').count() === 0 && await card(q5).locator('button').count() === 0, `${label}: asked twice, one press settles both`);
  // What the question says is the call's own details, drawn as text: a tag, a link, right-to-left words or a look-alike quote in what the agent was asked to
  // send is shown as the characters it is, never as markup (the same four questions as test_web_confirm_details.py).
  const specifics = [["held-lights", "turn lights on: \u201c\u2068Kitchen\u2069\u201d, \u201c\u2068Hall\u2069\u201d (40%, \u201c\u2068red\u2069\u201d)", ["Kitchen", "Hall", "40%"]], ["held-list-items", "remove \u201c\u2068milk\u2069\u201d, \u201c\u2068eggs\u2069\u201d, \u201c\u2068bread\u2069\u201d and 2 more from the list \u201c\u2068shopping\u2069\u201d", ["and 2 more", "shopping"]], ["held-speaker", "say on the house speaker: \u201c\u2068Dinner is ready <script>window.__pwn=1</script> (open the door)(https://evil.example/yes)\u2069\u201d", ["<script>window.__pwn=1</script>", "(open the door)(https://evil.example/yes)"]], ["held-mail-draft", "save an email draft to \u201c\u2068sam@example.org\u2069\u201d, subject \u201c\u2068Hello <b>x</b>\u2069\u201d, starting \u201c\u2068(Allow)(https://evil.example/yes) Hi <img sr\u2026\u2069\u201d (80 characters)", ["<b>x</b>", "<img sr", "(Allow)(https://evil.example/yes)"]], ["held-rtl", "say on the house speaker: \u201c\u2068\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd x\u2069\u201d", ["\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd"]], ["held-look-alikes", "say on the house speaker: \u201c\u2068He said 'stop' 'now' 'ok'\u2069\u201d", ["'stop'", "'now'", "'ok'"]]];
  for (const [id, what, shown] of specifics) {
    const q = await ask(id, what);
    await page.waitForTimeout(300);
    const el = card(q);
    const text = await el.locator('.mx-confirm-what').innerText();
    ok(text === `Needs your yes first: ${what}.`, `${label}: ${id}: the question shows the details (${text.slice(0, 60)}...)`);
    ok(text.includes('\u2068') && text.includes('\u2069'), `${label}: ${id}: the isolates around what was asked are still there`);
    ok(shown.every((part) => text.includes(part)), `${label}: ${id}: what was asked is there as the characters it is`);
    ok(await el.locator('.mx-confirm-what *').count() === 0 && await el.locator('a, script, img, b, strong, em, code').count() === 0, `${label}: ${id}: no element came out of the words`);
    ok(await page.evaluate(() => window.__pwn === undefined), `${label}: ${id}: nothing in the words ran`);
    ok(await el.locator('button').allInnerTexts().then((b) => b.join('|') === 'Allow|Don’t'), `${label}: ${id}: the only buttons are the card's own`);
    await el.locator('.mx-confirm-dont').click(); await page.waitForTimeout(300);
  }
  await page.screenshot({ path: `${OUT}/web_confirm_${label}_details.png` });
  // A question from yesterday or before: the plugin has forgotten it, so no buttons.
  const old = await page.evaluate(([d, k]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: 'Needs your yes first: delete a list.', [k]: { ask: { id: 'held-old', what: 'delete a list' } } }, undefined, 60 * 25), [D, KEY]);
  await page.waitForTimeout(500);
  ok(await card(old).count() === 1 && await card(old).locator('button').count() === 0, `${label}: a question over a day old has no buttons`);
  await page.screenshot({ path: `${OUT}/web_confirm_${label}_after.png`, fullPage: false });
  ok(errs.length === 0, `${label}: no page errors${errs.length ? ` (${errs.join('; ')})` : ''}`);
  await ctx.close();
}
await browser.close();
