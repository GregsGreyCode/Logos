// Scenes on Home's Lights widget (6 Dec): a room with saved scenes offers them in its sheet, above the colours; a room
// with scenes and no colour has a button too, and its sheet has the scenes alone; a scene sends {scene, room}; a room
// with neither has no button. A phone (a bottom sheet) and a desktop (a dialog).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ROOMS = { rooms: [
  { room: 'Lounge', on: 2, of: 3, brightness: 60, can: 'colour', now: { rgb: [0, 70, 255] }, scenes: ['Movie night', 'Relax', 'Bright'],
    lights: [{ name: 'TV Strip', can: 'colour', on: true, rgb: [0, 70, 255] }, { name: 'Ceiling', can: 'white', on: true, kelvin: 2700 }] },
  { room: 'Hall', on: 0, of: 2, brightness: null, scenes: ['Evening', 'Nightlight'] },
  { room: 'Bedroom', on: 0, of: 1, brightness: null, can: 'white', lights: [{ name: 'Bedside', can: 'white', on: false }] },
  { room: 'Kitchen', on: 1, of: 4, brightness: 80 },
  { room: 'Study', on: 0, of: 1, brightness: null, scenes: ['Bright', 'Concentrate', 'Dimmed', 'Energise', 'Miami', 'Nightlight', 'Read', 'Relax', 'Tokyo'], recent: ['Read', 'Tokyo'] },
  { room: 'Attic', on: 0, of: 1, brightness: null, scenes: ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'] }] };

for (const [name, mob] of [['phone', true], ['desktop', false]]) {
  const ctx = await browser.newContext(mob ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }
    : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const posts = []; let fail = false;
  await page.route('**/api/v2/home/lights', (r) => {
    if (r.request().method() === 'POST') {
      posts.push(JSON.parse(r.request().postData()));
      if (fail) return r.fulfill({ status: 502, json: { error: 'house_unavailable', message: 'There is no scene like that.' } });
    }
    return r.fulfill({ json: ROOMS });
  });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(2200);
  await page.evaluate(() => { const s = document.querySelector('.home-lights-sec'); window.scrollBy(0, s.getBoundingClientRect().top - 120); }); await page.waitForTimeout(300);
  const button = (label) => page.locator(`.home-light-colour[aria-label="${label}"]`);
  ok(await button('Lounge scenes and colour').count() === 1, `${name}: a room with scenes and colour has one button for both`);
  ok(await button('Hall scenes').count() === 1, `${name}: a room with scenes and no colour has a button too`);
  ok(await button('Bedroom colour').count() === 1, `${name}: a colour room without scenes is as before`);
  ok(await page.locator('.home-light-cell', { hasText: 'Kitchen' }).count() === 0, `${name}: a room with neither has no button`);
  const size = await button('Hall scenes').boundingBox();
  ok(size.width >= 24 && size.height >= 24, `${name}: the scenes button can be seen (${size.width}x${size.height})`);
  await page.locator('.home-lights-sec').screenshot({ path: `${process.argv[2]}/lights-scenes-${name}.png` });

  const open = async (label) => { await (mob ? button(label).tap() : button(label).click()); await page.waitForTimeout(400); };
  const close = async () => { await page.keyboard.press('Escape'); await page.waitForTimeout(400); };
  const names = () => page.locator('.ask-panel .home-scene').evaluateAll((els) => els.map((e) => e.textContent));

  await open('Lounge scenes and colour');
  ok(posts.length === 0, `${name}: opening the sheet sets nothing`);
  ok(JSON.stringify(await names()) === '["Movie night","Relax","Bright"]', `${name}: the room's scenes are listed`);
  ok(await page.locator('.ask-panel .home-colour-swatch').count() === 11, `${name}: and its colours are still there`);
  const order = await page.evaluate(() => { const a = document.querySelector('.ask-panel .home-scenes'), b = document.querySelector('.ask-panel .home-colour-swatches');
    return a.getBoundingClientRect().top < b.getBoundingClientRect().top; });
  ok(order, `${name}: scenes come before colours`);
  ok(JSON.stringify(await page.locator('.ask-panel .home-sheet-label').allTextContents()) === '["Scenes","Colour"]', `${name}: each part has its heading`);
  const tall = await page.locator('.ask-panel .home-scene').evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height));
  ok(tall.every((x) => x >= 40), `${name}: scene buttons are big enough to tap`);
  await page.screenshot({ path: `${process.argv[2]}/lights-scenes-sheet-${name}.png` });
  await page.locator('.ask-panel .home-scene', { hasText: 'Relax' }).click(); await page.waitForTimeout(500);
  ok(JSON.stringify(posts.at(-1)) === '{"scene":"Relax","room":"Lounge"}', `${name}: a scene sends its name and room (${JSON.stringify(posts.at(-1))})`);
  ok(await page.locator('.ask-panel .home-scene[aria-pressed="true"]').textContent() === 'Relax', `${name}: the scene set is marked`);
  ok(await page.locator('.ask-panel .home-colour-swatch[aria-pressed="true"]').count() === 0, `${name}: no colour stays marked after a scene`);
  ok(await page.locator('.ask-panel').count() === 1, `${name}: the sheet stays open`);
  await page.locator('.ask-panel [data-swatch="Red"]').click(); await page.waitForTimeout(400);
  ok(JSON.stringify(posts.at(-1)) === '{"targets":["Lounge"],"on":true,"rgb":[255,0,0]}', `${name}: colours still work beside scenes`);
  await close();

  await open('Hall scenes');
  ok(JSON.stringify(await names()) === '["Evening","Nightlight"]', `${name}: a plain room's sheet has its scenes`);
  ok(await page.locator('.ask-panel .home-colour-swatch').count() === 0 && await page.locator('.ask-panel .home-sheet-label').count() === 0, `${name}: and no colours or headings`);
  await page.screenshot({ path: `${process.argv[2]}/lights-scenes-plain-${name}.png` });
  fail = true;
  await page.locator('.ask-panel .home-scene', { hasText: 'Evening' }).click(); await page.waitForTimeout(500);
  ok(await page.locator('.ask-panel .home-colour-note', { hasText: 'There is no scene like that.' }).count() === 1, `${name}: a refusal is said in the sheet`);
  ok(await page.locator('.ask-panel .home-scene[aria-pressed="true"]').count() === 0, `${name}: and nothing stays marked`);
  fail = false;
  await close();

  // A long list: the scenes set lately lead, newest first; the rest wait behind "All N scenes".
  await open('Study scenes');
  ok(JSON.stringify(await names()) === '["Read","Tokyo","All 9 scenes"]', `${name}: a long list leads with the scenes set lately (${JSON.stringify(await names())})`);
  await page.screenshot({ path: `${process.argv[2]}/lights-scenes-recent-${name}.png` });
  await page.locator('.ask-panel .home-scene-all').click(); await page.waitForTimeout(300);
  ok(JSON.stringify(await names()) === '["Read","Tokyo","Bright","Concentrate","Dimmed","Energise","Miami","Nightlight","Relax"]', `${name}: "All 9 scenes" adds the rest after them, each once`);
  await page.locator('.ask-panel .home-scene', { hasText: 'Miami' }).click(); await page.waitForTimeout(500);
  ok(JSON.stringify(posts.at(-1)) === '{"scene":"Miami","room":"Study"}', `${name}: a scene from the rest is set the same way`);
  await close();
  await open('Attic scenes');
  ok((await names()).length === 8 && await page.locator('.ask-panel .home-scene-all').count() === 0, `${name}: a long list with nothing set lately shows every scene`);
  await close();

  await open('Bedroom colour');
  ok(await page.locator('.ask-panel .home-scene').count() === 0 && await page.locator('.ask-panel .home-colour-swatch').count() === 3, `${name}: a room without scenes: colours only`);
  await close();
  const n = posts.length;
  await (mob ? page.locator('.home-light', { hasText: 'Hall' }).tap() : page.locator('.home-light', { hasText: 'Hall' }).click()); await page.waitForTimeout(400);
  ok(posts.length === n + 1 && JSON.stringify(posts.at(-1)) === '{"targets":["Hall"],"on":true}', `${name}: a tap on the pill still just switches the room`);
  ok(errs.length === 0, `${name}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
