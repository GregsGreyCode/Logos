// Models › Live (13 Dec, chunks 2 and 3 of the Models plan; gateway/ui/models-live.js): alert rows, the stat strip (State, Now, Write
// speed, Prompt cache, KV cache or Window, GPU memory, GPU, Services), Working on beside Last hour, the loaded model's facts grid and
// the services. Updated in place; never wider than the window (600-1920 and a phone); every capability the old card had.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { mkdirSync } from 'fs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
mkdirSync(`${OUT}/models`, { recursive: true });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const URL = `${BASE}/#/models/live`;
const post = (p, b) => fetch(`${BASE}${p}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }).then((r) => r.json());
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const noScroll = (page) => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
const tiles = (page) => page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.ml .vz-stat')].map((t) => [t.querySelector('.vz-l').textContent, t.innerText.replace(/\s+/g, ' ').slice(t.querySelector('.vz-l').textContent.length).trim()])));
const facts = (page) => page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.ml .m-fact')].map((f) => [f.querySelector('.l').textContent, f.innerText.replace(/\s+/g, ' ').slice(f.querySelector('.l').textContent.length).trim()])));
const open = async (opts, setup, url = URL) => {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  if (setup) await setup(page);
  await page.goto(url); await page.waitForSelector('.ml .m-fact, .ml .ml-alert', { timeout: 8000 }); await page.waitForTimeout(1500);
  return { ctx, page, errs };
};
await post('/__model_pc', { reset: true }); await post('/__status', {}); await post('/__queue', { reset: true });

// ---- the model PC linked (the default): the desktop and the phone ----
for (const [w, hgt, mob, n] of [[390, 844, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const { ctx, page, errs } = await open({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const t = await tiles(page), f = await facts(page);
  ok(/^Answering/.test(t['State'] || '') && /qwen/i.test(t['State'] || '') || /^Answering/.test(t['State'] || ''), `${n}: State says Answering (${t['State']})`);
  ok(/^1 running 0 in line|^1 running 2 in line/.test(t['Now'] || ''), `${n}: Now: running and in line (${t['Now']})`);
  ok(/^64 tok\/s reads 2,450 tok\/s/.test(t['Write speed'] || ''), `${n}: writing speed, reading speed under it (${t['Write speed']})`);
  ok(/^75 % of the prompt reused/.test(t['Prompt cache'] || ''), `${n}: the prompt cache's hit rate (${t['Prompt cache']})`);
  ok(/^135k tokens/.test(t['Window'] || '') && !('KV cache' in t), `${n}: no KV cache use reported: the tile shows the window`);
  ok(/^14\.8 \/ 16 GB 93% in use/.test(t['GPU memory'] || ''), `${n}: GPU memory (${t['GPU memory']})`);
  ok(/^61 °C 35% busy · 181 W/.test(t['GPU'] || ''), `${n}: GPU temperature, use and power (${t['GPU']})`);
  ok(/^5 of 5 up/.test(t['Services'] || ''), `${n}: Services tile (${t['Services']})`);
  ok(Object.keys(t).join() === 'State,Now,Write speed,Prompt cache,Window,GPU memory,GPU,Services', `${n}: eight tiles, in order (${Object.keys(t).join()})`);
  ok(/^135,168 tokens/.test(f['Window'] || '') && /^3 split the window · want 1/.test(f['Slots'] || ''), `${n}: window and slots (${f['Window']} / ${f['Slots']})`);
  ok(await page.locator('.m-fact.warn .l').textContent() === 'Slots', `${n}: the slots cell is in the warning tone`);
  ok(/^101,376 tokens its share of the window/.test(f["Gary's agent"] || ''), `${n}: an agent's context (${f["Gary's agent"]})`);
  ok(/^101,376 tokens runs 118,784 until restarted/.test(f['Household agent'] || ''), `${n}: one still on another number says it waits for a restart`);
  ok(/^21\.2 GB Q4_K_M/.test(f['File'] || '') && /^Q8_0 on the GPU/.test(f['KV cache'] || '') && /^On/.test(f['Flash attention'] || '') && /^25 layers/.test(f['Experts on the CPU'] || ''), `${n}: file, KV cache, flash attention, experts`);
  ok(/^RTX 4080 Super 16 GB · Change/.test(f['GPU'] || ''), `${n}: the GPU and its Change link (${f['GPU']})`);
  ok(/^Model PC Change on Manage ›/.test(f['Settings'] || ''), `${n}: settings are on Manage when the PC is linked (${f['Settings']})`);
  const al = page.locator('.ml-alert');
  ok(await al.count() === 1 && /The model PC still runs 3 slots:/.test(await al.textContent()) && /set --parallel 1 in config\.yaml and Restart the model/.test(await al.textContent()), `${n}: one alert row for the slots, short, with its how-to`);
  ok(await al.locator('a', { hasText: 'Set it on Manage' }).count() === 1, `${n}: its action points to Manage when the PC is managed from Logos`);
  ok(await page.locator('.ml .md-hh .btn', { hasText: 'Restart the model' }).count() === 1 && await page.locator('.ml-loaded-box .md-hh .btn', { hasText: 'Unload' }).count() === 0, `${n}: Restart in the model's panel; no Unload while an agent uses it`);
  ok(/Used by Gary's agent|Used by gary|Used by .*household/i.test(await page.locator('.ml-loaded-box .m-tag').first().textContent()), `${n}: used by the agents`);
  ok(await page.locator('.ml .mdq-section').count() === 1 && /1 running · 2 in line/.test(await page.locator('[data-panel="now"] .md-sub-i').textContent()), `${n}: Working on says how many run and wait`);
  const svc = await page.locator('.ml-svc').allTextContents();
  ok(svc.length === 6 && /^Model server/.test(svc[0]) && svc.every((x) => /Up$/.test(x)), `${n}: Services lists the model server first, all up (${svc.length})`);
  // Last hour: three charts, each drawn
  const minis = await page.evaluate(() => [...document.querySelectorAll('.ml-mini')].map((m) => ({ label: m.querySelector('.ml-ml span').textContent, now: m.querySelector('.ml-ml b').textContent,
    paths: [...m.querySelectorAll('svg path')].filter((p) => (p.getAttribute('d') || '').length > 8).length })));
  ok(minis.length === 3 && minis.every((m) => m.paths >= 1 && m.now && m.now !== '–'), `${n}: Last hour draws three series with their newest value (${minis.map((m) => `${m.label}=${m.now}`).join(', ')})`);
  const out = await page.evaluate(() => [...document.querySelectorAll('.ml .md-panel *')].filter((e) => { const b = e.getBoundingClientRect(), p = e.closest('.md-panel').getBoundingClientRect(); return b.width > 0 && !e.closest('.mdp, .vz-plot, svg') && b.right > p.right + 1; }).map((e) => e.className || e.tagName).slice(0, 4));
  ok(await noScroll(page) && !out.length, `${n}: no sideways scroll, nothing past its panel (${out.join(' | ')})`);
  const btnH = await page.evaluate(() => [...document.querySelectorAll('.ml .md-acts .btn, .ml-alert .btn, .m-down-go')].map((b) => b.getBoundingClientRect().height));
  if (mob) ok(btnH.every((x) => x >= 43.5), `${n}: buttons are 44 px (${btnH.map(Math.round)})`);
  await page.screenshot({ path: `${OUT}/models/live-${n}-full.png`, fullPage: true });
  ok(!errs.length, `${n}: no page errors ${errs.join('; ')}`);
  await ctx.close();
}

// ---- in place: the page is not redrawn when it asks again, and the Live mark follows the asking ----
{
  const { ctx, page, errs } = await open({ viewport: { width: 1440, height: 900 } });
  await page.evaluate(() => { window.__ml = document.querySelector('.ml'); window.__tile = document.querySelector('.ml .vz-stat'); document.querySelector('.m-tools .m-live span:last-child').dataset.was = document.querySelector('.m-tools .m-live span:last-child').textContent; });
  const posn = await page.evaluate(() => { scrollTo(0, 300); return scrollY; });
  await page.waitForTimeout(16500);
  const same = await page.evaluate(() => window.__ml === document.querySelector('.ml') && window.__tile === document.querySelector('.ml .vz-stat') && document.querySelector('.m-tools .m-live').isConnected);
  ok(same, 'in place: after a refresh the same page and tiles are still there');
  ok(await page.evaluate((p) => Math.abs(scrollY - p) < 2, posn), 'in place: the reader keeps the scroll place');
  ok(/^Live · (just now|\d+ s ago)$/.test(await page.locator('.m-tools .m-live').innerText()), `Live mark: ${await page.locator('.m-tools .m-live').innerText()}`);
  ok(!errs.length, `in place: no page errors ${errs.join('; ')}`);
  await ctx.close();
}

// ---- widths: never wider than the window ----
for (const w of [600, 900, 1100, 1280, 1440, 1920]) for (const [look, theme] of [['amber', 'dark'], ['paper', 'light']]) {
  const { ctx, page } = await open({ viewport: { width: w, height: 900 } });
  await page.evaluate(([l, t]) => { const r = document.documentElement; r.dataset.look = l; r.dataset.theme = t; r.dataset.mode = t; }, [look, theme]); await page.waitForTimeout(400);
  const over = await page.evaluate(() => [...document.querySelectorAll('.ml *')].filter((e) => { const b = e.getBoundingClientRect(); return b.width > 0 && b.right > innerWidth + 1; }).map((e) => e.className).slice(0, 4));
  ok(await noScroll(page) && !over.length, `${w} ${look}: nothing wider than the window (${over.join(' | ')})`);
  if ([1100, 1440, 1920].includes(w)) await page.screenshot({ path: `${OUT}/models/live-${look}-${w}.png`, fullPage: true });
  await ctx.close();
}

// ---- the model PC not linked: the settings are in config.yaml, behind an ⓘ, and the alert restarts the model ----
{
  await post('/__model_pc', { reset: true, set: { linked: false, models: [] } });
  const { ctx, page } = await open({ viewport: { width: 1440, height: 900 } });
  const f = await facts(page);
  ok(/^config\.yaml on that PC/.test(f['Settings'] || ''), `unlinked: settings say config.yaml (${f['Settings']})`);
  ok(!/Changes to config\.yaml need llama-swap restarted/.test(await page.evaluate(() => document.body.innerText)), 'unlinked: the restart rule is folded away');
  await page.locator('.ml-loaded-box .m-fact .st-info').click();
  ok(/Changes to config\.yaml need llama-swap restarted/.test(await page.evaluate(() => document.body.innerText)), 'unlinked: the ⓘ gives the config.yaml note');
  ok(await page.locator('.ml-alert .btn', { hasText: 'Restart the model' }).count() === 1, 'unlinked: the alert has the Restart button');
  // Restart: asked first, then said
  await page.locator('.ml-alert .btn', { hasText: 'Restart the model' }).click(); await page.waitForTimeout(300);
  ok(/The agents cannot answer for a few seconds/.test(await page.evaluate(() => document.body.innerText)), 'Restart asks first');
  await page.getByRole('button', { name: 'Restart', exact: true }).last().click(); await page.waitForTimeout(700);
  ok(/Restarted/.test(await page.locator('.ml-alert .btn').textContent()), 'Restart: the button says Restarted.');
  // GPU form
  await page.locator('.m-fact .linkish', { hasText: 'Change' }).click(); await page.waitForTimeout(300);
  ok(await page.locator('#gpu-name').count() === 1 && await page.locator('#gpu-vram').count() === 1, 'the GPU form opens from Change');
  await page.keyboard.press('Escape');
  await ctx.close();
  await post('/__model_pc', { reset: true });
}

// ---- llama-server without --metrics: dashes, and one alert saying how ----
{
  const { ctx, page, errs } = await open({ viewport: { width: 1440, height: 900 } }, (p) => p.route('**/api/v2/models/local', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    d.servers[0].loaded[0].live = { gpu: d.servers[0].loaded[0].live.gpu, metrics_on: false };
    await r.fulfill({ json: d });
  }));
  const t = await tiles(page);
  ok(/^–/.test(t['Write speed'] || '') && /no --metrics/.test(t['Write speed'] || '') && /^–/.test(t['Prompt cache'] || ''), `no --metrics: dashes (${t['Write speed']})`);
  ok(await page.locator('.ml-alert', { hasText: 'No speed figures' }).count() === 1, 'no --metrics: an alert row says so');
  ok(!errs.length, `no --metrics: no page errors ${errs.join('; ')}`);
  await ctx.close();
}

// ---- KV cache reported: the tile says how full ----
{
  const { ctx, page } = await open({ viewport: { width: 1440, height: 900 } }, (p) => p.route('**/api/v2/models/local', async (r) => {
    const res = await r.fetch(); const d = await res.json(); d.servers[0].loaded[0].live.kv_cache_usage_ratio = 0.41; await r.fulfill({ json: d });
  }));
  ok(/^41 % of the window in use/.test((await tiles(page))['KV cache'] || ''), 'KV cache reported: the tile says how full');
  await ctx.close();
}

// ---- LM Studio, and several servers ----
{
  const { ctx, page, errs } = await open({ viewport: { width: 1440, height: 900 } }, (p) => p.route('**/api/v2/models/local', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    const a = JSON.parse(JSON.stringify(d.servers[0])); a.kind = 'lmstudio'; a.server = '192.0.2.11:1234'; a.checks = [];
    a.loaded[0].live = null; a.loaded[0].instances[0].num_experts = 8; a.want = { [a.loaded[0].key]: { agents: ['gary'], uses: 65536, load: 135168 } };
    a.advice = [{ setting: 'Flash attention', value: 'On', why: 'Less memory for long conversations.' }];
    d.servers = [d.servers[0], a]; await r.fulfill({ json: d });
  }));
  ok(await page.locator('.ml-loaded-box').count() === 2, `several servers: a panel each (${await page.locator('.ml-loaded-box').count()})`);
  const lms = page.locator('.ml-loaded-box').nth(1);
  ok(await lms.locator('details.lms-only').count() === 1 && await lms.locator('.btn', { hasText: 'Reload with Logos settings' }).count() === 1, 'LM Studio: its own settings table and Reload');
  await lms.locator('details.lms-only > summary').click();
  ok(/Less memory for long conversations/.test(await lms.locator('details.lms-only').innerText()) && await noScroll(page), 'LM Studio: the table opens, nothing sideways');
  ok(!errs.length, `LM Studio: no page errors ${errs.join('; ')}`);
  await ctx.close();
}

// ---- someone who does not manage the models: no Restart, Unload, Change or Stop; no link to Manage ----
{
  const { ctx, page, errs } = await open({ viewport: { width: 1440, height: 900 } }, async (p) => {
    await p.route('**/api/v2/models/local', async (r) => { const res = await r.fetch(); const d = await res.json(); d.can_change = false; await r.fulfill({ json: d }); });
    await p.route('**/api/v2/models', async (r) => { const res = await r.fetch(); const d = await res.json(); d.all_agents = false; await r.fulfill({ json: d }); });
    await p.route('**/api/v2/models/queue', async (r) => { const res = await r.fetch(); const d = await res.json(); d.names = false; d.can_stop = false; for (const k of ['running', 'waiting', 'recent']) d[k] = d[k].map(({ agent, id, ...x }) => x); await r.fulfill({ json: d }); });
  });
  ok(await page.locator('.ml .btn, .ml-loaded-box .linkish').count() === 0 && await page.locator('.ml a[href="#/models/manage"]').count() === 0 && await page.locator('.mdq-stop').count() === 0, 'non-admin: no Restart, Unload, Change, Stop or Manage link');
  ok(!/Household|Gary/.test(await page.locator('[data-panel="now"]').innerText()), 'non-admin: the queue names no agent');
  ok(await page.locator('.m-tab').count() === 2 && await noScroll(page), 'non-admin: two tabs (no Manage), no sideways scroll');
  await page.screenshot({ path: `${OUT}/models/live-user.png`, fullPage: true });
  ok(!errs.length, `non-admin: no page errors ${errs.join('; ')}`);
  await ctx.close();
}

// ---- something down: the Services tile and panel, and the row (also on the other tabs) ----
{
  await post('/__status', { down: ['Voice'] });
  const { ctx, page } = await open({ viewport: { width: 1440, height: 900 } });
  const t = await tiles(page);
  ok(/^1 down ✕ Voice/.test(t['Services'] || '') && await page.locator('.ml .vz-stat .vz-bad', { hasText: '1 down' }).count() === 1, `down: the Services tile reads "1 down" in the bad tone, naming it (${t['Services']})`);
  const cells = await page.locator('.ml-svc.down').allTextContents();
  ok(cells.length === 1 && /Voice/.test(cells[0]) && /Down$/.test(cells[0]), `down: the panel marks it (${cells.join('|')})`);
  ok(await page.locator('.m-down').isVisible() && /Voice is down/.test(await page.locator('.m-down').innerText()) && await page.locator('.m-down-go').count() === 0, 'down: the row on Live says it, with no "See Live" link');
  await page.screenshot({ path: `${OUT}/models/live-down.png`, fullPage: true });
  await ctx.close();
  await post('/__status', {});
}
await browser.close();
