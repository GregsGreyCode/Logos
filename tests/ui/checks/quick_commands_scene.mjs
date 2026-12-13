// Quick commands, scenes and lists (3 Dec): a command may set one of the house's scenes ("What it does"
// › Does: A scene, then which scene), and one the agent taught that adds a fixed item to a household list shows like the
// others, what it does in words. At a desktop (1440) and a phone (412): the cards (Routines › When you say since 7 Dec); a scene command opened, its scene
// changed; a list command opened; a new command made to set a scene. Starts from serve.py's made-up commands (made by
// the real library); a small stand-in answers the changes as gateway/fast_home_api.py does. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SEED = await (await fetch(`${BASE}/api/v2/quick-commands`)).json();
const HOUSE = await (await fetch(`${BASE}/api/v2/quick-commands/house`)).json();
const clone = (x) => JSON.parse(JSON.stringify(x));
const label = (sc) => `${sc.name} in the ${sc.room.toLowerCase()}`;

for (const phone of [false, true]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const state = clone(SEED);
  const calls = [];
  await page.route('**/api/v2/quick-commands**', (r) => {
    const req = r.request(), path = new URL(req.url()).pathname.replace('/api/v2/quick-commands', ''), body = req.postData() ? JSON.parse(req.postData()) : null;
    if (req.method() === 'GET') return r.fulfill({ json: path === '/house' ? HOUSE : state });
    calls.push([req.method(), path, body]);
    let m;
    if (path === '/check') return r.fulfill({ json: { key: body.text, problem: '' } });
    if ((m = path.match(/^\/commands\/(\w+)$/))) {
      const c = state.commands.find((x) => x.id === m[1]);
      const sc = HOUSE.scenes.find((x) => x.id === body.scene);
      if (sc) Object.assign(c, { action: 'scene', scene: sc.id, entities: [sc.id], what: label(sc), how: 'scene' });
      c.does = `${c.what} · ${c.how}`;
      return r.fulfill({ json: { ...state, id: c.id } });
    }
    if (path === '/commands') {
      const sc = HOUSE.scenes.find((x) => x.id === body.scene);
      const c = { id: `cnew${calls.length}`, what: label(sc), how: 'scene', does: `${label(sc)} · scene`, action: 'scene', scene: sc.id,
        entities: [sc.id], names: {}, agent: '', source: 'you', uses: 0, at: Date.now() / 1000,
        phrases: body.phrases.map((p) => ({ key: p, phrase: p, source: 'you', uses: 0, at: Date.now() / 1000 })) };
      state.commands.unshift(c);
      return r.fulfill({ json: { ...state, id: c.id } });
    }
    return r.fulfill({ json: state });
  });
  const scene = SEED.commands.find((c) => c.action === 'scene');
  const listCmd = SEED.commands.find((c) => c.action === 'list_add');

  // The list (7 Dec: in Routines › When you say): a scene command and a list command, one card each like the others.
  await page.goto(`${BASE}/#/agents?section=said`); await page.waitForSelector('.rc-say .rc-quick', { timeout: 10000 }); await page.waitForTimeout(400); for (let i = 0; i < 4 && await page.locator('.rc-showall').count(); i++) { await page.locator('.rc-showall').first().click(); await page.waitForTimeout(150); }
  ok(/Relax in the lounge · scene/.test(await page.locator(`.rc-card[data-key="quick:${scene.id}"]`).textContent()), `${n}: a scene command says which scene`);
  ok(/Milk on the shopping list · list/.test(await page.locator(`.rc-card[data-key="quick:${listCmd.id}"]`).textContent()), `${n}: a list command says what it adds`);
  await page.screenshot({ path: `${OUT}/quick-scene-list-${n}.png`, fullPage: phone });

  // A scene command: Does is a scene, which one; no lights or brightness rows.
  await page.goto(`${BASE}/#/settings/quick/${scene.id}`); await page.waitForSelector('.qc-scene', { timeout: 8000 }); await page.waitForTimeout(400);
  ok(/Relax · Lounge/.test(await page.locator('.qc-scene .st-pick').textContent()), `${n}: the scene it sets, with its room`);
  ok(await page.locator('.qc-bright').count() === 0 && await page.locator('.qc-lights').count() === 0, `${n}: no lights or brightness for a scene`);
  ok(phone ? /A scene/.test(await page.locator('.qc-kind .st-pick').textContent()) : await page.locator('.qc-kind select').inputValue() === 'scene',
    `${n}: Does: A scene`);
  await page.screenshot({ path: `${OUT}/quick-scene-command-${n}.png`, fullPage: phone });
  await tap(page.locator('.qc-scene .st-pick'));
  ok(await page.getByRole('dialog').locator('.qc-scenes label.st-option').count() === HOUSE.scenes.length, `${n}: every scene of the house is offered`);
  await tap(page.getByRole('dialog').locator('label.st-option[data-id="scene.kitchen_bright"]')); await page.waitForTimeout(600);
  ok(calls.at(-1)[0] === 'PUT' && calls.at(-1)[2].scene === 'scene.kitchen_bright', `${n}: picking another scene saves it`);
  ok(/Bright in the kitchen · scene/.test(await page.locator('.qc-name').textContent()), `${n}: the page says the new scene`);

  // A list command: what it does, in words; its phrases as any command's.
  await page.goto(`${BASE}/#/settings/quick/${listCmd.id}`); await page.waitForSelector('.qc-list', { timeout: 8000 }); await page.waitForTimeout(300);
  ok(/Milk on the shopping list/.test(await page.locator('.qc-list').textContent()) && await page.locator('.qc-kind').count() === 0,
    `${n}: a list command says what it does and cannot be switched to lights`);
  ok(await page.locator('.qc-phrases .qc-phrase').count() === listCmd.phrases.length, `${n}: and has its phrases`);

  // A new command that sets a scene.
  await page.goto(`${BASE}/#/settings/quick/new`); await page.waitForSelector('.qc-create', { timeout: 8000 }); await page.waitForTimeout(300);
  if (phone) {
    await tap(page.locator('.qc-kind .st-pick'));
    await tap(page.getByRole('dialog').locator('label.st-option', { hasText: 'A scene' }));
  } else {
    await page.locator('.qc-kind select').selectOption('scene');
  }
  await page.waitForTimeout(400);
  ok(await page.locator('.qc-scene').isVisible() && await page.locator('.qc-bright').count() === 0, `${n}: Does: A scene shows the scene row instead of the lights`);
  ok(await page.locator('.qc-create-btn').isDisabled(), `${n}: it cannot be made before a scene and a phrase`);
  await tap(page.locator('.qc-scene .st-pick'));
  await tap(page.getByRole('dialog').locator('label.st-option[data-id="scene.bedroom_relax"]')); await page.waitForTimeout(300);
  await tap(page.locator('.qc-add-btn'));
  await page.locator('#qc-phrase').fill('wind down');
  await tap(page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true })); await page.waitForTimeout(500);
  ok(!(await page.locator('.qc-create-btn').isDisabled()), `${n}: with a scene and a phrase it can be made`);
  await tap(page.locator('.qc-create-btn')); await page.waitForSelector('.qc-name', { timeout: 8000 }); await page.waitForTimeout(400);
  const made = calls.find((c) => c[0] === 'POST' && c[1] === '/commands');
  ok(made && made[2].scene === 'scene.bedroom_relax' && made[2].phrases[0] === 'wind down', `${n}: it is made with the scene and the phrase`);
  ok(/Relax in the bedroom · scene/.test(await page.locator('.qc-name').textContent()), `${n}: and its page opens`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: no sideways scroll`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}
await browser.close();
