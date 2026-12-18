// A stand-in chat server for the real Matrix library (18 Dec): enough of the client-server API, answered from Playwright
// routes, for the app's own mx.js and the vendored matrix-js-sdk to sign in from a kept session, sync, and send. Not a
// check itself: it lives outside checks/. No encryption: its rooms are plain (the library's encryption still starts, and
// uploads its keys here). Used by checks/chat_keeps_sync.mjs and measure/mx_reopen.mjs.
//
//   const hs = standin({ rooms: 10, events: 30, bytes: 600 });   // Gary's chat with his agent, the household's, and more
//   await hs.route(ctx);                                         // every page of the browser context
//   await realChat(page)                                         // before goto: this page uses the real mx.js, signed in
//   hs.syncs: [{ since, rooms, bytes, at }] · hs.sent: [{ room, body, txn }] · hs.say(room, sender, body)
export const ME = '@gary:test', AGENT = '@gary-agent:test', HH = '@household-agent:test', BELA = '@bela:test';
export const DM = '!dm:test', GROUP = '!group:test';

// net: { lat, mbit } answers come as late as over that connection (a route's answer is not slowed by the browser's own
// network emulation): lat ms, plus the answer's size at mbit Mbit/s.
export function standin({ rooms = 2, events = 30, bytes = 300, delayInitial = 0, delayIncremental = 0, net = null } = {}) {
  let n = 0;
  const now = Date.now();
  const log = [];                      // [{ pos, room, ev }]
  const state = new Map();             // room -> [state events]
  const ev = (room, type, sender, content, extra = {}) => ({ event_id: `$s${++n}`, type, sender, content, origin_server_ts: extra.ts || Date.now(), unsigned: {}, room_id: room, ...extra });
  const member = (room, u, name) => ev(room, 'm.room.member', u, { membership: 'join', displayname: name }, { state_key: u });
  const fill = (k) => 'Something said in this chat, long enough to be like an answer an agent writes. '.repeat(Math.ceil(k / 80)).slice(0, k);
  const room = (id, name, members) => {
    const st = [ev(id, 'm.room.create', members[0][0], { room_version: '10', creator: members[0][0] }, { state_key: '' }),
      ...members.map(([u, nm]) => member(id, u, nm)),
      ev(id, 'm.room.power_levels', members[0][0], { users: { [members[0][0]]: 100 }, users_default: 0 }, { state_key: '' })];
    if (name) st.push(ev(id, 'm.room.name', members[0][0], { name }, { state_key: '' }));
    state.set(id, st);
    for (let i = 0; i < events; i++) {
      const who = members[i % members.length][0];
      const body = i === events - 1 && id === DM ? 'The last thing said in this chat' : `${i + 1}. ${fill(bytes)}`;
      log.push({ pos: ++n, room: id, ev: ev(id, 'm.room.message', who, { msgtype: 'm.text', body }, { ts: now - (events - i) * 60000 }) });
    }
  };
  room(DM, '', [[ME, 'Gary'], [AGENT, 'Gary agent']]);
  room(GROUP, 'Household Group', [[HH, 'Household agent'], [ME, 'Gary'], [BELA, 'Béla']]);
  for (let r = 2; r < rooms; r++) room(`!extra${r}:test`, `Chat ${r}`, [[ME, 'Gary'], [HH, 'Household agent'], [BELA, 'Béla']]);
  const direct = { [AGENT]: [DM] };
  const out = { syncs: [], sent: [], log, failOnce: false };     // failOnce: the next sync going on from a token is refused (400)
  out.say = (id, sender, body) => { const e = ev(id, 'm.room.message', sender, { msgtype: 'm.text', body }); log.push({ pos: ++n, room: id, ev: e }); return e; };
  const head = () => n;
  out.head = head;

  function syncBody(since, limit) {
    const from = since ? Number(String(since).replace(/^s/, '')) : 0;
    const join = {};
    for (const [id, st] of state) {
      const all = log.filter((x) => x.room === id && x.pos > from).map((x) => x.ev);
      if (since && !all.length) continue;
      const tl = all.slice(-limit);
      join[id] = { state: { events: since ? [] : st }, timeline: { events: tl, limited: all.length > tl.length, prev_batch: `p${from}` },
        ephemeral: { events: [] }, account_data: { events: [] }, unread_notifications: { notification_count: 0, highlight_count: 0 } };
    }
    return { next_batch: `s${head()}`, rooms: { join, invite: {}, leave: {} }, account_data: { events: since ? [] : [{ type: 'm.direct', content: direct }] },
      to_device: { events: [] }, device_lists: { changed: [], left: [] }, device_one_time_keys_count: { signed_curve25519: 50 }, presence: { events: [] } };
  }

  const late = (size) => (net ? new Promise((ok) => setTimeout(ok, net.lat + (size * 8) / (net.mbit * 1000))) : null);
  const json = async (r, code, body) => { const t = JSON.stringify(body); await late(t.length); return r.fulfill({ status: code, contentType: 'application/json', body: t }); };
  async function handle(r) {
    const req = r.request(), url = new URL(req.url()), p = decodeURIComponent(url.pathname), m = req.method();
    if (p === '/_matrix/client/versions') return json(r, 200, { versions: ['v1.1', 'v1.2', 'v1.3', 'v1.4', 'v1.5', 'v1.6', 'v1.7', 'v1.8', 'v1.9', 'v1.10', 'v1.11', 'v1.12'], unstable_features: {} });
    if (p.endsWith('/sync')) {
      const since = url.searchParams.get('since');
      if (since && out.failOnce) { out.failOnce = false; out.syncs.push({ since, refused: true, at: Date.now() }); return json(r, 400, { errcode: 'M_UNKNOWN', error: 'Unknown since token' }); }
      let limit = 20;
      try { const f = url.searchParams.get('filter') || ''; if (f.startsWith('{')) limit = JSON.parse(f).room?.timeline?.limit || 20; } catch (e) { /* default */ }
      const timeout = Number(url.searchParams.get('timeout') || 0);
      if (since) {
        if (delayIncremental) await new Promise((ok) => setTimeout(ok, delayIncremental));
        const at = Date.now();
        while (Number(String(since).slice(1)) >= head() && Date.now() - at < Math.min(timeout, 3000)) await new Promise((ok) => setTimeout(ok, 100));
      } else if (delayInitial) await new Promise((ok) => setTimeout(ok, delayInitial));
      const body = syncBody(since, limit);
      const text = JSON.stringify(body);
      out.syncs.push({ since, rooms: Object.keys(body.rooms.join).length, bytes: text.length, at: Date.now() });
      await late(text.length);
      return r.fulfill({ status: 200, contentType: 'application/json', body: text });
    }
    let mm;
    if ((mm = p.match(/\/rooms\/([^/]+)\/send\/([^/]+)\/([^/]+)$/)) && m === 'PUT') {
      const body = JSON.parse(req.postData() || '{}');
      const dup = out.sent.find((s) => s.txn === mm[3] && s.room === mm[1]);
      if (dup) return json(r, 200, { event_id: dup.id });
      const e = ev(mm[1], mm[2], ME, body, { unsigned: { transaction_id: mm[3] } });
      log.push({ pos: ++n, room: mm[1], ev: e });
      out.sent.push({ room: mm[1], body: body.body, txn: mm[3], id: e.event_id, at: Date.now() });
      return json(r, 200, { event_id: e.event_id });
    }
    if ((mm = p.match(/\/rooms\/([^/]+)\/members$/))) return json(r, 200, { chunk: state.get(mm[1])?.filter((e) => e.type === 'm.room.member') || [] });
    if (p.match(/\/rooms\/[^/]+\/messages$/)) return json(r, 200, { chunk: [], start: url.searchParams.get('from') || 'x' });
    if (p.match(/\/rooms\/[^/]+\/(receipt|read_markers|typing)/)) return json(r, 200, {});
    if (p.match(/\/user\/[^/]+\/filter$/) && m === 'POST') return json(r, 200, { filter_id: 'f1' });
    if (p.match(/\/user\/[^/]+\/filter\/[^/]+$/)) return json(r, 200, { room: { timeline: { limit: 20 } } });
    if (p.endsWith('/pushrules/') || p.endsWith('/pushrules')) return json(r, 200, { global: { override: [], content: [], room: [], sender: [], underride: [] } });
    if (p.endsWith('/capabilities')) return json(r, 200, { capabilities: {} });
    if (p.endsWith('/keys/upload')) return json(r, 200, { one_time_key_counts: { signed_curve25519: 50 } });
    if (p.endsWith('/keys/query')) return json(r, 200, { device_keys: {}, master_keys: {}, self_signing_keys: {}, user_signing_keys: {}, failures: {} });
    if (p.endsWith('/keys/claim')) return json(r, 200, { one_time_keys: {}, failures: {} });
    if (p.endsWith('/account/whoami')) return json(r, 200, { user_id: ME, device_id: 'STANDIN' });
    if (p.match(/\/devices$/)) return json(r, 200, { devices: [{ device_id: 'STANDIN', display_name: 'Logos (stand-in)' }] });
    if (p.match(/\/profile\//)) return json(r, 200, { displayname: 'Gary' });
    if (p.match(/\/(media|v1\/media)\/(v3\/)?config$/)) return json(r, 200, { 'm.upload.size': 50000000 });
    if (m === 'GET') return json(r, 404, { errcode: 'M_NOT_FOUND', error: 'Not here' });
    return json(r, 200, {});
  }
  out.route = (target) => target.route('**/_matrix/**', handle);
  out.handle = handle;
  return out;
}

// This page uses the real mx.js (not the screen checks' fake one), with a kept chat session for Gary, so it connects
// to the stand-in as soon as the app knows who is signed in.
export async function realChat(page, { device = 'STANDIN' } = {}) {
  await page.route(/^http:\/\/127\.0\.0\.1:\d+\/(\?.*)?$/, async (r) => {
    const res = await r.fetch();
    const html = (await res.text()).replace(/"[^"]*\/mx\.js": "[^"]*__fake-mx\.js", /, '');      // also under a build's name (measure/front.py)
    return r.fulfill({ response: res, body: html, headers: { ...res.headers(), 'content-length': String(Buffer.byteLength(html)) } });
  });
  await page.addInitScript(([me, dev]) => {
    try { localStorage.setItem(`logos-mx-session:${me}`, JSON.stringify({ userId: me, deviceId: dev, accessToken: 'standin-token', at: Date.now() })); } catch (e) { /* no storage */ }
  }, [ME, device]);
}
