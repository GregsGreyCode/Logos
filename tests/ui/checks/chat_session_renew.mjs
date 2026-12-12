// The chat's requests when the dashboard session ran out (12 Dec, a clean install: Start the conversation failed with
// "MatrixError: [503] Sign in to Logos again; this retries by itself" while the person was signed in, and a retry
// worked). The pass-through marks that 503 with X-Logos-Session: expired; mx.js renews the session and asks once more.
// Any other 503, or a session that cannot be renewed, comes back as it was.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage();
let refreshes = 0, refreshOk = true;
await page.route('**/auth/refresh', (r) => { refreshes += 1; return r.fulfill({ status: refreshOk ? 200 : 401, json: {} }); });
await page.goto(`${BASE}/`); await page.waitForTimeout(1500);
const run = (why) => page.evaluate(async (why) => {
  const mx = await import('/ui/mx.js?real');
  const asked = [];
  const again = async (url, opts) => { asked.push([url, opts.method, opts.body, opts.credentials]); return new Response('{"room_id":"!r"}', { status: 200 }); };
  const r = new Response('{"errcode":"M_UNKNOWN"}', { status: 503, headers: why ? { 'X-Logos-Session': why } : {} });
  const out = await mx.renewed(r, '/_matrix/client/v3/createRoom', { method: 'POST', body: '{"is_direct":true}' }, again);
  return { status: out.status, asked };
}, why);

const a = await run('expired');
ok(refreshes === 1, `an expired session is renewed (${refreshes})`);
ok(a.status === 200 && a.asked.length === 1 && a.asked[0][0] === '/_matrix/client/v3/createRoom' && a.asked[0][1] === 'POST'
  && a.asked[0][2] === '{"is_direct":true}' && a.asked[0][3] === 'same-origin', `then the same request is made once more (${JSON.stringify(a)})`);
await page.waitForTimeout(2200);                       // util.js keeps one refresh for 2 s
const b = await run('');
ok(b.status === 503 && b.asked.length === 0 && refreshes === 1, 'another 503 (the chat server not answering) is left to the library');
refreshOk = false;
const c = await run('expired');
ok(c.status === 503 && c.asked.length === 0 && refreshes === 2, 'a session that cannot be renewed: the 503 comes back, asked once');
await browser.close();
