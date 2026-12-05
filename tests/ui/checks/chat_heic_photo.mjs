// An iPhone (HEIC) photo in a chat (5 Dec): a browser other than Safari cannot show one, and the bubble said "This
// image could not be opened". Now the dashboard makes a JPEG of it: a HEIC photo in the chat shows as a picture,
// opened full screen it saves as a .jpg, one the dashboard cannot read is a "Photo (HEIC)" tile that saves the
// photo as it was sent, and a HEIC photo sent from here goes as a JPEG. The JPEG maker is faked here (a small
// green JPEG); the photo is a real, tiny HEIC. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2];
const HEIC = 'AAAAHGZ0eXBoZWljAAAAAG1pZjFoZWljbWlhZgAAAX1tZXRhAAAAAAAAACFoZGxyAAAAAAAAAABwaWN0AAAAAAAAAAAAAAAAAAAAACJpbG9jAAAAAERAAAEAAQAAAAABoQABAAAAAAAAAB0AAAAjaWluZgAAAAAAAQAAABVpbmZlAgAAAAABAABodmMxAAAAAA5waXRtAAAAAAABAAAA/WlwcnAAAADdaXBjbwAAAHZodmNDAQNwAAAAkAAAAAAAHvAA/P34+AAADwNgAAEAGEABDAH//wNwAAADAJAAAAMAAAMAHroCQGEAAQAqQgEBA3AAAAMAkAAAAwAAAwAeoCCBBZbq5Ka5uAhoMCAAAAMDIAAAAwAhYgABAAZEAcFzwIkAAAATY29scm5jbHgAAQANAAaAAAAAFGlzcGUAAAAAAAAAQAAAAEAAAAAoY2xhcAAAAEAAAAABAAAAMAAAAAEAAAAAAAAAAv////AAAAACAAAAEHBpeGkAAAAAAwgICAAAABhpcG1hAAAAAAAAAAEAAQWBAgMFhAAAACVtZGF0AAAAGSgBrxOA9SeBP//gpUf/utZ4fg8Lfnny1PA=';
const JPEG = Buffer.from('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAoHBwgHBgoICAgLCgoLDhgQDg0NDh0VFhEYIx8lJCIfIiEmKzcvJik0KSEiMEExNDk7Pj4+JS5ESUM8SDc9Pjv/2wBDAQoLCw4NDhwQEBw7KCIoOzs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozv/wAARCAAgADADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwCnRRRXKfIBRRRQAUUUUAFFFFABRRRQAUUUUAf/2Q==', 'base64');
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
let asked = 0, refuse = false, heicIn = 0;
await page.route('**/api/v2/media/heic-jpeg', async (r) => {
  asked += 1;
  const body = r.request().postDataBuffer();
  if (body && body.slice(4, 12).toString() === 'ftypheic') heicIn += 1;
  if (refuse) return r.fulfill({ status: 422, json: { error: 'unreadable', message: 'That photo could not be read.' } });
  return r.fulfill({ status: 200, body: JPEG, headers: { 'Content-Type': 'image/jpeg' } });
});
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(2500);

ok(!(await page.evaluate(async (b64) => { const d = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  try { (await createImageBitmap(new Blob([d], { type: 'image/heic' }))).close(); return true; } catch (e) { return false; } }, HEIC)),
'this browser cannot show a HEIC photo itself (as on Chrome, Edge, Firefox)');

// A HEIC photo in the chat: shown, through a JPEG made by the dashboard.
const add = (mxc, name) => page.evaluate(({ b64, mxc, name }) => {
  const d = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  (window.__mx.blobs ||= {})[mxc] = URL.createObjectURL(new Blob([d]));
  window.__mx.addEvent('!dm:test', { msgtype: 'm.image', body: name, info: { mimetype: 'image/heic', size: d.length }, url: mxc }, '@gary:test');
}, { b64: HEIC, mxc, name });
await add('mxc://test/heic1', 'IMG_0001.HEIC'); await page.waitForTimeout(1200);
const img = page.locator('.mx-img').last();
const w = await img.evaluate((e) => e.naturalWidth).catch(() => 0);
ok(w === 48, `the photo shows in its bubble (${w} px wide)`);
ok(asked === 1 && heicIn === 1, `the dashboard was given the photo once to make a JPEG (${asked})`);
ok(!(await page.getByText('could not be opened').count()), 'no "could not be opened"');
await img.scrollIntoViewIfNeeded();
await page.screenshot({ path: out + '/chat-heic-bubble.png' });

// Opened full screen: the picture, and Save gives a .jpg.
await img.click(); await page.waitForTimeout(500);
const big = await page.locator('.mx-view-img').evaluate((e) => e.naturalWidth).catch(() => 0);
ok(big === 48, `opened, the photo shows (${big} px)`);
const save = await page.locator('.mx-view a').getAttribute('download');
ok(save === 'IMG_0001.jpg', `Save gives a JPEG (${save})`);
ok(asked === 1, 'opening it makes no second JPEG');
await page.keyboard.press('Escape'); await page.waitForTimeout(200);

// One the dashboard cannot read: a tile, not an error.
refuse = true;
await add('mxc://test/heic2', 'IMG_0002.HEIC'); await page.waitForTimeout(1200);
const tile = page.locator('.mx-heic').last();
ok(await tile.isVisible(), 'a photo that cannot be shown is a tile');
const tt = (await tile.innerText()).replace(/\s+/g, ' ');
ok(/IMG_0002\.HEIC/.test(tt) && /Photo \(HEIC\)/.test(tt), `the tile says what it is ("${tt}")`);
ok(!(await page.getByText('could not be opened').count()), 'still no "could not be opened"');
await tile.scrollIntoViewIfNeeded();
await page.screenshot({ path: out + '/chat-heic-tile.png' });
const dl = page.waitForEvent('download', { timeout: 3000 }).catch(() => null);
await tile.click();
const got = await dl;
ok(got && got.suggestedFilename() === 'IMG_0002.HEIC', `a tap saves the photo as it was sent (${got && got.suggestedFilename()})`);

// Sending one: it goes as a JPEG.
refuse = false;
const before = await page.evaluate(() => window.__mx.sent.length);
await page.locator('.composer input[type=file]').setInputFiles([{ name: 'IMG_0003.HEIC', mimeType: 'image/heic', buffer: Buffer.from(HEIC, 'base64') }]);
await page.waitForTimeout(400);
await page.locator('.send-btn').click(); await page.waitForTimeout(1200);
const sent = await page.evaluate((n) => window.__mx.sent.slice(n).map(([, c]) => ({ t: c.msgtype, b: c.body, m: c.info && c.info.mimetype, w: c.info && c.info.w })), before);
ok(sent.length === 1 && sent[0].t === 'm.image' && sent[0].b === 'IMG_0003.jpg' && sent[0].m === 'image/jpeg' && sent[0].w === 48,
  `a HEIC photo sent from here goes as a JPEG (${JSON.stringify(sent)})`);
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
