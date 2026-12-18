// What this browser keeps for Logos in its sealed store (gateway/ui/seal.js), read from inside a page of the app's
// origin. Not a check itself: it lives outside checks/.
//   stored(page)         { keys: [names], copies: [names], sync: [names], text: all stored bytes as latin-1 text }
//   plainIn(page, words) the words that can be read as they are in localStorage or the sealed store (should be none)
export async function stored(page) {
  return page.evaluate(async () => {
    const open = () => new Promise((ok, no) => { const r = indexedDB.open('logos-device'); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
    const d = await open();
    const out = { keys: [], copies: [], sync: [], text: '' };
    const bytes = (u) => { let t = ''; for (let i = 0; i < u.length; i += 8192) t += String.fromCharCode(...u.subarray(i, i + 8192)); return t; };
    const dec = (v) => {
      if (v instanceof ArrayBuffer) return bytes(new Uint8Array(v));
      if (ArrayBuffer.isView(v)) return bytes(new Uint8Array(v.buffer, v.byteOffset, v.byteLength));
      if (v && typeof v === 'object') return Object.values(v).map(dec).join(' ');
      return String(v);
    };
    for (const s of ['keys', 'copies', 'sync']) {
      if (!d.objectStoreNames.contains(s)) continue;
      const st = d.transaction(s).objectStore(s);
      const [ks, vs] = await Promise.all([new Promise((ok) => { st.getAllKeys().onsuccess = (e) => ok(e.target.result); }),
        new Promise((ok) => { st.getAll().onsuccess = (e) => ok(e.target.result); })]);
      out[s] = ks.map(String);
      if (s !== 'keys') out.text += vs.map(dec).join(' ');
    }
    d.close();
    return out;
  });
}
export async function plainIn(page, words) {
  const s = await stored(page);
  const ls = await page.evaluate(() => Object.keys(localStorage).map((k) => `${k}=${localStorage.getItem(k)}`).join('\n'));
  return words.filter((w) => s.text.includes(w) || ls.includes(w));
}
// Change the kept copies (cache.js) whose names include `match`, as a check would have changed them in localStorage
// before 18 Dec: fn(copy) gives the copy to keep ({ t, v }), or null to delete it. Run in a page of the app's origin;
// the page's own memory is not changed (reload it after).
export async function editCopies(page, match, fn) {
  return page.evaluate(async ([m, f]) => {
    const change = (0, eval)(`(${f})`);
    const s = await import('/ui/seal.js');
    const rec = await s.get('keys', 'cache');
    let n = 0;
    for (const [name, box] of await s.all('copies')) {
      if (!String(name).includes(m)) continue;
      const out = change(JSON.parse(await s.unseal(rec.key, name, box)));
      if (out === null) await s.drop('copies', name);
      else await s.put('copies', name, await s.seal(rec.key, name, JSON.stringify(out)));
      n += 1;
    }
    return n;
  }, [match, fn.toString()]);
}
