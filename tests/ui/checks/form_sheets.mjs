// Form sheets (Greg, 3 Dec: "users need to be able to see that there is a save button. most users on mobile will need
// to be aware of that."): every typed value with a Save opens in util.js formSheet. On a phone (412x915) its Cancel and
// Save are across the top of the sheet, in view without scrolling, and with the on-screen keyboard up (a smaller
// visual viewport, simulated here) the sheet sits above the keyboard with Save still in view; Save is the primary
// button, greyed until something changed; closing with a change asks "Discard changes?" (Keep editing / Discard). On a
// desktop the same buttons are at the dialog's bottom right. Checked on five places that use it.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2];
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const KB = 380;                        // the keyboard's height

// Where each form sheet is, how it opens, and the field to type in.
const PLACES = [
  { name: 'your name', href: '#/settings/account', open: '.acc-name-pick', sheet: '.acc-name-sheet', field: '#acc-name' },
  { name: 'a household word', href: '#/settings/words', open: '.hw-add', sheet: '.hw-sheet', field: '.hw-sheet input >> nth=0' },
  { name: 'a list item', href: '#/lists', open: '.list-text >> nth=0', sheet: '.list-edit-sheet', field: '#list-edit-text' },
  { name: 'a calendar event', href: '#/calendar', open: '.cal-add', sheet: '.cal-editor', field: '#cal-f-title' },
  { name: 'the agent\'s name', href: '#/agents/greg/settings', open: '.chat-name-open', sheet: '.chat-name-sheet', field: '#chat-name' },
];

for (const [label, phone] of [['phone', true], ['desktop', false]]) {
  const ctx = await browser.newContext(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  // A visual viewport the check can shrink, as the on-screen keyboard does (Chrome on Android shrinks only that one).
  await ctx.addInitScript(() => {
    const vv = new EventTarget();
    Object.assign(vv, { width: innerWidth, height: innerHeight, offsetTop: 0, offsetLeft: 0, pageTop: 0, pageLeft: 0, scale: 1 });
    Object.defineProperty(window, 'visualViewport', { get: () => vv, configurable: true });
    window.__keyboard = (px) => { vv.height = innerHeight - px; vv.dispatchEvent(new Event('resize')); };
  });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const tap = (loc) => (phone ? loc.tap() : loc.click());
  const writes = []; page.on('request', (r) => { if (!['GET', 'HEAD'].includes(r.method()) && r.url().includes('/api/')) writes.push(r.url()); });
  let shot = 0;
  for (const p of PLACES) {
    const n = `${label}, ${p.name}`;
    await page.goto(`${BASE}/${p.href}`); await page.waitForTimeout(1600);
    await tap(page.locator(p.open).first()); await page.waitForTimeout(400);
    const sheet = page.locator(`.form-sheet${p.sheet}`);
    const save = sheet.locator('.fs-save'), cancel = sheet.locator('.fs-cancel'), field = page.locator(p.field).first();
    ok(await sheet.isVisible(), `${n}: opens in a form sheet`);
    ok(await save.isDisabled() && (await save.getAttribute('type')) === 'submit' && /\bbtn\b/.test(await save.getAttribute('class')) && !/quiet/.test(await save.getAttribute('class')),
      `${n}: Save is the primary button, greyed until something changed`);
    const [sb, cb, pb] = [await save.boundingBox(), await cancel.boundingBox(), await sheet.boundingBox()];
    if (phone) {
      ok(sb && cb && sb.y < pb.y + 70 && cb.y < pb.y + 70 && cb.x < sb.x && sb.y >= 0 && sb.y + sb.height <= 915, `${n}: Cancel and Save across the top of the sheet, in view`);
      // The keyboard comes up: the sheet ends above it, Save still in view.
      await field.focus(); await page.evaluate((px) => window.__keyboard(px), KB); await page.waitForTimeout(250);
      const [s2, p2] = [await save.boundingBox(), await sheet.boundingBox()];
      ok(s2 && s2.y >= 0 && s2.y + s2.height <= 915 - KB && p2.y + p2.height <= 915 - KB + 1, `${n}: with the keyboard up, the sheet sits above it and Save is in view (save ${Math.round(s2.y)}-${Math.round(s2.y + s2.height)}, sheet ends ${Math.round(p2.y + p2.height)}, keyboard from ${915 - KB})`);
    } else {
      ok(sb && cb && pb.x + pb.width - (sb.x + sb.width) < 30 && pb.y + pb.height - (sb.y + sb.height) < 30 && cb.x + cb.width <= sb.x && Math.abs(cb.y - sb.y) < 4,
        `${n}: Cancel and Save at the dialog's bottom right`);
    }
    await field.fill(`${await field.inputValue()} x`); await page.waitForTimeout(100);
    ok(!(await save.isDisabled()), `${n}: Save comes on once something changed`);
    if (phone && shot++ === 1) await page.screenshot({ path: `${OUT}/form-sheet-keyboard-phone.png` });
    if (!phone && p.name === 'a household word') await page.screenshot({ path: `${OUT}/form-sheet-desktop.png` });
    const before = writes.length;
    await tap(cancel); await page.waitForTimeout(300);
    const discard = page.locator('.fs-discard');
    ok(await discard.isVisible() && /Discard changes\?/.test(await discard.innerText()) && await discard.locator('.ask-no', { hasText: 'Keep editing' }).count() === 1,
      `${n}: Cancel with a change asks "Discard changes?" (Keep editing / Discard)`);
    if (phone && shot === 2) await page.screenshot({ path: `${OUT}/form-sheet-discard-phone.png` });
    await tap(discard.locator('.ask-no')); await page.waitForTimeout(250);
    ok(await sheet.isVisible() && /x$/.test(await field.inputValue()), `${n}: Keep editing keeps what was typed`);
    await page.keyboard.press('Escape'); await page.waitForTimeout(300);
    ok(await discard.isVisible(), `${n}: Escape asks too`);
    await tap(discard.locator('button[type=submit]')); await page.waitForTimeout(300);
    ok(await sheet.count() === 0 && writes.length === before, `${n}: Discard closes it, nothing sent`);
    if (phone) await page.evaluate(() => window.__keyboard(0));
  }
  ok(errs.length === 0, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
