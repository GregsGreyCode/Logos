// Sealed copies on this device (18 Dec). What Logos keeps in this browser for a quick opening (cache.js: Home's,
// Notifications', the agent list and the chats' last rows; mx-store.js: the chat's place in its sync) is kept encrypted
// (AES-GCM) under a key made here, in this browser, that cannot be read out of it (a non-extractable CryptoKey, kept in
// IndexedDB). One key per kind of copy, each with whose it is; deleting the key makes every copy made with it unreadable,
// also one left behind on the disk. docs/opening.md ("What is kept on the device, and against what") says what this protects against and what it does not.
//
// Nothing here is needed for the app to work: without IndexedDB or Web Crypto (an http page, an old browser) every
// copy is kept in the page's memory only.
const DB = 'logos-device';
const STORES = ['keys', 'copies', 'sync'];
let dbP = null;

export const can = () => !!(globalThis.crypto && globalThis.crypto.subtle && globalThis.indexedDB && globalThis.isSecureContext !== false);

const req = (r) => new Promise((ok, no) => { r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
const done = (t) => new Promise((ok, no) => { t.oncomplete = () => ok(); t.onerror = () => no(t.error); t.onabort = () => no(t.error || new Error('aborted')); });

export function db() {
  if (!can()) return Promise.reject(new Error('no sealed storage here'));
  const open = (version) => new Promise((ok, no) => {
    const r = version ? indexedDB.open(DB, version) : indexedDB.open(DB);
    r.onupgradeneeded = () => { for (const s of STORES) if (!r.result.objectStoreNames.contains(s)) r.result.createObjectStore(s); };
    r.onsuccess = () => ok(r.result);
    r.onerror = () => no(r.error);
  });
  return (dbP ||= (async () => {
    let d = await open();                                             // as it is (made now: version 1, with its stores)
    // A database by this name without every store (made by something that opened it without a version): one more.
    if (STORES.some((s) => !d.objectStoreNames.contains(s))) { const v = d.version + 1; d.close(); d = await open(v); }
    d.onversionchange = () => { d.close(); dbP = null; };          // deleted or upgraded from another window: let it go
    d.onclose = () => { dbP = null; };
    return d;
  })().catch((e) => { dbP = null; throw e; }));
}

export async function get(store, name) {
  const d = await db();
  return (await req(d.transaction(store).objectStore(store).get(name))) ?? null;
}
export async function put(store, name, value) {
  const d = await db();
  const t = d.transaction(store, 'readwrite');
  t.objectStore(store).put(value, name);
  await done(t);
}
export async function drop(store, name) {
  const d = await db();
  const t = d.transaction(store, 'readwrite');
  t.objectStore(store).delete(name);
  await done(t);
}
// Every [name, value] in a store.
export async function all(store) {
  const d = await db();
  const s = d.transaction(store).objectStore(store);
  const [keys, values] = await Promise.all([req(s.getAllKeys()), req(s.getAll())]);
  return keys.map((k, i) => [k, values[i]]);
}
// Every [name, value] whose name starts with `prefix` (a key range: the rest of the store is not read).
export async function withPrefix(store, prefix) {
  const d = await db();
  const s = d.transaction(store).objectStore(store);
  const range = IDBKeyRange.bound(prefix, `${prefix}\uffff`);
  const [keys, values] = await Promise.all([req(s.getAllKeys(range)), req(s.getAll(range))]);
  return keys.map((k, i) => [k, values[i]]);
}
export async function names(store) {
  const d = await db();
  return req(d.transaction(store).objectStore(store).getAllKeys());
}
export async function clear(...stores) {
  const d = await db();
  const t = d.transaction(stores, 'readwrite');
  for (const s of stores) t.objectStore(s).clear();
  await done(t);
}

// Whose a key is, as a hash (the name itself is not kept beside the copies).
export async function ownerTag(who) {
  const b = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`logos-device:${who}`));
  return [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, '0')).join('');
}

// The key named, if it is this person's: { key, owner } or null.
export async function keyFor(name, owner) {
  const rec = await get('keys', name);
  return rec && rec.owner === owner && rec.key ? rec : null;
}
// This person's key, made now if there is none or the one there is someone else's (the caller has deleted that one's
// copies). Two windows making one at once end with the same key: the second finds the first's.
export async function makeKey(name, owner) {
  const key = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  const d = await db();
  const t = d.transaction('keys', 'readwrite');
  const s = t.objectStore('keys');
  let rec = await req(s.get(name));
  if (!rec || rec.owner !== owner || !rec.key) { rec = { key, owner, at: Date.now() }; s.put(rec, name); }
  await done(t);
  return rec;
}

// Sealed: { iv, data } (both binary). `label` is bound in, so a copy cannot be passed off as another.
export async function seal(key, label, text) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const data = await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: new TextEncoder().encode(label) }, key, new TextEncoder().encode(text));
  return { iv, data };
}
export async function unseal(key, label, box) {
  if (!box || !box.iv || !box.data) throw new Error('not sealed');
  const plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: box.iv, additionalData: new TextEncoder().encode(label) }, key, box.data);
  return new TextDecoder().decode(plain);
}

// Everything: the keys and every copy (signing out of Logos).
export async function wipe() {
  try { await clear(...STORES); } catch (e) { /* nothing kept */ }
}
