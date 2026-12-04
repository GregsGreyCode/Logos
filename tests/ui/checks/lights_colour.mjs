// Colour on Home's Lights widget (4 Dec): a colour room gets every swatch, a white-only room the whites alone, a plain
// room no colour button; a swatch sends {rgb} or {kelvin} for the room or the one light chosen; the button never switches
// the room. A phone (a bottom sheet) and a desktop (a dialog in the middle).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ROOMS = { rooms: [
  { room: 'Lounge', on: 2, of: 3, brightness: 60, can: 'colour', now: { rgb: [0, 70, 255] },
    lights: [{ name: 'TV Strip', can: 'colour', on: true, rgb: [0, 70, 255] }, { name: 'Ceiling', can: 'white', on: true, kelvin: 2700 }] },
  { room: 'Bedroom', on: 0, of: 1, brightness: null, can: 'white', lights: [{ name: 'Bedside', can: 'white', on: false }] },
  { room: 'Kitchen', on: 1, of: 4, brightness: 80 }] };
const WHITES = ['Warm', 'Neutral', 'Cool'], ALL = [...WHITES, 'Red', 'Orange', 'Amber', 'Green', 'Teal', 'Blue', 'Purple', 'Pink'];

for (const [name, mob] of [['phone', true], ['desktop', false]]) {
  const ctx = await browser.newContext(mob ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }
    : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const posts = [];
  await page.route('**/api/v2/home/lights', (r) => {
    if (r.request().method() === 'POST') posts.push(JSON.parse(r.request().postData()));
    return r.fulfill({ json: ROOMS });
  });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(2200);
  await page.evaluate(() => { const s = document.querySelector('.home-lights-sec'); window.scrollBy(0, s.getBoundingClientRect().top - 120); }); await page.waitForTimeout(300);
  const button = (room) => page.locator(`.home-light-colour[aria-label="${room} colour"]`);
  ok(await button('Lounge').count() === 1 && await button('Bedroom').count() === 1, `${name}: colour and white rooms have a colour button`);
  ok(await page.locator('[aria-label="Kitchen colour"]').count() === 0, `${name}: a plain room has none`);
  const bg = await button('Lounge').evaluate((el) => getComputedStyle(el).backgroundColor);
  ok(bg === 'rgb(0, 70, 255)', `${name}: the button shows the room's colour now (${bg})`);
  await page.locator('.home-lights-sec').screenshot({ path: `${process.argv[2]}/lights-colour-${name}.png` });

  const open = async (room) => { await (mob ? button(room).tap() : button(room).click()); await page.waitForTimeout(400); };
  const swatches = () => page.locator('.ask-panel .home-colour-swatch').evaluateAll((els) => els.map((e) => e.dataset.swatch));
  const close = async () => { await page.keyboard.press('Escape'); await page.waitForTimeout(400); };

  await open('Lounge');
  ok(posts.length === 0, `${name}: opening the sheet switches nothing`);
  ok(JSON.stringify(await swatches()) === JSON.stringify(ALL), `${name}: a colour room has whites and colours`);
  ok(await page.locator('.ask-panel .home-colour-swatch[aria-pressed="true"]').getAttribute('data-swatch') === 'Blue', `${name}: its colour now is marked`);
  const panel = await page.locator('.ask-panel').boundingBox();
  ok(mob ? panel.y + panel.height >= 900 : panel.y > 50 && panel.y + panel.height < 880, `${name}: ${mob ? 'a sheet from the bottom' : 'a dialog in the middle'}`);
  const sizes = await page.locator('.ask-panel .home-colour-dot').evaluateAll((els) => els.map((e) => e.getBoundingClientRect().width));
  ok(sizes.every((w) => w >= 40), `${name}: swatches are big enough to tap`);
  await page.screenshot({ path: `${process.argv[2]}/lights-colour-sheet-${name}.png` });
  await page.locator('.ask-panel [data-swatch="Red"]').click(); await page.waitForTimeout(400);
  ok(JSON.stringify(posts.at(-1)) === '{"targets":["Lounge"],"on":true,"rgb":[255,0,0]}', `${name}: Red sends the room's rgb (${JSON.stringify(posts.at(-1))})`);
  await page.locator('.ask-panel [data-swatch="Warm"]').click(); await page.waitForTimeout(400);
  ok(JSON.stringify(posts.at(-1)) === '{"targets":["Lounge"],"on":true,"kelvin":2700}', `${name}: Warm sends kelvin`);
  // One light of the room: the white-only Ceiling gets whites only.
  await page.locator('.ask-panel .st-option', { hasText: 'Ceiling' }).click(); await page.waitForTimeout(200);
  ok(JSON.stringify(await swatches()) === JSON.stringify(WHITES), `${name}: a white-only light is offered whites only`);
  await page.locator('.ask-panel [data-swatch="Cool"]').click(); await page.waitForTimeout(400);
  ok(JSON.stringify(posts.at(-1)) === '{"targets":["Ceiling"],"on":true,"kelvin":6500}', `${name}: Cool goes to that light alone`);
  await page.locator('.ask-panel .st-option', { hasText: 'TV Strip' }).click(); await page.waitForTimeout(200);
  ok((await swatches()).length === ALL.length, `${name}: the colour light gets every swatch`);
  await page.locator('.ask-panel [data-swatch="Teal"]').click(); await page.waitForTimeout(400);
  ok(JSON.stringify(posts.at(-1)) === '{"targets":["TV Strip"],"on":true,"rgb":[0,200,180]}', `${name}: Teal goes to the strip`);
  await close();
  ok(await page.locator('.ask-panel').count() === 0, `${name}: Escape closes it`);

  await open('Bedroom');
  ok(JSON.stringify(await swatches()) === JSON.stringify(WHITES), `${name}: a white-only room: whites only`);
  ok(await page.locator('.ask-panel .home-colour-which').count() === 0, `${name}: one light: no "which lights"`);
  await page.screenshot({ path: `${process.argv[2]}/lights-colour-white-${name}.png` });
  await page.locator('.ask-panel [data-swatch="Neutral"]').click(); await page.waitForTimeout(400);
  ok(JSON.stringify(posts.at(-1)) === '{"targets":["Bedroom"],"on":true,"kelvin":4000}', `${name}: Neutral turns it on at 4000 K`);
  await close();

  const n = posts.length;
  await (mob ? page.locator('.home-light', { hasText: 'Kitchen' }).tap() : page.locator('.home-light', { hasText: 'Kitchen' }).click()); await page.waitForTimeout(400);
  ok(posts.length === n + 1 && !('rgb' in posts.at(-1)) && !('kelvin' in posts.at(-1)), `${name}: a tap on a pill still just switches it`);
  ok(errs.length === 0, `${name}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
