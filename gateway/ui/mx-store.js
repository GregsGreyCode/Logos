// The chat's sync kept between openings (18 Dec). Without it every opening of the app asked the chat server for
// everything again (a full first sync). The library's own store (IndexedDBStore) keeps what the syncs brought and the
// place to go on from (the sync token); a reopened app draws from it at once and asks only for what is new.
//
// Kept sealed (seal.js): the library's store runs with a store of its own here in place of its IndexedDB one. What it
// keeps is the syncs as they came from the server (messages in encrypted chats stay encrypted, as sent; never the
// words the page decrypts), and that is sealed with a key made in this browser that cannot be read out of it, under
// the chat account it belongs to. docs/opening.md ("What is kept on the device, and against what") says exactly what is in it.
//
// Anything wrong and the chat runs as before, from the server alone, keeping nothing (the library's MemoryStore):
// no IndexedDB or Web Crypto, the store failing to open or to write (a full disk: the library itself then drops to
// memory), a copy from another version of the library (FORMAT), or someone else's. A sync token the server no longer
// takes is dropped and the chat starts over once nothing would be lost (mx.js). Gone at sign out, when someone else
// signs in, and when chat is disconnected on this device.
import * as seal from './seal.js';

// Bump with the library (scripts/logos-vendor-matrix): a copy kept by another version is dropped, one full sync again.
export const FORMAT = 'matrix-js-sdk 45.1.0/1';
const NAME = 'sync';
const label = () => `${NAME}:${FORMAT}`;
// Off on this device by hand (to compare, or if it ever misbehaves): localStorage logos.chat.keep-sync = 'off'.
export const wanted = () => { try { return localStorage.getItem('logos.chat.keep-sync') !== 'off'; } catch (e) { return false; } };

// The library's IIndexedDBBackend, kept sealed. Members loaded later, presence and profiles stay in memory.
export class SealedBackend {
  constructor(m, userId) {
    this.m = m; this.userId = userId; this.acc = new m.SyncAccumulator();
    this.key = null; this.tag = null; this.resumed = null; this.saving = null; this.dropped = false;
    this.oob = new Map(); this.opts = undefined; this.td = []; this.tdId = 0; this.profiles = new Map();
  }
  async connect() {
    this.tag = await seal.ownerTag(this.userId);
    let rec = await seal.keyFor(NAME, this.tag);
    const box = await seal.get('sync', NAME);
    if (rec && box && box.format === FORMAT && box.owner === this.tag) {
      try {
        const d = JSON.parse(await seal.unseal(rec.key, label(), box));
        if (d && d.nextBatch) {
          this.acc.accumulate({ next_batch: d.nextBatch, rooms: d.roomsData, account_data: { events: d.accountData || [] } }, true);
          this.resumed = d.nextBatch;
        }
      } catch (e) { /* unreadable: dropped below */ }
    }
    if (box && !this.resumed) await seal.drop('sync', NAME);
    if (!rec) rec = await seal.makeKey(NAME, this.tag);         // none, or another chat account's (its copy is gone above)
    this.key = rec.key;
  }
  isNewlyCreated() { return Promise.resolve(!this.resumed); }
  setSyncData(data) { return Promise.resolve().then(() => { this.acc.accumulate(data); }); }
  getSavedSync(copy = true) {
    const d = this.acc.getJSON();
    if (!d.nextBatch) return Promise.resolve(null);
    return Promise.resolve(copy ? JSON.parse(JSON.stringify(d)) : d);
  }
  getNextBatchToken() { return Promise.resolve(this.acc.getNextBatchToken()); }
  syncToDatabase() {
    if (this.saving) return this.saving;
    this.saving = this.write().finally(() => { this.saving = null; });
    return this.saving;
  }
  async write() {
    if (this.dropped || !this.key) return;
    const d = this.acc.getJSON(true);
    if (!d.nextBatch) return;
    const box = await seal.seal(this.key, label(), JSON.stringify(d));
    if (this.dropped) return;
    await seal.put('sync', NAME, { ...box, format: FORMAT, owner: this.tag, at: Date.now() });
  }
  async clearDatabase() {
    this.acc = new this.m.SyncAccumulator();
    await seal.drop('sync', NAME);
  }
  getOutOfBandMembers(roomId) { return Promise.resolve(this.oob.get(roomId) ?? null); }
  setOutOfBandMembers(roomId, evs) { this.oob.set(roomId, evs); return Promise.resolve(); }
  clearOutOfBandMembers(roomId) { this.oob.delete(roomId); return Promise.resolve(); }
  getUserPresenceEvents() { return Promise.resolve([]); }
  getClientOptions() { return Promise.resolve(this.opts); }
  storeClientOptions(o) { this.opts = o; return Promise.resolve(); }
  saveToDeviceBatches(batches) { for (const b of batches) this.td.push({ id: this.tdId++, eventType: b.eventType, txnId: b.txnId, batch: b.batch }); return Promise.resolve(); }
  getOldestToDeviceBatch() { return Promise.resolve(this.td[0] || null); }
  removeToDeviceBatch(id) { this.td = this.td.filter((b) => b.id !== id); return Promise.resolve(); }
  getUserProfile(userId) { return Promise.resolve(this.profiles.get(userId)); }
  storeUserProfiles(map) { map.forEach((p, u) => this.profiles.set(u, p)); return Promise.resolve(); }
  removeUserProfiles(ids) { for (const u of ids) this.profiles.delete(u); return Promise.resolve(); }
  removeEventsFromRoom() { return Promise.resolve(); }
  destroy() { return Promise.resolve(); }
}

// The library's store for a client of this chat account, its backend sealed; null when it cannot be kept here.
// startup() is the caller's, once the client has it (the library requires that order).
export function makeStore(m, userId) {
  if (!wanted() || !seal.can() || !m.IndexedDBStore || !m.SyncAccumulator) return null;
  try {
    const store = new m.IndexedDBStore({ indexedDB: globalThis.indexedDB, dbName: `logos-unused-${userId}` });
    const backend = new SealedBackend(m, userId);
    store._backend = backend;                                   // in place of the library's own IndexedDB backend
    return { store, backend };
  } catch (e) { return null; }
}

// Kept now (the app going to the background: the library itself keeps it every 5 minutes and after the first sync).
export function saveNow(store) {
  try { if (store && typeof store.save === 'function' && store.backend instanceof SealedBackend) return store.save(true).catch(() => {}); } catch (e) { /* memory only */ }
  return Promise.resolve();
}

// This browser's copy dropped (a sync token the server refused, a chat that kept stalling, chat disconnected): the
// next opening syncs in full. `backend` (the running one) stops writing.
export async function drop(backend = null, { key = false } = {}) {
  if (backend) { backend.dropped = true; }
  try { await seal.drop('sync', NAME); if (key) await seal.drop('keys', NAME); } catch (e) { /* nothing kept */ }
}
