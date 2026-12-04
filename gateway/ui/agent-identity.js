// An agent's security identity changing (agent re-verification, option B; docs/secrets.md "The agent's identity").
// Logos changes an agent's identity only with `scripts/logos-rotate <agent> reset-identity`, which records the new
// master key on the Logos server first (GET /api/v2/agents/identity-resets). When this browser's encryption sees an
// agent's identity change (the library's needsUserApproval, or a verified agent no longer verified), it asks for those
// records: a change matching the newest one for that agent (same account, same new master key) is accepted quietly
// (withdrawVerificationRequirement / pinCurrentUserIdentity, the library's public calls) and the chat carries on as
// before. Any other change is not accepted, and the chats with that agent say so, until whoever manages Logos sorts it
// out (a matching record makes the next check accept it).
const RESETS = '/api/v2/agents/identity-resets';
const TRUST_EVENT = 'userTrustStatusChanged';          // matrix-js-sdk CryptoEvent.UserTrustStatusChanged
const state = new Map();                               // matrix id -> 'ok' | 'accepted' | 'unexpected'
const listeners = new Set();
let watched = null;
let resetsP = null, resetsAt = 0;

export const warningText = (name) => `${name}'s security identity changed and Logos didn't make this change. Ask whoever manages Logos.`;

// The identity no longer what this browser knew: changed since it was pinned, or verified before and not now.
export function changed(status) {
  if (!status) return false;
  const was = typeof status.wasCrossSigningVerified === 'function' && status.wasCrossSigningVerified();
  const is = typeof status.isCrossSigningVerified === 'function' && status.isCrossSigningVerified();
  return !!status.needsUserApproval || (was && !is);
}

export async function resets({ fresh = false, fetchFn = fetch } = {}) {
  if (!fresh && resetsP && Date.now() - resetsAt < 60000) return resetsP;
  resetsAt = Date.now();
  resetsP = fetchFn(RESETS, { credentials: 'same-origin' })
    .then((r) => (r.ok ? r.json() : { resets: [] })).then((d) => d.resets || []).catch(() => []);
  return resetsP;
}

// The master key the library now holds for this account (what pinning would pin); the server's, failing that.
export async function masterKeyOf(c, mxid) {
  const one = (k) => Object.values((k && k.keys) || {})[0] || '';
  try {
    const crypto = c.getCrypto();
    if (crypto.getUserCrossSigningKeys) { const k = await crypto.getUserCrossSigningKeys(mxid); if (one(k && k.master_key)) return one(k.master_key); }
  } catch (e) { /* asked the server below */ }
  try { const r = await c.downloadKeysForUsers([mxid]); return one(((r && r.master_keys) || {})[mxid]); } catch (e) { return ''; }
}

function set(mxid, s) {
  const before = state.get(mxid);
  state.set(mxid, s);
  if (before !== s) for (const f of [...listeners]) { try { f(mxid, s); } catch (e) { /* one listener's fault */ } }
}

// Check one agent now: 'ok' (nothing changed), 'accepted' (a change Logos made, now trusted quietly) or 'unexpected'.
export async function check(c, mxid, { fetchFn = fetch } = {}) {
  const crypto = c && c.getCrypto && c.getCrypto();
  if (!crypto || !crypto.getUserVerificationStatus) return 'ok';
  let status;
  try { status = await crypto.getUserVerificationStatus(mxid); } catch (e) { return state.get(mxid) || 'ok'; }
  if (!changed(status)) { if (state.get(mxid) !== 'accepted') set(mxid, 'ok'); return stateOf(mxid); }
  const list = await resets({ fresh: true, fetchFn });
  const rec = list.filter((r) => r.matrix_id === mxid).sort((a, b) => (b.reset_at || 0) - (a.reset_at || 0))[0];
  const key = rec ? await masterKeyOf(c, mxid) : '';
  if (!rec || !key || rec.master_key !== key) { set(mxid, 'unexpected'); return 'unexpected'; }
  try {
    if (status.wasCrossSigningVerified() && !status.isCrossSigningVerified()) await crypto.withdrawVerificationRequirement(mxid);
    const again = await crypto.getUserVerificationStatus(mxid);
    if (again && again.needsUserApproval) await crypto.pinCurrentUserIdentity(mxid);
  } catch (e) { set(mxid, 'unexpected'); return 'unexpected'; }
  set(mxid, 'accepted');
  return 'accepted';
}

export const stateOf = (mxid) => state.get(mxid) || 'ok';
export function onChange(f) { listeners.add(f); return () => listeners.delete(f); }

// Once per client: check these agents now, and again whenever the library says an agent's trust changed.
const watchedIds = new Set();
export function watch(c, agentIds, opts = {}) {
  if (watched !== c) {
    watched = c; watchedIds.clear();
    if (c.on) c.on(TRUST_EVENT, (userId) => { if (watched === c && watchedIds.has(userId)) check(c, userId, opts); });
  }
  for (const id of agentIds || []) {
    if (!id || watchedIds.has(id)) continue;
    watchedIds.add(id);
    check(c, id, opts);
  }
}

// For checks: forget what was seen.
export function _reset() { state.clear(); listeners.clear(); watched = null; watchedIds.clear(); resetsP = null; resetsAt = 0; }
